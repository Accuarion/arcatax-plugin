"""Earned income credit. Synthetic data only.

Expected amounts are rows of the 2026 EIC Table in IRS Publication 596."""

from decimal import Decimal as D

import pytest

from arcatax.personal.eitc import table_credit
from arcatax.personal.engine import compute_return, get_missing_or_clarifying_questions, load_rules
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import Box12Entry, Dependent, FilingStatus, Form1099INT, TaxReturnState, W2Document


@pytest.mark.parametrize("low,children,joint,expected", [
    (1, 0, False, 2), (2500, 0, False, 193), (2500, 3, False, 1136), (10850, 0, False, 664),
    (13000, 1, False, 4427), (18250, 2, False, 7316), (31150, 1, True, 4427), (19450, 0, False, 5),
    (19500, 0, False, 2), (25000, 0, True, 137), (25000, 1, False, 4246), (45000, 3, False, 3780),
    (48200, 2, True, 3722), (51550, 1, False, 3),
])
def test_matches_the_irs_table(low, children, joint, expected):
    assert table_credit(D(low), children, joint, load_rules(2026)["eitc"]) == D(expected)


def test_no_credit_at_the_income_limit():
    r = load_rules(2026)["eitc"]
    assert table_credit(D(51593), 1, False, r) == 0 and table_credit(D(0), 1, False, r) == 0


def state(wages=25000, status=FilingStatus.SINGLE, kids=1, confirmed=True, born=1990) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = status
    s.profile.taxpayer_birth_year = born
    s.profile.dependents_confirmed = True
    s.profile.eitc_requirements_met = confirmed
    s.profile.dependents = [Dependent(name=f"Kid{i}", birth_year=2015 + i) for i in range(kids)]
    s.w2s.append(W2Document(box1_wages=D(wages)))
    return s


def test_one_child_reaches_line_27_and_the_refund():
    res = compute_return(state())
    assert res["line_27"] == D(4246)
    assert res["line_32a"] == D(4246) + res["line_28"]
    assert any("Schedule 3-A is required" in w for w in res["warnings"])
    md = build_guide(state(), res, load_rules(2026))["markdown"]
    assert "Schedule EIC" in md and "Earned income credit" in md


def test_not_claimed_until_confirmed():
    res = compute_return(state(confirmed=None))
    assert res["line_27"] == 0 and res["eitc"]["possible_credit"] == D(4246)
    assert any("NOT included until you confirm" in w for w in res["warnings"])
    assert any("earned income credit" in q for q in get_missing_or_clarifying_questions(state(confirmed=None), res))
    assert compute_return(state(confirmed=False))["line_27"] == 0


def test_child_tests():
    assert compute_return(state(kids=3))["eitc"]["children"] == 3
    for change in ({"birth_year": 2005}, {"months_lived_with_you": 6}, {"relationship": "parent"},
                   {"has_valid_ssn": False}):
        s = state()
        s.profile.dependents = [s.profile.dependents[0].model_copy(update=change)]
        assert compute_return(s)["line_27"] == 0, change          # childless credit ends at 19,540
    for change in ({"birth_year": 2005, "full_time_student": True}, {"birth_year": 1995, "permanently_disabled": True}):
        s = state()
        s.profile.dependents = [s.profile.dependents[0].model_copy(update=change)]
        assert compute_return(s)["eitc"]["children"] == 1, change


@pytest.mark.parametrize("born,expected", [(1961, 0), (1962, 659), (2001, 659), (2002, 0)])
def test_childless_age_limits(born, expected):
    # The 10,900 row of the table, just past the 10,860 start of the phaseout: 659.
    assert compute_return(state(wages=10900, kids=0, born=born))["line_27"] == D(expected)


def test_investment_income_limit():
    s = state()
    s.forms_1099.append(Form1099INT(box1_interest=D(12201)))
    res = compute_return(s)
    assert res["line_27"] == 0 and any("investment income" in w for w in res["warnings"])


def test_agi_above_earned_income_uses_the_smaller_credit():
    s = state()
    s.forms_1099.append(Form1099INT(box1_interest=D(8000)))     # AGI 33,000
    r = load_rules(2026)["eitc"]
    assert compute_return(s)["line_27"] == table_credit(D(33000), 1, False, r)


def test_married_filing_separately_needs_the_separation_rule():
    assert compute_return(state(status=FilingStatus.MFS))["line_27"] == 0
    s = state(status=FilingStatus.MFS)
    s.profile.separated_last_six_months = True
    assert compute_return(s)["line_27"] == D(4246)


def test_combat_pay_is_elected_only_when_it_helps():
    s = state(wages=3000)
    s.w2s[0].box12 = [Box12Entry(code="Q", amount=D(10000))]
    res = compute_return(s)
    assert res["line_27"] == D(4427) and res["eitc"]["combat_pay_included"] == D(10000)
    s.w2s[0].box1_wages = D(25000)
    assert compute_return(s)["eitc"]["combat_pay_included"] == 0
