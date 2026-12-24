"""Form 1099-R by typing. Synthetic data only. Expected amounts are worked by hand in the comments:
taxable = box 2a (or the user's figure) minus any rollover; additional tax = 10% (code 1) or 25% (code S) of that
taxable amount when no exception is claimed (IRC 72(t)(1), 72(t)(6))."""

import asyncio
import json
from decimal import Decimal as D

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError

from arcatax.personal import mcp_server as m
from arcatax.personal.engine import (
    IncompleteReturnError,
    compute_return,
    get_missing_or_clarifying_questions,
)
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.engine import load_rules
from arcatax.personal.schema import FilingStatus, Form1099R, TaxReturnState, load_state
from arcatax.personal.txf_exporter import build_txf


def state(*forms, legacy=D(0)) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.profile.taxpayer_birth_year = 1970
    s.profile.dependents_confirmed = True
    s.forms_1099.extend(forms)
    s.other_income.ira_pension_taxable = legacy
    return s


def r(**kw) -> Form1099R:
    base = dict(payer="test plan", box1_gross_distribution=D(10000), box2a_taxable_amount=D(10000), box7_codes="7")
    base.update(kw)
    return Form1099R(**base)


# ---- routing -------------------------------------------------------------------------------------------------------
def test_ira_goes_to_line_4_and_pension_to_line_5():
    res = compute_return(state(r(id="a", box7_ira_sep_simple=True, qcd_any="no"),
                               r(id="b", box1_gross_distribution=D(8000), box2a_taxable_amount=D(6000))))
    assert (res["line_4a"], res["line_4b"]) == (D(10000), D(10000))
    assert (res["line_5a"], res["line_5b"]) == (D(8000), D(6000))
    assert res["line_9"] == D(16000)                     # 10,000 + 6,000; no other income
    assert res["line_23"] == 0                             # code 7: no additional tax


def test_box4_goes_to_line_25b():
    res = compute_return(state(r(box4_federal_withheld=D(1500))))
    assert res["line_25b"] == D(1500)


# ---- rollovers -----------------------------------------------------------------------------------------------------
def test_code_g_direct_rollover_is_not_taxable():
    res = compute_return(state(r(box7_codes="G", box2a_taxable_amount=D(0))))
    assert res["line_5a"] == D(10000) and res["line_5b"] == 0 and res["line_23"] == 0
    guide = build_guide(state(r(box7_codes="G", box2a_taxable_amount=D(0))), res, load_rules(2026))
    assert "Rollover" in guide["markdown"]


def test_partial_60_day_rollover_reduces_taxable():
    res = compute_return(state(r(box7_ira_sep_simple=True, qcd_any="no", rolled_over_amount=D(4000))))
    assert res["line_4a"] == D(10000) and res["line_4b"] == D(6000)       # 10,000 - 4,000


def test_code_1_penalty_base_is_taxable_after_partial_rollover():
    f = r(box7_codes="1", early_exception_claimed="no", rolled_over_amount=D(4000))
    res = compute_return(state(f))
    assert res["line_5b"] == D(6000)                                       # 10,000 - 4,000
    assert res["schedule_2"]["line_8_additional_tax_on_retirement_distributions"] == D(600)   # 10% x 6,000
    assert res["line_23"] == D(600)
    assert res["schedule_2"]["form_5329_required"] is True                 # not owed on the full amount


# ---- additional tax ------------------------------------------------------------------------------------------------
def test_code_1_no_exception_is_10_percent_and_schedule_2_direct():
    res = compute_return(state(r(box7_codes="1", early_exception_claimed="no")))
    assert res["line_23"] == D(1000)                                       # 10% x 10,000
    assert res["schedule_2"]["form_5329_required"] is False
    g = build_guide(state(r(box7_codes="1", early_exception_claimed="no")), res, load_rules(2026))
    md = g["markdown"]
    assert "Schedule 2 line 5" in md and "Form 1040 line 23" in md and "line 21" in md


def test_code_s_no_exception_is_25_percent():
    res = compute_return(state(r(box7_codes="S", box7_ira_sep_simple=True, qcd_any="no", early_exception_claimed="no")))
    assert res["line_23"] == D(2500)                                       # 25% x 10,000


@pytest.mark.parametrize("code", ["2", "3", "4", "7"])
def test_codes_without_additional_tax(code):
    assert compute_return(state(r(box7_codes=code)))["line_23"] == 0


