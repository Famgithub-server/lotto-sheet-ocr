"""FastAPI application for the Lotto Sheet OCR & Calculation System."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import openpyxl
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import config
from .calculator import (
    DEFAULT_THAI_RULES,
    RestrictedRule,
    VALID_ODD_SPLIT_MODES,
    WinningNumbers,
    analyze_zone_entry_hints,
    calculate_sheet,
    fmt_money,
    normalize_decimal,
    resolve_category_rule,
    to_decimal,
    validate_sheet_checksums,
)
from .database import Database
from .image_ops import (
    detect_grid,
    rotate_sheet_90,
    save_uncertain_mini_strip,
    save_zone_strip,
    slice_zone_rows,
)
from .inbox_watcher import InboxWatcher, import_image_file
from .ocr_engine import (
    RECOMMENDED_OLLAMA_MODELS,
    HybridLocalOCREngine,
    OCREngineUnavailableError,
    OCRResult,
    get_ocr_engine,
    get_ollama_runtime_status,
    list_installed_ollama_models,
    list_ocr_engines,
)
from .scanner import (
    ScannerUnavailableError,
    is_wia_supported,
    list_wia_scanners,
    scan_from_wia,
)


logger = logging.getLogger(__name__)

HYBRID_MINI_STRIP_MAX_ROWS = 6


class _OCRCancelledError(Exception):
    """Internal control-flow signal raised when a running OCR job is cancelled."""


# ---------------------------------------------------------------------------
# Pydantic Request Models
# ---------------------------------------------------------------------------
class DrawCreateRequest(BaseModel):
    draw_date: str = Field(..., min_length=4)
    label: str = ""


class WinningUpdateRequest(BaseModel):
    prize_1st_last3: str | None = None
    prize_1st_last2: str | None = None
    prize_bottom_2: str | None = None


class RestrictedUpsertRequest(BaseModel):
    category: str = "*"
    number: str = Field(..., min_length=1)
    payout_factor: str = "0.5"
    custom_payout_rate: str | None = None
    note: str = ""


class RuleSetCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    rules: dict[str, dict[str, Any]] = Field(default_factory=lambda: dict(DEFAULT_THAI_RULES))
    odd_split_mode: str = "DECIMAL"
    is_default: bool = False
    description: str = ""


class RuleSetUpdateRequest(BaseModel):
    name: str | None = None
    rules: dict[str, dict[str, Any]] | None = None
    odd_split_mode: str | None = None
    is_default: bool | None = None
    description: str | None = None


class SheetPatchRequest(BaseModel):
    customer_name: str | None = None
    draw_period_id: int | None = None
    rule_set_id: int | None = None
    grand_total: int | None = None


class RotateSheetRequest(BaseModel):
    angle: int


class ZoneItem(BaseModel):
    zone_order: int | None = None
    label: str = ""
    category: str = Field(..., min_length=1)
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)
    split_ratio: float = Field(default=0.55, gt=0.05, lt=0.95)
    expected_subtotal: int | None = None
    row_count_hint: int | None = None
    mode: str = "FREEHAND"


class ZonesSaveRequest(BaseModel):
    zones: list[ZoneItem]


class ZonePatchRequest(BaseModel):
    expected_subtotal: int | None = None
    category: str | None = None
    label: str | None = None


class OCRRunRequest(BaseModel):
    engine: str = config.DEFAULT_OCR_ENGINE
    skip_blank: bool = True
    ink_threshold: float = 0.008
    ollama_model: str | None = None


class EntryUpdateItem(BaseModel):
    id: int | None = None
    zone_id: int | None = None
    row_index: int | None = None
    category: str | None = None
    verified_number: str | None = None
    verified_price: int | str | None = None
    is_blank: bool | None = None
    is_verified: bool | None = None


class EntriesBatchUpdateRequest(BaseModel):
    entries: list[EntryUpdateItem]


class VerifySheetRequest(BaseModel):
    force: bool = False
    override_note: str = ""


class CalculateSheetRequest(BaseModel):
    rule_set_id: int | None = None
    draw_period_id: int | None = None
    odd_split_mode: str | None = None


class ScannerScanRequest(BaseModel):
    customer_name: str = ""
    draw_period_id: int | None = None
    grand_total: int | None = None
    dpi: int = Field(default=300, ge=75, le=1200)
    color_mode: str = "Grayscale"
    device_id: str | None = None


# ---------------------------------------------------------------------------
# Serialization Helpers
# ---------------------------------------------------------------------------
def _decorate_sheet(sheet: dict[str, Any], *, cache_bust: int | None = None) -> dict[str, Any]:
    out = dict(sheet)
    rel_preview = config.to_public_relative_path(out.get("preview_path"), config.PREVIEWS_DIR)
    if rel_preview:
        url = f"/previews/{rel_preview}"
        if cache_bust is not None:
            url = f"{url}?t={cache_bust}"
        out["preview_url"] = url
    else:
        out["preview_url"] = None
    if out.get("raw_ocr_json"):
        try:
            out["raw_ocr"] = json.loads(out["raw_ocr_json"])
        except json.JSONDecodeError:
            out["raw_ocr"] = None
    else:
        out["raw_ocr"] = None
    return out


def _decorate_entry(entry: dict[str, Any]) -> dict[str, Any]:
    out = dict(entry)
    rel_num = config.to_public_relative_path(out.get("number_crop_path"), config.CROPS_DIR)
    rel_price = config.to_public_relative_path(out.get("price_crop_path"), config.CROPS_DIR)
    out["number_crop_url"] = f"/crops/{rel_num}" if rel_num else None
    out["price_crop_url"] = f"/crops/{rel_price}" if rel_price else None
    return out


def _decorate_entries_with_hints(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hints_map = analyze_zone_entry_hints(entries)
    decorated: list[dict[str, Any]] = []
    for entry in entries:
        out = _decorate_entry(entry)
        eid = entry.get("id")
        out["hints"] = hints_map.get(int(eid), []) if eid is not None else []
        decorated.append(out)
    return decorated


def _get_rules_for_sheet(db: Database, sheet: dict[str, Any], override_rule_set_id: int | None = None) -> dict[str, Any]:
    rid = override_rule_set_id if override_rule_set_id is not None else sheet.get("rule_set_id")
    rule_set = db.get_rule_set(rid) or db.get_rule_set(None)
    if rule_set is None:
        raise HTTPException(status_code=500, detail="No rule set configured in database.")
    return rule_set


def _build_entry_and_raw(
    z: dict[str, Any],
    row: dict[str, Any],
    num_res: OCRResult,
    price_res: OCRResult,
    rules_map: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    avg_conf = ((num_res.confidence + price_res.confidence) / Decimal("2")).quantize(
        Decimal("0.0001")
    )
    verified_price_int: int | None = None
    if price_res.text and price_res.text.isdigit():
        verified_price_int = int(price_res.text)

    flags: list[str] = []
    _, cfg = resolve_category_rule(z["category"], rules_map)
    if cfg and len(num_res.text) != int(cfg.get("digits", 0)):
        flags.append(
            f"DIGIT_LENGTH_MISMATCH:expected_{cfg.get('digits')}_got_{len(num_res.text)}"
        )
    if verified_price_int is None or verified_price_int <= 0:
        flags.append("MISSING_OR_INVALID_PRICE")

    entry_dict = {
        "zone_id": z["id"],
        "row_index": row["row_index"],
        "category": z["category"],
        "raw_ocr_number": num_res.raw_text,
        "raw_ocr_price": price_res.raw_text,
        "ocr_confidence": str(avg_conf),
        "verified_number": num_res.text,
        "verified_price": verified_price_int,
        "number_crop_path": row["number_crop_path"],
        "price_crop_path": row["price_crop_path"],
        "is_blank": False,
        "is_verified": False,
        "flags": flags,
    }
    raw_row = {
        "row_index": row["row_index"],
        "raw_number": num_res.raw_text,
        "clean_number": num_res.text,
        "raw_price": price_res.raw_text,
        "clean_price": price_res.text,
        "confidence": str(avg_conf),
    }
    return entry_dict, raw_row


def _run_rapid_rows_parallel(
    rapid_engine: Any,
    sliced_rows: list[dict[str, Any]],
    *,
    expected_digits: int | None = None,
    on_row_done: Callable[[int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[tuple[OCRResult, OCRResult]]:
    """Run RapidOCR ``recognize_zone_pair`` across a bounded CPU thread pool preserving row order.

    Passes in-memory ``number_img``/``price_img`` numpy arrays directly when present
    to avoid redundant disk reads.
    """
    if not sliced_rows:
        return []

    def _pair_inputs(row: dict[str, Any]) -> tuple[Any, Any]:
        num_src = row.get("number_img")
        if num_src is None:
            num_src = row["number_crop_path"]
        price_src = row.get("price_img")
        if price_src is None:
            price_src = row["price_crop_path"]
        return num_src, price_src

    max_workers = min(6, os.cpu_count() or 4)
    if max_workers <= 1 or len(sliced_rows) <= 1:
        seq_results: list[tuple[OCRResult, OCRResult]] = []
        for row in sliced_rows:
            if cancel_check is not None and cancel_check():
                raise _OCRCancelledError()
            num_src, price_src = _pair_inputs(row)
            seq_results.append(
                rapid_engine.recognize_zone_pair(
                    num_src,
                    price_src,
                    expected_digits=expected_digits,
                )
            )
            if on_row_done is not None:
                on_row_done(1)
        return seq_results

    def _worker(row: dict[str, Any]) -> tuple[OCRResult, OCRResult]:
        num_src, price_src = _pair_inputs(row)
        return rapid_engine.recognize_zone_pair(
            num_src,
            price_src,
            expected_digits=expected_digits,
        )

    results: list[tuple[OCRResult, OCRResult]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for pair in executor.map(_worker, sliced_rows):
            if cancel_check is not None and cancel_check():
                raise _OCRCancelledError()
            results.append(pair)
            if on_row_done is not None:
                on_row_done(1)
    return results


def _execute_sheet_ocr(
    db: Database,
    sheet_id: int,
    engine_name: str,
    skip_blank: bool = True,
    ink_threshold: float = 0.008,
    progress_cb: Callable[[int, int, str, int, int], None] | None = None,
    only_zone_id: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
    ollama_model: str | None = None,
) -> dict[str, Any]:
    """Shared OCR execution helper for sync, background-job, and single-zone OCR."""
    sheet = db.get_sheet(sheet_id)
    if sheet is None:
        raise HTTPException(status_code=404, detail="Sheet not found.")
    all_zones = db.list_zones(sheet_id)
    if not all_zones:
        raise HTTPException(status_code=400, detail="Define at least one category zone before running OCR.")

    if only_zone_id is not None:
        target_zones = [z for z in all_zones if z["id"] == only_zone_id]
        if not target_zones:
            raise HTTPException(status_code=404, detail="Zone not found on this sheet.")
    else:
        target_zones = all_zones

    img_path = Path(sheet["stored_path"])
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Stored sheet image file is missing.")

    try:
        engine = get_ocr_engine(engine_name, ollama_model=ollama_model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    available, status_msg = engine.is_available()
    if not available:
        raise HTTPException(status_code=503, detail=status_msg)

    rule_set = _get_rules_for_sheet(db, sheet)
    rules_map = rule_set["rules"]

    # On full-sheet OCR, wipe stale crops from deleted/replaced zones before slicing new ones.
    if only_zone_id is None:
        sheet_crops_dir = config.CROPS_DIR / f"sheet_{sheet_id}"
        if sheet_crops_dir.exists():
            for existing_crop in sheet_crops_dir.iterdir():
                if existing_crop.is_file():
                    try:
                        existing_crop.unlink(missing_ok=True)
                    except OSError:
                        pass

    # Slice all target zones upfront so we keep every cell crop thumbnail in Tab 3
    # and know exact total row count for accurate ETA reporting.
    zone_slices: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for z in target_zones:
        sliced_rows = slice_zone_rows(
            img_path,
            z,
            config.CROPS_DIR,
            sheet_id=sheet_id,
            zone_id=z["id"],
            skip_blank=skip_blank,
            ink_threshold=ink_threshold,
        )
        zone_slices.append((z, sliced_rows))

    total_zones = len(zone_slices)
    total_rows = sum(len(rows) for _, rows in zone_slices)
    done_rows = 0
    sheet_t0 = time.perf_counter()

    new_entries: list[dict[str, Any]] = []
    zone_logs: list[dict[str, Any]] = []

    try:
        if engine.name == "hybrid" and isinstance(engine, HybridLocalOCREngine):
            # Global Sheet-Wide Mini-Strip Batching:
            # Stage 1: Fast multi-core in-memory RapidOCR across ALL zones (progress 0% -> 60%)
            zone_expected_digits: list[int | None] = []
            zone_resolved_pairs: list[list[tuple[OCRResult, OCRResult]]] = []
            zone_fallback_errors: list[list[str]] = [[] for _ in zone_slices]
            uncertain_by_digits: dict[int | None, list[tuple[int, int]]] = {}

            for z_idx, (z, sliced_rows) in enumerate(zone_slices):
                if cancel_check is not None and cancel_check():
                    raise _OCRCancelledError()

                z_label = z.get("label") or z.get("category") or f"โซน {z_idx + 1}"
                _, cfg = resolve_category_rule(z["category"], rules_map)
                expected_digits = int(cfg["digits"]) if cfg and cfg.get("digits") else None
                zone_expected_digits.append(expected_digits)

                if progress_cb is not None:
                    stage1_done = int(round(done_rows * 0.6))
                    progress_cb(z_idx, total_zones, z_label, stage1_done, total_rows)

                zone_t0 = time.perf_counter()
                if sliced_rows:
                    rapid_pairs = _run_rapid_rows_parallel(
                        engine.rapid,
                        sliced_rows,
                        expected_digits=expected_digits,
                        cancel_check=cancel_check,
                    )
                    for r_idx, (num_res, price_res) in enumerate(rapid_pairs):
                        if engine.needs_vlm_fallback(
                            num_res, price_res, expected_digits=expected_digits
                        ):
                            uncertain_by_digits.setdefault(expected_digits, []).append(
                                (z_idx, r_idx)
                            )
                    zone_resolved_pairs.append(list(rapid_pairs))
                    done_rows += len(sliced_rows)
                else:
                    zone_resolved_pairs.append([])

                zone_elapsed = time.perf_counter() - zone_t0
                zone_num = int(z["zone_order"]) + 1 if z.get("zone_order") is not None else z_idx + 1
                print(
                    f"[OCR] Sheet #{sheet_id} Zone {zone_num} ({len(sliced_rows)} rows) "
                    f"via {engine.name} (RapidOCR): {zone_elapsed:.2f}s",
                    flush=True,
                )
                if progress_cb is not None:
                    stage1_done = int(round(done_rows * 0.6))
                    progress_cb(z_idx + 1, total_zones, z_label, stage1_done, total_rows)

            # Stage 2: Global Uncertain Pool — group by expected_digits, chunk into <= 6-row mini-strips
            global_chunks: list[tuple[int | None, int, list[tuple[int, int]]]] = []
            for exp_d, items in uncertain_by_digits.items():
                for chunk_idx, chunk_start in enumerate(
                    range(0, len(items), HYBRID_MINI_STRIP_MAX_ROWS)
                ):
                    global_chunks.append(
                        (
                            exp_d,
                            chunk_idx,
                            items[chunk_start : chunk_start + HYBRID_MINI_STRIP_MAX_ROWS],
                        )
                    )

            total_chunks = len(global_chunks)
            if total_chunks > 0:
                zone_crops_dir = config.CROPS_DIR / f"sheet_{sheet_id}"
                for c_pos, (exp_d, chunk_idx, chunk) in enumerate(global_chunks):
                    if cancel_check is not None and cancel_check():
                        raise _OCRCancelledError()

                    crop_pairs: list[tuple[Any, Any]] = []
                    for cz_idx, cr_idx in chunk:
                        crow = zone_slices[cz_idx][1][cr_idx]
                        num_src = crow.get("number_img")
                        if num_src is None:
                            num_src = crow["number_crop_path"]
                        price_src = crow.get("price_img")
                        if price_src is None:
                            price_src = crow["price_crop_path"]
                        crop_pairs.append((num_src, price_src))

                    digits_tag = "price" if exp_d is None else str(exp_d)
                    mini_strip_path = zone_crops_dir / f"global_mini_d{digits_tag}_{chunk_idx}.jpg"
                    save_uncertain_mini_strip(
                        crop_pairs,
                        mini_strip_path,
                        max_width=280,
                        row_height=44,
                    )
                    mini_num_predict = min(220, max(96, len(chunk) * 32))
                    chunk_t0 = time.perf_counter()
                    try:
                        chunk_rows = engine.ollama.recognize_zone_strip(
                            mini_strip_path,
                            expected_rows=len(chunk),
                            expected_digits=exp_d,
                            num_predict=mini_num_predict,
                        )
                    except Exception as exc:
                        err_msg = str(exc)
                        for cz_idx in {cz for cz, _ in chunk}:
                            zone_fallback_errors[cz_idx].append(err_msg)
                        chunk_rows = []

                    chunk_elapsed = time.perf_counter() - chunk_t0
                    print(
                        f"[OCR] Sheet #{sheet_id} Hybrid Global Mini-Strip "
                        f"({c_pos + 1}/{total_chunks}, {len(chunk)} rows, digits={digits_tag}): "
                        f"{chunk_elapsed:.2f}s",
                        flush=True,
                    )

                    # Map chunk output index back to exact (z_idx, r_idx) (prefer sr.row_index if valid)
                    assigned_local: set[int] = set()
                    for pos, sr in enumerate(chunk_rows):
                        local_idx: int | None = None
                        if (
                            isinstance(sr.row_index, int)
                            and 0 <= sr.row_index < len(chunk)
                            and sr.row_index not in assigned_local
                        ):
                            local_idx = sr.row_index
                        elif 0 <= pos < len(chunk) and pos not in assigned_local:
                            local_idx = pos
                        if local_idx is None:
                            continue
                        assigned_local.add(local_idx)
                        orig_z_idx, orig_r_idx = chunk[local_idx]
                        orig_num_res, orig_price_res = zone_resolved_pairs[orig_z_idx][orig_r_idx]

                        # Field-level merge: NEVER clobber a valid RapidOCR number or price.
                        num_wrong_len = (
                            exp_d is not None and len(orig_num_res.text) != int(exp_d)
                        )
                        num_needs_fallback = (
                            not orig_num_res.text
                            or not orig_num_res.text.isdigit()
                            or num_wrong_len
                            or orig_num_res.confidence < engine.conf_threshold
                        )
                        sr_num_valid = bool(sr.number and sr.number.isdigit())
                        sr_num_matches_len = (
                            exp_d is None or len(sr.number) == int(exp_d)
                        )
                        if num_needs_fallback and sr_num_valid and (
                            not orig_num_res.text or sr_num_matches_len
                        ):
                            merged_num_res = OCRResult(
                                text=sr.number,
                                raw_text=sr.raw_number,
                                confidence=sr.confidence,
                            )
                        else:
                            merged_num_res = orig_num_res

                        price_needs_fallback = (
                            not orig_price_res.text
                            or not orig_price_res.text.isdigit()
                            or int(orig_price_res.text) <= 0
                            or int(orig_price_res.text) % 5 != 0
                            or orig_price_res.confidence < engine.conf_threshold
                        )
                        sr_price_valid = bool(
                            sr.price and sr.price.isdigit() and int(sr.price) > 0
                        )
                        if price_needs_fallback and sr_price_valid:
                            merged_price_res = OCRResult(
                                text=sr.price,
                                raw_text=sr.raw_price,
                                confidence=sr.confidence,
                            )
                        else:
                            merged_price_res = orig_price_res

                        zone_resolved_pairs[orig_z_idx][orig_r_idx] = (
                            merged_num_res,
                            merged_price_res,
                        )

                    if progress_cb is not None:
                        stage2_done = int(
                            round(total_rows * (0.6 + 0.4 * ((c_pos + 1) / total_chunks)))
                        )
                        progress_cb(
                            total_zones,
                            total_zones,
                            f"Ollama VLM ({c_pos + 1}/{total_chunks})",
                            stage2_done,
                            total_rows,
                        )

            for z_idx, (z, sliced_rows) in enumerate(zone_slices):
                zone_raw_rows: list[dict[str, Any]] = []
                for row, (num_res, price_res) in zip(sliced_rows, zone_resolved_pairs[z_idx]):
                    entry_dict, raw_row = _build_entry_and_raw(z, row, num_res, price_res, rules_map)
                    new_entries.append(entry_dict)
                    zone_raw_rows.append(raw_row)
                zone_log_entry: dict[str, Any] = {
                    "zone_id": z["id"],
                    "category": z["category"],
                    "rows": zone_raw_rows,
                }
                if sliced_rows and zone_fallback_errors[z_idx]:
                    zone_log_entry["ollama_fallback_error"] = " | ".join(
                        zone_fallback_errors[z_idx]
                    )
                zone_logs.append(zone_log_entry)

            if progress_cb is not None:
                last_label = (
                    (zone_slices[-1][0].get("label") or zone_slices[-1][0].get("category") or "")
                    if zone_slices
                    else ""
                )
                progress_cb(total_zones, total_zones, last_label, total_rows, total_rows)
        else:
            for z_idx, (z, sliced_rows) in enumerate(zone_slices):
                if cancel_check is not None and cancel_check():
                    raise _OCRCancelledError()

                z_label = z.get("label") or z.get("category") or f"โซน {z_idx + 1}"
                _, cfg = resolve_category_rule(z["category"], rules_map)
                expected_digits = int(cfg["digits"]) if cfg and cfg.get("digits") else None
                zone_raw_rows = []

                if progress_cb is not None:
                    progress_cb(z_idx, total_zones, z_label, done_rows, total_rows)

                zone_t0 = time.perf_counter()
                if engine.name == "ollama" and sliced_rows:
                    # 10x-15x faster: one compact zone-strip VLM call per column pair
                    strip_path = config.CROPS_DIR / f"sheet_{sheet_id}" / f"zone_{z['id']}_strip.jpg"
                    save_zone_strip(img_path, z, strip_path)
                    strip_rows = engine.recognize_zone_strip(
                        strip_path,
                        expected_rows=len(sliced_rows),
                        expected_digits=expected_digits,
                    )
                    for r_idx, row in enumerate(sliced_rows):
                        if r_idx < len(strip_rows):
                            sr = strip_rows[r_idx]
                            num_res = OCRResult(
                                text=sr.number,
                                raw_text=sr.raw_number,
                                confidence=sr.confidence if sr.number else Decimal("0"),
                            )
                            price_res = OCRResult(
                                text=sr.price,
                                raw_text=sr.raw_price,
                                confidence=sr.confidence if sr.price else Decimal("0"),
                            )
                        else:
                            num_res = OCRResult(text="", raw_text="", confidence=Decimal("0"))
                            price_res = OCRResult(text="", raw_text="", confidence=Decimal("0"))
                        entry_dict, raw_row = _build_entry_and_raw(z, row, num_res, price_res, rules_map)
                        new_entries.append(entry_dict)
                        zone_raw_rows.append(raw_row)
                        done_rows += 1
                elif engine.name == "rapidocr" and sliced_rows:
                    def _on_row_done(n: int) -> None:
                        nonlocal done_rows
                        done_rows += n
                        if progress_cb is not None and (done_rows % 5 == 0 or done_rows == total_rows):
                            progress_cb(z_idx, total_zones, z_label, done_rows, total_rows)

                    rapid_pairs = _run_rapid_rows_parallel(
                        engine,
                        sliced_rows,
                        expected_digits=expected_digits,
                        on_row_done=_on_row_done,
                        cancel_check=cancel_check,
                    )
                    for row, (num_res, price_res) in zip(sliced_rows, rapid_pairs):
                        entry_dict, raw_row = _build_entry_and_raw(z, row, num_res, price_res, rules_map)
                        new_entries.append(entry_dict)
                        zone_raw_rows.append(raw_row)
                else:
                    for row in sliced_rows:
                        num_res, price_res = engine.recognize_zone_pair(
                            row["number_crop_path"],
                            row["price_crop_path"],
                            expected_digits=expected_digits,
                        )
                        entry_dict, raw_row = _build_entry_and_raw(z, row, num_res, price_res, rules_map)
                        new_entries.append(entry_dict)
                        zone_raw_rows.append(raw_row)
                        done_rows += 1
                        if progress_cb is not None and (done_rows % 5 == 0 or done_rows == total_rows):
                            progress_cb(z_idx, total_zones, z_label, done_rows, total_rows)

                zone_elapsed = time.perf_counter() - zone_t0
                zone_num = int(z["zone_order"]) + 1 if z.get("zone_order") is not None else z_idx + 1
                print(
                    f"[OCR] Sheet #{sheet_id} Zone {zone_num} ({len(sliced_rows)} rows) "
                    f"via {engine.name}: {zone_elapsed:.2f}s",
                    flush=True,
                )

                zone_logs.append(
                    {
                        "zone_id": z["id"],
                        "category": z["category"],
                        "rows": zone_raw_rows,
                    }
                )
                if progress_cb is not None:
                    progress_cb(z_idx + 1, total_zones, z_label, done_rows, total_rows)
    except OCREngineUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    sheet_elapsed = time.perf_counter() - sheet_t0
    print(
        f"[OCR] Sheet #{sheet_id} complete via {engine.name}: "
        f"{total_rows} rows in {sheet_elapsed:.2f}s",
        flush=True,
    )

    if only_zone_id is not None:
        saved_entries = db.replace_zone_entries(sheet_id, only_zone_id, new_entries)
        # Merge updated zone log into existing raw_ocr_json when available
        existing_log: dict[str, Any] = {"engine": sheet.get("ocr_engine") or engine.name, "zones": []}
        if sheet.get("raw_ocr_json"):
            try:
                parsed = json.loads(sheet["raw_ocr_json"])
                if isinstance(parsed, dict) and isinstance(parsed.get("zones"), list):
                    existing_log = parsed
            except json.JSONDecodeError:
                pass
        existing_zones = [
            zl for zl in existing_log.get("zones", []) if zl.get("zone_id") != only_zone_id
        ]
        existing_zones.extend(zone_logs)
        existing_log["zones"] = existing_zones
        next_status = sheet.get("status")
        if next_status in ("NEW", "ZONED"):
            next_status = "OCR_DONE"
        updated_sheet = db.update_sheet(
            sheet_id,
            ocr_engine=engine.name,
            raw_ocr_json=json.dumps(existing_log, ensure_ascii=False),
            status=next_status,
        )
        checksums = validate_sheet_checksums(
            all_zones, saved_entries, (updated_sheet or sheet).get("grand_total"), rules_map=rules_map
        )
        return {
            "sheet": _decorate_sheet(updated_sheet or sheet),
            "zone": target_zones[0],
            "engine": engine.name,
            "entry_count": len(new_entries),
            "entries": _decorate_entries_with_hints(saved_entries),
            "checksums": checksums,
        }

    saved_entries = db.replace_entries(sheet_id, new_entries)
    raw_log: dict[str, Any] = {"engine": engine.name, "zones": zone_logs}
    updated_sheet = db.update_sheet(
        sheet_id,
        ocr_engine=engine.name,
        raw_ocr_json=json.dumps(raw_log, ensure_ascii=False),
        status="OCR_DONE",
    )
    checksums = validate_sheet_checksums(
        all_zones, saved_entries, (updated_sheet or sheet).get("grand_total"), rules_map=rules_map
    )
    return {
        "sheet": _decorate_sheet(updated_sheet or sheet),
        "engine": engine.name,
        "entry_count": len(saved_entries),
        "entries": _decorate_entries_with_hints(saved_entries),
        "checksums": checksums,
    }


# ---------------------------------------------------------------------------
# App Factory (enables clean isolated pytest instances)
# ---------------------------------------------------------------------------
def create_app(
    *,
    db_path: Path | None = None,
    enable_watcher: bool | None = None,
) -> FastAPI:
    config.ensure_directories()
    active_db_path = db_path if db_path is not None else config.DB_PATH
    db = Database(active_db_path)
    watcher = InboxWatcher(
        db,
        inbox_dir=config.INBOX_DIR,
        sheets_dir=config.SHEETS_DIR,
        previews_dir=config.PREVIEWS_DIR,
        poll_interval=config.INBOX_POLL_INTERVAL_SECONDS,
    )
    should_watch = (not config.DISABLE_INBOX_WATCHER) if enable_watcher is None else enable_watcher

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        config.ensure_directories()
        db.init_db()
        try:
            if db.db_path.exists() and db.has_tables():
                default_backups = (config.BASE_DIR / "data" / "backups").resolve()
                if config.BACKUPS_DIR.resolve() != default_backups:
                    target_backups_dir = config.BACKUPS_DIR
                else:
                    target_backups_dir = db.db_path.resolve().parent / "backups"
                db.create_backup(target_backups_dir)
        except Exception as exc:
            logger.warning("Automatic startup SQLite backup skipped: %s", exc)
        if should_watch:
            watcher.start()
        try:
            yield
        finally:
            if should_watch:
                watcher.stop()

    app = FastAPI(
        title="Lotto Sheet OCR & Calculation System",
        version="0.2.0",
        description="Local LAN offline OCR, checksum verification, and immutable Thai lottery calculation API.",
        lifespan=lifespan,
    )
    app.state.db = db
    app.state.watcher = watcher
    app.state.ocr_jobs: dict[int, dict[str, Any]] = {}
    app.state.ocr_jobs_lock = threading.Lock()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Static mounts for lightweight Notebook previews, cell crops, and frontend UI
    app.mount("/previews", StaticFiles(directory=str(config.PREVIEWS_DIR)), name="previews")
    app.mount("/crops", StaticFiles(directory=str(config.CROPS_DIR)), name="crops")
    if config.FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(config.FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def root() -> Any:
        index_file = config.FRONTEND_DIR / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return {"message": "Lotto Sheet OCR API is running. Visit /docs for endpoints."}

    # ------------------------------------------------------------------
    # Health & System Info
    # ------------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": app.version}

    @app.get("/api/system/info")
    def system_info() -> dict[str, Any]:
        lan_ip = config.get_local_lan_ip()
        default_rule = db.get_rule_set(None)
        return {
            "lan_ip": lan_ip,
            "port": config.PORT,
            "lan_url": f"http://{lan_ip}:{config.PORT}",
            "default_ocr_engine": config.DEFAULT_OCR_ENGINE,
            "ollama_url": config.OLLAMA_BASE_URL,
            "ollama_model": config.OLLAMA_MODEL,
            "ollama_models": list_installed_ollama_models(config.OLLAMA_BASE_URL),
            "recommended_ollama_models": list(RECOMMENDED_OLLAMA_MODELS),
            "ollama_runtime": get_ollama_runtime_status(config.OLLAMA_BASE_URL),
            "ocr_engines": list_ocr_engines(),
            "default_rule_set_id": default_rule["id"] if default_rule else None,
            "directories": {
                "inbox": str(config.INBOX_DIR),
                "sheets": str(config.SHEETS_DIR),
                "previews": str(config.PREVIEWS_DIR),
                "crops": str(config.CROPS_DIR),
                "backups": str(config.BACKUPS_DIR),
                "db": str(db.db_path),
            },
        }

    @app.get("/api/system/backup")
    def download_system_backup() -> FileResponse:
        if not db.db_path.exists():
            raise HTTPException(status_code=404, detail="Database file not found.")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            db.export_online_backup_to(tmp_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"Failed to create database backup: {exc}") from exc
        return FileResponse(
            str(tmp_path),
            media_type="application/x-sqlite3",
            filename=f"lotto_backup_{stamp}.sqlite",
            background=BackgroundTask(lambda: tmp_path.unlink(missing_ok=True)),
        )

    @app.post("/api/system/cleanup-crops")
    def cleanup_orphan_crops() -> dict[str, int]:
        if not config.CROPS_DIR.exists():
            return {"removed_files": 0, "freed_bytes": 0}
        referenced: set[Path] = set()
        valid_sheet_ids: set[int] = set()
        with db.connect() as conn:
            for row in conn.execute("SELECT id FROM sheets").fetchall():
                valid_sheet_ids.add(int(row["id"]))
            for row in conn.execute(
                "SELECT number_crop_path, price_crop_path FROM sheet_entries"
            ).fetchall():
                for col in ("number_crop_path", "price_crop_path"):
                    val = row[col]
                    if val:
                        try:
                            referenced.add(Path(val).resolve())
                        except OSError:
                            pass

        removed_files = 0
        freed_bytes = 0
        for item in sorted(config.CROPS_DIR.rglob("*"), reverse=True):
            if item.is_file():
                try:
                    resolved = item.resolve()
                except OSError:
                    continue
                if resolved not in referenced:
                    try:
                        sz = item.stat().st_size
                        item.unlink(missing_ok=True)
                        removed_files += 1
                        freed_bytes += sz
                    except OSError:
                        pass
            elif item.is_dir() and item != config.CROPS_DIR:
                # Drop empty sheet_* folders (especially for removed sheet IDs)
                folder_is_orphan = False
                if item.name.startswith("sheet_"):
                    raw_id = item.name[len("sheet_") :]
                    if raw_id.isdigit() and int(raw_id) not in valid_sheet_ids:
                        folder_is_orphan = True
                try:
                    if not any(item.iterdir()) and (folder_is_orphan or item.parent == config.CROPS_DIR):
                        item.rmdir()
                except OSError:
                    pass

        return {"removed_files": removed_files, "freed_bytes": freed_bytes}

    @app.post("/api/inbox/scan")
    def trigger_inbox_scan() -> dict[str, Any]:
        imported = watcher.scan_inbox_once()
        return {"imported_count": len(imported), "sheets": [_decorate_sheet(s) for s in imported]}

    # ------------------------------------------------------------------
    # Direct Hardware Scanner (Windows WIA)
    # ------------------------------------------------------------------
    @app.get("/api/scanner/devices")
    def get_scanner_devices() -> dict[str, Any]:
        supported = is_wia_supported()
        devices = list_wia_scanners() if supported else []
        return {"supported": supported, "devices": devices}

    @app.post("/api/scanner/scan", status_code=201)
    def scan_hardware_sheet(payload: ScannerScanRequest | None = None) -> dict[str, Any]:
        req = payload or ScannerScanRequest()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        tmp_path = Path(tempfile.gettempdir()) / f"lotto_wia_scan_{stamp}.jpg"
        try:
            try:
                scan_from_wia(
                    tmp_path,
                    dpi=req.dpi,
                    color_mode=req.color_mode,
                    device_id=req.device_id,
                )
            except ScannerUnavailableError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            orig_filename = f"wia_scan_{stamp}.jpg"
            sheet = import_image_file(
                tmp_path,
                db=db,
                sheets_dir=config.SHEETS_DIR,
                previews_dir=config.PREVIEWS_DIR,
                original_filename=orig_filename,
                customer_name=req.customer_name.strip(),
                draw_period_id=req.draw_period_id,
                remove_source=True,
            )
            if req.grand_total is not None:
                updated = db.update_sheet(sheet["id"], grand_total=req.grand_total)
                if updated:
                    sheet = updated

            db.add_audit_log(
                "sheet",
                sheet["id"],
                "CREATE",
                f"Scanned sheet #{sheet['id']} directly via WIA ({req.dpi} DPI, {req.color_mode})",
                before=None,
                after={
                    "id": sheet["id"],
                    "original_filename": sheet["original_filename"],
                    "customer_name": sheet.get("customer_name") or "",
                    "draw_period_id": sheet.get("draw_period_id"),
                    "grand_total": sheet.get("grand_total"),
                    "source": "wia_scanner",
                    "dpi": req.dpi,
                    "color_mode": req.color_mode,
                },
            )
            return _decorate_sheet(sheet)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    # ------------------------------------------------------------------
    # Draw Periods & Restricted Numbers (เลขอั้น)
    # ------------------------------------------------------------------
    @app.get("/api/draws")
    def list_draws() -> list[dict[str, Any]]:
        return db.list_draws()

    @app.post("/api/draws", status_code=201)
    def create_draw(payload: DrawCreateRequest) -> dict[str, Any]:
        try:
            return db.create_draw(payload.draw_date, payload.label)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not create draw period: {exc}") from exc

    @app.get("/api/draws/{draw_id}")
    def get_draw(draw_id: int) -> dict[str, Any]:
        draw = db.get_draw(draw_id)
        if draw is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        return draw

    @app.get("/api/draws/{draw_id}/summary")
    def get_draw_summary(draw_id: int) -> dict[str, Any]:
        summary = db.get_draw_summary(draw_id)
        if summary is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        return summary

    @app.get("/api/draws/{draw_id}/exposure")
    def get_draw_exposure(draw_id: int) -> dict[str, Any]:
        exposure = db.get_draw_exposure(draw_id)
        if exposure is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        return exposure

    @app.post("/api/draws/{draw_id}/calculate-all")
    def batch_calculate_draw(draw_id: int) -> dict[str, Any]:
        draw = db.get_draw(draw_id)
        if draw is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")

        winning: WinningNumbers | None = None
        if any(draw.get(k) for k in ("prize_1st_last3", "prize_1st_last2", "prize_bottom_2")):
            winning = WinningNumbers(
                prize_1st_last3=draw.get("prize_1st_last3"),
                prize_1st_last2=draw.get("prize_1st_last2"),
                prize_bottom_2=draw.get("prize_bottom_2"),
            )
        restricted_rules = [RestrictedRule.from_dict(r) for r in draw.get("restricted_numbers", [])]

        draw_sheets = [
            s
            for s in db.list_sheets(include_deleted=False)
            if s.get("draw_period_id") == draw_id
        ]

        calculated_count = 0
        skipped_count = 0
        errors: list[dict[str, Any]] = []

        for sheet in draw_sheets:
            sid = int(sheet["id"])
            entries = db.list_entries(sid)
            non_blank_entries = [e for e in entries if not e.get("is_blank")]
            if not non_blank_entries:
                skipped_count += 1
                continue

            try:
                rule_set = _get_rules_for_sheet(db, sheet)
                split_mode = str(rule_set["odd_split_mode"]).upper()
                if split_mode not in VALID_ODD_SPLIT_MODES:
                    raise ValueError(f"Invalid odd_split_mode: {split_mode}")

                summary_obj = calculate_sheet(
                    entries=non_blank_entries,
                    rules_map=rule_set["rules"],
                    winning=winning,
                    restricted_numbers=restricted_rules,
                    odd_split_mode=split_mode,
                    rule_set_id=rule_set["id"],
                    rule_set_meta={
                        "id": rule_set["id"],
                        "name": rule_set["name"],
                        "version": rule_set["version"],
                    },
                )
                db.append_calculation_records(
                    sheet_id=sid,
                    draw_period_id=draw_id,
                    records=summary_obj.records,
                )
                db.update_sheet(sid, status="CALCULATED")
                calculated_count += 1
            except (ValueError, HTTPException) as exc:
                err_msg = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
                errors.append(
                    {
                        "sheet_id": sid,
                        "customer_name": sheet.get("customer_name") or "",
                        "error": err_msg,
                    }
                )

        draw_summary = db.get_draw_summary(draw_id)
        db.add_audit_log(
            "draw",
            draw_id,
            "BATCH_CALCULATE",
            f"Batch calculated draw {draw['draw_date']}: calculated={calculated_count}, skipped={skipped_count}, errors={len(errors)}",
            before=None,
            after={
                "draw_id": draw_id,
                "draw_date": draw["draw_date"],
                "calculated_count": calculated_count,
                "skipped_count": skipped_count,
                "error_count": len(errors),
                "total_gross": draw_summary["total_gross"] if draw_summary else "0",
                "total_payout": draw_summary["total_payout"] if draw_summary else "0",
                "winning_records": draw_summary["winning_records"] if draw_summary else 0,
            },
        )
        return {
            "draw_id": draw_id,
            "calculated_count": calculated_count,
            "skipped_count": skipped_count,
            "errors": errors,
            "summary": draw_summary,
        }

    @app.get("/api/draws/{draw_id}/export/xlsx")
    def export_draw_xlsx(draw_id: int) -> StreamingResponse:
        summary = db.get_draw_summary(draw_id)
        if summary is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")

        wb = openpyxl.Workbook()

        # Sheet 1: สรุปตามลูกค้า
        ws_cust = wb.active
        ws_cust.title = "สรุปตามลูกค้า"
        ws_cust.append(
            [
                "ลูกค้า",
                "จำนวนใบ",
                "ยอดซื้อรวม (Gross)",
                "ส่วนลดรวม (Discount)",
                "ยอดสุทธิที่ต้องเก็บ (Net Cost)",
                "จำนวนขาที่ถูก",
                "ยอดถูกรางวัลรวม (Payout)",
                "สุทธิลูกค้า (Payout - Net)",
                "สุทธิเจ้ามือ (Net - Payout)",
            ]
        )
        for c in summary.get("by_customer", []):
            ws_cust.append(
                [
                    c["customer_name"],
                    c["sheet_count"],
                    c["total_gross"],
                    c["total_discount"],
                    c["total_net_cost"],
                    c["winning_records"],
                    c["total_payout"],
                    c["customer_net_result"],
                    c["agent_net_result"],
                ]
            )

        # Sheet 2: สรุปแยกตามใบ
        ws_sheet = wb.create_sheet("สรุปแยกตามใบ")
        ws_sheet.append(
            [
                "รหัสใบ (Sheet ID)",
                "ลูกค้า",
                "สถานะ",
                "ยอดซื้อ (Gross)",
                "ส่วนลด (Discount)",
                "ยอดสุทธิ (Net Cost)",
                "จำนวนขาที่ถูก",
                "เลขที่ถูกรางวัล",
                "ยอดถูกรางวัล (Payout)",
                "สุทธิลูกค้า (Payout - Net)",
            ]
        )
        for s in summary.get("by_sheet", []):
            cust_label = str(s.get("customer_name") or "").strip() or "ไม่ระบุชื่อ"
            winners_summary = ", ".join(
                f"{w['category']} {w['number']} ({fmt_money(to_decimal(w['payout_amount']))})"
                for w in s.get("winners", [])
            )
            ws_sheet.append(
                [
                    s["sheet_id"],
                    cust_label,
                    s["status"],
                    s["gross"],
                    s["discount"],
                    s["net_cost"],
                    s["winning_records"],
                    winners_summary,
                    s["payout"],
                    s["customer_net_result"],
                ]
            )

        # Sheet 3: รายการถูกรางวัล
        ws_win = wb.create_sheet("รายการถูกรางวัล")
        ws_win.append(
            [
                "รหัสใบ (Sheet ID)",
                "ลูกค้า",
                "ประเภท",
                "เลขที่ออก/ถูก",
                "ยอดแทง (Bet Amount)",
                "สูตรคำนวณ",
                "เงินรางวัล (Payout)",
            ]
        )
        for w in summary.get("all_winners", []):
            ws_win.append(
                [
                    w["sheet_id"],
                    w["customer_name"],
                    w["category"],
                    w["number"],
                    w["base_amount"],
                    w["formula_text"],
                    w["payout_amount"],
                ]
            )

        # Sheet 4: ยอดรวมแยกตามเลข
        exposure = db.get_draw_exposure(draw_id) or {"items": []}
        ws_exp = wb.create_sheet("ยอดรวมแยกตามเลข")
        ws_exp.append(
            [
                "ประเภท",
                "ตัวเลข",
                "จำนวนใบ",
                "ลูกค้า",
                "ยอดซื้อรวม",
                "อัตราจ่าย",
                "เลขอั้น",
                "ยอดเสี่ยงจ่ายสูงสุด",
            ]
        )
        for item in exposure.get("items", []):
            ws_exp.append(
                [
                    item["category"],
                    item["number"],
                    item["sheet_count"],
                    ", ".join(item.get("customers", [])),
                    item["total_bet"],
                    item["payout_rate"],
                    "ใช่" if item["is_restricted"] else "ไม่",
                    item["potential_payout"],
                ]
            )

        # Keep reasonable column widths for Thai readability in Excel
        for ws in (ws_cust, ws_sheet, ws_win, ws_exp):
            for col_cells in ws.columns:
                max_len = 0
                col_letter = col_cells[0].column_letter
                for cell in col_cells:
                    val_len = len(str(cell.value)) if cell.value is not None else 0
                    if val_len > max_len:
                        max_len = val_len
                ws.column_dimensions[col_letter].width = min(48, max(12, max_len + 4))

        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        draw_date = str(summary["draw"].get("draw_date") or draw_id).replace(" ", "_")
        filename = f"draw_{draw_id}_{draw_date}_settlement.xlsx"
        return StreamingResponse(
            out,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.put("/api/draws/{draw_id}/winning")
    def set_draw_winning(draw_id: int, payload: WinningUpdateRequest) -> dict[str, Any]:
        for field_name, val, expected_len in (
            ("prize_1st_last3", payload.prize_1st_last3, 3),
            ("prize_1st_last2", payload.prize_1st_last2, 2),
            ("prize_bottom_2", payload.prize_bottom_2, 2),
        ):
            if val is not None and val != "":
                if not val.isdigit() or len(val) != expected_len:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{field_name} must be exactly {expected_len} digits.",
                    )
        before_draw = db.get_draw(draw_id)
        if before_draw is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        updated = db.set_draw_winning(
            draw_id,
            prize_1st_last3=payload.prize_1st_last3,
            prize_1st_last2=payload.prize_1st_last2,
            prize_bottom_2=payload.prize_bottom_2,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        db.add_audit_log(
            "draw",
            draw_id,
            "UPDATE",
            f"Updated winning numbers for draw {updated['draw_date']}: "
            f"3บน={updated.get('prize_1st_last3') or '-'}, "
            f"2บน={updated.get('prize_1st_last2') or '-'}, "
            f"2ล่าง={updated.get('prize_bottom_2') or '-'}",
            before={
                k: before_draw.get(k)
                for k in ("prize_1st_last3", "prize_1st_last2", "prize_bottom_2", "status")
            },
            after={
                k: updated.get(k)
                for k in ("prize_1st_last3", "prize_1st_last2", "prize_bottom_2", "status")
            },
        )
        return updated

    @app.delete("/api/draws/{draw_id}")
    def delete_draw(draw_id: int) -> dict[str, Any]:
        deleted = db.delete_draw(draw_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        return {"deleted": True, "draw_id": draw_id}

    @app.get("/api/draws/{draw_id}/restricted")
    def list_restricted(draw_id: int) -> list[dict[str, Any]]:
        if db.get_draw(draw_id) is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        return db.list_restricted(draw_id)

    @app.post("/api/draws/{draw_id}/restricted", status_code=201)
    def add_restricted(draw_id: int, payload: RestrictedUpsertRequest) -> dict[str, Any]:
        if db.get_draw(draw_id) is None:
            raise HTTPException(status_code=404, detail="Draw period not found.")
        if not payload.number.isdigit():
            raise HTTPException(status_code=400, detail="Restricted number must contain digits only.")
        try:
            factor = str(normalize_decimal(to_decimal(payload.payout_factor)))
            custom = (
                str(normalize_decimal(to_decimal(payload.custom_payout_rate)))
                if payload.custom_payout_rate not in (None, "")
                else None
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return db.upsert_restricted(
            draw_id,
            category=payload.category,
            number=payload.number,
            payout_factor=factor,
            custom_payout_rate=custom,
            note=payload.note,
        )

    @app.delete("/api/draws/{draw_id}/restricted/{restricted_id}")
    def delete_restricted(draw_id: int, restricted_id: int) -> dict[str, Any]:
        if not db.delete_restricted(draw_id, restricted_id):
            raise HTTPException(status_code=404, detail="Restricted number entry not found.")
        return {"deleted": True, "id": restricted_id}

    # ------------------------------------------------------------------
    # Rule Sets
    # ------------------------------------------------------------------
    @app.get("/api/rules")
    def list_rules() -> list[dict[str, Any]]:
        return db.list_rule_sets()

    @app.get("/api/rules/{rule_set_id}")
    def get_rule(rule_set_id: int) -> dict[str, Any]:
        rule = db.get_rule_set(rule_set_id)
        if rule is None:
            raise HTTPException(status_code=404, detail="Rule set not found.")
        return rule

    @app.post("/api/rules", status_code=201)
    def create_rule(payload: RuleSetCreateRequest) -> dict[str, Any]:
        if payload.odd_split_mode.upper() not in VALID_ODD_SPLIT_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"odd_split_mode must be one of {VALID_ODD_SPLIT_MODES}",
            )
        return db.create_rule_set(
            name=payload.name,
            rules=payload.rules,
            odd_split_mode=payload.odd_split_mode,
            is_default=payload.is_default,
            description=payload.description,
        )

    @app.put("/api/rules/{rule_set_id}")
    def update_rule(rule_set_id: int, payload: RuleSetUpdateRequest) -> dict[str, Any]:
        if payload.odd_split_mode and payload.odd_split_mode.upper() not in VALID_ODD_SPLIT_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"odd_split_mode must be one of {VALID_ODD_SPLIT_MODES}",
            )
        before_rule = db.get_rule_set(rule_set_id)
        if before_rule is None:
            raise HTTPException(status_code=404, detail="Rule set not found.")
        updated = db.update_rule_set(
            rule_set_id,
            name=payload.name,
            rules=payload.rules,
            odd_split_mode=payload.odd_split_mode,
            is_default=payload.is_default,
            description=payload.description,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Rule set not found.")
        db.add_audit_log(
            "rule_set",
            rule_set_id,
            "UPDATE",
            f"Updated rule set '{updated['name']}' (v{before_rule['version']} -> v{updated['version']})",
            before=before_rule,
            after=updated,
        )
        return updated

    # ------------------------------------------------------------------
    # Sheets & Upload
    # ------------------------------------------------------------------
    @app.get("/api/sheets")
    def list_sheets(
        status: str | None = Query(default=None),
        include_deleted: bool = Query(default=False),
    ) -> list[dict[str, Any]]:
        return [
            _decorate_sheet(s)
            for s in db.list_sheets(status=status, include_deleted=include_deleted)
        ]

    @app.post("/api/sheets/upload", status_code=201)
    async def upload_sheet(
        file: UploadFile = File(...),
        customer_name: str = Form(default=""),
        draw_period_id: int | None = Form(default=None),
        grand_total: int | None = Form(default=None),
    ) -> dict[str, Any]:
        filename = file.filename or "sheet.jpg"
        ext = Path(filename).suffix.lower()
        if ext not in config.SUPPORTED_IMAGE_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file extension {ext!r}. Allowed: {sorted(config.SUPPORTED_IMAGE_EXTENSIONS)}",
            )
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)

        try:
            sheet = import_image_file(
                tmp_path,
                db=db,
                sheets_dir=config.SHEETS_DIR,
                previews_dir=config.PREVIEWS_DIR,
                original_filename=filename,
                customer_name=customer_name,
                draw_period_id=draw_period_id,
                remove_source=True,
            )
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        if grand_total is not None:
            updated = db.update_sheet(sheet["id"], grand_total=grand_total)
            if updated:
                sheet = updated
        return _decorate_sheet(sheet)

    @app.get("/api/sheets/{sheet_id}")
    def get_sheet_detail(sheet_id: int) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        zones = db.list_zones(sheet_id)
        entries = _decorate_entries_with_hints(db.list_entries(sheet_id))
        rule_set = _get_rules_for_sheet(db, sheet)
        checksums = validate_sheet_checksums(
            zones, entries, sheet.get("grand_total"), rules_map=rule_set["rules"]
        )
        latest_calcs = db.list_calculation_records(sheet_id, latest_only=True)
        return {
            "sheet": _decorate_sheet(sheet),
            "zones": zones,
            "entries": entries,
            "checksums": checksums,
            "rule_set": rule_set,
            "latest_calculations": latest_calcs,
        }

    @app.patch("/api/sheets/{sheet_id}")
    def patch_sheet(sheet_id: int, payload: SheetPatchRequest) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        updates = payload.model_dump(exclude_unset=True)
        updated = db.update_sheet(sheet_id, **updates)
        assert updated is not None
        if updates:
            changed_fields = [k for k in updates if sheet.get(k) != updated.get(k)]
            if changed_fields:
                db.add_audit_log(
                    "sheet",
                    sheet_id,
                    "UPDATE",
                    f"Updated sheet #{sheet_id} fields: {', '.join(changed_fields)}",
                    before={k: sheet.get(k) for k in changed_fields},
                    after={k: updated.get(k) for k in changed_fields},
                )
        return _decorate_sheet(updated)

    @app.delete("/api/sheets/{sheet_id}")
    def delete_sheet(sheet_id: int, reason: str = Query(default="")) -> dict[str, Any]:
        deleted = db.soft_delete_sheet(sheet_id, reason=reason)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        return {"deleted": True, "sheet_id": sheet_id}

    @app.post("/api/sheets/{sheet_id}/restore")
    def restore_sheet(sheet_id: int) -> dict[str, Any]:
        restored = db.restore_sheet(sheet_id)
        if restored is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        return _decorate_sheet(restored)

    @app.post("/api/sheets/{sheet_id}/rotate")
    def rotate_sheet(sheet_id: int, payload: RotateSheetRequest) -> dict[str, Any]:
        if payload.angle not in (90, 180, 270):
            raise HTTPException(status_code=400, detail="angle must be 90, 180, or 270.")
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        img_path = Path(sheet["stored_path"])
        if not img_path.exists():
            raise HTTPException(status_code=404, detail="Stored sheet image file is missing.")
        rot = rotate_sheet_90(
            img_path,
            config.PREVIEWS_DIR,
            angle=payload.angle,
            sheet_id=sheet_id,
            max_width=config.PREVIEW_MAX_WIDTH,
            jpeg_quality=config.PREVIEW_JPEG_QUALITY,
        )
        updated = db.update_sheet(
            sheet_id,
            image_width=rot["width"],
            image_height=rot["height"],
            preview_path=rot["preview_path"],
        )
        assert updated is not None
        db.add_audit_log(
            "sheet",
            sheet_id,
            "UPDATE",
            f"Rotated sheet #{sheet_id} by {payload.angle}° ({sheet.get('image_width')}x{sheet.get('image_height')} -> {rot['width']}x{rot['height']})",
            before={
                "image_width": sheet.get("image_width"),
                "image_height": sheet.get("image_height"),
            },
            after={
                "image_width": rot["width"],
                "image_height": rot["height"],
                "angle": payload.angle,
            },
        )
        return _decorate_sheet(updated, cache_bust=int(time.time() * 1000))

    # ------------------------------------------------------------------
    # Grid Detection & Interactive Zone Mapping
    # ------------------------------------------------------------------
    @app.get("/api/sheets/{sheet_id}/grid")
    def get_sheet_grid(sheet_id: int) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        img_path = Path(sheet["stored_path"])
        if not img_path.exists():
            raise HTTPException(status_code=404, detail="Stored sheet image file is missing.")
        return detect_grid(img_path)

    @app.get("/api/sheets/{sheet_id}/zones")
    def get_zones(sheet_id: int) -> list[dict[str, Any]]:
        if db.get_sheet(sheet_id) is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        return db.list_zones(sheet_id)

    @app.post("/api/sheets/{sheet_id}/zones")
    def save_zones(sheet_id: int, payload: ZonesSaveRequest) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        rule_set = _get_rules_for_sheet(db, sheet)
        zone_dicts: list[dict[str, Any]] = []
        for idx, item in enumerate(payload.zones):
            canonical, cfg = resolve_category_rule(item.category, rule_set["rules"])
            if cfg is None or canonical is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown category {item.category!r} for rule set '{rule_set['name']}'.",
                )
            d = item.model_dump()
            d["zone_order"] = item.zone_order if item.zone_order is not None else idx
            d["category"] = canonical
            zone_dicts.append(d)
        saved = db.replace_zones(sheet_id, zone_dicts)
        return {"sheet_id": sheet_id, "zones": saved}

    @app.post("/api/sheets/{sheet_id}/zones/copy-from/{source_sheet_id}")
    def copy_zones_from_sheet(sheet_id: int, source_sheet_id: int) -> dict[str, Any]:
        if db.get_sheet(sheet_id) is None or db.get_sheet(source_sheet_id) is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        src_zones = db.list_zones(source_sheet_id)
        copied = [
            {
                "zone_order": z["zone_order"],
                "label": z["label"],
                "category": z["category"],
                "x": z["x"],
                "y": z["y"],
                "w": z["w"],
                "h": z["h"],
                "split_ratio": z["split_ratio"],
                "expected_subtotal": None,  # Reset subtotals for the new sheet
                "row_count_hint": z["row_count_hint"],
                "mode": z["mode"],
            }
            for z in src_zones
        ]
        saved = db.replace_zones(sheet_id, copied)
        return {"sheet_id": sheet_id, "copied_from": source_sheet_id, "zones": saved}

    @app.patch("/api/sheets/{sheet_id}/zones/{zone_id}")
    def patch_zone(sheet_id: int, zone_id: int, payload: ZonePatchRequest) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        before_zone = db.get_zone(sheet_id, zone_id)
        if before_zone is None:
            raise HTTPException(status_code=404, detail="Zone not found.")

        updates = payload.model_dump(exclude_unset=True)
        rule_set = _get_rules_for_sheet(db, sheet)
        if "category" in updates and updates["category"] is not None:
            canonical, cfg = resolve_category_rule(updates["category"], rule_set["rules"])
            if cfg is None or canonical is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown category {updates['category']!r} for rule set '{rule_set['name']}'.",
                )
            updates["category"] = canonical

        updated_zone = db.update_zone(sheet_id, zone_id, **updates)
        if updated_zone is None:
            raise HTTPException(status_code=404, detail="Zone not found.")

        changed = [k for k in updates if before_zone.get(k) != updated_zone.get(k)]
        if changed:
            db.add_audit_log(
                "zone",
                zone_id,
                "UPDATE",
                f"Updated zone #{zone_id} on sheet #{sheet_id}: {', '.join(changed)}",
                before={k: before_zone.get(k) for k in changed},
                after={k: updated_zone.get(k) for k in changed},
            )

        zones = db.list_zones(sheet_id)
        entries = db.list_entries(sheet_id)
        checksums = validate_sheet_checksums(
            zones, entries, sheet.get("grand_total"), rules_map=rule_set["rules"]
        )
        return {"zone": updated_zone, "checksums": checksums}

    @app.post("/api/sheets/{sheet_id}/zones/{zone_id}/ocr")
    def run_single_zone_ocr(
        sheet_id: int, zone_id: int, payload: OCRRunRequest | None = None
    ) -> dict[str, Any]:
        req = payload or OCRRunRequest()
        return _execute_sheet_ocr(
            db,
            sheet_id,
            req.engine,
            skip_blank=req.skip_blank,
            ink_threshold=req.ink_threshold,
            only_zone_id=zone_id,
            ollama_model=req.ollama_model,
        )

    # ------------------------------------------------------------------
    # Local OCR Execution (Sync + Background Job Progress/ETA)
    # ------------------------------------------------------------------
    @app.post("/api/sheets/{sheet_id}/ocr")
    def run_sheet_ocr(sheet_id: int, payload: OCRRunRequest) -> dict[str, Any]:
        return _execute_sheet_ocr(
            db,
            sheet_id,
            payload.engine,
            skip_blank=payload.skip_blank,
            ink_threshold=payload.ink_threshold,
            ollama_model=payload.ollama_model,
        )

    @app.post("/api/sheets/{sheet_id}/ocr/start")
    def start_sheet_ocr(sheet_id: int, payload: OCRRunRequest) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        zones = db.list_zones(sheet_id)
        if not zones:
            raise HTTPException(
                status_code=400, detail="Define at least one category zone before running OCR."
            )
        img_path = Path(sheet["stored_path"])
        if not img_path.exists():
            raise HTTPException(status_code=404, detail="Stored sheet image file is missing.")

        try:
            engine = get_ocr_engine(payload.engine, ollama_model=payload.ollama_model)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        available, status_msg = engine.is_available()
        if not available:
            raise HTTPException(status_code=503, detail=status_msg)

        with app.state.ocr_jobs_lock:
            existing = app.state.ocr_jobs.get(sheet_id)
            if existing and existing.get("status") == "running":
                return {
                    "job_id": existing["job_id"],
                    "status": "running",
                    "total_zones": existing["total_zones"],
                }

            job_id = str(uuid.uuid4())
            started_at = time.monotonic()
            app.state.ocr_jobs[sheet_id] = {
                "job_id": job_id,
                "status": "running",
                "cancel_requested": False,
                "done_zones": 0,
                "total_zones": len(zones),
                "done_rows": 0,
                "total_rows": 0,
                "current_zone_label": zones[0].get("label") or zones[0].get("category") or "",
                "percent": 0,
                "started_at": started_at,
                "finished_at": None,
                "error": None,
                "result": None,
            }

        def _cancel_check() -> bool:
            with app.state.ocr_jobs_lock:
                job = app.state.ocr_jobs.get(sheet_id)
                if not job or job.get("job_id") != job_id:
                    return True
                return bool(job.get("cancel_requested", False))

        def _progress_cb(
            done_zones: int, total_zones: int, zone_label: str, done_rows: int, total_rows: int
        ) -> None:
            with app.state.ocr_jobs_lock:
                job = app.state.ocr_jobs.get(sheet_id)
                if not job or job.get("job_id") != job_id:
                    return
                job["done_zones"] = done_zones
                job["total_zones"] = total_zones
                job["done_rows"] = done_rows
                job["total_rows"] = total_rows
                job["current_zone_label"] = zone_label
                if total_rows > 0:
                    job["percent"] = min(99, int(round((done_rows / total_rows) * 100)))
                elif total_zones > 0:
                    job["percent"] = min(99, int(round((done_zones / total_zones) * 100)))

        def _worker() -> None:
            try:
                result = _execute_sheet_ocr(
                    db,
                    sheet_id,
                    payload.engine,
                    skip_blank=payload.skip_blank,
                    ink_threshold=payload.ink_threshold,
                    progress_cb=_progress_cb,
                    cancel_check=_cancel_check,
                    ollama_model=payload.ollama_model,
                )
                with app.state.ocr_jobs_lock:
                    job = app.state.ocr_jobs.get(sheet_id)
                    if job and job.get("job_id") == job_id:
                        if job.get("cancel_requested"):
                            job["status"] = "cancelled"
                            job["finished_at"] = time.monotonic()
                            job["error"] = None
                        else:
                            job["status"] = "done"
                            job["done_zones"] = job["total_zones"]
                            job["percent"] = 100
                            job["finished_at"] = time.monotonic()
                            job["result"] = result
            except _OCRCancelledError:
                with app.state.ocr_jobs_lock:
                    job = app.state.ocr_jobs.get(sheet_id)
                    if job and job.get("job_id") == job_id:
                        job["status"] = "cancelled"
                        job["finished_at"] = time.monotonic()
                        job["error"] = None
            except HTTPException as exc:
                with app.state.ocr_jobs_lock:
                    job = app.state.ocr_jobs.get(sheet_id)
                    if job and job.get("job_id") == job_id:
                        job["status"] = "error"
                        job["finished_at"] = time.monotonic()
                        job["error"] = str(exc.detail)
            except Exception as exc:
                with app.state.ocr_jobs_lock:
                    job = app.state.ocr_jobs.get(sheet_id)
                    if job and job.get("job_id") == job_id:
                        job["status"] = "error"
                        job["finished_at"] = time.monotonic()
                        job["error"] = str(exc)

        thread = threading.Thread(target=_worker, name=f"ocr-job-{sheet_id}", daemon=True)
        thread.start()
        return {"job_id": job_id, "status": "running", "total_zones": len(zones)}

    @app.post("/api/sheets/{sheet_id}/ocr/cancel")
    def cancel_sheet_ocr(sheet_id: int) -> dict[str, Any]:
        with app.state.ocr_jobs_lock:
            job = app.state.ocr_jobs.get(sheet_id)
            if not job:
                return {"sheet_id": sheet_id, "status": "idle", "cancelled": False}
            if job.get("status") != "running":
                return {
                    "sheet_id": sheet_id,
                    "job_id": job.get("job_id"),
                    "status": job.get("status"),
                    "cancelled": False,
                }
            job["cancel_requested"] = True
            return {
                "sheet_id": sheet_id,
                "job_id": job.get("job_id"),
                "status": "cancelling",
                "cancelled": True,
            }

    @app.get("/api/sheets/{sheet_id}/ocr/status")
    def get_sheet_ocr_status(sheet_id: int) -> dict[str, Any]:
        with app.state.ocr_jobs_lock:
            job = app.state.ocr_jobs.get(sheet_id)
            if not job:
                return {
                    "status": "idle",
                    "cancel_requested": False,
                    "done_zones": 0,
                    "total_zones": 0,
                    "current_zone_label": "",
                    "percent": 0,
                    "elapsed_seconds": 0.0,
                    "eta_seconds": None,
                    "error": None,
                    "result": None,
                }
            end_ts = job["finished_at"] if job["finished_at"] is not None else time.monotonic()
            elapsed = max(0.0, end_ts - job["started_at"])
            status = job["status"]
            done_zones = int(job["done_zones"])
            total_zones = int(job["total_zones"])
            done_rows = int(job.get("done_rows", 0))
            total_rows = int(job.get("total_rows", 0))

            eta: float | None = None
            if status == "running":
                if done_zones > 0 and total_zones > done_zones:
                    eta = round((elapsed / done_zones) * (total_zones - done_zones), 1)
                elif done_rows > 0 and total_rows > done_rows:
                    eta = round((elapsed / done_rows) * (total_rows - done_rows), 1)
            elif status == "done":
                eta = 0.0

            return {
                "job_id": job["job_id"],
                "status": status,
                "cancel_requested": bool(job.get("cancel_requested", False)),
                "done_zones": done_zones,
                "total_zones": total_zones,
                "current_zone_label": job["current_zone_label"],
                "percent": int(job["percent"]),
                "elapsed_seconds": round(elapsed, 2),
                "eta_seconds": eta,
                "error": job["error"],
                "result": job["result"],
            }

    # ------------------------------------------------------------------
    # Entries & Verification
    # ------------------------------------------------------------------
    @app.get("/api/sheets/{sheet_id}/entries")
    def get_entries(sheet_id: int) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        zones = db.list_zones(sheet_id)
        entries = db.list_entries(sheet_id)
        rule_set = _get_rules_for_sheet(db, sheet)
        checksums = validate_sheet_checksums(
            zones, entries, sheet.get("grand_total"), rules_map=rule_set["rules"]
        )
        return {
            "entries": _decorate_entries_with_hints(entries),
            "checksums": checksums,
        }

    @app.put("/api/sheets/{sheet_id}/entries")
    def update_entries(sheet_id: int, payload: EntriesBatchUpdateRequest) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        zones = db.list_zones(sheet_id)
        updates = [item.model_dump(exclude_unset=True) for item in payload.entries]
        for u in updates:
            if u.get("id") is None and (u.get("zone_id") is None or not u.get("category")):
                raise HTTPException(
                    status_code=400,
                    detail="New manual entries require both zone_id and category.",
                )
        before_by_id = {e["id"]: e for e in db.list_entries(sheet_id)}
        updated_entries = db.update_entries_batch(sheet_id, updates)
        after_by_id = {e["id"]: e for e in updated_entries}

        tracked_fields = ("verified_number", "verified_price", "category", "is_blank", "is_verified")
        changed_before: list[dict[str, Any]] = []
        changed_after: list[dict[str, Any]] = []
        for eid, after_row in after_by_id.items():
            before_row = before_by_id.get(eid)
            if before_row is None:
                changed_after.append(
                    {
                        "id": eid,
                        "action": "ADDED",
                        "zone_id": after_row.get("zone_id"),
                        "category": after_row.get("category"),
                        "verified_number": after_row.get("verified_number"),
                        "verified_price": after_row.get("verified_price"),
                        "is_blank": after_row.get("is_blank"),
                    }
                )
            elif any(before_row.get(f) != after_row.get(f) for f in tracked_fields):
                changed_before.append(
                    {"id": eid, **{f: before_row.get(f) for f in tracked_fields}}
                )
                changed_after.append(
                    {"id": eid, **{f: after_row.get(f) for f in tracked_fields}}
                )

        if changed_before or changed_after:
            added_cnt = sum(1 for r in changed_after if r.get("action") == "ADDED")
            updated_cnt = len(changed_before)
            parts: list[str] = []
            if updated_cnt:
                parts.append(f"updated {updated_cnt}")
            if added_cnt:
                parts.append(f"added {added_cnt}")
            db.add_audit_log(
                "entry",
                sheet_id,
                "UPDATE",
                f"Entries modified on sheet #{sheet_id}: {', '.join(parts)}",
                before=changed_before or None,
                after=changed_after or None,
            )

        rule_set = _get_rules_for_sheet(db, sheet)
        checksums = validate_sheet_checksums(
            zones, updated_entries, sheet.get("grand_total"), rules_map=rule_set["rules"]
        )
        return {
            "entries": _decorate_entries_with_hints(updated_entries),
            "checksums": checksums,
        }

    @app.delete("/api/sheets/{sheet_id}/entries/{entry_id}")
    def delete_entry(sheet_id: int, entry_id: int) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        deleted = db.delete_entry(sheet_id, entry_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Entry not found.")
        zones = db.list_zones(sheet_id)
        entries = db.list_entries(sheet_id)
        rule_set = _get_rules_for_sheet(db, sheet)
        checksums = validate_sheet_checksums(
            zones, entries, sheet.get("grand_total"), rules_map=rule_set["rules"]
        )
        return {
            "entries": _decorate_entries_with_hints(entries),
            "checksums": checksums,
        }

    @app.post("/api/sheets/{sheet_id}/verify")
    def verify_sheet(sheet_id: int, payload: VerifySheetRequest) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        zones = db.list_zones(sheet_id)
        entries = db.list_entries(sheet_id)
        rule_set = _get_rules_for_sheet(db, sheet)
        checksums = validate_sheet_checksums(
            zones, entries, sheet.get("grand_total"), rules_map=rule_set["rules"]
        )
        if not checksums["is_valid"]:
            if not (payload.force and payload.override_note.strip()):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "Checksum validation failed. Fix errors or set force=true with an override_note.",
                        "checksums": checksums,
                    },
                )
        note = payload.override_note.strip() or None
        updated = db.update_sheet(
            sheet_id,
            status="VERIFIED",
            override_note=note,
        )
        forced_tag = " (forced override)" if not checksums["is_valid"] and payload.force else ""
        note_tag = f": {note}" if note else ""
        db.add_audit_log(
            "sheet",
            sheet_id,
            "VERIFY",
            f"Verified sheet #{sheet_id}{forced_tag}{note_tag}",
            before={"status": sheet.get("status"), "override_note": sheet.get("override_note")},
            after={
                "status": "VERIFIED",
                "override_note": note,
                "force": bool(payload.force),
                "checksum_valid": bool(checksums["is_valid"]),
                "error_count": checksums.get("error_count", 0),
            },
        )
        return {"sheet": _decorate_sheet(updated or sheet), "checksums": checksums}

    # ------------------------------------------------------------------
    # Calculation & Immutable Audit Log
    # ------------------------------------------------------------------
    @app.post("/api/sheets/{sheet_id}/calculate")
    def calculate_sheet_endpoint(
        sheet_id: int, payload: CalculateSheetRequest | None = None
    ) -> dict[str, Any]:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        req = payload or CalculateSheetRequest()
        rule_set = _get_rules_for_sheet(db, sheet, override_rule_set_id=req.rule_set_id)
        split_mode = (req.odd_split_mode or rule_set["odd_split_mode"]).upper()
        if split_mode not in VALID_ODD_SPLIT_MODES:
            raise HTTPException(status_code=400, detail=f"Invalid odd_split_mode: {split_mode}")

        draw_id = req.draw_period_id if req.draw_period_id is not None else sheet.get("draw_period_id")
        winning: WinningNumbers | None = None
        restricted_rules: list[RestrictedRule] = []
        if draw_id is not None:
            draw = db.get_draw(draw_id)
            if draw is None:
                raise HTTPException(status_code=404, detail=f"Draw period {draw_id} not found.")
            if any(draw.get(k) for k in ("prize_1st_last3", "prize_1st_last2", "prize_bottom_2")):
                winning = WinningNumbers(
                    prize_1st_last3=draw.get("prize_1st_last3"),
                    prize_1st_last2=draw.get("prize_1st_last2"),
                    prize_bottom_2=draw.get("prize_bottom_2"),
                )
            restricted_rules = [RestrictedRule.from_dict(r) for r in draw.get("restricted_numbers", [])]

        entries = db.list_entries(sheet_id)
        if not entries:
            raise HTTPException(status_code=400, detail="Sheet has no entries to calculate.")

        try:
            summary = calculate_sheet(
                entries=entries,
                rules_map=rule_set["rules"],
                winning=winning,
                restricted_numbers=restricted_rules,
                odd_split_mode=split_mode,
                rule_set_id=rule_set["id"],
                rule_set_meta={"id": rule_set["id"], "name": rule_set["name"], "version": rule_set["version"]},
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        batch_id = db.append_calculation_records(
            sheet_id=sheet_id,
            draw_period_id=draw_id,
            records=summary.records,
        )
        updated_sheet = db.update_sheet(sheet_id, status="CALCULATED")
        summary_dict = summary.to_dict()
        db.add_audit_log(
            "sheet",
            sheet_id,
            "CALCULATE",
            f"Calculated sheet #{sheet_id} (batch {batch_id[:8]}): gross={summary_dict['total_gross']}, payout={summary_dict['total_payout']}, winners={summary_dict['winning_records']}",
            before={"status": sheet.get("status")},
            after={
                "status": "CALCULATED",
                "batch_id": batch_id,
                "draw_period_id": draw_id,
                "rule_set_id": rule_set["id"],
                "rule_set_version": rule_set["version"],
                "total_gross": summary_dict["total_gross"],
                "total_net_cost": summary_dict["total_net_cost"],
                "total_payout": summary_dict["total_payout"],
                "winning_records": summary_dict["winning_records"],
            },
        )
        return {
            "batch_id": batch_id,
            "sheet": _decorate_sheet(updated_sheet or sheet),
            "rule_set": {"id": rule_set["id"], "name": rule_set["name"], "version": rule_set["version"]},
            "draw_period_id": draw_id,
            "summary": summary_dict,
        }

    @app.get("/api/sheets/{sheet_id}/calculations")
    def get_sheet_calculations(
        sheet_id: int, latest_only: bool = Query(default=False)
    ) -> list[dict[str, Any]]:
        if db.get_sheet(sheet_id) is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        return db.list_calculation_records(sheet_id, latest_only=latest_only)

    # ------------------------------------------------------------------
    # General Immutable Audit Logs
    # ------------------------------------------------------------------
    @app.get("/api/audit-logs")
    def list_audit_logs(
        limit: int = Query(default=100, ge=1, le=500),
        entity_type: str | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        return db.list_audit_logs(limit=limit, entity_type=entity_type)

    # ------------------------------------------------------------------
    # Export (CSV with UTF-8 BOM & XLSX)
    # ------------------------------------------------------------------
    @app.get("/api/sheets/{sheet_id}/export/csv")
    def export_csv(sheet_id: int) -> StreamingResponse:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        calcs = db.list_calculation_records(sheet_id, latest_only=True)

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "Record ID",
                "Batch ID",
                "Category",
                "Number",
                "Calculation Type",
                "Base Amount",
                "Discount %",
                "Discount Amount",
                "Net Cost",
                "Multiplier",
                "Restricted",
                "Winner",
                "Formula",
                "Payout",
                "Calculated At",
            ]
        )
        if calcs:
            for c in calcs:
                writer.writerow(
                    [
                        c["id"],
                        c["batch_id"],
                        c["category"],
                        c["number"],
                        c["calculation_type"],
                        c["base_amount"],
                        c["discount_pct"],
                        c["discount_amount"],
                        c["net_cost"],
                        c["multiplier"],
                        "YES" if c["is_restricted"] else "NO",
                        "YES" if c["is_winner"] else "NO",
                        c["formula_text"],
                        c["payout_amount"],
                        c["calculated_at"],
                    ]
                )
        else:
            for e in db.list_entries(sheet_id):
                if e["is_blank"]:
                    continue
                writer.writerow(
                    [
                        e["id"],
                        "",
                        e["category"],
                        e["verified_number"] or "",
                        "UNVERIFIED_OR_UNCALCULATED",
                        e["verified_price"] if e["verified_price"] is not None else "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        e["updated_at"],
                    ]
                )

        # UTF-8 with BOM so Excel on Windows renders Thai text correctly
        encoded = ("\ufeff" + buf.getvalue()).encode("utf-8")
        filename = f"sheet_{sheet_id}_export.csv"
        return StreamingResponse(
            io.BytesIO(encoded),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/sheets/{sheet_id}/export/xlsx")
    def export_xlsx(sheet_id: int) -> StreamingResponse:
        sheet = db.get_sheet(sheet_id)
        if sheet is None:
            raise HTTPException(status_code=404, detail="Sheet not found.")
        calcs = db.list_calculation_records(sheet_id, latest_only=True)

        wb = openpyxl.Workbook()
        ws_sum = wb.active
        ws_sum.title = "Summary"
        ws_sum.append(["Field", "Value"])
        ws_sum.append(["Sheet ID", sheet["id"]])
        ws_sum.append(["Customer", sheet["customer_name"]])
        ws_sum.append(["Original File", sheet["original_filename"]])
        ws_sum.append(["Status", sheet["status"]])
        ws_sum.append(["OCR Engine", sheet["ocr_engine"] or ""])
        ws_sum.append(["Sheet Grand Total (Box)", sheet["grand_total"] if sheet["grand_total"] is not None else ""])

        if calcs:
            total_gross = sum((to_decimal(c["base_amount"]) for c in calcs), Decimal("0"))
            total_disc = sum((to_decimal(c["discount_amount"]) for c in calcs), Decimal("0"))
            total_net = sum((to_decimal(c["net_cost"]) for c in calcs), Decimal("0"))
            total_payout = sum((to_decimal(c["payout_amount"]) for c in calcs), Decimal("0"))
            ws_sum.append(["Total Gross", str(normalize_decimal(total_gross))])
            ws_sum.append(["Total Discount", str(normalize_decimal(total_disc))])
            ws_sum.append(["Total Net Cost", str(normalize_decimal(total_net))])
            ws_sum.append(["Total Payout", str(normalize_decimal(total_payout))])
            ws_sum.append(["Customer Net (Payout - Cost)", str(normalize_decimal(total_payout - total_net))])
            ws_sum.append(["Formatted Payout", fmt_money(total_payout)])

        ws_audit = wb.create_sheet("Audit Records")
        ws_audit.append(
            [
                "Category",
                "Number",
                "Calc Type",
                "Base Amount",
                "Discount %",
                "Discount Amount",
                "Net Cost",
                "Multiplier",
                "Restricted",
                "Winner",
                "Formula",
                "Payout",
                "Calculated At",
            ]
        )
        for c in calcs:
            ws_audit.append(
                [
                    c["category"],
                    c["number"],
                    c["calculation_type"],
                    c["base_amount"],
                    c["discount_pct"],
                    c["discount_amount"],
                    c["net_cost"],
                    c["multiplier"],
                    "YES" if c["is_restricted"] else "NO",
                    "YES" if c["is_winner"] else "NO",
                    c["formula_text"],
                    c["payout_amount"],
                    c["calculated_at"],
                ]
            )

        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        filename = f"sheet_{sheet_id}_export.xlsx"
        return StreamingResponse(
            out,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app


app = create_app()
