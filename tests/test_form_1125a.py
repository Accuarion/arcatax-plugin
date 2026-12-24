"""Form 1125-A (cost of goods sold) against the owner-approved worksheets S11-S13 and the S14 refusal cases.
Synthetic data only."""

from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from arcatax.business import mcp_server as biz
from arcatax.business.efile_screen import screen
from arcatax.business.engine_1120s import INVENTORY_REFUSALS, NeedsAnswer, OutOfScope, compute_1120s
from arcatax.business.filing_guide import build_guide
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    BusinessReturnState,
    EfileScreenAnswers,
    EntityProfile,
    Form1120SInputs,
    InventoryCOGS,
    Shareholder,
)

RULES = load_business_rules(2026, "form_1120s")
SCEN = Path(__file__).parent / "scenarios" / "business" / "1120s"
FROZEN = ["S11_1125a_purchases_only", "S12_1125a_labor_included", "S13_1125a_lower_of_cost_or_market"]


def _load(name):
    spec = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    s = BusinessReturnState(profile=EntityProfile(**spec["profile"]),
                            shareholders=[Shareholder(**sh) for sh in spec["shareholders"]],
                            inputs_1120s=Form1120SInputs(**spec["inputs"]))
    return spec, s


@pytest.mark.parametrize("name", FROZEN + ["S14_1125a_refusals"])
def test_worksheets_approved(name):
    assert "APPROVED" in (SCEN / f"{name}.worksheet.md").read_text().split("\n")[2]


@pytest.mark.parametrize("name", FROZEN)
def test_scenario_matches_worksheet(name):
    spec, s = _load(name)
    exp, r = spec["expected"], compute_1120s(s, RULES)
    for line, v in exp["form_1125a"].items():
        assert r["form_1125a"]["lines"][line] == D(v), f"1125-A line {line}"
    assert r["page1"]["2"] == r["form_1125a"]["lines"]["8"]                 # line 8 -> page 1 line 2
    for line, v in exp["page1"].items():
        assert r["page1"][line] == D(v), f"page 1 line {line}"
    for line, v in exp["schedule_k"].items():
        assert r["schedule_k"][line] == D(v)
    for key, v in exp["k17d"].items():
        assert r["schedule_k_17d_199a"][key] == D(v), key
    assert r["schedule_b"]["q11_total_receipts"] == D(exp["q11_total_receipts"])
    assert r["schedule_b"]["q11_answer_yes"] is exp["q11_answer_yes"]
    assert r["form_1125e_required"] is exp["form_1125e_required"]
    assert r["page1_lines_2_3_final"] is True and r["not_yet_computed"] == []
    k1 = r["k1s"][0]
    e = exp["k1"]["me"]
    assert k1["boxes"]["1"] == D(e["1"]) and k1["boxes"]["17V"]["w2_wages"] == D(e["w2_wages"])
    if "schedule_m2_a" in exp:
        for line, v in exp["schedule_m2_a"].items():
            assert r["schedule_m2"]["a"][line] == D(v)
    if "closing_values" in exp:
        assert [i["value"] for i in r["form_1125a"]["closing_items"]] == [D(v) for v in exp["closing_values"]]


def test_form_arithmetic_invariants():
    for name in FROZEN:
        _, s = _load(name)
        L = compute_1120s(s, RULES)["form_1125a"]["lines"]
        assert L["6"] == L["1"] + L["2"] + L["3"] + L["4"] + L["5"] and L["8"] == L["6"] - L["7"] and L["4"] == 0


def test_lower_of_cost_or_market_is_item_by_item_not_aggregate():
    _, s = _load("S13_1125a_lower_of_cost_or_market")
    fa = compute_1120s(s, RULES)["form_1125a"]
    items = fa["closing_items"]
    aggregate = min(sum(i["cost"] for i in items), sum(i["market"] for i in items))
    assert fa["lines"]["7"] == 56000 and aggregate == 60000 and fa["lines"]["7"] != aggregate


def test_production_wages_not_double_counted_and_in_199a_wages():
    _, s = _load("S12_1125a_labor_included")
    r = compute_1120s(s, RULES)
    assert r["page1"]["8"] == 10000 and r["form_1125a"]["lines"]["3"] == 40000
    assert r["schedule_k_17d_199a"]["w2_wages"] == 100000
    s.inputs_1120s.inventory.cost_of_labor_is_w2_wages = False                # e.g. contract labor
    assert compute_1120s(s, RULES)["schedule_k_17d_199a"]["w2_wages"] == 60000


def test_labor_requires_the_w2_question():
    _, s = _load("S12_1125a_labor_included")
    s.inputs_1120s.inventory.cost_of_labor_is_w2_wages = None
    with pytest.raises(NeedsAnswer, match="paid on Form W-2"):
        compute_1120s(s, RULES)
    _, s11 = _load("S11_1125a_purchases_only")                              # no labor: not asked
    assert s11.inputs_1120s.inventory.cost_of_labor_is_w2_wages is None and compute_1120s(s11, RULES)


