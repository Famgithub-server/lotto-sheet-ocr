"""Pluggable 100% Local Offline OCR Engines.

Follows RULES.md §4.3:
- No cloud API dependency.
- Abstract ``OCREngine`` base class so local engines can be swapped cleanly.
- Tier 1: ``RapidOCREngine`` (ONNXRuntime, zero external daemon)
- Tier 2: ``OllamaVLMEngine`` (``qwen2.5vl:3b`` on GTX 1650 4 GB VRAM)
- Test:   ``MockOCREngine`` (deterministic engine for unit & integration tests)
"""

from __future__ import annotations

import base64
import json
import re
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np

from .config import OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT_SECONDS
from .image_ops import read_image

RECOMMENDED_OLLAMA_MODELS: tuple[str, ...] = ("granite3.2-vision:2b", "qwen2.5vl:3b")


def list_installed_ollama_models(base_url: str = OLLAMA_BASE_URL) -> list[str]:
    """Query Ollama ``/api/tags`` and return installed model names, or ``[]`` on error."""
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(f"{base_url.rstrip('/')}/api/tags")
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return []
    raw_models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(raw_models, list):
        return []
    names: list[str] = []
    for item in raw_models:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("model") or "").strip()
            if name:
                names.append(name)
    return names


def _ollama_model_installed(target: str, installed: list[str]) -> bool:
    """Return True if ``target`` matches one of the installed Ollama model names."""
    t = target.strip()
    if not t:
        return False
    if ":" in t:
        return any(m == t for m in installed)
    base = t.split(":", 1)[0]
    return any(m == t or m.startswith(f"{base}:") for m in installed)

_THAI_TO_ARABIC = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_LOOKALIKE_DIGITS = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "D": "0",
        "Q": "0",
        "l": "1",
        "I": "1",
        "|": "1",
        "!": "1",
        "Z": "2",
        "z": "2",
        "A": "4",
        "S": "5",
        "s": "5",
        "G": "6",
        "b": "6",
        "T": "7",
        "B": "8",
        "g": "9",
        "q": "9",
    }
)


class OCREngineUnavailableError(RuntimeError):
    """Raised when a requested local OCR backend is not installed or not running."""


@dataclass(frozen=True)
class OCRResult:
    """Result for a single cropped cell."""

    text: str
    raw_text: str
    confidence: Decimal  # 0.0000 .. 1.0000


@dataclass(frozen=True)
class ZoneOCRRow:
    """Structured OCR output for a single ``[number | price]`` row inside a zone."""

    row_index: int
    number: str
    price: str
    raw_number: str
    raw_price: str
    confidence: Decimal


def clean_digits(raw_text: str) -> str:
    """Translate Thai digits & common OCR digit lookalikes, then keep digits ``0-9`` only."""
    if not raw_text:
        return ""
    raw_str = str(raw_text).strip()
    # Real-sheet RapidOCR quirk: cursive serif '1' before '00' misread as M00 / M0o / N00 / Lo0 / etc.
    if re.fullmatch(r"[MNWHLIl|mnwhl][0oO][0oO]", raw_str):
        return "100"
    text = raw_str.translate(_THAI_TO_ARABIC).translate(_LOOKALIKE_DIGITS)
    return re.sub(r"[^0-9]", "", text)


def _to_conf_decimal(value: Any) -> Decimal:
    """Convert raw confidence score into a clamped 4-dp Decimal."""
    try:
        d = Decimal(str(round(max(0.0, min(1.0, float(value))), 4)))
        return d
    except (TypeError, ValueError):
        return Decimal("0")


