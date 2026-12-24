"""Form 1065 against the owner-approved worksheets P1-P6 (tests/scenarios/business/1065). Synthetic data only."""

import random
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from arcatax.business.engine_1065 import REFUSALS, compute_1065, open_questions
from arcatax.business.engine_1120s import NeedsAnswer, OutOfScope
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import BusinessReturnState, EntityProfile, Form1065Inputs, Partner

RULES = load_business_rules(2026, "form_1065")
SCEN = Path(__file__).parent / "scenarios" / "business" / "1065"
NAMES = ["P1_equal_members", "P2_guaranteed_payment", "P3_loss_limited_partner", "P4_partner_joins", "P5_rental"]


def spec(name):
    return yaml.safe_load((SCEN / f"{name}.yaml").read_text())


def state(sp):
    return BusinessReturnState(profile=EntityProfile(**sp["profile"]), partners=[Partner(**p) for p in sp["partners"]],
                               inputs_1065=Form1065Inputs(**sp["inputs"]))


def run(sp):
    return compute_1065(state(sp), RULES)


def check(actual, expected, where):
    for line, v in expected.items():
        assert actual[line] == D(v), f"{where} line {line}"


def test_worksheets_approved():
    assert "APPROVED by the owner" in (SCEN / "WORKSHEETS.md").read_text().split("\n")[2]


@pytest.mark.parametrize("name", NAMES)
def test_scenario_matches_worksheet(name):
    sp = spec(name)
    e, r = sp["expected"], run(sp)
    check(r["page1"], e["page1"], "page 1")
    check(r["schedule_k"], e["schedule_k"], "Schedule K")
    check(r["schedule_k_20c_199a"], e["k199a"], "199A")
    check(r["self_employment_worksheet"], e.get("self_employment", {}), "self-employment")
    assert r["analysis"]["1"] == e["analysis"]
    for line, cols in e.get("analysis_2", {}).items():
        check(r["analysis"][line], cols, f"analysis {line}")
    if "q4_receipts" in e:
        assert r["schedule_b"]["q4_total_receipts"] == e["q4_receipts"]
    assert r["schedule_b"]["q4_answer_yes"] is e["q4"]
    assert [b["nickname"] for b in r["schedule_b1"]] == e["b1"] and r["schedule_b"]["q2b"] is bool(e["b1"])
    assert r["item_i_number_of_k1s"] == e.get("number_of_k1s", 2)
    for part in ("schedule_m1", "schedule_m2"):
        if part in e:
            check(r[part], e[part], part)
        else:
            assert r[part] is None                              # question 4 is Yes
    for when, total in e.get("schedule_l", {}).items():
        assert r["schedule_l"][when]["14"] == r["schedule_l"][when]["22"] == total
    for k1 in r["k1s"]:
        x = dict(e["k1"][k1["nickname"]])
        for key in ("qbi", "w2_wages", "ubia"):
            if key in x:
                assert k1["boxes"]["20Z"][key] == x.pop(key)
        if j := x.pop("item_j", None):
            got = k1["item_j"]
            for kind in ("profit", "loss", "capital"):
                assert [got["beginning"][kind], got["ending"][kind]] == j[:2]
            assert got["decrease_due_to"] == j[2]
        if cap := x.pop("item_l", None):
            assert [k1["item_l"][c] for c in ("beginning", "contributed", "net_income", "distributions", "ending")] == cap
        else:
            assert k1["item_l"] is None
        check(k1["boxes"], x, k1["nickname"])
    assert not [w for w in r["warnings"] if "does not" in w or "differ" in w]
    invariants(r)


def invariants(r):
    p, k = r["page1"], r["schedule_k"]
    assert p["23"] == p["8"] - p["22"] == k["1"]
    for box, line in {"1": "1", "2": "2", "4a": "4a", "4b": "4b", "4c": "4c", "5": "5", "6a": "6a", "6b": "6b", "7": "7", "8": "8",
                      "9a": "9a", "13A": "13a", "14A": "14a", "18C": "18c", "19A": "19a", "20A": "20a"}.items():
        assert sum(x["boxes"][box] for x in r["k1s"]) == k[line], f"box {box}"
    for key in ("qbi", "w2_wages", "ubia"):
        assert sum(x["boxes"]["20Z"][key] for x in r["k1s"]) == r["schedule_k_20c_199a"][key]
    a = r["analysis"]
    assert a["1"] == sum(a[n][c] for n in ("2a", "2b") for c in ("active", "passive"))
    if r["schedule_m2"]:
        assert r["schedule_m2"]["9"] == sum(x["item_l"]["ending"] for x in r["k1s"])


