"""Traditional IRA deduction. Synthetic data only. 2026 (Notice 2025-67): limit 7,500, +1,100 at 50; covered
phase-out 81,000-91,000 single, 129,000-149,000 joint; spouse-only 242,000-252,000; MFS 0-10,000."""

from decimal import Decimal as D

import pytest

from arcatax.personal.engine import IncompleteReturnError, compute_return
from arcatax.personal.schema import FilingStatus, FormSSA1099, TaxReturnState, W2Document


def state(wages, mine=7500, spouse=0, covered=True, born=1990, status=FilingStatus.SINGLE, spouse_wages=0):
    s = TaxReturnState()
    s.profile.filing_status = status
    s.profile.taxpayer_birth_year = born
    s.profile.spouse_birth_year = 1990
    s.profile.dependents_confirmed = True
    s.w2s.append(W2Document(box1_wages=D(wages), box13_retirement_plan=covered))
    if spouse_wages:
        s.w2s.append(W2Document(owner="spouse", box1_wages=D(spouse_wages)))
    s.adjustments.ira_contribution_taxpayer = D(mine)
    s.adjustments.ira_contribution_spouse = D(spouse)
    return s


@pytest.mark.parametrize("wages, born, covered, deduction", [
    (60000, 1990, True, 7500),      # below the range
    (86000, 1990, True, 3750),      # (91,000 - 86,000) x 0.75
    (86001, 1990, True, 3750),      # 3,749.25 rounds up to the next $10
    (90900, 1990, True, 200),       # 75 is raised to the $200 minimum
    (91000, 1990, True, 0),
    (200000, 1990, False, 7500),    # not covered: no phase-out
])
def test_single(wages, born, covered, deduction):
    res = compute_return(state(wages, born=born, covered=covered))
    assert res["line_10"] == D(deduction) and res["line_11"] == D(wages - deduction)
    assert res["schedule_1_adjustments"]["ira"] == D(deduction)


def test_catch_up_and_warnings():
    res = compute_return(state(86000, mine=8600, born=1970))       # (91,000 - 86,000) x 0.86 = 4,300
    assert res["line_10"] == D(4300) and any("8606" in w for w in res["warnings"])
    res = compute_return(state(50000, mine=8000))                  # 500 over the limit
    assert res["line_10"] == D(7500) and any("6% tax" in w for w in res["warnings"])


def test_joint_spouse_without_pay_uses_the_earner_and_the_higher_range():
    # joint MAGI 150,000: covered earner is over 149,000; the other spouse is under 242,000
    res = compute_return(state(150000, spouse=7500, status=FilingStatus.MFJ))
    assert [(x["owner"], x["deduction"]) for x in res["ira_deduction"]] == [("taxpayer", 0), ("spouse", 7500)]


def test_filing_separately_needs_the_spouse_answer():
    s = state(50000, covered=False, status=FilingStatus.MFS)
    with pytest.raises(IncompleteReturnError, match="spouse"):
        compute_return(s)
    s.adjustments.spouse_covered_by_workplace_plan = "yes"
    assert compute_return(s)["line_10"] == 0
    s.adjustments.spouse_covered_by_workplace_plan = "no"
    assert compute_return(s)["line_10"] == D(7500)


def test_refusals():
    s = state(50000)
    s.adjustments.ira_deduction = D(100)
    with pytest.raises(IncompleteReturnError, match="Both"):
        compute_return(s)
    s = state(50000)
    s.forms_1099.append(FormSSA1099(box3_benefits_paid=D(10000)))
    with pytest.raises(IncompleteReturnError, match="Appendix B"):
        compute_return(s)