def _suppress_edge_grid_lines(img: np.ndarray, edge_ratio: float = 0.06) -> np.ndarray:
    """Erase residual thin printed grid border lines along the outer edge bands."""
    if img.size == 0:
        return img
    cleaned = img.copy()
    gray = cv2.cvtColor(cleaned, cv2.COLOR_BGR2GRAY) if cleaned.ndim == 3 else cleaned
    h, w = gray.shape[:2]
    dark = gray < 150

    edge_x = max(1, int(w * edge_ratio))
    edge_y = max(1, int(h * edge_ratio))

    # Suppress vertical border lines covering >= 80% of height in left/right edge bands
    for x in list(range(min(edge_x, w))) + list(range(max(0, w - edge_x), w)):
        if float(dark[:, x].mean()) >= 0.80:
            cleaned[:, x] = 255

    # Suppress horizontal border lines covering >= 80% of width in top/bottom edge bands
    for y in list(range(min(edge_y, h))) + list(range(max(0, h - edge_y), h)):
        if float(dark[y, :].mean()) >= 0.80:
            cleaned[y, :] = 255

    return cleaned


def _prepare_cell_for_rapidocr(image_or_path: str | Path | np.ndarray) -> np.ndarray:
    """Trim/suppress grid borders, boost contrast with CLAHE, upscale small crops, and pad white."""
    img = image_or_path if isinstance(image_or_path, np.ndarray) else read_image(image_or_path)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    h, w = img.shape[:2]
    my = max(0, int(h * 0.06))
    mx = max(0, int(w * 0.06))
    cropped = img[my : max(my + 2, h - my), mx : max(mx + 2, w - mx)]
    cropped = _suppress_edge_grid_lines(cropped, edge_ratio=0.06)

    # Gentle CLAHE contrast enhancement on LAB lightness channel so 1/7 bars and 6/8 loops stay crisp
    lab = cv2.cvtColor(cropped, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
    cropped = cv2.cvtColor(cv2.merge((clahe.apply(l_ch), a_ch, b_ch)), cv2.COLOR_LAB2BGR)

    ch = cropped.shape[0]
    if ch < 64:
        scale = 64.0 / float(max(1, ch))
        cropped = cv2.resize(
            cropped,
            (max(1, int(cropped.shape[1] * scale)), 64),
            interpolation=cv2.INTER_CUBIC,
        )
    return cv2.copyMakeBorder(cropped, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=(255, 255, 255))


def _prepare_tight_ink_for_rec(
    image_or_path: str | Path | np.ndarray, target_height: int = 48
) -> np.ndarray | None:
    """Tightly crop dark ink (after grid-border suppression) and resize to PP-OCRv4 rec height (48px)."""
    img = image_or_path if isinstance(image_or_path, np.ndarray) else read_image(image_or_path)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    h, w = img.shape[:2]
    if h == 0 or w == 0:
        return None
    my = max(0, int(h * 0.05))
    mx = max(0, int(w * 0.05))
    cropped = img[my : max(my + 2, h - my), mx : max(mx + 2, w - mx)]
    cropped = _suppress_edge_grid_lines(cropped, edge_ratio=0.06)

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)
    bg = float(np.percentile(gray, 90))
    ink_thresh = min(200.0, bg - 25.0)
    dark_mask = gray < ink_thresh
    if int(dark_mask.sum()) < 8:
        return None

    ys, xs = np.where(dark_mask)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    tight = cropped[y0:y1, x0:x1]
    bh, bw = tight.shape[:2]
    if bh == 0 or bw == 0:
        return None

    pad_y = max(2, int(round(bh * 0.10)))
    pad_x = max(4, int(round(bh * 0.16)))
    padded = cv2.copyMakeBorder(tight, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_CONSTANT, value=(255, 255, 255))

    ph, pw = padded.shape[:2]
    scale = float(target_height) / float(max(1, ph))
    new_w = max(16, int(round(pw * scale)))
    interp = cv2.INTER_CUBIC if scale >= 1.0 else cv2.INTER_AREA
    return cv2.resize(padded, (new_w, target_height), interpolation=interp)


