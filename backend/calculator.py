"""Standard Thai Lottery Calculation, Audit & Checksum Engine.

All monetary calculations strictly use ``int`` and ``Decimal`` — never binary ``float``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Mapping, Sequence

MONEY_QUANT = Decimal("0.01")
ZERO = Decimal("0")
ONE = Decimal("1")
TWO = Decimal("2")
HUNDRED = Decimal("100")

# Odd-price split handling for combined bets such as ``ท้าย+โต๊ดท้าย``:
# - DECIMAL: exact P/2 for straight and P/2 for rumble (e.g. 15 -> 7.5 + 7.5).
# - FLOOR:   straight = P // 2, rumble = P - straight (e.g. 15 -> 7 + 8).
# - CEIL:    straight = (P + 1) // 2, rumble = P - straight (e.g. 15 -> 8 + 7).
VALID_ODD_SPLIT_MODES = ("DECIMAL", "FLOOR", "CEIL")

DEFAULT_THAI_RULES: dict[str, dict[str, Any]] = {
    "ท้ายที่ 1": {
        "display_name": "ท้ายที่ 1 (3 ตัวบน)",
        "digits": 3,
        "match_mode": "LAST3_EXACT",
        "payout_rate": "500",
        "discount_pct": "0",
        "aliases": ["3ตัวบน", "3 ตัวบน", "เต็ง", "ท้าย1", "straight3"],
    },
    "โต๊ดท้าย": {
        "display_name": "โต๊ดท้าย (3 ตัวโต๊ด)",
        "digits": 3,
        "match_mode": "LAST3_PERMUTATION",
        "payout_rate": "100",
        "discount_pct": "0",
        "aliases": ["3ตัวโต๊ด", "3 ตัวโต๊ด", "โต๊ด", "rumble3"],
    },
    "ท้าย+โต๊ดท้าย": {
        "display_name": "ท้าย+โต๊ดท้าย (50/50 Split)",
        "digits": 3,
        "match_mode": "LAST3_SPLIT_50_50",
        "straight_payout_rate": "500",
        "rumble_payout_rate": "100",
        "discount_pct": "0",
        "aliases": ["เต็ง+โต๊ด", "ท้ายโต๊ด", "split3"],
    },
    "บน": {
        "display_name": "บน (2 ตัวบน)",
        "digits": 2,
        "match_mode": "LAST2_EXACT",
        "payout_rate": "70",
        "discount_pct": "0",
        "aliases": ["2ตัวบน", "2 ตัวบน", "top2"],
    },
    "ล่าง": {
        "display_name": "ล่าง (2 ตัวล่าง)",
        "digits": 2,
        "match_mode": "BOTTOM2_EXACT",
        "payout_rate": "70",
        "discount_pct": "0",
        "aliases": ["2ตัวล่าง", "2 ตัวล่าง", "bottom2"],
    },
}


def to_decimal(value: Decimal | int | str | None, default: Decimal = ZERO) -> Decimal:
    """Safely parse an exact Decimal from Decimal/int/str; rejects raw float."""
    if value is None or value == "":
        return default
    if isinstance(value, float):
        raise TypeError("Raw float values are forbidden in monetary calculations; use int, str, or Decimal.")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    cleaned = str(value).strip().replace(",", "")
    if not cleaned:
        return default
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value: {value!r}") from exc


def normalize_decimal(d: Decimal) -> Decimal:
    """Normalize trailing zeros while keeping plain decimal representation."""
    if d == d.to_integral_value():
        return d.quantize(Decimal("1"))
    text = format(d, "f").rstrip("0").rstrip(".")
    return Decimal(text) if text else ZERO


def fmt_money(value: Decimal | int | str) -> str:
    """Format an exact monetary value with thousands separators, stripping needless .00."""
    d = normalize_decimal(to_decimal(value))
    if d == d.to_integral_value():
        return f"{int(d):,}"
    text = f"{d:,.2f}".rstrip("0").rstrip(".")
    return text


def round_money(d: Decimal) -> Decimal:
    """Round to 2 decimal places using commercial HALF_UP rounding."""
    return d.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def resolve_category_rule(category: str, rules_map: Mapping[str, Mapping[str, Any]]) -> tuple[str | None, Mapping[str, Any] | None]:
    """Resolve a category name or alias against a rule set's category map."""
    if not category:
        return None, None
    key = category.strip()
    if key in rules_map:
        return key, rules_map[key]
    lower_key = key.lower()
    for canonical, cfg in rules_map.items():
        if canonical.lower() == lower_key:
            return canonical, cfg
        aliases = cfg.get("aliases") or []
        for alias in aliases:
            if str(alias).strip().lower() == lower_key:
                return canonical, cfg
    return None, None


