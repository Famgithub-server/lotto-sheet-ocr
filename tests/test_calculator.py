"""Unit tests for the Standard Thai Lottery Calculation, Audit & Checksum Engine."""

from __future__ import annotations

import copy
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from backend.calculator import (
    CONFUSABLE_DIGIT_PAIRS,
    DEFAULT_THAI_RULES,
    RestrictedRule,
    WinningNumbers,
    analyze_zone_entry_hints,
    calculate_entry,
    calculate_sheet,
    split_combined_price,
    to_decimal,
    validate_sheet_checksums,
)
from backend.database import Database
from backend.ocr_engine import clean_digits


def test_rejects_raw_float_in_money_math() -> None:
    with pytest.raises(TypeError, match="float"):
        to_decimal(10.5)
    with pytest.raises(TypeError, match="float"):
        calculate_entry(number="123", price=10.5, category="ท้ายที่ 1")  # type: ignore[arg-type]


def test_straight_3_digit_winner_and_loser() -> None:
    win = WinningNumbers(prize_1st_last3="456", prize_bottom_2="89")
    recs_win = calculate_entry(number="456", price=200, category="ท้ายที่ 1", winning=win)
    assert len(recs_win) == 1
    rec = recs_win[0]
    assert rec.is_winner is True
    assert rec.base_amount == Decimal("200")
    assert rec.multiplier == Decimal("500")
    assert rec.payout_amount == Decimal("100000")
    assert rec.formula_text == "200 x 500 = 100,000"

    recs_lose = calculate_entry(number="654", price=200, category="ท้ายที่ 1", winning=win)
    assert recs_lose[0].is_winner is False
    assert recs_lose[0].payout_amount == Decimal("0")


def test_rumble_3_digit_permutations() -> None:
    win = WinningNumbers(prize_1st_last3="456")
    for perm in ("456", "465", "546", "564", "645", "654"):
        recs = calculate_entry(number=perm, price=50, category="โต๊ดท้าย", winning=win)
        assert recs[0].is_winner is True
        assert recs[0].payout_amount == Decimal("5000")
        assert recs[0].formula_text == "50 x 100 = 5,000"

    non_perm = calculate_entry(number="455", price=50, category="โต๊ดท้าย", winning=win)
    assert non_perm[0].is_winner is False
    assert non_perm[0].payout_amount == Decimal("0")


def test_combined_50_50_split_even_and_exact_match() -> None:
    win = WinningNumbers(prize_1st_last3="456")
    # Exact match wins BOTH straight (100 * 500) AND rumble (100 * 100)
    recs = calculate_entry(number="456", price=200, category="ท้าย+โต๊ดท้าย", winning=win)
    assert len(recs) == 2
    straight, rumble = recs
    assert straight.calculation_type == "SPLIT_STRAIGHT_3"
    assert straight.base_amount == Decimal("100")
    assert straight.payout_amount == Decimal("50000")
    assert straight.is_winner is True

    assert rumble.calculation_type == "SPLIT_RUMBLE_3"
    assert rumble.base_amount == Decimal("100")
    assert rumble.payout_amount == Decimal("10000")
    assert rumble.is_winner is True

    # Permutation wins ONLY rumble half
    recs_perm = calculate_entry(number="645", price=200, category="ท้าย+โต๊ดท้าย", winning=win)
    assert recs_perm[0].is_winner is False
    assert recs_perm[0].payout_amount == Decimal("0")
    assert recs_perm[1].is_winner is True
    assert recs_perm[1].payout_amount == Decimal("10000")


