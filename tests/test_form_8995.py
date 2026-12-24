"""Forms 8995 and 8995-A, built from the engine's qualified business income figures."""
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import ScheduleCBusiness, TaxpayerProfile, TaxReturnState, W2Document


def _form(gross, wages, **business):
    state = TaxReturnState(
        profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1985),
        w2s=[W2Document(employer_name="Acme", box1_wages=wages)],
        schedule_c=[ScheduleCBusiness(name="side gig", gross_receipts=gross, **business)])
    result = compute_return(state)
    found, _ = sp.schedules(state, result)
    return next(s for s in found if s.form.startswith("form_8995")), result


def test_simplified_form_below_the_threshold():
    form, result = _form(60000, 50000)
    got = form.lines
    assert form.form == "form_8995" and not form.skip
    assert got["1i_a"] == "side gig" and got["17"] == result["line_13b"]
    assert got["5"] == got["10"] == got["15"]


def test_long_form_above_the_threshold_phases_in_the_wage_limit():
    form, result = _form(150000, 100000, qbi_w2_wages=20000, qbi_ubia=100000)
    got = form.lines
    assert form.form == "form_8995a" and not form.skip
    assert (got["5_A"], got["9_A"], got["10_A"]) == (10000, 7500, 10000)
    assert got["13_A"] == got["26_A"] == got["3_A"] - got["25_A"]
    assert got["41"] == result["line_13b"] and got["24"].count(".") == 1


def test_service_business_in_the_phase_in_is_left_to_the_filer():
    form, _ = _form(150000, 100000, is_sstb=True)
    assert "specified service" in form.skip
