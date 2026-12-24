"""M1-b: Form 1120-S page 1, Schedule K and K-1 allocation against the owner-approved hand-checked scenarios
(tests/scenarios/business/1120s/S1-S3), plus invariants and the largest-remainder tie-break."""

import random
from datetime import date
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path

import pytest
import yaml

from arcatax.business import mcp_server as biz
from arcatax.business.engine_1120s import OutOfScope, allocate, compute_1120s, ownership
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    BusinessReturnState,
    EntityProfile,
    Form1120SInputs,
    OwnershipPeriod,
    Shareholder,
)

RULES = load_business_rules(2026, "form_1120s")
SCEN = Path(__file__).parent / "scenarios" / "business" / "1120s"
FROZEN = ["S1_simple_profitable", "S2_loss_year", "S3_midyear_ownership_change", "S4_distributions_over_basis"]


def _state(spec) -> BusinessReturnState:
    return BusinessReturnState(
        profile=EntityProfile(**spec["profile"]),
        shareholders=[Shareholder(**sh) for sh in spec["shareholders"]],
        inputs_1120s=Form1120SInputs(**spec["inputs"]))


def _load(name):
    spec = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    return spec, compute_1120s(_state(spec), RULES)


def _worksheet_status(name) -> str:
    return (SCEN / f"{name}.worksheet.md").read_text().split("\n")[2]


# ---------------------------------------------------------------------------
# Frozen scenarios
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", FROZEN)
def test_only_approved_worksheets_are_frozen(name):
    assert "APPROVED" in _worksheet_status(name)


@pytest.mark.parametrize("name", FROZEN)
def test_scenario_matches_hand_worksheet(name):
    spec, r = _load(name)
    exp = spec["expected"]
    for line, v in exp["page1"].items():
        assert r["page1"][line] == D(v), f"page 1 line {line}"
    for line, v in exp["schedule_k"].items():
        assert r["schedule_k"][line] == D(v), f"Schedule K line {line}"
    for key in ("qbi", "w2_wages", "ubia"):
        assert r["schedule_k_17d_199a"][key] == D(exp["k17d"][key])
    assert r["schedule_b"]["q11_total_receipts"] == D(exp["q11_total_receipts"])
    assert r["schedule_b"]["q11_answer_yes"] is exp["q11_answer_yes"]
    assert r["form_1125e_required"] is exp["form_1125e_required"]
    if "shareholders_during_year" in exp:
        assert r["shareholders_during_year"] == exp["shareholders_during_year"]
    by_nick = {k1["nickname"]: k1 for k1 in r["k1s"]}
    for nick, e in exp["k1"].items():
        k1 = by_nick[nick]
        for box in ("1", "4", "16C", "16D", "17A"):
            if box in e:
                assert k1["boxes"][box] == D(e[box]), f"{nick} box {box}"
        assert k1["boxes"]["17V"]["qbi"] == D(e["qbi"]) and k1["boxes"]["17V"]["w2_wages"] == D(e["w2_wages"])
        if "item_g" in e:
            assert str(k1["item_g_allocation_pct"]) == e["item_g"]
        if "item_h" in e:
            assert [k1["item_h_shares"]["beginning"], k1["item_h_shares"]["end"]] == [D(v) for v in e["item_h"]]
        if "item_d" in e:
            assert [k1["item_d_total_shares"]["beginning"], k1["item_d_total_shares"]["end"]] == \
                [D(v) for v in e["item_d"]]
        if "share_days" in e:
            assert k1["share_days"] == e["share_days"]


def test_schedule_l_asks_for_debt_due_within_one_year(home):
    # S5-like: total assets 352,000, so Schedule B Q11 cannot be Yes and Schedule L is required.
    eid = biz.upsert_business(EntityProfile(nickname="rental co", total_assets_end_of_year=D(352000)))["entity_id"]
    qs = biz.get_business_status()["businesses"][0]["open_questions"]
    assert any("line 17" in q and "within one year" in q and "line 20" in q for q in qs)
    biz.upsert_shareholder(eid, Shareholder(nickname="partner A", ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(50))]))
    biz.upsert_shareholder(eid, Shareholder(nickname="partner B", ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(50))]))
    biz.upsert_1120s_inputs(eid, Form1120SInputs(gross_receipts=D(40000)))
    r = biz.calculate_1120s_return(eid)["result"]
    assert r["schedule_b"]["q11_answer_yes"] is False
    assert any("line 17" in w and "within one year" in w for w in r["warnings"])
    small = biz.upsert_business(EntityProfile(nickname="small co", total_assets_end_of_year=D(1000)))
    assert not any("line 17" in q for q in small["open_questions"])


