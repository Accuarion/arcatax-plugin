"""Optional intake checklist (rules/2026/checklist.yaml). Synthetic data only.

The checklist is advice: it decides what to suggest, never a number on the return, and never blocks a tool."""

import asyncio
import json
import re
from decimal import Decimal as D

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from arcatax.personal import checklist as cl
from arcatax.personal import mcp_server as m
from arcatax.personal.engine import compute_return, get_missing_or_clarifying_questions, to_jsonable
from arcatax.personal.schema import (
    FilingStatus,
    Form1099B,
    PriorYearAnswers,
    TaxReturnState,
    W2Document,
    load_state,
    save_state,
)

YEAR = 2026
ANSWER_IDS = set(PriorYearAnswers.model_fields)


def _tools() -> set[str]:
    async def go():
        async with create_connected_server_and_client_session(m.mcp._mcp_server) as c:
            return {t.name for t in (await c.list_tools()).tools}
    return asyncio.run(go())


def _conditions(cond):
    if isinstance(cond, str):
        return
    if "all" in cond or "any" in cond:
        for c in cond.get("all", []) + cond.get("any", []):
            yield from _conditions(c)
    else:
        yield cond


def _status(result) -> dict[str, str]:
    return {i["id"]: i["status"] for i in result["items"]}


def w2(**kw) -> W2Document:
    base = dict(employer_name="Jane Testwell job", box1_wages=D("50000.00"), box2_federal_withheld=D("5000.00"),
                box3_ss_wages=D("50000.00"), box4_ss_withheld=D("3100.00"), box5_medicare_wages=D("50000.00"),
                box6_medicare_withheld=D("725.00"))
    base.update(kw)
    return W2Document(**base)


def profiled() -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.profile.taxpayer_birth_year = 1980
    s.profile.dependents_confirmed = True
    return s


# ---------------------------------------------------------------------------
# 1. The YAML file keeps its own rules
# ---------------------------------------------------------------------------
def test_yaml_facts_are_a_closed_vocabulary():
    data = cl.load_checklist(YEAR)
    known = set(cl.facts(TaxReturnState()))
    used = {c["fact"] for item in data["items"] for key in ("applies", "done") for c in _conditions(item[key])}
    assert used and used <= known, used - known
    for item in data["items"]:
        for key in ("applies", "done"):
            for c in _conditions(item[key]):
                assert len([o for o in cl.OPS if o in c]) == 1, (item["id"], c)


def test_last_year_questions_match_the_schema_both_ways():
    ids = [q["id"] for q in cl.load_checklist(YEAR)["last_year"]]
    assert len(ids) == len(set(ids)) and set(ids) == ANSWER_IDS


def test_item_ids_unique_and_tools_exist():
    items = cl.load_checklist(YEAR)["items"]
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids))
    tools = _tools()
    for i in items:
        assert set(i["tools"]) <= tools, (i["id"], set(i["tools"]) - tools)
        assert i["title"] and i["why"]


def test_no_dollar_figures_or_percentages_in_user_text():
    data = cl.load_checklist(YEAR)
    texts = [q["question"] for q in data["last_year"]]
    for i in data["items"]:
        texts += [i["title"], i["why"], i.get("note", ""), *i.get("gather", [])]
    money = re.compile(r"\$|%|\d{1,3},\d{3}|\d\s*(dollars?|percent|thousand|million)\b", re.I)
    assert [t for t in texts if money.search(t)] == []


def test_every_item_can_appear():
    """With every answer about last year 'yes', no item is hidden: each one is reachable."""
    s = TaxReturnState()
    s.checklist.last_year = PriorYearAnswers(**{f: True for f in ANSWER_IDS})
    out = cl.build(s)
    assert out["summary"]["not_applicable"] == 0
    assert {i["id"] for i in out["items"]} == cl.item_ids(YEAR)


# ---------------------------------------------------------------------------
# 2. Tri-state logic
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("parts,all_,any_", [
    ([True, True], "yes", "yes"),
    ([True, None], "unknown", "yes"),
    ([False, None], "no", "unknown"),
    ([False, False], "no", "no"),
    ([None, None], "unknown", "unknown"),
])
def test_unknown_is_never_no(parts, all_, any_):
    known = {f"f{i}": v for i, v in enumerate(parts)}
    leaves = [{"fact": f"f{i}", "eq": True} for i in range(len(parts))]
    assert cl.evaluate({"all": leaves}, known) == all_
    assert cl.evaluate({"any": leaves}, known) == any_


# ---------------------------------------------------------------------------
# 3. Status from saved data
# ---------------------------------------------------------------------------
def test_new_return_suggests_profile_and_last_year_and_lists_the_rest_as_maybe():
    out = m.get_checklist()
    st = _status(out)
    assert st["profile"] == "to_do" and st["prior_year"] == "to_do"
    assert {v for k, v in st.items() if k not in ("profile", "prior_year")} == {"maybe"}
    assert len(out["last_year_questions"]) == len(ANSWER_IDS)
    assert "any order" in out["how_to_use"]


def test_all_no_answers_hide_the_topics_and_finish_the_prior_year_item():
    r = m.update_checklist(last_year={f: False for f in ANSWER_IDS})
    st = _status(r)
    assert st == {"profile": "to_do", "prior_year": "done"}
    assert r["summary"]["not_applicable"] == len(cl.item_ids(YEAR)) - 2
    assert r["last_year_questions"] == []


