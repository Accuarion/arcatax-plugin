"""HSAs, Form 8889. Synthetic data only. 2026 limits: self-only 4,400, family 8,750 (Rev. Proc. 2025-19),
catch-up 1,000 at 55, additional tax 20%."""

from decimal import Decimal as D

import pytest

from arcatax.personal.engine import IncompleteReturnError, compute_return, load_rules
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import Box12Entry, FilingStatus, HSAAccount, TaxReturnState, W2Document


def state(*accounts, born=1985, code_w=0, status=FilingStatus.SINGLE) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = status
    s.profile.taxpayer_birth_year = born
    s.profile.spouse_birth_year = 1985
    s.profile.dependents_confirmed = True
    s.w2s.append(W2Document(box1_wages=D(60000), box12=[Box12Entry(code="W", amount=D(code_w))] if code_w else []))
    s.hsa.extend(accounts)
    return s


def test_family_limit_less_employer_money():
    # limit 8,750 - 2,000 employer = 6,750; 3,000 of their own is all deductible
    res = compute_return(state(HSAAccount(months_family=12, your_contributions=D(3000)), code_w=2000))
    f = res["form_8889"][0]
    assert (f["line_8"], f["line_12"], f["line_13"]) == (D(8750), D(6750), D(3000))
    assert res["line_10"] == D(3000) and res["line_11"] == D(57000)


def test_prorated_months_and_catch_up():
    # born 1970 (56): (4,400 x 6 + 8,750 x 3) / 12 = 4,387.50; catch-up 1,000 x 9/12 = 750; total 5,137.50 -> 5,138
    res = compute_return(state(HSAAccount(months_self_only=6, months_family=3, your_contributions=D(1000)), born=1970))
    assert res["form_8889"][0]["line_8"] == D(5138)
    assert any("last-month rule" in w for w in res["warnings"])


def test_excess_needs_an_answer():
    a = HSAAccount(months_self_only=12, your_contributions=D(5000))
    with pytest.raises(IncompleteReturnError, match="600"):
        compute_return(state(a))
    a.excess_withdrawn_by_due_date = "yes"
    assert compute_return(state(a))["line_10"] == D(4400)


def test_non_medical_withdrawal_is_income_plus_20_percent():
    a = HSAAccount(months_self_only=12, distributions=D(3000), qualified_medical_expenses=D(1000))
    with pytest.raises(IncompleteReturnError, match="penalty_exception_amount"):
        compute_return(state(a))
    a.penalty_exception_amount = D(0)
    res = compute_return(state(a))                       # 2,000 taxable; 400 additional tax
    assert res["line_8"] == D(2000) and res["line_23"] == D(400)
    guide = build_guide(state(a), res, load_rules(2026))
    assert any(x["form"].startswith("Form 8889") for x in guide["sections"])
    a.penalty_exception_amount = D(2000)
    assert compute_return(state(a))["line_23"] == 0


def test_spouses_split_the_family_limit():
    both = [HSAAccount(months_family=12, your_contributions=D(4375)),
            HSAAccount(owner="spouse", months_family=12, your_contributions=D(4375))]
    res = compute_return(state(*both, status=FilingStatus.MFJ))
    assert [f["line_8"] for f in res["form_8889"]] == [D(4375), D(4375)] and res["line_10"] == D(8750)
    both[1].months_family = 6
    with pytest.raises(IncompleteReturnError, match="differs"):
        compute_return(state(*both, status=FilingStatus.MFJ))


def test_legacy_field_and_missing_record():
    s = state(HSAAccount(months_self_only=12))
    s.adjustments.hsa_deduction = D(100)
    with pytest.raises(IncompleteReturnError, match="Both"):
        compute_return(s)
    res = compute_return(state(code_w=1000))
    assert any("Form 8889 is required" in w for w in res["warnings"])