def _parse_rapidocr_result(result: Any) -> OCRResult:
    """Parse RapidOCR output for both det+rec ([box, text, score]) and rec-only ([text, score])."""
    if not result:
        return OCRResult(text="", raw_text="", confidence=Decimal("0"))

    entries: list[tuple[float, str, Decimal]] = []
    for idx, item in enumerate(result):
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        if len(item) >= 3 and isinstance(item[0], (list, tuple, np.ndarray)):
            # det + rec format: [box_points, text, score]
            try:
                min_x = float(min(pt[0] for pt in item[0]))
            except (TypeError, ValueError):
                min_x = float(idx)
            txt = str(item[1]).strip()
            conf = _to_conf_decimal(item[2])
        else:
            # rec-only format: [text, score]
            min_x = float(idx)
            txt = str(item[0]).strip()
            conf = _to_conf_decimal(item[1])
        if txt:
            entries.append((min_x, txt, conf))

    if not entries:
        return OCRResult(text="", raw_text="", confidence=Decimal("0"))

    entries.sort(key=lambda t: t[0])
    raw_text = " ".join(t[1] for t in entries)
    cleaned = clean_digits(raw_text)
    confs = [t[2] for t in entries]
    avg_conf = (sum(confs, Decimal("0")) / Decimal(len(confs))).quantize(Decimal("0.0001"))
    return OCRResult(text=cleaned, raw_text=raw_text, confidence=avg_conf)


def _pick_better_ocr_result(
    primary: OCRResult,
    fallback: OCRResult,
    *,
    expected_digits: int | None = None,
) -> OCRResult:
    """Choose the stronger OCR candidate between tight-ink rec-only primary and det+rec fallback."""

    def _score(res: OCRResult) -> tuple[int, int, int, int, Decimal]:
        non_empty = 1 if res.text else 0
        matches_len = (
            1
            if (expected_digits is not None and res.text and len(res.text) == int(expected_digits))
            else 0
        )
        # For price cells (expected_digits is None), non-zero beats spurious "0" / "00" reads.
        non_zero_price = (
            1
            if (expected_digits is None and res.text and res.text.isdigit() and int(res.text) > 0)
            else 0
        )
        len_closeness = (
            -abs(len(res.text) - int(expected_digits))
            if (expected_digits is not None and res.text)
            else 0
        )
        return (non_empty, matches_len, non_zero_price, len_closeness, res.confidence)

    return fallback if _score(fallback) > _score(primary) else primary


class OCREngine(ABC):
    """Abstract interface for all local OCR backends."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return ``(available, status_message)``."""

    @abstractmethod
    def recognize_digits(self, image_path: str | Path) -> OCRResult:
        """Recognize handwritten digits inside a single cell crop."""

    def recognize_zone_pair(
        self,
        number_crop_path: str | Path,
        price_crop_path: str | Path,
        expected_digits: int | None = None,
    ) -> tuple[OCRResult, OCRResult]:
        """Recognize a ``[number, price]`` cell pair."""
        del expected_digits
        return (
            self.recognize_digits(number_crop_path),
            self.recognize_digits(price_crop_path),
        )

    def recognize_zone_strip(
        self,
        strip_image_path: str | Path,
        *,
        expected_rows: int | None = None,
        expected_digits: int | None = None,
        num_predict: int | None = None,
    ) -> list[ZoneOCRRow]:
        """Optional override for VLM engines that read an entire zone strip at once."""
        raise NotImplementedError(f"{self.name} does not implement whole-strip recognition.")


