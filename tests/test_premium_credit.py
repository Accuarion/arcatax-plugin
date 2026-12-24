"""Form 8962: the premium tax credit."""
from decimal import Decimal as D

from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.premium_credit import applicable_figure, poverty_line
from arcatax.personal.schema import Marketplace, MarketplacePeriod, TaxpayerProfile, TaxReturnState, W2Document

RULES = load_rules(2026)
ALL_YEAR = list(range(1, 13))


def _state(wages=35000, advance=400, months=ALL_YEAR, status="single"):
    period = MarketplacePeriod(months=months, premium=500, benchmark_premium=480, advance_payment=advance)
    return TaxReturnState(profile=TaxpayerProfile(filing_status=status, taxpayer_birth_year=1985),
                          w2s=[W2Document(employer_name="Acme", box1_wages=wages, box2_federal_withheld=3000)],
                          marketplace=Marketplace(periods=[period]))


def test_applicable_figure_matches_table_2():
    for percent, want in ((99, "0.0210"), (132, "0.0210"), (133, "0.0314"), (182, "0.0573"), (232, "0.0778"),
                          (282, "0.0941"), (299, "0.0993"), (300, "0.0996"), (400, "0.0996")):
        assert applicable_figure(percent, RULES) == D(want), percent
    assert poverty_line("contiguous", 8, RULES) == 54150 and poverty_line("alaska", 3, RULES) == 33310


def test_extra_credit_is_refunded_on_line_31():
    result = compute_return(_state(advance=100))
    lines = result["form_8962"]["lines"]
    assert (lines["5"], lines["7"], lines["8a"]) == (223, D("0.0745"), 2608)
    assert (lines["11e"], lines["11f"], lines["26"]) == (3152, 1200, 1952)
    assert result["line_31"] == 1952 and result["line_17"] == 0


def test_excess_advance_is_repaid_in_full():
    result = compute_return(_state())
    assert (result["line_17"], result["line_18"] - result["line_16"]) == (1648, 1648)
    state = _state()
    found, _ = sp.schedules(state, compute_return(state))
    two = next(s for s in found if s.form == "schedule_2")
    assert not two.skip and two.lines["1a"] == two.lines["3"] == 1648


def test_over_400_percent_or_married_separately_repays_everything():
    for state in (_state(wages=70000), _state(status="mfs")):
        result = compute_return(state)
        assert (result["form_8962"]["lines"]["24"], result["line_17"]) == (0, 4800)


def test_part_year_coverage_uses_the_monthly_lines():
    lines = compute_return(_state(months=[3, 4]))["form_8962"]["lines"]
    assert (lines["14a"], lines["14c"], lines["15e"], lines["25"]) == (500, 217, 263, 800)
    assert "11a" not in lines and "12a" not in lines
