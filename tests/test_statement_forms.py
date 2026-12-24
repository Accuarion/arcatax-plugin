"""Reading the other information forms, and how 1099-G / K / MISC reach the return. All data is made up."""

from decimal import Decimal

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from arcatax import mcp_server as m
from arcatax.schema import load_state


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "ArcaTax"
    monkeypatch.setenv("ARCATAX_HOME", str(home))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    (home / "tax_docs").mkdir(parents=True)
    return home


def form(env, title, rows):
    c = canvas.Canvas(str(env / "tax_docs" / "x.pdf"), pagesize=letter)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, 800, f"{title} 2026")
    c.setFont("Helvetica", 9)
    y = 640
    for label, *values in rows:
        c.drawString(50, y, label)
        for i, v in enumerate(reversed(values)):
            c.drawRightString(560 - 80 * i, y, v)
        y -= 20
    c.save()
    (doc,) = m.scan_intake_folder()["documents"]
    return doc


SAVED = {
    "1099-R": ("Form 1099-R Distributions From Pensions", [("1 Gross distribution", "12,000.00"),
               ("2a Taxable amount", "12,000.00"), ("4 Federal income tax withheld", "2,400.00")],
               {"box7_codes": "7", "box7_ira_sep_simple": False}, "box1_gross_distribution", 12000),
    "SSA-1099": ("Form SSA-1099 Social Security Benefit Statement", [("Box 3. Benefits Paid in 2026", "24,000.00"),
                 ("Box 4. Benefits Repaid to SSA", "0.00"), ("Box 5. Net Benefits for 2026", "24,000.00"),
                 ("Box 6. Voluntary Federal Income Tax Withheld", "2,400.00")],
                 {"includes_prior_year_lump_sum": "no"}, "box5_net_benefits", 24000),
    "1099-G": ("Form 1099-G Certain Government Payments", [("1 Unemployment compensation", "5,000.00"),
               ("4 Federal income tax withheld", "500.00")], {}, "box1_unemployment", 5000),
    "1099-K": ("Form 1099-K Payment Card and Third Party Network Transactions",
               [("1a Gross amount of payment card transactions", "8,000.00")], {"received_for": "business"},
               "box1a_gross_payments", 8000),
    "1099-MISC": ("Form 1099-MISC Miscellaneous Information", [("3 Other income", "750.00")], {},
                  "box3_other_income", 750),
}


@pytest.mark.parametrize("kind", sorted(SAVED))
def test_read_confirm_and_save(env, kind):
    title, rows, answers, key, amount = SAVED[kind]
    doc = form(env, title, rows)
    assert doc["kind_guess"] == kind
    out = m.extract_document(doc["doc_id"])
    assert out["ok"] and out["form"] == kind, out
    if answers:
        assert m.confirm_extraction(doc["doc_id"], confirmed_by_user=True)["status"] == "needs_answers"
    saved = m.confirm_extraction(doc["doc_id"], confirmed_by_user=True, answers=answers)
    assert saved["ok"], saved
    (record,) = load_state().forms_1099
    assert record.form_type == kind and getattr(record, key) == amount


@pytest.mark.parametrize("kind, title, rows, amounts", [
    ("1098", "Form 1098 Mortgage Interest Statement", [("1 Mortgage interest received from borrower", "9,100.00")],
     {"box1_mortgage_interest": 9100}),
    ("1098-T", "Form 1098-T Tuition Statement", [("1 Payments received for qualified tuition", "6,000.00"),
     ("5 Scholarships or grants", "1,000.00")], {"box1_payments_received": 6000, "box5_scholarships_or_grants": 1000}),
])
def test_reference_forms_save_nothing(env, kind, title, rows, amounts):
    doc = form(env, title, rows)
    out = m.extract_document(doc["doc_id"])
    assert out["status"] == "read_for_reference" and out["form"] == kind, out
    assert {b["key"]: b["amount"] for b in out["boxes"]} == amounts
    assert load_state().forms_1099 == []


def test_1095a_months_are_grouped_and_checked(env):
    months = ["January", "February", "March"]
    rows = [(f"{21 + i} {name}", "500.00", "550.00", "300.00") for i, name in enumerate(months)]
    title = "Form 1095-A Health Insurance Marketplace Statement"
    doc = form(env, title, rows + [("33 Annual Totals", "1,500.00", "1,650.00", "900.00")])
    out = m.extract_document(doc["doc_id"])
    assert out["periods"] == [{"months": [1, 2, 3], "premium": 500.0, "benchmark_premium": 550.0,
                               "advance_payment": 300.0}], out
    doc = form(env, title, rows + [("33 Annual Totals", "9,999.00", "1,650.00", "900.00")])
    assert not m.extract_document(doc["doc_id"])["ok"]


def _calc(*documents):
    m.update_filing_profile(filing_status="single", taxpayer_birth_year=1985, dependents=[])
    m.upsert_1099(list(documents))
    return m.calculate_1040_return()


def test_statement_income_and_withholding_reach_the_return(env):
    from arcatax.schema import Form1099G, Form1099K, Form1099MISC
    out = _calc(Form1099G(box1_unemployment=Decimal(5000), box4_federal_withheld=Decimal(500)),
                Form1099MISC(box3_other_income=Decimal(750), box4_federal_withheld=Decimal(75)),
                Form1099K(box1a_gross_payments=Decimal(8000), received_for="business", box4_federal_withheld=Decimal(10)))
    result = out["result"]
    assert result["line_8"] == 5750 and result["line_25b"] == 585
    assert result["schedule_1_income"]["unemployment"] == 5000 and result["schedule_1_income"]["other"] == 750
    assert any("1099-K business" in w for w in result["warnings"])


def test_a_refund_is_never_guessed_and_unemployment_is_not_counted_twice(env):
    from arcatax.schema import Form1099G
    out = _calc(Form1099G(id="g", box1_unemployment=Decimal(100), box2_state_refund=Decimal(300)))
    assert not out["ok"] and "state_refund" in out["error"]
    m.update_other_inputs(other_income={"state_refund": {"amount": 300, "itemized_last_year": False}})
    assert m.calculate_1040_return()["result"]["line_8"] == 100
    m.update_other_inputs(other_income={"unemployment": 100, "state_refund": {"amount": 300}})
    assert "twice" in m.calculate_1040_return()["error"]