def test_combined_50_50_odd_price_modes() -> None:
    # DECIMAL mode (default): exact 7.5 + 7.5 == 15
    s, r, _ = split_combined_price(15, "DECIMAL")
    assert s == Decimal("7.5")
    assert r == Decimal("7.5")
    assert s + r == Decimal("15")

    # FLOOR mode: straight gets 7, rumble gets 8 (sum preserved == 15)
    s, r, _ = split_combined_price(15, "FLOOR")
    assert s == Decimal("7")
    assert r == Decimal("8")
    assert s + r == Decimal("15")

    # CEIL mode: straight gets 8, rumble gets 7 (sum preserved == 15)
    s, r, _ = split_combined_price(15, "CEIL")
    assert s == Decimal("8")
    assert r == Decimal("7")
    assert s + r == Decimal("15")

    win = WinningNumbers(prize_1st_last3="789")
    recs = calculate_entry(
        number="789", price=15, category="ท้าย+โต๊ดท้าย", winning=win, odd_split_mode="DECIMAL"
    )
    assert recs[0].payout_amount == Decimal("3750")  # 7.5 * 500
    assert recs[1].payout_amount == Decimal("750")   # 7.5 * 100


def test_2_digit_top_and_bottom() -> None:
    win = WinningNumbers(prize_1st_last3="456", prize_bottom_2="89")
    # prize_1st_last2 auto-derived as "56"
    top = calculate_entry(number="56", price=100, category="บน", winning=win)[0]
    assert top.is_winner is True
    assert top.payout_amount == Decimal("7000")

    bottom = calculate_entry(number="89", price=30, category="ล่าง", winning=win)[0]
    assert bottom.is_winner is True
    assert bottom.payout_amount == Decimal("2100")

    miss = calculate_entry(number="89", price=30, category="บน", winning=win)[0]
    assert miss.is_winner is False


def test_discount_and_restricted_half_pay() -> None:
    custom_rules = copy.deepcopy(DEFAULT_THAI_RULES)
    custom_rules["ท้ายที่ 1"]["discount_pct"] = "25"
    custom_rules["ล่าง"]["discount_pct"] = "33.33"

    win = WinningNumbers(prize_1st_last3="777", prize_bottom_2="22")
    restricted = [
        RestrictedRule(category="ท้ายที่ 1", number="777", payout_factor=Decimal("0.5"), note="Half-pay"),
        RestrictedRule(category="*", number="22", custom_payout_rate=Decimal("30"), note="Fixed 30x"),
    ]

    r1 = calculate_entry(
        number="777",
        price=200,
        category="ท้ายที่ 1",
        rules_map=custom_rules,
        winning=win,
        restricted_numbers=restricted,
    )[0]
    assert r1.discount_amount == Decimal("50")
    assert r1.net_cost == Decimal("150")
    assert r1.is_restricted is True
    assert r1.payout_amount == Decimal("50000")  # 200 * 500 * 0.5
    assert "เลขอั้น" in r1.formula_text

    r2 = calculate_entry(
        number="22",
        price=100,
        category="ล่าง",
        rules_map=custom_rules,
        winning=win,
        restricted_numbers=restricted,
    )[0]
    assert r2.discount_amount == Decimal("33.33")
    assert r2.net_cost == Decimal("66.67")
    assert r2.payout_amount == Decimal("3000")  # 100 * 30 custom


