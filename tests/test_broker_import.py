"""Brokerage / crypto CSV and consolidated statement import. All data is made up."""

from pathlib import Path

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from arcatax import mcp_server as m
from arcatax.privacy import contains_sensitive
from arcatax.schema import load_state

HEADER = "Account Number,Description,Date Acquired,Date Sold,Proceeds,Cost Basis,Wash Sale Loss Disallowed,Gain/Loss,Covered"
ROWS = [
    '123456789,10 sh EXAMPLE CORP,01/05/2026,03/01/2026,"$1,200.00",1000.00,,200.00,Covered',
    "123456789,5 sh SAMPLE FUND,02/02/2026,04/01/2026,500.00,450.00,,50.00,Covered",
    "123456789,3 sh WASHED INC,01/10/2026,02/10/2026,100.00,150.00,20.00,-30.00,Covered",
    "123456789,OLD HOLDING,06/01/2019,05/01/2026,900.00,(0.00),,900.00,Noncovered",
    "123456789,PRIOR YEAR,06/01/2019,12/30/2025,10.00,5.00,,5.00,Covered",
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "ArcaTax"
    monkeypatch.setenv("ARCATAX_HOME", str(home))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    (home / "tax_docs").mkdir(parents=True)
    return home


def put(env: Path, text: str, name="Jane_Testwell_sales.csv") -> str:
    (env / "tax_docs" / name).write_text(text)
    (doc,) = m.scan_intake_folder()["documents"]
    return doc["doc_id"]


def csv_of(*rows, header=HEADER) -> str:
    return "\n".join(["Realized Gain/Loss for 2026", header, *rows, "Total,,,,,,,,", "* footnote"]) + "\n"


def test_csv_reads_totals_without_identity_and_saves(env):
    doc_id = put(env, csv_of(*ROWS))
    out = m.extract_document(doc_id)
    assert out["ok"], out
    assert out["sales"] == 4 and out["sales_dated_in_other_years_left_out"] == 1
    assert out["answers_needed"] == ["reported_to_you"]
    assert "123456789" not in str(out) and "Testwell" not in str(out) and not contains_sensitive(out)
    assert load_state().forms_1099 == []

    assert m.confirm_extraction(doc_id, confirmed_by_user=True)["status"] == "needs_answers"
    saved = m.confirm_extraction(doc_id, confirmed_by_user=True, answers={"reported_to_you": True})
    assert saved["ok"] and saved["records_saved"] == 3, saved       # two clean sales are one total
    records = load_state().forms_1099
    total = next(r for r in records if r.description.startswith("broker total"))
    assert (total.proceeds, total.cost_basis, total.term) == (1700, 1450, "short")
    washed = next(r for r in records if r.wash_sale_loss_disallowed)
    assert washed.wash_sale_loss_disallowed == 20 and washed.basis_reported
    old = next(r for r in records if r.term == "long")
    assert old.basis_reported is False and str(old.date_sold) == "2026-05-01"

    m.update_filing_profile(filing_status="single", taxpayer_birth_year=1985, dependents=[])
    result = m.calculate_1040_return()["result"]
    assert result["schedule_d"]["net_short_term"] == 220 and result["schedule_d"]["net_long_term"] == 900


def test_reimport_replaces_and_remove_takes_the_whole_import(env):
    doc_id = put(env, csv_of(*ROWS))
    for _ in range(2):
        m.extract_document(doc_id)
        m.confirm_extraction(doc_id, confirmed_by_user=True, answers={"reported_to_you": True})
    assert len(load_state().forms_1099) == 3
    assert m.remove_document(f"intake-{doc_id}")["ok"] and load_state().forms_1099 == []


@pytest.mark.parametrize("bad", [
    "1,BAD,01/01/2026,02/01/2026,abc,1.00,,,Covered",
    "1,BAD,01/01/2026,02/01/2026,10.00,,,,Covered",
    "1,BAD,01/01/2026,02/01/2026,10.00,1.00,,500.00,Covered",
    "1,BAD,Various,02/01/2026,10.00,1.00,,9.00,Covered",
    "1,BAD,01/01/2026,sometime,10.00,1.00,,9.00,Covered",
])
def test_one_bad_row_imports_nothing(env, bad):
    out = m.extract_document(put(env, csv_of(ROWS[0], bad)))
    assert not out["ok"] and "row 4" in out["message"] and "BAD" not in out["message"], out


def test_crypto_export_with_box_column(env):
    text = ("Currency Name,Acquired Date,Sold Date,Proceeds,Cost Basis,Form 8949 Box\n"
            "COINX,2024-01-01 10:00,2026-02-01 11:00,2000,500,J\n")
    doc_id = put(env, text)
    out = m.extract_document(doc_id)
    assert out["ok"] and out["answers_needed"] == [], out
    assert m.confirm_extraction(doc_id, confirmed_by_user=True)["ok"]
    (r,) = load_state().forms_1099
    assert r.term == "long" and r.basis_reported and r.digital_asset


def test_held_exactly_one_year_is_short(env):
    text = "Description,Date Acquired,Date Sold,Proceeds,Cost Basis\nX,03/01/2025,03/01/2026,2.00,1.00\n"
    out = m.extract_document(put(env, text))
    assert out["totals"][0]["term"] == "short"
    assert out["answers_needed"] == ["reported_to_you", "basis_reported"]


def test_unrelated_csv_is_not_a_sales_file(env):
    (env / "tax_docs" / "budget.csv").write_text("item,amount\nrent,100\n")
    (doc,) = m.scan_intake_folder()["documents"]
    assert doc["kind_guess"] == "unknown"


def statement(path: Path, short="10,000.00 9,000.00 0.00 1,000.00", noncovered="0.00 0.00 0.00 0.00"):
    c = canvas.Canvas(str(path), pagesize=letter)
    y = 780

    def line(text, gap=18, x=40):
        nonlocal y
        c.drawString(x, y, text)
        y -= gap

    c.setFont("Helvetica", 9)
    line("Consolidated Tax Statement 2026")
    line("Includes Forms 1099-DIV 1099-INT 1099-B")
    line("Form 1099-DIV Dividends and Distributions")
    for label, value in (("1a Total ordinary dividends", "800.00"), ("1b Qualified dividends", "600.00"),
                         ("2a Total capital gain distr.", "100.00"), ("4 Federal income tax withheld", "0.00")):
        c.drawString(50, y, label)
        c.drawRightString(560, y, value)
        y -= 18
    line("Form 1099-INT Interest Income")
    for label, value in (("1 Interest income", "55.00"), ("4 Federal income tax withheld", "0.00")):
        c.drawString(50, y, label)
        c.drawRightString(560, y, value)
        y -= 18
    line("Form 1099-B Proceeds from Broker Transactions")
    line("Summary            Proceeds     Cost basis     Wash sale     Gain or loss")
    line(f"Short-term covered   {short}")
    line(f"Short-term noncovered   {noncovered}")
    line("Long-term covered   5,000.00 6,000.00 0.00 (1,000.00)")
    c.save()


def test_consolidated_statement(env):
    statement(env / "tax_docs" / "stmt.pdf")
    (doc,) = m.scan_intake_folder()["documents"]
    assert doc["kind_guess"] == "consolidated_1099"
    out = m.extract_document(doc["doc_id"])
    assert out["ok"] and out["not_read"] == [], out
    amounts = {b["key"]: b["amount"] for b in out["boxes"]}
    assert amounts["1099-DIV:box1a_ordinary_dividends"] == 800 and amounts["1099-INT:box1_interest"] == 55
    assert [r["proceeds"] for r in out["sales_totals"]] == [10000, 5000]
    assert m.confirm_extraction(doc["doc_id"], confirmed_by_user=True)["records_saved"] == 4


@pytest.mark.parametrize("kw, why", [
    ({"noncovered": "100.00 50.00 0.00 50.00"}, "sale-by-sale"),
    ({"short": "10,000.00 9,000.00 0.00 5.00"}, "does not add up"),
])
def test_consolidated_sales_that_cannot_be_trusted_are_not_imported(env, kw, why):
    statement(env / "tax_docs" / "stmt.pdf", **kw)
    (doc,) = m.scan_intake_folder()["documents"]
    out = m.extract_document(doc["doc_id"])
    assert out["ok"] and out["sales_totals"] == [] and why in out["not_read"][0], out
