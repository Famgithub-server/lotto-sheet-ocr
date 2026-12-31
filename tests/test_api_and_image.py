"""Integration tests for OpenCV grid/zone slicing, inbox watcher, and FastAPI end-to-end flow."""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import cv2
import numpy as np
import openpyxl
import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.app import create_app
from backend.database import Database
from backend.image_ops import detect_grid, preprocess_sheet, slice_zone_rows
from backend.inbox_watcher import InboxWatcher


def _create_synthetic_sheet(path: Path, *, num_pairs: int = 3, num_rows: int = 4) -> Path:
    """Create a synthetic A4-like gridded lottery sheet with ink in the first 2 rows."""
    w, h = 1200, 900
    img = np.full((h, w, 3), 255, dtype=np.uint8)

    left, top, right, bottom = 100, 120, 1100, 820
    total_cols = num_pairs * 2
    col_w = (right - left) / total_cols
    row_h = (bottom - top) / num_rows

    # Draw vertical grid lines
    for c in range(total_cols + 1):
        x = int(round(left + c * col_w))
        cv2.line(img, (x, top), (x, bottom), (40, 40, 40), 2)

    # Draw horizontal grid lines
    for r in range(num_rows + 1):
        y = int(round(top + r * row_h))
        cv2.line(img, (left, y), (right, y), (40, 40, 40), 2)

    # Draw handwritten-like dark digits in rows 0 and 1 of column pair 0 (leave rows 2-3 blank)
    for r in range(2):
        cy = int(round(top + r * row_h + row_h * 0.68))
        nx = int(round(left + 20))
        px = int(round(left + col_w + 20))
        cv2.putText(img, "123", (nx, cy), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 4)
        cv2.putText(img, "100", (px, cy), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 4)

    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    path.write_bytes(buf.tobytes())
    return path


def test_preprocess_detect_grid_and_slice_zones(tmp_path: Path) -> None:
    sheet_path = _create_synthetic_sheet(tmp_path / "sample.png", num_pairs=3, num_rows=4)
    preview_dir = tmp_path / "previews"
    crops_dir = tmp_path / "crops"

    prep = preprocess_sheet(sheet_path, preview_dir, sheet_id=1, max_width=800, auto_deskew=True)
    assert Path(prep["preview_path"]).exists()
    assert prep["preview_width"] == 800

    grid = detect_grid(sheet_path)
    assert len(grid["x_lines"]) == 7  # 3 pairs * 2 cols + 1
    assert len(grid["y_lines"]) == 5  # 4 rows + 1
    assert len(grid["column_pairs"]) == 3
    assert grid["row_count"] == 4
    assert all(0.0 <= x <= 1.0 for x in grid["x_lines"])
    assert all(0.0 <= y <= 1.0 for y in grid["y_lines"])

    first_pair = grid["column_pairs"][0]
    zone = {
        "x": first_pair["x"],
        "y": first_pair["y"],
        "w": first_pair["w"],
        "h": first_pair["h"],
        "split_ratio": first_pair["split_ratio"],
        "category": "ท้ายที่ 1",
    }

    rows_non_blank = slice_zone_rows(
        sheet_path, zone, crops_dir, sheet_id=1, zone_id=10, skip_blank=True
    )
    # Only rows 0 and 1 contain ink; rows 2 and 3 should be skipped
    assert len(rows_non_blank) == 2
    assert [r["row_index"] for r in rows_non_blank] == [0, 1]
    for r in rows_non_blank:
        assert Path(r["number_crop_path"]).exists()
        assert Path(r["price_crop_path"]).exists()
        assert r["number_crop_path"].endswith("_num.jpg")
        assert r["price_crop_path"].endswith("_price.jpg")
        assert isinstance(r["number_img"], np.ndarray)
        assert isinstance(r["price_img"], np.ndarray)

    rows_all = slice_zone_rows(
        sheet_path, zone, crops_dir, sheet_id=1, zone_id=11, skip_blank=False
    )
    assert len(rows_all) == 4


def test_inbox_watcher_auto_import(tmp_path: Path) -> None:
    db = Database(tmp_path / "db.sqlite")
    db.init_db()
    inbox = tmp_path / "inbox"
    sheets = tmp_path / "sheets"
    previews = tmp_path / "previews"
    _create_synthetic_sheet(inbox / "scan_001.png")

    watcher = InboxWatcher(db, inbox_dir=inbox, sheets_dir=sheets, previews_dir=previews)
    imported = watcher.scan_inbox_once()
    assert len(imported) == 1
    assert imported[0]["status"] == "NEW"
    assert Path(imported[0]["stored_path"]).exists()
    assert Path(imported[0]["preview_path"]).exists()
    assert not (inbox / "scan_001.png").exists()


