"""Reading a K-1 PDF by box position, on the IRS blanks with made-up amounts, typed into the fields and printed flat."""

import io
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from arcatax import mcp_server as m
from arcatax.schema import load_state

BLANKS = Path(__file__).parent / "irs_blank"

# (x from the left, top of the row, text); the rows are those of the 2026 IRS form
S_CORP = [(340, 82, "40,000"), (340, 154, "120"), (340, 250, "(500)"), (340, 298, "75"),
          (450, 346, "D"), (480, 346, "8,000"), (450, 466, "V *"), (480, 466, "STMT")]
PARTNER = [(340, 82, "(5,000)"), (340, 154, "12,000"), (340, 202, "12,000"), (340, 226, "300"),
           (450, 82, "A"), (480, 82, "7,000"), (450, 358, "A"), (480, 358, "2,500"),
           (313, 538, "A"), (340, 538, "600"), (450, 406, "Z *"), (480, 406, "STMT")]


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "ArcaTax"
    monkeypatch.setenv("ARCATAX_HOME", str(home))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    (home / "tax_docs").mkdir(parents=True)
    return home


def printed(env, blank, values, name="k1.pdf") -> str:
    """Amounts drawn onto the page, as tax software prints them."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    c.setFont("Helvetica", 9)
    for x, top, text in values:
        c.drawString(x, 792 - top - 10, text)
    c.drawString(60, 700, "Jane Testwell 123-45-6789")         # Part II: must never be read
    c.save()
    writer = PdfWriter()
    page = PdfReader(str(BLANKS / blank)).pages[0]
    writer.add_page(page)
    writer.pages[0].merge_page(PdfReader(io.BytesIO(buf.getvalue())).pages[0])
    writer.pages[0].pop("/Annots", None)
    writer.write(str(env / "tax_docs" / name))
    (doc,) = m.scan_intake_folder()["documents"]
    return doc


def test_s_corporation_k1(env):
    doc = printed(env, "f1120ssk.pdf", S_CORP)
    assert doc["kind_guess"] == "K-1 (1120-S)"
    out = m.extract_document(doc["doc_id"])
    assert out["ok"], out
    assert {b["key"]: b["amount"] for b in out["boxes"]} == {
        "box1_ordinary_business_income": 40000, "box4_interest": 120, "box7_net_short_term_gain": -500,
        "box16d_distributions": 8000}
    assert any("8b" in x for x in out["cannot_be_imported"]) and "Testwell" not in str(out)
    assert "w2_wages" in out["next_step"]
    assert m.confirm_extraction(doc["doc_id"], confirmed_by_user=True)["status"] == "needs_answers"
    saved = m.confirm_extraction(doc["doc_id"], confirmed_by_user=True,
                                 answers={"material_participation": True, "w2_wages": 9000})
    assert saved["ok"] and saved["not_on_the_return"], saved
    (k,) = load_state().k1_1120s
    assert k.box1_ordinary_business_income == 40000 and k.w2_wages == 9000 and k.box16d_distributions == 8000


def test_partnership_k1(env):
    doc = printed(env, "f1065sk1.pdf", PARTNER)
    out = m.extract_document(doc["doc_id"])
    assert out["ok"], out
    saved = m.confirm_extraction(doc["doc_id"], confirmed_by_user=True,
                                 answers={"material_participation": True, "limited_partner": False})
    assert saved["ok"], saved
    (k,) = load_state().k1_1065
    assert (k.box1_ordinary_business_income, k.box4a_guaranteed_services, k.box5_interest) == (-5000, 12000, 300)
    assert (k.box14a_self_employment, k.box19a_distributions, k.box13a_cash_contributions) == (7000, 2500, 600)


def test_typed_fillable_k1(env):
    reader = PdfReader(str(BLANKS / "f1120ssk.pdf"))
    writer = PdfWriter()
    writer.append(reader)
    writer.update_page_form_field_values(writer.pages[0], {"f1_21[0]": "1,500", "f1_24[0]": "25"},
                                         auto_regenerate=False)
    writer.write(str(env / "tax_docs" / "filled.pdf"))
    (doc,) = m.scan_intake_folder()["documents"]
    out = m.extract_document(doc["doc_id"])
    assert out["ok"], out
    assert [b["amount"] for b in out["boxes"]] == [1500, 25]


@pytest.mark.parametrize("values", [
    [(340, 82, "see attached")],
    [(340, 82, "100"), (480, 346, "8,000")],                    # an amount with no code
    [],
])
def test_a_k1_that_cannot_be_trusted_is_not_imported(env, values):
    doc = printed(env, "f1120ssk.pdf", values)
    out = m.extract_document(doc["doc_id"])
    assert not out["ok"] and out["reason_code"] == "doc_k1", out
    assert load_state().k1_1120s == []