def test_s5_worksheet_splits_mortgage_between_lines_17_and_20():
    text = (SCEN / "S5_rental_activity.worksheet.md").read_text()
    assert "| 17 Mortgages, notes, bonds payable in less than 1 year | 6,000 | 6,000 |" in text
    assert "| 20 Mortgages, notes, bonds payable in 1 year or more | 194,000 | 188,000 |" in text


def test_s3_item_g_is_day_weighted_and_flagged_for_a_preparer():
    _, r = _load("S3_midyear_ownership_change")
    a, b = r["k1s"]
    # Weighting is approved; the printed decimals are not frozen, so check the exact fraction behind them.
    assert Fraction(a["share_days"], 36500) == Fraction(100 * 182 + 60 * 183, 100 * 365)
    assert a["item_g_allocation_pct"] == "79.9452" and b["item_g_allocation_pct"] == "20.0548"
    assert "confirm with a preparer" in a["item_g_note"] and "confirm with a preparer" in b["item_g_note"]
    _, r1 = _load("S1_simple_profitable")
    assert r1["k1s"][0]["item_g_note"] is None          # no change in ownership, no note


def test_s1_meals_split_and_reasonable_comp_not_triggered_when_wages_paid():
    _, r = _load("S1_simple_profitable")
    meals = [x for x in r["line20_statement"] if x["description"] == "business meals"][0]
    assert meals["entered"] == 3000 and meals["deducted"] == 1500
    assert not any("reasonable wages" in w for w in r["warnings"])


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------
def _check_invariants(r):
    p = r["page1"]
    assert p["1c"] == p["1a"] - p["1b"] and p["3"] == p["1c"] - p["2"] and p["6"] == p["3"] + p["4"] + p["5"]
    assert p["21"] == sum(p[str(n)] for n in range(7, 21)) and p["22"] == p["6"] - p["21"]
    assert p["23c"] == p["23a"] + p["23b"] and p["24z"] == p["24a"] + p["24b"] + p["24c"] + p["24d"]
    assert not (p["26"] and p["27"])
    k = r["schedule_k"]
    assert k["1"] == p["22"]
    assert k["18"] == (sum(k[n] for n in ("1", "2", "3c", "4", "5a", "6", "7", "8a", "9", "10"))
                       - sum(k[n] for n in ("11", "12a", "12b", "12c", "12d", "12e")) - k["16f"])
    pairs = {"1": "1", "2": "2", "3": "3c", "4": "4", "5a": "5a", "5b": "5b", "6": "6", "7": "7", "8a": "8a",
             "16C": "16c", "16D": "16d", "17A": "17a"}
    for box, line in pairs.items():
        assert sum(k1["boxes"][box] for k1 in r["k1s"]) == k[line], f"K-1 box {box} does not add up to K {line}"
    for key in ("qbi", "w2_wages", "ubia"):
        assert sum(k1["boxes"]["17V"][key] for k1 in r["k1s"]) == r["schedule_k_17d_199a"][key]
    for k1 in r["k1s"]:
        assert abs(k1["boxes"]["5b"]) <= abs(k1["boxes"]["5a"])


@pytest.mark.parametrize("name", FROZEN)
def test_invariants_hold_on_scenarios(name):
    _check_invariants(_load(name)[1])


@pytest.mark.parametrize("seed", range(40))
def test_invariants_hold_on_random_returns(seed):
    rnd = random.Random(seed)
    n = rnd.randint(1, 5)
    total = rnd.choice([3, 7, 100, 999])
    shares = [1] * n
    for _ in range(total - n):
        shares[rnd.randrange(n)] += 1
    sh = [Shareholder(nickname=f"owner {chr(65 + i)}", distributions_received=D(rnd.randint(0, 50000)),
                      ownership_periods=[OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31),
                                                         shares=D(s))]) for i, s in enumerate(shares)]
    div = rnd.randint(0, 9999)
    x = Form1120SInputs(gross_receipts=D(rnd.randint(0, 900000)), officer_compensation=D(rnd.randint(0, 200000)),
                        rents=D(rnd.randint(0, 99999)), interest_income=D(rnd.randint(0, 9999)),
                        ordinary_dividends=D(div), qualified_dividends=D(rnd.randint(0, div)),
                        royalties=D(rnd.randint(0, 999)),
                        other_deductions=[{"description": "meals", "amount": rnd.randint(0, 9999),
                                           "category": "meals"}])
    st = BusinessReturnState(profile=EntityProfile(nickname="random co", total_assets_end_of_year=D(1000)),
                             shareholders=sh, inputs_1120s=x)
    r = compute_1120s(st, RULES)
    _check_invariants(r)
    assert compute_1120s(st, RULES) == r                       # deterministic