class RapidOCREngine(OCREngine):
    """Tier 1 local offline ONNX digit recognizer using ``rapidocr_onnxruntime``."""

    name = "rapidocr"

    def __init__(self) -> None:
        self._engine: Any = None
        self._init_error: str | None = None
        self._lock = threading.Lock()

    def _ensure_loaded(self) -> Any:
        if self._engine is not None:
            return self._engine
        if self._init_error is not None:
            raise OCREngineUnavailableError(self._init_error)
        with self._lock:
            if self._engine is not None:
                return self._engine
            if self._init_error is not None:
                raise OCREngineUnavailableError(self._init_error)
            try:
                from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]
            except ImportError:
                self._init_error = (
                    "rapidocr-onnxruntime is not installed. "
                    "Install it with: pip install rapidocr-onnxruntime "
                    "(or switch OCR engine to 'ollama' or 'mock')."
                )
                raise OCREngineUnavailableError(self._init_error) from None
            try:
                try:
                    self._engine = RapidOCR(
                        use_cls=False,
                        intra_op_num_threads=1,
                        inter_op_num_threads=1,
                    )
                except (TypeError, ValueError):
                    try:
                        self._engine = RapidOCR(use_cls=False)
                    except (TypeError, ValueError):
                        self._engine = RapidOCR()
            except Exception as exc:  # pragma: no cover - runtime hardware specific
                self._init_error = f"Failed to initialize RapidOCR ONNX runtime: {exc}"
                raise OCREngineUnavailableError(self._init_error) from exc
            return self._engine

    def is_available(self) -> tuple[bool, str]:
        try:
            import rapidocr_onnxruntime  # type: ignore[import-not-found]  # noqa: F401
        except ImportError:
            return (
                False,
                "rapidocr-onnxruntime is not installed. Run: pip install rapidocr-onnxruntime",
            )
        return (True, "RapidOCR (ONNXRuntime) is installed and ready.")

    def recognize_digits(
        self,
        image_or_path: str | Path | np.ndarray,
        expected_digits: int | None = None,
    ) -> OCRResult:
        engine = self._ensure_loaded()
        primary = OCRResult(text="", raw_text="", confidence=Decimal("0"))

        # Fast primary path: tight-ink crop + rec-only (skips slow DBNet det & cls).
        tight_img = _prepare_tight_ink_for_rec(image_or_path, target_height=48)
        if tight_img is not None:
            try:
                rec_out, _ = engine(tight_img, use_det=False, use_cls=False, use_rec=True)
                primary = _parse_rapidocr_result(rec_out)
            except Exception:
                primary = OCRResult(text="", raw_text="", confidence=Decimal("0"))

        needs_fallback = (
            not primary.text
            or primary.text in ("0", "00")
            or primary.confidence < Decimal("0.55")
            or (expected_digits is not None and len(primary.text) != int(expected_digits))
        )
        if not needs_fallback:
            return primary

        # Fallback path: det+rec (never cls) for ambiguous/low-conf/wrong-length reads.
        img = _prepare_cell_for_rapidocr(image_or_path)
        try:
            try:
                det_out, _ = engine(img, use_det=True, use_cls=False, use_rec=True)
            except TypeError:
                det_out, _ = engine(img)
        except Exception:
            return primary

        fallback = _parse_rapidocr_result(det_out)
        return _pick_better_ocr_result(primary, fallback, expected_digits=expected_digits)

    def recognize_zone_pair(
        self,
        number_img_or_path: str | Path | np.ndarray,
        price_img_or_path: str | Path | np.ndarray,
        expected_digits: int | None = None,
    ) -> tuple[OCRResult, OCRResult]:
        return (
            self.recognize_digits(number_img_or_path, expected_digits=expected_digits),
            self.recognize_digits(price_img_or_path, expected_digits=None),
        )


