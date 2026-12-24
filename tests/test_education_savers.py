"""Forms 8863 and 8880."""
from decimal import Decimal as D

from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return, get_missing_or_clarifying_questions, load_rules
from arcatax.personal.credits import savers_rate
from arcatax.personal.schema import (Box12Entry, Education, EducationStudent, RetirementSavings, TaxpayerProfile,
                                     TaxReturnState, W2Document)


def _state(wages=45000, status="single", born=1985, students=(), deferred=0, savings=None):
    box12 = [Box12Entry(code="D", amount=deferred)] if deferred else []
    return TaxReturnState(
        profile=TaxpayerProfile(filing_status=status, taxpayer_birth_year=born, spouse_birth_year=1986),
        w2s=[W2Document(employer_name="Acme", box1_wages=wages, box2_federal_withheld=4000, box12=box12)],
        education=Education(students=list(students)) if students else None, retirement_savings=savings)


AOTC = EducationStudent(name="Alex", expenses=5000, american_opportunity_eligible=True)


def test_american_opportunity_splits_refundable_and_nonrefundable():
    result = compute_return(_state(students=[AOTC]))
    assert (result["line_29"], result["form_8863"]["nonrefundable"]) == (1000, 1500)
    assert result["line_20"] == 1500
    assert result["line_33"] == 4000 + 1000


def test_lifetime_learning_and_phaseout():
    llc = EducationStudent(name="Alex", expenses=12000)
    assert compute_return(_state(students=[llc]))["form_8863"]["nonrefundable"] == 2000
    half = compute_return(_state(wages=85000, students=[llc]))["form_8863"]
    assert (half["lines"]["17"], half["nonrefundable"]) == (D("0.500"), 1000)
    assert compute_return(_state(wages=95000, students=[llc]))["line_20"] == 0


def test_no_refund_under_24_unless_confirmed_and_no_credit_married_separately():
    assert compute_return(_state(born=2004, students=[AOTC]))["line_29"] == 0
    assert compute_return(_state(status="mfs", students=[AOTC]))["line_20"] == 0


def test_savers_rates_follow_the_form_table():
    rules = load_rules(2026)
    for agi, status, want in ((24250, "single", "0.5"), (24251, "single", "0.2"), (40251, "single", "0"),
                              (48500, "mfj", "0.5"), (80500, "mfj", "0.1"), (36376, "hoh", "0.2")):
        assert savers_rate(D(agi), status, rules) == D(want), (agi, status)


def test_savers_credit_waits_for_the_answers_then_uses_w2_deferrals():
    state = _state(wages=30000, deferred=3000)
    result = compute_return(state)
    assert result["form_8880"]["credit"] == 0
    assert any("saver's credit" in q for q in get_missing_or_clarifying_questions(state, result))
    answered = _state(wages=30000, deferred=3000, savings=RetirementSavings())
    got = compute_return(answered)["form_8880"]
    assert (got["lines"]["2_a"], got["lines"]["6_a"], got["credit"]) == (3000, 2000, 200)
    assert compute_return(_state(wages=30000, deferred=3000, born=2010, savings=RetirementSavings()))["line_20"] == 0


def test_forms_are_built_with_one_page_two_per_student():
    state = _state(status="mfj", students=[AOTC, EducationStudent(name="Pat", expenses=3000)], deferred=3000,
                   savings=RetirementSavings())
    found, _ = sp.schedules(state, compute_return(state))
    copies = [s for s in found if s.form == "form_8863"]
    assert [c.suffix for c in copies] == ["_1", "_2"]
    assert copies[0].lines["6_digits"] == "000" and copies[1].lines == {"31": 3000, "20": "Pat"}