def test_full_api_end_to_end_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Redirect runtime directories cleanly into tmp_path
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "db.sqlite")

    app = create_app(db_path=tmp_path / "data" / "db.sqlite", enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "upload_sheet.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        # 1. Health & System Info
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        info = client.get("/api/system/info").json()
        assert "lan_ip" in info
        engine_names = {e["name"] for e in info["ocr_engines"]}
        assert {"rapidocr", "ollama", "mock"}.issubset(engine_names)

        # 2. Create Draw Period, Winning Numbers & Restricted Number (เลขอั้น)
        draw = client.post("/api/draws", json={"draw_date": "2026-04-01", "label": "April 1"}).json()
        draw_id = draw["id"]
        win_res = client.put(
            f"/api/draws/{draw_id}/winning",
            json={"prize_1st_last3": "123", "prize_bottom_2": "88"},
        )
        assert win_res.status_code == 200
        assert win_res.json()["prize_1st_last2"] == "23"

        restr_res = client.post(
            f"/api/draws/{draw_id}/restricted",
            json={"category": "ท้ายที่ 1", "number": "123", "payout_factor": "0.5", "note": "Half-pay"},
        )
        assert restr_res.status_code == 201

        # 3. Upload Sheet Image
        with sample_file.open("rb") as fh:
            upload_res = client.post(
                "/api/sheets/upload",
                files={"file": ("upload_sheet.png", fh, "image/png")},
                data={"customer_name": "Ann", "draw_period_id": str(draw_id), "grand_total": "200"},
            )
        assert upload_res.status_code == 201
        sheet = upload_res.json()
        sheet_id = sheet["id"]
        assert sheet["preview_url"] is not None

        # 4. Detect Grid
        grid_res = client.get(f"/api/sheets/{sheet_id}/grid")
        assert grid_res.status_code == 200
        pairs = grid_res.json()["column_pairs"]
        assert len(pairs) == 2

        # 5. Save Zones
        p0 = pairs[0]
        zones_res = client.post(
            f"/api/sheets/{sheet_id}/zones",
            json={
                "zones": [
                    {
                        "label": "Col 1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 200,
                        "mode": "GRID_SNAP",
                    }
                ]
            },
        )
        assert zones_res.status_code == 200
        assert len(zones_res.json()["zones"]) == 1

        # 6. Run Mock OCR (returns 123 / 100 for each of the 2 non-blank rows -> total 200)
        ocr_res = client.post(f"/api/sheets/{sheet_id}/ocr", json={"engine": "mock", "skip_blank": True})
        assert ocr_res.status_code == 200
        ocr_data = ocr_res.json()
        assert ocr_data["entry_count"] == 2
        assert ocr_data["checksums"]["is_valid"] is True
        assert ocr_data["entries"][0]["raw_ocr_number"] == "123"
        assert ocr_data["entries"][0]["verified_price"] == 100

        # 7. Verify Sheet
        verify_res = client.post(f"/api/sheets/{sheet_id}/verify", json={})
        assert verify_res.status_code == 200
        assert verify_res.json()["sheet"]["status"] == "VERIFIED"

        # 8. Calculate & Check Half-Pay Restricted Payout
        calc_res = client.post(f"/api/sheets/{sheet_id}/calculate", json={})
        assert calc_res.status_code == 200
        calc_data = calc_res.json()
        # 2 rows * (100 * 500 * 0.5) = 2 * 25,000 = 50,000
        assert calc_data["summary"]["total_gross"] == "200"
        assert calc_data["summary"]["total_payout"] == "50000"
        assert calc_data["summary"]["winning_records"] == 2

        # 9. Export CSV (UTF-8 BOM) & XLSX
        csv_res = client.get(f"/api/sheets/{sheet_id}/export/csv")
        assert csv_res.status_code == 200
        assert csv_res.content.startswith(b"\xef\xbb\xbf")
        assert "50,000" in csv_res.content.decode("utf-8-sig") or "25,000" in csv_res.content.decode("utf-8-sig")

        xlsx_res = client.get(f"/api/sheets/{sheet_id}/export/xlsx")
        assert xlsx_res.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
        assert "Summary" in wb.sheetnames
        assert "Audit Records" in wb.sheetnames
        assert wb["Audit Records"].max_row == 3  # header + 2 calculation records

        # 10. Copy Zones layout reuse endpoint works cleanly
        with sample_file.open("rb") as fh:
            s2 = client.post(
                "/api/sheets/upload",
                files={"file": ("upload_sheet_2.png", fh, "image/png")},
            ).json()
        copy_res = client.post(f"/api/sheets/{s2['id']}/zones/copy-from/{sheet_id}")
        assert copy_res.status_code == 200
        assert len(copy_res.json()["zones"]) == 1
        assert copy_res.json()["zones"][0]["expected_subtotal"] is None

        # 11. Updating entries preserves raw_ocr_number while updating verified_number
        first_entry = ocr_data["entries"][0]
        upd_res = client.put(
            f"/api/sheets/{sheet_id}/entries",
            json={"entries": [{"id": first_entry["id"], "verified_number": "456", "verified_price": 100}]},
        )
        assert upd_res.status_code == 200
        updated_first = next(e for e in upd_res.json()["entries"] if e["id"] == first_entry["id"])
        assert updated_first["raw_ocr_number"] == "123"
        assert updated_first["verified_number"] == "456"


def test_frontend_static_assets_served(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "ui_test.sqlite", enable_watcher=False)
    with TestClient(app) as client:
        index_res = client.get("/")
        assert index_res.status_code == 200
        assert "text/html" in index_res.headers.get("content-type", "")
        assert "/static/styles.css?v=17" in index_res.text
        assert "/static/canvas_zones.js?v=17" in index_res.text
        assert "/static/app.js?v=17" in index_res.text
        assert "btn-rotate-left" in index_res.text
        assert "btn-rotate-right" in index_res.text
        assert "btn-download-backup" in index_res.text
        assert "btn-cleanup-crops" in index_res.text
        assert "draw-exposure-card" in index_res.text
        assert "exposure-category-filter" in index_res.text
        assert "exposure-search-input" in index_res.text
        assert "inbox-draw-filter" in index_res.text
        assert "inbox-search-input" in index_res.text
        assert "btn-scan-hardware" in index_res.text
        assert "btn-auto-map-all" in index_res.text
        assert "btn-next-unverified-sheet" in index_res.text
        assert "btn-batch-calculate-draw" in index_res.text
        assert "mapper-ollama-model-wrap" in index_res.text
        assert "mapper-ollama-model" in index_res.text
        assert "btn-export-draw-xlsx" in index_res.text
        assert "btn-copy-draw-line" in index_res.text
        assert "draw-summary-customers-tbody" in index_res.text
        assert "draw-summary-winners-tbody" in index_res.text
        assert "metric-review-count" not in index_res.text
        assert "ควรเช็กซ้ำ" not in index_res.text
        assert "จุดผิดถัดไป" in index_res.text
        assert "calc-loading-card" in index_res.text
        assert "calc-step-1" in index_res.text
        assert "calc-step-4" in index_res.text
        assert "calc-verdict-banner" in index_res.text
        assert "ocr-progress-card" in index_res.text
        assert "btn-cancel-ocr" in index_res.text
        assert "btn-open-audit-logs" in index_res.text
        assert "pill-lan-url" not in index_res.text
        assert "pill-ollama-gpu" not in index_res.text
        assert "pill-ocr-status" not in index_res.text
        assert "metric-grand-target-input" in index_res.text
        assert "draw-summary-card" in index_res.text
        assert "crop-zoom-modal" in index_res.text
        assert "ระบบอ่านโพยหวย" in index_res.text

        app_js = client.get("/static/app.js").text
        assert "data-apply-hint-number" in app_js
        assert "RapidOCR (แนะนำ — เร็วสุด ~2–5 วิ/แผ่น)" in app_js
        assert "Hybrid: RapidOCR + Ollama เฉพาะช่องไม่ชัวร์ (แนะนำ — แม่น+ไว)" in app_js
        assert "Ollama qwen2.5vl:3b (ช้าบนการ์ดจอ 4GB — แนะนำใช้เฉพาะอ่านซ้ำ 1 โซน)" in app_js
        assert "granite3.2-vision:2b (2.4GB — แนะนำ 100% GPU GTX 1650)" in app_js
        assert "qwen2.5vl:3b (3.2GB — แม่นสูง แต่อาจแชร์ RAM)" in app_js
        assert "ollama_model" in app_js
        assert "mock (โหมดทดสอบ)" in app_js
        assert 'engines.find((e) => e.name === "rapidocr" && e.available)' in app_js
        assert "data-open-draw-sheet" in app_js
        assert "formatDrawSummaryForLine" in app_js
        assert "entry-row-warn" not in app_js
        assert "data-has-warn" not in app_js
        assert "LOW_CONF_THRESHOLD" not in app_js
        assert "ไม่ค่อยมั่นใจ" not in app_js
        styles_css = client.get("/static/styles.css").text
        assert ".hint-pill-btn" in styles_css
        assert ".entry-row-warn" not in styles_css
        assert ".input-warn" not in styles_css
        assert ".input-focus-warn" not in styles_css
        assert ".low-conf-badge" not in styles_css
        for asset_path, expected_type in (
            ("/static/styles.css", "text/css"),
            ("/static/canvas_zones.js", "javascript"),
            ("/static/app.js", "javascript"),
        ):
            res = client.get(asset_path)
            assert res.status_code == 200, f"{asset_path} returned {res.status_code}"
            assert expected_type in res.headers.get("content-type", "").lower()
            assert len(res.content) > 500


def test_resave_zones_reocr_and_recalculate_preserves_audit_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression test for FK constraint crash when editing zones/re-running OCR after calculation."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "resave_sheet.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        draw = client.post("/api/draws", json={"draw_date": "2026-05-01", "label": "May 1"}).json()
        draw_id = draw["id"]
        client.put(f"/api/draws/{draw_id}/winning", json={"prize_1st_last3": "123", "prize_bottom_2": "88"})

        with sample_file.open("rb") as fh:
            sheet = client.post(
                "/api/sheets/upload",
                files={"file": ("resave_sheet.png", fh, "image/png")},
                data={"customer_name": "Regress", "draw_period_id": str(draw_id), "grand_total": "200"},
            ).json()
        sheet_id = sheet["id"]

        pairs = client.get(f"/api/sheets/{sheet_id}/grid").json()["column_pairs"]
        p0 = pairs[0]
        p1 = pairs[1]

        # First cycle: zones -> OCR -> calculate
        z1 = client.post(
            f"/api/sheets/{sheet_id}/zones",
            json={
                "zones": [
                    {
                        "label": "Col 1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 200,
                        "mode": "GRID_SNAP",
                    }
                ]
            },
        )
        assert z1.status_code == 200
        ocr1 = client.post(f"/api/sheets/{sheet_id}/ocr", json={"engine": "mock", "skip_blank": True})
        assert ocr1.status_code == 200
        calc1 = client.post(f"/api/sheets/{sheet_id}/calculate", json={})
        assert calc1.status_code == 200
        batch1_id = calc1.json()["batch_id"]
        batch1_count = calc1.json()["summary"]["total_records"]
        assert batch1_count == 2

        # Second cycle: re-save zones (previously raised IntegrityError), re-run OCR, re-calculate
        z2 = client.post(
            f"/api/sheets/{sheet_id}/zones",
            json={
                "zones": [
                    {
                        "label": "Col 1 Edited",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 200,
                        "mode": "GRID_SNAP",
                    },
                    {
                        "label": "Col 2",
                        "category": "โต๊ดท้าย",
                        "x": p1["x"],
                        "y": p1["y"],
                        "w": p1["w"],
                        "h": p1["h"],
                        "split_ratio": p1["split_ratio"],
                        "expected_subtotal": 0,
                        "mode": "GRID_SNAP",
                    },
                ]
            },
        )
        assert z2.status_code == 200
        assert len(z2.json()["zones"]) == 2

        ocr2 = client.post(f"/api/sheets/{sheet_id}/ocr", json={"engine": "mock", "skip_blank": True})
        assert ocr2.status_code == 200
        calc2 = client.post(f"/api/sheets/{sheet_id}/calculate", json={})
        assert calc2.status_code == 200
        batch2_id = calc2.json()["batch_id"]
        assert batch2_id != batch1_id

    # Both old and new calculation batches must remain preserved in calculation_records
    db = Database(db_path)
    all_records = db.list_calculation_records(sheet_id)
    assert len(all_records) == batch1_count + calc2.json()["summary"]["total_records"]
    assert {r["batch_id"] for r in all_records} == {batch1_id, batch2_id}

    # Immutability triggers must still block UPDATE and DELETE
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("UPDATE calculation_records SET payout_amount = '0'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("DELETE FROM calculation_records")


def test_init_db_migrates_legacy_calculation_records_fk(tmp_path: Path) -> None:
    """Existing SQLite DBs with ON DELETE RESTRICT on entry_id migrate cleanly with zero data loss."""
    legacy_db_path = tmp_path / "legacy.sqlite"

    # Build a legacy database matching the pre-fix schema (with FK entry_id -> sheet_entries ON DELETE RESTRICT)
    raw = sqlite3.connect(str(legacy_db_path))
    raw.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE draw_periods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draw_date TEXT NOT NULL UNIQUE,
            label TEXT NOT NULL DEFAULT '',
            prize_1st_last3 TEXT,
            prize_1st_last2 TEXT,
            prize_bottom_2 TEXT,
            status TEXT NOT NULL DEFAULT 'OPEN',
            created_at TEXT NOT NULL
        );
        CREATE TABLE rule_sets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            is_default INTEGER NOT NULL DEFAULT 0,
            odd_split_mode TEXT NOT NULL DEFAULT 'DECIMAL',
            rules_json TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE sheets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draw_period_id INTEGER,
            rule_set_id INTEGER,
            customer_name TEXT NOT NULL DEFAULT '',
            original_filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            preview_path TEXT,
            image_width INTEGER,
            image_height INTEGER,
            deskew_angle TEXT NOT NULL DEFAULT '0.00',
            grand_total INTEGER,
            ocr_engine TEXT,
            raw_ocr_json TEXT,
            status TEXT NOT NULL DEFAULT 'NEW',
            override_note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE sheet_zones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sheet_id INTEGER NOT NULL,
            zone_order INTEGER NOT NULL DEFAULT 0,
            label TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL,
            x REAL NOT NULL,
            y REAL NOT NULL,
            w REAL NOT NULL,
            h REAL NOT NULL,
            split_ratio REAL NOT NULL DEFAULT 0.55,
            expected_subtotal INTEGER,
            row_count_hint INTEGER,
            mode TEXT NOT NULL DEFAULT 'FREEHAND',
            created_at TEXT NOT NULL,
            FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE CASCADE
        );
        CREATE TABLE sheet_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sheet_id INTEGER NOT NULL,
            zone_id INTEGER NOT NULL,
            row_index INTEGER NOT NULL,
            category TEXT NOT NULL,
            raw_ocr_number TEXT,
            raw_ocr_price TEXT,
            ocr_confidence TEXT,
            verified_number TEXT,
            verified_price INTEGER,
            number_crop_path TEXT,
            price_crop_path TEXT,
            is_blank INTEGER NOT NULL DEFAULT 0,
            is_verified INTEGER NOT NULL DEFAULT 0,
            flags_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE CASCADE,
            FOREIGN KEY (zone_id) REFERENCES sheet_zones(id) ON DELETE CASCADE
        );
        CREATE TABLE calculation_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT NOT NULL,
            sheet_id INTEGER NOT NULL,
            entry_id INTEGER,
            draw_period_id INTEGER,
            rule_set_id INTEGER,
            rule_set_snapshot_json TEXT NOT NULL,
            category TEXT NOT NULL,
            number TEXT NOT NULL,
            calculation_type TEXT NOT NULL,
            base_amount TEXT NOT NULL,
            discount_pct TEXT NOT NULL,
            discount_amount TEXT NOT NULL,
            net_cost TEXT NOT NULL,
            multiplier TEXT NOT NULL,
            restricted_factor TEXT NOT NULL DEFAULT '1',
            is_restricted INTEGER NOT NULL DEFAULT 0,
            is_winner INTEGER NOT NULL DEFAULT 0,
            winning_match_reason TEXT NOT NULL DEFAULT '',
            formula_text TEXT NOT NULL,
            payout_amount TEXT NOT NULL,
            calculated_at TEXT NOT NULL,
            FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE RESTRICT,
            FOREIGN KEY (entry_id) REFERENCES sheet_entries(id) ON DELETE RESTRICT,
            FOREIGN KEY (draw_period_id) REFERENCES draw_periods(id) ON DELETE SET NULL,
            FOREIGN KEY (rule_set_id) REFERENCES rule_sets(id) ON DELETE SET NULL
        );
        CREATE INDEX idx_calc_sheet_batch ON calculation_records(sheet_id, batch_id);
        CREATE TRIGGER trg_calc_records_no_update
        BEFORE UPDATE ON calculation_records
        BEGIN
            SELECT RAISE(ABORT, 'calculation_records is immutable and cannot be updated');
        END;
        CREATE TRIGGER trg_calc_records_no_delete
        BEFORE DELETE ON calculation_records
        BEGIN
            SELECT RAISE(ABORT, 'calculation_records is immutable and cannot be deleted');
        END;

        INSERT INTO sheets (original_filename, stored_path, created_at, updated_at)
        VALUES ('old.png', 'old.png', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
        INSERT INTO sheet_zones (sheet_id, label, category, x, y, w, h, created_at)
        VALUES (1, 'Z1', 'ท้ายที่ 1', 0.1, 0.1, 0.2, 0.5, '2026-01-01T00:00:00+00:00');
        INSERT INTO sheet_entries (sheet_id, zone_id, row_index, category, verified_number, verified_price, created_at, updated_at)
        VALUES (1, 1, 0, 'ท้ายที่ 1', '123', 100, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
        INSERT INTO calculation_records (
            batch_id, sheet_id, entry_id, draw_period_id, rule_set_id,
            rule_set_snapshot_json, category, number, calculation_type,
            base_amount, discount_pct, discount_amount, net_cost,
            multiplier, restricted_factor, is_restricted, is_winner,
            winning_match_reason, formula_text, payout_amount, calculated_at
        ) VALUES (
            'legacy-batch-1', 1, 1, NULL, NULL,
            '{}', 'ท้ายที่ 1', '123', 'STRAIGHT_3',
            '100', '0', '0', '100',
            '500', '1', 0, 1,
            'EXACT_3', '100 x 500 = 50,000', '50000', '2026-01-01T00:00:00+00:00'
        );
        """
    )
    raw.commit()
    raw.close()

    # Confirm the legacy FK actually exists and blocks replacing zones
    db = Database(legacy_db_path)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.replace_zones(1, [{"label": "Z1-new", "category": "ท้ายที่ 1", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.5}])

    # Run init_db() — must migrate seamlessly and idempotently
    db.init_db()
    db.init_db()

    with db.connect() as conn:
        fks = conn.execute("PRAGMA foreign_key_list(calculation_records)").fetchall()
        assert not any(str(row["table"]).lower() == "sheet_entries" for row in fks)
        assert not any(str(row["table"]).lower() == "draw_periods" for row in fks)
        assert not any(str(row["table"]).lower() == "rule_sets" for row in fks)
        assert any(str(row["table"]).lower() == "sheets" for row in fks)

        idx = conn.execute("PRAGMA index_list(calculation_records)").fetchall()
        assert any(row["name"] == "idx_calc_sheet_batch" for row in idx)

        triggers = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'calculation_records'"
            ).fetchall()
        }
        assert {"trg_calc_records_no_update", "trg_calc_records_no_delete"}.issubset(triggers)

    # Replacing zones and entries must now succeed while preserving the legacy audit row
    db.replace_zones(1, [{"label": "Z1-new", "category": "ท้ายที่ 1", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.5}])
    records = db.list_calculation_records(1)
    assert len(records) == 1
    assert records[0]["batch_id"] == "legacy-batch-1"
    assert records[0]["payout_amount"] == "50000"
    assert records[0]["entry_id"] == 1

    # Immutability triggers remain active after migration
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("UPDATE calculation_records SET payout_amount = '0'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("DELETE FROM calculation_records")


def test_soft_delete_restore_entry_draw_delete_and_audit_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Soft-delete/restore sheets, delete entries & draws, and verify immutable audit_logs."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "audit_sheet.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        # Setup draw, winning numbers, rule update, upload, zones, OCR, verify, calculate
        draw = client.post("/api/draws", json={"draw_date": "2026-06-01", "label": "June 1"}).json()
        draw_id = draw["id"]
        assert client.put(
            f"/api/draws/{draw_id}/winning",
            json={"prize_1st_last3": "123", "prize_bottom_2": "45"},
        ).status_code == 200
        client.post(
            f"/api/draws/{draw_id}/restricted",
            json={"category": "ท้ายที่ 1", "number": "999", "payout_factor": "0.5", "note": "Half"},
        )

        rules = client.get("/api/rules").json()
        rule_id = rules[0]["id"]
        assert client.put(
            f"/api/rules/{rule_id}",
            json={"name": "Standard Thai Lottery Edited", "odd_split_mode": "DECIMAL"},
        ).status_code == 200

        with sample_file.open("rb") as fh:
            sheet = client.post(
                "/api/sheets/upload",
                files={"file": ("audit_sheet.png", fh, "image/png")},
                data={"customer_name": "Somchai", "draw_period_id": str(draw_id), "grand_total": "200"},
            ).json()
        sheet_id = sheet["id"]

        # Patch sheet metadata
        assert client.patch(
            f"/api/sheets/{sheet_id}",
            json={"customer_name": "Somchai Updated"},
        ).status_code == 200

        p0 = client.get(f"/api/sheets/{sheet_id}/grid").json()["column_pairs"][0]
        assert client.post(
            f"/api/sheets/{sheet_id}/zones",
            json={
                "zones": [
                    {
                        "label": "Z1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 200,
                        "mode": "GRID_SNAP",
                    }
                ]
            },
        ).status_code == 200

        ocr_res = client.post(f"/api/sheets/{sheet_id}/ocr", json={"engine": "mock", "skip_blank": True})
        assert ocr_res.status_code == 200
        entries = ocr_res.json()["entries"]
        assert len(entries) == 2

        # Update first entry
        assert client.put(
            f"/api/sheets/{sheet_id}/entries",
            json={"entries": [{"id": entries[0]["id"], "verified_number": "123", "verified_price": 100}]},
        ).status_code == 200
        # Also trigger an actual value change to verify UPDATE log entry is recorded
        assert client.put(
            f"/api/sheets/{sheet_id}/entries",
            json={"entries": [{"id": entries[0]["id"], "verified_number": "321", "verified_price": 100}]},
        ).status_code == 200

        assert client.post(f"/api/sheets/{sheet_id}/verify", json={}).status_code == 200
        assert client.post(f"/api/sheets/{sheet_id}/calculate", json={}).status_code == 200

        # 1. Soft-delete the calculated sheet -> hidden from default list, visible with include_deleted=true
        del_sheet = client.delete(f"/api/sheets/{sheet_id}")
        assert del_sheet.status_code == 200
        assert del_sheet.json() == {"deleted": True, "sheet_id": sheet_id}

        assert client.get("/api/sheets").json() == []
        with_deleted = client.get("/api/sheets?include_deleted=true").json()
        assert len(with_deleted) == 1
        assert with_deleted[0]["id"] == sheet_id
        assert with_deleted[0]["deleted_at"] is not None

        # Restore sheet cleanly
        restore_res = client.post(f"/api/sheets/{sheet_id}/restore")
        assert restore_res.status_code == 200
        assert restore_res.json()["deleted_at"] is None
        assert len(client.get("/api/sheets").json()) == 1

        # 2. Delete an individual entry -> succeeds and returns updated checksums
        entry_to_del = entries[1]["id"]
        del_entry = client.delete(f"/api/sheets/{sheet_id}/entries/{entry_to_del}")
        assert del_entry.status_code == 200
        assert len(del_entry.json()["entries"]) == 1
        assert del_entry.json()["checksums"]["level2_grand_total"]["sum_all_entries"] == "100"

        # Deleting nonexistent entry returns 404
        assert client.delete(f"/api/sheets/{sheet_id}/entries/{entry_to_del}").status_code == 404

        # 3. Delete draw period -> succeeds, sets sheets.draw_period_id to NULL, keeps calc records
        del_draw = client.delete(f"/api/draws/{draw_id}")
        assert del_draw.status_code == 200
        assert del_draw.json() == {"deleted": True, "draw_id": draw_id}
        assert client.get(f"/api/draws/{draw_id}").status_code == 404
        assert client.get(f"/api/sheets/{sheet_id}").json()["sheet"]["draw_period_id"] is None
        assert len(client.get(f"/api/sheets/{sheet_id}/calculations").json()) == 2

        # 4. Inspect audit logs (newest first, parsed before/after dicts)
        logs = client.get("/api/audit-logs?limit=50").json()
        actions = {(l["entity_type"], l["action"]) for l in logs}
        assert {
            ("sheet", "UPDATE"),
            ("sheet", "VERIFY"),
            ("sheet", "CALCULATE"),
            ("sheet", "DELETE"),
            ("sheet", "RESTORE"),
            ("entry", "UPDATE"),
            ("entry", "DELETE"),
            ("draw", "UPDATE"),
            ("draw", "DELETE"),
            ("rule_set", "UPDATE"),
        }.issubset(actions)

        # Verify DELETE snapshots preserve original data
        draw_del_log = next(l for l in logs if l["entity_type"] == "draw" and l["action"] == "DELETE")
        assert draw_del_log["before"]["draw_date"] == "2026-06-01"
        assert len(draw_del_log["before"]["restricted_numbers"]) == 1
        assert draw_del_log["after"] is None

        entry_del_log = next(l for l in logs if l["entity_type"] == "entry" and l["action"] == "DELETE")
        assert entry_del_log["entity_id"] == entry_to_del
        assert entry_del_log["before"]["verified_number"] == "123"
        assert entry_del_log["after"] is None

        # Verify entity_type filter works
        sheet_logs = client.get("/api/audit-logs?entity_type=sheet").json()
        assert sheet_logs and all(l["entity_type"] == "sheet" for l in sheet_logs)

    # 5. Immutability triggers on audit_logs block UPDATE and DELETE
    db = Database(db_path)
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("UPDATE audit_logs SET summary = 'tampered'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("DELETE FROM audit_logs")


def test_init_db_migrates_legacy_sheets_missing_deleted_at(tmp_path: Path) -> None:
    """Legacy SQLite DBs without ``sheets.deleted_at`` or ``audit_logs`` migrate seamlessly."""
    legacy_db_path = tmp_path / "legacy_no_deleted_at.sqlite"
    raw = sqlite3.connect(str(legacy_db_path))
    raw.executescript(
        """
        CREATE TABLE sheets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draw_period_id INTEGER,
            rule_set_id INTEGER,
            customer_name TEXT NOT NULL DEFAULT '',
            original_filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            preview_path TEXT,
            image_width INTEGER,
            image_height INTEGER,
            deskew_angle TEXT NOT NULL DEFAULT '0.00',
            grand_total INTEGER,
            ocr_engine TEXT,
            raw_ocr_json TEXT,
            status TEXT NOT NULL DEFAULT 'NEW',
            override_note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO sheets (customer_name, original_filename, stored_path, created_at, updated_at)
        VALUES ('Legacy Customer', 'old.png', 'old.png', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
        """
    )
    raw.commit()
    raw.close()

    db = Database(legacy_db_path)
    db.init_db()
    db.init_db()  # Idempotent

    with db.connect() as conn:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(sheets)").fetchall()}
        assert "deleted_at" in cols
        triggers = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'audit_logs'"
            ).fetchall()
        }
        assert {"trg_audit_logs_no_update", "trg_audit_logs_no_delete"}.issubset(triggers)

    sheets = db.list_sheets()
    assert len(sheets) == 1
    assert sheets[0]["customer_name"] == "Legacy Customer"
    assert sheets[0]["deleted_at"] is None

    db.soft_delete_sheet(1, reason="migration test")
    assert db.list_sheets() == []
    assert len(db.list_sheets(include_deleted=True)) == 1
    logs = db.list_audit_logs()
    assert len(logs) == 1
    assert logs[0]["action"] == "DELETE"


def test_async_ocr_job_zone_patch_single_zone_reocr_and_draw_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test background OCR job polling, inline zone patch, single-zone re-OCR, and draw summary."""
    import time

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "job_sheet.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        # System info now advertises hybrid engine too
        info = client.get("/api/system/info").json()
        assert {"rapidocr", "hybrid", "ollama", "mock"}.issubset(
            {e["name"] for e in info["ocr_engines"]}
        )

        # Create draw with winning numbers 123 / 88
        draw = client.post("/api/draws", json={"draw_date": "2026-07-01", "label": "July 1"}).json()
        draw_id = draw["id"]
        client.put(
            f"/api/draws/{draw_id}/winning",
            json={"prize_1st_last3": "123", "prize_bottom_2": "88"},
        )

        # Upload Sheet 1 with 2 zones
        with sample_file.open("rb") as fh:
            s1 = client.post(
                "/api/sheets/upload",
                files={"file": ("s1.png", fh, "image/png")},
                data={"customer_name": "Somying", "draw_period_id": str(draw_id), "grand_total": "200"},
            ).json()
        s1_id = s1["id"]
        pairs = client.get(f"/api/sheets/{s1_id}/grid").json()["column_pairs"]
        p0, p1 = pairs[0], pairs[1]

        z_res = client.post(
            f"/api/sheets/{s1_id}/zones",
            json={
                "zones": [
                    {
                        "label": "Z1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 999,  # intentionally wrong initially
                        "mode": "GRID_SNAP",
                    },
                    {
                        "label": "Z2",
                        "category": "โต๊ดท้าย",
                        "x": p1["x"],
                        "y": p1["y"],
                        "w": p1["w"],
                        "h": p1["h"],
                        "split_ratio": p1["split_ratio"],
                        "expected_subtotal": 0,
                        "mode": "GRID_SNAP",
                    },
                ]
            },
        )
        assert z_res.status_code == 200
        z1_id = z_res.json()["zones"][0]["id"]
        z2_id = z_res.json()["zones"][1]["id"]

        # 1. Start async OCR job & poll until done
        idle_st = client.get(f"/api/sheets/{s1_id}/ocr/status").json()
        assert idle_st["status"] == "idle"

        start_res = client.post(
            f"/api/sheets/{s1_id}/ocr/start",
            json={"engine": "mock", "skip_blank": True},
        )
        assert start_res.status_code == 200
        assert start_res.json()["status"] == "running"
        assert start_res.json()["total_zones"] == 2

        final_st = None
        for _ in range(50):
            st = client.get(f"/api/sheets/{s1_id}/ocr/status").json()
            if st["status"] == "done":
                final_st = st
                break
            time.sleep(0.05)

        assert final_st is not None, "Background OCR job did not complete in time"
        assert final_st["percent"] == 100
        assert final_st["done_zones"] == 2
        assert final_st["elapsed_seconds"] >= 0.0
        assert final_st["result"]["entry_count"] == 2

        # 2. Inline PATCH zone subtotal flips checksum from MISMATCH to MATCH
        assert final_st["result"]["checksums"]["is_valid"] is False
        patch_res = client.patch(
            f"/api/sheets/{s1_id}/zones/{z1_id}",
            json={"expected_subtotal": 200, "label": "Z1 Fixed"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["zone"]["expected_subtotal"] == 200
        assert patch_res.json()["zone"]["label"] == "Z1 Fixed"
        assert patch_res.json()["checksums"]["is_valid"] is True

        # 3. Single-zone Re-OCR replaces only target zone entries and leaves other zones untouched
        add_z2_entry = client.put(
            f"/api/sheets/{s1_id}/entries",
            json={
                "entries": [
                    {
                        "zone_id": z2_id,
                        "row_index": 0,
                        "category": "โต๊ดท้าย",
                        "verified_number": "321",
                        "verified_price": 50,
                        "is_blank": False,
                        "is_verified": True,
                    }
                ]
            },
        )
        assert add_z2_entry.status_code == 200
        assert len(add_z2_entry.json()["entries"]) == 3

        reocr_res = client.post(
            f"/api/sheets/{s1_id}/zones/{z1_id}/ocr",
            json={"engine": "mock", "skip_blank": True},
        )
        assert reocr_res.status_code == 200
        assert reocr_res.json()["entry_count"] == 2
        after_entries = reocr_res.json()["entries"]
        assert len(after_entries) == 3
        z2_kept = [e for e in after_entries if e["zone_id"] == z2_id]
        assert len(z2_kept) == 1
        assert z2_kept[0]["verified_number"] == "321"
        assert z2_kept[0]["verified_price"] == 50

        # Calculate Sheet 1: 2x ท้ายที่ 1 (123 @ 100 -> payout 50000 each = 100000) + 1x โต๊ดท้าย (321 @ 50 -> payout 5000)
        calc1 = client.post(f"/api/sheets/{s1_id}/calculate", json={}).json()
        assert calc1["summary"]["total_gross"] == "250"
        assert calc1["summary"]["total_payout"] == "105000"

        # Upload & calculate Sheet 2 in the same draw (1x ล่าง 88 @ 10 -> payout 700)
        with sample_file.open("rb") as fh:
            s2 = client.post(
                "/api/sheets/upload",
                files={"file": ("s2.png", fh, "image/png")},
                data={"customer_name": "Boon", "draw_period_id": str(draw_id), "grand_total": "10"},
            ).json()
        s2_id = s2["id"]
        s2_z = client.post(
            f"/api/sheets/{s2_id}/zones",
            json={
                "zones": [
                    {
                        "label": "Bottom",
                        "category": "ล่าง",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 10,
                    }
                ]
            },
        ).json()["zones"][0]["id"]
        client.put(
            f"/api/sheets/{s2_id}/entries",
            json={
                "entries": [
                    {
                        "zone_id": s2_z,
                        "row_index": 0,
                        "category": "ล่าง",
                        "verified_number": "88",
                        "verified_price": 10,
                        "is_blank": False,
                        "is_verified": True,
                    }
                ]
            },
        )
        client.post(f"/api/sheets/{s2_id}/calculate", json={})

        # Upload Sheet 3 and soft-delete it -> must NOT appear in draw summary
        with sample_file.open("rb") as fh:
            s3 = client.post(
                "/api/sheets/upload",
                files={"file": ("s3.png", fh, "image/png")},
                data={"customer_name": "DeletedUser", "draw_period_id": str(draw_id)},
            ).json()
        client.delete(f"/api/sheets/{s3['id']}")

        # 4. Per-draw summary exact Decimal aggregation
        summary_res = client.get(f"/api/draws/{draw_id}/summary")
        assert summary_res.status_code == 200
        dsum = summary_res.json()
        assert dsum["sheet_count"] == 2
        assert dsum["calculated_sheet_count"] == 2
        assert dsum["total_gross"] == "260"
        assert dsum["total_payout"] == "105700"
        assert dsum["winning_records"] == 4
        assert {r["customer_name"] for r in dsum["by_sheet"]} == {"Somying", "Boon"}


def test_ollama_zone_strip_compact_json_and_hybrid_fallback(tmp_path: Path) -> None:
    """Verify save_zone_strip, Ollama compact JSON parsing + keep_alive payload, and Hybrid fallback."""
    from decimal import Decimal
    from unittest.mock import MagicMock, patch

    from backend.image_ops import read_image, save_zone_strip
    from backend.ocr_engine import HybridLocalOCREngine, OCRResult, OllamaVLMEngine

    # 1. save_zone_strip creates a resized strip image <= default max_width (360)
    sheet_path = _create_synthetic_sheet(tmp_path / "strip_src.png", num_pairs=1, num_rows=4)
    strip_out = tmp_path / "strip_out.jpg"
    save_zone_strip(
        sheet_path,
        {"x": 0.08, "y": 0.13, "w": 0.84, "h": 0.78, "split_ratio": 0.52},
        strip_out,
    )
    assert strip_out.exists()
    strip_img = read_image(strip_out)
    assert strip_img.shape[1] == 360

    # 2. OllamaVLMEngine.recognize_zone_strip accepts compact & full JSON keys
    eng = OllamaVLMEngine(model="qwen2.5vl:3b")
    with patch.object(
        eng,
        "_call_generate",
        return_value='```json\n[{"r":0,"n":"318","p":"200"},{"row":1,"number":"045","price":"50"}]\n```',
    ) as mock_gen:
        rows = eng.recognize_zone_strip(strip_out, expected_rows=2, expected_digits=3)
    assert len(rows) == 2
    assert rows[0].row_index == 0 and rows[0].number == "318" and rows[0].price == "200"
    assert rows[1].row_index == 1 and rows[1].number == "045" and rows[1].price == "50"
    prompt_sent = mock_gen.call_args.args[0]
    assert "3 digits" in prompt_sent and "2 written rows" in prompt_sent

    # Verify _call_generate sets keep_alive=15m and GPU-friendly GTX 1650 options
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"response": "[]"}
    mock_resp.raise_for_status.return_value = None
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False
    mock_client.post.return_value = mock_resp
    with patch("backend.ocr_engine.httpx.Client", return_value=mock_client):
        eng._call_generate("hi", ["YWJj"])
    sent_payload = mock_client.post.call_args.kwargs["json"]
    assert sent_payload["keep_alive"] == "15m"
    assert sent_payload["options"] == {
        "temperature": 0,
        "num_predict": 384,
        "num_ctx": 1024,
    }
    assert "num_gpu" not in sent_payload["options"]

    # 3. HybridLocalOCREngine skips Ollama on confident valid rows, calls it on weak rows
    fake_rapid = MagicMock()
    fake_ollama = MagicMock()
    hybrid = HybridLocalOCREngine(rapid=fake_rapid, ollama=fake_ollama)

    fake_rapid.recognize_zone_pair.return_value = (
        OCRResult(text="123", raw_text="123", confidence=Decimal("0.92")),
        OCRResult(text="100", raw_text="100", confidence=Decimal("0.95")),
    )
    res_fast = hybrid.recognize_zone_pair("n.png", "p.png", expected_digits=3)
    assert res_fast[0].text == "123" and res_fast[1].text == "100"
    fake_ollama.recognize_zone_pair.assert_not_called()

    # Low confidence triggers Ollama fallback
    fake_rapid.recognize_zone_pair.return_value = (
        OCRResult(text="123", raw_text="123", confidence=Decimal("0.60")),
        OCRResult(text="100", raw_text="100", confidence=Decimal("0.95")),
    )
    fake_ollama.recognize_zone_pair.return_value = (
        OCRResult(text="128", raw_text="128", confidence=Decimal("0.90")),
        OCRResult(text="100", raw_text="100", confidence=Decimal("0.90")),
    )
    res_fallback = hybrid.recognize_zone_pair("n.png", "p.png", expected_digits=3)
    assert res_fallback[0].text == "128"
    fake_ollama.recognize_zone_pair.assert_called_once()

    # Wrong digit length triggers Ollama fallback even if confidence is high
    fake_ollama.reset_mock()
    fake_rapid.recognize_zone_pair.return_value = (
        OCRResult(text="12", raw_text="12", confidence=Decimal("0.99")),
        OCRResult(text="100", raw_text="100", confidence=Decimal("0.99")),
    )
    hybrid.recognize_zone_pair("n.png", "p.png", expected_digits=3)
    fake_ollama.recognize_zone_pair.assert_called_once()

    # Non-multiple-of-5 price (e.g. 106 from 0/6 confusion) triggers Ollama fallback even at high confidence
    fake_ollama.reset_mock()
    fake_rapid.recognize_zone_pair.return_value = (
        OCRResult(text="123", raw_text="123", confidence=Decimal("0.99")),
        OCRResult(text="106", raw_text="106", confidence=Decimal("0.99")),
    )
    hybrid.recognize_zone_pair("n.png", "p.png", expected_digits=3)
    fake_ollama.recognize_zone_pair.assert_called_once()

    # Verify upgraded Ollama prompts include confusable-digit guidance & permutation context
    # with NO concrete example numbers that small VLMs (e.g. granite3.2-vision:2b) might echo.
    assert "0-9" in prompt_sent
    assert "1 (straight stroke) vs 7" in prompt_sent
    assert "6 (open top hook" in prompt_sent
    assert "multiples of 5 or 10" in prompt_sent
    assert "reversals or permutations" in prompt_sent
    assert "Never invent or copy placeholder values." in prompt_sent
    assert '[{"r":0,"n":"<digits>","p":"<digits>"}]' in prompt_sent
    for forbidden in ("318", "200", "316", "361", "613", "65", "56", "100", "300", "400", "500"):
        assert forbidden not in prompt_sent, f"Concrete example {forbidden!r} leaked into strip prompt"

    with patch.object(eng, "_call_generate", return_value="7") as mock_dig:
        eng.recognize_digits(strip_out)
    dig_prompt = mock_dig.call_args.args[0]
    assert "1 (straight stroke) vs 7" in dig_prompt
    for forbidden in ("318", "200", "100", "300", "400", "500"):
        assert forbidden not in dig_prompt

    with patch.object(eng, "_call_generate", return_value='{"number":"65","price":"100"}') as mock_pair:
        eng.recognize_zone_pair(strip_out, strip_out)
    pair_prompt = mock_pair.call_args.args[0]
    assert "0-9" in pair_prompt and "multiples of 5 or 10" in pair_prompt
    assert "Never invent or copy placeholder values." in pair_prompt
    for forbidden in ("318", "200", "100", "300", "400", "500"):
        assert forbidden not in pair_prompt


def test_execute_sheet_ocr_uses_single_strip_for_ollama(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure _execute_sheet_ocr calls recognize_zone_strip ONCE per zone for Ollama while keeping row crops."""
    from unittest.mock import patch

    from backend.ocr_engine import OllamaVLMEngine, ZoneOCRRow

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "ollama_strip.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            s = client.post(
                "/api/sheets/upload",
                files={"file": ("ollama_strip.png", fh, "image/png")},
                data={"customer_name": "StripTest", "grand_total": "300"},
            ).json()
        sid = s["id"]
        p0 = client.get(f"/api/sheets/{sid}/grid").json()["column_pairs"][0]
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 300,
                    }
                ]
            },
        )

        from decimal import Decimal

        with (
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(
                OllamaVLMEngine,
                "recognize_zone_strip",
                return_value=[
                    ZoneOCRRow(0, "318", "200", "318", "200", Decimal("0.9")),
                    ZoneOCRRow(1, "456", "100", "456", "100", Decimal("0.9")),
                ],
            ) as mock_strip,
        ):
            res = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "ollama", "skip_blank": True})

        assert res.status_code == 200
        assert mock_strip.call_count == 1
        data = res.json()
        assert data["entry_count"] == 2
        assert data["checksums"]["is_valid"] is True
        assert data["entries"][0]["verified_number"] == "318"
        assert data["entries"][0]["verified_price"] == 200
        assert data["entries"][0]["number_crop_url"] is not None
        assert data["entries"][1]["verified_number"] == "456"
        assert data["entries"][1]["verified_price"] == 100


def test_prepare_cell_suppresses_border_lines_and_api_returns_hints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify border-line suppression in RapidOCR prep and non-destructive hints in sheet/entries APIs."""
    import cv2
    import numpy as np

    from backend.ocr_engine import _prepare_cell_for_rapidocr

    # 1. Synthetic white cell with a dark vertical grid border line near the outer left edge
    cell = np.full((50, 100, 3), 255, dtype=np.uint8)
    cell[:, 7] = (10, 10, 10)  # inside outer 6% after trimming 6px -> sits at col 1 of cropped image
    cell[15:35, 48:53] = (20, 20, 20)  # short digit-like stroke in center must remain
    cell_path = tmp_path / "border_cell.png"
    cv2.imwrite(str(cell_path), cell)

    prepared = _prepare_cell_for_rapidocr(cell_path)
    gray = cv2.cvtColor(prepared, cv2.COLOR_BGR2GRAY)
    # Center stroke preserved (dark pixels exist near center)
    h, w = gray.shape
    assert gray[h // 4 : (3 * h) // 4, w // 3 : (2 * w) // 3].min() < 120
    # Left border region (first 30px = 14px pad + suppressed edge band) is clean white (no vertical line)
    assert gray[:, :22].min() > 240

    # 2. API endpoints GET /api/sheets/{id} and GET /api/sheets/{id}/entries include hints without mutating values
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "hints_sheet.png", num_pairs=1, num_rows=4)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            s = client.post(
                "/api/sheets/upload",
                files={"file": ("hints_sheet.png", fh, "image/png")},
                data={"customer_name": "HintsTest", "grand_total": "206"},
            ).json()
        sid = s["id"]
        zid = client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col1",
                        "category": "บน",
                        "x": 0.1,
                        "y": 0.1,
                        "w": 0.4,
                        "h": 0.5,
                        "split_ratio": 0.55,
                        "expected_subtotal": 206,
                    }
                ]
            },
        ).json()["zones"][0]["id"]

        put_res = client.put(
            f"/api/sheets/{sid}/entries",
            json={
                "entries": [
                    {
                        "zone_id": zid,
                        "row_index": 0,
                        "category": "บน",
                        "verified_number": "65",
                        "verified_price": 100,
                        "is_blank": False,
                        "is_verified": False,
                    },
                    {
                        "zone_id": zid,
                        "row_index": 1,
                        "category": "บน",
                        "verified_number": "58",
                        "verified_price": 106,
                        "is_blank": False,
                        "is_verified": False,
                    },
                ]
            },
        )
        assert put_res.status_code == 200

        for endpoint in (f"/api/sheets/{sid}", f"/api/sheets/{sid}/entries"):
            res = client.get(endpoint)
            assert res.status_code == 200
            entries = res.json()["entries"]
            row1 = next(e for e in entries if e["row_index"] == 1)
            # Never auto-overwritten!
            assert row1["verified_number"] == "58"
            assert row1["verified_price"] == 106
            assert isinstance(row1["hints"], list)
            assert any(
                h["type"] == "PERMUTATION_SUGGESTION" and h["suggested_number"] == "56"
                for h in row1["hints"]
            )
            assert any(h["type"] == "UNUSUAL_PRICE" for h in row1["hints"])


def test_ollama_pair_no_double_fallback_and_runtime_status(tmp_path: Path) -> None:
    """recognize_zone_pair must not trigger recognize_digits fallback; get_ollama_runtime_status handles /api/ps."""
    from unittest.mock import MagicMock, patch

    from backend.ocr_engine import OllamaVLMEngine, get_ollama_runtime_status

    dummy_img = tmp_path / "dummy.png"
    dummy_img.write_bytes(b"fake")

    eng = OllamaVLMEngine(model="qwen2.5vl:3b")
    with (
        patch.object(eng, "_call_generate", return_value='not-json number: "123", price: "50"') as mock_gen,
        patch.object(eng, "recognize_digits") as mock_dig,
    ):
        num_res, price_res = eng.recognize_zone_pair(dummy_img, dummy_img)
    assert mock_gen.call_count == 1
    mock_dig.assert_not_called()
    assert num_res.text == "123"
    assert price_res.text == "50"

    # Unparseable non-JSON without digits returns empty without calling recognize_digits
    with (
        patch.object(eng, "_call_generate", return_value="sorry cannot read") as mock_gen2,
        patch.object(eng, "recognize_digits") as mock_dig2,
    ):
        num_res2, price_res2 = eng.recognize_zone_pair(dummy_img, dummy_img)
    assert mock_gen2.call_count == 1
    mock_dig2.assert_not_called()
    assert num_res2.text == ""
    assert price_res2.text == ""

    # get_ollama_runtime_status: 100% GPU
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "models": [
            {
                "name": "qwen2.5vl:3b",
                "size": 2400 * 1024 * 1024,
                "size_vram": 2400 * 1024 * 1024,
            }
        ]
    }
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False
    mock_client.get.return_value = mock_resp
    with patch("backend.ocr_engine.httpx.Client", return_value=mock_client):
        st_gpu = get_ollama_runtime_status("http://localhost:11434")
    assert st_gpu == {
        "loaded": True,
        "model": "qwen2.5vl:3b",
        "vram_mb": 2400,
        "ram_mb": 0,
        "on_gpu": True,
    }

    # get_ollama_runtime_status: unreachable Ollama fails gracefully
    with patch("backend.ocr_engine.httpx.Client", side_effect=RuntimeError("down")):
        st_down = get_ollama_runtime_status("http://localhost:11434")
    assert st_down == {
        "loaded": False,
        "model": None,
        "vram_mb": 0,
        "ram_mb": 0,
        "on_gpu": False,
    }


