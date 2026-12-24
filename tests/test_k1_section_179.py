"""Section 179 passed through on a K-1: deducted by a partner or shareholder who materially participates."""
from decimal import Decimal as D

from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (ScheduleK1_1065, ScheduleK1_1120S, TaxpayerProfile, TaxReturnState, W2Document)


def _state(**kw):
    return TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), **kw)


def _s(**kw):
    return ScheduleK1_1120S(id="s", entity_nickname="my corp", box1_ordinary_business_income=D(50000),
                            box11_section_179=D(10000), **kw)


def test_shareholder_deducts_box_11_and_it_prints_in_column_j():
    r = compute_return(_state(k1_1120s=[_s()]))
    assert r["line_8"] == 40000 and r["k1_section_179"][0]["allowed"] == 10000
    out, _ = sp.schedules(_state(k1_1120s=[_s()]), r)
    lines = {x.form: x for x in out}["schedule_e"].lines
    assert (lines["28k_A"], lines["28j_A"], lines["29j"], lines["32"]) == (50000, 10000, 10000, 40000)


def test_passive_holders_and_the_income_limit():
    r = compute_return(_state(k1_1120s=[_s(material_participation=False)]))
    assert r["k1_section_179"][0]["allowed"] == 0 and any("passive" in w for w in r["warnings"])
    small = ScheduleK1_1120S(id="s", entity_nickname="my corp", box1_ordinary_business_income=D(1000),
                             box11_section_179=D(10000))
    r = compute_return(_state(k1_1120s=[small], w2s=[W2Document(box1_wages=D(3000))]))
    assert r["k1_section_179"][0] == {"id": "s", "source": "1120s", "index": 0, "allowed": 4000, "carried": 6000}


def test_stock_basis_limits_it():
    r = compute_return(_state(k1_1120s=[_s(stock_basis_start_of_year=D(0), box16d_distributions=D(45000))]))
    assert r["k1_section_179"][0]["allowed"] == 5000


def test_general_partner_takes_it_off_self_employment_earnings():
    def partner(**kw):
        return ScheduleK1_1065(id="p", entity_nickname="my llc", box1_ordinary_business_income=D(50000),
                               box14a_self_employment=D(50000), limited_partner=False, **kw)
    plain = compute_return(_state(k1_1065=[partner()]))
    r = compute_return(_state(k1_1065=[partner(box12_section_179=D(10000))]))
    assert r["line_8"] == plain["line_8"] - 10000
    assert r["schedule_se"]["by_person"]["taxpayer"]["net_profit"] == 40000
    assert r["line_13b"] < plain["line_13b"]                      # it reduces QBI too