@pytest.mark.parametrize("seed", range(40))
def test_invariants_hold_on_random_returns(seed):
    rnd = random.Random(seed)
    sp = spec("P2_guaranteed_payment")
    cuts = sorted(rnd.sample(range(1, 1000), 2))
    shares = [cuts[0], cuts[1] - cuts[0], 1000 - cuts[1]]
    sp["partners"] = [{**sp["partners"][0], "nickname": f"partner {'ABC'[i]}", "beginning_capital": rnd.randint(-9999, 99999),
                       "guaranteed_payments_services": rnd.randint(0, 9999), "guaranteed_payments_capital": rnd.randint(0, 999),
                       "cash_distributions": rnd.randint(0, 9999), "cash_contributed": rnd.randint(0, 999),
                       "periods": [{"start": "2026-01-01", "end": "2026-12-31", "profit_and_loss_share": f"{s}/1000",
                                    "capital_share": f"{s}/1000"}]} for i, s in enumerate(shares)]
    div = rnd.randint(0, 9999)
    sp["inputs"].update(gross_receipts=rnd.randint(250000, 900000), interest_income=rnd.randint(0, 999), ordinary_dividends=div,
                        qualified_dividends=rnd.randint(0, div), royalties=rnd.randint(0, 999),
                        cash_contributions_to_charity=rnd.randint(0, 999))
    st = state(sp)
    r = compute_1065(st, RULES)
    invariants(r)
    assert compute_1065(st, RULES) == r                         # deterministic


# ---------------------------------------------------------------------------
# P6: refusals and questions
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("field, key", [
    ("has_special_allocations", "special"), ("property_contributed_or_distributed", "property"),
    ("has_section_754_or_basis_adjustment", "754"), ("owns_partnership_interest", "tiered"),
    ("has_other_unsupported_items", "other"), ("paid_partner_benefits", "benefits")])
def test_unsupported_answers_are_refused_and_silence_is_a_question(field, key):
    sp = spec("P1_equal_members")
    sp["inputs"][field] = True
    with pytest.raises(OutOfScope) as e:
        run(sp)
    assert str(e.value) == REFUSALS[key]
    sp["inputs"][field] = None
    with pytest.raises(NeedsAnswer):
        run(sp)


def test_ownership_change_needs_the_written_agreement_and_no_capital_sale():
    sp = spec("P4_partner_joins")
    sp["inputs"]["partners_agreed_to_proration"] = False
    with pytest.raises(OutOfScope, match="written agreement"):
        run(sp)
    sp["inputs"]["partners_agreed_to_proration"] = None
    with pytest.raises(NeedsAnswer, match="dated, written agreement"):
        run(sp)
    sp["inputs"].update(partners_agreed_to_proration=True, capital_sales=[
        {"description": "stock", "date_acquired": "2025-01-01", "date_sold": "2026-03-01", "proceeds": 10, "cost": 5,
         "form_1099b": True, "used_in_business": False}])
    with pytest.raises(OutOfScope, match="extraordinary"):
        run(sp)


def test_limited_llc_member_who_works_is_refused():
    sp = spec("P1_equal_members")
    sp["partners"][1]["partner_class"] = "limited_partner_or_other_llc_member"
    with pytest.raises(OutOfScope, match="unsettled"):
        run(sp)
    sp["partners"][1]["works_in_business"] = False
    r = run(sp)
    assert r["k1s"][1]["boxes"]["14A"] == 0 and r["schedule_k"]["14a"] == 61720
    sp["partners"][1]["guaranteed_payments_services"] = 100           # paid for work, whatever the other answer says
    with pytest.raises(OutOfScope, match="unsettled"):
        run(sp)