def test_hybrid_mode_uses_at_most_one_strip_per_zone_and_cancel_ocr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hybrid mode must call recognize_zone_strip at most once per zone (0 if all pass) and never loop VLM pairs."""
    import threading
    import time
    from decimal import Decimal
    from unittest.mock import patch

    from backend.ocr_engine import (
        OCRResult,
        OllamaVLMEngine,
        RapidOCREngine,
        ZoneOCRRow,
    )

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "hybrid_strip.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        info = client.get("/api/system/info").json()
        assert "ollama_runtime" in info
        assert {"loaded", "model", "vram_mb", "ram_mb", "on_gpu"}.issubset(
            info["ollama_runtime"].keys()
        )

        with sample_file.open("rb") as fh:
            s = client.post(
                "/api/sheets/upload",
                files={"file": ("hybrid_strip.png", fh, "image/png")},
                data={"customer_name": "HybridTest", "grand_total": "300"},
            ).json()
        sid = s["id"]
        pairs = client.get(f"/api/sheets/{sid}/grid").json()["column_pairs"]
        p0, p1 = pairs[0], pairs[1]
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 300,
                    },
                    {
                        "label": "Col2",
                        "category": "ท้ายที่ 1",
                        "x": p1["x"],
                        "y": p1["y"],
                        "w": p1["w"],
                        "h": p1["h"],
                        "split_ratio": p1["split_ratio"],
                        "expected_subtotal": 0,
                    },
                ]
            },
        )

        # Case A: BOTH rows in Col1 fail RapidOCR -> EXACTLY 1 recognize_zone_strip call, 0 ollama pair calls
        with (
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(
                RapidOCREngine,
                "recognize_zone_pair",
                side_effect=[
                    (
                        OCRResult("12", "12", Decimal("0.50")),  # wrong length & low conf
                        OCRResult("100", "100", Decimal("0.90")),
                    ),
                    (
                        OCRResult("999", "999", Decimal("0.40")),  # low conf
                        OCRResult("106", "106", Decimal("0.90")),  # non-multiple of 5
                    ),
                ],
            ),
            patch.object(
                OllamaVLMEngine,
                "recognize_zone_strip",
                return_value=[
                    ZoneOCRRow(0, "318", "200", "318", "200", Decimal("0.9")),
                    ZoneOCRRow(1, "456", "100", "456", "100", Decimal("0.9")),
                ],
            ) as mock_strip,
            patch.object(OllamaVLMEngine, "recognize_zone_pair") as mock_ollama_pair,
        ):
            res_a = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "hybrid", "skip_blank": True})
        assert res_a.status_code == 200
        assert mock_strip.call_count == 1
        mock_ollama_pair.assert_not_called()
        entries_a = res_a.json()["entries"]
        # Row 0: RapidOCR number was weak (replaced by "318"), price "100" @ 0.90 was valid (preserved!)
        assert entries_a[0]["verified_number"] == "318" and entries_a[0]["verified_price"] == 100
        # Row 1: RapidOCR number was low conf ("456") AND price "106" % 5 != 0 ("100") -> both replaced
        assert entries_a[1]["verified_number"] == "456" and entries_a[1]["verified_price"] == 100

        # Case B: Only row 1 fails RapidOCR -> row 0 keeps RapidOCR value, mini-strip sends ONLY row 1
        with (
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(
                RapidOCREngine,
                "recognize_zone_pair",
                side_effect=[
                    (
                        OCRResult("111", "111", Decimal("0.95")),  # confident & valid
                        OCRResult("100", "100", Decimal("0.95")),
                    ),
                    (
                        OCRResult("99", "99", Decimal("0.45")),  # uncertain
                        OCRResult("100", "100", Decimal("0.90")),
                    ),
                ],
            ),
            patch.object(
                OllamaVLMEngine,
                "recognize_zone_strip",
                return_value=[
                    ZoneOCRRow(0, "777", "200", "777", "200", Decimal("0.9")),
                ],
            ) as mock_strip_b,
            patch.object(OllamaVLMEngine, "recognize_zone_pair") as mock_ollama_pair_b,
        ):
            res_b = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "hybrid", "skip_blank": True})
        assert res_b.status_code == 200
        assert mock_strip_b.call_count == 1
        assert mock_strip_b.call_args.kwargs["expected_rows"] == 1
        assert mock_strip_b.call_args.kwargs["num_predict"] == 96
        mock_ollama_pair_b.assert_not_called()
        entries_b = res_b.json()["entries"]
        assert entries_b[0]["verified_number"] == "111" and entries_b[0]["verified_price"] == 100
        # Row 1: number was weak (replaced by "777"), price "100" @ 0.90 was valid (preserved!)
        assert entries_b[1]["verified_number"] == "777" and entries_b[1]["verified_price"] == 100

        # Case C: ALL rows pass RapidOCR -> 0 calls to recognize_zone_strip and 0 ollama pair calls
        with (
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(
                RapidOCREngine,
                "recognize_zone_pair",
                return_value=(
                    OCRResult("123", "123", Decimal("0.95")),
                    OCRResult("100", "100", Decimal("0.95")),
                ),
            ),
            patch.object(OllamaVLMEngine, "recognize_zone_strip") as mock_strip_c,
            patch.object(OllamaVLMEngine, "recognize_zone_pair") as mock_ollama_pair_c,
        ):
            res_c = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "hybrid", "skip_blank": True})
        assert res_c.status_code == 200
        mock_strip_c.assert_not_called()
        mock_ollama_pair_c.assert_not_called()

        # Case D: POST /api/sheets/{id}/ocr/cancel stops a running job cleanly
        idle_cancel = client.post(f"/api/sheets/{sid}/ocr/cancel").json()
        assert idle_cancel["cancelled"] is False

        entered_strip = threading.Event()
        release_strip = threading.Event()

        def slow_strip(*_args, **_kwargs):
            entered_strip.set()
            release_strip.wait(timeout=3.0)
            return [
                ZoneOCRRow(0, "123", "100", "123", "100", Decimal("0.9")),
                ZoneOCRRow(1, "456", "100", "456", "100", Decimal("0.9")),
            ]

        with (
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", side_effect=slow_strip),
        ):
            start_res = client.post(
                f"/api/sheets/{sid}/ocr/start",
                json={"engine": "ollama", "skip_blank": True},
            )
            assert start_res.status_code == 200
            assert entered_strip.wait(timeout=2.0)

            cancel_res = client.post(f"/api/sheets/{sid}/ocr/cancel")
            assert cancel_res.status_code == 200
            assert cancel_res.json()["cancelled"] is True
            assert cancel_res.json()["status"] == "cancelling"

            release_strip.set()
            final_st = None
            for _ in range(50):
                st = client.get(f"/api/sheets/{sid}/ocr/status").json()
                if st["status"] == "cancelled":
                    final_st = st
                    break
                time.sleep(0.05)

        assert final_st is not None, "OCR job did not transition to cancelled"
        assert final_st["cancel_requested"] is True
        assert final_st["eta_seconds"] is None


def test_rapidocr_tight_ink_fallback_and_resilient_hybrid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify RapidOCR rec-only fallback (48px tight-ink crop), 45s timeout, and resilient Hybrid."""
    from decimal import Decimal
    from unittest.mock import patch

    from backend.ocr_engine import (
        OCRResult,
        OllamaVLMEngine,
        RapidOCREngine,
    )

    assert config.OLLAMA_TIMEOUT_SECONDS == 45.0

    # 1. Create a synthetic cell image with dark handwritten-like ink inside white margin
    cell = np.full((60, 120, 3), 255, dtype=np.uint8)
    cv2.putText(cell, "427", (25, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 3)
    cell_path = tmp_path / "tight_num.png"
    cv2.imwrite(str(cell_path), cell)

    seen_calls: list[tuple[tuple[int, ...], dict]] = []

    # 1a. Fast primary path: confident & valid rec-only read skips det entirely (1 call only!)
    def fake_fast_rec_only(img, **kwargs):
        seen_calls.append((img.shape, kwargs))
        return ([["427", 0.91]], 0.01)

    eng = RapidOCREngine()
    eng._engine = fake_fast_rec_only
    res_fast = eng.recognize_digits(cell_path, expected_digits=3)
    assert res_fast.text == "427"
    assert len(seen_calls) == 1
    assert seen_calls[0][0][0] == 48
    assert seen_calls[0][1] == {"use_det": False, "use_cls": False, "use_rec": True}

    # 1b. Wrong digit length from rec-only falls back to det+rec (never cls)
    seen_calls.clear()

    def fake_wrong_len_fallback(img, **kwargs):
        seen_calls.append((img.shape, kwargs))
        if kwargs.get("use_det") is False:
            return ([["24", 0.88]], 0.01)
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "427", 0.87]], 0.01)

    eng._engine = fake_wrong_len_fallback
    res_len = eng.recognize_digits(cell_path, expected_digits=3)
    assert res_len.text == "427"
    assert len(seen_calls) == 2
    assert seen_calls[0][1] == {"use_det": False, "use_cls": False, "use_rec": True}
    assert seen_calls[1][1] == {"use_det": True, "use_cls": False, "use_rec": True}

    # 1c. Exception in rec-only falls back cleanly to det+rec
    seen_calls.clear()

    def fake_exc_fallback(img, **kwargs):
        seen_calls.append((img.shape, kwargs))
        if kwargs.get("use_det") is False:
            raise RuntimeError("rec-only error")
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "23", 0.85]], 0.01)

    eng._engine = fake_exc_fallback
    res_exc = eng.recognize_digits(cell_path, expected_digits=2)
    assert res_exc.text == "23"
    assert len(seen_calls) == 2
    assert seen_calls[1][1] == {"use_det": True, "use_cls": False, "use_rec": True}

    # 1d. Confidence 0.60 stays on fast rec-only path (>= 0.55); < 0.55 triggers det+rec fallback
    seen_calls.clear()

    def fake_mid_conf_fast(img, **kwargs):
        seen_calls.append((img.shape, kwargs))
        return ([["427", 0.60]], 0.01)

    eng._engine = fake_mid_conf_fast
    res_mid = eng.recognize_digits(cell_path, expected_digits=3)
    assert res_mid.text == "427"
    assert len(seen_calls) == 1

    seen_calls.clear()

    def fake_low_conf_fallback(img, **kwargs):
        seen_calls.append((img.shape, kwargs))
        if kwargs.get("use_det") is False:
            return ([["421", 0.50]], 0.01)
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "427", 0.90]], 0.01)

    eng._engine = fake_low_conf_fallback
    res_low = eng.recognize_digits(cell_path, expected_digits=3)
    assert res_low.text == "427"
    assert len(seen_calls) == 2

    # 1e. Empty rec-only triggers fallback
    seen_calls.clear()

    def fake_empty_call(img, **kwargs):
        seen_calls.append((img.shape, kwargs))
        if kwargs.get("use_det") is False:
            return (None, 0.01)
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "23", 0.85]], 0.01)

    eng._engine = fake_empty_call
    res_empty = eng.recognize_digits(cell_path, expected_digits=2)
    assert res_empty.text == "23"
    assert len(seen_calls) == 2

    # 1f. Price "0" from rec-only triggers fallback and prefers non-zero "100"
    def fake_zero_price_call(_img, **kwargs):
        if kwargs.get("use_det") is False:
            return ([["0", 0.70]], 0.01)
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "M0o", 0.86]], 0.01)

    eng._engine = fake_zero_price_call
    res_price = eng.recognize_digits(cell_path, expected_digits=None)
    assert res_price.text == "100"

    # 1g. Fallback callable that does not accept kwargs falls back to engine(img)
    def fake_no_kwargs(img):
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "99", 0.89]], 0.01)

    eng._engine = fake_no_kwargs
    res_nokw = eng.recognize_digits(cell_path, expected_digits=2)
    assert res_nokw.text == "99"

    # 2. Hybrid mode gracefully keeps RapidOCR results when Ollama times out / raises
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "hybrid_resilient.png", num_pairs=1, num_rows=4)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            s = client.post(
                "/api/sheets/upload",
                files={"file": ("hybrid_resilient.png", fh, "image/png")},
                data={"customer_name": "ResilientTest", "grand_total": "200"},
            ).json()
        sid = s["id"]
        p0 = client.get(f"/api/sheets/{sid}/grid").json()["column_pairs"][0]
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                        "expected_subtotal": 200,
                    }
                ]
            },
        )

        import backend.app as app_module

        orig_slice = app_module.slice_zone_rows
        row_id_map: dict[int, int] = {}

        def track_slice(*args, **kwargs):
            sliced = orig_slice(*args, **kwargs)
            for r in sliced:
                row_id_map[id(r["number_img"])] = r["row_index"]
            return sliced

        def fake_rapid_pair(num_input, price_input, expected_digits=None):
            del expected_digits
            assert isinstance(num_input, np.ndarray)
            assert isinstance(price_input, np.ndarray)
            if row_id_map[id(num_input)] == 0:
                return (
                    OCRResult("123", "123", Decimal("0.92")),
                    OCRResult("100", "100", Decimal("0.95")),
                )
            return (
                OCRResult("45", "45", Decimal("0.55")),  # triggers Ollama fallback
                OCRResult("100", "100", Decimal("0.90")),
            )

        with (
            patch.object(app_module, "slice_zone_rows", side_effect=track_slice),
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(
                RapidOCREngine,
                "recognize_zone_pair",
                side_effect=fake_rapid_pair,
            ),
            patch.object(
                OllamaVLMEngine,
                "recognize_zone_strip",
                side_effect=RuntimeError("Ollama timed out after 45s"),
            ),
        ):
            res_h = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "hybrid", "skip_blank": True})

        assert res_h.status_code == 200
        data_h = res_h.json()
        assert data_h["entry_count"] == 2
        assert data_h["entries"][0]["verified_number"] == "123"
        assert data_h["entries"][0]["verified_price"] == 100
        # Row 1 kept RapidOCR output instead of crashing the whole job
        assert data_h["entries"][1]["verified_number"] == "45"
        assert data_h["entries"][1]["verified_price"] == 100
        raw_ocr = data_h["sheet"]["raw_ocr"]
        assert isinstance(raw_ocr, dict)
        assert "Ollama timed out after 45s" in raw_ocr["zones"][0]["ollama_fallback_error"]


