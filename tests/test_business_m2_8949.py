"""M1-c step 2: Schedule M-2 (AAA and OAA, net-negative-adjustment ordering) and Form 8949 routing, against the
owner-approved scenarios S1-S6, S9 and S10."""

import random
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from arcatax.business import mcp_server as biz
from arcatax.business.engine_1120s import NeedsAnswer, OutOfScope, compute_1120s
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    BusinessReturnState,
    CapitalSale,
    EntityProfile,
    Form1120SInputs,
    OwnershipPeriod,
    Shareholder,
)

RULES = load_business_rules(2026, "form_1120s")
SCEN = Path(__file__).parent / "scenarios" / "business" / "1120s"
ALL = ["S1_simple_profitable", "S2_loss_year", "S3_midyear_ownership_change", "S4_distributions_over_basis",
       "S5_rental_activity", "S6_capital_gain", "S9_net_negative_adjustment", "S10_form_8949_path"]


def _state(spec) -> BusinessReturnState:
    return BusinessReturnState(profile=EntityProfile(**spec["profile"]),
                               shareholders=[Shareholder(**sh) for sh in spec["shareholders"]],
                               inputs_1120s=Form1120SInputs(**spec["inputs"]))


def _run(name):
    spec = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    return spec["expected"], compute_1120s(_state(spec), RULES)


# ---------------------------------------------------------------------------
# Schedule M-2
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ALL)
def test_m2_column_a_matches_worksheet(name):
    exp, r = _run(name)
    a = r["schedule_m2"]["a"]
    for line, v in exp["schedule_m2_a"].items():
        assert a[line] == D(v), f"{name} M-2 line {line}"
    assert a["6"] == a["1"] + a["2"] + a["3"] - a["4"] - a["5"]
    assert a["8"] == a["6"] - a["7"]
    assert not (a["2"] and a["4"])                                   # line 2 or line 4, never both


def _wrong_order_line7(a, distributions):
    """Applying every decrease before distributions (what the instructions say NOT to do)."""
    return min(distributions, max(a["6"], D(0)))


def test_s9_net_negative_adjustment_ordering_rejects_the_wrong_order():
    exp, r = _run("S9_net_negative_adjustment")
    m2 = r["schedule_m2"]
    assert m2["net_negative_adjustment"] == D(exp["net_negative_adjustment"])
    assert m2["aaa_available_for_distributions"] == 20000              # beginning balance, per the instructions
    wrong = _wrong_order_line7(m2["a"], r["schedule_k"]["16d"])
    assert wrong == D(exp["wrong_order_line7"])                        # 11,000
    assert m2["a"]["7"] == 20000 and m2["a"]["7"] != wrong            # the engine does not use the wrong order
    assert m2["a"]["8"] == -9000
    assert m2["distributions_not_on_m2"] == 5000


def test_s4_distributions_stop_at_zero_aaa():
    _, r = _run("S4_distributions_over_basis")
    assert r["schedule_m2"]["a"]["8"] == 0 and r["schedule_m2"]["distributions_not_on_m2"] == 30000


def _one_holder(dist):
    return [Shareholder(nickname="me", distributions_received=D(dist), ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(1))])]


@pytest.mark.parametrize("seed", range(60))
def test_m2_ordering_invariant_on_random_returns(seed):
    rnd = random.Random(seed)
    dist = rnd.choice([0, rnd.randint(1, 80000)])
    x = Form1120SInputs(aaa_beginning=D(rnd.randint(-20000, 50000)), gross_receipts=D(rnd.randint(0, 60000)),
                        rents=D(rnd.randint(0, 60000)), interest_income=D(rnd.randint(0, 5000)),
                        other_deductions=[{"description": "meals", "amount": rnd.randint(0, 4000),
                                           "category": "meals"}])
    st = BusinessReturnState(profile=EntityProfile(nickname="r co", total_assets_end_of_year=D(1)),
                             shareholders=_one_holder(dist), inputs_1120s=x)
    m2 = compute_1120s(st, RULES)["schedule_m2"]
    a = m2["a"]
    inc, dec = a["2"] + a["3"], a["4"] + a["5"]
    base = a["1"] if dec > inc else a["1"] + inc - dec                 # AAA without the net negative adjustment
    assert m2["net_negative_adjustment"] == max(dec - inc, D(0))
    assert a["7"] == min(D(dist), max(base, D(0)))                     # distributions never push AAA below zero
    assert a["8"] == a["6"] - a["7"]
    assert a["7"] + m2["d"]["7"] + m2["distributions_not_on_m2"] == dist
    if dec > inc and dist and a["1"] > 0:                              # the case where order matters
        assert a["7"] == min(D(dist), a["1"])