# ---------------------------------------------------------------------------
# S14 refusals: each answer saved, nothing computed
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case,change,key", [
    ("a", {"profile": {"accounting_method": "cash"}}, "cash"),
    ("b", {"inventory": {"goods_withdrawn_for_personal_use": True}}, "withdrawn"),
    ("c", {"inventory": {"goods_damaged_obsolete_or_unsalable": True}}, "subnormal"),
    ("d", {"inventory": {"lifo_used": True}}, "lifo"),
    ("e1", {"inventory": {"section_263a_applies": "yes"}}, "263a"),
    ("e2", {"inventory": {"section_263a_applies": "not_sure"}}, "263a"),
    ("f", {"inventory": {"change_in_inventory_method": True}}, "change"),
    ("g1", {"inventory": {"valuation_method": "other"}}, "method"),
    ("g2", {"inventory": {"valuation_method": "nonincidental_materials"}}, "method"),
])
def test_refusal_cases(case, change, key, tmp_path, monkeypatch):
    spec = yaml.safe_load((SCEN / "S11_1125a_purchases_only.yaml").read_text())
    spec["profile"].update(change.get("profile", {}))
    spec["inputs"]["inventory"].update(change.get("inventory", {}))
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    eid = biz.upsert_business(EntityProfile(**spec["profile"]))["entity_id"]
    for sh in spec["shareholders"]:
        biz.upsert_shareholder(eid, Shareholder(**sh))
    biz.upsert_1120s_inputs(eid, Form1120SInputs(**spec["inputs"]))
    biz.screen_efile_mandate(eid, EfileScreenAnswers(forms_941=4))
    out = biz.calculate_1120s_return(eid)
    assert out == {"ok": False, "out_of_scope": INVENTORY_REFUSALS[key]}
    assert out["out_of_scope"].startswith("Not supported, see a professional:")
    guide = biz.get_business_filing_guide(eid)
    assert guide["ok"] is False and "sections" not in guide                 # no page 1 line 2 anywhere
    saved = biz.get_business_status()["businesses"][0]                      # the answer is saved
    from arcatax.business.schema import load_entity
    st = load_entity(eid)
    if "inventory" in change:
        field, value = next(iter(change["inventory"].items()))
        assert str(getattr(st.inputs_1120s.inventory, field).value if hasattr(
            getattr(st.inputs_1120s.inventory, field), "value") else getattr(st.inputs_1120s.inventory, field)) == str(value)
    else:
        assert saved["profile"]["accounting_method"] == "cash"


def test_cash_message_explains_why():
    msg = INVENTORY_REFUSALS["cash"]
    assert "accrual" in msg and "9a(iv)-(vi)" in msg and "does not support yet" in msg


@pytest.mark.parametrize("field,question", [
    ("goods_withdrawn_for_personal_use", "personal use"), ("lifo_used", "LIFO"),
    ("change_in_inventory_method", "change"), ("goods_damaged_obsolete_or_unsalable", "damaged, obsolete or unsalable"),
    ("section_263a_applies", "section 263A"), ("valuation_method", "lower of cost or market"),
])
def test_unanswered_screens_are_asked_never_assumed(field, question):
    _, s = _load("S11_1125a_purchases_only")
    setattr(s.inputs_1120s.inventory, field, None)
    with pytest.raises(NeedsAnswer, match=question):
        compute_1120s(s, RULES)


def test_damaged_question_comes_before_closing_inventory():
    _, s = _load("S11_1125a_purchases_only")
    inv = s.inputs_1120s.inventory
    inv.goods_damaged_obsolete_or_unsalable = None
    inv.inventory_end = None
    with pytest.raises(NeedsAnswer, match="damaged"):                         # asked before the closing figure
        compute_1120s(s, RULES)


def test_closing_inventory_is_never_estimated():
    _, s = _load("S11_1125a_purchases_only")
    s.inputs_1120s.inventory.inventory_end = None
    with pytest.raises(NeedsAnswer, match="your own count"):
        compute_1120s(s, RULES)
    _, s13 = _load("S13_1125a_lower_of_cost_or_market")
    s13.inputs_1120s.inventory.closing_items = []
    with pytest.raises(NeedsAnswer, match="item by item"):
        compute_1120s(s13, RULES)


def test_guide_shows_form_1125a_and_no_longer_says_not_computed():
    spec, s = _load("S12_1125a_labor_included")
    s.efile_screen, _ = screen(EfileScreenAnswers(forms_941=4), RULES, 2026)
    g = build_guide(s, compute_1120s(s, RULES), RULES)
    md = g["markdown"]
    assert "Form 1125-A, Cost of Goods Sold (Rev. November 2024)" in md
    assert "| Line 8, Cost of goods sold (to page 1, line 2) | 100000 |" in md
    assert "factory utilities | 5000" in md and "check 9a(i) Cost" in md
    assert "not yet computed" not in md and "NOT FINAL" not in md
    assert "own count" in md


def test_whole_dollars_required_in_inventory():
    with pytest.raises(ValueError):
        InventoryCOGS(purchases=D("10.5"))
