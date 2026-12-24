"""Schedules 1, 2, 3 and SE: line values tie to the Form 1040, and nothing is written onto a form that changed.
The blank forms here are made up, with the field names and descriptions from the committed field map."""

from decimal import Decimal

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from arcatax.core.paths import returns_dir
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (Adjustments, Dependent, FilingStatus, CapitalLossCarryovers, Form1099B, Form1099DIV, Form1099INT, Form1099NEC, HSAAccount, OtherIncome, ScheduleCBusiness, RentalExpenses, ScheduleCExpenses, ScheduleERental, TaxpayerProfile,
                                     TaxReturnState, W2Document)

D = Decimal
HEADINGS = {"schedule_1": "SCHEDULE 1 (Form 1040) {y}", "schedule_2": "SCHEDULE 2 (Form 1040) {y}",
            "schedule_3": "SCHEDULE 3 (Form 1040) {y}", "schedule_se": "OMB No. 1545-0074 {y}",
            "form_8889": "OMB No. 1545-0074 {y}", "form_8949": "Form 8949 {y}", "form_2441": "OMB No. 1545-0074 {y}", "form_5329": "OMB No. 1545-0074 {y}", "form_8962": "OMB No. 1545-0074 {y}", "form_8863": "OMB No. 1545-0074 {y}", "form_8880": "OMB No. 1545-0074 {y}", "form_7203": "Form 7203 (Rev. December 2022)", "form_4562": "OMB No. 1545-0074 {y}", "form_8959": "Form 8959 {y}", "form_4797": "OMB No. 1545-0184 {y}", "form_8995": "Form 8995 {y}", "form_8995a": "Form 8995-A {y}", "form_8582": "Form 8582 {y}",
            "form_8960": "OMB No. 1545-2227 {y}",
            "schedule_b": "SCHEDULE B (Form 1040) {y}", "schedule_a": "SCHEDULE A (Form 1040) {y}", "schedule_1a": "SCHEDULE 1-A (Form 1040) {y}",
            "schedule_8812": "SCHEDULE 8812 (Form 1040) {y}", "schedule_c": "SCHEDULE C (Form 1040) {y}", "schedule_d": "SCHEDULE D (Form 1040) {y}", "schedule_e": "OMB No. 1545-0074 {y}", "schedule_eic": "SCHEDULE EIC (Form 1040) {y}", "schedule_f": "OMB No. 1545-0074 {y}", "form_1125a": "Form 1125-A (Rev. 11-2024)", "form_8825": "Form 8825 (Rev. 12-2025)", "schedule_d_1120s": "Schedule D (Form 1120-S) {y}", "schedule_d_1065": "Schedule D (Form 1065) {y}"}


def _state(**extra):
    return TaxReturnState(
        profile=TaxpayerProfile(filing_status=FilingStatus.SINGLE, taxpayer_birth_year=1985, dependents_confirmed=True),
        schedule_c=[ScheduleCBusiness(name="side gig", gross_receipts=D(60000))], **extra)


def _by_form(state):
    out, notes = sp.schedules(state, compute_return(state))
    return {s.form: s for s in out}, notes


def _fake_blank(form, year=2026, change=None):
    path = sp.blank_path(form, year)
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path))
    c.drawString(40, 800, HEADINGS[form].format(y=year))
    for i, (line, f) in enumerate(sp.field_map(2026)[form].items()):
        tip = "something else" if line == change else f["description"]
        c.acroForm.textfield(name=f["field"], tooltip=tip, x=40, y=760 - 14 * i, width=80, height=12)
    c.save()
    return path


def test_self_employment_return_ties_to_form_1040():
    state = _state()
    r = compute_return(state)
    by, _ = _by_form(state)
    assert set(by) == {"schedule_1", "schedule_2", "schedule_c", "schedule_se", "form_8995"}
    assert not any(s.skip for s in by.values())
    # 60,000 x 92.35% = 55,410; x 12.4% = 6,871; x 2.9% = 1,607; total 8,478; half 4,239
    se = by["schedule_se"].lines
    assert (se["4a"], se["10"], se["11"], se["12"], se["13"]) == (55410, 6871, 1607, 8478, 4239)
    assert by["schedule_1"].lines["3"] == 60000 == by["schedule_1"].lines["10"] == r["line_8"]
    assert by["schedule_1"].lines["15"] == 4239 == by["schedule_1"].lines["26"] == r["line_10"]
    assert by["schedule_2"].lines["4"] == 8478 == by["schedule_2"].lines["21"] == r["line_23"]


def test_wages_above_the_wage_base_leave_only_medicare():
    state = _state(w2s=[W2Document(box1_wages=D(200000), box3_ss_wages=D(184500), box5_medicare_wages=D(200000))])
    by, _ = _by_form(state)
    se = by["schedule_se"].lines
    assert se["9"] == 0 and se["10"] == 0 and se["11"] == se["12"] == 1607
    assert not by["schedule_se"].skip and not by["schedule_2"].skip


