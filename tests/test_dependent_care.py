"""Form 2441: the 2026 child and dependent care credit and W-2 box 10 benefits."""
from decimal import Decimal as D

from arcatax.personal.dependent_care import applicable_rate
from arcatax.personal.engine import compute_return as calculate, get_missing_or_clarifying_questions, load_rules
from arcatax.personal.schema import CarePerson, Dependent, DependentCare, TaxpayerProfile, TaxReturnState, W2Document
from arcatax.personal.schedule_pdfs import schedules

RULES = load_rules(2026)


def _state(wages=60000, box10=0, expenses=(8000,), ages=(5,), status="single", care=True, spouse_wages=None):
    kids = [Dependent(name=f"Kid {n}", birth_year=2026 - age, relationship="daughter") for n, age in enumerate(ages)]
    w2s = [W2Document(employer_name="Acme", box1_wages=wages, box2_federal_withheld=6000, box10_dependent_care=box10)]
    if spouse_wages is not None:
        w2s.append(W2Document(employer_name="Beta", owner="spouse", box1_wages=spouse_wages))
    persons = [CarePerson(name=k.name, expenses=x) for k, x in zip(kids, expenses)]
    return TaxReturnState(profile=TaxpayerProfile(filing_status=status, dependents=kids), w2s=w2s,
                          dependent_care=DependentCare(persons=persons) if care else None)


def test_rate_schedule_matches_the_instructions_table():
    r = RULES["dependent_care"]
    for agi, joint, want in ((15000, False, "0.50"), (15001, False, "0.49"), (43000, False, "0.36"),
                             (43001, False, "0.35"), (75000, False, "0.35"), (75001, False, "0.34"),
                             (103001, False, "0.20"), (150000, True, "0.35"), (150001, True, "0.34"),
                             (206001, True, "0.20")):
        assert applicable_rate(D(agi), joint, r) == D(want), (agi, joint)


def test_credit_reaches_form_1040_after_the_dollar_limit():
    result = calculate(_state())
    lines = result["form_2441"]["lines"]
    assert (lines["3"], lines["8"], lines["11"]) == (3000, D("0.35"), 1050)
    assert result["line_20"] == 1050
    assert result["schedule_3_line_1"] == 0
    assert calculate(_state(expenses=(5000, 5000), ages=(5, 8)))["form_2441"]["lines"]["3"] == 6000


def test_no_credit_for_a_child_over_thirteen_or_married_filing_separately():
    assert calculate(_state(ages=(14,)))["line_20"] == 0
    assert calculate(_state(status="mfs"))["form_2441"]["credit"] == 0


def test_joint_credit_is_limited_to_the_lower_earner():
    result = calculate(_state(status="mfj", spouse_wages=1000))
    assert result["form_2441"]["lines"]["6"] == 1000
    assert result["form_2441"]["credit"] == 350


def test_employer_benefits_reduce_the_limit_and_the_excess_is_taxed():
    result = calculate(_state(box10=9000, expenses=(8000, 8000), ages=(5, 8)))
    lines = result["form_2441"]["lines"]
    assert (lines["25"], lines["26"], result["line_1e"]) == (7500, 1500, 1500)
    assert result["line_1z"] == result["line_1a"] + 1500
    assert lines["3"] == 0 and result["form_2441"]["credit"] == 0
    small = calculate(_state(box10=2000, expenses=(8000, 8000), ages=(5, 8)))["form_2441"]
    assert (small["lines"]["26"], small["lines"]["3"], small["credit"]) == (0, 4000, 1400)


def test_benefits_without_care_expenses_are_all_wages():
    result = calculate(_state(box10=5000, care=False))
    assert result["line_1e"] == 5000
    assert any("box 10" in w for w in result["warnings"])
    assert any("child or dependent care" in q for q in get_missing_or_clarifying_questions(_state(care=False)))


def test_form_2441_lines_list_only_expenses_the_plan_did_not_pay():
    state = _state(box10=2000, expenses=(5000, 4000), ages=(5, 8))
    found, notes = schedules(state, calculate(state))
    form = next(x for x in found if x.form == "form_2441")
    assert not form.skip
    assert (form.lines["2_cost_1"], form.lines["2_cost_2"], form.lines["8"]) == (3000, 4000, "35")
    assert any("Part I" in n for n in notes)
