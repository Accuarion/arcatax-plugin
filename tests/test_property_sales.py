"""Selling a building, land improvement or rental (Form 4797, sections 1231, 1245 and 1250)."""
from datetime import date
from decimal import Decimal as D

from arcatax.core.depreciation import DepreciableAsset, compute
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (RentalExpenses, ScheduleERental, TaxpayerProfile, TaxReturnState, W2Document)


def _house(**kw):
    base = dict(description="rental house", category="residential_building", cost=D(200000), land_cost=D(50000),
                placed_in_service=date(2018, 3, 1), prior_depreciation=D(55000), sold_on=date(2026, 6, 15),
                sales_price=D(400000))
    return DepreciableAsset(**(base | kw))


def test_building_gain_is_1231_with_unrecaptured_1250():
    row = compute([_house()], 2026)[0][0]
    assert row["ordinary_gain"] == 0
    taken = D(55000) + row["total"]
    assert row["gain_1231"] == D(400000) - (D(200000) - taken) - D(50000)
    assert row["unrecaptured_1250"] == taken


def test_land_improvement_recaptures_only_the_excess_over_straight_line():
    a = DepreciableAsset(description="fence", category="land_improvement", cost=D(15000), prior_depreciation=D(15000),
                         prior_179_and_bonus=D(15000), placed_in_service=date(2024, 5, 1), sold_on=date(2026, 7, 1),
                         sales_price=D(15000))
    row = compute([a], 2026)[0][0]
    assert (row["ordinary_gain"], row["gain_1231"], row["unrecaptured_1250"]) == (13000, 2000, 2000)


def test_selling_a_rental_outright_releases_suspended_losses():
    p = ScheduleERental(id="h", property_description="rental house", rents_received=D(6000), assets=[_house()],
                        prior_unallowed_passive_loss=D(20000), expenses=RentalExpenses(repairs=D(9000)))
    state = TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), schedule_e=[p],
                           w2s=[W2Document(box1_wages=D(300000))])
    r = compute_return(state)
    gain = r["form_4797"]["long_term_capital_gain"]
    assert gain > 200000 and r["line_7"] == gain
    assert r["schedule_e"]["rentals"][0]["allowed"] == r["schedule_e"]["rentals"][0]["net"] - 20000
    assert r["schedule_d"]["line_19_unrecaptured_1250_gain"] > 55000
    assert r["form_8960"]["net_investment_income"] >= gain


def test_form_4797_ties_to_the_return():
    from arcatax.personal import schedule_pdfs as sp
    van = DepreciableAsset(description="work van", category="truck_van", cost=D(40000), prior_depreciation=D(40000),
                           placed_in_service=date(2023, 3, 1), sold_on=date(2026, 7, 1), sales_price=D(15000))
    p = ScheduleERental(id="h", property_description="rental house", rents_received=D(6000), assets=[_house()])
    from arcatax.personal.schema import ScheduleCBusiness
    state = TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), schedule_e=[p],
                           schedule_c=[ScheduleCBusiness(name="delivery", gross_receipts=D(90000), assets=[van])])
    r = compute_return(state)
    sheet = {x.form: x for x in sp.schedules(state, r)[0]}["form_4797"]
    assert not sheet.skip, sheet.skip
    assert sheet.lines["33"] == 15000 == sheet.lines["20b"]
    assert sheet.lines["34"] == sheet.lines["8"] == r["form_4797"]["long_term_capital_gain"]
    assert sheet.lines["27b_A"] == 15000 or sheet.lines["27b_B"] == 15000
