"""SQLite database schema, initialization, and repository helpers.

Key guarantees:
- Foreign keys enabled and WAL mode for responsive local LAN access.
- ``calculation_records`` and ``audit_logs`` are strictly append-only (enforced via SQLite
  BEFORE UPDATE/DELETE triggers) so historical audit logs can never be mutated or deleted.
- Monetary values stored as exact ``INTEGER`` or ``TEXT`` Decimal strings (never REAL/float).
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from .calculator import (
    DEFAULT_THAI_RULES,
    CalculationRecord,
    RestrictedRule,
    _find_restricted,
    normalize_decimal,
    resolve_category_rule,
    round_money,
    split_combined_price,
    to_decimal,
)
from .config import DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


CALCULATION_RECORDS_COLUMNS = (
    "id, batch_id, sheet_id, entry_id, draw_period_id, rule_set_id, "
    "rule_set_snapshot_json, category, number, calculation_type, "
    "base_amount, discount_pct, discount_amount, net_cost, "
    "multiplier, restricted_factor, is_restricted, is_winner, "
    "winning_match_reason, formula_text, payout_amount, calculated_at"
)

CALCULATION_RECORDS_TABLE_BODY = """(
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
    FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE RESTRICT
)"""

CALCULATION_RECORDS_INDEX_AND_TRIGGERS_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_calc_sheet_batch ON calculation_records(sheet_id, batch_id);",
    """CREATE TRIGGER IF NOT EXISTS trg_calc_records_no_update
BEFORE UPDATE ON calculation_records
BEGIN
    SELECT RAISE(ABORT, 'calculation_records is immutable and cannot be updated');
END""",
    """CREATE TRIGGER IF NOT EXISTS trg_calc_records_no_delete
BEFORE DELETE ON calculation_records
BEGIN
    SELECT RAISE(ABORT, 'calculation_records is immutable and cannot be deleted');
END""",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS draw_periods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draw_date TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL DEFAULT '',
    prize_1st_last3 TEXT,
    prize_1st_last2 TEXT,
    prize_bottom_2 TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    odd_split_mode TEXT NOT NULL DEFAULT 'DECIMAL',
    rules_json TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS restricted_numbers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draw_period_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    number TEXT NOT NULL,
    payout_factor TEXT NOT NULL DEFAULT '0.5',
    custom_payout_rate TEXT,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(draw_period_id, category, number),
    FOREIGN KEY (draw_period_id) REFERENCES draw_periods(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sheets (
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
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (draw_period_id) REFERENCES draw_periods(id) ON DELETE SET NULL,
    FOREIGN KEY (rule_set_id) REFERENCES rule_sets(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS sheet_zones (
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

CREATE TABLE IF NOT EXISTS sheet_entries (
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

CREATE TABLE IF NOT EXISTS calculation_records (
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
    FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_zones_sheet ON sheet_zones(sheet_id, zone_order);
CREATE INDEX IF NOT EXISTS idx_entries_sheet ON sheet_entries(sheet_id, zone_id, row_index);
CREATE INDEX IF NOT EXISTS idx_calc_sheet_batch ON calculation_records(sheet_id, batch_id);

CREATE TRIGGER IF NOT EXISTS trg_calc_records_no_update
BEFORE UPDATE ON calculation_records
BEGIN
    SELECT RAISE(ABORT, 'calculation_records is immutable and cannot be updated');
END;

CREATE TRIGGER IF NOT EXISTS trg_calc_records_no_delete
BEFORE DELETE ON calculation_records
BEGIN
    SELECT RAISE(ABORT, 'calculation_records is immutable and cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    action TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    before_json TEXT,
    after_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC, id DESC);

CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
BEFORE UPDATE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is immutable and cannot be updated');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
BEFORE DELETE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is immutable and cannot be deleted');
END;
"""


