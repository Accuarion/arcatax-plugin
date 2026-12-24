"""Filing status, dependents, total tax, businesses and state returns carried from 2025. All names are made up.

Positions follow the IRS 2025 Form 1040 and Schedule C (check boxes are 8 points square)."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

canvas = pytest.importorskip("reportlab.pdfgen.canvas")
pytest.importorskip("pdfplumber")

from arcatax import intake, mcp_server as m  # noqa: E402
from arcatax.personal import prior_carry, prior_year  # noqa: E402
from arcatax.schema import ScheduleCBusiness, load_state  # noqa: E402

SECRETS = ["Testwell", "Kiddo", "Junior", "123456789", "987654321", "Secret Widgets"]


def _row(top, label, line_id, amount):
    return [(40, top, label), (470, top, line_id), (510, top, amount)]


# Where tax software prints the check boxes (top left corner of each, about 10 points square).
BOXES = ([(96, y) for y in (220, 234, 248)]
         + [(x, y) for x in (166, 273, 381, 488) for y in (372, 383)]
         + [(x, y) for x in (148, 196, 255, 303, 363, 411, 470, 518) for y in (396, 417)])
COLUMNS = (178, 285, 393, 500)


def _federal():
    page1 = [(40, 30, "Form 1040 U.S. Individual Income Tax Return 2025"),
             (36, 223, "Filing Status"), (112, 223, "Single"), (362, 223, "Head of household (HOH)"),
             (112, 237, "Married filing jointly (even if only one had income)"), (362, 237, "Qualifying surviving spouse"),
             (112, 251, "Married filing separately (MFS)."),
             (37, 320, "Dependents"), *[(x, 318, f"Dependent {i + 1}") for i, x in enumerate(COLUMNS)],
             (91, 330, "(1) First name"), (91, 342, "(2) Last name"), (91, 352, "(3) SSN"),
             (91, 363, "(4) Relationship"), (91, 373, "(5) Check if lived"), (91, 396, "(6) Check if"),
             (91, 418, "(7) Credits"),
             (180, 330, "Kiddo"), (180, 342, "Testwell"), (180, 352, "123456789"), (180, 363, "Daughter"),
             (288, 330, "Junior"), (288, 342, "Testwell"), (288, 352, "987654321"), (288, 363, "Son")]
    for x in COLUMNS:
        page1 += [(x + 1, 375, "Yes"), (x + 1, 386, "And in the U.S."), (x - 17, 397, "Full-time"),
                  (x + 30, 397, "Permanently"), (x - 17, 418, "Child tax"), (x + 30, 418, "Credit for"),
                  (x - 17, 424, "credit"), (x + 30, 424, "other")]
    page1 += _row(753, "11a Subtract line 10 from line 9. This is your adjusted gross income", "11a", "118,000.")
    page2 = [(40, 30, "Form 1040 (2025) Page 2")]
    page2 += _row(38, "11b Amount from line 11a (adjusted gross income)", "11b", "118,000.")
    page2 += _row(135, "14 Add lines 12e, 13a, and 13b", "14", "31,500.")
    page2 += _row(147, "15 Subtract line 14 from line 11b. This is your taxable income", "15", "86,500.")
    page2 += _row(255, "24 Add lines 22 and 23. This is your total tax", "24", "10,432.")
    page2 += _row(363, "27a Earned income credit (EIC)", "27a", "600.")
    page2 += _row(401, "28 Additional child tax credit (ACTC)", "28", "1,700.")
    # married filing jointly; both children lived here; first: child tax credit; second: disabled, other dependent
    marks = [(96, 235), (166, 373), (273, 373), (148, 418), (303, 396), (303, 418)]
    return [page1, page2], [marks, []]


def _schedule_c():
    page = [(216, 36, "SCHEDULE C Profit or Loss From Business"), (40, 50, "(Form 1040)"), (507, 50, "2025"),
            (36, 122, "Secret Widgets consulting"), (450, 110, "B Enter code from instructions"),
            *[(466 + 14 * i, 122, d) for i, d in enumerate("541511")],
            (36, 195, "G Did you materially participate in this business during 2025?"), (526, 195, "Yes"),
            (562, 195, "No")]
    page += _row(257, "1 Gross receipts or sales", "1", "54,000.")
    return [page], [[(514, 195)]]


def _state(year=2025):
    title = [(40, 30, f"{year} California Resident Income Tax Return"), (500, 30, "540")]
    side5 = [(40, 30, f"Form 540 {year} Side 5"),
             (40, 200, "98 Amount of line 95 you want applied to your 2026 estimated tax"), (500, 200, "250.00")]
    return [title, side5], [[], []]


def _pdf(path, *docs):
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for pages, marks in docs:
        for items, ticks in zip(pages, marks):
            c.setFont("Helvetica", 7)
            for x, top, text in items:
                c.drawString(x, 792 - top - 7, text)
            if items[0][2].startswith("Form 1040 U.S."):            # empty boxes are drawn as rounded paths
                for x, top in BOXES:
                    c.roundRect(x, 792 - top - 10, 10, 10, 1)
            for x, top in ticks:
                c.drawString(x + 1.5, 792 - top - 7, "X")
            c.showPage()
    c.save()
    return path


def _parse(tmp_path, *docs):
    path = _pdf(tmp_path / "r.pdf", *docs)
    pages = intake.pdf_pages(path, 150)
    return prior_year.parse(pages, prior_carry.page_marks(path, len(pages)))


def test_reads_status_dependents_business_and_state(tmp_path):
    res = _parse(tmp_path, _federal(), _schedule_c(), _state())
    assert res["ok"], res
    assert res["filing_status"] == "mfj"
    one, two = res["dependents"]
    assert (one["relationship"], one["child_tax_credit_2025"], one["permanently_disabled"]) == ("daughter", True, False)
    assert (two["relationship"], two["child_tax_credit_2025"], two["credit_for_other_dependents_2025"],
            two["permanently_disabled"]) == ("son", False, True, True)
    assert res["amounts"]["refundable_credits"] == D(2300)
    assert res["businesses"][0] == {"key": "business_1", "activity_code": "541511", "material_participation": True,
                                    "gross_receipts_2025": D(54000)}
    assert res["states"] == [{"state": "CA", "form_2025": "resident", "applied_to_2026": D("250.00")}]
    assert not any(secret in str(res) for secret in SECRETS)


def test_unmarked_boxes_are_asked_not_guessed(tmp_path):
    pages, _ = _federal()
    res = _parse(tmp_path, (pages, [[], []]))
    assert res["filing_status"] is None and any("Filing status" in a for a in res["ask"])
    assert not res["dependents"][0]["lived_with_you_over_half_of_2025"]


def test_empty_drawn_boxes_are_not_ticks(tmp_path):
    res = _parse(tmp_path, _federal())
    one, two = res["dependents"]
    assert res["filing_status"] == "mfj"
    assert not (one["full_time_student"] or one["permanently_disabled"] or one["credit_for_other_dependents_2025"])
    assert not two["full_time_student"]


def test_second_page_naming_other_forms_is_still_the_return(tmp_path):
    (one, two), marks = _federal()
    heading = [(40, 40, "Tax and Credits: itemized deductions, qualified business income deduction Form 8995")]
    res = _parse(tmp_path, ([one, two[:1] + heading + two[1:]], marks))
    assert res["amounts"]["total_tax"] == D(10432) and res["amounts"]["refundable_credits"] == D(2300)
    assert "schedule_a" not in res["forms"] and "itemized" not in res["answers"]


def test_amount_set_above_its_label(tmp_path):
    word = lambda text, x, top: intake.Word(text, x, x + 4 * len(text), top, top + 8)  # noqa: E731
    label = [word(t, 100 + 30 * i, 262.5) for i, t in enumerate("This is your total tax".split())]
    page = [*label, word("24", 488, 260.7), word("0", 563, 258.8)]
    assert prior_year.read_line([page], "24", prior_year.LINES["total_tax"][2]) == ("ok", D(0))


def test_state_return_on_its_own(tmp_path):
    res = _parse(tmp_path, _state())
    assert res["ok"] and res["states"][0]["state"] == "CA" and not res["amounts"]
    assert _parse(tmp_path, _state(year=2024))["ok"] is False


@pytest.fixture
def intake_dir(tmp_path):
    folder = tmp_path / "arcatax_home" / "tax_docs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def test_confirm_carries_everything(intake_dir):
    _pdf(intake_dir / "2025.pdf", _federal(), _schedule_c(), _state())
    doc = m.scan_intake_folder()["documents"][0]
    assert doc["kind_guess"] == prior_year.KIND
    read = m.read_prior_year_return(doc["doc_id"])
    assert read["ok"], read
    assert not any(secret in str(read) for secret in SECRETS)

    out = m.confirm_prior_year(
        doc["doc_id"], confirmed_by_user=True,
        dependents={"dependent_1": {"birth_year": 2015, "months_lived_with_you": 12, "has_valid_ssn": True}, "dependent_2": None},
        businesses={"business_1": {"name": "consulting"}})
    assert out["ok"], out
    assert out["still_to_answer"] == []
    s = load_state(2026)
    assert s.profile.filing_status.value == "mfj" and s.profile.dependents_confirmed
    assert [(d.name, d.birth_year, d.relationship) for d in s.profile.dependents] == [("dependent 1", 2015, "daughter")]
    assert s.payments.prior_year_total_tax == D("8132") and s.payments.prior_year_agi == D(118000)
    assert s.schedule_c[0].name == "consulting" and s.schedule_c[0].gross_receipts == 0
    assert s.states["CA"].estimated_payments == D(250)


def test_confirm_without_answers_and_conflicts(intake_dir):
    _pdf(intake_dir / "2025.pdf", _federal(), _schedule_c())
    doc_id = m.scan_intake_folder()["documents"][0]["doc_id"]
    m.update_filing_profile(filing_status="single")
    m.read_prior_year_return(doc_id)
    assert m.confirm_prior_year(doc_id, confirmed_by_user=True)["status"] == "needs_answer"
    out = m.confirm_prior_year(doc_id, confirmed_by_user=True, filing_status_2026="hoh")
    assert out["ok"] and out["still_to_answer"] == ["dependent_1", "dependent_2", "business_1"]
    s = load_state(2026)
    assert s.profile.filing_status.value == "hoh" and not s.profile.dependents and not s.profile.dependents_confirmed
    assert not s.schedule_c


def _loss_business():
    """A Schedule C with a loss, the home office and depreciation forms, and no Form 8995."""
    (sched,), (marks,) = _schedule_c()
    sched = sched + _row(400, "31 Net profit or (loss). Subtract line 30 from line 29.", "31", "(26,000.)")
    home = [(40, 30, "8829 Expenses for Business Use of Your Home 2025"),
            *_row(700, "43 Operating expenses. Subtract line 27 from line 26.", "43", "13,500."),
            *_row(712, "44 Excess casualty losses and depreciation. Subtract line 33 from line 32.", "44", "0.")]
    part1 = [(40, 30, "4562 Depreciation and Amortization 2025"),
             (116, 206, "(a) Description of property"), (287, 206, "(b) Cost"), (417, 206, "(c) Elected cost"),
             (60, 222, "Secret Widgets lathe"), (300, 222, "18,000."), (430, 222, "18,000."),
             (45, 242, "7 Listed property. Enter the amount from line 29"),
             *_row(314, "13 Carryover of disallowed deduction to 2026. Add lines 9 and 10", "13", "700.")]
    part5 = [(40, 30, "Form 4562 (2025) Page 2"),
             (58, 303, "Special depreciation allowance for qualified listed property placed in service"),
             (45, 340, "Van Testwell"), (112, 340, "03/15/2023"), (172, 340, "90"), (190, 340, "%"),
             (58, 422, "Add amounts in column (h), lines 25 through 27."),
             (58, 495, "Total business/investment miles driven during"), (270, 495, "Vehicle"), (300, 495, "1"),
             (270, 505, "9,000"), (58, 518, "Total commuting miles driven during the year"), (270, 520, "200"),
             (58, 531, "Total other personal miles")]
    return [sched, home, part1, part5], [marks, [], [], []]


def test_business_carryovers_assets_and_vehicles(tmp_path):
    res = _parse(tmp_path, _federal(), _loss_business())
    shop = res["businesses"][0]
    assert shop["home_office_operating_carryover"] == D(13500) and shop["section_179_carryover"] == D(700)
    assert res["section_179_items"] == [{"cost": D(18000), "section_179_2025": D(18000)}]
    assert res["vehicles"] == [{"placed_in_service": "03/15/2023", "business_use_pct": D(90),
                                "business_miles_2025": D(9000), "commuting_miles_2025": D(200)}]
    assert any("QBI loss carryforward" in a and "26000" in a for a in res["ask"])
    assert not any(secret in str(res) for secret in SECRETS + ["lathe", "Van "])


def test_confirm_business_carryovers(intake_dir):
    _pdf(intake_dir / "2025.pdf", _federal(), _loss_business())
    doc_id = m.scan_intake_folder()["documents"][0]["doc_id"]
    m.read_prior_year_return(doc_id)
    out = m.confirm_prior_year(doc_id, confirmed_by_user=True, businesses={"business_1": {"name": "shop"}},
                               corrections={"qbi_loss_carryforward": 26000})
    assert out["ok"], out
    s = load_state(2026)
    shop = s.schedule_c[0]
    assert shop.home_office.operating_carryover == D(13500) and shop.section_179_carryover == D(700)
    assert s.carryovers.qbi_loss == D(26000)
    listed = m.get_checklist()
    assert listed["last_year_section_179_items"] and listed["last_year_vehicles"]


@pytest.mark.parametrize("method, deducted, warns", [("actual", 14500, False), ("none", 0, True)])
def test_home_office_carryover_is_used_with_actual_expenses(tmp_path, method, deducted, warns):
    m.update_filing_profile(filing_status="single", taxpayer_birth_year=1980, dependents=[])
    m.upsert_schedule_c(ScheduleCBusiness.model_validate({
        "id": "shop", "name": "shop", "gross_receipts": 50000,
        "home_office": {"method": method, "actual_expenses": 1000 if method == "actual" else 0,
                        "operating_carryover": 13500}}))
    out = m.calculate_1040_return()
    assert float(out["result"]["schedule_c"][0]["home_office"]) == deducted
    assert ("home office expense carries past" in str(out)) is warns


@pytest.mark.parametrize("wages, asked", [(0, True), (40000, False)])
def test_nol_is_asked_only_when_the_loss_is_more_than_the_wages(wages, asked):
    value = {"wages": D(wages), "taxable_income": D(0), "agi": D(wages - 26000 + 20000), "deductions": D(31500)}
    asks = prior_year.loss_asks({}, [{"net_profit_2025": D(-26000)}], value)
    assert any("Net operating loss" in a for a in asks) is asked


def test_checklist_after_confirm(intake_dir):
    _pdf(intake_dir / "2025.pdf", _federal(), _schedule_c())
    doc_id = m.scan_intake_folder()["documents"][0]["doc_id"]
    assert m.scan_intake_folder()["documents"][0]["pages"] == 3
    m.read_prior_year_return(doc_id)
    missing = m.confirm_prior_year(doc_id, confirmed_by_user=True, dependents={"dependent_1": {"birth_year": 2015}})
    assert missing["ok"] is False and not load_state(2026).profile.dependents
    assert m.confirm_prior_year(doc_id, confirmed_by_user=True, businesses={"business_1": {"name": "consulting"}})["ok"]
    status = {i["id"]: i["status"] for i in m.get_checklist()["items"]}
    assert status["prior_year"] == "done" and status["self_employment"] == "to_do"
    m.upsert_schedule_c(ScheduleCBusiness.model_validate({"id": load_state(2026).schedule_c[0].id,
                                                          "name": "consulting", "gross_receipts": 100}))
    assert {i["id"]: i["status"] for i in m.get_checklist()["items"]}["self_employment"] == "done"
