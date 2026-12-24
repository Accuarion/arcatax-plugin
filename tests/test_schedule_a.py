"""Schedule A, and the 2026 limit on itemized deductions for the 37% bracket."""
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import ItemizedDeductions, TaxpayerProfile, TaxReturnState, W2Document


def _state(wages, **itemized):
    return TaxReturnState(profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1985),
                          w2s=[W2Document(employer_name="Acme", box1_wages=wages)],
                          itemized=ItemizedDeductions(**itemized))


def _form(state):
    result = compute_return(state)
    found, _ = sp.schedules(state, result)
    return next((s for s in found if s.form == "schedule_a"), None), result


def test_lines_follow_the_engine():
    form, result = _form(_state(100000, medical_and_dental=10000, real_estate_taxes=8000, home_mortgage_interest=12000,
                                charity_cash=2000))
    got = form.lines
    assert not form.skip
    assert (got["3"], got["4"], got["5e"], got["8e"], got["11"], got["15"]) == (7500, 2500, 8000, 12000, 2000, 1500)
    assert got["18"] == result["line_12e"] == 24000


def test_itemized_deductions_are_cut_by_2_37ths_above_the_top_bracket():
    result = compute_return(_state(900000, home_mortgage_interest=37000, state_local_income_or_sales_tax=10000))
    assert (result["schedule_a"]["limitation"], result["line_12e"]) == (2541, 44459)
    assert "limitation" not in compute_return(_state(600000, home_mortgage_interest=37000))["schedule_a"]


def test_no_form_with_the_standard_deduction_and_other_items_are_left_out():
    assert _form(_state(50000, charity_cash=100))[0] is None
    assert "line 17" in _form(_state(50000, other_itemized=40000))[0].skip
