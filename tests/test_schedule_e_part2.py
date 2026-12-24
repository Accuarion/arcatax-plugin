"""Schedule E Part II and line 41 for partnership and S corporation K-1s."""
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (ScheduleERental, ScheduleK1_1065, ScheduleK1_1120S, TaxpayerProfile,
                                     TaxReturnState, W2Document)


def _state(k1_1120s=(), k1_1065=(), rentals=(), wages=60000):
    return TaxReturnState(
        profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1985, dependents_confirmed=True),
        w2s=[W2Document(employer_name="Acme", box1_wages=wages)], k1_1120s=list(k1_1120s), k1_1065=list(k1_1065),
        schedule_e=list(rentals))


def _schedule_e(state):
    result = compute_return(state)
    found, _ = sp.schedules(state, result)
    return next(s for s in found if s.form == "schedule_e"), result


def test_k1_income_fills_part_ii_and_the_rental_part_i():
    form, _ = _schedule_e(_state(
        k1_1120s=[ScheduleK1_1120S(entity_nickname="S co", box1_ordinary_business_income=40000)],
        k1_1065=[ScheduleK1_1065(entity_nickname="LLC", box1_ordinary_business_income=-3000,
                                 box4a_guaranteed_services=10000)],
        rentals=[ScheduleERental(property_description="Oak St", rents_received=20000, expenses={"repairs": 5000})]))
    got = form.lines
    assert not form.skip
    assert (got["3_A"], got["26"]) == (20000, 15000)
    assert (got["28_name_A"], got["28_type_A"], got["28k_A"]) == ("S co", "S", 40000)
    assert (got["28_type_B"], got["28k_B"]) == ("P", 7000)
    assert (got["30"], got["32"], got["41"]) == (47000, 47000, 62000)


def test_passive_loss_shows_only_what_the_limit_allows():
    form, result = _schedule_e(_state(k1_1065=[
        ScheduleK1_1065(entity_nickname="winner", box1_ordinary_business_income=1000, material_participation=False,
                        limited_partner=True),
        ScheduleK1_1065(entity_nickname="loser", box1_ordinary_business_income=-4000, material_participation=False,
                        limited_partner=True)]))
    assert (form.lines["28h_A"], form.lines["28g_B"], form.lines.get("32", 0)) == (1000, 1000, 0)
    assert result["schedule_e"]["passive_suspended"] == 3000 and not form.skip


def test_more_activities_than_rows_is_left_to_the_filer():
    form, _ = _schedule_e(_state(k1_1120s=[
        ScheduleK1_1120S(entity_nickname=f"co {n}", box1_ordinary_business_income=100) for n in range(5)]))
    assert "more K-1 activities" in form.skip
