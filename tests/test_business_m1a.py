"""M1-a: business schema, e-file mandate screen, business server records, and the three purge scopes."""

import asyncio
import json
import os
import stat
from datetime import date
from decimal import Decimal as D

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError

from arcatax import mcp_server as personal
from arcatax.business import mcp_server as biz
from arcatax.business.efile_screen import screen
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    EfileScreenAnswers,
    EntityProfile,
    OwnershipPeriod,
    Shareholder,
    US_STATES,
    entity_state_path,
)
from arcatax.core.datastore import PURGE_PHRASES

RULES = load_business_rules(2026, "form_1120s")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    return tmp_path / "ArcaTax"


def _new_business(**kw):
    out = biz.upsert_business(EntityProfile(nickname="the S corp", **kw))
    return out["entity_id"]


# ---------------------------------------------------------------------------
# Rules file
# ---------------------------------------------------------------------------
def test_rules_record_threshold_and_sources():
    m = RULES["efile_mandate"]
    assert m["threshold_returns"] == 10 and m["asset_size_exception"] is False
    assert RULES["metadata"]["instructions_year"] == 2025          # recheck when the 2026 instructions publish
    assert all(v.startswith("https://") for v in RULES["metadata"]["sources"].values())


def test_mailing_address_states_cover_50_states_and_dc_exactly_once():
    w = RULES["where_to_file"]
    east, west = w["group_east"]["states"], w["group_west"]["states"]
    assert not set(east) & set(west)
    assert sorted(east + west) == sorted(US_STATES) and len(east + west) == 51


# ---------------------------------------------------------------------------
# E-file screen
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("others,status,required", [
    (0, "paper_permitted", False),          # just this return
    (6, "paper_permitted", False),          # 7 total
    (7, "paper_permitted_close", False),    # 8 total: within 2 of 10
    (8, "paper_permitted_close", False),    # 9 total
    (9, "efile_required", True),            # 10 total
    (30, "efile_required", True),
])
def test_screen_boundaries_count_this_return(others, status, required):
    res, exp = screen(EfileScreenAnswers(forms_1099=others), RULES, 2026)
    assert res.total_returns == others + 1 and res.efile_required is required and exp["status"] == status


def test_screen_counts_every_return_type():
    a = EfileScreenAnswers(forms_w2=2, forms_1099=1, forms_941=4, form_940=1, excise_returns=0, other_returns=1)
    res, exp = screen(a, RULES, 2026)
    assert res.total_returns == 10 and res.efile_required
    assert exp["count"]["this_return"] == 1 and exp["count"]["total"] == 10


def test_unsure_answer_is_flagged_close_even_when_low():
    res, exp = screen(EfileScreenAnswers(not_sure=True), RULES, 2026)
    assert not res.efile_required and exp["status"] == "paper_permitted_close"


def test_required_decision_is_plain_and_offers_waiver_never_claims_efile():
    _, exp = screen(EfileScreenAnswers(forms_w2=12), RULES, 2026)
    d = exp["decision"]
    assert "must be filed electronically" in d and "paper is not permitted" in d and "ArcaTax does not e-file" in d
    assert "hardship_waiver" in exp and "45 days" in exp["hardship_waiver"]["timing"]
    text = json.dumps(exp).lower()
    assert "arcatax e-files" not in text and "arcatax will e-file" not in text


def test_permitted_decision_has_no_waiver_section():
    _, exp = screen(EfileScreenAnswers(), RULES, 2026)
    assert "hardship_waiver" not in exp and exp["no_asset_size_exception"] is True


# ---------------------------------------------------------------------------
# Schema and storage
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["12-3456789", "123-45-6789", "owner@example.com", "(555) 123-4567", ""])
def test_nicknames_reject_identifiers(bad):
    with pytest.raises(ValidationError):
        EntityProfile(nickname=bad)
    with pytest.raises(ValidationError):
        Shareholder(nickname=bad)


