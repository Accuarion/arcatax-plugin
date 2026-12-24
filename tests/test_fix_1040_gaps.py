"""Schedule 1-A, the student loan limit, the separate other-income items, the 2210 penalty, the AMT and kiddie tax
flags, the year-end figures and carryforwards."""

from decimal import Decimal as D

import pytest

from arcatax.personal import admin_forms
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import IncompleteReturnError, compute_return, load_rules
from arcatax.personal.filing_guide import build_guide
from arcatax.personal.schema import (Adjustments, Box12Entry, CapitalLossCarryovers, FiledReturn, FilingStatus,
                                     Form1099INT, ItemizedDeductions, NewDeductions, OtherIncome, Payments, StateRefund,
                                     TaxFacts, TaxpayerProfile, TaxReturnState, W2Document)


def _state(wages=60000, status=FilingStatus.SINGLE, box12=(), withheld=0, born=1985, **extra):
    w2 = W2Document(box1_wages=D(wages), box3_ss_wages=D(min(wages, 184500)), box5_medicare_wages=D(wages),
                    box2_federal_withheld=D(withheld), box12=[Box12Entry(code=c, amount=D(a)) for c, a in box12])
    return TaxReturnState(profile=TaxpayerProfile(filing_status=status, taxpayer_birth_year=born,
                                                  dependents_confirmed=True), w2s=[w2], **extra)


def test_tips_and_overtime_come_off_after_agi():
    r = compute_return(_state(box12=[("TP", 8000), ("TT", 15000)]))
    assert r["line_11"] == 60000
    assert (r["schedule_1a"]["tips"], r["schedule_1a"]["overtime"]) == (8000, 12500)
    assert r["line_13a"] == 20500
    assert r["line_15"] == 60000 - 16100 - 20500


def test_tips_phaseout_rounds_down_and_car_loan_rounds_up():
    r = compute_return(_state(wages=160500, box12=[("TP", 8000)],
                              new_deductions=NewDeductions(car_loan_interest=D(3000), vehicle_qualifies=True)))
    assert r["schedule_1a"]["tips"] == 7000          # 10,500 over: 10 steps of 100
    assert r["schedule_1a"]["car_loan"] == 0         # 60,500 over: 61 steps of 200 exceeds the interest
    r = compute_return(_state(wages=100500, new_deductions=NewDeductions(car_loan_interest=D(3000),
                                                                          vehicle_qualifies=True)))
    assert r["schedule_1a"]["car_loan"] == 2800


def test_married_filing_separately_gets_no_tips_or_overtime():
    r = compute_return(_state(status=FilingStatus.MFS, box12=[("TP", 8000)]))
    assert r["line_13a"] == 0


def test_student_loan_interest_is_limited():
    r = compute_return(_state(wages=92500, adjustments=Adjustments(student_loan_interest_paid=D(4000))))
    assert r["schedule_1_adjustments"]["student_loan"] == 1250       # half way through the 85,000-100,000 range
    assert r["line_11"] == 92500 - 1250
    with pytest.raises(IncompleteReturnError):
        compute_return(_state(adjustments=Adjustments(student_loan_interest=D(100), student_loan_interest_paid=D(100))))


def test_unemployment_refund_and_gambling():
    refund = StateRefund(amount=D(900), itemized_last_year=True, last_year_itemized_total=D(20000),
                         last_year_standard_deduction=D(15750), last_year_salt_paid=D(12000),
                         last_year_salt_deducted=D(12000))
    r = compute_return(_state(other_income=OtherIncome(unemployment=D(5000), state_refund=refund,
                                                        gambling_winnings=D(2000), gambling_losses=D(3000)),
                              itemized=ItemizedDeductions(home_mortgage_interest=D(20000))))
    assert r["schedule_1_income"] == {"taxable_state_refund": 900, "unemployment": 5000, "gambling_winnings": 2000,
                                      "other": 0}
    assert r["line_8"] == 7900
    assert r["schedule_a"]["gambling_losses"] == 2000                 # 90% of 3,000 is 2,700, capped at winnings
    refund.itemized_last_year = False
    r = compute_return(_state(other_income=OtherIncome(state_refund=refund)))
    assert r["line_8"] == 0


