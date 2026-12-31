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

_THAI_TO_ARABIC = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_LOOKALIKE_DIGITS = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "Q": "0",
        "l": "1",
        "I": "1",
        "|": "1",
        "!": "1",
        "Z": "2",
        "z": "2",
        "S": "5",
        "s": "5",
        "B": "8",
        "g": "9",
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
    text = str(raw_text).translate(_THAI_TO_ARABIC).translate(_LOOKALIKE_DIGITS)
    return re.sub(r"[^0-9]", "", text)


def _to_conf_decimal(value: Any) -> Decimal:
    """Convert raw confidence score into a clamped 4-dp Decimal."""
    try:
        d = Decimal(str(round(max(0.0, min(1.0, float(value))), 4)))
        return d
    except (TypeError, ValueError):
        return Decimal("0")


def _prepare_cell_for_rapidocr(image_path: str | Path) -> np.ndarray:
    """Slightly trim borders, pad with white, and upscale tiny digit crops for ONNX OCR."""
    img = read_image(image_path)
    h, w = img.shape[:2]
    my = max(0, int(h * 0.06))
    mx = max(0, int(w * 0.04))
    cropped = img[my : max(my + 2, h - my), mx : max(mx + 2, w - mx)]
    ch = cropped.shape[0]
    if ch < 64:
        scale = 64.0 / float(max(1, ch))
        cropped = cv2.resize(
            cropped,
            (max(1, int(cropped.shape[1] * scale)), 64),
            interpolation=cv2.INTER_CUBIC,
        )
    return cv2.copyMakeBorder(cropped, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=(255, 255, 255))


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
        self, number_crop_path: str | Path, price_crop_path: str | Path
    ) -> tuple[OCRResult, OCRResult]:
        """Recognize a ``[number, price]`` cell pair."""
        return (
            self.recognize_digits(number_crop_path),
            self.recognize_digits(price_crop_path),
        )

    def recognize_zone_strip(self, strip_image_path: str | Path) -> list[ZoneOCRRow]:
        """Optional override for VLM engines that read an entire zone strip at once."""
        raise NotImplementedError(f"{self.name} does not implement whole-strip recognition.")


class RapidOCREngine(OCREngine):
    """Tier 1 local offline ONNX digit recognizer using ``rapidocr_onnxruntime``."""

    name = "rapidocr"

    def __init__(self) -> None:
        self._engine: Any = None
        self._init_error: str | None = None

    def _ensure_loaded(self) -> Any:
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

    def recognize_digits(self, image_path: str | Path) -> OCRResult:
        engine = self._ensure_loaded()
        img = _prepare_cell_for_rapidocr(image_path)
        result, _ = engine(img)
        if not result:
            return OCRResult(text="", raw_text="", confidence=Decimal("0"))

        # Sort detected boxes left-to-right by minimum x coordinate
        ordered = sorted(result, key=lambda item: min(pt[0] for pt in item[0]))
        raw_parts: list[str] = []
        confs: list[Decimal] = []
        for item in ordered:
            txt = str(item[1]).strip()
            conf = _to_conf_decimal(item[2])
            if txt:
                raw_parts.append(txt)
                confs.append(conf)

        raw_text = " ".join(raw_parts)
        cleaned = clean_digits(raw_text)
        avg_conf = (
            (sum(confs, Decimal("0")) / Decimal(len(confs))).quantize(Decimal("0.0001"))
            if confs
            else Decimal("0")
        )
        return OCRResult(text=cleaned, raw_text=raw_text, confidence=avg_conf)


class OllamaVLMEngine(OCREngine):
    """Tier 2 local offline Vision LLM via Ollama (``qwen2.5vl:3b``, ~2.4 GB VRAM)."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = OLLAMA_BASE_URL,
        model: str = OLLAMA_MODEL,
        timeout: float = OLLAMA_TIMEOUT_SECONDS,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def is_available(self) -> tuple[bool, str]:
        try:
            with httpx.Client(timeout=2.0) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                if any(m == self.model or m.startswith(self.model.split(":")[0]) for m in models):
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

    def _call_generate(self, prompt: str, images_b64: list[str]) -> str:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "images": images_b64,
            "stream": False,
            "options": {"temperature": 0},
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
            "Read ONLY the handwritten digits (0-9) in this lottery cell image. "
            "If blank, reply with an empty string. No explanation, digits only."
        )
        raw = self._call_generate(prompt, [self._encode_image(image_path)])
        cleaned = clean_digits(raw)
        conf = Decimal("0.9000") if cleaned else Decimal("0.0000")
        return OCRResult(text=cleaned, raw_text=raw, confidence=conf)

    def recognize_zone_pair(
        self, number_crop_path: str | Path, price_crop_path: str | Path
    ) -> tuple[OCRResult, OCRResult]:
        prompt = (
            "Image 1 is a handwritten lottery NUMBER cell. "
            "Image 2 is the corresponding BET PRICE cell. "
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
            # Fallback to separate calls if JSON formatting slipped
            return (
                self.recognize_digits(number_crop_path),
                self.recognize_digits(price_crop_path),
            )

    def recognize_zone_strip(self, strip_image_path: str | Path) -> list[ZoneOCRRow]:
        prompt = (
            "This image is a vertical column pair from a Thai lottery sheet: "
            "left sub-column is the lottery NUMBER, right sub-column is the PRICE. "
            "Skip blank rows. Return ONLY a JSON array of objects in top-to-bottom order: "
            '[{"row": 0, "number": "123", "price": "100"}].'
        )
        raw = self._call_generate(prompt, [self._encode_image(strip_image_path)])
        data = self._extract_json(raw)
        rows: list[ZoneOCRRow] = []
        for idx, item in enumerate(data if isinstance(data, list) else []):
            raw_num = str(item.get("number", ""))
            raw_price = str(item.get("price", ""))
            rows.append(
                ZoneOCRRow(
                    row_index=int(item.get("row", idx)),
                    number=clean_digits(raw_num),
                    price=clean_digits(raw_price),
                    raw_number=raw_num,
                    raw_price=raw_price,
                    confidence=Decimal("0.9000"),
                )
            )
        return rows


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
        elif name.endswith("_num.png"):
            raw = "123"
        elif name.endswith("_price.png"):
            raw = "100"
        else:
            raw = "0"
        return OCRResult(text=clean_digits(raw), raw_text=raw, confidence=Decimal("0.9900"))


def get_ocr_engine(name: str, **kwargs: Any) -> OCREngine:
    """Instantiate an OCR engine by name."""
    key = (name or "rapidocr").strip().lower()
    if key == "rapidocr":
        return RapidOCREngine()
    if key in ("ollama", "qwen", "qwen2.5vl", "ollama_vlm"):
        return OllamaVLMEngine(**kwargs)
    if key == "mock":
        return MockOCREngine(**kwargs)
    raise ValueError(f"Unknown OCR engine: {name!r}. Supported: rapidocr, ollama, mock.")


def list_ocr_engines() -> list[dict[str, Any]]:
    """List all supported local OCR engines along with live availability status."""
    engines: list[OCREngine] = [RapidOCREngine(), OllamaVLMEngine(), MockOCREngine()]
    info: list[dict[str, Any]] = []
    for eng in engines:
        ok, msg = eng.is_available()
        info.append({"name": eng.name, "available": ok, "message": msg})
    return info