@pytest.mark.parametrize("bad", ["12 Main St", "500 Oak Avenue", "12 Main St.", "7B Elm Rd", "1600 Lake Shore Dr",
                                 "1200 W South Jordan Pkwy", "77 N 300 E Blvd", "9 Elm Ct", "4 Oak Hwy",
                                 "10 Pine Pl", "3 Sky Ter", "8 Moon Cir", "21 Ridge Trl"])
def test_nicknames_reject_street_addresses(bad):
    with pytest.raises(ValidationError):
        EntityProfile(nickname=bad)
    with pytest.raises(ValidationError):
        Shareholder(nickname=bad)


@pytest.mark.parametrize("ok", ["the S corp", "partner A", "me", "rental co", "Main Street Bakery", "Route 66 Diner",
                                "Studio 54"])
def test_ordinary_nicknames_still_pass(ok):
    assert EntityProfile(nickname=ok).nickname == ok
    assert Shareholder(nickname=ok).nickname == ok


def test_upsert_business_refuses_duplicate_nickname_and_updates_by_id(home):
    eid = _new_business()
    for variant in ("  The S Corp ", "the  S corp", "the S\tcorp"):
        dup = biz.upsert_business(EntityProfile(nickname=variant))
        assert dup["ok"] is False and dup["error"] == "duplicate_nickname" and dup["existing_entity_id"] == eid
    assert len(biz.get_business_status()["businesses"]) == 1
    upd = biz.upsert_business(EntityProfile(nickname="the S corp", principal_state="TX"), entity_id=eid)
    assert upd["ok"] is True and upd["entity_id"] == eid and upd["profile"]["principal_state"] == "TX"
    other = biz.upsert_business(EntityProfile(nickname="second co"))
    assert other["ok"] is True and other["entity_id"] != eid
    assert len(biz.get_business_status()["businesses"]) == 2


def test_state_and_periods_are_validated():
    assert EntityProfile(nickname="x", principal_state="tx").principal_state == "TX"
    assert EntityProfile(nickname="x", principal_state="Foreign").principal_state == "foreign"
    with pytest.raises(ValidationError):
        EntityProfile(nickname="x", principal_state="Texas")
    with pytest.raises(ValidationError):
        OwnershipPeriod(start=date(2026, 7, 1), end=date(2026, 6, 30), shares=D(10))
    with pytest.raises(ValidationError):
        Shareholder(nickname="A", ownership_periods=[
            OwnershipPeriod(start=date(2026, 1, 1), end=date(2026, 7, 1), shares=D(100)),
            OwnershipPeriod(start=date(2026, 7, 1), end=date(2026, 12, 31), shares=D(60))])


def test_entity_saved_privately_under_opaque_id(home):
    eid = _new_business()
    p = entity_state_path(eid)
    assert p == home / "business_data" / eid / "return_2026.json" and p.exists()
    assert eid.replace("-", "").isalpha() and "corp" not in eid
    if os.name == "posix":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    with pytest.raises(ValueError):
        entity_state_path("../user_data")


# ---------------------------------------------------------------------------
# Business server
# ---------------------------------------------------------------------------
def test_status_records_and_screen_flow(home):
    assert biz.get_business_status()["businesses"] == []
    eid = _new_business(principal_state="CO", accounting_method="cash", total_assets_end_of_year=D(80000))
    out = biz.upsert_shareholder(eid, Shareholder(nickname="me", is_officer=True, works_in_business=True,
                                                  ownership_periods=[OwnershipPeriod(
                                                      start=date(2026, 1, 1), end=date(2026, 12, 31),
                                                      shares=D(100))]))
    assert out["replaced"] is False and len(out["shareholders"]) == 1
    qs = " ".join(out["open_questions"])
    assert "[E-file]" in qs and "reasonable wages" in qs           # non-blocking reminder, no number

    res = biz.screen_efile_mandate(eid, EfileScreenAnswers(forms_w2=1, forms_941=4, form_940=1))
    assert res["status"] == "paper_permitted" and res["count"]["total"] == 7
    st = biz.get_business_status()["businesses"][0]
    assert st["efile_screen"]["efile_required"] is False
    assert not any("[E-file]" in q for q in st["open_questions"])


