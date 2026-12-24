"""SSA-1099 and taxable Social Security. Synthetic data only.

Expected amounts are worked by hand from Pub. 915 (2026) Worksheet 1 in the comments. Figures: base $32,000 MFJ /
$25,000 others, second band $12,000 / $9,000, rates 50% and 85% (IRC 86)."""

import asyncio
import json
from decimal import Decimal as D

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError

from arcatax.personal import mcp_server as m
from arcatax.personal.checklist import build as build_checklist
from arcatax.personal.engine import (
    IncompleteReturnError,
    compute_return,
    get_missing_or_clarifying_questions,
    load_rules,
)
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import (
    FilingStatus,
    FormSSA1099,
    ScheduleERental,
    TaxReturnState,
    W2Document,
    load_state,
    save_state,
)


def ssa(benefits, **kw) -> FormSSA1099:
    kw.setdefault("includes_prior_year_lump_sum", "no")
    return FormSSA1099(box3_benefits_paid=D(benefits), **kw)


def state(*forms, status=FilingStatus.SINGLE, wages=0, apart=False) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = status
    s.profile.taxpayer_birth_year = 1970
    s.profile.lived_apart_from_spouse_all_year = apart
    s.profile.dependents_confirmed = True
    if wages:
        s.w2s.append(W2Document(box1_wages=D(wages)))
    s.forms_1099.extend(forms)
    return s


@pytest.mark.parametrize("status, benefits, wages, apart, taxable", [
    # A: line 8 = 10,000 + 10,000 = 20,000 < 25,000 base
    (FilingStatus.SINGLE, 20000, 10000, False, 0),
    # B: line 8 = 30,000; line 10 = 5,000; min(10,000, 2,500) = 2,500
    (FilingStatus.SINGLE, 20000, 20000, False, 2500),
    # C: line 8 = 52,000; line 12 = 18,000; 4,500 + 15,300 = 19,800 (< 85% of 24,000 = 20,400)
    (FilingStatus.SINGLE, 24000, 40000, False, 19800),
    # D: 4,500 + 68,850 = 73,350, capped at 85% of 30,000
    (FilingStatus.SINGLE, 30000, 100000, False, 25500),
    # E: line 8 = 45,000; line 10 = 13,000; line 12 = 1,000; 6,000 + 850
    (FilingStatus.MFJ, 30000, 30000, False, 6850),
    # F: MFS living with spouse: 85% of line 8 (7,000) = 5,950 (< 8,500)
    (FilingStatus.MFS, 10000, 2000, False, 5950),
    # G: MFS apart all year uses the single figures, same as B
    (FilingStatus.MFS, 20000, 20000, True, 2500),
])
def test_worksheet_scenarios(status, benefits, wages, apart, taxable):
    res = compute_return(state(ssa(benefits), status=status, wages=wages, apart=apart))
    assert res["line_6a"] == D(benefits)
    assert res["line_6b"] == D(taxable)
    assert res["line_9"] == D(wages + taxable)


def test_tax_exempt_interest_counts():
    # H: wages 18,000 + tax-exempt interest 2,000 gives the same provisional income as B
    from arcatax.personal.schema import Form1099INT
    s = state(ssa(20000), Form1099INT(box8_tax_exempt_interest=D(2000)), wages=18000)
    assert compute_return(s)["line_6b"] == D(2500)


def test_adjustments_reduce_provisional_income_but_student_loan_interest_does_not():
    # I: IRA deduction 5,000: line 8 = 30,000 - 5,000 = 25,000, not above the base
    s = state(ssa(20000), wages=20000)
    s.adjustments.ira_deduction = D(5000)
    assert compute_return(s)["line_6b"] == 0
    # Student loan interest is Schedule 1 line 21, which worksheet line 7 leaves out: same as B, but AGI is lower
    s = state(ssa(20000), wages=20000)
    s.adjustments.student_loan_interest = D(2500)
    res = compute_return(s)
    assert res["line_6b"] == D(2500) and res["line_11"] == D(20000)      # 20,000 + 2,500 - 2,500


