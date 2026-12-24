"""Excess Social Security withholding (Schedule 3 line 11 -> Form 1040 line 31). Synthetic data only.

2026 maximum: 184,500 x 6.2% = 11,439 (SSA contribution and benefit base; IRS Tax Topic 608)."""

from decimal import Decimal as D

from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import FilingStatus, TaxReturnState, W2Document


def w2(withheld, name, owner="taxpayer") -> W2Document:
    wages = D(withheld) / D("0.062")
    return W2Document(employer_name=name, owner=owner, box1_wages=wages.quantize(D(1)),
                      box3_ss_wages=wages.quantize(D(1)), box4_ss_withheld=D(withheld))


def state(*w2s, status=FilingStatus.SINGLE) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = status
    s.profile.taxpayer_birth_year = 1970
    s.profile.dependents_confirmed = True
    s.w2s.extend(w2s)
    return s


def test_two_employers_over_the_maximum():
    s = state(w2(7440, "first job"), w2(6200, "second job"))        # 13,640 - 11,439 = 2,201
    res = compute_return(s)
    assert res["line_31"] == res["line_32a"] == res["line_32c"] == D(2201)
    assert res["line_33"] == res["line_25d"] + D(2201)
    assert not any("Schedule 3-A" in w for w in res["warnings"])
    guide = build_guide(s, res, load_rules(2026))
    forms = [x["form"] for x in guide["sections"]]
    assert any(f.startswith("Schedule 3 (") for f in forms) and not any(f.startswith("Schedule 3-A") for f in forms)
    assert ("31", 2201) in {(c["line"], c["expected"]) for c in guide["check_figures"]}


def test_under_the_maximum_gives_nothing():
    assert compute_return(state(w2(5000, "first job"), w2(6000, "second job")))["line_31"] == 0


def test_one_employer_is_not_a_credit():
    res = compute_return(state(w2(12000, "day job")))
    assert res["line_31"] == 0 and any("Form 843" in w for w in res["warnings"])
    # two W-2s under one nickname are one employer
    res = compute_return(state(w2(7440, "day job"), w2(6200, "Day Job")))
    assert res["line_31"] == 0


def test_one_employer_part_over_the_maximum_is_capped():
    res = compute_return(state(w2(12000, "first job"), w2(1000, "second job")))      # 11,439 + 1,000 - 11,439
    assert res["line_31"] == D(1000)


def test_spouses_are_figured_separately():
    res = compute_return(state(w2(9000, "first job"), w2(9000, "other job", owner="spouse"), status=FilingStatus.MFJ))
    assert res["line_31"] == 0


def test_default_nicknames_are_separate_employers():
    res = compute_return(state(w2(7440, "W-2"), w2(6200, "W-2")))
    assert res["line_31"] == D(2201) and any("same nickname" in w for w in res["warnings"])