def test_partner_types_fiscal_year_m3_and_rentals_with_services_are_refused():
    sp = spec("P1_equal_members")
    sp["partners"][0]["is_individual_us_person"] = False
    with pytest.raises(OutOfScope, match="not an individual US person"):
        run(sp)
    for change in ({"calendar_year": False}, {"files_schedule_m3": True}, {"total_assets_end_of_year": 10000000}):
        sp = spec("P1_equal_members")
        sp["profile"].update(change)
        with pytest.raises(OutOfScope):
            run(sp)
    sp = spec("P5_rental")
    sp["inputs"]["rental_dealer_or_services"] = True
    with pytest.raises(OutOfScope, match="self-employment"):
        run(sp)
    sp = spec("P5_rental")
    sp["partners"][0]["guaranteed_payments_services"] = 100
    with pytest.raises(OutOfScope, match="only activity is rental"):
        run(sp)


def test_shares_must_total_100_percent_every_day():
    sp = spec("P1_equal_members")
    sp["partners"][1]["periods"][0]["capital_share"] = "40"
    with pytest.raises(NeedsAnswer, match="capital shares add up to 90%"):
        run(sp)
    sp = spec("P4_partner_joins")
    sp["partners"][2]["periods"][0]["start"] = "2026-07-01"           # one day too early
    with pytest.raises(NeedsAnswer, match="120% on 2026-07-01"):
        run(sp)
    with pytest.raises(ValidationError):
        Partner(nickname="x", periods=[{"start": "2026-01-01", "end": "2026-12-31", "profit_and_loss_share": "101",
                                        "capital_share": "50"}])


def test_exact_thirds_add_up_and_ties_go_to_the_partner_added_first():
    sp = spec("P1_equal_members")
    base = sp["partners"][0]
    sp["partners"] = [{**base, "nickname": f"partner {c}", "periods": [
        {"start": "2026-01-01", "end": "2026-12-31", "profit_and_loss_share": "1/3", "capital_share": "1/3"}]} for c in "ABC"]
    sp["inputs"]["interest_income"] = 100
    assert [k["boxes"]["5"] for k in run(sp)["k1s"]] == [34, 33, 33]


def test_buyer_takes_over_the_sellers_capital():
    sp = spec("P4_partner_joins")
    a, b, c = sp["partners"]
    b["periods"][1].update(profit_and_loss_share="50", capital_share="50")
    a["periods"].pop()
    a.update(capital_transferred=-21000, cash_distributions=0)
    c["periods"][0].update(profit_and_loss_share="50", capital_share="50")
    c.update(capital_transferred=21000, cash_contributed=0)
    with pytest.raises(NeedsAnswer, match="taxable sale"):
        run(sp)
    a["interest_decrease_was_sale"] = True
    r = run(sp)
    assert r["k1s"][0]["final_k1"] and r["k1s"][0]["item_j"]["decrease_due_to"] == "sale"
    assert r["k1s"][1]["item_j"]["decrease_due_to"] is None
    assert r["k1s"][2]["item_l"]["beginning"] == 0 and r["k1s"][2]["item_l"]["other"] == 21000
    assert any("left during the year" in w for w in r["warnings"])
    invariants(r)
    c["capital_transferred"] = 20000
    with pytest.raises(NeedsAnswer, match="net to zero"):
        run(sp)


def test_question_4_depends_on_the_k1s_being_on_time():
    sp = spec("P1_equal_members")
    sp["inputs"]["k1s_on_time"] = False
    r = run(sp)
    assert r["schedule_b"]["q4_answer_yes"] is False
    assert any("ending tax-basis capital" in w for w in r["warnings"]) and any("Schedules L and M-1" in w for w in r["warnings"])


def test_debt_shares_are_checked_against_the_balance_sheet():
    sp = spec("P2_guaranteed_payment")
    for p, amount in zip(sp["partners"], (16200, 10800)):
        p["liabilities_end"] = {"recourse": amount}
    assert not any("debts" in w for w in run(sp)["warnings"])
    sp["partners"][0]["liabilities_end"]["recourse"] = 1
    assert any("attach a reconciliation" in w for w in run(sp)["warnings"])


def test_empty_return_lists_its_questions():
    qs = open_questions(BusinessReturnState(profile=EntityProfile(nickname="new co", entity_type="partnership")))
    assert len(qs) == 8 and any("partners" in q for q in qs)