def test_exception_unknown_blocks_calculation_and_is_asked():
    s = state(r(box7_codes="1"))
    with pytest.raises(IncompleteReturnError, match="exception"):
        compute_return(s)
    assert any("exception to the additional tax" in q for q in get_missing_or_clarifying_questions(s))


def test_exception_yes_computes_nothing_and_flags_not_modelled():
    res = compute_return(state(r(box7_codes="1", early_exception_claimed="yes")))
    assert res["line_23"] == 0 and res["line_5b"] == D(10000)
    assert any("not modelled" in w and "preparer" in w for w in res["warnings"])


# ---- codes ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["Z", "17", "Y", "QQ", "Q1", "123", ""])
def test_invalid_codes_are_rejected(bad):
    with pytest.raises(ValidationError):
        r(box7_codes=bad)


def test_unmodelled_code_needs_user_amount_and_never_penalizes():
    # 1B: code B (designated Roth) is not modelled, so the pair is "not modelled" and no penalty is computed.
    s = state(r(box7_codes="1B", early_exception_claimed="no"))
    with pytest.raises(IncompleteReturnError, match="not modelled"):
        compute_return(s)
    assert any("not modelled" in q for q in get_missing_or_clarifying_questions(s))
    res = compute_return(state(r(box7_codes="1B", early_exception_claimed="no", taxable_amount_user=D(3000))))
    assert res["line_5b"] == D(3000) and res["line_23"] == 0
    assert any("not modelled" in w for w in res["warnings"])


def test_box_2b_not_determined_needs_user_amount():
    s = state(r(box2b_taxable_not_determined=True, box2a_taxable_amount=D(0)))
    with pytest.raises(IncompleteReturnError, match="not determined"):
        compute_return(s)
    res = compute_return(state(r(box2b_taxable_not_determined=True, box2a_taxable_amount=D(0),
                                 taxable_amount_user=D(7200))))
    assert res["line_5b"] == D(7200)


# ---- QCD, legacy field, payer guard ---------------------------------------------------------------------------------
def test_qcd_question_and_flag():
    s = state(r(box7_ira_sep_simple=True))
    assert any("charity" in q for q in get_missing_or_clarifying_questions(s))
    res = compute_return(state(r(box7_ira_sep_simple=True, qcd_any="yes")))
    assert any("QCD" in w and "not modelled" in w for w in res["warnings"])


def test_legacy_field_plus_record_refuses():
    with pytest.raises(IncompleteReturnError, match="ira_pension_taxable"):
        compute_return(state(r(), legacy=D(5000)))
    assert compute_return(state(legacy=D(5000)))["line_4b"] == D(5000)      # legacy alone still works


@pytest.mark.parametrize("payer", ["98-7654321", "987654321", "acct 123456789012", "me@example.com"])
def test_ein_style_or_identifier_payer_rejected(payer):
    with pytest.raises(ValidationError, match="nickname"):
        r(payer=payer)


def test_txf_skips_1099r():
    _, skipped = build_txf(state(r()))
    assert any("1099-R" in x for x in skipped)


# ---- MCP round trip ------------------------------------------------------------------------------------------------
def test_upsert_1099r_through_mcp_and_schema_has_no_refs():
    async def go(c):
        tools = {t.name: t.inputSchema for t in (await c.list_tools()).tools}
        doc = {"form_type": "1099-R", "id": "r-test", "payer": "old 401k", "box1_gross_distribution": 12000,
               "box2a_taxable_amount": 12000, "box4_federal_withheld": 2400, "box7_codes": "1",
               "early_exception_claimed": "no"}
        res = await c.call_tool("upsert_1099", {"documents": [doc]})
        calc = await c.call_tool("calculate_1040_return", {})
        return tools, res, calc

    s = load_state()
    s.profile.filing_status = FilingStatus.SINGLE
    from arcatax.personal.schema import save_state
    save_state(s)
    tools, res, calc = asyncio.run(_client(go))
    dumped = json.dumps(tools["upsert_1099"])
    assert "$ref" not in dumped and "$defs" not in dumped and "1099-R" in dumped
    assert not res.isError, res.content
    saved = [f for f in load_state().forms_1099 if isinstance(f, Form1099R)]
    assert saved and saved[0].box7_codes == "1"
    out = json.loads(calc.content[0].text)["result"]
    assert out["line_5b"] == 12000 and out["line_23"] == 1200 and out["line_25b"] == 2400   # 10% x 12,000


async def _client(fn):
    async with create_connected_server_and_client_session(m.mcp._mcp_server) as client:
        return await fn(client)
