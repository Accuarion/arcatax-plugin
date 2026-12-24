"""The 2026 Form 1040 moved lines: 12f non-itemizer charity, 13a Schedule 1-A, 13b QBI, 24a/24b/24c total tax.
Field descriptions below are copied from the IRS form (f1040.pdf, 2026). Synthetic data only."""

from decimal import Decimal as D

from arcatax.engine import compute_return, render_audit_markdown
from arcatax.filing_guide import build_guide
from arcatax.pdf_filler import load_field_map, resolve_fields
from arcatax.personal.engine import load_rules
from arcatax.schema import FilingStatus, ItemizedDeductions, ScheduleCBusiness, TaxReturnState

FORM_2026 = {
    "f2_02": "12e. Standard deduction or itemized deductions (from Schedule A). Standard deduction for— Single or "
             "Married filing separately, $16,100.",
    "f2_03": "12f. Charitable contribution deduction for non-itemizers (see instructions).",
    "f2_04": "13a. Additional deductions from Schedule 1-A, line 44.",
    "f2_05": "13b. Qualified business income deduction from Form 8995 or Form 8995-A.",
    "f2_06": "14. Add lines 12e, 12f, 13a, and 13b.",
    "f2_16": "23. Additional taxes, including self-employment tax, from Schedule 2, line 21.",
    "f2_17": "24a. Add lines 22 and 23. This is your total tax.",
    "f2_18": "24b. Enter amount from Form 1062, line 15.",
    "f2_19": "24c. Add lines 24a and 24b.",
    "f2_35": "Refund. 34. If line 33 is more than line 24c, subtract line 24c from line 33. This is the amount you overpaid.",
    "f2_40": "Amount You Owe. 37. Subtract line 33 from line 24c. This is the amount you owe.",
}


def _senior_with_business_and_charity():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.profile.taxpayer_birth_year = 1955
    s.schedule_c.append(ScheduleCBusiness(id="sc", name="design work", gross_receipts=D(60000)))
    s.itemized = ItemizedDeductions(charity_cash=D(400))
    return s, compute_return(s)


def test_each_deduction_is_on_its_own_2026_line():
    _, r = _senior_with_business_and_charity()
    assert r["deduction_method"] == "standard"
    assert r["line_12f"] == 400                  # cash gifts, under the 1,000 limit for a single filer
    assert r["line_13a"] == 6000                 # senior deduction, income under the phase-out
    assert r["line_13b"] == r["form_8995"]["sum_of_components"].min(r["form_8995"]["income_limit"]) > 0
    assert r["line_14"] == r["line_12e"] + 400 + 6000 + r["line_13b"]
    assert r["line_24a"] == r["line_24c"] == r["line_22"] + r["line_23"] == r["line_37"]


def test_field_map_puts_each_amount_in_the_right_2026_box():
    _, r = _senior_with_business_and_charity()
    keys = {k for k in r if k.startswith("line_")}
    m, _ = resolve_fields({k: {} for k in FORM_2026}, load_field_map(), keys, FORM_2026)
    assert m == {"line_12e": ["f2_02"], "line_12f": ["f2_03"], "line_13a": ["f2_04"], "line_13b": ["f2_05"],
                 "line_14": ["f2_06"], "line_23": ["f2_16"], "line_24a": ["f2_17"], "line_24c": ["f2_19"],
                 "line_34": ["f2_35"], "line_37": ["f2_40"]}                 # 24b is never filled


def test_labels_shown_to_the_user_match_the_2026_form():
    s, r = _senior_with_business_and_charity()
    md = render_audit_markdown(r)
    for row in ("| 12e | Standard", "| 12f | Charitable", "| 13a | Additional deductions", "| 13b | QBI", "| 24a | TOTAL TAX"):
        assert row in md
    g = build_guide(s, r, load_rules(2026))
    checks = {c["line"]: (c["description"], c["expected"]) for c in g["check_figures"] if c["form"] == "Form 1040"}
    assert checks["12f"][1] == 400 and checks["13a"][1] == 6000 and "24" not in checks
    assert checks["13b"] == ("QBI deduction", int(r["line_13b"]))
    sched = next(x for x in g["sections"] if x["form"].startswith("Schedule 1-A"))
    assert sched["entries"][0]["enter"] == 6000 and "13a" in sched["entries"][0]["where"]