def test_rapidocr_thread_safe_load_and_parallel_row_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify RapidOCREngine._ensure_loaded() locks cleanly and parallel OCR preserves row order."""
    import sys
    import threading
    import time
    import types
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    from unittest.mock import patch

    from backend.ocr_engine import OCRResult, RapidOCREngine

    # 1. Thread-safe single initialization under contention
    init_calls = 0
    init_lock = threading.Lock()

    class FakeRapidOCR:
        def __init__(self, use_cls: bool = False) -> None:
            nonlocal init_calls
            time.sleep(0.05)
            with init_lock:
                init_calls += 1
            self.use_cls = use_cls

    fake_mod = types.SimpleNamespace(RapidOCR=FakeRapidOCR)
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", fake_mod)

    eng = RapidOCREngine()
    with ThreadPoolExecutor(max_workers=6) as pool:
        loaded = list(pool.map(lambda _: eng._ensure_loaded(), range(6)))

    assert init_calls == 1
    assert all(obj is loaded[0] for obj in loaded)
    assert loaded[0].use_cls is False

    # 2. Parallel rapidocr execution preserves exact row order and logs elapsed time per zone
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "parallel_sheet.png", num_pairs=1, num_rows=4)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            s = client.post(
                "/api/sheets/upload",
                files={"file": ("parallel_sheet.png", fh, "image/png")},
                data={"customer_name": "ParallelTest"},
            ).json()
        sid = s["id"]
        p0 = client.get(f"/api/sheets/{sid}/grid").json()["column_pairs"][0]
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                    }
                ]
            },
        )

        import backend.app as app_module

        orig_slice = app_module.slice_zone_rows
        row_id_map: dict[int, int] = {}

        def track_slice(*args, **kwargs):
            sliced = orig_slice(*args, **kwargs)
            for r in sliced:
                row_id_map[id(r["number_img"])] = r["row_index"]
            return sliced

        # Force row 0 to finish slower than rows 1-3 to prove row order is preserved
        def fake_pair_with_out_of_order_finish(num_input, price_input, expected_digits=None):
            del expected_digits
            assert isinstance(num_input, np.ndarray)
            assert isinstance(price_input, np.ndarray)
            row_idx = row_id_map[id(num_input)]
            time.sleep(0.06 if row_idx == 0 else 0.005)
            return (
                OCRResult(f"{100 + row_idx}", f"{100 + row_idx}", Decimal("0.95")),
                OCRResult(f"{(row_idx + 1) * 10}", f"{(row_idx + 1) * 10}", Decimal("0.95")),
            )

        with (
            patch.object(app_module, "slice_zone_rows", side_effect=track_slice),
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(
                RapidOCREngine,
                "recognize_zone_pair",
                side_effect=fake_pair_with_out_of_order_finish,
            ),
        ):
            res = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "rapidocr", "skip_blank": False})

        assert res.status_code == 200
        entries = res.json()["entries"]
        assert [e["row_index"] for e in entries] == [0, 1, 2, 3]
        assert [e["verified_number"] for e in entries] == ["100", "101", "102", "103"]
        assert [e["verified_price"] for e in entries] == [10, 20, 30, 40]

        captured = capsys.readouterr().out
        assert f"[OCR] Sheet #{sid} Zone 1 (4 rows) via rapidocr:" in captured
        assert "s" in captured


def test_mini_strip_dimensions_and_hybrid_chunking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """save_uncertain_mini_strip stays <= 280px wide; hybrid chunks >6 uncertain rows and maps indices."""
    from decimal import Decimal
    from unittest.mock import patch

    from backend.image_ops import read_image, save_uncertain_mini_strip
    from backend.ocr_engine import OCRResult, OllamaVLMEngine, RapidOCREngine, ZoneOCRRow

    # 1. Direct unit test of save_uncertain_mini_strip
    pairs_paths: list[tuple[Path, Path]] = []
    for i in range(3):
        n_img = np.full((60, 180, 3), 255, dtype=np.uint8)
        p_img = np.full((60, 160, 3), 255, dtype=np.uint8)
        cv2.putText(n_img, f"{100 + i}", (18, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 3)
        cv2.putText(p_img, "100", (18, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 3)
        np_path = tmp_path / f"n_{i}.png"
        pp_path = tmp_path / f"p_{i}.png"
        cv2.imwrite(str(np_path), n_img)
        cv2.imwrite(str(pp_path), p_img)
        pairs_paths.append((np_path, pp_path))

    mini_out = tmp_path / "mini_3.jpg"
    save_uncertain_mini_strip(pairs_paths, mini_out, max_width=280, row_height=44)
    assert mini_out.exists()
    mini_img = read_image(mini_out)
    mh, mw = mini_img.shape[:2]
    assert mw <= 280
    assert mh == 3 * 44 + 2  # 3 rows + two 1px horizontal separators

    # 2. Hybrid chunking with 8 uncertain rows out of 10 rows (confident rows: 0 and 5)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "chunk_sheet.png", num_pairs=1, num_rows=10)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            s = client.post(
                "/api/sheets/upload",
                files={"file": ("chunk_sheet.png", fh, "image/png")},
                data={"customer_name": "ChunkTest"},
            ).json()
        sid = s["id"]
        p0 = client.get(f"/api/sheets/{sid}/grid").json()["column_pairs"][0]
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col1",
                        "category": "ท้ายที่ 1",
                        "x": p0["x"],
                        "y": p0["y"],
                        "w": p0["w"],
                        "h": p0["h"],
                        "split_ratio": p0["split_ratio"],
                    }
                ]
            },
        )

        import backend.app as app_module

        orig_slice = app_module.slice_zone_rows
        row_id_map: dict[int, int] = {}

        def track_slice(*args, **kwargs):
            sliced = orig_slice(*args, **kwargs)
            for r in sliced:
                row_id_map[id(r["number_img"])] = r["row_index"]
            return sliced

        confident_rows = {0: ("111", "10"), 5: ("555", "50")}

        def fake_rapid_pair(num_input, price_input, expected_digits=None):
            del expected_digits
            assert isinstance(num_input, np.ndarray)
            assert isinstance(price_input, np.ndarray)
            row_idx = row_id_map[id(num_input)]
            if row_idx in confident_rows:
                n, p = confident_rows[row_idx]
                return (
                    OCRResult(n, n, Decimal("0.96")),
                    OCRResult(p, p, Decimal("0.96")),
                )
            return (
                OCRResult("9", "9", Decimal("0.40")),  # uncertain
                OCRResult("10", "10", Decimal("0.90")),
            )

        observed_calls: list[dict[str, object]] = []

        def fake_strip(strip_path, *, expected_rows=None, expected_digits=None, num_predict=None):
            s_img = read_image(strip_path)
            observed_calls.append(
                {
                    "width": s_img.shape[1],
                    "expected_rows": expected_rows,
                    "expected_digits": expected_digits,
                    "num_predict": num_predict,
                }
            )
            if len(observed_calls) == 1:
                # Uncertain chunk 0 = original indices [1, 2, 3, 4, 6, 7]
                # Return out-of-order row_index tags to verify row_index mapping
                return [
                    ZoneOCRRow(5, "707", "70", "707", "70", Decimal("0.90")),
                    ZoneOCRRow(0, "201", "20", "201", "20", Decimal("0.90")),
                    ZoneOCRRow(1, "202", "20", "202", "20", Decimal("0.90")),
                    ZoneOCRRow(2, "203", "20", "203", "20", Decimal("0.90")),
                    ZoneOCRRow(3, "204", "20", "204", "20", Decimal("0.90")),
                    ZoneOCRRow(4, "606", "60", "606", "60", Decimal("0.90")),
                ]
            # Uncertain chunk 1 = original indices [8, 9]
            return [
                ZoneOCRRow(0, "808", "80", "808", "80", Decimal("0.90")),
                ZoneOCRRow(1, "909", "90", "909", "90", Decimal("0.90")),
            ]

        with (
            patch.object(app_module, "slice_zone_rows", side_effect=track_slice),
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(RapidOCREngine, "recognize_zone_pair", side_effect=fake_rapid_pair),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", side_effect=fake_strip),
        ):
            res = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "hybrid", "skip_blank": False})

        assert res.status_code == 200
        assert len(observed_calls) == 2
        assert observed_calls[0]["width"] <= 280
        assert observed_calls[0]["expected_rows"] == 6
        assert observed_calls[0]["num_predict"] == 192
        assert observed_calls[1]["width"] <= 280
        assert observed_calls[1]["expected_rows"] == 2
        assert observed_calls[1]["num_predict"] == 96

        entries = res.json()["entries"]
        assert [e["row_index"] for e in entries] == list(range(10))
        assert [e["verified_number"] for e in entries] == [
            "111", "201", "202", "203", "204", "555", "606", "707", "808", "909"
        ]
        # Confident valid RapidOCR price "10" @ 0.90 on uncertain-number rows MUST be preserved
        assert [e["verified_price"] for e in entries] == [10, 10, 10, 10, 10, 50, 10, 10, 10, 10]


def test_draw_summary_by_customer_winners_and_xlsx_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify per-customer rollup, per-sheet winners, all_winners, and 3-sheet draw XLSX export."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "settle_sheet.png", num_pairs=1, num_rows=2)

    def _create_sheet_with_entry(
        client: TestClient, draw_id: int, customer_name: str, number: str, price: int, filename: str
    ) -> int:
        with sample_file.open("rb") as fh:
            sheet = client.post(
                "/api/sheets/upload",
                files={"file": (filename, fh, "image/png")},
                data={"customer_name": customer_name, "draw_period_id": str(draw_id), "grand_total": str(price)},
            ).json()
        sid = sheet["id"]
        zid = client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Z1",
                        "category": "ท้ายที่ 1",
                        "x": 0.1,
                        "y": 0.1,
                        "w": 0.5,
                        "h": 0.5,
                        "split_ratio": 0.5,
                        "expected_subtotal": price,
                    }
                ]
            },
        ).json()["zones"][0]["id"]
        client.put(
            f"/api/sheets/{sid}/entries",
            json={
                "entries": [
                    {
                        "zone_id": zid,
                        "row_index": 0,
                        "category": "ท้ายที่ 1",
                        "verified_number": number,
                        "verified_price": price,
                        "is_blank": False,
                        "is_verified": True,
                    }
                ]
            },
        )
        assert client.post(f"/api/sheets/{sid}/verify", json={}).status_code == 200
        assert client.post(f"/api/sheets/{sid}/calculate", json={}).status_code == 200
        return sid

    with TestClient(app) as client:
        draw = client.post("/api/draws", json={"draw_date": "2026-07-01", "label": "July 1"}).json()
        draw_id = draw["id"]
        assert client.put(
            f"/api/draws/{draw_id}/winning",
            json={"prize_1st_last3": "123", "prize_bottom_2": "88"},
        ).status_code == 200

        # Ann: 2 sheets (one winner 123@100 -> payout 50,000, one non-winner 999@50)
        s_ann_win = _create_sheet_with_entry(client, draw_id, "Ann", "123", 100, "ann1.png")
        _create_sheet_with_entry(client, draw_id, "Ann", "999", 50, "ann2.png")
        # Blank customer name -> normalized to "ไม่ระบุชื่อ"
        _create_sheet_with_entry(client, draw_id, "", "456", 200, "anon.png")

        sum_res = client.get(f"/api/draws/{draw_id}/summary")
        assert sum_res.status_code == 200
        summary = sum_res.json()

        assert summary["sheet_count"] == 3
        assert summary["calculated_sheet_count"] == 3
        assert summary["winning_records"] == 1
        assert summary["total_gross"] == "350"
        assert summary["total_payout"] == "50000"

        # by_customer sorted by total_payout desc then total_gross desc
        by_cust = summary["by_customer"]
        assert len(by_cust) == 2
        assert by_cust[0]["customer_name"] == "Ann"
        assert by_cust[0]["sheet_count"] == 2
        assert by_cust[0]["winning_records"] == 1
        assert by_cust[0]["total_gross"] == "150"
        assert by_cust[0]["total_payout"] == "50000"
        assert by_cust[1]["customer_name"] == "ไม่ระบุชื่อ"
        assert by_cust[1]["sheet_count"] == 1
        assert by_cust[1]["winning_records"] == 0
        assert by_cust[1]["total_gross"] == "200"
        assert by_cust[1]["total_payout"] == "0"

        # per-sheet winners enriched
        ann_win_sheet = next(s for s in summary["by_sheet"] if s["sheet_id"] == s_ann_win)
        assert ann_win_sheet["winning_records"] == 1
        assert len(ann_win_sheet["winners"]) == 1
        assert ann_win_sheet["winners"][0]["number"] == "123"
        assert ann_win_sheet["winners"][0]["payout_amount"] == "50000"

        # flat all_winners
        assert len(summary["all_winners"]) == 1
        assert summary["all_winners"][0]["sheet_id"] == s_ann_win
        assert summary["all_winners"][0]["customer_name"] == "Ann"
        assert summary["all_winners"][0]["number"] == "123"
        assert summary["all_winners"][0]["payout_amount"] == "50000"

        # Export 4-sheet Excel workbook
        xlsx_res = client.get(f"/api/draws/{draw_id}/export/xlsx")
        assert xlsx_res.status_code == 200
        assert "spreadsheetml.sheet" in xlsx_res.headers.get("content-type", "")
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
        assert wb.sheetnames == ["สรุปตามลูกค้า", "สรุปแยกตามใบ", "รายการถูกรางวัล", "ยอดรวมแยกตามเลข"]
        assert wb["สรุปตามลูกค้า"].max_row == 3  # header + 2 customers
        assert wb["สรุปแยกตามใบ"].max_row == 4  # header + 3 sheets
        assert wb["รายการถูกรางวัล"].max_row == 2  # header + 1 winner
        assert wb["สรุปตามลูกค้า"].cell(2, 1).value == "Ann"
        assert wb["รายการถูกรางวัล"].cell(2, 4).value == "123"


def test_ollama_model_selection_and_system_info(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Ollama model listing, explicit vs default availability, and OCR endpoint pass-through."""
    from unittest.mock import MagicMock, patch

    from backend.ocr_engine import (
        RECOMMENDED_OLLAMA_MODELS,
        HybridLocalOCREngine,
        OCRResult,
        OllamaVLMEngine,
        RapidOCREngine,
        ZoneOCRRow,
        get_ocr_engine,
        list_installed_ollama_models,
    )
    from decimal import Decimal

    assert RECOMMENDED_OLLAMA_MODELS == ("granite3.2-vision:2b", "qwen2.5vl:3b")

    # 1. Direct factory checks
    ollama_eng = get_ocr_engine("ollama", ollama_model="granite3.2-vision:2b")
    assert isinstance(ollama_eng, OllamaVLMEngine)
    assert ollama_eng.model == "granite3.2-vision:2b"

    hybrid_eng = get_ocr_engine("hybrid", ollama_model="granite3.2-vision:2b")
    assert isinstance(hybrid_eng, HybridLocalOCREngine)
    assert hybrid_eng.ollama.model == "granite3.2-vision:2b"

    # 2. Availability checks with mocked /api/tags returning only granite3.2-vision:2b
    def _make_tags_client(models_payload: list[dict[str, str]]) -> MagicMock:
        resp = MagicMock()
        resp.json.return_value = {"models": models_payload}
        resp.raise_for_status.return_value = None
        client = MagicMock()
        client.__enter__.return_value = client
        client.__exit__.return_value = False
        client.get.return_value = resp
        return client

    with patch(
        "backend.ocr_engine.httpx.Client",
        return_value=_make_tags_client([{"name": "granite3.2-vision:2b"}]),
    ):
        assert list_installed_ollama_models() == ["granite3.2-vision:2b"]

        default_eng = OllamaVLMEngine()
        ok_def, msg_def = default_eng.is_available()
        assert ok_def is True
        assert "granite3.2-vision:2b" in msg_def
        assert default_eng.model == "granite3.2-vision:2b"

        explicit_qwen = OllamaVLMEngine(model="qwen2.5vl:3b")
        ok_exp, msg_exp = explicit_qwen.is_available()
        assert ok_exp is False
        assert "qwen2.5vl:3b" in msg_exp

        explicit_granite = OllamaVLMEngine(model="granite3.2-vision:2b")
        ok_g, msg_g = explicit_granite.is_available()
        assert ok_g is True
        assert "granite3.2-vision:2b" in msg_g

    # Connection error returns []
    failing_client = MagicMock()
    failing_client.__enter__.return_value = failing_client
    failing_client.__exit__.return_value = False
    failing_client.get.side_effect = RuntimeError("connection refused")
    with patch("backend.ocr_engine.httpx.Client", return_value=failing_client):
        assert list_installed_ollama_models() == []

    # 3. API integration: /api/system/info + POST /api/sheets/{id}/ocr + single-zone OCR
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "model_sel_sheet.png", num_pairs=1, num_rows=2)

    with TestClient(app) as client:
        with patch(
            "backend.ocr_engine.httpx.Client",
            return_value=_make_tags_client([{"name": "granite3.2-vision:2b"}, {"name": "llava:7b"}]),
        ):
            info = client.get("/api/system/info").json()
        assert info["recommended_ollama_models"] == ["granite3.2-vision:2b", "qwen2.5vl:3b"]
        assert info["ollama_models"] == ["granite3.2-vision:2b", "llava:7b"]

        with sample_file.open("rb") as fh:
            sheet = client.post(
                "/api/sheets/upload",
                files={"file": ("model_sel_sheet.png", fh, "image/png")},
                data={"customer_name": "ModelTest"},
            ).json()
        sid = sheet["id"]
        zid = client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Z1",
                        "category": "ท้ายที่ 1",
                        "x": 0.08,
                        "y": 0.13,
                        "w": 0.84,
                        "h": 0.78,
                        "split_ratio": 0.5,
                    }
                ]
            },
        ).json()["zones"][0]["id"]

        seen_models: list[str] = []

        def fake_strip(self, _strip_path, **_kwargs):
            seen_models.append(self.model)
            return [
                ZoneOCRRow(0, "123", "100", "123", "100", Decimal("0.92")),
                ZoneOCRRow(1, "456", "200", "456", "200", Decimal("0.92")),
            ]

        with (
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", autospec=True, side_effect=fake_strip),
        ):
            res_ollama = client.post(
                f"/api/sheets/{sid}/ocr",
                json={"engine": "ollama", "ollama_model": "granite3.2-vision:2b", "skip_blank": False},
            )
            assert res_ollama.status_code == 200
            assert seen_models == ["granite3.2-vision:2b"]

        seen_models.clear()
        with (
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(
                RapidOCREngine,
                "recognize_zone_pair",
                return_value=(
                    OCRResult("1", "1", Decimal("0.30")),
                    OCRResult("10", "10", Decimal("0.90")),
                ),
            ),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", autospec=True, side_effect=fake_strip),
        ):
            res_hybrid = client.post(
                f"/api/sheets/{sid}/ocr",
                json={"engine": "hybrid", "ollama_model": "granite3.2-vision:2b", "skip_blank": False},
            )
            assert res_hybrid.status_code == 200
            assert seen_models == ["granite3.2-vision:2b"]

        seen_models.clear()
        with (
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", autospec=True, side_effect=fake_strip),
        ):
            res_zone = client.post(
                f"/api/sheets/{sid}/zones/{zid}/ocr",
                json={"engine": "ollama", "ollama_model": "granite3.2-vision:2b", "skip_blank": False},
            )
            assert res_zone.status_code == 200
            assert seen_models == ["granite3.2-vision:2b"]