# ---------------------------------------------------------------------------
# Allocation and the tie-break
# ---------------------------------------------------------------------------
def _own(*shares, tax_year=2026):
    return ownership([Shareholder(nickname=f"s {chr(97 + i)}", ownership_periods=[
        OwnershipPeriod(start=date(tax_year, 1, 1), end=date(tax_year, 12, 31), shares=D(s))])
        for i, s in enumerate(shares)], tax_year)


def test_exactly_equal_remainders_go_to_shareholder_added_first():
    own = _own(1, 1, 1)                       # thirds: every remainder is exactly 1/3
    ids = own.shareholder_ids
    assert [allocate(D(100), own)[i] for i in ids] == [34, 33, 33]
    assert [allocate(D(101), own)[i] for i in ids] == [34, 34, 33]
    assert [allocate(D(-100), own)[i] for i in ids] == [-34, -33, -33]   # sign kept, same order
    two = _own(1, 1)
    assert [allocate(D(1), two)[i] for i in two.shareholder_ids] == [1, 0]


def test_tie_break_follows_list_order_not_ids():
    a = Shareholder(id="sh-zzzz", nickname="added first", ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(1))])
    b = Shareholder(id="sh-aaaa", nickname="added second", ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(1))])
    out = allocate(D(1), ownership([a, b], 2026))
    assert out == {"sh-zzzz": D(1), "sh-aaaa": D(0)}


def test_largest_remainder_beats_list_order():
    own = _own(1, 3)                          # 25% / 75%: 2 -> 0.5 / 1.5, tie; 3 -> 0.75 / 2.25
    ids = own.shareholder_ids
    assert [allocate(D(3), own)[i] for i in ids] == [1, 2]                # 0.75 beats 0.25
    assert [allocate(D(2), own)[i] for i in ids] == [1, 1]                # exact tie at 0.5: first listed


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------
def test_gaps_and_overlaps_in_shares_outstanding_are_refused():
    gap = [Shareholder(nickname="A", ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 6, 30), shares=D(100))])]
    with pytest.raises(OutOfScope, match="same on every day"):
        ownership(gap, 2026)
    issued = [Shareholder(nickname="A", ownership_periods=[
                  OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(100))]),
              Shareholder(nickname="B", ownership_periods=[
                  OwnershipPeriod(start=date(2026, 7, 1), end=date(2026, 12, 31), shares=D(10))])]
    with pytest.raises(OutOfScope, match="2026-07-01"):
        ownership(issued, 2026)


def test_whole_dollars_and_qualified_dividend_checks():
    with pytest.raises(ValueError):
        Form1120SInputs(gross_receipts=D("100.50"))
    with pytest.raises(ValueError):
        Form1120SInputs(ordinary_dividends=D(10), qualified_dividends=D(11))


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    return tmp_path / "ArcaTax"


def test_server_round_trip_matches_s2(home):
    spec = yaml.safe_load((SCEN / "S2_loss_year.yaml").read_text())
    eid = biz.upsert_business(EntityProfile(**spec["profile"]))["entity_id"]
    assert biz.calculate_1120s_return(eid)["ok"] is False                 # no shareholders yet: refused, plainly
    for sh in spec["shareholders"]:
        biz.upsert_shareholder(eid, Shareholder(**sh))
    biz.upsert_1120s_inputs(eid, Form1120SInputs(**spec["inputs"]))
    out = biz.calculate_1120s_return(eid)
    assert out["ok"] is True
    assert out["result"]["page1"]["22"] == -21357
    assert [k["boxes"]["1"] for k in out["result"]["k1s"]] == [-12814, -8543]


def test_reasonable_comp_reminder_when_no_wages_but_distributions(home):
    st = BusinessReturnState(
        profile=EntityProfile(nickname="x co", total_assets_end_of_year=D(1)),
        shareholders=[Shareholder(nickname="me", works_in_business=True, distributions_received=D(1000),
                                  ownership_periods=[OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31),
                                                                     shares=D(1))])],
        inputs_1120s=Form1120SInputs(gross_receipts=D(5000)))
    r = compute_1120s(st, RULES)
    assert any("reasonable wages" in w for w in r["warnings"]) and r["page1"]["22"] == 5000   # reminder only
