"""Form 4562 math. Expected figures are worked from IRS Publication 946 and Rev. Proc. 2025-32 and 2026-15."""
from datetime import date
from decimal import Decimal as D

import pytest

from arcatax.core import depreciation as dep
from arcatax.core.depreciation import DepreciableAsset as A
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (TaxpayerProfile, ScheduleCBusiness, ScheduleCExpenses, ScheduleERental,
                                     TaxReturnState, W2Document)


def asset(category="furniture_equipment", cost=10000, when=date(2026, 3, 1), **kw):
    return A(description="item", category=category, cost=D(cost), placed_in_service=when, **kw)


def one(a, **others):
    return dep.compute([a], 2026)[0][0]


def test_new_purchase_is_expensed_in_full_unless_bonus_is_elected_out():
    assert one(asset())["total"] == 10000 and one(asset())["bonus"] == 10000
    r = one(asset(no_bonus=True))                              # 7-year, half-year: 14.29%
    assert (r["bonus"], r["macrs"], r["convention"], r["method"]) == (0, 1429, "HY", "200DB")


def test_section_179_then_bonus_then_macrs():
    r = one(asset(section_179=D(4000), no_bonus=True))
    assert (r["section_179"], r["macrs"], r["total"]) == (4000, 857, 4857)     # 6,000 x 14.29%


def test_mid_quarter_when_more_than_40_percent_lands_in_q4():
    early = asset("computer_office", 1000, date(2026, 2, 1), no_bonus=True)
    late = asset("computer_office", 1000, date(2026, 11, 1), no_bonus=True)
    rows = dep.compute([early, late], 2026)[0]
    assert [(r["convention"], r["macrs"]) for r in rows] == [("MQ", 350), ("MQ", 50)]     # Tables A-2 and A-5


def test_buildings_use_mid_month_straight_line():
    r = one(asset("residential_building", 275000, date(2026, 1, 15)))
    assert (r["bonus"], r["macrs"], r["method"]) == (0, 9584, "S/L")               # Table A-6: 3.485%
    old = one(asset("commercial_building", 390000, date(2020, 6, 1), prior_depreciation=D(55000)))
    assert old["macrs"] == 10000                                                    # Table A-7a: 390,000 x 2.564%


def test_older_asset_carries_on_from_the_report():
    old = asset("furniture_equipment", 10000, date(2024, 5, 1), prior_depreciation=D(3878), no_bonus=True)
    assert one(old)["macrs"] == 1749                                                # year 3: 17.49%
    done = asset("computer_office", 1000, date(2025, 5, 1), prior_depreciation=D(1000), prior_179_and_bonus=D(1000))
    assert one(done)["total"] == 0
    assert "already taken" in one(asset(when=date(2024, 1, 1)))["not_computed"]


def test_passenger_car_caps_and_business_use():
    assert one(asset("passenger_auto", 60000))["total"] == 20300
    assert one(asset("passenger_auto", 60000, no_bonus=True))["total"] == 12000     # 20% is under the 12,300 cap
    assert one(asset("passenger_auto", 100000, business_use_pct=D(80)))["total"] == 16240
    assert one(asset("passenger_auto", 30000, business_use_pct=D(40)))["total"] == 1200   # ADS, no bonus
    old = asset("passenger_auto", 60000, date(2025, 4, 1), prior_depreciation=D(20200), prior_179_and_bonus=D(20200))
    assert one(old)["total"] == 12736                                                # (60,000 - 20,200) x 32%


def test_section_179_limits():
    assert one(asset("heavy_suv", 90000, section_179=D(90000), no_bonus=True))["section_179"] == 32000
    big = asset(cost=4200000, section_179=D(2560000), no_bonus=True)
    assert one(big)["section_179"] == 2450000                                       # 2,560,000 - 110,000
    with pytest.raises(ValueError):
        asset("residential_building", section_179=D(1))