def test_sheet_checksum_validator_matches_sample_sheet_totals() -> None:
    # Matches the exact 9-column grand total invariant from MAIN.md: 14,560
    zones = [
        {"id": 1, "label": "Col 1", "category": "ท้ายที่ 1", "expected_subtotal": 1700},
        {"id": 2, "label": "Col 2", "category": "ท้าย+โต๊ดท้าย", "expected_subtotal": 2800},
        {"id": 3, "label": "Col 3", "category": "โต๊ดท้าย", "expected_subtotal": 1550},
        {"id": 4, "label": "Col 4", "category": "ท้าย+โต๊ดท้าย", "expected_subtotal": 2100},
        {"id": 5, "label": "Col 5", "category": "ท้ายที่ 1", "expected_subtotal": 1440},
        {"id": 6, "label": "Col 6", "category": "ท้าย+โต๊ดท้าย", "expected_subtotal": 1620},
        {"id": 7, "label": "Col 7", "category": "บน", "expected_subtotal": 1320},
        {"id": 8, "label": "Col 8", "category": "ท้าย+โต๊ดท้าย", "expected_subtotal": 1920},
        {"id": 9, "label": "Col 9", "category": "ท้ายที่ 1", "expected_subtotal": 110},
    ]
    entries = [
        {"id": 1, "zone_id": 1, "row_index": 0, "category": "ท้ายที่ 1", "verified_number": "123", "verified_price": 1700},
        {"id": 2, "zone_id": 2, "row_index": 0, "category": "ท้าย+โต๊ดท้าย", "verified_number": "456", "verified_price": 2800},
        {"id": 3, "zone_id": 3, "row_index": 0, "category": "โต๊ดท้าย", "verified_number": "789", "verified_price": 1550},
        {"id": 4, "zone_id": 4, "row_index": 0, "category": "ท้าย+โต๊ดท้าย", "verified_number": "111", "verified_price": 2100},
        {"id": 5, "zone_id": 5, "row_index": 0, "category": "ท้ายที่ 1", "verified_number": "133", "verified_price": 1440},
        {"id": 6, "zone_id": 6, "row_index": 0, "category": "ท้าย+โต๊ดท้าย", "verified_number": "222", "verified_price": 1620},
        {"id": 7, "zone_id": 7, "row_index": 0, "category": "บน", "verified_number": "45", "verified_price": 1320},
        {"id": 8, "zone_id": 8, "row_index": 0, "category": "ท้าย+โต๊ดท้าย", "verified_number": "333", "verified_price": 1920},
        {"id": 9, "zone_id": 9, "row_index": 0, "category": "ท้ายที่ 1", "verified_number": "823", "verified_price": 110},
    ]
    report = validate_sheet_checksums(zones, entries, sheet_grand_total=14560)
    assert report["is_valid"] is True
    assert report["error_count"] == 0
    assert report["level2_grand_total"]["status"] == "MATCH"

    # Introduce 10-baht mismatch and digit-length error
    bad_entries = copy.deepcopy(entries)
    bad_entries[0]["verified_price"] = 1690
    bad_entries[6]["verified_number"] = "123"  # 3 digits in 2-digit บน zone
    bad_report = validate_sheet_checksums(zones, bad_entries, sheet_grand_total=14560)
    assert bad_report["is_valid"] is False
    assert bad_report["level1_zones"][0]["status"] == "MISMATCH"
    assert bad_report["level1_zones"][0]["difference"] == "-10"
    assert bad_report["level2_grand_total"]["status"] == "MISMATCH"
    assert any("DIGIT_LENGTH_MISMATCH" in x["issues"][0] for x in bad_report["level3_entries"])