def test_hybrid_field_level_merge_and_digit_length_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hybrid merge updates only failing fields and never clobbers valid-length numbers with wrong-length VLM reads."""
    from decimal import Decimal
    from unittest.mock import patch

    from backend.ocr_engine import OCRResult, OllamaVLMEngine, RapidOCREngine, ZoneOCRRow

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "hybrid_guard.png", num_pairs=1, num_rows=6)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            sid = client.post(
                "/api/sheets/upload",
                files={"file": ("hybrid_guard.png", fh, "image/png")},
                data={"customer_name": "GuardTest"},
            ).json()["id"]
        # Use 2-digit category "บน" (expected_digits=2)
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Col-2D",
                        "category": "บน",
                        "x": 0.08,
                        "y": 0.13,
                        "w": 0.84,
                        "h": 0.78,
                        "split_ratio": 0.5,
                    }
                ]
            },
        )

        rapid_by_row = {
            # Valid 2-digit number (low conf) + valid price; VLM gives wrong 3-digit "318" + "200" -> keep both!
            0: (OCRResult("45", "45", Decimal("0.60")), OCRResult("100", "100", Decimal("0.90"))),
            # Good number + non-multiple-of-5 price; VLM gives "99" + "100" -> keep "45", take "100"!
            1: (OCRResult("45", "45", Decimal("0.92")), OCRResult("106", "106", Decimal("0.90"))),
            # Wrong 1-digit number + valid price; VLM gives wrong 3-digit "318" + invalid "0" -> keep both!
            2: (OCRResult("1", "1", Decimal("0.50")), OCRResult("50", "50", Decimal("0.90"))),
            # Wrong 1-digit number + empty price; VLM gives valid 2-digit "46" + valid "80" -> take both!
            3: (OCRResult("1", "1", Decimal("0.50")), OCRResult("", "", Decimal("0"))),
            # Empty number + good price; VLM gives valid 2-digit "72" + "90" -> take "72", keep "30"!
            4: (OCRResult("", "", Decimal("0")), OCRResult("30", "30", Decimal("0.95"))),
            # Valid 2-digit number (low conf) + good price; VLM gives valid 2-digit "89" + empty -> take "89", keep "20"!
            5: (OCRResult("88", "88", Decimal("0.55")), OCRResult("20", "20", Decimal("0.95"))),
        }

        import backend.app as app_module

        orig_slice = app_module.slice_zone_rows
        row_id_map: dict[int, int] = {}

        def track_slice(*args, **kwargs):
            sliced = orig_slice(*args, **kwargs)
            for r in sliced:
                row_id_map[id(r["number_img"])] = r["row_index"]
            return sliced

        def fake_rapid_pair(num_input, price_input, expected_digits=None):
            assert expected_digits == 2
            assert isinstance(num_input, np.ndarray)
            assert isinstance(price_input, np.ndarray)
            row_idx = row_id_map[id(num_input)]
            return rapid_by_row[row_idx]

        vlm_rows = [
            ZoneOCRRow(0, "318", "200", "318", "200", Decimal("0.90")),
            ZoneOCRRow(1, "99", "100", "99", "100", Decimal("0.90")),
            ZoneOCRRow(2, "318", "0", "318", "0", Decimal("0.90")),
            ZoneOCRRow(3, "46", "80", "46", "80", Decimal("0.90")),
            ZoneOCRRow(4, "72", "90", "72", "90", Decimal("0.90")),
            ZoneOCRRow(5, "89", "", "89", "", Decimal("0.90")),
        ]

        with (
            patch.object(app_module, "slice_zone_rows", side_effect=track_slice),
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(RapidOCREngine, "recognize_zone_pair", side_effect=fake_rapid_pair),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", return_value=vlm_rows),
        ):
            res = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "hybrid", "skip_blank": False})

        assert res.status_code == 200
        entries = res.json()["entries"]
        assert [(e["verified_number"], e["verified_price"]) for e in entries] == [
            ("45", 100),
            ("45", 100),
            ("1", 50),
            ("46", 80),
            ("72", 30),
            ("89", 20),
        ]


def test_scanner_endpoints_mocked_and_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify GET /api/scanner/devices and POST /api/scanner/scan (201 success + 503 error)."""
    from unittest.mock import patch

    import backend.app as app_module
    from backend.scanner import ScannerUnavailableError

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "wia_source.jpg", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        draw = client.post("/api/draws", json={"draw_date": "2026-07-01", "label": "July 1"}).json()
        draw_id = draw["id"]

        # 1. Devices endpoint (non-Windows gracefully returns supported=False, devices=[])
        with (
            patch.object(app_module, "is_wia_supported", return_value=False),
            patch.object(app_module, "list_wia_scanners", return_value=[]),
        ):
            dev_res = client.get("/api/scanner/devices")
            assert dev_res.status_code == 200
            assert dev_res.json() == {"supported": False, "devices": []}

        # Mocked Windows host returns connected devices list
        with (
            patch.object(app_module, "is_wia_supported", return_value=True),
            patch.object(
                app_module,
                "list_wia_scanners",
                return_value=[{"id": "wia-dev-1", "name": "Canon LiDE 300"}],
            ),
        ):
            dev_res = client.get("/api/scanner/devices")
            assert dev_res.status_code == 200
            assert dev_res.json() == {
                "supported": True,
                "devices": [{"id": "wia-dev-1", "name": "Canon LiDE 300"}],
            }

        # 2. Successful scan writes a real image and imports sheet (201) + logs CREATE
        def fake_scan(output_path: Path, dpi: int = 300, color_mode: str = "Grayscale", device_id=None) -> Path:
            assert dpi == 300
            assert color_mode == "Grayscale"
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(sample_file.read_bytes())
            return output_path

        with patch.object(app_module, "scan_from_wia", side_effect=fake_scan):
            scan_res = client.post(
                "/api/scanner/scan",
                json={
                    "customer_name": "Somchai",
                    "draw_period_id": draw_id,
                    "grand_total": 1500,
                    "dpi": 300,
                    "color_mode": "Grayscale",
                },
            )
        assert scan_res.status_code == 201
        sheet = scan_res.json()
        assert sheet["customer_name"] == "Somchai"
        assert sheet["draw_period_id"] == draw_id
        assert sheet["grand_total"] == 1500
        assert sheet["preview_url"] is not None
        assert sheet["original_filename"].startswith("wia_scan_")

        logs = client.get("/api/audit-logs?entity_type=sheet").json()
        assert any(
            l["action"] == "CREATE" and l["entity_id"] == sheet["id"]
            for l in logs
        )

        # 3. ScannerUnavailableError maps cleanly to HTTP 503
        with patch.object(
            app_module,
            "scan_from_wia",
            side_effect=ScannerUnavailableError("No scanner connected"),
        ):
            err_res = client.post("/api/scanner/scan", json={"dpi": 300})
            assert err_res.status_code == 503
            assert "No scanner connected" in err_res.json()["detail"]