def test_documents_on_file_win_over_answers():
    m.update_checklist(last_year={"w2_job": False})
    s = load_state()
    s.w2s.append(w2())
    save_state(s)
    assert _status(m.get_checklist())["w2"] == "done"


def test_a_yes_about_last_year_becomes_to_do_until_the_document_is_entered():
    m.update_checklist(last_year={"rental": True})
    assert _status(m.get_checklist())["rental"] == "to_do"


def test_profile_done_and_carryover_done_by_saved_data():
    s = profiled()
    s.checklist.last_year = PriorYearAnswers(capital_loss_carryover=True)
    s.carryovers.long_term = D("1200")
    st = _status(cl.build(s))
    assert st["profile"] == "done" and st["capital_loss_carryover"] == "done"


def test_spouse_birth_year_needed_for_joint_profile():
    s = profiled()
    s.profile.filing_status = FilingStatus.MFJ
    assert _status(cl.build(s))["profile"] == "to_do"
    s.profile.spouse_birth_year = 1982
    assert _status(cl.build(s))["profile"] == "done"


# ---------------------------------------------------------------------------
# 4. update_checklist: partial answers, marks, errors
# ---------------------------------------------------------------------------
def test_partial_answers_keep_the_others_and_null_clears():
    m.update_checklist(last_year={"w2_job": True, "hsa": True})
    m.update_checklist(last_year={"hsa": None})
    last = load_state().checklist.last_year
    assert last.w2_job is True and last.hsa is None


def test_marks_set_and_clear():
    m.update_checklist(last_year={"hsa": True, "marketplace_insurance": True},
                       marks=[{"item_id": "hsa", "status": "not_this_year"},
                              {"item_id": "marketplace_insurance", "status": "done"}])
    st = _status(m.get_checklist())
    assert st["hsa"] == "not_this_year" and st["marketplace_insurance"] == "done"
    m.update_checklist(marks=[{"item_id": "hsa", "status": "clear"}])
    assert _status(m.get_checklist())["hsa"] == "to_do"


def test_unknown_item_id_is_refused_and_nothing_saved():
    with pytest.raises(ValueError, match="Unknown checklist item"):
        m.update_checklist(last_year={"w2_job": True}, marks=[{"item_id": "no_such_item", "status": "done"}])
    assert load_state().checklist.last_year.w2_job is None


def test_update_checklist_through_mcp_layer():
    args = {"last_year": {"w2_job": True, "rental": False},
            "marks": [{"item_id": "hsa", "status": "not_this_year"}]}

    async def go():
        async with create_connected_server_and_client_session(m.mcp._mcp_server) as c:
            return await c.call_tool("update_checklist", args)
    result = asyncio.run(go())
    assert not result.isError, result.content
    s = load_state()
    assert s.checklist.last_year.w2_job is True and s.checklist.last_year.rental is False
    assert s.checklist.marks["hsa"].value == "not_this_year"


def test_get_return_status_carries_a_summary():
    out = m.get_return_status()
    assert out["checklist"]["to_do"] == 2 and "get_checklist" in out["checklist"]["see"]


# ---------------------------------------------------------------------------
# 5. Advice only: never a number, never a gate, nothing from documents
# ---------------------------------------------------------------------------
def test_answers_never_change_the_calculation():
    s = profiled()
    s.w2s.append(w2())
    before = to_jsonable(compute_return(s))
    s.checklist.last_year = PriorYearAnswers(**{f: True for f in ANSWER_IDS})
    s.checklist.marks = {"hsa": "done"}
    after = to_jsonable(compute_return(s))
    assert json.dumps(before, sort_keys=True, default=str) == json.dumps(after, sort_keys=True, default=str)


def test_tools_work_without_touching_the_checklist():
    m.update_filing_profile(filing_status="single", taxpayer_birth_year=1980, dependents=[])
    m.upsert_w2(w2())
    assert m.calculate_1040_return()["ok"] is not False


def test_checklist_output_has_no_user_labels():
    s = profiled()
    s.w2s.append(w2(employer_name="Jane Testwell job"))
    save_state(s)
    assert "Testwell" not in json.dumps(m.get_checklist())


def test_a_no_answer_drops_the_matching_interview_question():
    s = profiled()
    s.forms_1099.append(Form1099B(description="fund", proceeds=D(1000), cost_basis=D(800), term="long"))
    asks = lambda: [q for q in get_missing_or_clarifying_questions(s) if "capital loss carryover" in q]
    assert asks()
    s.checklist.last_year = PriorYearAnswers(capital_loss_carryover=False)
    assert not asks()


def test_returns_saved_before_the_checklist_still_load(tmp_path):
    s = profiled()
    path = tmp_path / "old.json"
    data = json.loads(s.model_dump_json())
    data.pop("checklist")
    path.write_text(json.dumps(data))
    from arcatax.personal.schema import load_state as ls
    assert ls(YEAR, path=path).checklist.last_year.w2_job is None


def test_partnership_k1_item_follows_last_year_answer():
    s = profiled()
    assert _status(cl.build(s))["partnership_k1"] == "maybe"
    s.checklist.last_year.partnership_k1 = True
    assert _status(cl.build(s))["partnership_k1"] == "to_do"
    s.checklist.last_year.partnership_k1 = False
    assert "partnership_k1" not in _status(cl.build(s))
