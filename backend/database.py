"""SQLite database schema, initialization, and repository helpers.

Key guarantees:
- Foreign keys enabled and WAL mode for responsive local LAN access.
- ``calculation_records`` is strictly append-only (enforced via SQLite BEFORE UPDATE/DELETE
  triggers) so historical audit logs can never be mutated or deleted.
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

from .calculator import DEFAULT_THAI_RULES, CalculationRecord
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
    FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE RESTRICT,
    FOREIGN KEY (draw_period_id) REFERENCES draw_periods(id) ON DELETE SET NULL,
    FOREIGN KEY (rule_set_id) REFERENCES rule_sets(id) ON DELETE SET NULL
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
    FOREIGN KEY (sheet_id) REFERENCES sheets(id) ON DELETE RESTRICT,
    FOREIGN KEY (draw_period_id) REFERENCES draw_periods(id) ON DELETE SET NULL,
    FOREIGN KEY (rule_set_id) REFERENCES rule_sets(id) ON DELETE SET NULL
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
        """Drop legacy FK from calculation_records.entry_id to sheet_entries (idempotent).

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
            has_entry_fk = any(str(row["table"]).lower() == "sheet_entries" for row in fks)
            if not has_entry_fk:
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
        self._migrate_calculation_records_fk()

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

    def list_sheets(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM sheets WHERE status = ? ORDER BY id DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM sheets ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def get_sheet(self, sheet_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sheets WHERE id = ?", (sheet_id,)).fetchone()
            return dict(row) if row else None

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
        return self.list_entries(sheet_id)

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
