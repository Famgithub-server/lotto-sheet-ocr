"""Background scanner hot-folder watcher for ``data/inbox/``.

Watches for newly scanned image files (``.jpg``, ``.jpeg``, ``.png``, ``.bmp``, ``.tif``, ``.tiff``, ``.webp``),
waits briefly for scanner write completion, imports them into ``data/sheets/``,
generates lightweight previews, and inserts ``NEW`` sheet records into SQLite.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import (
    INBOX_DIR,
    INBOX_POLL_INTERVAL_SECONDS,
    PREVIEW_JPEG_QUALITY,
    PREVIEW_MAX_WIDTH,
    PREVIEWS_DIR,
    SHEETS_DIR,
    SUPPORTED_IMAGE_EXTENSIONS,
)
from .database import Database
from .image_ops import preprocess_sheet

logger = logging.getLogger(__name__)


def _is_file_stable(path: Path, wait_seconds: float = 0.25) -> bool:
    """Ensure the scanner has finished writing the file before importing."""
    try:
        size_1 = path.stat().st_size
        if size_1 <= 0:
            return False
        time.sleep(wait_seconds)
        size_2 = path.stat().st_size
        return size_1 == size_2
    except OSError:
        return False


def import_image_file(
    src_path: Path,
    *,
    db: Database,
    sheets_dir: Path = SHEETS_DIR,
    previews_dir: Path = PREVIEWS_DIR,
    original_filename: str | None = None,
    customer_name: str = "",
    draw_period_id: int | None = None,
    remove_source: bool = False,
) -> dict[str, Any]:
    """Copy a scan into ``sheets_dir``, preprocess/preview it, and create a DB sheet record."""
    sheets_dir.mkdir(parents=True, exist_ok=True)
    previews_dir.mkdir(parents=True, exist_ok=True)

    orig_name = original_filename or src_path.name
    ext = Path(orig_name).suffix.lower() or src_path.suffix.lower() or ".jpg"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in Path(orig_name).stem)[:40] or "sheet"
    dest_path = sheets_dir / f"{stamp}_{safe_stem}{ext}"

    shutil.copy2(src_path, dest_path)

    sheet = db.create_sheet(
        original_filename=orig_name,
        stored_path=str(dest_path),
        customer_name=customer_name,
        draw_period_id=draw_period_id,
    )

    try:
        prep = preprocess_sheet(
            dest_path,
            previews_dir,
            sheet_id=sheet["id"],
            max_width=PREVIEW_MAX_WIDTH,
            jpeg_quality=PREVIEW_JPEG_QUALITY,
            auto_deskew=True,
        )
        updated = db.update_sheet(
            sheet["id"],
            preview_path=prep["preview_path"],
            image_width=prep["width"],
            image_height=prep["height"],
            deskew_angle=prep["deskew_angle"],
        )
        if updated:
            sheet = updated
    except Exception as exc:
        logger.warning("Preprocessing failed for %s: %s", dest_path, exc)

    if remove_source:
        try:
            src_path.unlink()
        except OSError as exc:
            logger.warning("Could not remove imported inbox file %s: %s", src_path, exc)

    return sheet


class InboxWatcher:
    """Polling background thread that auto-imports scans dropped into ``data/inbox/``."""

    def __init__(
        self,
        db: Database,
        *,
        inbox_dir: Path = INBOX_DIR,
        sheets_dir: Path = SHEETS_DIR,
        previews_dir: Path = PREVIEWS_DIR,
        poll_interval: float = INBOX_POLL_INTERVAL_SECONDS,
    ) -> None:
        self.db = db
        self.inbox_dir = Path(inbox_dir)
        self.sheets_dir = Path(sheets_dir)
        self.previews_dir = Path(previews_dir)
        self.poll_interval = max(0.5, float(poll_interval))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def scan_inbox_once(self) -> list[dict[str, Any]]:
        """Scan ``inbox_dir`` once and import all stable supported image files."""
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        imported: list[dict[str, Any]] = []
        draws = self.db.list_draws()
        latest_draw_id = draws[0]["id"] if draws else None
        candidates = sorted(
            p
            for p in self.inbox_dir.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
        )
        for path in candidates:
            if not _is_file_stable(path, wait_seconds=0.15):
                continue
            try:
                sheet = import_image_file(
                    path,
                    db=self.db,
                    sheets_dir=self.sheets_dir,
                    previews_dir=self.previews_dir,
                    draw_period_id=latest_draw_id,
                    remove_source=True,
                )
                imported.append(sheet)
                logger.info("Auto-imported inbox scan '%s' as sheet #%s", path.name, sheet["id"])
            except Exception as exc:
                logger.exception("Failed to import inbox file %s: %s", path, exc)
        return imported

    def _run_loop(self) -> None:
        logger.info("Inbox watcher started on %s (interval=%.1fs)", self.inbox_dir, self.poll_interval)
        while not self._stop_event.is_set():
            try:
                self.scan_inbox_once()
            except Exception as exc:  # pragma: no cover
                logger.exception("Inbox watcher loop error: %s", exc)
            self._stop_event.wait(self.poll_interval)
        logger.info("Inbox watcher stopped.")

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="lotto-inbox-watcher", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
