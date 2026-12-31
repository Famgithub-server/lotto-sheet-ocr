"""Application configuration and filesystem paths."""

from __future__ import annotations

import os
import socket
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_path(key: str, default: Path) -> Path:
    val = os.getenv(key)
    return Path(val).expanduser().resolve() if val else default


DATA_DIR = _env_path("LOTTO_DATA_DIR", BASE_DIR / "data")
INBOX_DIR = _env_path("LOTTO_INBOX_DIR", DATA_DIR / "inbox")
SHEETS_DIR = _env_path("LOTTO_SHEETS_DIR", DATA_DIR / "sheets")
PREVIEWS_DIR = _env_path("LOTTO_PREVIEWS_DIR", DATA_DIR / "previews")
CROPS_DIR = _env_path("LOTTO_CROPS_DIR", DATA_DIR / "crops")
BACKUPS_DIR = _env_path("LOTTO_BACKUPS_DIR", DATA_DIR / "backups")
DB_PATH = _env_path("LOTTO_DB_PATH", DATA_DIR / "db.sqlite")
FRONTEND_DIR = _env_path("LOTTO_FRONTEND_DIR", BASE_DIR / "frontend")

# LAN server binding
HOST = os.getenv("LOTTO_HOST", "0.0.0.0")
PORT = int(os.getenv("LOTTO_PORT", "8000"))

# Image preview optimization for 4 GB RAM Notebook client
PREVIEW_MAX_WIDTH = int(os.getenv("LOTTO_PREVIEW_MAX_WIDTH", "1600"))
PREVIEW_JPEG_QUALITY = int(os.getenv("LOTTO_PREVIEW_JPEG_QUALITY", "82"))
SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

# Local offline OCR settings (Option B: 100% offline)
DEFAULT_OCR_ENGINE = os.getenv("LOTTO_OCR_ENGINE", "rapidocr")
OLLAMA_BASE_URL = os.getenv("LOTTO_OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("LOTTO_OLLAMA_MODEL", "qwen2.5vl:3b")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("LOTTO_OLLAMA_TIMEOUT", "45"))

# Scanner hot-folder watcher
INBOX_POLL_INTERVAL_SECONDS = float(os.getenv("LOTTO_INBOX_POLL_INTERVAL", "2.0"))
DISABLE_INBOX_WATCHER = os.getenv("LOTTO_DISABLE_WATCHER", "0") == "1"


def ensure_directories() -> None:
    """Create required runtime directories if they do not exist."""
    for path in (DATA_DIR, INBOX_DIR, SHEETS_DIR, PREVIEWS_DIR, CROPS_DIR, BACKUPS_DIR):
        path.mkdir(parents=True, exist_ok=True)


def get_local_lan_ip() -> str:
    """Best-effort detection of the host machine's LAN IPv4 address."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # No packets are actually sent over UDP; OS picks the outbound interface.
        sock.connect(("192.0.2.1", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()

    try:
        hostname = socket.gethostname()
        ip = socket.gethostbyname(hostname)
        if ip:
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def to_public_relative_path(path: str | Path | None, base: Path) -> str | None:
    """Convert an absolute filesystem path under `base` into a POSIX relative path."""
    if not path:
        return None
    try:
        rel = Path(path).resolve().relative_to(base.resolve())
        return rel.as_posix()
    except ValueError:
        return Path(path).name
