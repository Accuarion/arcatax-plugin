"""M1-e: a K-1 finished in the business return, carried into the Form 1040. Made-up data only."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from arcatax.business import mcp_server as biz
from arcatax.business.schema import BusinessReturnState, load_entity, save_entity
from arcatax.core.k1_handoff import handoff_dir
from arcatax.core.paths import user_data_dir
from arcatax.core.privacy import contains_sensitive
from arcatax.personal import mcp_server as me
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import ScheduleK1_1120S, TaxpayerProfile, TaxReturnState, load_state

SCEN = Path(__file__).parent / "scenarios" / "business" / "1120s"


def _business(name):
    d = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    s = BusinessReturnState.model_validate(
        {"profile": d["profile"], "shareholders": d["shareholders"], "inputs_1120s": d["inputs"]})
    save_entity(s)
    return s, d


def _import(s, i=0, basis=None, participates=True, **kw):
    f = biz.finalize_k1(s.entity_id, s.shareholders[i].id, confirmed_by_user=True)
    assert f["ok"], f
    st = me.stage_k1_handoff(f["handoff_id"])
    assert st["ok"] and st["status"] == "not_saved_yet", st
    return f, st, me.confirm_k1_handoff(f["handoff_id"], materially_participates=participates, confirmed_by_user=True,
                                        stock_basis_start_of_year=basis, **kw)


def _typed(box, basis, **kw):
    g = lambda n: D(box.get(n, 0))
    return ScheduleK1_1120S(
        entity_nickname="typed", box1_ordinary_business_income=g("1"), box2_net_rental_real_estate=g("2"),
        box4_interest=g("4"), box5a_ordinary_dividends=g("5a"), box5b_qualified_dividends=g("5b"),
        box7_net_short_term_gain=g("7"), box8a_net_long_term_gain=g("8a"), box16d_distributions=g("16D"),
        w2_wages=g("w2_wages"), stock_basis_start_of_year=basis, **kw)


@pytest.mark.parametrize("name,basis", [("S2_loss_year", 5000), ("S4_distributions_over_basis", 15000),
                                        ("S5_rental_activity", 100000), ("S6_capital_gain", 100000)])
def test_round_trip_equals_typing_the_k1_by_hand(name, basis):
    s, d = _business(name)
    _, _, out = _import(s, basis=basis)
    assert out["ok"], out
    state = load_state()
    state.profile = TaxpayerProfile(filing_status="single", taxpayer_birth_year=1980)
    box = next(iter(d["expected"]["k1"].values()))
    by_hand = TaxReturnState(profile=state.profile, k1_1120s=[_typed(
        box, D(basis), qbi_override=D(box["qbi"]),
        qbi_from_rentals=state.k1_1120s[0].qbi_from_rentals, is_sstb=state.k1_1120s[0].is_sstb)])
    a, b = (compute_return(x) for x in (state, by_hand))
    for r in (a, b):                                   # labels differ on purpose; every number must not
        r.pop("warnings")
        q = r.get("form_8995") or {}
        for row in q.get("businesses", []) + q.get("all_businesses", []):
            row.pop("business")
    assert a == b


def test_suspended_loss_stays_out_of_qbi():
    """S2: loss 12,814; basis 5,000 + 300 interest allows 5,300. QBI is (5,300), not (12,814) (Reg. 1.199A-3(b)(1)(iv))."""
    s, _ = _business("S2_loss_year")
    _import(s, basis=5000)
    state = load_state()
    state.profile = TaxpayerProfile(filing_status="single", taxpayer_birth_year=1980)
    state.k1_1120s.append(ScheduleK1_1120S(entity_nickname="other co", box1_ordinary_business_income=D(20000)))
    (row,) = compute_return(state)["form_8995"]["businesses"]
    assert row["qbi"] == 20000 - 5300


def test_rental_qbi_is_not_cut_by_the_box_1_limit():
    k = ScheduleK1_1120S(entity_nickname="a", box1_ordinary_business_income=D(-20000), box2_net_rental_real_estate=D(5000),
                         stock_basis_start_of_year=D(0), qbi_override=D(-15000), qbi_from_rentals=D(5000))
    other = ScheduleK1_1120S(entity_nickname="b", box1_ordinary_business_income=D(30000))
    r = compute_return(TaxReturnState(profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1980),
                                      k1_1120s=[k, other]))
    assert sum(b["qbi"] for b in r["form_8995"]["businesses"]) == 30000    # (5,000) allowed loss + 5,000 rental = 0


def test_nothing_is_saved_without_confirmation():
    s, _ = _business("S2_loss_year")
    sid = s.shareholders[0].id
    assert biz.finalize_k1(s.entity_id, sid)["status"] == "needs_user_confirmation" and not handoff_dir().exists()
    hid = biz.finalize_k1(s.entity_id, sid, confirmed_by_user=True)["handoff_id"]
    assert me.confirm_k1_handoff(hid, True, confirmed_by_user=True)["ok"] is False        # not staged
    me.stage_k1_handoff(hid)
    assert me.confirm_k1_handoff(hid, True)["status"] == "needs_user_confirmation"
    assert load_state().k1_1120s == []
    assert me.discard_pending(hid)["discarded"] is True


def test_reimport_replaces_keeps_basis_and_staleness_is_reported():
    s, _ = _business("S2_loss_year")
    first, _, _ = _import(s, basis=5000)
    assert me.list_k1_handoffs()["k1s"][0]["already_imported"] is True
    assert not any("changed on the business side" in q for q in me.get_return_status()["open_questions"])
    s = load_entity(s.entity_id)
    s.inputs_1120s.rents = D(20000)
    save_entity(s)
    second = biz.finalize_k1(s.entity_id, s.shareholders[0].id, confirmed_by_user=True)
    assert second["handoff_id"] != first["handoff_id"]
    assert any("changed on the business side" in q for q in me.get_return_status()["open_questions"])
    assert load_state().k1_1120s[0].box1_ordinary_business_income == -12814               # no silent update
    assert me.stage_k1_handoff(first["handoff_id"])["ok"] is False                        # old version refused
    _, _, out = _import(s)
    (k,) = load_state().k1_1120s
    assert out["replaced_existing"] and k.stock_basis_start_of_year == 5000 and k.box1_ordinary_business_income > -12814
    assert len(me.list_k1_handoffs()["k1s"]) == 1


def test_same_inputs_give_the_same_handoff():
    s, _ = _business("S2_loss_year")
    a, b = (biz.finalize_k1(s.entity_id, s.shareholders[0].id, confirmed_by_user=True)["handoff_id"] for _ in "ab")
    assert a == b and len(list(handoff_dir().glob("*.json"))) == 1


def test_typed_k1_with_the_same_nickname_is_not_counted_twice():
    s, _ = _business("S2_loss_year")
    me.upsert_k1_1120s(ScheduleK1_1120S(id="typed-one", entity_nickname="Two Partners Co",
                                        stock_basis_start_of_year=D(900)))
    f, _, out = _import(s)
    assert out["status"] == "needs_answer" and out["existing_record_id"] == "typed-one"
    assert len(load_state().k1_1120s) == 1
    out = me.confirm_k1_handoff(f["handoff_id"], True, confirmed_by_user=True, replace_record_id="typed-one")
    (k,) = load_state().k1_1120s
    assert out["ok"] and k.id != "typed-one" and k.stock_basis_start_of_year == 900


def test_boxes_that_cannot_be_imported_are_listed():
    s, _ = _business("S1_simple_profitable")
    _, st, out = _import(s)
    assert "17A" in {x["box"] for x in st["cannot_be_imported"]} == {x["box"] for x in out["not_imported"]}
    assert "box16c_nondeductible" in st["will_be_imported"]      # lowers stock basis (Form 7203 line 8a)


def test_unanswered_inventory_question_blocks_the_k1():
    s, _ = _business("S2_loss_year")
    s.inputs_1120s.sells_products_or_holds_inventory = None
    save_entity(s)
    out = biz.finalize_k1(s.entity_id, s.shareholders[0].id, confirmed_by_user=True)
    assert "not final" in out["out_of_scope"] and not handoff_dir().exists()


def test_handoff_is_private_and_has_no_identifiers():
    s, _ = _business("S5_rental_activity")
    f, st, out = _import(s)
    (p,) = handoff_dir().glob("*.json")
    data = json.loads(p.read_text())
    assert not contains_sensitive(data) and not contains_sensitive([st, out])
    assert (p.stat().st_mode & 0o077) == 0 and (p.parent.stat().st_mode & 0o077) == 0
    assert "[redacted]" not in json.dumps([f, st, out])
    assert not list((user_data_dir() / "pending").glob("*.json"))


@pytest.mark.parametrize("bad", ["../../etc/passwd", "k1s-nope", ""])
def test_unknown_or_hostile_ids_are_refused(bad):
    assert me.stage_k1_handoff(bad)["ok"] is False


def test_removing_the_k1_forgets_the_import_and_business_purge_removes_handoffs():
    s, _ = _business("S2_loss_year")
    _import(s)
    me.remove_document(load_state().k1_1120s[0].id)
    assert load_state().k1_imports == {}
    biz.purge_business_data("DELETE ARCATAX BUSINESS DATA")
    assert me.list_k1_handoffs()["k1s"] == []


def test_property_cost_for_qbi_reaches_every_k1_and_the_1040():
    s, _ = _business("S2_loss_year")
    s.inputs_1120s.ubia_for_199a = D(100001)
    save_entity(s)
    _, st, _ = _import(s)
    assert st["section_199a"]["ubia"] == 60001 and load_state().k1_1120s[0].ubia == 60001    # 60/40, spare dollar to A