class Database:
    """Thin SQLite repository wrapper."""

    def __init__(self, db_path: str | Path = DB_PATH) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _migrate_calculation_records_fk(self) -> None:
        """Drop legacy FKs from calculation_records to sheet_entries/draw_periods/rule_sets (idempotent).

        Keeping ``ON DELETE SET NULL`` FKs on an immutable table causes ``DELETE FROM draw_periods``
        to fire ``trg_calc_records_no_update`` and abort with ``IntegrityError``. Keeping only
        ``sheet_id -> sheets(id)`` (sheets use soft-delete) preserves full immutability while
        allowing entries/draws/rule sets to be freely deleted or edited.

        Runs outside an active transaction so ``PRAGMA foreign_keys = OFF`` takes effect.
        Preserves all audit rows, index, and both immutability triggers.
        """
        conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        try:
            fks = conn.execute("PRAGMA foreign_key_list(calculation_records)").fetchall()
            has_legacy_fk = any(
                str(row["table"]).lower() in {"sheet_entries", "draw_periods", "rule_sets"}
                for row in fks
            )
            if not has_legacy_fk:
                return

            conn.execute("PRAGMA foreign_keys = OFF;")
            try:
                conn.execute("BEGIN;")
                conn.execute("DROP TABLE IF EXISTS calculation_records_new;")
                conn.execute(f"CREATE TABLE calculation_records_new {CALCULATION_RECORDS_TABLE_BODY};")
                conn.execute(
                    f"INSERT INTO calculation_records_new ({CALCULATION_RECORDS_COLUMNS}) "
                    f"SELECT {CALCULATION_RECORDS_COLUMNS} FROM calculation_records;"
                )
                conn.execute("DROP TABLE calculation_records;")
                conn.execute("ALTER TABLE calculation_records_new RENAME TO calculation_records;")
                for stmt in CALCULATION_RECORDS_INDEX_AND_TRIGGERS_SQL:
                    conn.execute(stmt)
                conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise
            finally:
                conn.execute("PRAGMA foreign_keys = ON;")
        finally:
            conn.close()

    def _migrate_sheets_deleted_at(self) -> None:
        """Add ``deleted_at`` column to legacy ``sheets`` tables (idempotent)."""
        with self.connect() as conn:
            cols = {
                str(row["name"]).lower()
                for row in conn.execute("PRAGMA table_info(sheets)").fetchall()
            }
            if "deleted_at" not in cols:
                conn.execute("ALTER TABLE sheets ADD COLUMN deleted_at TEXT;")

    def init_db(self) -> None:
        """Create schema, run idempotent migrations, and seed the default rule set."""
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            existing = conn.execute(
                "SELECT id FROM rule_sets WHERE is_default = 1 LIMIT 1"
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO rule_sets (name, version, is_default, odd_split_mode, rules_json, description, created_at)
                    VALUES (?, 1, 1, 'DECIMAL', ?, ?, ?)
                    """,
                    (
                        "Standard Thai Lottery",
                        json.dumps(DEFAULT_THAI_RULES, ensure_ascii=False),
                        "Seeded default rules: ท้ายที่ 1 x500, โต๊ดท้าย x100, ท้าย+โต๊ดท้าย 50/50 split, บน x70, ล่าง x70.",
                        utc_now_iso(),
                    ),
                )
        self._migrate_sheets_deleted_at()
        self._migrate_calculation_records_fk()

    def has_tables(self) -> bool:
        """Return True if the SQLite database file exists and contains at least one user table."""
        if not self.db_path.exists():
            return False
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' LIMIT 1"
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def create_backup(self, backup_dir: Path, keep_last: int = 14, *, unique: bool = False) -> Path:
        """Create a WAL-safe online SQLite backup snapshot and prune older snapshots."""
        target_dir = Path(backup_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        if unique:
            filename = f"db_{now.strftime('%Y%m%d_%H%M%S_%f')}.sqlite"
        else:
            filename = f"db_{now.strftime('%Y%m%d')}.sqlite"
        dest_path = target_dir / filename
        tmp_path = target_dir / f".{filename}.{uuid.uuid4().hex}.tmp"

        src_conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        dst_conn = sqlite3.connect(str(tmp_path), check_same_thread=False)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()

        tmp_path.replace(dest_path)

        if keep_last > 0:
            snapshots = sorted(
                (p for p in target_dir.glob("db_*.sqlite") if p.is_file()),
                key=lambda p: p.name,
            )
            if len(snapshots) > keep_last:
                for old_path in snapshots[:-keep_last]:
                    old_path.unlink(missing_ok=True)

        return dest_path

    def export_online_backup_to(self, dest_path: Path) -> Path:
        """Write a fresh WAL-safe online SQLite backup snapshot to ``dest_path``."""
        target = Path(dest_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        src_conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        dst_conn = sqlite3.connect(str(target), check_same_thread=False)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
        return target

    # ------------------------------------------------------------------
    # Immutable General Audit Log (edit / delete / restore / calc)
    # ------------------------------------------------------------------
    @staticmethod
    def _compact_sheet_snapshot(sheet: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if sheet is None:
            return None
        snap = dict(sheet)
        if "raw_ocr_json" in snap:
            snap["has_raw_ocr"] = bool(snap.pop("raw_ocr_json"))
        return snap

    @staticmethod
    def _insert_audit_log_row(
        conn: sqlite3.Connection,
        *,
        entity_type: str,
        entity_id: int | None,
        action: str,
        summary: str = "",
        before: Any = None,
        after: Any = None,
    ) -> int:
        before_json = (
            json.dumps(before, ensure_ascii=False, default=str) if before is not None else None
        )
        after_json = (
            json.dumps(after, ensure_ascii=False, default=str) if after is not None else None
        )
        cur = conn.execute(
            """
            INSERT INTO audit_logs (
                entity_type, entity_id, action, summary, before_json, after_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(entity_type).strip(),
                int(entity_id) if entity_id is not None else None,
                str(action).strip().upper(),
                str(summary or "").strip(),
                before_json,
                after_json,
                utc_now_iso(),
            ),
        )
        return int(cur.lastrowid)

    @staticmethod
    def _decode_audit_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        before_raw = d.pop("before_json", None)
        after_raw = d.pop("after_json", None)
        d["before"] = json.loads(before_raw) if before_raw else None
        d["after"] = json.loads(after_raw) if after_raw else None
        return d

    def add_audit_log(
        self,
        entity_type: str,
        entity_id: int | None,
        action: str,
        summary: str = "",
        before: Any = None,
        after: Any = None,
    ) -> dict[str, Any]:
        """Append an immutable audit log record."""
        with self.connect() as conn:
            log_id = self._insert_audit_log_row(
                conn,
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                summary=summary,
                before=before,
                after=after,
            )
            row = conn.execute("SELECT * FROM audit_logs WHERE id = ?", (log_id,)).fetchone()
            return self._decode_audit_row(row)

    def list_audit_logs(
        self, *, limit: int = 100, entity_type: str | None = None
    ) -> list[dict[str, Any]]:
        """List immutable audit log records newest first."""
        safe_limit = max(1, min(int(limit), 500))
        with self.connect() as conn:
            if entity_type:
                rows = conn.execute(
                    """
                    SELECT * FROM audit_logs
                    WHERE entity_type = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT ?
                    """,
                    (entity_type.strip(), safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM audit_logs
                    ORDER BY created_at DESC, id DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
            return [self._decode_audit_row(r) for r in rows]

    # ------------------------------------------------------------------
    # Draw Periods & Restricted Numbers (เลขอั้น)
    # ------------------------------------------------------------------
    def list_draws(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM draw_periods ORDER BY draw_date DESC, id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_draw(self, draw_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM draw_periods WHERE id = ?", (draw_id,)
            ).fetchone()
            if row is None:
                return None
            out = dict(row)
            restricted = conn.execute(
                "SELECT * FROM restricted_numbers WHERE draw_period_id = ? ORDER BY category, number",
                (draw_id,),
            ).fetchall()
            out["restricted_numbers"] = [dict(r) for r in restricted]
            return out

    def create_draw(self, draw_date: str, label: str = "") -> dict[str, Any]:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO draw_periods (draw_date, label, status, created_at) VALUES (?, ?, 'OPEN', ?)",
                (draw_date.strip(), label.strip(), utc_now_iso()),
            )
            draw_id = int(cur.lastrowid)
        result = self.get_draw(draw_id)
        assert result is not None
        return result

    def set_draw_winning(
        self,
        draw_id: int,
        *,
        prize_1st_last3: str | None = None,
        prize_1st_last2: str | None = None,
        prize_bottom_2: str | None = None,
    ) -> dict[str, Any] | None:
        last3 = prize_1st_last3.strip() if prize_1st_last3 else None
        last2 = prize_1st_last2.strip() if prize_1st_last2 else (last3[-2:] if last3 and len(last3) == 3 else None)
        bottom2 = prize_bottom_2.strip() if prize_bottom_2 else None
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE draw_periods
                SET prize_1st_last3 = ?, prize_1st_last2 = ?, prize_bottom_2 = ?, status = 'DRAWN'
                WHERE id = ?
                """,
                (last3, last2, bottom2, draw_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_draw(draw_id)

    def delete_draw(self, draw_id: int) -> dict[str, Any] | None:
        """Delete a draw period while preserving an immutable DELETE audit log snapshot."""
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM draw_periods WHERE id = ?", (draw_id,)).fetchone()
            if row is None:
                return None
            before = dict(row)
            restricted = conn.execute(
                "SELECT * FROM restricted_numbers WHERE draw_period_id = ? ORDER BY category, number",
                (draw_id,),
            ).fetchall()
            before["restricted_numbers"] = [dict(r) for r in restricted]

            conn.execute("DELETE FROM draw_periods WHERE id = ?", (draw_id,))
            label = f" ({before['label']})" if before.get("label") else ""
            self._insert_audit_log_row(
                conn,
                entity_type="draw",
                entity_id=draw_id,
                action="DELETE",
                summary=f"Deleted draw {before['draw_date']}{label} (with {len(before['restricted_numbers'])} restricted rules)",
                before=before,
                after=None,
            )
            return before

    def list_restricted(self, draw_id: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM restricted_numbers WHERE draw_period_id = ? ORDER BY category, number",
                (draw_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_restricted(
        self,
        draw_id: int,
        *,
        category: str,
        number: str,
        payout_factor: str = "0.5",
        custom_payout_rate: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO restricted_numbers
                    (draw_period_id, category, number, payout_factor, custom_payout_rate, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(draw_period_id, category, number) DO UPDATE SET
                    payout_factor = excluded.payout_factor,
                    custom_payout_rate = excluded.custom_payout_rate,
                    note = excluded.note
                """,
                (
                    draw_id,
                    category.strip(),
                    number.strip(),
                    str(payout_factor),
                    str(custom_payout_rate) if custom_payout_rate not in (None, "") else None,
                    note.strip(),
                    utc_now_iso(),
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM restricted_numbers
                WHERE draw_period_id = ? AND category = ? AND number = ?
                """,
                (draw_id, category.strip(), number.strip()),
            ).fetchone()
            return dict(row)

    def delete_restricted(self, draw_id: int, restricted_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM restricted_numbers WHERE draw_period_id = ? AND id = ?",
                (draw_id, restricted_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Rule Sets
    # ------------------------------------------------------------------
    @staticmethod
    def _decode_rule_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_default"] = bool(d["is_default"])
        d["rules"] = json.loads(d.pop("rules_json"))
        return d

    def list_rule_sets(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rule_sets ORDER BY is_default DESC, id DESC"
            ).fetchall()
            return [self._decode_rule_row(r) for r in rows]

    def get_rule_set(self, rule_set_id: int | None = None) -> dict[str, Any] | None:
        with self.connect() as conn:
            if rule_set_id is None:
                row = conn.execute(
                    "SELECT * FROM rule_sets WHERE is_default = 1 ORDER BY id DESC LIMIT 1"
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM rule_sets WHERE id = ?", (rule_set_id,)
                ).fetchone()
            return self._decode_rule_row(row) if row else None

    def create_rule_set(
        self,
        *,
        name: str,
        rules: Mapping[str, Any],
        odd_split_mode: str = "DECIMAL",
        is_default: bool = False,
        description: str = "",
        version: int = 1,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            if is_default:
                conn.execute("UPDATE rule_sets SET is_default = 0")
            cur = conn.execute(
                """
                INSERT INTO rule_sets (name, version, is_default, odd_split_mode, rules_json, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    int(version),
                    1 if is_default else 0,
                    odd_split_mode.upper(),
                    json.dumps(rules, ensure_ascii=False),
                    description.strip(),
                    utc_now_iso(),
                ),
            )
            rid = int(cur.lastrowid)
        result = self.get_rule_set(rid)
        assert result is not None
        return result

    def update_rule_set(
        self,
        rule_set_id: int,
        *,
        name: str | None = None,
        rules: Mapping[str, Any] | None = None,
        odd_split_mode: str | None = None,
        is_default: bool | None = None,
        description: str | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_rule_set(rule_set_id)
        if existing is None:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_rules = rules if rules is not None else existing["rules"]
        new_split = odd_split_mode.upper() if odd_split_mode is not None else existing["odd_split_mode"]
        new_default = bool(is_default) if is_default is not None else existing["is_default"]
        new_desc = description.strip() if description is not None else existing["description"]
        new_version = int(existing["version"]) + (1 if rules is not None or odd_split_mode is not None else 0)
        with self.connect() as conn:
            if new_default:
                conn.execute("UPDATE rule_sets SET is_default = 0")
            conn.execute(
                """
                UPDATE rule_sets
                SET name = ?, version = ?, is_default = ?, odd_split_mode = ?, rules_json = ?, description = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_version,
                    1 if new_default else 0,
                    new_split,
                    json.dumps(new_rules, ensure_ascii=False),
                    new_desc,
                    rule_set_id,
                ),
            )
        return self.get_rule_set(rule_set_id)

    # ------------------------------------------------------------------
    # Sheets
    # ------------------------------------------------------------------
    def create_sheet(
        self,
        *,
        original_filename: str,
        stored_path: str,
        customer_name: str = "",
        draw_period_id: int | None = None,
        rule_set_id: int | None = None,
        preview_path: str | None = None,
        image_width: int | None = None,
        image_height: int | None = None,
        deskew_angle: str = "0.00",
        grand_total: int | None = None,
    ) -> dict[str, Any]:
        if rule_set_id is None:
            default_rule = self.get_rule_set(None)
            rule_set_id = default_rule["id"] if default_rule else None
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sheets (
                    draw_period_id, rule_set_id, customer_name, original_filename,
                    stored_path, preview_path, image_width, image_height,
                    deskew_angle, grand_total, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'NEW', ?, ?)
                """,
                (
                    draw_period_id,
                    rule_set_id,
                    customer_name.strip(),
                    original_filename,
                    stored_path,
                    preview_path,
                    image_width,
                    image_height,
                    deskew_angle,
                    grand_total,
                    now,
                    now,
                ),
            )
            sid = int(cur.lastrowid)
        result = self.get_sheet(sid)
        assert result is not None
        return result

    def list_sheets(
        self, status: str | None = None, *, include_deleted: bool = False
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        if status:
            clauses.append("status = ?")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM sheets {where_sql} ORDER BY id DESC", params
            ).fetchall()
            return [dict(r) for r in rows]

    def get_sheet(self, sheet_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sheets WHERE id = ?", (sheet_id,)).fetchone()
            return dict(row) if row else None

    def soft_delete_sheet(self, sheet_id: int, reason: str = "") -> dict[str, Any] | None:
        """Soft-delete a sheet (set ``deleted_at``) and record a DELETE entry in ``audit_logs``."""
        now = utc_now_iso()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sheets WHERE id = ?", (sheet_id,)).fetchone()
            if row is None:
                return None
            before = dict(row)
            if before.get("deleted_at") is not None:
                return before
            conn.execute(
                "UPDATE sheets SET deleted_at = ?, updated_at = ? WHERE id = ?",
                (now, now, sheet_id),
            )
            after = dict(conn.execute("SELECT * FROM sheets WHERE id = ?", (sheet_id,)).fetchone())
            name = before.get("customer_name") or before.get("original_filename") or f"#{sheet_id}"
            note = f" — {reason.strip()}" if reason and reason.strip() else ""
            self._insert_audit_log_row(
                conn,
                entity_type="sheet",
                entity_id=sheet_id,
                action="DELETE",
                summary=f"Soft-deleted sheet #{sheet_id} ({name}){note}",
                before=self._compact_sheet_snapshot(before),
                after=self._compact_sheet_snapshot(after),
            )
            return after

    def restore_sheet(self, sheet_id: int) -> dict[str, Any] | None:
        """Restore a soft-deleted sheet and record a RESTORE entry in ``audit_logs``."""
        now = utc_now_iso()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sheets WHERE id = ?", (sheet_id,)).fetchone()
            if row is None:
                return None
            before = dict(row)
            if before.get("deleted_at") is None:
                return before
            conn.execute(
                "UPDATE sheets SET deleted_at = NULL, updated_at = ? WHERE id = ?",
                (now, sheet_id),
            )
            after = dict(conn.execute("SELECT * FROM sheets WHERE id = ?", (sheet_id,)).fetchone())
            name = before.get("customer_name") or before.get("original_filename") or f"#{sheet_id}"
            self._insert_audit_log_row(
                conn,
                entity_type="sheet",
                entity_id=sheet_id,
                action="RESTORE",
                summary=f"Restored sheet #{sheet_id} ({name})",
                before=self._compact_sheet_snapshot(before),
                after=self._compact_sheet_snapshot(after),
            )
            return after

    def update_sheet(self, sheet_id: int, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "draw_period_id",
            "rule_set_id",
            "customer_name",
            "preview_path",
            "image_width",
            "image_height",
            "deskew_angle",
            "grand_total",
            "ocr_engine",
            "raw_ocr_json",
            "status",
            "override_note",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_sheet(sheet_id)
        updates["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [sheet_id]
        with self.connect() as conn:
            cur = conn.execute(f"UPDATE sheets SET {cols} WHERE id = ?", params)
            if cur.rowcount == 0:
                return None
        return self.get_sheet(sheet_id)

    # ------------------------------------------------------------------
    # Zones
    # ------------------------------------------------------------------
    def list_zones(self, sheet_id: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sheet_zones WHERE sheet_id = ? ORDER BY zone_order ASC, id ASC",
                (sheet_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_zone(self, sheet_id: int, zone_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM sheet_zones WHERE sheet_id = ? AND id = ?",
                (sheet_id, zone_id),
            ).fetchone()
            return dict(row) if row else None

    def update_zone(self, sheet_id: int, zone_id: int, **fields: Any) -> dict[str, Any] | None:
        allowed = {"expected_subtotal", "category", "label", "row_count_hint"}
        updates: dict[str, Any] = {}
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k == "expected_subtotal":
                updates[k] = int(v) if v not in (None, "") else None
            elif k == "row_count_hint":
                updates[k] = int(v) if v not in (None, "") else None
            elif k in ("category", "label"):
                updates[k] = str(v).strip()
        if not updates:
            return self.get_zone(sheet_id, zone_id)
        cols = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [zone_id, sheet_id]
        with self.connect() as conn:
            cur = conn.execute(
                f"UPDATE sheet_zones SET {cols} WHERE id = ? AND sheet_id = ?",
                params,
            )
            if cur.rowcount == 0:
                return None
        return self.get_zone(sheet_id, zone_id)

    def replace_zones(self, sheet_id: int, zones: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute("DELETE FROM sheet_zones WHERE sheet_id = ?", (sheet_id,))
            for idx, z in enumerate(zones):
                conn.execute(
                    """
                    INSERT INTO sheet_zones (
                        sheet_id, zone_order, label, category, x, y, w, h,
                        split_ratio, expected_subtotal, row_count_hint, mode, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sheet_id,
                        int(z.get("zone_order", idx)),
                        str(z.get("label") or f"Zone {idx + 1}"),
                        str(z["category"]).strip(),
                        float(z["x"]),
                        float(z["y"]),
                        float(z["w"]),
                        float(z["h"]),
                        float(z.get("split_ratio", 0.55)),
                        int(z["expected_subtotal"]) if z.get("expected_subtotal") not in (None, "") else None,
                        int(z["row_count_hint"]) if z.get("row_count_hint") not in (None, "") else None,
                        str(z.get("mode") or "FREEHAND").upper(),
                        now,
                    ),
                )
            conn.execute(
                "UPDATE sheets SET status = CASE WHEN status = 'NEW' THEN 'ZONED' ELSE status END, updated_at = ? WHERE id = ?",
                (now, sheet_id),
            )
        return self.list_zones(sheet_id)

    # ------------------------------------------------------------------
    # Entries
    # ------------------------------------------------------------------
    def list_entries(self, sheet_id: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*, z.zone_order, z.label AS zone_label
                FROM sheet_entries e
                LEFT JOIN sheet_zones z ON z.id = e.zone_id
                WHERE e.sheet_id = ?
                ORDER BY COALESCE(z.zone_order, 0), e.zone_id, e.row_index, e.id
                """,
                (sheet_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["is_blank"] = bool(d["is_blank"])
                d["is_verified"] = bool(d["is_verified"])
                d["flags"] = json.loads(d.pop("flags_json") or "[]")
                out.append(d)
            return out

    def replace_entries(self, sheet_id: int, entries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute("DELETE FROM sheet_entries WHERE sheet_id = ?", (sheet_id,))
            self._insert_entries_rows(conn, sheet_id, entries, now)
        return self.list_entries(sheet_id)

    def replace_zone_entries(
        self, sheet_id: int, zone_id: int, entries: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        """Replace entries belonging to a single zone while leaving all other zones intact."""
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM sheet_entries WHERE sheet_id = ? AND zone_id = ?",
                (sheet_id, zone_id),
            )
            self._insert_entries_rows(conn, sheet_id, entries, now)
        return self.list_entries(sheet_id)

    @staticmethod
    def _insert_entries_rows(
        conn: sqlite3.Connection,
        sheet_id: int,
        entries: Sequence[Mapping[str, Any]],
        now: str,
    ) -> None:
        for e in entries:
            conn.execute(
                """
                INSERT INTO sheet_entries (
                    sheet_id, zone_id, row_index, category,
                    raw_ocr_number, raw_ocr_price, ocr_confidence,
                    verified_number, verified_price,
                    number_crop_path, price_crop_path,
                    is_blank, is_verified, flags_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sheet_id,
                    int(e["zone_id"]),
                    int(e.get("row_index", 0)),
                    str(e["category"]).strip(),
                    e.get("raw_ocr_number"),
                    e.get("raw_ocr_price"),
                    str(e["ocr_confidence"]) if e.get("ocr_confidence") is not None else None,
                    e.get("verified_number"),
                    int(e["verified_price"]) if e.get("verified_price") not in (None, "") else None,
                    e.get("number_crop_path"),
                    e.get("price_crop_path"),
                    1 if e.get("is_blank") else 0,
                    1 if e.get("is_verified") else 0,
                    json.dumps(e.get("flags") or [], ensure_ascii=False),
                    now,
                    now,
                ),
            )

    def update_entries_batch(
        self, sheet_id: int, updates: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        """Update verified fields on existing entries (preserving ``raw_ocr_*``) or insert manual rows."""
        now = utc_now_iso()
        with self.connect() as conn:
            for item in updates:
                entry_id = item.get("id")
                if entry_id is not None:
                    fields: dict[str, Any] = {"updated_at": now}
                    if "verified_number" in item:
                        val = item["verified_number"]
                        fields["verified_number"] = str(val).strip() if val not in (None, "") else None
                    if "verified_price" in item:
                        pval = item["verified_price"]
                        if pval in (None, ""):
                            fields["verified_price"] = None
                        else:
                            fields["verified_price"] = int(Decimal(str(pval).replace(",", "").strip()))
                    if "category" in item and item["category"] is not None:
                        fields["category"] = str(item["category"]).strip()
                    if "is_blank" in item:
                        fields["is_blank"] = 1 if item["is_blank"] else 0
                    if "is_verified" in item:
                        fields["is_verified"] = 1 if item["is_verified"] else 0
                    if "flags" in item:
                        fields["flags_json"] = json.dumps(item["flags"], ensure_ascii=False)
                    cols = ", ".join(f"{k} = ?" for k in fields)
                    params = list(fields.values()) + [int(entry_id), sheet_id]
                    conn.execute(f"UPDATE sheet_entries SET {cols} WHERE id = ? AND sheet_id = ?", params)
                else:
                    # Manual new row inserted during verification
                    pval = item.get("verified_price")
                    v_price = (
                        int(Decimal(str(pval).replace(",", "").strip()))
                        if pval not in (None, "")
                        else None
                    )
                    conn.execute(
                        """
                        INSERT INTO sheet_entries (
                            sheet_id, zone_id, row_index, category,
                            raw_ocr_number, raw_ocr_price, ocr_confidence,
                            verified_number, verified_price,
                            number_crop_path, price_crop_path,
                            is_blank, is_verified, flags_json, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?, NULL, NULL, ?, ?, '[]', ?, ?)
                        """,
                        (
                            sheet_id,
                            int(item["zone_id"]),
                            int(item.get("row_index", 0)),
                            str(item["category"]).strip(),
                            str(item["verified_number"]).strip() if item.get("verified_number") not in (None, "") else None,
                            v_price,
                            1 if item.get("is_blank") else 0,
                            1 if item.get("is_verified", True) else 0,
                            now,
                            now,
                        ),
                    )
        return self.list_entries(sheet_id)

    def delete_entry(self, sheet_id: int, entry_id: int) -> dict[str, Any] | None:
        """Delete a single entry from ``sheet_entries`` and log a DELETE snapshot in ``audit_logs``."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM sheet_entries WHERE id = ? AND sheet_id = ?",
                (entry_id, sheet_id),
            ).fetchone()
            if row is None:
                return None
            before = dict(row)
            before["is_blank"] = bool(before["is_blank"])
            before["is_verified"] = bool(before["is_verified"])
            before["flags"] = json.loads(before.pop("flags_json") or "[]")

            conn.execute(
                "DELETE FROM sheet_entries WHERE id = ? AND sheet_id = ?",
                (entry_id, sheet_id),
            )
            num_disp = before.get("verified_number") or before.get("raw_ocr_number") or "-"
            price_disp = (
                before.get("verified_price")
                if before.get("verified_price") is not None
                else (before.get("raw_ocr_price") or "-")
            )
            self._insert_audit_log_row(
                conn,
                entity_type="entry",
                entity_id=entry_id,
                action="DELETE",
                summary=f"Deleted entry #{entry_id} on sheet #{sheet_id} ({before['category']}: {num_disp} = {price_disp})",
                before=before,
                after=None,
            )
            return before

    # ------------------------------------------------------------------
    # Immutable Calculation Audit Log
    # ------------------------------------------------------------------
    def append_calculation_records(
        self,
        *,
        sheet_id: int,
        draw_period_id: int | None,
        records: Sequence[CalculationRecord],
        batch_id: str | None = None,
    ) -> str:
        """Append immutable calculation audit records for a calculation run."""
        bid = batch_id or str(uuid.uuid4())
        with self.connect() as conn:
            for rec in records:
                conn.execute(
                    """
                    INSERT INTO calculation_records (
                        batch_id, sheet_id, entry_id, draw_period_id, rule_set_id,
                        rule_set_snapshot_json, category, number, calculation_type,
                        base_amount, discount_pct, discount_amount, net_cost,
                        multiplier, restricted_factor, is_restricted, is_winner,
                        winning_match_reason, formula_text, payout_amount, calculated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bid,
                        sheet_id,
                        rec.entry_id,
                        draw_period_id,
                        rec.rule_set_id,
                        json.dumps(dict(rec.rule_set_snapshot), ensure_ascii=False),
                        rec.category,
                        rec.number,
                        rec.calculation_type,
                        str(rec.base_amount),
                        str(rec.discount_pct),
                        str(rec.discount_amount),
                        str(rec.net_cost),
                        str(rec.multiplier),
                        str(rec.restricted_factor),
                        1 if rec.is_restricted else 0,
                        1 if rec.is_winner else 0,
                        rec.winning_match_reason,
                        rec.formula_text,
                        str(rec.payout_amount),
                        rec.calculated_at,
                    ),
                )
        return bid

    def list_calculation_records(
        self, sheet_id: int, *, batch_id: str | None = None, latest_only: bool = False
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            target_batch = batch_id
            if latest_only and target_batch is None:
                row = conn.execute(
                    "SELECT batch_id FROM calculation_records WHERE sheet_id = ? ORDER BY id DESC LIMIT 1",
                    (sheet_id,),
                ).fetchone()
                if row is None:
                    return []
                target_batch = row["batch_id"]

            if target_batch is not None:
                rows = conn.execute(
                    """
                    SELECT * FROM calculation_records
                    WHERE sheet_id = ? AND batch_id = ?
                    ORDER BY id ASC
                    """,
                    (sheet_id, target_batch),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM calculation_records WHERE sheet_id = ? ORDER BY id ASC",
                    (sheet_id,),
                ).fetchall()

            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["is_restricted"] = bool(d["is_restricted"])
                d["is_winner"] = bool(d["is_winner"])
                d["rule_set_snapshot"] = json.loads(d.pop("rule_set_snapshot_json") or "{}")
                out.append(d)
            return out

    def get_draw_summary(self, draw_id: int) -> dict[str, Any] | None:
        """Aggregate latest immutable calculation totals across all non-deleted sheets in a draw.

        Includes per-sheet winning records, per-customer settlement rollup (``by_customer``),
        and a flat ``all_winners`` list. Uses exact ``Decimal`` arithmetic throughout
        (zero floating-point math).
        """
        draw = self.get_draw(draw_id)
        if draw is None:
            return None

        with self.connect() as conn:
            sheet_rows = conn.execute(
                """
                SELECT id, customer_name, original_filename, status, grand_total, updated_at
                FROM sheets
                WHERE draw_period_id = ? AND deleted_at IS NULL
                ORDER BY id ASC
                """,
                (draw_id,),
            ).fetchall()

            total_gross = Decimal("0")
            total_discount = Decimal("0")
            total_net_cost = Decimal("0")
            total_payout = Decimal("0")
            total_winning_records = 0
            calculated_sheet_count = 0
            by_sheet: list[dict[str, Any]] = []
            all_winners: list[dict[str, Any]] = []
            customer_buckets: dict[str, dict[str, Any]] = {}

            for sr in sheet_rows:
                sid = int(sr["id"])
                raw_cust = str(sr["customer_name"] or "").strip()
                norm_cust = raw_cust if raw_cust else "ไม่ระบุชื่อ"
                latest_batch_row = conn.execute(
                    "SELECT batch_id FROM calculation_records WHERE sheet_id = ? ORDER BY id DESC LIMIT 1",
                    (sid,),
                ).fetchone()

                s_gross = Decimal("0")
                s_discount = Decimal("0")
                s_net = Decimal("0")
                s_payout = Decimal("0")
                s_winners: list[dict[str, Any]] = []
                batch_id: str | None = None
                has_calc = False

                if latest_batch_row is not None:
                    has_calc = True
                    calculated_sheet_count += 1
                    batch_id = str(latest_batch_row["batch_id"])
                    calc_rows = conn.execute(
                        """
                        SELECT category, number, calculation_type, base_amount,
                               discount_amount, net_cost, formula_text, payout_amount, is_winner
                        FROM calculation_records
                        WHERE sheet_id = ? AND batch_id = ?
                        ORDER BY id ASC
                        """,
                        (sid, batch_id),
                    ).fetchall()
                    for cr in calc_rows:
                        s_gross += to_decimal(cr["base_amount"])
                        s_discount += to_decimal(cr["discount_amount"])
                        s_net += to_decimal(cr["net_cost"])
                        s_payout += to_decimal(cr["payout_amount"])
                        if cr["is_winner"]:
                            win_item = {
                                "category": cr["category"],
                                "number": cr["number"],
                                "calculation_type": cr["calculation_type"],
                                "base_amount": str(normalize_decimal(to_decimal(cr["base_amount"]))),
                                "formula_text": cr["formula_text"],
                                "payout_amount": str(normalize_decimal(to_decimal(cr["payout_amount"]))),
                            }
                            s_winners.append(win_item)
                            all_winners.append(
                                {
                                    "sheet_id": sid,
                                    "customer_name": norm_cust,
                                    **win_item,
                                }
                            )

                    total_gross += s_gross
                    total_discount += s_discount
                    total_net_cost += s_net
                    total_payout += s_payout
                    total_winning_records += len(s_winners)

                s_agent = s_net - s_payout
                s_customer = s_payout - s_net
                sheet_item = {
                    "sheet_id": sid,
                    "customer_name": sr["customer_name"],
                    "original_filename": sr["original_filename"],
                    "status": sr["status"],
                    "grand_total": sr["grand_total"],
                    "has_calculation": has_calc,
                    "batch_id": batch_id,
                    "winning_records": len(s_winners),
                    "winners": s_winners,
                    "gross": str(normalize_decimal(s_gross)),
                    "discount": str(normalize_decimal(s_discount)),
                    "net_cost": str(normalize_decimal(s_net)),
                    "payout": str(normalize_decimal(s_payout)),
                    "agent_net_result": str(normalize_decimal(s_agent)),
                    "customer_net_result": str(normalize_decimal(s_customer)),
                }
                by_sheet.append(sheet_item)

                bucket = customer_buckets.get(norm_cust)
                if bucket is None:
                    bucket = {
                        "customer_name": norm_cust,
                        "sheet_count": 0,
                        "calculated_sheet_count": 0,
                        "winning_records": 0,
                        "_gross": Decimal("0"),
                        "_discount": Decimal("0"),
                        "_net_cost": Decimal("0"),
                        "_payout": Decimal("0"),
                        "sheets": [],
                    }
                    customer_buckets[norm_cust] = bucket

                bucket["sheet_count"] += 1
                if has_calc:
                    bucket["calculated_sheet_count"] += 1
                bucket["winning_records"] += len(s_winners)
                bucket["_gross"] += s_gross
                bucket["_discount"] += s_discount
                bucket["_net_cost"] += s_net
                bucket["_payout"] += s_payout
                bucket["sheets"].append(sheet_item)

        by_customer: list[dict[str, Any]] = []
        for bucket in customer_buckets.values():
            c_gross: Decimal = bucket["_gross"]
            c_discount: Decimal = bucket["_discount"]
            c_net: Decimal = bucket["_net_cost"]
            c_payout: Decimal = bucket["_payout"]
            c_cust_net = c_payout - c_net
            c_agent_net = c_net - c_payout
            by_customer.append(
                {
                    "customer_name": bucket["customer_name"],
                    "sheet_count": bucket["sheet_count"],
                    "calculated_sheet_count": bucket["calculated_sheet_count"],
                    "winning_records": bucket["winning_records"],
                    "total_gross": str(normalize_decimal(c_gross)),
                    "total_discount": str(normalize_decimal(c_discount)),
                    "total_net_cost": str(normalize_decimal(c_net)),
                    "total_payout": str(normalize_decimal(c_payout)),
                    "customer_net_result": str(normalize_decimal(c_cust_net)),
                    "agent_net_result": str(normalize_decimal(c_agent_net)),
                    "sheets": bucket["sheets"],
                }
            )

        by_customer.sort(
            key=lambda c: (-to_decimal(c["total_payout"]), -to_decimal(c["total_gross"]), c["customer_name"])
        )

        agent_net = total_net_cost - total_payout
        customer_net = total_payout - total_net_cost
        return {
            "draw": draw,
            "sheet_count": len(sheet_rows),
            "calculated_sheet_count": calculated_sheet_count,
            "winning_records": total_winning_records,
            "total_gross": str(normalize_decimal(total_gross)),
            "total_discount": str(normalize_decimal(total_discount)),
            "total_net_cost": str(normalize_decimal(total_net_cost)),
            "total_payout": str(normalize_decimal(total_payout)),
            "agent_net_result": str(normalize_decimal(agent_net)),
            "customer_net_result": str(normalize_decimal(customer_net)),
            "by_sheet": by_sheet,
            "by_customer": by_customer,
            "all_winners": all_winners,
        }

    def get_draw_exposure(self, draw_id: int) -> dict[str, Any] | None:
        """Aggregate exact bet exposure per ``(category, number)`` across non-deleted sheets in a draw.

        Splits ``ท้าย+โต๊ดท้าย`` 50/50 using each sheet's rule set ``odd_split_mode`` into
        ``ท้ายที่ 1`` and ``โต๊ดท้าย`` legs so the operator sees true total payout risk per number.
        """
        draw = self.get_draw(draw_id)
        if draw is None:
            return None

        restricted_rules = [RestrictedRule.from_dict(r) for r in draw.get("restricted_numbers", [])]
        default_rule_set = self.get_rule_set(None)

        with self.connect() as conn:
            sheet_rows = conn.execute(
                """
                SELECT id, customer_name, rule_set_id
                FROM sheets
                WHERE draw_period_id = ? AND deleted_at IS NULL
                ORDER BY id ASC
                """,
                (draw_id,),
            ).fetchall()

            rule_set_cache: dict[int, dict[str, Any]] = {}
            if default_rule_set is not None:
                rule_set_cache[int(default_rule_set["id"])] = default_rule_set

            buckets: dict[tuple[str, str], dict[str, Any]] = {}
            total_bet_all = Decimal("0")

            for sr in sheet_rows:
                sid = int(sr["id"])
                raw_cust = str(sr["customer_name"] or "").strip()
                norm_cust = raw_cust if raw_cust else "ไม่ระบุชื่อ"

                rid_raw = sr["rule_set_id"]
                active_rs: dict[str, Any] | None = None
                if rid_raw is not None:
                    rid = int(rid_raw)
                    if rid not in rule_set_cache:
                        rrow = conn.execute(
                            "SELECT * FROM rule_sets WHERE id = ?", (rid,)
                        ).fetchone()
                        if rrow is not None:
                            rule_set_cache[rid] = self._decode_rule_row(rrow)
                    active_rs = rule_set_cache.get(rid)
                if active_rs is None:
                    active_rs = default_rule_set

                rules_map = active_rs["rules"] if active_rs is not None else DEFAULT_THAI_RULES
                odd_split_mode = str(
                    active_rs.get("odd_split_mode", "DECIMAL") if active_rs is not None else "DECIMAL"
                ).upper()

                entry_rows = conn.execute(
                    """
                    SELECT category, verified_number, verified_price
                    FROM sheet_entries
                    WHERE sheet_id = ? AND is_blank = 0
                    ORDER BY id ASC
                    """,
                    (sid,),
                ).fetchall()

                for er in entry_rows:
                    num = str(er["verified_number"] or "").strip()
                    price_raw = er["verified_price"]
                    if not num or price_raw in (None, ""):
                        continue
                    try:
                        gross_price = normalize_decimal(to_decimal(price_raw))
                    except (TypeError, ValueError):
                        continue
                    if gross_price <= Decimal("0"):
                        continue

                    raw_cat = str(er["category"] or "").strip()
                    canonical_cat, cfg = resolve_category_rule(raw_cat, rules_map)
                    if cfg is None or canonical_cat is None:
                        legs = [(raw_cat, gross_price, Decimal("0"), None)]
                    else:
                        match_mode = str(cfg.get("match_mode", "")).upper()
                        if match_mode == "LAST3_SPLIT_50_50":
                            straight_amt, rumble_amt, _ = split_combined_price(
                                gross_price, odd_split_mode
                            )
                            straight_rate = to_decimal(cfg.get("straight_payout_rate", "500"))
                            rumble_rate = to_decimal(cfg.get("rumble_payout_rate", "100"))
                            restricted_straight = _find_restricted(
                                canonical_cat, num, restricted_rules
                            ) or _find_restricted("ท้ายที่ 1", num, restricted_rules)
                            restricted_rumble = _find_restricted(
                                canonical_cat, num, restricted_rules
                            ) or _find_restricted("โต๊ดท้าย", num, restricted_rules)
                            legs = [
                                ("ท้ายที่ 1", straight_amt, straight_rate, restricted_straight),
                                ("โต๊ดท้าย", rumble_amt, rumble_rate, restricted_rumble),
                            ]
                        else:
                            payout_rate = to_decimal(cfg.get("payout_rate", "0"))
                            restricted = _find_restricted(canonical_cat, num, restricted_rules)
                            legs = [(canonical_cat, gross_price, payout_rate, restricted)]

                    for leg_cat, leg_amt, base_rate, restricted_rule in legs:
                        if leg_amt <= Decimal("0"):
                            continue
                        is_restricted = restricted_rule is not None
                        if restricted_rule is not None:
                            if restricted_rule.custom_payout_rate is not None:
                                eff_rate = normalize_decimal(restricted_rule.custom_payout_rate)
                            else:
                                eff_rate = normalize_decimal(
                                    base_rate * restricted_rule.payout_factor
                                )
                        else:
                            eff_rate = normalize_decimal(base_rate)

                        leg_potential = leg_amt * eff_rate
                        total_bet_all += leg_amt

                        key = (leg_cat, num)
                        bucket = buckets.get(key)
                        if bucket is None:
                            bucket = {
                                "category": leg_cat,
                                "number": num,
                                "bet_count": 0,
                                "_sheet_ids": set(),
                                "_customers": set(),
                                "_total_bet": Decimal("0"),
                                "_payout_rate": eff_rate,
                                "is_restricted": is_restricted,
                                "_potential_payout": Decimal("0"),
                            }
                            buckets[key] = bucket

                        bucket["bet_count"] += 1
                        bucket["_sheet_ids"].add(sid)
                        bucket["_customers"].add(norm_cust)
                        bucket["_total_bet"] += leg_amt
                        bucket["_potential_payout"] += leg_potential
                        if is_restricted:
                            bucket["is_restricted"] = True
                        if eff_rate > bucket["_payout_rate"]:
                            bucket["_payout_rate"] = eff_rate

        items: list[dict[str, Any]] = []
        for b in buckets.values():
            total_bet_val = normalize_decimal(b["_total_bet"])
            potential_val = normalize_decimal(round_money(b["_potential_payout"]))
            payout_rate_val = normalize_decimal(b["_payout_rate"])
            items.append(
                {
                    "category": b["category"],
                    "number": b["number"],
                    "bet_count": b["bet_count"],
                    "sheet_count": len(b["_sheet_ids"]),
                    "customers": sorted(b["_customers"]),
                    "total_bet": str(total_bet_val),
                    "payout_rate": str(payout_rate_val),
                    "is_restricted": bool(b["is_restricted"]),
                    "potential_payout": str(potential_val),
                }
            )

        items.sort(
            key=lambda it: (
                -to_decimal(it["potential_payout"]),
                -to_decimal(it["total_bet"]),
                it["category"],
                it["number"],
            )
        )

        return {
            "draw": draw,
            "total_unique_numbers": len(items),
            "total_bet_all": str(normalize_decimal(total_bet_all)),
            "items": items,
        }
