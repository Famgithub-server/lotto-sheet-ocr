"""Direct Windows WIA scanner integration wrapper.

Invokes ``scripts/scan_wia.ps1`` on Windows hosts so the Notebook browser UI
can trigger 300 DPI scans directly from the Desktop's connected scanner over LAN.
On non-Windows hosts (e.g., Linux development/CI), ``list_wia_scanners()`` returns
``[]`` gracefully and ``scan_from_wia()`` raises ``ScannerUnavailableError``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from .config import BASE_DIR

SCAN_WIA_SCRIPT = BASE_DIR / "scripts" / "scan_wia.ps1"


class ScannerUnavailableError(RuntimeError):
    """Raised when direct Windows WIA scanning is unsupported, disconnected, or fails."""


def is_wia_supported() -> bool:
    """Return True when running on Windows where WIA COM automation is available."""
    return sys.platform == "win32"


def list_wia_scanners(*, timeout: float = 15.0) -> list[dict[str, str]]:
    """List connected WIA scanner devices on Windows; returns ``[]`` on non-Windows."""
    if not is_wia_supported() or not SCAN_WIA_SCRIPT.exists():
        return []

    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(SCAN_WIA_SCRIPT),
        "-ListDevices",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    if proc.returncode != 0:
        return []

    raw = (proc.stdout or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []

    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []

    devices: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        dev_id = str(item.get("id") or "").strip()
        dev_name = str(item.get("name") or dev_id).strip()
        if dev_id:
            devices.append({"id": dev_id, "name": dev_name})
    return devices


def scan_from_wia(
    output_path: Path,
    dpi: int = 300,
    color_mode: str = "Grayscale",
    device_id: str | None = None,
    *,
    timeout: float = 120.0,
) -> Path:
    """Trigger a direct WIA scan on Windows and save the resulting image to ``output_path``."""
    if not is_wia_supported():
        raise ScannerUnavailableError(
            "ระบบสแกนตรงจากเครื่องปริ้น (WIA) รองรับเฉพาะเครื่องเซิร์ฟเวอร์ Windows เท่านั้น "
            "(Direct Windows WIA scanning is unavailable on this OS)."
        )

    if not SCAN_WIA_SCRIPT.exists():
        raise ScannerUnavailableError(
            f"ไม่พบไฟล์สคริปต์สแกนเนอร์: {SCAN_WIA_SCRIPT} (Scanner script missing)."
        )

    dpi_val = int(dpi)
    if dpi_val < 75 or dpi_val > 1200:
        raise ScannerUnavailableError(
            f"ค่า DPI ไม่ถูกต้อง ({dpi_val}) กรุณาระบุระหว่าง 75–1200"
        )

    norm_mode = "Color" if str(color_mode).strip().lower() == "color" else "Grayscale"
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink(missing_ok=True)

    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(SCAN_WIA_SCRIPT),
        "-OutputPath",
        str(target),
        "-Dpi",
        str(dpi_val),
        "-ColorMode",
        norm_mode,
    ]
    if device_id and device_id.strip():
        cmd.extend(["-DeviceId", device_id.strip()])

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ScannerUnavailableError(
            "ไม่พบ PowerShell บนเครื่องเซิร์ฟเวอร์ (PowerShell executable not found)."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ScannerUnavailableError(
            f"สแกนจากเครื่องปริ้นใช้เวลานานเกินไป ({int(timeout)} วินาที) "
            "(Scanner operation timed out)."
        ) from exc
    except OSError as exc:
        raise ScannerUnavailableError(
            f"ไม่สามารถเรียกสคริปต์สแกนเนอร์ได้: {exc}"
        ) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"exit code {proc.returncode}"
        if proc.returncode == 2:
            raise ScannerUnavailableError(
                "ไม่พบเครื่องสแกน/เครื่องปริ้นที่เชื่อมต่ออยู่ กรุณาตรวจสอบสาย USB และเปิดเครื่องก่อน "
                f"({detail})"
            )
        raise ScannerUnavailableError(f"สแกนจากเครื่องปริ้นไม่สำเร็จ: {detail}")

    if not target.exists() or target.stat().st_size <= 0:
        raise ScannerUnavailableError(
            "สแกนเสร็จสิ้นแต่ไม่พบไฟล์ภาพที่ได้จากเครื่องสแกน (Output file missing or empty)."
        )

    return target
