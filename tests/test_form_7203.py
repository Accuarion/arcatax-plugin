"""Form 7203: S corporation stock basis."""
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import ScheduleK1_1120S, TaxpayerProfile, TaxReturnState


def _state(**k1):
    return TaxReturnState(profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1985),
                          k1_1120s=[ScheduleK1_1120S(entity_nickname="S co", **k1)])


def test_loss_is_limited_to_basis_after_distributions_and_nondeductibles():
    state = _state(box1_ordinary_business_income=-30000, box4_interest=500, box16c_nondeductible=1000,
                   box16d_distributions=2000, stock_basis_start_of_year=10000, stock_contributions=5000)
    result = compute_return(state)
    form = next(x for x in sp.schedules(state, result)[0] if x.form == "form_7203")
    got = form.lines
    assert not form.skip
    assert (got["5"], got["7"], got["10"], got["11"], got["35e"]) == (15500, 13500, 12500, 12500, 17500)
    assert result["schedule_e"]["nonpassive_total"] == -12500


def test_loss_without_basis_asks_for_it():
    result = compute_return(_state(box1_ordinary_business_income=-5000))
    assert not result["form_7203"]
    assert any("Form 7203" in w for w in result["warnings"])


def test_income_only_needs_no_form():
    assert not compute_return(_state(box1_ordinary_business_income=5000, stock_basis_start_of_year=100))["form_7203"]


def test_rental_loss_is_left_to_the_filer():
    state = _state(box2_net_rental_real_estate=-1000, stock_basis_start_of_year=5000)
    found, _ = sp.schedules(state, compute_return(state))
    assert "rental or capital loss" in next(x for x in found if x.form == "form_7203").skip
