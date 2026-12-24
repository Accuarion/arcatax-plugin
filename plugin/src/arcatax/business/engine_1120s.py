"""Form 1120-S engine, milestone M1-b: page 1, Schedule B question 11, the Form 1125-E test, Schedule K and the
per-shareholder Schedule K-1 allocation. Pure and deterministic: no LLM, no I/O beyond the rules file.

Not in M1-b (added in M1-c): Form 8825, Schedule D / Form 8949, Schedules L, M-1 and M-2, cost of goods sold
(Form 1125-A). Inputs that would need them are refused rather than approximated.

Rules and their sources live in ``rules/<year>/business/form_1120s.yaml`` and in
``tests/scenarios/business/1120s/README.md``. Hand-checked scenarios S1-S3 in that folder are the reference results.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from . import asset_books
from .schema import (
    InventoryMethod,
    Section263A,
    SCHEDULE_L_ASSET_LINES,
    SCHEDULE_L_CONTRA,
    SCHEDULE_L_LIABILITY_LINES,
    BusinessReturnState,
    CapitalSale,
    DeductionCategory,
    Form1120SInputs,
    RentalProperty,
    ScheduleLColumn,
    Shareholder,
)

D = Decimal
ZERO = D(0)


SCHEDULE_L_DEBT_QUESTION = ("For Schedule L: for each mortgage, note or other loan, how much was due within one year (line 17) and how much later (line 20), at the start and at the end of the year?")


class OutOfScope(ValueError):
    """The return needs something ArcaTax does not handle. The message is shown to the user as is."""


INVENTORY_UNANSWERED = ("Page 1 lines 2 and 3 are not final: you have not said whether the business sells products "
                        "or holds inventory. If it does, cost of goods sold (Form 1125-A) is needed.")
_PRO = "Not supported, see a professional: "
INVENTORY_REFUSALS = {
    "cash": _PRO + ("inventory with the cash method. A business must use an accrual method for inventory items "
                    "unless it is a small business taxpayer using one of the alternative inventory methods (Form "
                    "1125-A line 9a(iv)-(vi)), which ArcaTax does not support yet."),
    "withdrawn": _PRO + ("goods were taken for personal use. That is generally a distribution of "
                         "property to an owner, which ArcaTax does not handle."),
    "lifo": _PRO + "LIFO inventories (Form 970, LIFO reserve, possible LIFO recapture).",
    "263a": _PRO + "section 263A (uniform capitalization) costs on Form 1125-A line 4.",
    "change": _PRO + ("a change in inventory method or in determining quantities, cost or valuations needs a section "
                      "481(a) adjustment and possibly Form 3115."),
    "method": _PRO + "only the cost method and lower of cost or market are supported (Form 1125-A line 9a(i)-(ii)).",
    "subnormal": _PRO + ("damaged, obsolete or unsalable goods are valued at their bona fide selling price under "
                         "special rules (Form 1125-A line 9b), which ArcaTax does not support."),
}


def form_1125a(x: Form1120SInputs, method: "Any") -> dict[str, Any] | None:
    """Form 1125-A (Rev. November 2024). Returns None when the business has no inventory. Every closing figure is
    the user's own count or valuation; ArcaTax never estimates it. Unsupported cases raise OutOfScope; unanswered
    screening questions raise NeedsAnswer."""
    if not x.sells_products_or_holds_inventory:
        return None
    inv = x.inventory
    if method is None:
        raise NeedsAnswer("Does the business use the cash or the accrual method? (Inventory items generally "
                          "require accrual.)")
    if getattr(method, "value", method) == "cash":
        raise OutOfScope(INVENTORY_REFUSALS["cash"])
    if inv is None:
        raise NeedsAnswer("The business holds inventory: enter the Form 1125-A figures (inventory at the start of "
                          "the year, purchases, labor, other costs, and your own closing inventory).")
    checks = (("goods_withdrawn_for_personal_use", "Did anyone take goods from inventory for personal use?",
               "withdrawn"),
              ("lifo_used", "Did the business adopt or use LIFO for any goods this year?", "lifo"),
              ("change_in_inventory_method", "Was there any change in how quantities, cost or values were "
                                             "determined between the opening and closing inventory, or a change "
                                             "in accounting method?", "change"),
              ("goods_damaged_obsolete_or_unsalable", "Were any goods damaged, obsolete or unsalable at normal "
                                                      "prices?", "subnormal"))
    for field, question, refusal in checks:
        v = getattr(inv, field)
        if v is None:
            raise NeedsAnswer(question)
        if v:
            raise OutOfScope(INVENTORY_REFUSALS[refusal])
    if inv.section_263a_applies is None:
        raise NeedsAnswer("Do the rules of section 263A (uniform capitalization) apply to the business? "
                          "(Form 1125-A line 9e; a small business taxpayer is not required to capitalize costs "
                          "under section 263A.) Answer yes, no or not sure.")
    if inv.section_263a_applies != Section263A.NO:
        raise OutOfScope(INVENTORY_REFUSALS["263a"])
    if inv.valuation_method is None:
        raise NeedsAnswer("How is the closing inventory valued: at cost, or at the lower of cost or market?")
    if inv.valuation_method not in (InventoryMethod.COST, InventoryMethod.LOWER_OF_COST_OR_MARKET):
        raise OutOfScope(INVENTORY_REFUSALS["method"])
    if inv.cost_of_labor > 0 and inv.cost_of_labor_is_w2_wages is None:
        raise NeedsAnswer("Were the production workers whose pay is in cost of labor paid on Form W-2?")
    items = []
    if inv.valuation_method == InventoryMethod.LOWER_OF_COST_OR_MARKET:
        if not inv.closing_items:
            raise NeedsAnswer("For lower of cost or market, list the closing inventory item by item with each "
                              "item's cost and market value (your own count and valuation).")
        for it in inv.closing_items:                       # Treas. Reg. 1.471-4(c): each article compared
            items.append({"label": it.label, "cost": it.cost, "market": it.market, "value": min(it.cost, it.market)})
        line7 = sum((i["value"] for i in items), ZERO)
    else:
        if inv.inventory_end is None and not inv.closing_items:
            raise NeedsAnswer("What is the inventory at the end of the year, at cost? It must be your own count "
                              "and valuation.")
        if inv.inventory_end is not None:
            line7 = inv.inventory_end
        else:
            items = [{"label": it.label, "cost": it.cost, "market": it.market, "value": it.cost}
                     for it in inv.closing_items]
            line7 = sum((i["value"] for i in items), ZERO)
    l5 = sum((c.amount for c in inv.other_costs), ZERO)
    lines = {"1": inv.inventory_beginning, "2": inv.purchases, "3": inv.cost_of_labor, "4": ZERO, "5": l5}
    lines["6"] = lines["1"] + lines["2"] + lines["3"] + lines["4"] + lines["5"]
    lines["7"] = line7
    lines["8"] = lines["6"] - lines["7"]
    return {"lines": lines,
            "line_9": {"9a": inv.valuation_method.value, "9b_subnormal_writedown": False, "9c_lifo_adopted": False,
                       "9e_section_263a_applies": "No", "9f_change": "No"},
            "line_5_statement": [{"label": c.label, "amount": c.amount} for c in inv.other_costs],
            "closing_items": items,
            "labor_is_w2_wages": bool(inv.cost_of_labor_is_w2_wages),
            "note": "Closing inventory is your own count and valuation; ArcaTax does not estimate it."}


class NeedsAnswer(ValueError):
    """A question the user must answer before ArcaTax can compute. The message is the question."""


FORM_4797_MESSAGE = ("not supported, needs Form 4797: '{d}' was used in the business. Sales of business property "
                     "go on Form 4797, which ArcaTax does not prepare. Please use a tax professional for this sale.")


def _dollars(x: Decimal | int) -> Decimal:
    return D(x).quantize(D(1), rounding=ROUND_HALF_UP)


def _pos(x: Decimal) -> Decimal:
    return x if x > 0 else ZERO


# ---------------------------------------------------------------------------
# Ownership and allocation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Ownership:
    shareholder_ids: tuple[str, ...]          # in the order shareholders were added (tie-break order)
    share_days: dict[str, int]
    total_share_days: int
    shares_outstanding: Decimal
    begin_shares: dict[str, Decimal]
    end_shares: dict[str, Decimal]
    changed: bool                             # any shareholder's holding changed during the year


def ownership(shareholders: list[Shareholder], tax_year: int) -> Ownership:
    """Share-days per shareholder. Requires every day of the (calendar) tax year to have the same number of shares
    outstanding, which holds when shares only move between shareholders (no issuance or redemption in M1)."""
    start, end = date(tax_year, 1, 1), date(tax_year, 12, 31)
    days = (end - start).days + 1
    daily = [D(0)] * days
    share_days: dict[str, int] = {}
    begin: dict[str, Decimal] = {}
    final: dict[str, Decimal] = {}
    changed = False
    for sh in shareholders:
        total = 0
        held: set[Decimal] = set()
        for p in sh.ownership_periods:
            if p.start < start or p.end > end:
                raise OutOfScope(f"Ownership periods for '{sh.nickname}' must fall within {tax_year}.")
            if p.shares != p.shares.to_integral_value():
                raise OutOfScope("Fractional shares are not supported.")
            for i in range((p.start - start).days, (p.end - start).days + 1):
                daily[i] += p.shares
            total += int(p.shares) * ((p.end - p.start).days + 1)
            held.add(p.shares)
        share_days[sh.id] = total
        begin[sh.id] = next((p.shares for p in sh.ownership_periods if p.start == start), ZERO)
        final[sh.id] = next((p.shares for p in sh.ownership_periods if p.end == end), ZERO)
        covered = sum((p.end - p.start).days + 1 for p in sh.ownership_periods)
        if sh.ownership_periods and (covered != days or len(held) > 1):
            changed = True
    outstanding = daily[0]
    if outstanding <= 0 or any(d != outstanding for d in daily):
        bad = next(start + timedelta(days=i) for i, d in enumerate(daily) if d != outstanding) if outstanding > 0 \
            else start
        raise OutOfScope(f"Shares outstanding must be the same on every day of {tax_year} (check the ownership "
                         f"periods around {bad.isoformat()}). Share issuances and redemptions are not supported.")
    return Ownership(tuple(sh.id for sh in shareholders), share_days, int(outstanding) * days, outstanding,
                     begin, final, changed)


def allocate(amount: Decimal, own: Ownership) -> dict[str, Decimal]:
    """Split a whole-dollar Schedule K amount by share-days. Largest remainder on the size of the amount (sign kept);
    exact ties go to the shareholder added first. The parts always add up to ``amount``."""
    return split(amount, {sid: Fraction(own.share_days[sid], own.total_share_days) for sid in own.shareholder_ids})


def split(amount: Decimal, shares: dict[str, Fraction]) -> dict[str, Decimal]:
    """Split whole dollars by shares that add up to 1 (largest remainder, ties in the order given)."""
    amount = D(amount)
    if amount != amount.to_integral_value():
        raise ValueError("split() takes whole dollars")
    sign = -1 if amount < 0 else 1
    mag = int(abs(amount))
    exact = {sid: mag * f for sid, f in shares.items()}
    floors = {sid: int(e) for sid, e in exact.items()}                   # Fraction >= 0, int() floors
    left = mag - sum(floors.values())
    for sid in sorted(shares, key=lambda sid: -(exact[sid] - floors[sid]))[:left]:      # sorted() keeps ties in order
        floors[sid] += 1
    return {sid: D(sign * n) for sid, n in floors.items()}


# ---------------------------------------------------------------------------
# Form 8825, Schedule D, Schedule L
# ---------------------------------------------------------------------------
_8825_EXPENSES = (("3", "advertising"), ("4", "auto_and_travel"), ("5", "cleaning_and_maintenance"),
                  ("6", "commissions"), ("7", "insurance"), ("8", "interest"), ("9", "legal_and_professional"),
                  ("10", "real_estate_taxes"), ("11", "repairs"), ("12", "utilities"), ("13", "wages_and_salaries"),
                  ("14", "depreciation"), ("17", "other_deductions"))


def form_8825(props: list[RentalProperty]) -> dict[str, Any]:
    """Form 8825 (Rev. December 2025): per-property lines 2a-19, totals 20a, 20b, 21, 22a, 23."""
    rows = []
    for i, r in enumerate(props):
        if r.personal_use_days:
            raise OutOfScope(f"'{r.nickname}' has personal-use days. Mixed personal and rental use is not supported.")
        line = {"2a": r.gross_rents, "2b": r.other_rental_income}
        line["2c"] = line["2a"] + line["2b"]
        for n, f in _8825_EXPENSES:
            line[n] = getattr(r, f)
        line["15"] = line["16"] = ZERO                       # reserved
        line["18"] = sum((line[n] for n, _ in _8825_EXPENSES), ZERO)
        line["19"] = line["2c"] - line["18"]
        rows.append({"property": "ABCD"[i] if i < 4 else str(i + 1), "nickname": r.nickname,
                     "type_code": r.property_type, "fair_rental_days": r.fair_rental_days,
                     "personal_use_days": r.personal_use_days, "lines": line,
                     "address": "You write the property's address on line 1(a); ArcaTax does not store it."})
    l20a = sum((r["lines"]["2c"] for r in rows), ZERO)
    l20b = sum((r["lines"]["18"] for r in rows), ZERO)
    l21 = l22a = ZERO                                        # Form 4797 dispositions / pass-through rentals: out
    return {"properties": rows, "20a": l20a, "20b": l20b, "21": l21, "22a": l22a, "23": l20a - l20b + l21 + l22a}


def _long_term(sale: CapitalSale) -> bool:
    """Held more than 1 year (Form 8949 Part II)."""
    a = sale.date_acquired
    try:
        anniversary = a.replace(year=a.year + 1)
    except ValueError:                                       # Feb 29
        anniversary = a.replace(year=a.year + 1, day=28)
    return sale.date_sold > anniversary


_SHORT_BOX = {(True, True): "A", (True, False): "B", (False, False): "C"}
_LONG_BOX = {(True, True): "D", (True, False): "E", (False, False): "F"}
_BOX_LINE = {"A": "1b", "B": "2", "C": "3", "D": "8b", "E": "9", "F": "10"}
SUPPORTED_ADJUSTMENT_CODES = ("W",)


def schedule_d(sales: list[CapitalSale], cap_gain_distributions: Decimal) -> dict[str, Any]:
    """Schedule D (Form 1120-S) Parts I-II and Form 8949. A Form 1099-B sale with basis reported and no adjustment
    goes on line 1a/8a; every other sale goes on Form 8949 in box A-F and onto Schedule D lines 1b, 2, 3, 8b, 9, 10.
    Column (h) = (d) - (e) + (g). Business-use property is refused (Form 4797)."""
    lines = {n: {"d": ZERO, "e": ZERO, "g": ZERO, "h": ZERO} for n in ("1a", "1b", "2", "3", "8a", "8b", "9", "10")}
    f8949: dict[str, list[dict[str, Any]]] = {b: [] for b in "ABCDEF"}
    for sale in sales:
        if sale.used_in_business is None:
            raise NeedsAnswer(f"Was '{sale.description}' used in the trade or business (rather than "
                              "held as an investment)? Answer used_in_business on that sale.")
        if sale.used_in_business:
            raise OutOfScope(FORM_4797_MESSAGE.format(d=sale.description))
        code = (sale.adjustment_code or "").strip().upper() or None
        if code and code not in SUPPORTED_ADJUSTMENT_CODES:
            raise OutOfScope(f"Form 8949 code {code!r} on '{sale.description}' is not supported (only W).")
        long_term = _long_term(sale)
        h = sale.proceeds - sale.cost + sale.adjustment_amount
        if sale.form_1099b and sale.basis_reported_to_irs and not code:
            n = "8a" if long_term else "1a"
        else:
            box = (_LONG_BOX if long_term else _SHORT_BOX)[(sale.form_1099b, sale.basis_reported_to_irs)]
            n = _BOX_LINE[box]
            f8949[box].append({"description": sale.description, "date_acquired": sale.date_acquired.isoformat(),
                               "date_sold": sale.date_sold.isoformat(), "d": sale.proceeds, "e": sale.cost,
                               "f": code, "g": sale.adjustment_amount, "h": h})
        lines[n]["d"] += sale.proceeds
        lines[n]["e"] += sale.cost
        lines[n]["g"] += sale.adjustment_amount
        lines[n]["h"] += h
    l7 = sum((lines[n]["h"] for n in ("1a", "1b", "2", "3")), ZERO)          # lines 4-6: out of scope (0)
    l13 = cap_gain_distributions
    l15 = sum((lines[n]["h"] for n in ("8a", "8b", "9", "10")), ZERO) + l13   # lines 11, 12, 14: 0
    form_8949 = {b: {"rows": rows, "totals": {c: sum((r[c] for r in rows), ZERO) for c in "degh"}}
                 for b, rows in f8949.items() if rows}
    return {"lines": lines, "7": l7, "13": l13, "15": l15, "part_iii_23": ZERO, "form_8949": form_8949}


def schedule_m2(x: Form1120SInputs, k: dict[str, Decimal]) -> dict[str, Any]:
    """Schedule M-2 columns (a) AAA and (d) OAA, per the 2025 Instructions for Form 1120-S, Schedule M-2:
    increases, then decreases; if decreases exceed increases the excess (net negative adjustment) is applied only
    after distributions; distributions reduce the AAA determined without the net negative adjustment, not below
    zero; then the OAA; anything left is not entered on Schedule M-2."""
    if x.has_accumulated_earnings_and_profits or x.has_previously_taxed_income:
        raise OutOfScope("S corporations with accumulated earnings and profits or previously taxed income (Schedule "
                         "M-2 columns (b) and (c)) are not supported.")
    gains = ("2", "3c", "4", "5a", "6", "7", "8a", "9", "10")
    l2 = _pos(k["1"])
    l3 = sum((_pos(k[n]) for n in gains), ZERO)                         # income other than tax-exempt income
    l4 = _pos(-k["1"])
    l5 = (sum((_pos(-k[n]) for n in gains), ZERO)
          + sum((k[n] for n in ("11", "12a", "12b", "12c", "12d", "12e", "16c", "16f")), ZERO))
    increases, decreases = l2 + l3, l4 + l5
    nna = _pos(decreases - increases)
    aaa_for_distributions = x.aaa_beginning + (ZERO if nna else increases - decreases)
    l6 = x.aaa_beginning + l2 + l3 - l4 - l5
    dist = k["16d"]
    l7 = min(dist, _pos(aaa_for_distributions))
    l8 = l6 - l7
    # Column (d) OAA: tax-exempt income in, related expenses out (none in M1), then remaining distributions.
    d3 = k["16a"] + k["16b"]
    d6 = x.oaa_beginning + d3
    d7 = min(dist - l7, _pos(d6))
    col_a = {"1": x.aaa_beginning, "2": l2, "3": l3, "4": l4, "5": l5, "6": l6, "7": l7, "8": l8}
    col_d = {"1": x.oaa_beginning, "3": d3, "5": ZERO, "6": d6, "7": d7, "8": d6 - d7}
    return {"a": col_a, "d": col_d, "net_negative_adjustment": nna,
            "aaa_available_for_distributions": aaa_for_distributions,
            "distributions_not_on_m2": dist - l7 - d7}


def schedule_l_totals(col: ScheduleLColumn) -> dict[str, Decimal]:
    v = {n: col.lines.get(n, ZERO) for n in (*SCHEDULE_L_ASSET_LINES, *SCHEDULE_L_LIABILITY_LINES)}
    sign = {n: (-1 if n in SCHEDULE_L_CONTRA else 1) for n in v}
    t15 = sum((sign[n] * v[n] for n in SCHEDULE_L_ASSET_LINES), ZERO)
    t27 = sum((sign[n] * v[n] for n in SCHEDULE_L_LIABILITY_LINES), ZERO)
    return {**v, "15": t15, "27": t27}


# ---------------------------------------------------------------------------
# Return
# ---------------------------------------------------------------------------
def _scope_check(s: BusinessReturnState) -> None:
    p = s.profile
    if not p.calendar_year:
        raise OutOfScope("Fiscal tax years are not supported yet; ArcaTax handles calendar-year S corporations only.")
    if p.files_schedule_m3:
        raise OutOfScope("Returns with Schedule M-3 (generally total assets of $10 million or more) are not supported.")
    if not s.shareholders:
        raise OutOfScope("Add at least one shareholder with ownership periods before calculating.")
    if any(not sh.ownership_periods for sh in s.shareholders):
        raise OutOfScope("Every shareholder needs ownership periods (dates and shares) before calculating.")


def compute_1120s(s: BusinessReturnState, rules: dict[str, Any]) -> dict[str, Any]:
    """Compute page 1, Schedule B Q11, the Form 1125-E test, Schedule K and every shareholder's K-1."""
    s, asset_detail, asset_warnings = asset_books.apply(s)
    _scope_check(s)
    x: Form1120SInputs = s.inputs_1120s or Form1120SInputs()
    f1125a = form_1125a(x, s.profile.accounting_method)
    c = rules["computation"]
    meals_frac = D(str(c["meals_deductible_fraction"]))
    own = ownership(s.shareholders, s.tax_year)
    warnings: list[str] = list(asset_warnings)
    lines_2_3_final = x.sells_products_or_holds_inventory is not None
    if not lines_2_3_final:
        warnings.append(INVENTORY_UNANSWERED)

    # ---- Page 1 ------------------------------------------------------------
    l1a, l1b = x.gross_receipts, x.returns_and_allowances
    l1c = l1a - l1b
    l2 = f1125a["lines"]["8"] if f1125a else ZERO      # Form 1125-A line 8
    l3 = l1c - l2
    l4 = ZERO                                   # Form 4797: out of scope
    l5 = x.other_income
    l6 = l3 + l4 + l5
    meals = sum((d.amount for d in x.other_deductions if d.category == DeductionCategory.MEALS), ZERO)
    meals_deductible = _dollars(meals * meals_frac)
    meals_nondeductible = meals - meals_deductible
    general_other = sum((d.amount for d in x.other_deductions if d.category == DeductionCategory.GENERAL), ZERO)
    l20 = general_other + meals_deductible
    lines_7_18 = {
        "7": x.officer_compensation, "8": x.salaries_and_wages, "9": x.repairs_and_maintenance,
        "10": x.bad_debts, "11": x.rents, "12": x.taxes_and_licenses, "13": x.interest_expense,
        "14": x.depreciation, "15": x.depletion, "16": x.advertising, "17": x.pension_profit_sharing,
        "18": x.employee_benefit_programs,
    }
    l19 = ZERO
    l21 = sum(lines_7_18.values(), ZERO) + l19 + l20
    l22 = l6 - l21
    l23a = l23b = ZERO
    l23c = l23a + l23b
    l24a, l24b = x.estimated_tax_payments, x.tax_deposited_with_7004
    l24c = l24d = ZERO
    l24z = l24a + l24b + l24c + l24d
    l25 = ZERO
    l26 = _pos(l23c + l25 - l24z)
    l27 = _pos(l24z - l23c - l25)
    page1 = {"1a": l1a, "1b": l1b, "1c": l1c, "2": l2, "3": l3, "4": l4, "5": l5, "6": l6, **lines_7_18,
             "19": l19, "20": l20, "21": l21, "22": l22, "23a": l23a, "23b": l23b, "23c": l23c, "24a": l24a,
             "24b": l24b, "24c": l24c, "24d": l24d, "24z": l24z, "25": l25, "26": l26, "27": l27}
    line20_statement = [{"description": d.description, "entered": d.amount,
                         "deducted": (_dollars(d.amount * meals_frac) if d.category == DeductionCategory.MEALS
                                      else d.amount)} for d in x.other_deductions]
    if meals:   # per-item rounding must not drift from the total used on line 20
        drift = meals_deductible - sum((r["deducted"] for r, d in zip(line20_statement, x.other_deductions)
                                        if d.category == DeductionCategory.MEALS), ZERO)
        if drift:
            line20_statement.append({"description": "rounding of meals total", "entered": ZERO, "deducted": drift})

    # ---- Form 8825 and Schedule D -----------------------------------------------
    f8825 = form_8825(x.rental_properties)
    sch_d = schedule_d(x.capital_sales, x.capital_gain_distributions)

    expensed = asset_books.section_179(x, asset_detail, l22 + x.officer_compensation, s.tax_year, warnings)

    # ---- Schedule K ----------------------------------------------------------
    k = {"1": l22, "2": f8825["23"], "3a": ZERO, "3b": ZERO, "3c": ZERO, "4": x.interest_income,
         "5a": x.ordinary_dividends, "5b": x.qualified_dividends, "6": x.royalties, "7": sch_d["7"], "8a": sch_d["15"],
         "9": ZERO, "10": ZERO, "11": expensed, "12a": ZERO, "12b": ZERO, "12c": ZERO, "12d": ZERO, "12e": ZERO,
         "16a": ZERO, "16b": ZERO, "16c": meals_nondeductible, "16f": ZERO}
    k["16d"] = sum((sh.distributions_received for sh in s.shareholders), ZERO)
    k["17a"] = k["4"] + k["5a"] + k["6"] + k["10"]                 # [I] Lines 17a and 17b
    k["18"] = (sum((k[n] for n in ("1", "2", "3c", "4", "5a", "6", "7", "8a", "9", "10")), ZERO)
               - sum((k[n] for n in ("11", "12a", "12b", "12c", "12d", "12e")), ZERO) - k["16f"])
    # Treas. Reg. 1.199A-2(b)(2)(i), (b)(4): W-2 wages are the Form W-2 amounts paid to employees, counted when the
    # wage expense is taken into account in computing QBI; production wages in cost of goods sold reduce ordinary
    # income, so they are included when the user says the workers were paid on Form W-2.
    labor_w2 = f1125a["lines"]["3"] if (f1125a and f1125a["labor_is_w2_wages"]) else ZERO
    w2_wages = (x.w2_wages_for_199a if x.w2_wages_for_199a is not None
                else x.officer_compensation + x.salaries_and_wages + labor_w2)
    rental_qbi = sum((row["lines"]["19"] for row, r in zip(f8825["properties"], x.rental_properties)
                      if r.qbi_trade_or_business), ZERO)
    k17d = {"qbi": k["1"] + rental_qbi, "qbi_from_rentals": rental_qbi, "w2_wages": w2_wages,
            "ubia": x.ubia_for_199a, "sstb": x.is_sstb}

    # ---- Schedule B Q11 and Form 1125-E ---------------------------------------
    # Form 8825 income: the instructions cite lines 2, 21, 22a of the pre-2025 revision; with the December 2025
    # revision ArcaTax counts total rental income (line 20a), plus any gains on lines 21 and 22a (both 0 in M1).
    total_receipts = (l1a + _pos(l4) + _pos(l5) + _pos(k["3a"]) + k["4"] + k["5a"] + k["6"]
                      + _pos(k["7"]) + _pos(k["8a"]) + _pos(k["9"]) + _pos(k["10"])
                      + f8825["20a"] + _pos(f8825["21"]) + _pos(f8825["22a"]))
    assets = s.profile.total_assets_end_of_year
    if assets is None:
        q11: bool | None = None
        warnings.append("Total assets at the end of the year are needed to answer Schedule B question 11 (whether "
                        "Schedules L and M-1 are required).")
    else:
        q11 = (total_receipts < c["schedules_l_m1_receipts_limit"]) and (assets < c["schedules_l_m1_assets_limit"])
    schedule_l: dict[str, Any] | None = None
    schedule_m1: dict[str, Any] | None = None
    if q11 is False:
        if x.schedule_l_beginning is None or x.schedule_l_end is None or x.books is None:
            warnings.append("Schedule B question 11 is No, so Schedules L and M-1 are required. Enter the balance "
                            "sheet at the start and end of the year and the net income per books. "
                            + SCHEDULE_L_DEBT_QUESTION)
        else:
            schedule_l = {"beginning": schedule_l_totals(x.schedule_l_beginning),
                          "end": schedule_l_totals(x.schedule_l_end)}
            for when in ("beginning", "end"):
                if schedule_l[when]["15"] != schedule_l[when]["27"]:
                    warnings.append(f"Schedule L does not balance at the {when} of the year: total assets "
                                    f"{schedule_l[when]['15']} vs liabilities and equity {schedule_l[when]['27']}.")
            if assets is not None and schedule_l["end"]["15"] != assets:
                warnings.append(f"Total assets on Schedule L ({schedule_l['end']['15']}) differ from page 1 item F "
                                f"({assets}).")
            if not (schedule_l["beginning"]["17"] or schedule_l["end"]["17"]) and \
                    (schedule_l["beginning"]["20"] or schedule_l["end"]["20"]):
                warnings.append(SCHEDULE_L_DEBT_QUESTION + " (Only line 20 has an amount.)")
            schedule_m1 = _schedule_m1(x, k, meals_nondeductible, f8825, warnings)
    form_1125e_required = total_receipts >= c["form_1125e_receipts_threshold"]

    # ---- K-1s ------------------------------------------------------------------
    allocated_items = ("1", "2", "3c", "4", "5a", "5b", "6", "7", "8a", "11", "16c", "17a")
    alloc = {n: allocate(k[n], own) for n in allocated_items}
    alloc_199a = {n: allocate(k17d[n], own) for n in ("qbi", "qbi_from_rentals", "w2_wages", "ubia")}
    decimals = int(c.get("item_g_decimals", 4))
    k1s = []
    for sh in s.shareholders:
        frac = Fraction(own.share_days[sh.id], own.total_share_days)
        g = (D(frac.numerator) / D(frac.denominator) * 100).quantize(D(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
        k1s.append({
            "shareholder_id": sh.id, "nickname": sh.nickname,
            "item_d_total_shares": {"beginning": own.shares_outstanding, "end": own.shares_outstanding},
            "item_g_allocation_pct": f"{g:.{decimals}f}",       # string: always shows every decimal
            "item_g_note": ("Weighted for days owned (Instructions for Form 1120-S, Item G). The IRS sets no number "
                            "of decimals: confirm with a preparer.") if own.changed else None,
            "item_h_shares": {"beginning": own.begin_shares[sh.id], "end": own.end_shares[sh.id]},
            "item_i_loans_from_shareholder": {"beginning": ZERO, "end": ZERO},
            "share_days": own.share_days[sh.id],
            "boxes": {
                "1": alloc["1"][sh.id], "2": alloc["2"][sh.id], "3": alloc["3c"][sh.id], "4": alloc["4"][sh.id],
                "5a": alloc["5a"][sh.id], "5b": alloc["5b"][sh.id], "6": alloc["6"][sh.id],
                "7": alloc["7"][sh.id], "8a": alloc["8a"][sh.id], "11": alloc["11"][sh.id],
                "16C": alloc["16c"][sh.id], "16D": sh.distributions_received,
                "17A": alloc["17a"][sh.id],
                "17V": {"qbi": alloc_199a["qbi"][sh.id],
                        "qbi_from_rentals": alloc_199a["qbi_from_rentals"][sh.id],
                        "w2_wages": alloc_199a["w2_wages"][sh.id],
                        "ubia": alloc_199a["ubia"][sh.id], "sstb": x.is_sstb},
            },
        })
        if sh.works_in_business and x.officer_compensation == 0 and sh.distributions_received > 0:
            warnings.append(f"'{sh.nickname}' works in the business and received distributions, but no officer "
                            "compensation is entered. The IRS expects reasonable wages before distributions; "
                            "consider asking a tax professional. (A reminder only: nothing was changed.)")

    return {
        "form": "1120-S", "tax_year": s.tax_year, "page1_lines_2_3_final": lines_2_3_final,
        "page1": page1, "line20_statement": line20_statement,
        "schedule_b": {"q11_total_receipts": total_receipts, "q11_total_assets": assets, "q11_answer_yes": q11},
        "form_1125e_required": form_1125e_required,
        "schedule_k": k, "schedule_k_17d_199a": k17d,
        "shareholders_during_year": sum(1 for v in own.share_days.values() if v > 0),
        "k1s": k1s,
        "warnings": warnings,
        "depreciation": asset_books.for_form_4562(x, asset_detail, l22 + x.officer_compensation, expensed),
        "form_8825": f8825 if x.rental_properties else None,
        "schedule_d": sch_d if (x.capital_sales or x.capital_gain_distributions) else None,
        "schedule_l": schedule_l, "schedule_m1": schedule_m1, "schedule_m2": schedule_m2(x, k),
        "form_1125a": f1125a,
        "not_yet_computed": [],
    }


def _schedule_m1(x: Form1120SInputs, k: dict[str, Decimal], meals_nondeductible: Decimal,
                 f8825: dict[str, Any], warnings: list[str]) -> dict[str, Decimal]:
    """Schedule M-1 from book income. M1 supports one book-tax difference (depreciation) plus nondeductible meals;
    line 8 must equal Schedule K line 18."""
    books = x.books
    assert books is not None
    if books.other_book_tax_differences:
        raise OutOfScope("Book-tax differences other than depreciation and meals are not supported yet.")
    tax_dep = x.depreciation + k["11"] + sum((r["lines"]["14"] for r in f8825["properties"]), ZERO)
    book_dep = books.book_depreciation if books.book_depreciation is not None else tax_dep
    m = {"1": books.net_income_per_books, "2": ZERO,
         "3a": _pos(book_dep - tax_dep),          # expenses on books not on Schedule K
         "3b": meals_nondeductible,               # travel and entertainment: disallowed meals
         "5a": k["16a"],                          # tax-exempt interest
         "6a": _pos(tax_dep - book_dep)}          # deductions on Schedule K not charged against book income
    m["4"] = m["1"] + m["2"] + m["3a"] + m["3b"]
    m["7"] = m["5a"] + m["6a"]
    m["8"] = m["4"] - m["7"]
    if m["8"] != k["18"]:
        warnings.append(f"Schedule M-1 line 8 ({m['8']}) does not equal Schedule K line 18 ({k['18']}). Check net "
                        "income per books and book depreciation.")
    return m