def test_batch_calculate_draw_all_sheets_and_audit_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/draws/{id}/calculate-all calculates valid sheets, skips empty, isolates errors."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "batch_sheet.png", num_pairs=2, num_rows=4)

    with TestClient(app) as client:
        # 404 for unknown draw
        assert client.post("/api/draws/9999/calculate-all").status_code == 404

        draw = client.post("/api/draws", json={"draw_date": "2026-08-01", "label": "Aug 1"}).json()
        draw_id = draw["id"]
        client.put(
            f"/api/draws/{draw_id}/winning",
            json={"prize_1st_last3": "123", "prize_bottom_2": "88"},
        )

        # Helper to upload + add zone + OCR mock
        def make_sheet(customer: str, *, with_entries: bool = True) -> dict:
            with sample_file.open("rb") as fh:
                s = client.post(
                    "/api/sheets/upload",
                    files={"file": (f"{customer}.png", fh, "image/png")},
                    data={"customer_name": customer, "draw_period_id": str(draw_id)},
                ).json()
            if with_entries:
                p0 = client.get(f"/api/sheets/{s['id']}/grid").json()["column_pairs"][0]
                client.post(
                    f"/api/sheets/{s['id']}/zones",
                    json={
                        "zones": [
                            {
                                "label": "C1",
                                "category": "ท้ายที่ 1",
                                "x": p0["x"],
                                "y": p0["y"],
                                "w": p0["w"],
                                "h": p0["h"],
                                "split_ratio": p0["split_ratio"],
                                "mode": "GRID_SNAP",
                            }
                        ]
                    },
                )
                ocr = client.post(
                    f"/api/sheets/{s['id']}/ocr",
                    json={"engine": "mock", "skip_blank": True},
                ).json()
                s["entries"] = ocr["entries"]
            return s

        s_win = make_sheet("WinnerAnn", with_entries=True)  # 2x 123 @ 100 -> wins 2 * 50,000 = 100,000
        s_lose = make_sheet("LoserBob", with_entries=True)
        # Update LoserBob entries to non-winning 456
        client.put(
            f"/api/sheets/{s_lose['id']}/entries",
            json={
                "entries": [
                    {"id": e["id"], "verified_number": "456", "verified_price": 100}
                    for e in s_lose["entries"]
                ]
            },
        )
        s_empty = make_sheet("EmptyNoEntries", with_entries=False)  # skipped
        s_bad = make_sheet("BadPrice", with_entries=True)
        # Set invalid price on first entry -> should report error without aborting batch
        client.put(
            f"/api/sheets/{s_bad['id']}/entries",
            json={"entries": [{"id": s_bad["entries"][0]["id"], "verified_number": "123", "verified_price": 0}]},
        )

        batch_res = client.post(f"/api/draws/{draw_id}/calculate-all")
        assert batch_res.status_code == 200
        data = batch_res.json()
        assert data["draw_id"] == draw_id
        assert data["calculated_count"] == 2
        assert data["skipped_count"] == 1
        assert len(data["errors"]) == 1
        assert data["errors"][0]["sheet_id"] == s_bad["id"]

        summary = data["summary"]
        assert summary["sheet_count"] == 4
        assert summary["calculated_sheet_count"] == 2
        assert summary["total_gross"] == "400"
        assert summary["total_payout"] == "100000"
        assert summary["winning_records"] == 2

        # Calculated sheets transitioned to CALCULATED; empty sheet stays NEW
        assert client.get(f"/api/sheets/{s_win['id']}").json()["sheet"]["status"] == "CALCULATED"
        assert client.get(f"/api/sheets/{s_lose['id']}").json()["sheet"]["status"] == "CALCULATED"
        assert client.get(f"/api/sheets/{s_empty['id']}").json()["sheet"]["status"] == "NEW"

        # BATCH_CALCULATE audit log recorded
        draw_logs = client.get("/api/audit-logs?entity_type=draw").json()
        batch_log = next(
            (l for l in draw_logs if l["action"] == "BATCH_CALCULATE" and l["entity_id"] == draw_id),
            None,
        )
        assert batch_log is not None
        assert batch_log["after"]["calculated_count"] == 2
        assert batch_log["after"]["skipped_count"] == 1
        assert batch_log["after"]["error_count"] == 1


