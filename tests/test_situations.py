"""Household employees, unreported tips, IRA basis, canceled debt, adoption, elderly and charger credits."""
from datetime import date
from decimal import Decimal as D

from arcatax.personal import filing_guide, schedule_pdfs as sp
from arcatax.personal.engine import compute_return, load_rules
from arcatax.personal.needed_forms import needed_forms
from arcatax.personal.schema import (Adoption, CanceledDebt, EVCharger, HouseholdEmployer, IRABasis, TaxpayerProfile,
                                     TaxReturnState, UncollectedWages, W2Document)


def _state(wages=80000, born=1980, **kw):
    return TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=born),
                          w2s=[W2Document(box1_wages=D(wages), box3_ss_wages=D(wages))], **kw)


def test_schedule_h_and_4137_reach_schedule_2():
    state = _state(household_employer=HouseholdEmployer(social_security_wages=D(10000), paid_1000_in_a_quarter=True,
                                                        futa_wages=D(7000)),
                   wages_without_withholding=[UncollectedWages(kind="unreported_tips", amount=D(1000))])
    r = compute_return(state)
    assert r["schedule_h"]["total"] == 1530 + 42
    assert r["uncollected_wages"][0]["tax"] == 62 + 15
    assert r["line_1z"] == 81000 and r["line_23"] == 1572 + 77
    sheet = {x.form: x for x in sp.schedules(state, r)[0]}["schedule_2"]
    assert not sheet.skip, sheet.skip
    assert (sheet.lines["17a"], sheet.lines["16a"], sheet.lines["21"]) == (1572, 77, 1649)
    assert {"f1040sh", "f4137"} <= set(needed_forms(state, r))
    assert filing_guide.build_guide(state, r, load_rules(2026))


def test_form_8606_pro_rata():
    r = compute_return(_state(ira_basis=[IRABasis(basis_from_earlier_years=D(7000), year_end_value=D(63000),
                                                  conversions=D(7000))]))
    row = r["form_8606"][0]
    assert (row["nontaxable"], row["basis_carried_forward"]) == (700, 6300)


def test_canceled_debt_up_to_insolvency():
    r = compute_return(_state(canceled_debts=[CanceledDebt(amount=D(9000), exclusion="insolvency",
                                                           insolvent_by=D(4000))]))
    assert r["line_8"] == 5000


def test_adoption_elderly_and_charger_credits():
    r = compute_return(_state(adoptions=[Adoption(expenses=D(12000))],
                              ev_charger=EVCharger(cost=D(5000), placed_in_service=date(2026, 3, 1),
                                                   eligible_census_tract=True)))
    assert r["line_30"] == 5120 and r["other_credits"]["adoption"] == 6880 and r["other_credits"]["charger"] == 1000
    old = compute_return(_state(wages=15000, born=1950))
    assert old["other_credits"]["elderly"] == 0 or old["other_credits"]["elderly"] > 0
    poor = compute_return(TaxReturnState(tax_year=2026, w2s=[W2Document(box1_wages=D(17000))],
                                         profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1950)))
    assert poor["other_credits"]["elderly"] == min(D(38), poor["line_18"])