def _state(**business):
    return TaxReturnState(
        tax_year=2026, profile=TaxpayerProfile(filing_status="single"),
        schedule_c=[ScheduleCBusiness(id="b", name="design", gross_receipts=D(50000), **business)])


def test_assets_drive_schedule_c_and_replace_a_typed_figure():
    state = _state(assets=[asset(cost=8000)], expenses=ScheduleCExpenses(depreciation_and_179=D(500)))
    r = compute_return(state)
    assert r["schedule_c"][0]["net_profit"] == 42000
    assert r["depreciation"]["b"]["assets"][0]["total"] == 8000
    assert any("was replaced by 8,000" in w for w in r["warnings"])
    assert state.schedule_c[0].expenses.depreciation_and_179 == 500                 # the saved return is untouched


def test_section_179_cannot_make_a_loss():
    state = _state(assets=[asset(cost=60000, section_179=D(60000))])
    r = compute_return(state)
    assert r["schedule_c"][0]["net_profit"] == 0
    assert any("10,000 is over the limit and carries to 2027" in w for w in r["warnings"])
    state.w2s = [W2Document(box1_wages=D(30000))]
    assert compute_return(state)["schedule_c"][0]["net_profit"] == -10000


def test_rental_building():
    rental = ScheduleERental(id="r", property_description="condo", rents_received=D(24000),
                             assets=[asset("residential_building", 275000, date(2026, 1, 1))])
    state = TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), schedule_e=[rental])
    r = compute_return(state)
    assert r["schedule_e"]["rentals"][0]["net"] == 24000 - 9584


def _form(state):
    from arcatax.personal import schedule_pdfs as sp
    out, notes = sp.schedules(state, compute_return(state))
    return [s for s in out if s.form == "form_4562"], notes


def test_form_4562_parts_add_to_line_22():
    state = _state(assets=[asset("computer_office", 3000, section_179=D(1000), no_bonus=True),
                           asset("furniture_equipment", 2000),
                           asset("land_improvement", 5000, date(2024, 5, 1), prior_depreciation=D(725), no_bonus=True),
                           asset("passenger_auto", 40000, business_use_pct=D(80))])
    (form,), notes = _form(state)
    assert not form.skip, form.skip
    lines = form.lines
    assert (lines["6"+"1c"], lines["8"], lines["12"]) == (1000, 1000, 1000)
    assert (lines["14"], lines["17"], lines["19bg"], lines["19bc"]) == (2000, 428, 400, 2000)     # 8.55% of 5,000
    assert lines["25"] == lines["21"] == 16240 and lines["261e"] == 32000
    assert lines["22"] == 1000 + 2000 + 428 + 400 + 16240
    assert any("vehicle questions" in n for n in notes)


def test_form_4562_is_left_blank_when_an_asset_has_no_figure():
    state = _state(assets=[asset(when=date(2024, 1, 1))])
    (form,), _ = _form(state)
    assert "no depreciation figure" in form.skip


def test_last_years_report_rows_start_the_asset_list():
    from arcatax.personal.prior_year import asset_starters
    rows = [{"placed_in_service": "5/1/24", "cost": D(10000), "prior": D(1429), "current": D(2449)},
            {"placed_in_service": "1/15/2026", "cost": D(1), "prior": D(0), "current": D(0)}]
    (start,) = asset_starters(rows)
    assert start == {"placed_in_service": "2024-05-01", "cost": 10000.0, "prior_depreciation": 3878.0}
    old = A(description="desk", category="furniture_equipment", no_bonus=True, **start)
    assert one(old)["macrs"] == 1749


def test_unused_section_179_carries_to_the_next_year():
    state = _state(assets=[asset(cost=60000, section_179=D(60000))])
    r = compute_return(state)
    assert r["depreciation"]["b"]["carried"] == 10000
    nxt = _state(section_179_carryover=D(10000), expenses=ScheduleCExpenses(depreciation_and_179=D(500)))
    r = compute_return(nxt)
    assert r["depreciation"]["b"]["carryover_used"] == 10000
    assert r["schedule_c"][0]["net_profit"] == 50000 - 10500
    assert compute_return(nxt) == r                                        # nothing is added twice