def test_penalty_goes_on_line_38_only_with_last_year_known():
    plain = compute_return(_state(wages=100000))
    assert plain["line_38"] == 0 and plain["form_2210"]["estimate"] > 0
    r = compute_return(_state(wages=100000, payments=Payments(prior_year_total_tax=D(9000), prior_year_agi=D(90000))))
    assert r["line_38"] > 0 and r["line_37"] == r["line_24c"] - r["line_33"] + r["line_38"]
    safe = compute_return(_state(wages=100000, withheld=9000,
                                 payments=Payments(prior_year_total_tax=D(9000), prior_year_agi=D(90000))))
    assert safe["line_38"] == 0


def test_amt_and_kiddie_flags():
    assert compute_return(_state())["amt_screen"]["amt_estimate"] == 0
    r = compute_return(_state(wages=200000, tax_facts=TaxFacts(iso_bargain_element=D(300000))))
    assert r["amt_screen"]["amt_estimate"] > 0 and any("Alternative minimum tax" in w for w in r["warnings"])
    child = _state(wages=0, born=2011)
    child.forms_1099 = [Form1099INT(payer="bank", box1_interest=D(5000))]
    assert compute_return(child)["kiddie_tax_flag"]


def test_qbi_loss_amendment_estimates_and_guide():
    state = _state(wages=100000, carryovers=CapitalLossCarryovers(qbi_loss=D(500)),
                   filed_return=FiledReturn(agi=D(90000), deductions=D(16100), taxable_income=D(73900),
                                            total_tax=D(11000), total_payments=D(11000)))
    r = compute_return(state)
    assert r["carryforwards_to_next_year"]["qbi_loss"] == 500
    assert r["amendment"]["additional_owed"] == r["line_24a"] - 11000 + 11000 - r["line_33"]
    assert r["estimates_next_year"]["needed"]
    guide = build_guide(state, r, load_rules())
    assert "pending IRS approval" in guide["markdown"] and "4868" in guide["markdown"]


def test_schedule_1a_and_schedule_1_lines_for_the_pdfs():
    state = _state(wages=160500, box12=[("TP", 8000)],
                   other_income=OtherIncome(unemployment=D(5000), gambling_winnings=D(200)))
    out, _ = sp.schedules(state, compute_return(state))
    by = {s.form: s for s in out}
    one_a = by["schedule_1a"]
    assert not one_a.skip
    assert [one_a.lines[k] for k in ("5", "9", "12", "13", "14", "15", "44")] == [8000, 8000, 15700, 15, 1500, 6500, 6500]
    assert (by["schedule_1"].lines["7"], by["schedule_1"].lines["8b"]) == (5000, 200)
    fields = sp.field_map(2026)
    assert set(one_a.lines) <= set(fields["schedule_1a"]) and set(by["schedule_1"].lines) <= set(fields["schedule_1"])


def test_admin_form_lines():
    filed = FiledReturn(agi=D(90000), deductions=D(16100), taxable_income=D(73900), total_tax=D(11000),
                        total_payments=D(9000), deduction=D(16100), charity_nonitemizer=D(0), schedule_1a=D(0),
                        qbi=D(0), tax=D(11000), credits=D(0), other_taxes=D(0), withholding=D(9000),
                        estimated_payments=D(0), eic=D(0), refundable_credits=D(0), paid_with_return=D(2000),
                        overpayment=D(0))
    state = _state(wages=100000, withheld=9000, filed_return=filed)
    r = compute_return(state)
    lines, why = admin_forms.form_1040x_lines(state, r)
    assert not why and lines["1_b"] == 10000 and lines["11c_c"] == r["line_24a"]
    assert lines["20"] == r["line_24a"] - 9000 - 2000 == r["amendment"]["additional_owed"]
    assert set(lines) <= set(sp.field_map(2026)["form_1040x"])
    filed.qbi = None
    assert "qbi" in admin_forms.form_1040x_lines(state, r)[1]
    assert admin_forms.balance_for_january(state, r) > 0
