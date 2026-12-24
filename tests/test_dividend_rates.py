"""1099-DIV boxes 2b-2d and the Schedule D Tax Worksheet. Synthetic data only.

Single filer, $60,000 of wages, standard deduction 16,100: ordinary taxable income 43,900. Capital gain
distributions of 10,000 make taxable income 53,900."""

from decimal import Decimal as D

from arcatax.personal.engine import compute_return, load_rules, regular_tax
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import FilingStatus, Form1099DIV, TaxReturnState, W2Document


def state(wages=60000, **div) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.profile.taxpayer_birth_year = 1980
    s.profile.dependents_confirmed = True
    s.w2s.append(W2Document(box1_wages=D(wages)))
    s.forms_1099.append(Form1099DIV(box2a_capital_gain_distributions=D(10000), **div))
    return s


def tax(ti):
    rules = load_rules(2026)
    return regular_tax(D(ti), rules["brackets"]["single"], rules)


def test_collectibles_are_taxed_at_no_more_than_28_percent():
    # All 10,000 is collectibles gain, below the 28% rate: worksheet line 20 lifts line 21 to the whole 53,900,
    # so it is taxed at ordinary rates and nothing is left for line 43.
    res = compute_return(state(box2d_collectibles_gain=D(10000)))
    sheet = res["schedule_d_tax_worksheet"]
    assert sheet["line_21"] == D(53900) and sheet["line_43"] == 0
    assert res["line_16"] == tax(53900) > compute_return(state())["line_16"]
    assert res["schedule_d"]["line_18_rate_28_gain"] == D(10000)


def test_28_percent_cap_applies_at_high_income():
    res = compute_return(state(wages=316100, box2d_collectibles_gain=D(10000)))     # ordinary 300,000, 35% bracket
    assert res["line_16"] == tax(300000) + D(2800)


def test_unrecaptured_1250_is_capped_at_25_percent():
    res = compute_return(state(wages=316100, box2b_unrecaptured_1250_gain=D(4000)))
    sheet = res["schedule_d_tax_worksheet"]
    assert sheet["line_40"] == D(1000)                                   # 4,000 x 25%
    assert res["line_16"] == tax(300000) + D(1000) + D(900)              # other 6,000 at 15%


def test_no_special_gain_uses_the_qualified_dividend_worksheet():
    res = compute_return(state())
    assert res["schedule_d_tax_worksheet"] is None and res["line_16"] == res["qdcg_worksheet"]["tax"]


def test_section_1202_warns_and_the_guide_shows_lines_18_and_19():
    s = state(box2c_section_1202_gain=D(500), box2b_unrecaptured_1250_gain=D(100), box2d_collectibles_gain=D(200))
    res = compute_return(s)
    assert any("box 2c" in w for w in res["warnings"])
    md = build_guide(s, res, load_rules(2026))["markdown"]
    assert "line 18 28% rate gain" in md and "line 19 Unrecaptured" in md
