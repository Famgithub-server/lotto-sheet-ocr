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
        assert "/static/styles.css" in index_res.text
        assert "/static/canvas_zones.js" in index_res.text
        assert "/static/app.js" in index_res.text
        assert "ระบบอ่านโพยหวย" in index_res.text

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