def test_two_people_add_together_and_box6_goes_to_line_25b():
    s = state(ssa(18000, box6_voluntary_withheld=D(1800)), ssa(12000, owner="spouse"),
              status=FilingStatus.MFJ, wages=30000)
    res = compute_return(s)
    assert (res["line_6a"], res["line_6b"], res["line_25b"]) == (D(30000), D(6850), D(1800))


def test_repayments_reduce_box5():
    res = compute_return(state(ssa(22000, box4_benefits_repaid=D(2000)), wages=20000))
    assert (res["line_6a"], res["line_6b"]) == (D(20000), D(2500))


def test_taxable_benefits_do_not_shrink_the_rental_loss_allowance():
    # MAGI 100,000 of wages: full $25,000 allowance. Taxable benefits (85% of 20,000) must not phase it out.
    s = state(ssa(20000), wages=100000)
    s.schedule_e.append(ScheduleERental(property_description="condo", expenses={"repairs": D(10000)}))
    res = compute_return(s)
    assert res["schedule_e"]["passive_allowed"] == D(-10000)
    assert res["line_6b"] == D(17000)          # line 8 is 90,000 + 10,000, so capped at 85% of 20,000


def test_box5_must_agree_with_boxes_3_and_4():
    assert FormSSA1099(box3_benefits_paid=D(100), box4_benefits_repaid=D(40)).box5_net_benefits == D(60)
    with pytest.raises(ValidationError):
        FormSSA1099(box3_benefits_paid=D(100), box5_net_benefits=D(90))


def test_refusals():
    s = state(ssa(20000))
    s.other_income.social_security_taxable = D(500)
    with pytest.raises(IncompleteReturnError, match="counted twice"):
        compute_return(s)
    with pytest.raises(IncompleteReturnError, match="negative"):
        compute_return(state(FormSSA1099(box4_benefits_repaid=D(900))))


def test_legacy_taxable_amount_still_works():
    s = state(wages=10000)
    s.other_income.social_security_taxable = D(4000)
    res = compute_return(s)
    assert (res["line_6a"], res["line_6b"]) == (0, D(4000))


def test_lump_sum_and_questions():
    s = state(ssa(20000, includes_prior_year_lump_sum="yes"), wages=20000)
    res = compute_return(s)
    assert res["line_6b"] == D(2500) and any("lump-sum" in w for w in res["warnings"])
    s = state(ssa(20000, includes_prior_year_lump_sum="unknown"), status=FilingStatus.MFS)
    q = get_missing_or_clarifying_questions(s)
    assert any("earlier year" in x for x in q) and any("live apart" in x for x in q)
    assert not any("Social Security (SSA-1099)" in x for x in q)


def test_filing_guide_checklist_and_saved_file_round_trip(tmp_path):
    s = state(ssa(20000, box6_voluntary_withheld=D(900)), wages=20000)
    res = compute_return(s)
    guide = build_guide(s, res, load_rules(2026))
    assert {("6a", 20000), ("6b", 2500)} <= {(c["line"], c["expected"]) for c in guide["check_figures"]}
    assert "line 25b" in guide["markdown"]
    item = next(i for i in build_checklist(s)["items"] if i["id"] == "social_security")
    assert item["status"] == "done"
    save_state(s, tmp_path / "r.json")
    assert compute_return(load_state(2026, tmp_path / "r.json"))["line_6b"] == D(2500)


def test_upsert_over_mcp():
    async def run():
        async with create_connected_server_and_client_session(m.mcp._mcp_server) as c:
            await c.call_tool("update_filing_profile", {"filing_status": "single", "taxpayer_birth_year": 1970,
                                                        "dependents": []})
            await c.call_tool("upsert_1099", {"documents": [{
                "form_type": "SSA-1099", "id": "ssa-me", "box3_benefits_paid": 24000,
                "includes_prior_year_lump_sum": "no"}]})
            await c.call_tool("upsert_w2", {"w2": {"box1_wages": 40000}})
            out = await c.call_tool("calculate_1040_return", {})
            return json.loads(out.content[0].text)

    out = asyncio.run(run())
    assert out["result"]["line_6b"] == 19800
