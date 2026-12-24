"""Foreign earned income (Form 2555) and the foreign tax credit limit (Form 1116)."""
from decimal import Decimal as D

from arcatax.personal import filing_guide, schedule_pdfs as sp
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.needed_forms import needed_forms
from arcatax.personal.schema import (ForeignEarnedIncome, ForeignTax, TaxpayerProfile, TaxReturnState, W2Document)


def _state(wages=180000, **kw):
    return TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"),
                          w2s=[W2Document(box1_wages=D(wages))], **kw)


def _abroad(**kw):
    base = dict(test="physical_presence", foreign_earned_income=D(180000), qualifying_days=365)
    return ForeignEarnedIncome(**(base | kw))


def test_exclusion_lowers_income_and_taxes_the_rest_at_the_higher_rates():
    state = _state(foreign_earned_income=[_abroad()])
    r = compute_return(state)
    assert r["line_8"] == -132900 and r["line_11"] == 47100
    plain = compute_return(_state(wages=47100))
    assert r["line_16"] > plain["line_16"] * D("1.5")
    sheet = {x.form: x for x in sp.schedules(state, r)[0]}["schedule_1"]
    assert not sheet.skip, sheet.skip
    assert sheet.lines["8d"] == 132900
    assert needed_forms(state, r)["f2555"] == "Form 2555"
    assert filing_guide.build_guide(state, r, load_rules(2026))


def test_exclusion_is_prorated_and_housing_is_over_the_base():
    r = compute_return(_state(foreign_earned_income=[_abroad(qualifying_days=73, housing_expenses=D(10000))]))
    x = r["form_2555"][0]
    assert x["limit"] == 26580
    assert x["housing_exclusion"] == D(73 * 132900 * 30 // 100 // 365) - x["housing_base"]


def test_1116_limits_the_credit_and_carries_the_rest():
    state = _state(foreign_tax=ForeignTax(passive_income=D(2000), passive_tax_paid=D(900)))
    r = compute_return(state)
    row = r["form_1116"]["categories"][0]
    assert row["credit"] == row["limit"] < 900
    assert row["carryover_out"] == 900 - row["credit"]
    assert r["schedule_3_line_1"] == row["credit"]