def test_carryover_is_still_held_to_business_income():
    state = _state(section_179_carryover=D(70000))
    r = compute_return(state)
    assert r["schedule_c"][0]["net_profit"] == 0
    assert r["depreciation"]["b"]["carried"] == 20000


def test_carryover_prints_on_form_4562_lines_10_and_13():
    state = _state(section_179_carryover=D(70000), assets=[asset(cost=1000, no_bonus=True)])
    (form,), _ = _form(state)
    assert not form.skip, form.skip
    assert (form.lines["10"], form.lines["12"], form.lines["13"]) == (70000, 49857, 20143)


def test_recapture_is_ordinary_and_only_the_excess_over_cost_is_capital():
    sold = dict(when=date(2024, 5, 1), prior_depreciation=D(10000), prior_179_and_bonus=D(10000),
                sold_on=date(2026, 7, 1))
    r = compute_return(_state(assets=[asset(sales_price=D(12500), **sold)]))
    assert (r["form_4797"]["ordinary"], r["form_4797"]["long_term_capital_gain"]) == (10000, 2500)
    assert r["schedule_d"]["net_long_term"] == 2500 and r["line_8"] == 60000
    assert r["schedule_se"]["by_person"]["taxpayer"]["net_profit"] == 50000      # no SE tax on the sale


def test_year_of_sale_gets_half_a_year_and_a_loss_is_ordinary():
    old = asset(when=date(2024, 5, 1), no_bonus=True, prior_depreciation=D(3878), sold_on=date(2026, 7, 1),
                sales_price=D(2000))
    row = one(old)
    assert row["macrs"] == 875                                              # half of 17.49%
    assert (row["ordinary_gain"], row["gain_1231"]) == (0, -3247)           # 2,000 - (10,000 - 4,753)
    r = compute_return(_state(assets=[old]))
    assert (r["form_4797"]["ordinary"], r["form_4797"]["long_term_capital_gain"]) == (-3247, 0)


def test_bought_and_sold_in_one_year_takes_no_depreciation():
    row = one(asset(sold_on=date(2026, 9, 1), sales_price=D(9000)))
    assert (row["total"], row["ordinary_gain"], row["gain_1231"]) == (0, -1000, 0)


def test_prior_losses_turn_a_later_gain_ordinary():
    state = _state(assets=[asset(when=date(2024, 5, 1), prior_depreciation=D(10000), prior_179_and_bonus=D(10000),
                                 sold_on=date(2026, 7, 1), sales_price=D(12500))])
    state.carryovers.section_1231_losses_prior_5_years = D(1000)
    assert (compute_return(state)["form_4797"]["ordinary"], compute_return(state)["form_4797"]["long_term_capital_gain"]) == (11000, 1500)


def test_a_sale_fills_schedule_1_line_4_and_schedule_d_line_11():
    from arcatax.personal import schedule_pdfs as sp
    state = _state(assets=[asset(when=date(2024, 5, 1), prior_depreciation=D(10000), prior_179_and_bonus=D(10000),
                                 sold_on=date(2026, 7, 1), sales_price=D(12500))])
    out, notes = sp.schedules(state, compute_return(state))
    by = {s.form: s for s in out}
    assert not by["schedule_1"].skip and by["schedule_1"].lines["4"] == 10000
    assert not by["schedule_d"].skip and by["schedule_d"].lines["11"] == 2500
    assert any("Form 4797" in n for n in notes)


def test_a_sale_needs_a_price():
    with pytest.raises(ValueError):
        asset(sold_on=date(2026, 7, 1))


def test_the_calculate_tool_returns_json_with_an_asset_list(tmp_path, monkeypatch):
    import json

    from arcatax.personal import mcp_server
    from arcatax.personal.schema import save_state

    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path))
    save_state(_state(assets=[asset()]))
    out = mcp_server.calculate_1040_return()
    assert out["ok"] and json.dumps(out)