def test_ae_and_p_or_ptep_is_refused():
    st = BusinessReturnState(profile=EntityProfile(nickname="old c corp", total_assets_end_of_year=D(1)),
                             shareholders=_one_holder(0),
                             inputs_1120s=Form1120SInputs(has_accumulated_earnings_and_profits=True))
    with pytest.raises(OutOfScope, match="earnings and profits"):
        compute_1120s(st, RULES)


# ---------------------------------------------------------------------------
# Form 8949
# ---------------------------------------------------------------------------
def test_s10_form_8949_boxes_and_schedule_d_lines():
    exp, r = _run("S10_form_8949_path")
    sd = r["schedule_d"]
    for box, e in exp["form_8949"].items():
        tot = sd["form_8949"][box]["totals"]
        for col in "degh":
            assert tot[col] == D(e[col]), f"8949 box {box} column {col}"
        if "code" in e:
            assert sd["form_8949"][box]["rows"][0]["f"] == e["code"]
        for row in sd["form_8949"][box]["rows"]:
            assert row["h"] == row["d"] - row["e"] + row["g"]
    assert set(sd["form_8949"]) == set(exp["form_8949"])
    for line, v in exp["schedule_d_lines"].items():
        assert sd["lines"][line]["h"] == D(v), f"Schedule D line {line}"
    assert sd["7"] == D(exp["schedule_d"]["7"]) == r["schedule_k"]["7"]
    assert sd["15"] == D(exp["schedule_d"]["15"]) == r["schedule_k"]["8a"]


def _sale(**kw):
    base = dict(description="stock", date_acquired=date(2025, 3, 1), date_sold=date(2026, 3, 1), proceeds=D(10),
                cost=D(5), form_1099b=True, basis_reported_to_irs=True, used_in_business=False)
    return CapitalSale(**{**base, **kw})


def _calc(*sales):
    st = BusinessReturnState(profile=EntityProfile(nickname="x", total_assets_end_of_year=D(1)),
                             shareholders=_one_holder(0), inputs_1120s=Form1120SInputs(capital_sales=list(sales)))
    return compute_1120s(st, RULES)


@pytest.mark.parametrize("kw,box", [
    ({"adjustment_code": "W", "adjustment_amount": D(1)}, "A"),
    ({"basis_reported_to_irs": False}, "B"),
    ({"form_1099b": False, "basis_reported_to_irs": False}, "C"),
    ({"date_sold": date(2026, 3, 2), "adjustment_code": "W", "adjustment_amount": D(1)}, "D"),
    ({"date_sold": date(2026, 3, 2), "basis_reported_to_irs": False}, "E"),
    ({"date_sold": date(2026, 3, 2), "form_1099b": False, "basis_reported_to_irs": False}, "F"),
])
def test_each_box_is_routed(kw, box):
    sd = _calc(_sale(**kw))["schedule_d"]
    assert list(sd["form_8949"]) == [box]
    assert sd["lines"]["1a"]["d"] == 0 and sd["lines"]["8a"]["d"] == 0     # never on 1a/8a with 8949 needed


def test_a_sale_with_an_adjustment_never_goes_on_line_1a_or_8a():
    sd = _calc(_sale(adjustment_code="w", adjustment_amount=D(3)))["schedule_d"]
    assert sd["lines"]["1a"]["h"] == 0 and sd["lines"]["1b"]["h"] == D(8)


def test_business_use_is_flagged_form_4797_not_computed():
    with pytest.raises(OutOfScope, match="not supported, needs Form 4797"):
        _calc(_sale(used_in_business=True))


def test_business_use_unanswered_is_asked_not_assumed(tmp_path, monkeypatch):
    with pytest.raises(NeedsAnswer, match="used in the trade or business"):
        _calc(_sale(used_in_business=None))
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    eid = biz.upsert_business(EntityProfile(nickname="q co", total_assets_end_of_year=D(1)))["entity_id"]
    biz.upsert_shareholder(eid, _one_holder(0)[0])
    out = biz.upsert_1120s_inputs(eid, Form1120SInputs(capital_sales=[_sale(used_in_business=None)]))
    assert any("used in the business" in q and "Form 4797" in q for q in out["open_questions"])
    res = biz.calculate_1120s_return(eid)
    assert res["ok"] is False and "question" in res


def test_unsupported_adjustment_code_is_refused():
    with pytest.raises(OutOfScope, match="only W"):
        _calc(_sale(adjustment_code="B", adjustment_amount=D(1)))