def test_calculate_sheet_totals_and_immutable_db_triggers(tmp_path: Path) -> None:
    db = Database(tmp_path / "audit.sqlite")
    db.init_db()
    sheet = db.create_sheet(original_filename="test.png", stored_path=str(tmp_path / "test.png"))
    zones = db.replace_zones(
        sheet["id"],
        [{"label": "Z1", "category": "ท้าย+โต๊ดท้าย", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.5}],
    )
    entries = db.replace_entries(
        sheet["id"],
        [
            {"zone_id": zones[0]["id"], "row_index": 0, "category": "ท้าย+โต๊ดท้าย", "verified_number": "123", "verified_price": 200},
            {"zone_id": zones[0]["id"], "row_index": 1, "category": "บน", "verified_number": "23", "verified_price": 50},
        ],
    )
    summary = calculate_sheet(entries=entries, winning=WinningNumbers(prize_1st_last3="123"))
    assert summary.total_gross == Decimal("250")
    assert summary.total_payout == Decimal("63500")  # (100*500) + (100*100) + (50*70)
    assert summary.customer_net_result == Decimal("63250")

    batch_id = db.append_calculation_records(sheet_id=sheet["id"], draw_period_id=None, records=summary.records)
    stored = db.list_calculation_records(sheet["id"], batch_id=batch_id)
    assert len(stored) == 3

    # Verify SQLite triggers enforce immutability (RULES.md §3.4)
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("UPDATE calculation_records SET payout_amount = '0'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with db.connect() as conn:
            conn.execute("DELETE FROM calculation_records")


def test_clean_digits_thai_and_ocr_lookalikes() -> None:
    assert clean_digits("๐๑๒๓๔๕๖๗๘๙") == "0123456789"
    assert clean_digits("lI|!OoDQBSsZzGbgqTA") == "1111000085522669974"
    assert clean_digits("  lO6.- บาท  ") == "106"
    assert clean_digits("฿ S8, G5") == "5865"
    assert clean_digits("T4b") == "746"
    assert clean_digits("abc-#* ") == "6"  # 'b' -> '6'
    assert clean_digits("xyz-#* ") == "2"  # 'z' -> '2'
    assert clean_digits("M00") == "100"
    assert clean_digits("M0o") == "100"
    assert clean_digits(" m0O ") == "100"
    assert clean_digits("N00") == "100"
    assert clean_digits("W0o") == "100"
    assert clean_digits("H00") == "100"
    assert clean_digits("Lo0") == "100"
    assert clean_digits("lo0") == "100"
    assert clean_digits("L00") == "100"
    assert clean_digits("I0O") == "100"
    assert clean_digits("|oo") == "100"
    assert clean_digits("") == ""


def test_confusable_digit_pairs_are_symmetric() -> None:
    for d, partners in CONFUSABLE_DIGIT_PAIRS.items():
        for p in partners:
            assert d in CONFUSABLE_DIGIT_PAIRS.get(p, ()), f"{d} <-> {p} not symmetric"


def test_analyze_zone_entry_hints_permutations_duplicates_and_prices() -> None:
    entries = [
        # Zone 1: 65 followed by 58 -> 58 suggests 56; 106 triggers unusual price
        {"id": 1, "zone_id": 1, "row_index": 0, "verified_number": "65", "verified_price": 100, "is_blank": False, "is_verified": False},
        {"id": 2, "zone_id": 1, "row_index": 1, "verified_number": "58", "verified_price": 106, "is_blank": False, "is_verified": False},
        # Zone 2: 316 followed by 381 -> 381 suggests 361
        {"id": 3, "zone_id": 2, "row_index": 0, "verified_number": "316", "verified_price": 50, "is_blank": False, "is_verified": False},
        {"id": 4, "zone_id": 2, "row_index": 1, "verified_number": "381", "verified_price": 50, "is_blank": False, "is_verified": False},
        # Zone 3: duplicates 42 / 42 + already-valid reversal pair 65 / 56
        {"id": 5, "zone_id": 3, "row_index": 0, "verified_number": "42", "verified_price": 20, "is_blank": False, "is_verified": False},
        {"id": 6, "zone_id": 3, "row_index": 1, "verified_number": "42", "verified_price": 20, "is_blank": False, "is_verified": False},
        {"id": 7, "zone_id": 3, "row_index": 2, "verified_number": "65", "verified_price": 40, "is_blank": False, "is_verified": False},
        {"id": 8, "zone_id": 3, "row_index": 3, "verified_number": "56", "verified_price": 40, "is_blank": False, "is_verified": False},
        # Zone 4: verified row 65 still informs unverified neighbor 58, but verified row gets no hint
        {"id": 9, "zone_id": 4, "row_index": 0, "verified_number": "65", "verified_price": 103, "is_blank": False, "is_verified": True},
        {"id": 10, "zone_id": 4, "row_index": 1, "verified_number": "58", "verified_price": 15, "is_blank": False, "is_verified": False},
        # Zone 5: blank row ignored
        {"id": 11, "zone_id": 5, "row_index": 0, "verified_number": "58", "verified_price": 106, "is_blank": True, "is_verified": False},
    ]
    snapshot = copy.deepcopy(entries)
    hints = analyze_zone_entry_hints(entries)

    # Pure helper: NEVER mutates entries
    assert entries == snapshot

    # Zone 1: row 1 (58) suggests 56 from 65 AND flags unusual price 106
    h2 = hints[2]
    assert any(
        h["type"] == "PERMUTATION_SUGGESTION" and h["suggested_number"] == "56" and h["neighbor_number"] == "65"
        for h in h2
    )
    assert any(h["type"] == "UNUSUAL_PRICE" and "106" in h["message"] for h in h2)

    # Zone 2: row 1 (381) suggests 361 from 316
    h4 = hints[4]
    assert any(
        h["type"] == "PERMUTATION_SUGGESTION" and h["suggested_number"] == "361" and h["neighbor_number"] == "316"
        for h in h4
    )

    # Zone 3: duplicates flagged; valid reversal pair 65/56 produces NO permutation suggestion
    assert any(h["type"] == "DUPLICATE_IN_ZONE" and h["suggested_number"] is None for h in hints[5])
    assert any(h["type"] == "DUPLICATE_IN_ZONE" and h["suggested_number"] is None for h in hints[6])
    assert 7 not in hints
    assert 8 not in hints

    # Zone 4: verified row 9 has no hints, while unverified row 10 still gets 56 suggestion; price 15 (% 5 == 0) is fine
    assert 9 not in hints
    assert any(h["type"] == "PERMUTATION_SUGGESTION" and h["suggested_number"] == "56" for h in hints[10])
    assert not any(h["type"] == "UNUSUAL_PRICE" for h in hints[10])

    # Zone 5: blank row has no hints
    assert 11 not in hints


def test_hints_consecutive_duplicates_and_confidence_gate() -> None:
    entries = [
        # Non-consecutive duplicate 24 separated by 42/23/32 -> NO DUPLICATE_IN_ZONE
        {"id": 101, "zone_id": 10, "row_index": 0, "verified_number": "24", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 102, "zone_id": 10, "row_index": 1, "verified_number": "42", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 103, "zone_id": 10, "row_index": 2, "verified_number": "23", "verified_price": 30, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 104, "zone_id": 10, "row_index": 3, "verified_number": "32", "verified_price": 30, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 105, "zone_id": 10, "row_index": 4, "verified_number": "24", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        # Consecutive duplicate 55/55 across non-blank rows -> BOTH flagged
        {"id": 106, "zone_id": 11, "row_index": 0, "verified_number": "55", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 107, "zone_id": 11, "row_index": 1, "verified_number": "99", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": True, "is_verified": False},
        {"id": 108, "zone_id": 11, "row_index": 2, "verified_number": "55", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        # Confidence gate for PERMUTATION_SUGGESTION (isolated zones so neighbors don't shadow)
        {"id": 109, "zone_id": 12, "row_index": 0, "verified_number": "65", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 110, "zone_id": 12, "row_index": 1, "verified_number": "58", "verified_price": 50, "ocr_confidence": "0.90", "flags": [], "is_blank": False, "is_verified": False},  # high conf -> suppressed
        {"id": 113, "zone_id": 13, "row_index": 0, "verified_number": "65", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 111, "zone_id": 13, "row_index": 1, "verified_number": "58", "verified_price": 50, "ocr_confidence": "0.84", "flags": [], "is_blank": False, "is_verified": False},  # < 0.85 -> shown
        {"id": 114, "zone_id": 14, "row_index": 0, "verified_number": "65", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 112, "zone_id": 14, "row_index": 1, "verified_number": "58", "verified_price": 50, "ocr_confidence": "0.95", "flags": ["DIGIT_LENGTH_MISMATCH"], "is_blank": False, "is_verified": False},  # flagged -> shown
    ]
    hints = analyze_zone_entry_hints(entries)

    for eid in (101, 102, 103, 104, 105):
        assert not any(h["type"] == "DUPLICATE_IN_ZONE" for h in hints.get(eid, []))

    assert any(h["type"] == "DUPLICATE_IN_ZONE" for h in hints[106])
    assert any(h["type"] == "DUPLICATE_IN_ZONE" for h in hints[108])

    # High-confidence unflagged row 110 gets NO PERMUTATION_SUGGESTION
    assert not any(h["type"] == "PERMUTATION_SUGGESTION" for h in hints.get(110, []))
    # Low-confidence row 111 and flagged row 112 DO get PERMUTATION_SUGGESTION
    assert any(h["type"] == "PERMUTATION_SUGGESTION" and h["suggested_number"] == "56" for h in hints[111])
    assert any(h["type"] == "PERMUTATION_SUGGESTION" and h["suggested_number"] == "56" for h in hints[112])


def test_hints_distinct_neighbor_windows_for_2_vs_3_digit() -> None:
    entries = [
        # 2-digit zone with distance 2: Row 0 (56), Row 1 (23), Row 2 (85 low-conf) -> NO suggestion from Row 0
        # Note: '85' is 1 confusable-digit edit (8->6) from '65', the reversal of '56'.
        {"id": 201, "zone_id": 20, "row_index": 0, "verified_number": "56", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 202, "zone_id": 20, "row_index": 1, "verified_number": "23", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 203, "zone_id": 20, "row_index": 2, "verified_number": "85", "verified_price": 20, "ocr_confidence": "0.70", "is_blank": False, "is_verified": False},
        # 2-digit zone with distance 1: Row 0 (56) and Row 1 (85 low-conf) -> DOES suggest 65
        {"id": 204, "zone_id": 21, "row_index": 0, "verified_number": "56", "verified_price": 20, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 205, "zone_id": 21, "row_index": 1, "verified_number": "85", "verified_price": 20, "ocr_confidence": "0.70", "is_blank": False, "is_verified": False},
        # 3-digit zone with distance 2: Row 0 (316), Row 1 (613), Row 2 (381 low-conf) -> DOES suggest 361
        {"id": 206, "zone_id": 22, "row_index": 0, "verified_number": "316", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 207, "zone_id": 22, "row_index": 1, "verified_number": "613", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 208, "zone_id": 22, "row_index": 2, "verified_number": "381", "verified_price": 50, "ocr_confidence": "0.70", "is_blank": False, "is_verified": False},
        # 3-digit zone isolating distance 2 only: Row 0 (316), Row 1 (999), Row 2 (381 low-conf) -> DOES suggest 361 from Row 0
        {"id": 209, "zone_id": 23, "row_index": 0, "verified_number": "316", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 210, "zone_id": 23, "row_index": 1, "verified_number": "999", "verified_price": 50, "ocr_confidence": "0.95", "is_blank": False, "is_verified": False},
        {"id": 211, "zone_id": 23, "row_index": 2, "verified_number": "381", "verified_price": 50, "ocr_confidence": "0.70", "is_blank": False, "is_verified": False},
    ]
    hints = analyze_zone_entry_hints(entries)

    # Distance 2 must NOT match for 2-digit numbers
    assert not any(h["type"] == "PERMUTATION_SUGGESTION" for h in hints.get(203, []))

    # Distance 1 MUST match for 2-digit numbers (85 -> 65 from 56)
    assert any(
        h["type"] == "PERMUTATION_SUGGESTION"
        and h["suggested_number"] == "65"
        and h["neighbor_number"] == "56"
        for h in hints[205]
    )

    # Distance 2 MUST still match for 3-digit numbers (381 -> 361 from 316 or 613)
    assert any(
        h["type"] == "PERMUTATION_SUGGESTION"
        and h["suggested_number"] == "361"
        for h in hints[208]
    )
    assert any(
        h["type"] == "PERMUTATION_SUGGESTION"
        and h["suggested_number"] == "361"
        and h["neighbor_number"] == "316"
        for h in hints[211]
    )
