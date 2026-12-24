"""A partner's K-1 on the Form 1040, against the hand worksheets H1-H4. Made-up data only."""

from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from arcatax.business.engine_1065 import compute_1065
from arcatax.business.handoff import finalize
from arcatax.business.engine_1120s import NeedsAnswer
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import BusinessReturnState, EntityProfile, Form1065Inputs, Liabilities, Partner
from arcatax.core.k1_handoff import read_handoffs
from arcatax.personal import mcp_server as me
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import (
    ScheduleCBusiness, ScheduleK1_1065, TaxpayerProfile, TaxReturnState, W2Document, load_state,
)

SCEN = Path(__file__).parent / "scenarios" / "business" / "1065"


def k1(**kw):
    return ScheduleK1_1065(entity_nickname="my llc", **kw)


def ret(*k1s, wages=0, **kw):
    return TaxReturnState(profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1980),
                          w2s=[W2Document(box1_wages=D(wages))] if wages else [], k1_1065=list(k1s), **kw)


H1 = dict(box1_ordinary_business_income=116400, box4a_guaranteed_services=48000, box13a_cash_contributions=500,
          box14a_self_employment=164400, box18c_nondeductible=600, box19a_distributions=100000, w2_wages=54000,
          basis_start_of_year=70000, liabilities_beginning=18000, liabilities_end=16200)
H2 = dict(box1_ordinary_business_income=-17501, box5_interest=210, box14a_self_employment=-17501, basis_start_of_year=10000)
H3 = dict(limited_partner=True, material_participation=False, box1_ordinary_business_income=-7500,
          box4a_guaranteed_services=12000, box5_interest=90, box14a_self_employment=12000, basis_start_of_year=20000)
H4 = dict(box1_ordinary_business_income=10000, box13a_cash_contributions=500, box14a_self_employment=10000,
          box19a_distributions=45000, basis_start_of_year=20000, liabilities_beginning=5000)


@pytest.mark.parametrize("box, wages, expected", [
    (H1, 0, {"line_8": 164400, "line_11": 152785, "line_12f": 500, "line_13b": 21635, "line_15": 114550, "line_16": 20090,
             "line_24a": 43319}),
    (H2, 90000, {"line_2b": 210, "line_8": -10210, "line_11": 80000, "line_13b": 0, "line_15": 63900, "line_24a": 8776}),
    (H3, 50000, {"line_2b": 90, "line_8": 12000, "line_11": 61242, "line_13b": 0, "line_15": 45142, "line_16": 5167,
                 "line_24a": 6863}),
    (H4, 0, {"line_7": 20000, "line_8": 10000, "line_11": 29293, "line_12f": 0, "line_13b": 400, "line_15": 12793,
             "line_16": 0, "line_24a": 1413}),
], ids=["H1", "H2", "H3", "H4"])
def test_matches_the_hand_worksheets(box, wages, expected):
    r = compute_return(ret(k1(**box), wages=wages))
    assert {n: r[n] for n in expected} == expected


def test_losses_and_gifts_share_the_basis_in_proportion():
    # Basis 6,000 less 1,000 nondeductible leaves 5,000 for 8,000 + 1,000 + 1,000: half of each.
    r = compute_return(ret(k1(box1_ordinary_business_income=-8000, box14a_self_employment=-8000, box9a_net_long_term_gain=-1000,
                              box13a_cash_contributions=1000, box18c_nondeductible=1000, basis_start_of_year=6000), wages=90000))
    (p,) = r["partnerships"]
    assert (p["ordinary"], p["long_term"], p["charity"], p["self_employment"]) == (-4000, -500, 500, -4000)