def test_high_income_return_adds_forms_8959_and_8960():
    state = _state(w2s=[W2Document(box1_wages=D(250000), box3_ss_wages=D(184500), box5_medicare_wages=D(250000),
                                   box6_medicare_withheld=D(4075))],
                   forms_1099=[Form1099INT(box1_interest=D(10000))])
    by, _ = _by_form(state)
    a, n = by["form_8959"], by["form_8960"]
    assert not a.skip and not n.skip
    # (250,000 - 200,000) x 0.9% = 450; SE earnings 55,410 x 0.9% = 499; withheld 4,075 - 3,625 = 450
    assert (a.lines["7"], a.lines["18"], a.lines["21"], a.lines["24"]) == (450, 499, 3625, 450)
    assert (n.lines["8"], n.lines["17"]) == (10000, 380)


@pytest.mark.parametrize("status, born, line_3, line_7", [("single", 1985, 4400, 0), ("single", 1965, 5400, 0),
                                                           ("mfj", 1965, 8750, 1000)])
def test_form_8889_puts_the_catch_up_on_the_right_line(status, born, line_3, line_7):
    state = _state(hsa=[HSAAccount(months_self_only=0 if status == "mfj" else 12,
                                   months_family=12 if status == "mfj" else 0, your_contributions=D(3000))])
    state.profile.filing_status = FilingStatus(status)
    state.profile.taxpayer_birth_year = born
    state.profile.spouse_birth_year = 1990
    f = _by_form(state)[0]["form_8889"]
    assert not f.skip and f.lines["3"] == line_3 and f.lines.get("7", 0) == line_7 and f.lines["13"] == 3000


def test_refundable_child_credit_includes_the_unused_other_dependent_credit():
    # Schedule 8812 line 16a is line 12 less line 14, so the $500 for another dependent is not lost.
    state = _state(w2s=[W2Document(box1_wages=D(34000), box3_ss_wages=D(34000), box5_medicare_wages=D(34000))])
    state.schedule_c = []
    state.profile.filing_status = FilingStatus.HOH
    state.profile.dependents = [Dependent(name="Kid", birth_year=2018), Dependent(name="Parent", birth_year=2005)]
    by, r = _by_form(state)[0], compute_return(state)
    f = by["schedule_8812"]
    assert not f.skip, f.skip
    assert f.lines["12"] == 2700 and f.lines["14"] == r["line_19"] > 500
    assert f.lines["27"] == r["line_28"] == min(f.lines["16a"], 1700)


def test_senior_deduction_fills_schedule_1a():
    state = _state()
    state.profile.taxpayer_birth_year = 1950
    by, r = _by_form(state)[0], compute_return(state)
    assert not by["schedule_1a"].skip and by["schedule_1a"].lines["44"] == r["line_13a"] > 0


def test_schedule_b_lists_each_payer():
    state = _state(forms_1099=[Form1099INT(payer="Bank A", box1_interest=D(1000)),
                               Form1099INT(payer="Bank B", box1_interest=D(900)),
                               Form1099DIV(payer="Fund", box1a_ordinary_dividends=D(2000))])
    by, r = _by_form(state)[0], compute_return(state)
    b = by["schedule_b"]
    assert not b.skip and b.lines["name_1_2"] == "Bank B" and b.lines["4"] == r["line_2b"] == 1900
    assert b.lines["6"] == 2000


def test_lump_amounts_are_flagged():
    state = _state(other_income=OtherIncome(other_income=D(500)), adjustments=Adjustments(other_adjustments=D(100)))
    by, notes = _by_form(state)
    assert by["schedule_1"].lines["8z"] == 500 and by["schedule_1"].lines["24z"] == 100
    assert not by["schedule_1"].skip and len(notes) == 4


def test_a_total_that_disagrees_with_form_1040_is_not_filled():
    state = _state()
    r = compute_return(state)
    r["line_8"] += 1000
    r["line_23"] += 1000
    out, _ = sp.schedules(state, r)
    by = {s.form: s for s in out}
    assert "line 8" in by["schedule_1"].skip and "line 23" in by["schedule_2"].skip


@pytest.fixture
def blanks():
    for form in ("schedule_1", "schedule_2", "schedule_c", "schedule_se", "form_8995"):
        _fake_blank(form)


def test_fills_numbers_only_and_removes_stale_drafts(blanks):
    state = _state()
    stale = returns_dir() / "2026_Schedule3_Draft.pdf"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"old")
    out = sp.fill_schedules(state, compute_return(state))
    assert out["not_filled"] == [] and len(out["files"]) == 5 and not stale.exists()
    fields = PdfReader(str(returns_dir() / "2026_ScheduleSE_taxpayer_Draft.pdf")).get_fields()
    name = sp.field_map(2026)["schedule_se"]["12"]["field"]
    assert fields[name]["/V"] == "8478"


def test_changed_wrong_year_or_missing_blank_is_reported(blanks):
    state = _state()
    _fake_blank("schedule_1", change="3")
    _fake_blank("schedule_2", year=2026).unlink()
    out = sp.fill_schedules(state, compute_return(state))
    reasons = {x["form"]: x["reason"] for x in out["not_filled"]}
    assert "changed" in reasons["Schedule 1"] and "not on this computer" in reasons["Schedule 2"]
    assert len(out["files"]) == 3                  # Schedule SE, Schedule C and Form 8995 still fill


