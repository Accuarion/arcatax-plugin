"""Form 1065 engine: page 1, Schedule B question 4, Schedules K, L, M-1 and M-2, the self-employment worksheet and every
partner's Schedule K-1. Pure and deterministic: no LLM, no I/O.

The owner-approved worksheets P1-P6 (``tests/scenarios/business/1065/WORKSHEETS.md``) are the reference results. Rules and
sources: ``rules/<year>/business/form_1065.yaml``. Whatever the worksheets do not cover is refused, not approximated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from . import asset_books
from .engine_1120s import (
    INVENTORY_UNANSWERED,
    NeedsAnswer,
    OutOfScope,
    _dollars,
    _pos,
    form_1125a,
    form_8825,
    schedule_d,
    split,
)
from .schema import (
    PARTNERSHIP_L_ASSET_LINES,
    PARTNERSHIP_L_CONTRA,
    PARTNERSHIP_L_LIABILITY_LINES,
    BusinessReturnState,
    DeductionCategory,
    Form1065Inputs,
    Partner,
    PartnerClass,
    PartnershipKind,
    PartnershipScheduleLColumn,
    share_fraction,
)

D = Decimal
ZERO = D(0)
_PRO = "Not supported, please use a tax professional: "

REFUSALS = {
    "no_agreement": _PRO + ("the partners' shares changed during the year and there is no dated, written agreement to use "
                            "the proration method, so the books must be closed on the day of the change (Treas. Reg. "
                            "1.706-4)."),
    "capital_sale": _PRO + ("the partners' shares changed in a year with a capital asset sale. The sale is an extraordinary "
                            "item that cannot be prorated (Treas. Reg. 1.706-4(e))."),
    "limited_works": _PRO + ("{who} is marked as a limited member and also works in the business. Whether that member owes "
                             "self-employment tax is unsettled."),
    "special": _PRO + "an item is shared differently from the profit percentages (a special allocation).",
    "property": _PRO + "property other than cash was put in or taken out (built-in gain and basis rules).",
    "754": _PRO + "a section 754 election or a section 743(b) or 734(b) basis adjustment.",
    "partner_type": _PRO + "{who} is not an individual US person who owns the interest personally.",
    "tiered": _PRO + "the partnership owns part of another partnership, trust or estate.",
    "other": _PRO + ("farm income, sale of business property (Form 4797), canceled debt, foreign items, or a publicly "
                     "traded partnership."),
    "benefits": _PRO + "health insurance, retirement contributions or other benefits paid for a partner.",
    "fiscal": _PRO + "a tax year other than the calendar year.",
    "m3": _PRO + "Schedule M-3 (generally total assets of $10 million or more, or total receipts of $35 million or more).",
    "rental_services": _PRO + ("a rental business that is a real estate dealer or provides services to tenants. Its rental "
                               "income can be subject to self-employment tax."),
    "rental_gp": _PRO + "guaranteed payments in a partnership whose only activity is rental real estate.",
}
_SCREENS = (("has_special_allocations", "special"), ("property_contributed_or_distributed", "property"),
            ("has_section_754_or_basis_adjustment", "754"), ("owns_partnership_interest", "tiered"),
            ("has_other_unsupported_items", "other"), ("paid_partner_benefits", "benefits"))


# ---------------------------------------------------------------------------
# Who owned what
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Interests:
    weights: dict[str, Fraction]                       # share of the year's items: share times days / days in the year
    begin: dict[str, tuple[Fraction, Fraction]]        # (profit and loss, capital), item J; first day held
    end: dict[str, tuple[Fraction, Fraction]]          # last day held
    joined: frozenset[str]                             # not a partner on January 1
    left: frozenset[str]                               # not a partner on December 31
    changed: bool


def interests(partners: list[Partner], tax_year: int) -> Interests:
    start, stop = date(tax_year, 1, 1), date(tax_year, 12, 31)
    days = (stop - start).days + 1
    daily = [[Fraction(0), Fraction(0), 0] for _ in range(days)]
    weights: dict[str, Fraction] = {}
    begin, end = {}, {}
    joined, left = set(), set()
    changed = False
    for p in partners:
        ps = sorted(p.periods, key=lambda q: q.start)
        w = Fraction(0)
        for q in ps:
            if q.start < start or q.end > stop:
                raise OutOfScope(f"The periods for '{p.nickname}' must fall within {tax_year}.")
            pl, cap = share_fraction(q.profit_and_loss_share), share_fraction(q.capital_share)
            for i in range((q.start - start).days, (q.end - start).days + 1):
                daily[i][0] += pl
                daily[i][1] += cap
                daily[i][2] += 1
            w += pl * ((q.end - q.start).days + 1)
        weights[p.id] = w / days
        shares = [(share_fraction(q.profit_and_loss_share), share_fraction(q.capital_share)) for q in ps]
        begin[p.id], end[p.id] = shares[0], shares[-1]
        if ps[0].start != start:
            joined.add(p.id)
        if ps[-1].end != stop:
            left.add(p.id)
        if any(b.start != a.end + timedelta(days=1) for a, b in zip(ps, ps[1:])):
            raise OutOfScope(f"'{p.nickname}' left and came back in the same year, which is not supported.")
        if len(set(shares)) > 1 or p.id in joined or p.id in left:
            changed = True
    for i, (pl, cap, n) in enumerate(daily):
        day = (start + timedelta(days=i)).isoformat()
        if pl != 1 or cap != 1:
            which = "profit and loss" if pl != 1 else "capital"
            total = float((pl if pl != 1 else cap) * 100)
            raise NeedsAnswer(f"The partners' {which} shares add up to {total:g}% on {day}; they must total 100% on every day "
                              "of the year. Please correct the shares or dates. (A change on July 1 starts the new shares on "
                              "July 2.)")
        if n < 2:
            raise OutOfScope(_PRO + f"on {day} there was only one partner, so it was not a partnership that day.")
    return Interests(weights, begin, end, frozenset(joined), frozenset(left), changed)


# ---------------------------------------------------------------------------
# Questions and refusals
# ---------------------------------------------------------------------------
def _limited(p: Partner) -> bool:
    return p.partner_class == PartnerClass.LIMITED_OR_OTHER_MEMBER


def refusal(s: BusinessReturnState) -> str | None:
    """The first unsupported answer given so far, if any."""
    x = s.inputs_1065 or Form1065Inputs()
    if not s.profile.calendar_year:
        return REFUSALS["fiscal"]
    if s.profile.files_schedule_m3 or (s.profile.total_assets_end_of_year or ZERO) >= 10_000_000:
        return REFUSALS["m3"]
    for field, key in _SCREENS:
        if getattr(x, field):
            return REFUSALS[key]
    if x.rental_properties and x.rental_dealer_or_services:
        return REFUSALS["rental_services"]
    for p in s.partners:
        who = f"'{p.nickname}'"
        if p.is_individual_us_person is False:
            return REFUSALS["partner_type"].format(who=who)
        # A limited partner in a state-law limited partnership may be paid for services (worksheet P3).
        if (_limited(p) and x.partnership_kind in (PartnershipKind.LLC, PartnershipKind.LLP)
                and (p.works_in_business or p.guaranteed_payments_services)):
            return REFUSALS["limited_works"].format(who=who)
    return None


def open_questions(s: BusinessReturnState) -> list[str]:
    """Everything the user must still answer before the return can be computed."""
    x = s.inputs_1065 or Form1065Inputs()
    f = Form1065Inputs.model_fields
    qs: list[str] = []
    if x.partnership_kind is None:
        qs.append("Is it a general partnership, a limited partnership, an LLC or an LLP?")
    qs += [str(f[name].description) for name, _ in _SCREENS if getattr(x, name) is None]
    if x.rental_properties and x.rental_dealer_or_services is None:
        qs.append("Is the partnership a real estate dealer, or does it provide services to tenants beyond the usual ones such "
                  "as heat, light and cleaning of common areas?")
    if len(s.partners) < 2:
        qs.append("Who are the partners? Add each one under a nickname, with shares and dates. There must be at least two.")
    for p in s.partners:
        who = f"'{p.nickname}'"
        if not p.periods:
            qs.append(f"What share of profit and loss, and of capital, did {who} have, and from when to when?")
        if p.is_individual_us_person is None:
            qs.append(f"Is {who} an individual US citizen or resident who owns the interest personally?")
        if p.partner_class is None:
            qs.append(f"Is {who} a general partner or LLC member-manager, or a limited partner or other LLC member?")
        if p.works_in_business is None:
            qs.append(f"Does {who} work in the business?")
        if p.materially_participates is None and (x.partnership_kind == PartnershipKind.LLC or not _limited(p)):
            qs.append(f"Did {who} materially participate in the business this year? (For a rental: actively participate.)")
        if p.capital_transferred < 0 and p.interest_decrease_was_sale is None:
            qs.append(f"Was the interest {who} passed to another partner a taxable sale?")
    return qs


def _checked(s: BusinessReturnState, x: Form1065Inputs) -> Interests:
    if why := refusal(s):
        raise OutOfScope(why)
    if qs := open_questions(s):
        raise NeedsAnswer(qs[0])
    if x.partnership_kind == PartnershipKind.GENERAL_PARTNERSHIP and any(_limited(p) for p in s.partners):
        raise NeedsAnswer("A general partnership has no limited partners. Is it a limited partnership or an LLC instead?")
    own = interests(s.partners, s.tax_year)
    if own.changed:
        if x.capital_sales or x.capital_gain_distributions:
            raise OutOfScope(REFUSALS["capital_sale"])
        if x.partners_agreed_to_proration is None:
            raise NeedsAnswer(str(Form1065Inputs.model_fields["partners_agreed_to_proration"].description))
        if not x.partners_agreed_to_proration:
            raise OutOfScope(REFUSALS["no_agreement"])
    if sum((p.capital_transferred for p in s.partners), ZERO):
        raise NeedsAnswer("Capital that moved between partners must net to zero: the buyer's amount is positive and the "
                          "seller's the same amount negative.")
    for p in s.partners:
        if p.id in own.joined and p.beginning_capital:
            raise NeedsAnswer(f"'{p.nickname}' joined during the year, so the beginning capital account is zero. Capital taken "
                              "over from another partner goes in capital_transferred.")
    gp = any(p.guaranteed_payments_services or p.guaranteed_payments_capital for p in s.partners)
    if gp and x.rental_properties and not (x.gross_receipts or x.other_income):
        raise OutOfScope(REFUSALS["rental_gp"])
    return own


# ---------------------------------------------------------------------------
# Return
# ---------------------------------------------------------------------------
def schedule_l_totals(col: PartnershipScheduleLColumn) -> dict[str, Decimal]:
    v = {n: col.lines.get(n, ZERO) for n in (*PARTNERSHIP_L_ASSET_LINES, *PARTNERSHIP_L_LIABILITY_LINES)}
    t14 = sum((-v[n] if n in PARTNERSHIP_L_CONTRA else v[n] for n in PARTNERSHIP_L_ASSET_LINES), ZERO)
    return {**v, "14": t14, "22": sum((v[n] for n in PARTNERSHIP_L_LIABILITY_LINES), ZERO)}


def _page1(x: Form1065Inputs, guaranteed: Decimal, cogs: Decimal, meals_frac: Decimal) -> tuple[dict, list, Decimal]:
    meals = sum((d.amount for d in x.other_deductions if d.category == DeductionCategory.MEALS), ZERO)
    meals_ok = _dollars(meals * meals_frac)
    general = sum((d.amount for d in x.other_deductions if d.category == DeductionCategory.GENERAL), ZERO)
    statement = [{"description": d.description, "entered": d.amount, "deducted": d.amount}
                 for d in x.other_deductions if d.category == DeductionCategory.GENERAL]
    if meals:
        statement.append({"description": "business meals", "entered": meals, "deducted": meals_ok})
    ln = {"1a": x.gross_receipts, "1b": x.returns_and_allowances}
    ln["1c"] = ln["1a"] - ln["1b"]
    ln["2"] = cogs
    ln["3"] = ln["1c"] - ln["2"]
    ln["4"] = ln["5"] = ln["6"] = ZERO                                     # refused if present
    ln["7"] = x.other_income
    ln["8"] = ln["3"] + ln["4"] + ln["5"] + ln["6"] + ln["7"]
    ln.update({"9": x.salaries_and_wages, "10": guaranteed, "11": x.repairs_and_maintenance, "12": x.bad_debts,
               "13": x.rent, "14": x.taxes_and_licenses, "15": x.interest_expense, "16a": x.depreciation, "16b": ZERO,
               "16c": x.depreciation, "17": x.depletion, "18": x.retirement_plans, "19": x.employee_benefit_programs,
               "20": ZERO, "21": general + meals_ok})
    ln["22"] = sum((ln[n] for n in ("9", "10", "11", "12", "13", "14", "15", "16c", "17", "18", "19", "20", "21")), ZERO)
    ln["23"] = ln["8"] - ln["22"]
    ln.update({n: ZERO for n in ("24", "25", "26", "27", "28", "29", "30", "31", "32a")})
    return ln, statement, meals - meals_ok


_INCOME = ("1", "2", "3c", "4c", "5", "6a", "7", "8", "9a", "10", "11")
_DEDUCTIONS = ("12", "13a", "13b", "13c", "13d", "13e", "21")
_SPLIT = ("1", "2", "3c", "5", "6a", "6b", "7", "8", "9a", "10", "11", "12", "13a", "18a", "18b", "18c", "20a")


def _net(v: dict[str, Decimal]) -> Decimal:
    return sum((v.get(n, ZERO) for n in _INCOME), ZERO) - sum((v.get(n, ZERO) for n in _DEDUCTIONS), ZERO)


def _pct(f: Fraction, decimals: int) -> str:
    q = (D(f.numerator) * 100 / D(f.denominator)).quantize(D(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return f"{q:.{decimals}f}"


def compute_1065(s: BusinessReturnState, rules: dict[str, Any]) -> dict[str, Any]:
    s, asset_detail, asset_warnings = asset_books.apply(s)
    x = s.inputs_1065 or Form1065Inputs()
    own = _checked(s, x)
    c = rules["computation"]
    decimals = int(c["item_j_decimals"])
    partners = s.partners
    warnings: list[str] = list(asset_warnings)
    f1125a = form_1125a(x, s.profile.accounting_method)                     # same form and fields as Form 1120-S
    if x.sells_products_or_holds_inventory is None:
        warnings.append(INVENTORY_UNANSWERED)
    gp_s = sum((p.guaranteed_payments_services for p in partners), ZERO)
    gp_c = sum((p.guaranteed_payments_capital for p in partners), ZERO)
    page1, statement, meals_no = _page1(x, gp_s + gp_c, f1125a["lines"]["8"] if f1125a else ZERO,
                                        D(str(c["meals_deductible_fraction"])))
    f8825 = form_8825(x.rental_properties)
    sch_d = schedule_d(x.capital_sales, x.capital_gain_distributions)
    sch_d["14"] = sch_d.pop("13")                                           # capital gain distributions: line 14 on this form
    sch_d.pop("part_iii_23")

    expensed = asset_books.section_179(x, asset_detail, page1["23"] + gp_s + gp_c, s.tax_year, warnings)

    # ---- Schedule K ----------------------------------------------------------
    k = {n: ZERO for n in ("3a", "3b", "3c", "9b", "9c", "10", "11", "12", "13b", "13c", "13d", "13e", "18a", "18b", "19b",
                           "20b", "21")}
    k.update({"1": page1["23"], "2": f8825["23"], "4a": gp_s, "4b": gp_c, "4c": gp_s + gp_c, "5": x.interest_income,
              "6a": x.ordinary_dividends, "6b": x.qualified_dividends, "7": x.royalties, "8": sch_d["7"],
              "9a": sch_d["15"], "13a": x.cash_contributions_to_charity, "18c": meals_no,
              "19a": sum((p.cash_distributions for p in partners), ZERO), "12": expensed})
    k["20a"] = k["5"] + k["6a"] + k["7"] + k["11"]
    labor_w2 = f1125a["lines"]["3"] if (f1125a and f1125a["labor_is_w2_wages"]) else ZERO
    rental_qbi = sum((row["lines"]["19"] for row, r in zip(f8825["properties"], x.rental_properties)
                      if r.qbi_trade_or_business), ZERO)
    z = {"qbi": k["1"] + rental_qbi, "qbi_from_rentals": rental_qbi,
         "w2_wages": x.w2_wages_for_199a if x.w2_wages_for_199a is not None else x.salaries_and_wages + labor_w2,
         "ubia": x.ubia_for_199a}

    # ---- Each partner ----------------------------------------------------------
    alloc = {n: split(k[n], own.weights) for n in _SPLIT}
    alloc_z = {n: split(v, own.weights) for n, v in z.items()}
    box: dict[str, dict[str, Decimal]] = {}
    for p in partners:
        b = {n: alloc[n][p.id] for n in alloc}
        b["4a"], b["4b"] = p.guaranteed_payments_services, p.guaranteed_payments_capital
        b["4c"] = b["4a"] + b["4b"]
        b["14a"] = b["4a"] if _limited(p) else b["1"] + b["4c"]
        b["19a"] = p.cash_distributions
        box[p.id] = b
    # Worksheet for Figuring Net Earnings (Loss) From Self-Employment. Line 1b is zero: rentals that would count are refused.
    w = {"1a": k["1"], "1b": ZERO, "1c": k["3c"], "1d": ZERO, "2": ZERO}
    w["1e"] = w["1a"] + w["1b"] + w["1c"] + w["1d"]
    w["3a"] = w["1e"] - w["2"]
    w["3b"] = sum((box[p.id]["1"] for p in partners if _limited(p)), ZERO)
    w["3c"] = w["3a"] - w["3b"]
    w["4a"] = k["4c"]
    w["4b"] = sum((p.guaranteed_payments_capital for p in partners if _limited(p)), ZERO)
    w["4c"] = w["4a"] - w["4b"]
    w["5"] = w["3c"] + w["4c"]
    k["14a"] = w["5"]

    # ---- Analysis of Net Income (Loss) per Return ---------------------------------
    analysis: dict[str, Any] = {"1": _net(k), "2a": {"active": ZERO, "passive": ZERO}, "2b": {"active": ZERO, "passive": ZERO}}
    llc = x.partnership_kind == PartnershipKind.LLC
    for p in partners:
        line = "2b" if llc or _limited(p) else "2a"
        active = bool(p.materially_participates) and (llc or not _limited(p))
        analysis[line]["active" if active else "passive"] += _net(box[p.id])
    if llc:
        analysis["note"] = ("LLC members go on line 2b. Active or passive follows each member's own answer; the instructions do "
                            "not settle it for LLC members, so confirm with a preparer.")

    # ---- Schedule B ------------------------------------------------------------------
    receipts = (page1["1a"] + sum((_pos(page1[n]) for n in ("4", "5", "6", "7")), ZERO) + k["3a"] + k["5"] + k["6a"] + k["7"]
                + sum((_pos(k[n]) for n in ("8", "9a", "10", "11")), ZERO)
                + f8825["20a"] + _pos(f8825["21"]) + _pos(f8825["22a"]))
    if receipts >= 35_000_000:
        raise OutOfScope(REFUSALS["m3"])
    assets = s.profile.total_assets_end_of_year
    q4: bool | None = None
    if receipts >= c["q4_receipts_limit"] or (assets is not None and assets >= c["q4_assets_limit"]):
        q4 = False
    elif assets is None:
        warnings.append("Total assets at the end of the year are needed to answer Schedule B question 4 (whether Schedules L, "
                        "M-1 and M-2 are required).")
    elif x.k1s_on_time is None:
        warnings.append("Will every Schedule K-1 be filed with the return and given to the partners by the due date, including "
                        "extensions? Schedule B question 4 depends on it.")
    else:
        q4 = x.k1s_on_time
    half = Fraction(str(c["schedule_b1_share"]))
    b1 = [{"nickname": p.nickname, "maximum_percentage": _pct(max(own.end[p.id]), decimals)}
          for p in partners if p.id not in own.left and max(own.end[p.id]) >= half]

    # ---- Item L and Schedule M-2 ---------------------------------------------------------
    capital: dict[str, dict[str, Decimal]] | None = None
    missing = [p.nickname for p in partners if p.beginning_capital is None and p.id not in own.joined]
    if q4 is not True and not missing:
        capital = {}
        for p in partners:
            b = box[p.id]
            r = {"beginning": p.beginning_capital or ZERO, "contributed": p.cash_contributed,
                 "net_income": _net(b) - b["4c"] + b["18a"] + b["18b"] - b["18c"], "other": p.capital_transferred,
                 "distributions": p.cash_distributions}
            r["ending"] = r["beginning"] + r["contributed"] + r["net_income"] + r["other"] - r["distributions"]
            capital[p.id] = r
            if p.id in own.left and r["ending"]:
                warnings.append(f"'{p.nickname}' left during the year but still shows a capital account of {r['ending']}. Check "
                                "the distributions or the capital passed to another partner.")
            elif r["ending"] <= 0 and p.id not in own.left and own.end[p.id][1]:
                warnings.append(f"'{p.nickname}' ends the year with a zero or negative capital account, but has a capital share. "
                                "Item J shows a capital share of zero in that case: check the shares with a preparer.")
    elif q4 is False:
        warnings.append("Schedule B question 4 is No, so each partner's capital account is required. What was last year's "
                        "ending tax-basis capital for: " + ", ".join(missing) + "?")
    m2 = None
    if capital is not None:
        def tot(n: str) -> Decimal:
            return sum((r[n] for r in capital.values()), ZERO)
        m2 = {"1": tot("beginning"), "2a": tot("contributed"), "2b": ZERO, "3": analysis["1"], "4": k["18a"] + k["18b"],
              "6a": k["19a"], "6b": ZERO, "7": k["4c"] + k["18c"]}
        m2["5"] = m2["1"] + m2["2a"] + m2["2b"] + m2["3"] + m2["4"]
        m2["8"] = m2["6a"] + m2["6b"] + m2["7"]
        m2["9"] = m2["5"] - m2["8"]

    # ---- Schedules L and M-1 ----------------------------------------------------------------
    sch_l = m1 = None
    if q4 is False:
        if x.schedule_l_beginning is None or x.schedule_l_end is None or x.books is None:
            warnings.append("Schedule B question 4 is No, so Schedules L and M-1 are required. Enter the balance sheet at the "
                            "start and end of the year, with loans split into debt due within one year (line 16), nonrecourse "
                            "loans (line 18), loans from partners (19a) and other long-term debt (19b), and the net income per "
                            "books.")
        else:
            sch_l = {"beginning": schedule_l_totals(x.schedule_l_beginning), "end": schedule_l_totals(x.schedule_l_end)}
            for when, col in sch_l.items():
                if col["14"] != col["22"]:
                    warnings.append(f"Schedule L does not balance at the {when} of the year: total assets {col['14']}, "
                                    f"liabilities and capital {col['22']}.")
            if assets is not None and sch_l["end"]["14"] != assets:
                warnings.append(f"Total assets on Schedule L ({sch_l['end']['14']}) differ from page 1 item F ({assets}).")
            m1 = _schedule_m1(x, k, analysis["1"], f8825, warnings)
    _check_liabilities(partners, sch_l, warnings)

    # ---- Schedules K-1 ------------------------------------------------------------------------
    k1s = []
    for p in partners:
        b, (bp, bc), (ep, ec) = box[p.id], own.begin[p.id], own.end[p.id]
        reason = None
        if ep < bp or ec < bc or p.id in own.left:
            # [I2025] item J: an interest issued for a contribution (section 721(a)) counts as an "Exchange".
            reason = "sale" if p.interest_decrease_was_sale else "exchange"
        k1s.append({
            "partner_id": p.id, "nickname": p.nickname,
            "item_g": p.partner_class.value if p.partner_class else None,
            "item_i1": "Individual", "final_k1": p.id in own.left,
            "item_j": {"beginning": {"profit": _pct(bp, decimals), "loss": _pct(bp, decimals), "capital": _pct(bc, decimals)},
                       "ending": {"profit": _pct(ep, decimals), "loss": _pct(ep, decimals), "capital": _pct(ec, decimals)},
                       "decrease_due_to": reason},
            "item_k1": {"beginning": p.liabilities_beginning.model_dump() if p.liabilities_beginning else None,
                        "ending": p.liabilities_end.model_dump() if p.liabilities_end else None},
            "item_l": capital[p.id] if capital is not None else None,
            "boxes": {**{n: b[n] for n in ("1", "2", "4a", "4b", "4c", "5", "6a", "6b", "7", "8", "9a", "12")},
                      "3": b["3c"],
                      "13A": b["13a"], "14A": b["14a"], "18C": b["18c"], "19A": b["19a"], "20A": b["20a"],
                      "20Z": {**{n: alloc_z[n][p.id] for n in z}, "sstb": x.is_sstb}},
        })
        if _limited(p) and (p.works_in_business or p.guaranteed_payments_services):
            warnings.append(f"'{p.nickname}' is a limited partner who works for the partnership. Whether such a partner owes "
                            "self-employment tax on the profit share is disputed: confirm with a tax professional.")
    if own.changed and getattr(s.profile.accounting_method, "value", None) != "accrual":
        warnings.append("Shares changed during the year. On the cash method, interest, taxes, rent and pay for services must be "
                        "counted on the days they relate to, not the day paid (IRC 706(d)(2)). If any were paid early or late "
                        "across the change, or a large one-time item happened, see a professional.")

    return {
        "form": "1065", "tax_year": s.tax_year, "page1_lines_2_3_final": x.sells_products_or_holds_inventory is not None,
        "page1": page1, "line21_statement": statement,
        "schedule_b": {"q1": x.partnership_kind.value if x.partnership_kind else None, "q2a": False, "q2b": bool(b1),
                       "q2b_note": "Ownership through another entity can also make this Yes: see the instructions.",
                       "q4_total_receipts": receipts, "q4_total_assets": assets, "q4_answer_yes": q4},
        "schedule_b1": b1,
        "schedule_k": k, "schedule_k_20c_199a": {**z, "sstb": x.is_sstb}, "self_employment_worksheet": w,
        "analysis": analysis, "item_i_number_of_k1s": len(partners), "k1s": k1s,
        "form_1125a": f1125a, "form_8825": f8825 if x.rental_properties else None,
        "depreciation": asset_books.for_form_4562(x, asset_detail, page1["23"] + gp_s + gp_c, expensed),
        "schedule_d": sch_d if (x.capital_sales or x.capital_gain_distributions) else None,
        "schedule_l": sch_l, "schedule_m1": m1, "schedule_m2": m2,
        "warnings": warnings, "not_yet_computed": [],
    }


def _schedule_m1(x: Form1065Inputs, k: dict[str, Decimal], analysis: Decimal, f8825: dict[str, Any],
                 warnings: list[str]) -> dict[str, Decimal]:
    books = x.books
    assert books is not None
    if books.other_book_tax_differences:
        raise OutOfScope(_PRO + "differences between book and tax income other than depreciation and meals.")
    tax_dep = x.depreciation + k["12"] + sum((r["lines"]["14"] for r in f8825["properties"]), ZERO)
    book_dep = books.book_depreciation if books.book_depreciation is not None else tax_dep
    m = {"1": books.net_income_per_books, "2": ZERO, "3": k["4c"], "4a": _pos(book_dep - tax_dep), "4b": k["18c"],
         "6a": k["18a"], "7a": _pos(tax_dep - book_dep)}
    m["5"] = m["1"] + m["2"] + m["3"] + m["4a"] + m["4b"]
    m["8"] = m["6a"] + m["7a"]
    m["9"] = m["5"] - m["8"]
    if m["9"] != analysis:
        warnings.append(f"Schedule M-1 line 9 ({m['9']}) does not equal the Analysis of Net Income, line 1 ({analysis}). Check "
                        "net income per books (after guaranteed payments and meals in full) and book depreciation.")
    return m


def _check_liabilities(partners: list[Partner], sch_l: dict[str, Any] | None, warnings: list[str]) -> None:
    if any(p.liabilities_end is None for p in partners):
        warnings.append("Schedule K-1 item K1 needs each partner's share of the partnership's debts at the start and end of the "
                        "year (nonrecourse, qualified nonrecourse and recourse). Who bears the risk of each debt decides it.")
        return
    if sch_l:
        total = sum((p.liabilities_end.nonrecourse + p.liabilities_end.qualified_nonrecourse + p.liabilities_end.recourse
                     for p in partners if p.liabilities_end), ZERO)
        books = sum((sch_l["end"][n] for n in ("15", "16", "17", "18", "19a", "19b", "20")), ZERO)
        if total != books:
            warnings.append(f"The partners' shares of debts add up to {total}, but Schedule L shows {books}. Correct them, or "
                            "attach a reconciliation.")
