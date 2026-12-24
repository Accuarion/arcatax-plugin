"""A farm on Schedule F."""
from datetime import date
from decimal import Decimal as D

from arcatax.core.depreciation import DepreciableAsset
from arcatax.personal import filing_guide, schedule_pdfs as sp
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.needed_forms import needed_forms
from arcatax.personal.schema import FarmExpenses, ScheduleFFarm, TaxpayerProfile, TaxReturnState


def _state(**kw):
    farm = ScheduleFFarm(id="f", name="home farm", principal_activity="corn", raised_sales=D(90000),
                         livestock_resale_sales=D(10000), livestock_resale_cost=D(4000), program_payments=D(2000),
                         expenses=FarmExpenses(feed=D(5000), seeds_and_plants=D(13000)), **kw)
    return TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), schedule_f=[farm])


def test_farm_profit_reaches_schedule_1_and_se():
    state = _state()
    r = compute_return(state)
    assert r["schedule_f"][0]["net_profit"] == 80000 == r["line_8"]
    assert r["schedule_c"] == []
    assert r["schedule_se"]["total_se_tax"] > 0
    sheets = {x.form: x for x in sp.schedules(state, r)[0]}
    for form in ("schedule_f", "schedule_1", "schedule_se_taxpayer" if "schedule_se_taxpayer" in sheets else "schedule_se"):
        assert not sheets[form].skip, (form, sheets[form].skip)
    assert (sheets["schedule_f"].lines["34"], sheets["schedule_1"].lines["6"]) == (80000, 80000)
    assert sheets["schedule_se"].lines["1a"] == 80000 and "2" not in sheets["schedule_se"].lines
    assert "schedule_c" not in sheets
    assert "f1040sf" in needed_forms(state, r)
    assert filing_guide.build_guide(state, r, load_rules(2026))


def test_farm_equipment_is_depreciated():
    tractor = DepreciableAsset(description="tractor", category="furniture_equipment", cost=D(30000),
                               placed_in_service=date(2026, 4, 1), section_179=D(30000))
    r = compute_return(_state(assets=[tractor]))
    assert r["schedule_f"][0]["net_profit"] == 50000