def test_foreign_tax_credit_goes_on_schedule_3_and_reduces_the_child_credit_limit():
    state = _state(forms_1099=[Form1099DIV(payer="Fund", box1a_ordinary_dividends=D(5000), box7_foreign_tax_paid=D(200))])
    state.profile.dependents = [Dependent(name="Kid", birth_year=2018)]
    by, r = _by_form(state)[0], compute_return(state)
    three, eight = by["schedule_3"], by["schedule_8812"]
    assert not three.skip and three.lines["1"] == three.lines["8"] == r["line_20"] == 200
    assert not eight.skip, eight.skip
    assert eight.lines["13"] == r["line_18"] - 200


def test_earned_income_credit_fills_schedule_eic():
    state = _state(w2s=[W2Document(box1_wages=D(18000), box3_ss_wages=D(18000), box5_medicare_wages=D(18000))])
    state.schedule_c = []
    state.profile.eitc_requirements_met = True
    state.profile.dependents = [Dependent(name="Kid", birth_year=2018, relationship="daughter")]
    by, r = _by_form(state)[0], compute_return(state)
    eic = by["schedule_eic"]
    assert r["line_27"] > 0 and not eic.skip
    assert eic.lines["1_1"] == "Kid" and eic.lines["5_1"] == "daughter" and eic.lines["6_1"] == "12"
    assert "".join(eic.lines[f"3_1_{i}"] for i in range(1, 5)) == "2018"


def test_schedule_c_lines_tie_to_the_engine_profit():
    state = _state()
    state.schedule_c = [ScheduleCBusiness(name="shop", gross_receipts=D("60000.40"),
                                          expenses=ScheduleCExpenses(supplies=D("1000.40"), meals=D(500), other=D(200)))]
    by, r = _by_form(state)[0], compute_return(state)
    c = by["schedule_c"]
    assert not c.skip, c.skip
    assert (c.lines["22"], c.lines["24b"], c.lines["27b"], c.lines["48"]) == (1000, 250, 200, 200)
    assert c.lines["31"] == r["schedule_c"][0]["net_profit"]


def test_1099_nec_pay_is_on_schedule_c_line_1():
    state = _state(forms_1099=[Form1099NEC(box1_nonemployee_compensation=D(5000))])
    assert _by_form(state)[0]["schedule_c"].lines["1"] == 65000


def test_schedule_d_takes_carryovers_and_distributions_but_not_sales():
    state = _state(forms_1099=[Form1099DIV(payer="Fund", box1a_ordinary_dividends=D(100),
                                           box2a_capital_gain_distributions=D(1000))],
                   carryovers=CapitalLossCarryovers(long_term=D(5000)))
    by, r = _by_form(state)[0], compute_return(state)
    d = by["schedule_d"]
    assert not d.skip, d.skip
    assert (d.lines["13"], d.lines["14"], d.lines["16"], d.lines["21"]) == (1000, 5000, -4000, 3000)
    state.forms_1099.append(Form1099B(description="100 shares", term="long", proceeds=D(10), cost_basis=D(5)))
    assert "box 12" in _by_form(state)[0]["schedule_d"].skip


def test_schedule_e_shows_the_loss_allowed_after_the_passive_limit():
    state = _state(w2s=[W2Document(box1_wages=D(130000), box3_ss_wages=D(130000), box5_medicare_wages=D(130000))],
                   schedule_e=[ScheduleERental(property_description="Duplex", rents_received=D(12000),
                                               expenses=RentalExpenses(repairs=D(40000), taxes=D(2000)))])
    state.schedule_c = []
    by, r = _by_form(state)[0], compute_return(state)
    e = by["schedule_e"]
    assert not e.skip, e.skip
    assert e.lines["21_A"] == -30000 and e.lines["22_A"] == -r["schedule_e"]["passive_allowed"] == 10000
    assert e.lines["26"] == -10000


def test_passive_allowance_stops_at_line_1d_and_form_8582_ties():
    # Active rentals net to a 20,000 loss; the other passive loss cannot use the rental allowance (line 4).
    rentals = [ScheduleERental(property_description="A", rents_received=D(10000)),
               ScheduleERental(property_description="B", expenses=RentalExpenses(repairs=D(30000))),
               ScheduleERental(property_description="C", expenses=RentalExpenses(repairs=D(20000)),
                               active_participation=False)]
    state = _state(schedule_e=rentals)
    state.schedule_c = []
    state.w2s = [W2Document(box1_wages=D(80000), box3_ss_wages=D(80000), box5_medicare_wages=D(80000))]
    by, r = _by_form(state)[0], compute_return(state)
    assert r["schedule_e"]["passive_allowed"] == -20000 and r["schedule_e"]["passive_suspended"] == 20000
    f = by["form_8582"]
    assert not f.skip, f.skip
    assert (f.lines["1d"], f.lines["3"], f.lines["4"], f.lines["9"], f.lines["11"]) == (-20000, -40000, 20000, 20000, 30000)
    assert by["schedule_e"].lines["22_B"] + by["schedule_e"].lines["22_C"] == 30000