def test_out_of_scope_is_said_plainly(home):
    eid = _new_business(calendar_year=False, files_schedule_m3=True)
    probs = biz.get_business_status()["businesses"][0]["out_of_scope"]
    assert any("Fiscal" in p for p in probs) and any("M-3" in p for p in probs)
    assert eid


def test_unknown_entity_and_shareholder(home):
    with pytest.raises(ValueError):
        biz.screen_efile_mandate("ent-nope", EfileScreenAnswers())
    eid = _new_business()
    assert biz.remove_shareholder(eid, "sh-nope")["ok"] is False


def test_business_tool_schemas_are_self_contained():
    async def run():
        async with create_connected_server_and_client_session(biz.mcp._mcp_server) as c:
            return (await c.list_tools()).tools
    tools = asyncio.run(run())
    names = {t.name for t in tools}
    assert {"get_business_status", "upsert_business", "upsert_shareholder", "remove_shareholder",
            "screen_efile_mandate", "purge_business_data"} <= names
    assert not [t.name for t in tools if "$ref" in json.dumps(t.inputSchema) or "$defs" in json.dumps(t.inputSchema)]


# ---------------------------------------------------------------------------
# Purge scopes: ALL, PERSONAL, BUSINESS
# ---------------------------------------------------------------------------
def _populate(home):
    personal.get_return_status()                                   # creates the home marker
    personal.update_filing_profile(filing_status="single")
    (home / "returns").mkdir(exist_ok=True)
    (home / "returns" / "2026_return.txf").write_text("x")
    _new_business()
    (home / "business_returns").mkdir(exist_ok=True)
    (home / "business_returns" / "guide.md").write_text("x")
    for d in ("tax_docs", "business_docs"):
        (home / d).mkdir(exist_ok=True)
        (home / d / "keep.pdf").write_text("original")


def _exists(home):
    return {d: (home / d).exists() for d in ("user_data", "returns", "business_data", "business_returns")}


def test_phrases_are_the_approved_three():
    assert PURGE_PHRASES == {"all": "DELETE ALL ARCATAX DATA", "personal": "DELETE ARCATAX PERSONAL DATA",
                             "business": "DELETE ARCATAX BUSINESS DATA"}


def test_personal_phrase_keeps_business_data(home):
    _populate(home)
    assert personal.purge_all_data(PURGE_PHRASES["personal"])["deleted"] is True
    assert _exists(home) == {"user_data": False, "returns": False, "business_data": True, "business_returns": True}
    assert (home / ".arcatax-home").exists()                       # home marker kept for a scoped purge


def test_business_phrase_keeps_personal_data(home):
    _populate(home)
    assert biz.purge_business_data(PURGE_PHRASES["business"])["deleted"] is True
    assert _exists(home) == {"user_data": True, "returns": True, "business_data": False, "business_returns": False}


@pytest.mark.parametrize("server", ["personal", "business"])
def test_all_phrase_deletes_both_from_either_server(home, server):
    _populate(home)
    fn = personal.purge_all_data if server == "personal" else biz.purge_business_data
    assert fn(PURGE_PHRASES["all"])["deleted"] is True
    assert not any(_exists(home).values())
    assert not (home / ".arcatax-home").exists()                   # ALL also removes the home marker
    for d in ("tax_docs", "business_docs"):
        assert (home / d / "keep.pdf").read_text() == "original"   # originals never touched


def test_each_server_refuses_the_other_scope_and_near_misses(home):
    _populate(home)
    for wrong in ("", PURGE_PHRASES["business"], "delete arcatax personal data", PURGE_PHRASES["personal"] + " "):
        out = personal.purge_all_data(wrong)
        assert out["deleted"] is False and "business_return_files" in out["preview"]
    for wrong in ("", PURGE_PHRASES["personal"], "DELETE ARCATAX BUSINESS DATA."):
        assert biz.purge_business_data(wrong)["deleted"] is False
    assert all(_exists(home).values())


def test_nickname_whitespace_is_collapsed_when_stored():
    assert EntityProfile(nickname="  the   S\tcorp ").nickname == "the S corp"
    assert Shareholder(nickname="partner   A").nickname == "partner A"