def split_combined_price(price: int | Decimal, odd_split_mode: str = "DECIMAL") -> tuple[Decimal, Decimal, str]:
    """Split a combined ``ท้าย+โต๊ดท้าย`` price 50/50 according to ``odd_split_mode``.

    Guarantees ``straight + rumble == price`` for every supported mode.
    """
    mode = (odd_split_mode or "DECIMAL").upper()
    if mode not in VALID_ODD_SPLIT_MODES:
        raise ValueError(f"Unsupported odd_split_mode: {odd_split_mode!r}")

    total = to_decimal(price)
    if total % TWO == ZERO:
        half = normalize_decimal(total / TWO)
        return half, half, f"{fmt_money(total)}/2"

    if mode == "DECIMAL":
        half = normalize_decimal(total / TWO)
        return half, half, f"{fmt_money(total)}/2"

    int_total = int(total.to_integral_value())
    if total != Decimal(int_total):
        half = normalize_decimal(total / TWO)
        return half, half, f"{fmt_money(total)}/2"

    if mode == "FLOOR":
        straight = Decimal(int_total // 2)
        rumble = Decimal(int_total - (int_total // 2))
        return straight, rumble, f"floor({int_total}/2)"

    # CEIL
    straight = Decimal((int_total + 1) // 2)
    rumble = Decimal(int_total - ((int_total + 1) // 2))
    return straight, rumble, f"ceil({int_total}/2)"


@dataclass(frozen=True)
class WinningNumbers:
    """Winning numbers for a Thai lottery draw period."""

    prize_1st_last3: str | None = None
    prize_1st_last2: str | None = None
    prize_bottom_2: str | None = None
    extra_prizes: Mapping[str, str] = field(default_factory=dict)

    def resolved_last2(self) -> str | None:
        if self.prize_1st_last2:
            return self.prize_1st_last2.strip()
        if self.prize_1st_last3 and len(self.prize_1st_last3.strip()) == 3:
            return self.prize_1st_last3.strip()[-2:]
        return None


@dataclass(frozen=True)
class RestrictedRule:
    """Restricted / half-pay number (``เลขอั้น``) rule for a draw period."""

    category: str
    number: str
    payout_factor: Decimal = Decimal("0.5")
    custom_payout_rate: Decimal | None = None
    note: str = ""

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "RestrictedRule":
        custom_raw = row.get("custom_payout_rate")
        return cls(
            category=str(row.get("category", "*")).strip(),
            number=str(row.get("number", "")).strip(),
            payout_factor=to_decimal(row.get("payout_factor"), Decimal("0.5")),
            custom_payout_rate=to_decimal(custom_raw) if custom_raw not in (None, "") else None,
            note=str(row.get("note") or ""),
        )


@dataclass(frozen=True)
class CalculationRecord:
    """Immutable audit record for a single calculated bet (or split leg)."""

    entry_id: int | None
    zone_id: int | None
    category: str
    number: str
    calculation_type: str
    base_amount: Decimal
    discount_pct: Decimal
    discount_amount: Decimal
    net_cost: Decimal
    multiplier: Decimal
    restricted_factor: Decimal
    is_restricted: bool
    is_winner: bool
    winning_match_reason: str
    formula_text: str
    payout_amount: Decimal
    rule_set_id: int | None = None
    rule_set_snapshot: Mapping[str, Any] = field(default_factory=dict)
    calculated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "zone_id": self.zone_id,
            "category": self.category,
            "number": self.number,
            "calculation_type": self.calculation_type,
            "base_amount": str(normalize_decimal(self.base_amount)),
            "discount_pct": str(normalize_decimal(self.discount_pct)),
            "discount_amount": str(normalize_decimal(self.discount_amount)),
            "net_cost": str(normalize_decimal(self.net_cost)),
            "multiplier": str(normalize_decimal(self.multiplier)),
            "restricted_factor": str(normalize_decimal(self.restricted_factor)),
            "is_restricted": self.is_restricted,
            "is_winner": self.is_winner,
            "winning_match_reason": self.winning_match_reason,
            "formula_text": self.formula_text,
            "payout_amount": str(normalize_decimal(self.payout_amount)),
            "rule_set_id": self.rule_set_id,
            "rule_set_snapshot": dict(self.rule_set_snapshot),
            "calculated_at": self.calculated_at,
        }


@dataclass(frozen=True)
class SheetCalculationSummary:
    """Aggregated exact calculation summary for an entire sheet."""

    total_entries: int
    total_records: int
    winning_records: int
    total_gross: Decimal
    total_discount: Decimal
    total_net_cost: Decimal
    total_payout: Decimal
    customer_net_result: Decimal  # payout - net_cost
    agent_net_result: Decimal     # net_cost - payout
    by_category: Mapping[str, Mapping[str, str]]
    records: tuple[CalculationRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_entries": self.total_entries,
            "total_records": self.total_records,
            "winning_records": self.winning_records,
            "total_gross": str(normalize_decimal(self.total_gross)),
            "total_discount": str(normalize_decimal(self.total_discount)),
            "total_net_cost": str(normalize_decimal(self.total_net_cost)),
            "total_payout": str(normalize_decimal(self.total_payout)),
            "customer_net_result": str(normalize_decimal(self.customer_net_result)),
            "agent_net_result": str(normalize_decimal(self.agent_net_result)),
            "by_category": {k: dict(v) for k, v in self.by_category.items()},
            "records": [r.to_dict() for r in self.records],
        }


def _find_restricted(
    category: str,
    number: str,
    restricted_numbers: Sequence[RestrictedRule],
) -> RestrictedRule | None:
    """Match exact (category, number) first, then wildcard ('*', number)."""
    num = number.strip()
    cat = category.strip()
    wildcard_match: RestrictedRule | None = None
    for rule in restricted_numbers:
        if rule.number != num:
            continue
        if rule.category == cat:
            return rule
        if rule.category == "*":
            wildcard_match = rule
    return wildcard_match


def _check_match(match_mode: str, number: str, winning: WinningNumbers | None) -> tuple[bool, str]:
    """Return ``(is_winner, reason)`` for a single bet leg."""
    if not winning:
        return False, "Draw result pending"

    num = number.strip()
    mode = match_mode.upper()

    if mode == "LAST3_EXACT":
        if not winning.prize_1st_last3:
            return False, "1st prize last 3 pending"
        target = winning.prize_1st_last3.strip()
        if num == target:
            return True, f"Exact match with 1st prize last 3 ({target})"
        return False, ""

    if mode == "LAST3_PERMUTATION":
        if not winning.prize_1st_last3:
            return False, "1st prize last 3 pending"
        target = winning.prize_1st_last3.strip()
        if len(num) == 3 and len(target) == 3 and sorted(num) == sorted(target):
            return True, f"Permutation match with 1st prize last 3 ({target})"
        return False, ""

    if mode == "LAST2_EXACT":
        target = winning.resolved_last2()
        if not target:
            return False, "1st prize last 2 pending"
        if num == target:
            return True, f"Exact match with 1st prize last 2 ({target})"
        return False, ""

    if mode == "BOTTOM2_EXACT":
        if not winning.prize_bottom_2:
            return False, "Bottom 2-digit prize pending"
        target = winning.prize_bottom_2.strip()
        if num == target:
            return True, f"Exact match with bottom 2 ({target})"
        return False, ""

    if mode == "RUN_TOP":
        if not winning.prize_1st_last3:
            return False, "1st prize last 3 pending"
        target = winning.prize_1st_last3.strip()
        if len(num) == 1 and num in target:
            return True, f"Digit {num} appears in 1st prize last 3 ({target})"
        return False, ""

    if mode == "RUN_BOTTOM":
        if not winning.prize_bottom_2:
            return False, "Bottom 2-digit prize pending"
        target = winning.prize_bottom_2.strip()
        if len(num) == 1 and num in target:
            return True, f"Digit {num} appears in bottom 2 ({target})"
        return False, ""

    # Custom exact match via extra_prizes
    if mode in winning.extra_prizes:
        target = str(winning.extra_prizes[mode]).strip()
        if num == target:
            return True, f"Exact match with {mode} ({target})"
        return False, ""

    return False, f"Unrecognized match mode: {match_mode}"


def _build_single_record(
    *,
    entry_id: int | None,
    zone_id: int | None,
    category: str,
    number: str,
    calculation_type: str,
    base_amount: Decimal,
    discount_pct: Decimal,
    base_multiplier: Decimal,
    match_mode: str,
    winning: WinningNumbers | None,
    restricted: RestrictedRule | None,
    rule_set_id: int | None,
    rule_snapshot: Mapping[str, Any],
    amount_note: str = "",
) -> CalculationRecord:
    """Create a single immutable ``CalculationRecord`` using exact Decimal math."""
    disc_amount = normalize_decimal(round_money(base_amount * discount_pct / HUNDRED))
    net_cost = normalize_decimal(base_amount - disc_amount)

    is_restricted = restricted is not None
    if restricted is not None:
        if restricted.custom_payout_rate is not None:
            effective_multiplier = normalize_decimal(restricted.custom_payout_rate)
            restricted_factor = (
                normalize_decimal(effective_multiplier / base_multiplier)
                if base_multiplier != ZERO
                else ONE
            )
            mult_text = f"{fmt_money(effective_multiplier)} [เลขอั้น custom]"
        else:
            restricted_factor = normalize_decimal(restricted.payout_factor)
            effective_multiplier = normalize_decimal(base_multiplier * restricted_factor)
            mult_text = f"{fmt_money(base_multiplier)} x {fmt_money(restricted_factor)} [เลขอั้น]"
    else:
        restricted_factor = ONE
        effective_multiplier = normalize_decimal(base_multiplier)
        mult_text = fmt_money(base_multiplier)

    is_winner, reason = _check_match(match_mode, number, winning)
    payout = normalize_decimal(round_money(base_amount * effective_multiplier)) if is_winner else ZERO

    amt_part = f"{fmt_money(base_amount)} ({amount_note})" if amount_note else fmt_money(base_amount)
    if is_winner:
        formula = f"{amt_part} x {mult_text} = {fmt_money(payout)}"
    elif winning is None or "pending" in reason.lower():
        formula = f"{amt_part} x {mult_text} (pending draw)"
    else:
        formula = f"{amt_part} x {mult_text} = 0 (no match)"

    return CalculationRecord(
        entry_id=entry_id,
        zone_id=zone_id,
        category=category,
        number=number,
        calculation_type=calculation_type,
        base_amount=normalize_decimal(base_amount),
        discount_pct=normalize_decimal(discount_pct),
        discount_amount=disc_amount,
        net_cost=net_cost,
        multiplier=base_multiplier,
        restricted_factor=restricted_factor,
        is_restricted=is_restricted,
        is_winner=is_winner,
        winning_match_reason=reason,
        formula_text=formula,
        payout_amount=payout,
        rule_set_id=rule_set_id,
        rule_set_snapshot=dict(rule_snapshot),
    )


def calculate_entry(
    *,
    number: str,
    price: int | Decimal | str,
    category: str,
    rules_map: Mapping[str, Mapping[str, Any]] | None = None,
    winning: WinningNumbers | None = None,
    restricted_numbers: Sequence[RestrictedRule] = (),
    odd_split_mode: str = "DECIMAL",
    entry_id: int | None = None,
    zone_id: int | None = None,
    rule_set_id: int | None = None,
    rule_set_meta: Mapping[str, Any] | None = None,
) -> list[CalculationRecord]:
    """Calculate a single verified lottery entry into 1 or 2 immutable ``CalculationRecord`` objects."""
    active_rules = rules_map if rules_map is not None else DEFAULT_THAI_RULES
    canonical_cat, cfg = resolve_category_rule(category, active_rules)
    if cfg is None or canonical_cat is None:
        raise ValueError(f"Unknown lottery category: {category!r}")

    clean_num = str(number).strip()
    expected_digits = int(cfg.get("digits", 0))
    if expected_digits and len(clean_num) != expected_digits:
        raise ValueError(
            f"Category {canonical_cat!r} requires {expected_digits} digits, got {len(clean_num)} ({clean_num!r})."
        )
    if not clean_num.isdigit():
        raise ValueError(f"Lottery number must contain digits only, got {clean_num!r}.")

    gross_price = normalize_decimal(to_decimal(price))
    if gross_price <= ZERO:
        raise ValueError(f"Bet price must be greater than zero, got {gross_price}.")

    discount_pct = to_decimal(cfg.get("discount_pct"), ZERO)
    match_mode = str(cfg.get("match_mode", "LAST3_EXACT")).upper()

    snapshot: dict[str, Any] = {
        "category": canonical_cat,
        "rule": dict(cfg),
        "odd_split_mode": odd_split_mode.upper(),
    }
    if rule_set_meta:
        snapshot["rule_set"] = dict(rule_set_meta)

    if match_mode == "LAST3_SPLIT_50_50":
        straight_amt, rumble_amt, split_note = split_combined_price(gross_price, odd_split_mode)
        straight_rate = to_decimal(cfg.get("straight_payout_rate", "500"))
        rumble_rate = to_decimal(cfg.get("rumble_payout_rate", "100"))

        restricted_straight = _find_restricted(canonical_cat, clean_num, restricted_numbers) or _find_restricted(
            "ท้ายที่ 1", clean_num, restricted_numbers
        )
        restricted_rumble = _find_restricted(canonical_cat, clean_num, restricted_numbers) or _find_restricted(
            "โต๊ดท้าย", clean_num, restricted_numbers
        )

        rec_straight = _build_single_record(
            entry_id=entry_id,
            zone_id=zone_id,
            category=canonical_cat,
            number=clean_num,
            calculation_type="SPLIT_STRAIGHT_3",
            base_amount=straight_amt,
            discount_pct=discount_pct,
            base_multiplier=straight_rate,
            match_mode="LAST3_EXACT",
            winning=winning,
            restricted=restricted_straight,
            rule_set_id=rule_set_id,
            rule_snapshot=snapshot,
            amount_note=split_note,
        )
        rec_rumble = _build_single_record(
            entry_id=entry_id,
            zone_id=zone_id,
            category=canonical_cat,
            number=clean_num,
            calculation_type="SPLIT_RUMBLE_3",
            base_amount=rumble_amt,
            discount_pct=discount_pct,
            base_multiplier=rumble_rate,
            match_mode="LAST3_PERMUTATION",
            winning=winning,
            restricted=restricted_rumble,
            rule_set_id=rule_set_id,
            rule_snapshot=snapshot,
            amount_note=split_note,
        )
        return [rec_straight, rec_rumble]

    calc_type_map = {
        "LAST3_EXACT": "STRAIGHT_3",
        "LAST3_PERMUTATION": "RUMBLE_3",
        "LAST2_EXACT": "TOP_2",
        "BOTTOM2_EXACT": "BOTTOM_2",
        "RUN_TOP": "RUN_TOP",
        "RUN_BOTTOM": "RUN_BOTTOM",
    }
    calc_type = calc_type_map.get(match_mode, "CUSTOM")
    payout_rate = to_decimal(cfg.get("payout_rate", "0"))
    restricted = _find_restricted(canonical_cat, clean_num, restricted_numbers)

    rec = _build_single_record(
        entry_id=entry_id,
        zone_id=zone_id,
        category=canonical_cat,
        number=clean_num,
        calculation_type=calc_type,
        base_amount=gross_price,
        discount_pct=discount_pct,
        base_multiplier=payout_rate,
        match_mode=match_mode,
        winning=winning,
        restricted=restricted,
        rule_set_id=rule_set_id,
        rule_snapshot=snapshot,
    )
    return [rec]


def calculate_sheet(
    *,
    entries: Sequence[Mapping[str, Any]],
    rules_map: Mapping[str, Mapping[str, Any]] | None = None,
    winning: WinningNumbers | None = None,
    restricted_numbers: Sequence[RestrictedRule] = (),
    odd_split_mode: str = "DECIMAL",
    rule_set_id: int | None = None,
    rule_set_meta: Mapping[str, Any] | None = None,
) -> SheetCalculationSummary:
    """Calculate all non-blank entries on a sheet and return exact immutable summary."""
    all_records: list[CalculationRecord] = []
    by_cat_acc: dict[str, dict[str, Any]] = {}
    counted_entries = 0

    for entry in entries:
        if entry.get("is_blank"):
            continue
        number = entry.get("verified_number")
        price = entry.get("verified_price")
        if number in (None, "") or price in (None, ""):
            continue
        counted_entries += 1
        cat = str(entry.get("category", "")).strip()
        recs = calculate_entry(
            number=str(number),
            price=price,
            category=cat,
            rules_map=rules_map,
            winning=winning,
            restricted_numbers=restricted_numbers,
            odd_split_mode=odd_split_mode,
            entry_id=entry.get("id"),
            zone_id=entry.get("zone_id"),
            rule_set_id=rule_set_id,
            rule_set_meta=rule_set_meta,
        )
        all_records.extend(recs)
        for rec in recs:
            bucket = by_cat_acc.setdefault(
                rec.category,
                {
                    "records": 0,
                    "winners": 0,
                    "gross": ZERO,
                    "discount": ZERO,
                    "net_cost": ZERO,
                    "payout": ZERO,
                },
            )
            bucket["records"] += 1
            if rec.is_winner:
                bucket["winners"] += 1
            bucket["gross"] += rec.base_amount
            bucket["discount"] += rec.discount_amount
            bucket["net_cost"] += rec.net_cost
            bucket["payout"] += rec.payout_amount

    total_gross = sum((r.base_amount for r in all_records), ZERO)
    total_discount = sum((r.discount_amount for r in all_records), ZERO)
    total_net_cost = sum((r.net_cost for r in all_records), ZERO)
    total_payout = sum((r.payout_amount for r in all_records), ZERO)
    winning_count = sum(1 for r in all_records if r.is_winner)

    by_category_out: dict[str, dict[str, str]] = {}
    for cat, b in by_cat_acc.items():
        by_category_out[cat] = {
            "records": str(b["records"]),
            "winners": str(b["winners"]),
            "gross": str(normalize_decimal(b["gross"])),
            "discount": str(normalize_decimal(b["discount"])),
            "net_cost": str(normalize_decimal(b["net_cost"])),
            "payout": str(normalize_decimal(b["payout"])),
        }

    return SheetCalculationSummary(
        total_entries=counted_entries,
        total_records=len(all_records),
        winning_records=winning_count,
        total_gross=normalize_decimal(total_gross),
        total_discount=normalize_decimal(total_discount),
        total_net_cost=normalize_decimal(total_net_cost),
        total_payout=normalize_decimal(total_payout),
        customer_net_result=normalize_decimal(total_payout - total_net_cost),
        agent_net_result=normalize_decimal(total_net_cost - total_payout),
        by_category=by_category_out,
        records=tuple(all_records),
    )


def validate_sheet_checksums(
    zones: Sequence[Mapping[str, Any]],
    entries: Sequence[Mapping[str, Any]],
    sheet_grand_total: int | Decimal | str | None,
    rules_map: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run mandatory 3-level accuracy validation.

    - Level 1: For each zone, ``SUM(entry prices) == zone.expected_subtotal``.
    - Level 2: ``SUM(zone expected_subtotals) == sheet_grand_total`` (and cross-check
      ``SUM(all entry prices) == sheet_grand_total``).
    - Level 3: Each non-blank entry has a known category, exact required digit length,
      digits-only number, and positive integer/Decimal price.
    """
    active_rules = rules_map if rules_map is not None else DEFAULT_THAI_RULES

    entries_by_zone: dict[Any, list[Mapping[str, Any]]] = {}
    for e in entries:
        entries_by_zone.setdefault(e.get("zone_id"), []).append(e)

    level1_zones: list[dict[str, Any]] = []
    level3_entries: list[dict[str, Any]] = []
    errors = 0
    warnings = 0

    all_entries_sum = ZERO
    all_expected_subtotals_sum = ZERO
    zones_with_subtotal = 0

    for z in zones:
        zid = z.get("id")
        z_entries = entries_by_zone.get(zid, [])
        z_sum = ZERO
        z_active_count = 0
        z_entry_errors = 0

        for e in z_entries:
            if e.get("is_blank"):
                continue
            num_raw = e.get("verified_number")
            price_raw = e.get("verified_price")
            cat = str(e.get("category") or z.get("category") or "").strip()

            entry_issues: list[str] = []
            canonical_cat, cfg = resolve_category_rule(cat, active_rules)
            if cfg is None:
                entry_issues.append(f"UNKNOWN_CATEGORY:{cat}")
            else:
                expected_digits = int(cfg.get("digits", 0))
                num_str = "" if num_raw is None else str(num_raw).strip()
                if not num_str:
                    entry_issues.append("MISSING_NUMBER")
                elif not num_str.isdigit():
                    entry_issues.append(f"NON_DIGIT_NUMBER:{num_str}")
                elif expected_digits and len(num_str) != expected_digits:
                    entry_issues.append(
                        f"DIGIT_LENGTH_MISMATCH:expected_{expected_digits}_got_{len(num_str)}"
                    )

            parsed_price: Decimal | None = None
            if price_raw in (None, ""):
                entry_issues.append("MISSING_PRICE")
            else:
                try:
                    parsed_price = to_decimal(price_raw)
                    if parsed_price <= ZERO:
                        entry_issues.append(f"NON_POSITIVE_PRICE:{parsed_price}")
                    else:
                        z_sum += parsed_price
                except (ValueError, TypeError):
                    entry_issues.append(f"INVALID_PRICE:{price_raw}")

            z_active_count += 1
            if entry_issues:
                z_entry_errors += 1
                errors += len(entry_issues)
                level3_entries.append(
                    {
                        "entry_id": e.get("id"),
                        "zone_id": zid,
                        "row_index": e.get("row_index"),
                        "category": canonical_cat or cat,
                        "number": num_raw,
                        "price": str(price_raw) if price_raw is not None else None,
                        "issues": entry_issues,
                    }
                )

        all_entries_sum += z_sum
        exp_sub_raw = z.get("expected_subtotal")
        if exp_sub_raw in (None, ""):
            status = "UNSET"
            diff = None
            warnings += 1
        else:
            exp_sub = to_decimal(exp_sub_raw)
            all_expected_subtotals_sum += exp_sub
            zones_with_subtotal += 1
            diff = normalize_decimal(z_sum - exp_sub)
            if diff == ZERO:
                status = "MATCH"
            else:
                status = "MISMATCH"
                errors += 1

        level1_zones.append(
            {
                "zone_id": zid,
                "label": z.get("label") or f"Zone {zid}",
                "category": z.get("category"),
                "entry_count": z_active_count,
                "computed_sum": str(normalize_decimal(z_sum)),
                "expected_subtotal": str(normalize_decimal(to_decimal(exp_sub_raw))) if exp_sub_raw not in (None, "") else None,
                "difference": str(diff) if diff is not None else None,
                "status": status,
                "entry_error_count": z_entry_errors,
            }
        )

    # Level 2: Grand total validation
    grand_total_dec = (
        normalize_decimal(to_decimal(sheet_grand_total))
        if sheet_grand_total not in (None, "")
        else None
    )
    all_subtotals_set = len(zones) > 0 and zones_with_subtotal == len(zones)

    if grand_total_dec is None:
        l2_status = "UNSET"
        sub_diff = None
        entry_diff = None
        warnings += 1
    else:
        sub_diff = (
            normalize_decimal(all_expected_subtotals_sum - grand_total_dec)
            if all_subtotals_set
            else None
        )
        entry_diff = normalize_decimal(all_entries_sum - grand_total_dec)
        if entry_diff == ZERO and (sub_diff is None or sub_diff == ZERO):
            l2_status = "MATCH"
        else:
            l2_status = "MISMATCH"
            errors += 1

    level2 = {
        "status": l2_status,
        "sheet_grand_total": str(grand_total_dec) if grand_total_dec is not None else None,
        "sum_zone_subtotals": str(normalize_decimal(all_expected_subtotals_sum)) if zones_with_subtotal else None,
        "sum_all_entries": str(normalize_decimal(all_entries_sum)),
        "all_zone_subtotals_set": all_subtotals_set,
        "subtotals_difference": str(sub_diff) if sub_diff is not None else None,
        "entries_difference": str(entry_diff) if entry_diff is not None else None,
    }

    is_valid = errors == 0 and len(zones) > 0 and len(level3_entries) == 0
    return {
        "is_valid": is_valid,
        "error_count": errors,
        "warning_count": warnings,
        "level1_zones": level1_zones,
        "level2_grand_total": level2,
        "level3_entries": level3_entries,
    }


# Symmetric confusable handwritten digit pairs for non-destructive OCR hints.
# Never auto-applied — always presented to a human for confirmation (RULES.md §3.3).
CONFUSABLE_DIGIT_PAIRS: dict[str, tuple[str, ...]] = {
    "0": ("6", "8"),
    "1": ("4", "7"),
    "2": ("7",),
    "3": ("8",),
    "4": ("1", "9"),
    "5": ("6",),
    "6": ("0", "5", "8"),
    "7": ("1", "2"),
    "8": ("0", "3", "6"),
    "9": ("4",),
}


def _is_low_confidence_or_flagged(entry: Mapping[str, Any]) -> bool:
    """Return True when entry has flags, missing confidence, or confidence below 0.85."""
    if entry.get("flags"):
        return True
    conf_raw = entry.get("ocr_confidence")
    if conf_raw in (None, ""):
        return True
    try:
        conf_val = Decimal(str(conf_raw))
    except (InvalidOperation, ValueError, TypeError):
        return True
    return conf_val < Decimal("0.85")


def analyze_zone_entry_hints(
    entries: Sequence[Mapping[str, Any]],
) -> dict[int, list[dict[str, Any]]]:
    """Return non-destructive OCR review hints keyed by ``entry['id']``.

    Pure helper — never mutates ``entries``. Checks each zone's non-blank, unverified
    entries in row order for:
    1. ``DUPLICATE_IN_ZONE``: exact same ``verified_number`` appears on two consecutive
       non-blank rows (``row[i] == row[i-1]``).
    2. ``PERMUTATION_SUGGESTION``: for low-confidence (``< 0.85``), missing-confidence,
       or flagged entries only, replacing exactly 1 digit with a confusable partner
       produces a permutation/reversal of a neighboring entry within ``±1`` row for
       2-digit numbers or ``±2`` rows for 3-digit numbers.
    3. ``UNUSUAL_PRICE``: positive price that is not a multiple of 5 (e.g. ``106``).
    """
    hints_by_entry_id: dict[int, list[dict[str, Any]]] = {}
    entries_by_zone: dict[Any, list[tuple[int, Mapping[str, Any]]]] = {}

    for pos, entry in enumerate(entries):
        if entry.get("is_blank"):
            continue
        entries_by_zone.setdefault(entry.get("zone_id"), []).append((pos, entry))

    five = Decimal("5")

    for _zone_id, indexed_rows in entries_by_zone.items():
        # Preserve explicit row_index order (falling back to input order)
        ordered = [
            row
            for _, row in sorted(
                indexed_rows,
                key=lambda item: (
                    item[1].get("row_index") if item[1].get("row_index") is not None else item[0],
                    item[0],
                ),
            )
        ]

        row_nums: list[str] = []
        for entry in ordered:
            raw_num = entry.get("verified_number")
            num_str = "" if raw_num is None else str(raw_num).strip()
            row_nums.append(num_str)

        for idx, entry in enumerate(ordered):
            entry_id = entry.get("id")
            if entry_id is None:
                continue
            # Only attach hints for unverified entries; verified rows act as trusted context
            if entry.get("is_verified"):
                continue

            entry_hints: list[dict[str, Any]] = []
            num_str = row_nums[idx]

            # 1. Consecutive duplicate in same zone (row[i] == row[i-1])
            is_consec_dup = bool(
                num_str
                and num_str.isdigit()
                and (
                    (idx > 0 and row_nums[idx - 1] == num_str)
                    or (idx + 1 < len(ordered) and row_nums[idx + 1] == num_str)
                )
            )
            if is_consec_dup:
                entry_hints.append(
                    {
                        "type": "DUPLICATE_IN_ZONE",
                        "message": "เลขซ้ำติดกันในโซนนี้ (อาจอ่านเลขกลับผิด)",
                        "suggested_number": None,
                    }
                )

            # 2. Permutation / reversal 1-confusable-digit suggestion:
            #    2-digit numbers occur in adjacent pairs (±1 row only);
            #    3-digit numbers can have 3-6 permutations in a block (±2 rows).
            # Only emit for low-confidence (< 0.85), missing-confidence, or flagged entries
            if (
                num_str
                and num_str.isdigit()
                and len(num_str) in (2, 3)
                and _is_low_confidence_or_flagged(entry)
            ):
                sorted_cur = sorted(num_str)
                # Order neighbors by closest distance first, earlier row on tie
                offsets = (-1, 1) if len(num_str) == 2 else (-1, 1, -2, 2)
                neighbor_indices = [
                    idx + delta
                    for delta in offsets
                    if 0 <= idx + delta < len(ordered)
                ]
                immediate_neighbor_nums = {
                    row_nums[j]
                    for j in neighbor_indices
                    if row_nums[j] and row_nums[j].isdigit() and len(row_nums[j]) == len(num_str)
                }

                already_perm = any(
                    sorted(n_num) == sorted_cur for n_num in immediate_neighbor_nums
                )
                if not already_perm:
                    seen_suggestions: set[str] = set()
                    for j in neighbor_indices:
                        n_num = row_nums[j]
                        if not n_num or not n_num.isdigit() or len(n_num) != len(num_str):
                            continue
                        sorted_n = sorted(n_num)
                        for char_pos, ch in enumerate(num_str):
                            for alt in CONFUSABLE_DIGIT_PAIRS.get(ch, ()):
                                candidate = num_str[:char_pos] + alt + num_str[char_pos + 1 :]
                                if (
                                    candidate != n_num
                                    and sorted(candidate) == sorted_n
                                    and candidate not in immediate_neighbor_nums
                                    and candidate not in seen_suggestions
                                ):
                                    seen_suggestions.add(candidate)
                                    entry_hints.append(
                                        {
                                            "type": "PERMUTATION_SUGGESTION",
                                            "suggested_number": candidate,
                                            "neighbor_number": n_num,
                                            "message": f"อาจเป็น {candidate}? (กลับจาก {n_num})",
                                        }
                                    )

            # 3. Suspicious non-multiple-of-5 price
            price_raw = entry.get("verified_price")
            if price_raw not in (None, ""):
                try:
                    parsed_price = to_decimal(price_raw)
                    if parsed_price > ZERO and (parsed_price % five) != ZERO:
                        price_disp = fmt_money(parsed_price)
                        entry_hints.append(
                            {
                                "type": "UNUSUAL_PRICE",
                                "message": f"ราคา {price_disp} ไม่ลงท้าย 0/5 (เช็กเลข 0/6/8)",
                                "suggested_number": None,
                            }
                        )
                except (ValueError, TypeError):
                    pass

            if entry_hints:
                hints_by_entry_id[int(entry_id)] = entry_hints

    return hints_by_entry_id