def test_one_persons_partnership_and_schedule_c_share_self_employment_tax():
    shop = ScheduleCBusiness(name="shop", gross_receipts=D(30000))
    both = compute_return(ret(k1(box1_ordinary_business_income=20000, box14a_self_employment=20000), schedule_c=[shop]))
    assert both["schedule_se"]["by_person"]["taxpayer"]["net_profit"] == 50000
    qbi = {b["business"]: b["qbi"] for b in both["form_8995"]["businesses"]}
    half = both["schedule_se"]["total_se_tax"] / 2
    assert abs(qbi["shop"] - (30000 - half * D("0.6"))) <= 1 and abs(qbi["my llc"] - (20000 - half * D("0.4"))) <= 1


def test_spouses_partnership_income_is_kept_on_the_spouse():
    s = ret(k1(owner="spouse", box1_ordinary_business_income=20000, box14a_self_employment=20000))
    s.profile.filing_status = "mfj"
    assert list(compute_return(s)["schedule_se"]["by_person"]) == ["spouse"]


def test_active_rental_loss_uses_the_special_allowance_and_a_limited_partner_cannot():
    loss = dict(box2_net_rental_real_estate=-10000, basis_start_of_year=50000)
    assert compute_return(ret(k1(**loss), wages=80000))["line_8"] == 0
    assert compute_return(ret(k1(**loss, rental_active_participation=True), wages=80000))["line_8"] == -10000
    with pytest.raises(ValidationError):
        k1(limited_partner=True, rental_active_participation=True)


def test_passive_partner_loss_is_left_out_of_self_employment_with_a_warning():
    r = compute_return(ret(k1(material_participation=False, box1_ordinary_business_income=-5000, box4a_guaranteed_services=9000,
                              box14a_self_employment=4000, basis_start_of_year=9000, nonrecourse_end=10)))
    assert r["partnerships"][0]["self_employment"] == 9000
    assert any("left out of self-employment" in w for w in r["warnings"]) and any("Form 6198" in w for w in r["warnings"])


def test_filing_guide_shows_the_partnership():
    s = ret(k1(**H1))
    text = str(build_guide(s, compute_return(s), load_rules(2026)))
    for part in ("Part II (partnership)", "guaranteed payments", "box 14 code A", "basis in each partnership"):
        assert part in text


def _business(name):
    sp = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    s = BusinessReturnState(profile=EntityProfile(**sp["profile"]), partners=[Partner(**p) for p in sp["partners"]],
                            inputs_1065=Form1065Inputs(**sp["inputs"]))
    return s, compute_1065(s, load_business_rules(2026, "form_1065"))


def test_handoff_round_trip_equals_typing_the_k1():
    s, r = _business("P2_guaranteed_payment")
    with pytest.raises(NeedsAnswer, match="debts"):
        finalize(s, r, s.partners[0].id)
    s.partners[0].liabilities_beginning = Liabilities(recourse=18000)
    s.partners[0].liabilities_end = Liabilities(recourse=16200)
    h = finalize(s, r, s.partners[0].id)
    assert h.form == "1065" and read_handoffs(2026)[0] == h
    st = me.stage_k1_handoff(h.handoff_id)
    assert st["ok"] and "item L" in st["next_step"] and st["will_be_imported"]["liabilities_end"] == 16200
    bad = me.confirm_k1_handoff(h.handoff_id, True, confirmed_by_user=True, stock_basis_start_of_year=1,
                                partnership_basis_start_of_year=2)
    assert bad["ok"] is False
    out = me.confirm_k1_handoff(h.handoff_id, True, confirmed_by_user=True, partnership_basis_start_of_year=70000)
    assert out["ok"], out
    saved = load_state()
    assert saved.k1_1120s == [] and me.list_k1_handoffs()["k1s"][0]["already_imported"]
    typed = {n: v for n, v in H1.items() if n != "box13a_cash_contributions"}
    a, b = compute_return(ret(saved.k1_1065[0])), compute_return(ret(k1(**typed)))
    for x in (a, b):
        x.pop("warnings")
        for row in (*x["form_8995"]["businesses"], *x["form_8995"]["all_businesses"], *x["partnerships"]):
            for label in ("business", "label", "id"):
                row.pop(label, None)
    assert a == b
