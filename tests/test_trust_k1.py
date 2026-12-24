"""Schedule K-1 (Form 1041) as a beneficiary."""
from decimal import Decimal as D

from arcatax.personal import filing_guide, schedule_pdfs as sp
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.needed_forms import needed_forms
from arcatax.personal.schema import ScheduleK1_1041, TaxpayerProfile, TaxReturnState, W2Document


def _state(**kw):
    k = ScheduleK1_1041(id="t", entity_nickname="family trust", **{a: D(v) for a, v in kw.items()})
    return TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), k1_1041=[k],
                          w2s=[W2Document(box1_wages=D(80000))])


def test_boxes_reach_their_lines():
    state = _state(box1_interest=2000, box2a_ordinary_dividends=1000, box2b_qualified_dividends=600,
                   box3_short_term_gain=500, box4a_long_term_gain=3000, box11c_short_term_loss_carryover=200,
                   box5_other_portfolio_income=400, box7_rental_real_estate_income=5000, box9_deductions=1000,
                   box11a_excess_deductions=700, box13a_estimated_tax=250)
    r = compute_return(state)
    assert (r["line_2b"], r["line_3a"], r["line_3b"], r["line_7"]) == (2000, 600, 1000, 3300)
    assert r["line_8"] == 4400
    assert r["line_10"] == 700
    assert r["line_26"] == 250
    sheets = {x.form: x for x in sp.schedules(state, r)[0]}
    for form in ("schedule_b", "schedule_d", "schedule_e", "schedule_1"):
        assert not sheets[form].skip, (form, sheets[form].skip)
    e = sheets["schedule_e"].lines
    assert (e["33d_A"], e["33f_A"], e["37"], e["41"]) == (4000, 400, 4400, 4400)
    assert sheets["schedule_1"].lines["24k"] == 700
    assert "f1040se" in needed_forms(state, r)
    assert filing_guide.build_guide(state, r, load_rules(2026))


def test_trust_passive_income_absorbs_a_rental_loss():
    from arcatax.personal.schema import RentalExpenses, ScheduleERental
    state = _state(box7_rental_real_estate_income=3000)
    state.schedule_e = [ScheduleERental(property_description="unit", rents_received=D(0),
                                        expenses=RentalExpenses(repairs=D(3000)))]
    r = compute_return(state)
    assert r["line_8"] == 0