def test_rapidocr_in_memory_onnx_threads_and_global_hybrid_batching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify ONNX thread pinning, zero-disk-read np.ndarray input, and global hybrid mini-strip batching."""
    import sys
    import types
    from decimal import Decimal
    from unittest.mock import patch

    import backend.app as app_module
    from backend.image_ops import read_image
    from backend.ocr_engine import OCRResult, OllamaVLMEngine, RapidOCREngine, ZoneOCRRow

    # 1. RapidOCREngine pins intra_op_num_threads=1 and inter_op_num_threads=1 when supported
    seen_kwargs: list[dict[str, object]] = []

    class FakeThreadedRapidOCR:
        def __init__(self, **kwargs: object) -> None:
            seen_kwargs.append(dict(kwargs))

        def __call__(self, img: np.ndarray, **_kwargs: object):
            assert isinstance(img, np.ndarray)
            return ([["42", 0.62]], 0.01)

    monkeypatch.setitem(
        sys.modules,
        "rapidocr_onnxruntime",
        types.SimpleNamespace(RapidOCR=FakeThreadedRapidOCR),
    )

    eng = RapidOCREngine()
    loaded = eng._ensure_loaded()
    assert isinstance(loaded, FakeThreadedRapidOCR)
    assert seen_kwargs == [
        {"use_cls": False, "intra_op_num_threads": 1, "inter_op_num_threads": 1}
    ]

    # 2. RapidOCREngine.recognize_digits() accepts in-memory np.ndarray with ZERO disk reads
    #    and keeps 0.62 confidence on the fast rec-only path (>= 0.55)
    cell = np.full((60, 120, 3), 255, dtype=np.uint8)
    cv2.putText(cell, "42", (28, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 3)
    with patch("backend.ocr_engine.read_image", side_effect=AssertionError("Should not read from disk")):
        res = eng.recognize_digits(cell, expected_digits=2)
    assert res.text == "42"
    assert res.confidence == Decimal("0.6200")

    # 3. Global sheet-wide mini-strip batching in hybrid mode:
    #    2 zones of expected_digits=2 ("บน"), each with 2 uncertain rows (4 total)
    #    => ONLY 1 Ollama mini-strip call (instead of 2!) merging accurately into both zones.
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    sample_file = _create_synthetic_sheet(tmp_path / "global_hybrid.png", num_pairs=2, num_rows=3)

    with TestClient(app) as client:
        with sample_file.open("rb") as fh:
            sid = client.post(
                "/api/sheets/upload",
                files={"file": ("global_hybrid.png", fh, "image/png")},
                data={"customer_name": "GlobalHybrid"},
            ).json()["id"]

        pairs = client.get(f"/api/sheets/{sid}/grid").json()["column_pairs"]
        assert len(pairs) == 2
        z_res = client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Z1-2D",
                        "category": "บน",
                        "x": pairs[0]["x"],
                        "y": pairs[0]["y"],
                        "w": pairs[0]["w"],
                        "h": pairs[0]["h"],
                        "split_ratio": pairs[0]["split_ratio"],
                        "mode": "GRID_SNAP",
                    },
                    {
                        "label": "Z2-2D",
                        "category": "บน",
                        "x": pairs[1]["x"],
                        "y": pairs[1]["y"],
                        "w": pairs[1]["w"],
                        "h": pairs[1]["h"],
                        "split_ratio": pairs[1]["split_ratio"],
                        "mode": "GRID_SNAP",
                    },
                ]
            },
        )
        assert z_res.status_code == 200
        z1_id, z2_id = z_res.json()["zones"][0]["id"], z_res.json()["zones"][1]["id"]

        orig_slice = app_module.slice_zone_rows
        row_lookup: dict[int, tuple[int, int]] = {}

        def track_slice(*args, **kwargs):
            sliced = orig_slice(*args, **kwargs)
            for r in sliced:
                row_lookup[id(r["number_img"])] = (r["zone_id"], r["row_index"])
            return sliced

        def fake_rapid_pair(num_input, price_input, expected_digits=None):
            assert expected_digits == 2
            assert isinstance(num_input, np.ndarray)
            assert isinstance(price_input, np.ndarray)
            zid, ridx = row_lookup[id(num_input)]
            # Row 0 in each zone is confident; rows 1 & 2 in each zone are uncertain (4 uncertain total)
            if ridx == 0:
                num = "11" if zid == z1_id else "22"
                price = "10" if zid == z1_id else "20"
                return (
                    OCRResult(num, num, Decimal("0.96")),
                    OCRResult(price, price, Decimal("0.96")),
                )
            return (
                OCRResult("9", "9", Decimal("0.40")),  # wrong length + low conf
                OCRResult("50", "50", Decimal("0.92")),  # valid price (must be preserved!)
            )

        strip_calls: list[dict[str, object]] = []

        def fake_global_strip(strip_path, *, expected_rows=None, expected_digits=None, num_predict=None):
            s_img = read_image(strip_path)
            strip_calls.append(
                {
                    "width": s_img.shape[1],
                    "expected_rows": expected_rows,
                    "expected_digits": expected_digits,
                    "num_predict": num_predict,
                }
            )
            return [
                ZoneOCRRow(0, "31", "99", "31", "99", Decimal("0.90")),  # Z1 row 1
                ZoneOCRRow(1, "32", "99", "32", "99", Decimal("0.90")),  # Z1 row 2
                ZoneOCRRow(2, "41", "99", "41", "99", Decimal("0.90")),  # Z2 row 1
                ZoneOCRRow(3, "42", "99", "42", "99", Decimal("0.90")),  # Z2 row 2
            ]

        with (
            patch.object(app_module, "slice_zone_rows", side_effect=track_slice),
            patch.object(RapidOCREngine, "is_available", return_value=(True, "ok")),
            patch.object(OllamaVLMEngine, "is_available", return_value=(True, "ok")),
            patch.object(RapidOCREngine, "recognize_zone_pair", side_effect=fake_rapid_pair),
            patch.object(OllamaVLMEngine, "recognize_zone_strip", side_effect=fake_global_strip),
        ):
            res_hybrid = client.post(
                f"/api/sheets/{sid}/ocr",
                json={"engine": "hybrid", "skip_blank": False},
            )

        assert res_hybrid.status_code == 200
        # Crucial assertion: ONLY 1 global Ollama mini-strip call across BOTH zones!
        assert len(strip_calls) == 1
        assert strip_calls[0]["expected_rows"] == 4
        assert strip_calls[0]["expected_digits"] == 2
        assert strip_calls[0]["width"] <= 280

        entries = res_hybrid.json()["entries"]
        z1_entries = [e for e in entries if e["zone_id"] == z1_id]
        z2_entries = [e for e in entries if e["zone_id"] == z2_id]
        assert [(e["verified_number"], e["verified_price"]) for e in z1_entries] == [
            ("11", 10),
            ("31", 50),
            ("32", 50),
        ]
        assert [(e["verified_number"], e["verified_price"]) for e in z2_entries] == [
            ("22", 20),
            ("41", 50),
            ("42", 50),
        ]

        captured = capsys.readouterr().out
        assert f"[OCR] Sheet #{sid} complete via hybrid: 6 rows in" in captured


def test_rotate_sheet_endpoint_and_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "data" / "backups")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    src = _create_synthetic_sheet(tmp_path / "rect.png")
    app = create_app(db_path=db_path, enable_watcher=False)
    with TestClient(app) as client:
        up = client.post(
            "/api/sheets/upload",
            files={"file": ("rect.png", src.read_bytes(), "image/png")},
        )
        assert up.status_code == 201
        sheet = up.json()
        sid = sheet["id"]
        orig_w, orig_h = sheet["image_width"], sheet["image_height"]
        assert orig_w != orig_h

        # Invalid angle rejected
        bad = client.post(f"/api/sheets/{sid}/rotate", json={"angle": 45})
        assert bad.status_code == 400

        # 90° clockwise swaps width & height and adds cache-busting query param
        r90 = client.post(f"/api/sheets/{sid}/rotate", json={"angle": 90})
        assert r90.status_code == 200
        rot90 = r90.json()
        assert rot90["image_width"] == orig_h
        assert rot90["image_height"] == orig_w
        assert "?t=" in rot90["preview_url"]

        # Preview file on disk matches rotated orientation
        preview_img = cv2.imread(rot90["preview_path"])
        assert preview_img is not None
        assert preview_img.shape[1] < preview_img.shape[0]

        # 270° counter-clockwise rotates back to original dimensions
        r270 = client.post(f"/api/sheets/{sid}/rotate", json={"angle": 270})
        assert r270.status_code == 200
        assert r270.json()["image_width"] == orig_w
        assert r270.json()["image_height"] == orig_h

        # Audit log recorded both UPDATE entries
        logs = client.get("/api/audit-logs?entity_type=sheet").json()
        rot_logs = [l for l in logs if l["action"] == "UPDATE" and "Rotated sheet" in l["summary"]]
        assert len(rot_logs) == 2


def test_system_backup_download_and_pruning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    backups_dir = tmp_path / "data" / "backups"
    monkeypatch.setattr(config, "BACKUPS_DIR", backups_dir)
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    app = create_app(db_path=db_path, enable_watcher=False)
    with TestClient(app) as client:
        draw_res = client.post("/api/draws", json={"draw_date": "2026-12-16", "label": "Test Backup"})
        assert draw_res.status_code == 201

        # Automatic backup created at startup (empty seeded schema)
        assert list(backups_dir.glob("db_*.sqlite"))

        # Download online backup and confirm draw row is intact
        dl = client.get("/api/system/backup")
        assert dl.status_code == 200
        assert "attachment;" in dl.headers.get("content-disposition", "")
        assert "lotto_backup_" in dl.headers.get("content-disposition", "")
        dl_path = tmp_path / "downloaded.sqlite"
        dl_path.write_bytes(dl.content)

        conn = sqlite3.connect(str(dl_path))
        try:
            row = conn.execute(
                "SELECT draw_date, label FROM draw_periods WHERE draw_date = '2026-12-16'"
            ).fetchone()
            assert row == ("2026-12-16", "Test Backup")
        finally:
            conn.close()

    # Verify rolling pruning keeps only keep_last snapshots
    prune_dir = tmp_path / "prune_backups"
    prune_dir.mkdir(parents=True, exist_ok=True)
    for day in range(1, 17):
        (prune_dir / f"db_202601{day:02d}.sqlite").write_bytes(b"old")
    db = Database(db_path)
    created = db.create_backup(prune_dir, keep_last=14)
    remaining = sorted(p.name for p in prune_dir.glob("db_*.sqlite"))
    assert len(remaining) == 14
    assert created.name in remaining
    assert "db_20260101.sqlite" not in remaining
    assert "db_20260102.sqlite" not in remaining
    assert "db_20260103.sqlite" not in remaining


def test_tif_webp_upload_and_inbox_auto_draw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "data" / "backups")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    # Confirm extensions list includes tif, tiff, webp
    assert {".tif", ".tiff", ".webp"}.issubset(config.SUPPORTED_IMAGE_EXTENSIONS)

    img = np.full((300, 400, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (20, 20), (380, 280), (40, 40, 40), 2)
    ok_tif, buf_tif = cv2.imencode(".tif", img)
    ok_webp, buf_webp = cv2.imencode(".webp", img)
    assert ok_tif and ok_webp

    app = create_app(db_path=db_path, enable_watcher=False)
    with TestClient(app) as client:
        r_tif = client.post(
            "/api/sheets/upload",
            files={"file": ("scan.tif", buf_tif.tobytes(), "image/tiff")},
        )
        assert r_tif.status_code == 201
        r_webp = client.post(
            "/api/sheets/upload",
            files={"file": ("scan.webp", buf_webp.tobytes(), "image/webp")},
        )
        assert r_webp.status_code == 201

        # Create two draw periods; InboxWatcher must auto-assign the latest one
        d_old = client.post("/api/draws", json={"draw_date": "2026-10-01", "label": "Older"}).json()
        d_new = client.post("/api/draws", json={"draw_date": "2026-11-01", "label": "Latest"}).json()
        assert d_old["id"] != d_new["id"]

        (config.INBOX_DIR / "auto_scan.webp").write_bytes(buf_webp.tobytes())
        scan_res = client.post("/api/inbox/scan")
        assert scan_res.status_code == 200
        assert scan_res.json()["imported_count"] == 1
        assert scan_res.json()["sheets"][0]["draw_period_id"] == d_new["id"]


def test_orphan_crop_cleanup_full_ocr_and_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "data" / "backups")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    src = _create_synthetic_sheet(tmp_path / "clean.png")
    app = create_app(db_path=db_path, enable_watcher=False)
    with TestClient(app) as client:
        up = client.post(
            "/api/sheets/upload",
            files={"file": ("clean.png", src.read_bytes(), "image/png")},
        )
        sid = up.json()["id"]
        client.post(
            f"/api/sheets/{sid}/zones",
            json={
                "zones": [
                    {
                        "label": "Z1",
                        "category": "ท้ายที่ 1",
                        "x": 0.08,
                        "y": 0.13,
                        "w": 0.28,
                        "h": 0.78,
                        "split_ratio": 0.5,
                    }
                ]
            },
        )

        # Plant a stale crop in sheet_<sid> before running full-sheet OCR
        sheet_crops = config.CROPS_DIR / f"sheet_{sid}"
        sheet_crops.mkdir(parents=True, exist_ok=True)
        stale_file = sheet_crops / "old_deleted_zone_r999_num.jpg"
        stale_file.write_bytes(b"stale-bytes")

        ocr_res = client.post(f"/api/sheets/{sid}/ocr", json={"engine": "mock", "skip_blank": True})
        assert ocr_res.status_code == 200
        assert not stale_file.exists()

        # Confirm current referenced crops exist
        entries = ocr_res.json()["entries"]
        assert len(entries) >= 1
        active_crop = Path(entries[0]["number_crop_path"])
        assert active_crop.exists()

        # Plant an orphan folder (sheet_9999) + unreferenced extra file in active folder
        orphan_dir = config.CROPS_DIR / "sheet_9999"
        orphan_dir.mkdir(parents=True, exist_ok=True)
        orphan_file = orphan_dir / "zone_1_r000_num.jpg"
        orphan_file.write_bytes(b"x" * 123)
        extra_file = sheet_crops / "global_mini_d3_0.jpg"
        extra_file.write_bytes(b"y" * 45)

        clean_res = client.post("/api/system/cleanup-crops")
        assert clean_res.status_code == 200
        payload = clean_res.json()
        assert payload["removed_files"] == 2
        assert payload["freed_bytes"] == 168
        assert not orphan_file.exists()
        assert not extra_file.exists()
        assert not orphan_dir.exists()
        assert active_crop.exists()


def test_draw_exposure_exact_split_restricted_and_xlsx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "INBOX_DIR", tmp_path / "data" / "inbox")
    monkeypatch.setattr(config, "SHEETS_DIR", tmp_path / "data" / "sheets")
    monkeypatch.setattr(config, "PREVIEWS_DIR", tmp_path / "data" / "previews")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "data" / "crops")
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "data" / "backups")
    db_path = tmp_path / "data" / "db.sqlite"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    src = _create_synthetic_sheet(tmp_path / "exp.png")
    app = create_app(db_path=db_path, enable_watcher=False)
    with TestClient(app) as client:
        # 404 for unknown draw
        assert client.get("/api/draws/9999/exposure").status_code == 404

        draw = client.post("/api/draws", json={"draw_date": "2026-12-01", "label": "Risk Check"}).json()
        draw_id = draw["id"]

        # Restrict ท้ายที่ 1 / 123 to half pay (x0.5 -> rate 250 instead of 500)
        rest_res = client.post(
            f"/api/draws/{draw_id}/restricted",
            json={"category": "ท้ายที่ 1", "number": "123", "payout_factor": "0.5", "note": "จ่ายครึ่ง"},
        )
        assert rest_res.status_code == 201

        def _make_sheet_with_entries(customer: str, rows: list[tuple[str, str, int]]) -> int:
            s = client.post(
                "/api/sheets/upload",
                files={"file": (f"{customer}.png", src.read_bytes(), "image/png")},
                data={"customer_name": customer, "draw_period_id": str(draw_id)},
            ).json()
            sid = s["id"]
            z = client.post(
                f"/api/sheets/{sid}/zones",
                json={
                    "zones": [
                        {
                            "label": "Z1",
                            "category": "ท้ายที่ 1",
                            "x": 0.1,
                            "y": 0.1,
                            "w": 0.2,
                            "h": 0.5,
                        }
                    ]
                },
            ).json()["zones"][0]
            client.put(
                f"/api/sheets/{sid}/entries",
                json={
                    "entries": [
                        {
                            "zone_id": z["id"],
                            "row_index": i,
                            "category": cat,
                            "verified_number": num,
                            "verified_price": price,
                            "is_blank": False,
                            "is_verified": True,
                        }
                        for i, (cat, num, price) in enumerate(rows)
                    ]
                },
            )
            return sid

        # Sheet 1 (Ann): 123 ท้ายที่ 1 = 100, 123 ท้าย+โต๊ดท้าย = 15 (odd split -> 7.5 + 7.5)
        _make_sheet_with_entries(
            "แอน",
            [("ท้ายที่ 1", "123", 100), ("ท้าย+โต๊ดท้าย", "123", 15), ("บน", "88", 50)],
        )
        # Sheet 2 (Bob): 456 ท้ายที่ 1 = 100 (unrestricted -> 100 * 500 = 50000!)
        _make_sheet_with_entries(
            "บ็อบ",
            [("ท้ายที่ 1", "456", 100), ("ล่าง", "99", 200)],
        )
        # Sheet 3 (Deleted): must be excluded from exposure
        s3 = _make_sheet_with_entries("ถูกลบ", [("ท้ายที่ 1", "456", 999)])
        client.delete(f"/api/sheets/{s3}")

        exp_res = client.get(f"/api/draws/{draw_id}/exposure")
        assert exp_res.status_code == 200
        exp = exp_res.json()
        assert exp["total_unique_numbers"] == 5
        # Total bet: 100 + 7.5 + 7.5 + 50 + 100 + 200 = 465
        assert exp["total_bet_all"] == "465"

        items = exp["items"]
        # Top risk: 456 ท้ายที่ 1 (100 * 500 = 50000)
        assert items[0]["category"] == "ท้ายที่ 1"
        assert items[0]["number"] == "456"
        assert items[0]["total_bet"] == "100"
        assert items[0]["payout_rate"] == "500"
        assert items[0]["is_restricted"] is False
        assert items[0]["potential_payout"] == "50000"

        # 2nd risk: 123 ท้ายที่ 1 (107.5 * 250 = 26875, restricted!)
        assert items[1]["category"] == "ท้ายที่ 1"
        assert items[1]["number"] == "123"
        assert items[1]["total_bet"] == "107.5"
        assert items[1]["payout_rate"] == "250"
        assert items[1]["is_restricted"] is True
        assert items[1]["potential_payout"] == "26875"
        assert items[1]["customers"] == ["แอน"]
        assert items[1]["sheet_count"] == 1

        # 3rd risk: 99 ล่าง (200 * 70 = 14000)
        assert items[2]["category"] == "ล่าง"
        assert items[2]["number"] == "99"
        assert items[2]["potential_payout"] == "14000"

        # Verify split rumble leg for 123 โต๊ดท้าย = 7.5 * 100 = 750
        rumble_123 = next(it for it in items if it["category"] == "โต๊ดท้าย" and it["number"] == "123")
        assert rumble_123["total_bet"] == "7.5"
        assert rumble_123["payout_rate"] == "100"
        assert rumble_123["is_restricted"] is False
        assert rumble_123["potential_payout"] == "750"

        # Verify 4th Excel worksheet "ยอดรวมแยกตามเลข"
        xlsx_res = client.get(f"/api/draws/{draw_id}/export/xlsx")
        assert xlsx_res.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
        assert "ยอดรวมแยกตามเลข" in wb.sheetnames
        assert len(wb.sheetnames) == 4
        ws_exp = wb["ยอดรวมแยกตามเลข"]
        assert ws_exp.max_row == 6  # header + 5 unique (category, number) rows
        assert ws_exp.cell(row=1, column=1).value == "ประเภท"
        assert ws_exp.cell(row=1, column=8).value == "ยอดเสี่ยงจ่ายสูงสุด"
        assert ws_exp.cell(row=2, column=2).value == "456"
        assert ws_exp.cell(row=2, column=8).value == "50000"
        assert ws_exp.cell(row=3, column=2).value == "123"
        assert ws_exp.cell(row=3, column=7).value == "ใช่"
        assert ws_exp.cell(row=3, column=8).value == "26875"