class OllamaVLMEngine(OCREngine):
    """Tier 2 local offline Vision LLM via Ollama (``qwen2.5vl:3b``, ~2.4 GB VRAM)."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = OLLAMA_BASE_URL,
        model: str | None = None,
        timeout: float = OLLAMA_TIMEOUT_SECONDS,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._explicit_model = bool(model and str(model).strip())
        self.model = str(model).strip() if self._explicit_model else OLLAMA_MODEL
        self.timeout = timeout

    def is_available(self) -> tuple[bool, str]:
        try:
            with httpx.Client(timeout=2.0) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                models = [
                    str(m.get("name") or m.get("model") or "").strip()
                    for m in resp.json().get("models", [])
                    if isinstance(m, dict)
                ]
                models = [m for m in models if m]
                if _ollama_model_installed(self.model, models):
                    return (True, f"Ollama ready with model '{self.model}'.")
                if not self._explicit_model:
                    for candidate in RECOMMENDED_OLLAMA_MODELS:
                        if _ollama_model_installed(candidate, models):
                            matched = next(
                                (
                                    m
                                    for m in models
                                    if _ollama_model_installed(candidate, [m])
                                ),
                                candidate,
                            )
                            self.model = matched
                            return (True, f"Ollama ready with model '{self.model}'.")
                return (
                    False,
                    f"Ollama is running at {self.base_url}, but model '{self.model}' is not pulled. "
                    f"Run: ollama pull {self.model}",
                )
        except Exception as exc:
            return (
                False,
                f"Ollama not reachable at {self.base_url} ({exc}). "
                f"Start Ollama and run: ollama pull {self.model}",
            )

    def _call_generate(
        self,
        prompt: str,
        images_b64: list[str],
        *,
        num_predict: int | None = None,
    ) -> str:
        resolved_predict = int(num_predict) if num_predict is not None else 384
        payload = {
            "model": self.model,
            "prompt": prompt,
            "images": images_b64,
            "stream": False,
            "keep_alive": "15m",
            "options": {
                "temperature": 0,
                "num_predict": resolved_predict,
                "num_ctx": 1024,
            },
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{self.base_url}/api/generate", json=payload)
                resp.raise_for_status()
                return str(resp.json().get("response", "")).strip()
        except Exception as exc:
            raise OCREngineUnavailableError(
                f"Ollama request failed ({self.base_url}, model={self.model}): {exc}"
            ) from exc

    @staticmethod
    def _encode_image(path: str | Path) -> str:
        return base64.b64encode(Path(path).read_bytes()).decode("ascii")

    @staticmethod
    def _extract_json(text: str) -> Any:
        stripped = text.strip()
        # Strip optional markdown code fences
        if stripped.startswith("```"):
            stripped = re.sub(r"^```[a-zA-Z]*\s*", "", stripped)
            stripped = re.sub(r"\s*```$", "", stripped)
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            match = re.search(r"(\{.*\}|\[.*\])", stripped, re.DOTALL)
            if match:
                return json.loads(match.group(1))
            raise

    def recognize_digits(self, image_path: str | Path) -> OCRResult:
        prompt = (
            "Read ONLY the handwritten digits (0-9) in this Thai lottery cell image — "
            "never letters or punctuation. "
            "Disambiguate confusable handwritten digits carefully: "
            "1 (straight stroke) vs 7 (horizontal top bar / crossbar), "
            "6 (open top hook + bottom loop) vs 8 (two closed loops), "
            "4 vs 9, 3 vs 8, 5 vs 6, and 0 vs 6. "
            "If blank, reply with an empty string. No explanation, digits only."
        )
        raw = self._call_generate(prompt, [self._encode_image(image_path)])
        cleaned = clean_digits(raw)
        conf = Decimal("0.9000") if cleaned else Decimal("0.0000")
        return OCRResult(text=cleaned, raw_text=raw, confidence=conf)

    def recognize_zone_pair(
        self,
        number_crop_path: str | Path,
        price_crop_path: str | Path,
        expected_digits: int | None = None,
    ) -> tuple[OCRResult, OCRResult]:
        del expected_digits
        prompt = (
            "Image 1 is a handwritten Thai lottery NUMBER cell. "
            "Image 2 is the corresponding BET PRICE cell. "
            "Output ONLY digits (0-9) — never letters or punctuation. "
            "Disambiguate confusable handwritten digits carefully: "
            "1 (straight stroke) vs 7 (horizontal top bar / crossbar), "
            "6 (open top hook + bottom loop) vs 8 (two closed loops), "
            "4 vs 9, 3 vs 8, 5 vs 6, and 0 vs 6. "
            "Price column prior: bet prices are almost always round multiples of 5 or 10. "
            "Read ONLY the actual handwritten ink in the images. Never invent or copy placeholder values. "
            'Return strict JSON only: {"number": "<digits>", "price": "<digits>"}.'
        )
        raw = self._call_generate(
            prompt,
            [self._encode_image(number_crop_path), self._encode_image(price_crop_path)],
        )
        try:
            parsed = self._extract_json(raw)
            raw_num = str(parsed.get("number", ""))
            raw_price = str(parsed.get("price", ""))
            num = clean_digits(raw_num)
            price = clean_digits(raw_price)
            return (
                OCRResult(text=num, raw_text=raw_num, confidence=Decimal("0.9000") if num else Decimal("0")),
                OCRResult(text=price, raw_text=raw_price, confidence=Decimal("0.9000") if price else Decimal("0")),
            )
        except Exception:
            # Never trigger slow double-fallback recognize_digits() calls on JSON error;
            # extract any digits via regex so a single row stays at exactly 1 VLM call.
            num_match = re.search(r'"?(?:number|n)"?\s*:\s*"?([0-9๐-๙]*)"?', raw, re.IGNORECASE)
            price_match = re.search(r'"?(?:price|p)"?\s*:\s*"?([0-9๐-๙]*)"?', raw, re.IGNORECASE)
            raw_num = num_match.group(1) if num_match else ""
            raw_price = price_match.group(1) if price_match else ""
            num = clean_digits(raw_num)
            price = clean_digits(raw_price)
            return (
                OCRResult(
                    text=num,
                    raw_text=raw_num or raw,
                    confidence=Decimal("0.6000") if num else Decimal("0"),
                ),
                OCRResult(
                    text=price,
                    raw_text=raw_price or raw,
                    confidence=Decimal("0.6000") if price else Decimal("0"),
                ),
            )

    def recognize_zone_strip(
        self,
        strip_image_path: str | Path,
        *,
        expected_rows: int | None = None,
        expected_digits: int | None = None,
        num_predict: int | None = None,
    ) -> list[ZoneOCRRow]:
        row_hint = (
            f"There are about {int(expected_rows)} written rows from top to bottom. "
            if expected_rows and int(expected_rows) > 0
            else "Skip blank rows. "
        )
        digit_hint = (
            f"Each number in the left sub-column has {int(expected_digits)} digits. "
            if expected_digits and int(expected_digits) > 0
            else "Left sub-column is the lottery number. "
        )
        prompt = (
            "Read this Thai lottery column-pair strip image: left side is NUMBER, right side is bet PRICE. "
            f"{digit_hint}{row_hint}"
            "Return ONLY digits (0-9) for 'n' and 'p' — never letters or punctuation. "
            "Read ONLY the actual handwritten ink in the image. Never invent or copy placeholder values. "
            "Disambiguate confusable handwritten digits carefully: "
            "1 (straight stroke) vs 7 (horizontal top bar / crossbar), "
            "6 (open top hook + bottom loop) vs 8 (two closed loops), "
            "4 vs 9, 3 vs 8, 5 vs 6, and 0 vs 6. "
            "Price column prior: bet prices are almost always round multiples of 5 or 10. "
            "Adjacent rows on Thai lottery sheets often contain reversals or permutations of the same digits. "
            "Use neighboring rows as a visual clue when a stroke is ambiguous, but NEVER contradict the actual handwriting. "
            "Output ONLY a compact JSON array in top-to-bottom order with no extra text: "
            '[{"r":0,"n":"<digits>","p":"<digits>"}]'
        )
        raw = self._call_generate(
            prompt,
            [self._encode_image(strip_image_path)],
            num_predict=num_predict,
        )
        data = self._extract_json(raw)
        if isinstance(data, dict):
            data = data.get("rows") or data.get("data") or []
        rows: list[ZoneOCRRow] = []
        for idx, item in enumerate(data if isinstance(data, list) else []):
            if not isinstance(item, dict):
                continue
            raw_num = item.get("n") if "n" in item else item.get("number", "")
            raw_price = item.get("p") if "p" in item else item.get("price", "")
            raw_num_s = "" if raw_num is None else str(raw_num)
            raw_price_s = "" if raw_price is None else str(raw_price)
            raw_r = item.get("r") if "r" in item else item.get("row", idx)
            try:
                row_idx = int(raw_r)
            except (TypeError, ValueError):
                row_idx = idx
            rows.append(
                ZoneOCRRow(
                    row_index=row_idx,
                    number=clean_digits(raw_num_s),
                    price=clean_digits(raw_price_s),
                    raw_number=raw_num_s,
                    raw_price=raw_price_s,
                    confidence=Decimal("0.9000"),
                )
            )
        return rows


class HybridLocalOCREngine(OCREngine):
    """Hybrid local engine: RapidOCR first (<2s/sheet), Ollama VLM fallback on weak rows."""

    name = "hybrid"

    def __init__(
        self,
        rapid: RapidOCREngine | None = None,
        ollama: OllamaVLMEngine | None = None,
        conf_threshold: Decimal = Decimal("0.75"),
        **ollama_kwargs: Any,
    ) -> None:
        self.rapid = rapid if rapid is not None else RapidOCREngine()
        self.ollama = ollama if ollama is not None else OllamaVLMEngine(**ollama_kwargs)
        self.conf_threshold = conf_threshold

    def is_available(self) -> tuple[bool, str]:
        rapid_ok, rapid_msg = self.rapid.is_available()
        ollama_ok, ollama_msg = self.ollama.is_available()
        if rapid_ok and ollama_ok:
            return (True, f"Hybrid ready (RapidOCR + Ollama '{self.ollama.model}').")
        missing: list[str] = []
        if not rapid_ok:
            missing.append(f"RapidOCR: {rapid_msg}")
        if not ollama_ok:
            missing.append(f"Ollama: {ollama_msg}")
        return (False, "Hybrid engine requires both RapidOCR and Ollama. Missing -> " + " | ".join(missing))

    def needs_vlm_fallback(
        self,
        num_res: OCRResult,
        price_res: OCRResult,
        *,
        expected_digits: int | None = None,
    ) -> bool:
        if not num_res.text or not num_res.text.isdigit():
            return True
        if expected_digits and len(num_res.text) != int(expected_digits):
            return True
        if not price_res.text or not price_res.text.isdigit() or int(price_res.text) <= 0:
            return True
        # Classic OCR digit confusion prior (e.g., "106" instead of "100" from 0/6 confusion)
        if int(price_res.text) % 5 != 0:
            return True
        if num_res.confidence < self.conf_threshold or price_res.confidence < self.conf_threshold:
            return True
        return False

    def recognize_digits(self, image_path: str | Path) -> OCRResult:
        res = self.rapid.recognize_digits(image_path)
        if not res.text or res.confidence < self.conf_threshold:
            return self.ollama.recognize_digits(image_path)
        return res

    def recognize_zone_pair(
        self,
        number_crop_path: str | Path,
        price_crop_path: str | Path,
        *,
        expected_digits: int | None = None,
    ) -> tuple[OCRResult, OCRResult]:
        num_res, price_res = self.rapid.recognize_zone_pair(
            number_crop_path, price_crop_path, expected_digits=expected_digits
        )
        if self.needs_vlm_fallback(num_res, price_res, expected_digits=expected_digits):
            return self.ollama.recognize_zone_pair(number_crop_path, price_crop_path)
        return (num_res, price_res)


class MockOCREngine(OCREngine):
    """Deterministic OCR engine for automated tests and offline smoke runs."""

    name = "mock"

    def __init__(self, canned_results: dict[str, str] | None = None) -> None:
        self.canned_results = canned_results or {}

    def is_available(self) -> tuple[bool, str]:
        return (True, "Mock OCR engine ready (deterministic test mode).")

    def recognize_digits(self, image_path: str | Path) -> OCRResult:
        p = Path(image_path)
        name = p.name
        if str(p) in self.canned_results:
            raw = self.canned_results[str(p)]
        elif name in self.canned_results:
            raw = self.canned_results[name]
        elif name.endswith(("_num.jpg", "_num.png")):
            raw = "123"
        elif name.endswith(("_price.jpg", "_price.png")):
            raw = "100"
        else:
            raw = "0"
        return OCRResult(text=clean_digits(raw), raw_text=raw, confidence=Decimal("0.9900"))


def get_ocr_engine(name: str, ollama_model: str | None = None, **kwargs: Any) -> OCREngine:
    """Instantiate an OCR engine by name."""
    key = (name or "rapidocr").strip().lower()
    cleaned_model = (
        ollama_model.strip() if isinstance(ollama_model, str) and ollama_model.strip() else None
    )
    if key == "rapidocr":
        return RapidOCREngine()
    if key in ("ollama", "qwen", "qwen2.5vl", "ollama_vlm"):
        if cleaned_model is not None:
            kwargs = {**kwargs, "model": cleaned_model}
        return OllamaVLMEngine(**kwargs)
    if key in ("hybrid", "hybrid_local"):
        if cleaned_model is not None:
            return HybridLocalOCREngine(ollama=OllamaVLMEngine(model=cleaned_model), **kwargs)
        return HybridLocalOCREngine(**kwargs)
    if key == "mock":
        return MockOCREngine(**kwargs)
    raise ValueError(f"Unknown OCR engine: {name!r}. Supported: rapidocr, hybrid, ollama, mock.")


def get_ollama_runtime_status(base_url: str = OLLAMA_BASE_URL) -> dict[str, Any]:
    """Query Ollama ``/api/ps`` to check whether a model is currently loaded on GPU/VRAM."""
    empty: dict[str, Any] = {
        "loaded": False,
        "model": None,
        "vram_mb": 0,
        "ram_mb": 0,
        "on_gpu": False,
    }
    url = f"{base_url.rstrip('/')}/api/ps"
    try:
        with httpx.Client(timeout=1.5) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return empty

    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list) or not models:
        return empty

    # Prefer the configured OLLAMA_MODEL if multiple models are resident
    chosen = next(
        (
            m
            for m in models
            if isinstance(m, dict)
            and (m.get("name") == OLLAMA_MODEL or m.get("model") == OLLAMA_MODEL)
        ),
        models[0] if isinstance(models[0], dict) else None,
    )
    if not chosen:
        return empty

    try:
        size_bytes = int(chosen.get("size") or 0)
        vram_bytes = int(chosen.get("size_vram") or 0)
    except (TypeError, ValueError):
        size_bytes = 0
        vram_bytes = 0

    ram_bytes = max(0, size_bytes - vram_bytes)
    model_name = chosen.get("name") or chosen.get("model")
    return {
        "loaded": True,
        "model": str(model_name) if model_name else None,
        "vram_mb": int(round(vram_bytes / (1024 * 1024))),
        "ram_mb": int(round(ram_bytes / (1024 * 1024))),
        "on_gpu": vram_bytes > 0,
    }


def list_ocr_engines() -> list[dict[str, Any]]:
    """List all supported local OCR engines along with live availability status."""
    engines: list[OCREngine] = [
        RapidOCREngine(),
        HybridLocalOCREngine(),
        OllamaVLMEngine(),
        MockOCREngine(),
    ]
    info: list[dict[str, Any]] = []
    for eng in engines:
        ok, msg = eng.is_available()
        info.append({"name": eng.name, "available": ok, "message": msg})
    return info
