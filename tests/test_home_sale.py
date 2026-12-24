"""Sale of a main home (Publication 523)."""
import json
from decimal import Decimal as D

from arcatax.personal import filing_guide, schedule_pdfs as sp
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.home_sale import compute
from arcatax.personal.needed_forms import needed_forms
from arcatax.personal.schema import HomeSale, TaxpayerProfile, TaxReturnState


def _sale(**kw):
    base = dict(sales_price=D(900000), selling_expenses=D(50000), cost_and_improvements=D(300000), months_owned=60,
                months_lived_in=60)
    return HomeSale(**(base | kw))


def test_single_and_joint_limits():
    assert compute(_sale(), "single")["taxable"] == 300000
    assert compute(_sale(), "mfj")["taxable"] == 300000          # the spouse has not been confirmed
    assert compute(_sale(spouse_also_qualifies=True), "mfj")["taxable"] == 50000


def test_small_gain_without_1099s_is_not_reported():
    r = compute(_sale(sales_price=D(400000), selling_expenses=D(0)), "single")
    assert (r["gain"], r["taxable"], r["reported"]) == (100000, 0, False)


def test_reduced_exclusion_and_no_exclusion():
    r = compute(_sale(months_owned=12, months_lived_in=12, reduced_exclusion_reason=True), "single")
    assert r["excluded"] == 125000
    assert r["term"] == "short"
    assert compute(_sale(months_lived_in=12), "single")["excluded"] == 0


def test_depreciation_is_never_excluded_and_loss_is_not_deductible():
    r = compute(_sale(sales_price=D(500000), selling_expenses=D(0), depreciation_after_may_1997=D(20000)), "single")
    assert (r["gain"], r["taxable"], r["unrecaptured_1250"]) == (220000, 20000, 20000)
    loss = compute(_sale(sales_price=D(200000), received_1099_s=True), "single")
    assert loss["taxable"] == 0 and loss["row"]["code"] == "L" and loss["row"]["adjustment"] == 150000


def test_it_reaches_the_return_and_the_forms():
    state = TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), home_sale=_sale())
    r = compute_return(state)
    assert r["line_7"] == 300000
    sheets = {x.form: x for x in sp.schedules(state, r)[0]}
    assert sheets["form_8949"].lines["2_h_1"] == 300000
    assert sheets["form_8949"].lines["2_f_1"] == "H"
    assert not sheets["schedule_d"].skip, sheets["schedule_d"].skip
    assert "f8949" in needed_forms(state, r)
    assert "Main home" in json.dumps(filing_guide.build_guide(state, r, load_rules(2026)), default=str)
