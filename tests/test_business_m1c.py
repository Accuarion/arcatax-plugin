"""M1-c: Form 8825, Schedule D lines 1a/8a, Schedules L and M-1, and item G as a string, against the owner-approved
scenarios S5, S6, S9 and S10. Schedule M-2 and Form 8949 are tested in test_business_m2_8949.py."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from arcatax.business import mcp_server as biz
from arcatax.business.engine_1120s import OutOfScope, _long_term, compute_1120s
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    BusinessReturnState,
    CapitalSale,
    EntityProfile,
    Form1120SInputs,
    OwnershipPeriod,
    ScheduleLColumn,
    Shareholder,
)

RULES = load_business_rules(2026, "form_1120s")
SCEN = Path(__file__).parent / "scenarios" / "business" / "1120s"


def _state(spec) -> BusinessReturnState:
    return BusinessReturnState(profile=EntityProfile(**spec["profile"]),
                               shareholders=[Shareholder(**sh) for sh in spec["shareholders"]],
                               inputs_1120s=Form1120SInputs(**spec["inputs"]))


def _run(name):
    spec = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    return spec["expected"], compute_1120s(_state(spec), RULES)


@pytest.mark.parametrize("name", ["S5_rental_activity", "S6_capital_gain", "S9_net_negative_adjustment",
                                  "S10_form_8949_path"])
def test_worksheet_is_approved(name):
    assert "APPROVED" in (SCEN / f"{name}.worksheet.md").read_text().split("\n")[2]


@pytest.mark.parametrize("name", ["S5_rental_activity", "S6_capital_gain", "S9_net_negative_adjustment",
                                  "S10_form_8949_path"])
def test_common_lines_match_worksheet(name):
    exp, r = _run(name)
    for line, v in exp["page1"].items():
        assert r["page1"][line] == D(v), f"page 1 line {line}"
    for line, v in exp["schedule_k"].items():
        assert r["schedule_k"][line] == D(v), f"K line {line}"
    for key, v in exp["k17d"].items():
        assert r["schedule_k_17d_199a"][key] == D(v)
    assert r["schedule_b"]["q11_total_receipts"] == D(exp["q11_total_receipts"])
    assert r["schedule_b"]["q11_answer_yes"] is exp["q11_answer_yes"]
    assert r["form_1125e_required"] is exp["form_1125e_required"]
    by = {k1["nickname"]: k1 for k1 in r["k1s"]}
    for nick, e in exp["k1"].items():
        for box in ("1", "2", "5a", "5b", "7", "8a", "16D", "17A"):
            if box in e:
                assert by[nick]["boxes"][box] == D(e[box]), f"{nick} box {box}"
        assert by[nick]["boxes"]["17V"]["qbi"] == D(e["qbi"])
        assert by[nick]["boxes"]["17V"]["w2_wages"] == D(e["w2_wages"])
        assert by[nick]["item_g_allocation_pct"] == e["item_g"]
    for box, line in {"1": "1", "2": "2", "5a": "5a", "7": "7", "8a": "8a", "16D": "16d"}.items():
        assert sum(k1["boxes"][box] for k1 in r["k1s"]) == r["schedule_k"][line]


def test_s5_form_8825_schedule_l_and_m1():
    exp, r = _run("S5_rental_activity")
    prop = r["form_8825"]["properties"][0]
    for line, v in exp["form_8825"].items():
        actual = r["form_8825"][line] if line in ("20a", "20b", "23") else prop["lines"][line]
        assert actual == D(v), f"8825 line {line}"
    assert r["form_8825"]["23"] == r["schedule_k"]["2"]                   # 8825 line 23 -> K line 2
    assert "does not store" in prop["address"]                            # address never stored
    for when in ("beginning", "end"):
        for line, v in exp["schedule_l"][when].items():
            assert r["schedule_l"][when][line] == D(v), f"L {when} {line}"
        assert r["schedule_l"][when]["15"] == r["schedule_l"][when]["27"]
    for line, v in exp["schedule_m1"].items():
        assert r["schedule_m1"][line] == D(v), f"M-1 line {line}"
    assert r["schedule_m1"]["8"] == r["schedule_k"]["18"]
    assert not any("does not balance" in w or "does not equal" in w for w in r["warnings"])


def test_s6_schedule_d_lines_1a_8a():
    exp, r = _run("S6_capital_gain")
    sd = r["schedule_d"]
    for key, v in exp["schedule_d"].items():
        if "_" in key:
            line, col = key.split("_")
            assert sd["lines"][line][col] == D(v), key
        else:
            assert sd[key] == D(v), key
    assert sd["7"] == r["schedule_k"]["7"] and sd["15"] == r["schedule_k"]["8a"]
    assert r["schedule_l"] is None and r["schedule_m1"] is None           # Q11 Yes


# ---------------------------------------------------------------------------
# Item G is always a 4-decimal string
# ---------------------------------------------------------------------------
def _holders(*shares):
    return [Shareholder(nickname=f"holder {chr(65 + i)}", ownership_periods=[
        OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 12, 31), shares=D(s))]) for i, s in enumerate(shares)]


def test_item_g_is_a_four_decimal_string_for_every_holder(tmp_path, monkeypatch):
    st = BusinessReturnState(profile=EntityProfile(nickname="g co", total_assets_end_of_year=D(1)),
                             shareholders=_holders(24, 76), inputs_1120s=Form1120SInputs(gross_receipts=D(100)))
    r = compute_1120s(st, RULES)
    assert [k["item_g_allocation_pct"] for k in r["k1s"]] == ["24.0000", "76.0000"]
    # and through the server's JSON output, where a whole number must not collapse to an int
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    eid = biz.upsert_business(EntityProfile(nickname="g co", total_assets_end_of_year=D(1)))["entity_id"]
    for sh in _holders(24, 76):
        biz.upsert_shareholder(eid, sh)
    out = biz.calculate_1120s_return(eid)["result"]
    assert [k["item_g_allocation_pct"] for k in out["k1s"]] == ["24.0000", "76.0000"]
    one = BusinessReturnState(profile=EntityProfile(nickname="solo", total_assets_end_of_year=D(1)),
                              shareholders=_holders(1))
    assert compute_1120s(one, RULES)["k1s"][0]["item_g_allocation_pct"] == "100.0000"


# ---------------------------------------------------------------------------
# Schedule D routing and holding period
# ---------------------------------------------------------------------------
def _sale(**kw):
    base = dict(description="stock", date_acquired=date(2025, 3, 1), date_sold=date(2026, 3, 1), proceeds=D(10),
                cost=D(5), form_1099b=True, basis_reported_to_irs=True)
    return CapitalSale(**{**base, **kw})


def test_holding_period_more_than_one_year():
    assert _long_term(_sale(date_sold=date(2026, 3, 1))) is False       # exactly one year: short-term
    assert _long_term(_sale(date_sold=date(2026, 3, 2))) is True
    assert _long_term(_sale(date_acquired=date(2024, 2, 29), date_sold=date(2025, 2, 28))) is False
    assert _long_term(_sale(date_acquired=date(2024, 2, 29), date_sold=date(2025, 3, 1))) is True


# ---------------------------------------------------------------------------
# Schedule L and M-1 checks
# ---------------------------------------------------------------------------
def test_unbalanced_schedule_l_and_m1_mismatch_are_reported():
    spec = yaml.safe_load((SCEN / "S5_rental_activity.yaml").read_text())
    spec["inputs"]["schedule_l_end"]["lines"]["1"] = 36000                 # cash off by 1,000
    spec["inputs"]["books"]["net_income_per_books"] = 37000
    r = compute_1120s(_state(spec), RULES)
    assert any("does not balance at the end" in w for w in r["warnings"])
    assert any("does not equal Schedule K line 18" in w for w in r["warnings"])


def test_schedule_l_rejects_unknown_lines_and_negative_contra():
    with pytest.raises(ValueError):
        ScheduleLColumn(lines={"15": D(1)})                                # computed total, not an input
    with pytest.raises(ValueError):
        ScheduleLColumn(lines={"10b": D(-5)})


def test_q11_no_without_balance_sheet_asks_for_it():
    spec = yaml.safe_load((SCEN / "S5_rental_activity.yaml").read_text())
    for key in ("schedule_l_beginning", "schedule_l_end", "books"):
        del spec["inputs"][key]
    r = compute_1120s(_state(spec), RULES)
    assert r["schedule_l"] is None and any("line 17" in w for w in r["warnings"])
