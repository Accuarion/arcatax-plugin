"""Foreign tax on 1099-INT / 1099-DIV claimed without Form 1116 (IRC 904(j): $300, $600 joint). Synthetic data only."""

from decimal import Decimal as D

from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import (
    Dependent,
    FilingStatus,
    Form1099DIV,
    Form1099INT,
    TaxReturnState,
    W2Document,
)


def state(int_tax=0, div_tax=0, wages=60000, status=FilingStatus.SINGLE) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = status
    s.profile.taxpayer_birth_year = 1980
    s.profile.spouse_birth_year = 1980
    s.profile.dependents_confirmed = True
    if wages:
        s.w2s.append(W2Document(box1_wages=D(wages)))
    s.forms_1099 += [Form1099INT(box6_foreign_tax_paid=D(int_tax)),
                     Form1099DIV(box1a_ordinary_dividends=D(1000), box7_foreign_tax_paid=D(div_tax))]
    return s


def test_credit_adds_both_forms_and_reduces_tax():
    s = state(40, 110)
    res = compute_return(s)
    base = compute_return(state())
    assert res["line_20"] == res["line_21"] == D(150)
    assert res["line_24a"] == base["line_24a"] - D(150)
    guide = build_guide(s, res, load_rules(2026))
    assert ("20", 150) in {(c["line"], c["expected"]) for c in guide["check_figures"]}
    assert any(x["form"].startswith("Schedule 3 (") for x in guide["sections"])


def test_over_the_limit_takes_no_credit():
    res = compute_return(state(div_tax=301))
    assert res["line_20"] == 0 and any("Form 1116" in w and "too high" in w for w in res["warnings"])
    assert compute_return(state(div_tax=600, status=FilingStatus.MFJ))["line_20"] == D(600)
    assert compute_return(state(div_tax=301, status=FilingStatus.MFS))["line_20"] == 0


def test_credit_cannot_exceed_tax_and_comes_before_the_child_credit():
    assert compute_return(state(div_tax=100, wages=0))["line_20"] == 0          # no tax to reduce
    s = state(div_tax=200, wages=40000)
    s.profile.dependents.append(Dependent(name="Sam", birth_year=2018))
    res = compute_return(s)
    assert res["line_19"] == min(D(2200), res["line_18"] - D(200)) and res["line_22"] >= 0
