"""Bundled blank form: checksum pinning, year check, no network by default. Uses a synthetic fillable PDF."""

import hashlib
import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from arcatax import mcp_server as m, pdf_filler
from arcatax.core import form_gate
from arcatax.engine import compute_return
from arcatax.schema import FilingStatus, TaxReturnState, W2Document, save_state


def make_form(path: Path, year: int) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawString(40, 750, f"Form1040 {year} U.S. Individual Income Tax Return")
    fields = {"f1_47": "Income. Attach Form(s) W-2 here. 1a.", "f1_57": "1z. Add lines 1a through 1h.",
              "f1_75": "11a. Subtract line 10 from line 9. This is your adjusted gross income.",
              "f2_08": "16. Amount.", "f2_16": "24a. Add lines 22 and 23. This is your total tax."}
    for i, (name, tip) in enumerate(fields.items()):
        c.acroForm.textfield(name=name, tooltip=tip, x=40, y=700 - 30 * i, width=120, height=18, borderStyle="inset")
    c.save()


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    d = tmp_path / "forms"
    (d / "2026").mkdir(parents=True)
    make_form(d / "2026" / "f1040.pdf", 2026)
    sha = hashlib.sha256((d / "2026" / "f1040.pdf").read_bytes()).hexdigest()
    (d / "manifest.json").write_text(json.dumps({"forms": {"2026": {"f1040": {"file": "2026/f1040.pdf", "sha256": sha}}}}))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: d)
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    return d


def a_result():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.w2s.append(W2Document(employer_name="x", box1_wages=D(50000), box2_federal_withheld=D(4000)))
    return s, compute_return(s)


def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(pdf_filler.urllib.request, "urlopen", boom)


def test_bundled_form_is_used_filled_and_never_downloaded(bundle, tmp_path, monkeypatch):
    no_network(monkeypatch)
    _, result = a_result()
    rep = pdf_filler.fill_form_1040(result, out_path=tmp_path / "out.pdf")
    vals = {n.split(".")[-1]: v.get("/V") for n, v in PdfReader(str(tmp_path / "out.pdf")).get_fields().items()}
    assert vals["f1_47"] == "50000" and vals["f1_75"] == "50000" and vals["f2_08"] == "3823" and vals["f2_16"] == "3823"
    assert rep["keys_unmatched"] and "line_1z" not in rep["keys_unmatched"]      # unmapped fields are reported, not hidden


def test_tampered_bundled_form_is_refused(bundle):
    (bundle / "2026" / "f1040.pdf").write_bytes((bundle / "2026" / "f1040.pdf").read_bytes() + b"\n%tampered")
    with pytest.raises(pdf_filler.FormIntegrityError):
        pdf_filler.bundled_form(2026)


def test_wrong_year_form_refused_even_with_valid_checksum(tmp_path, monkeypatch):
    d = tmp_path / "forms"
    (d / "2026").mkdir(parents=True)
    make_form(d / "2026" / "f1040.pdf", 2025)                       # a 2025 form filed under 2026
    sha = hashlib.sha256((d / "2026" / "f1040.pdf").read_bytes()).hexdigest()
    (d / "manifest.json").write_text(json.dumps({"forms": {"2026": {"f1040": {"file": "2026/f1040.pdf", "sha256": sha}}}}))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: d)
    _, result = a_result()
    with pytest.raises(pdf_filler.FormYearMismatch):
        pdf_filler.fill_form_1040(result, out_path=tmp_path / "o.pdf")
    assert not (tmp_path / "o.pdf").exists()


def test_no_form_available_means_clear_message_and_no_download(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: None)
    no_network(monkeypatch)
    _, result = a_result()
    with pytest.raises(pdf_filler.FormNotAvailable, match="does not include a blank 2026"):
        pdf_filler.fill_form_1040(result, out_path=tmp_path / "o.pdf")


def test_export_packet_without_form_still_writes_txf_and_makes_no_network_call(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: None)
    no_network(monkeypatch)
    s, _ = a_result()
    save_state(s)
    out = m.export_filing_packet()
    assert out["ok"] and "does not include a blank 2026" in out["pdf"]["error"]
    assert Path(out["txf"]["path"]).exists()


def test_download_only_when_explicitly_requested(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: None)
    calls = []
    monkeypatch.setattr(pdf_filler, "ensure_blank_form", lambda dest=None, **k: calls.append(dest) or (_ for _ in ()).throw(RuntimeError("stop")))
    s, _ = a_result()
    save_state(s)
    m.export_filing_packet()
    assert calls == []
    m.export_filing_packet(download_blank_form=True)
    assert len(calls) == 1


# --- forms in templates/irs_blank are used only for their own year ---------------------------------------
class _Response:
    def __init__(self, data):
        self.data = data

    def read(self, *_):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def blanks(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: None)
    d = tmp_path / "ArcaTax" / "templates" / "irs_blank"
    d.mkdir(parents=True)

    def serve(year):
        make_form(tmp_path / "served.pdf", year)
        data = (tmp_path / "served.pdf").read_bytes()
        monkeypatch.setattr(pdf_filler.urllib.request, "urlopen", lambda *a, **k: _Response(data))
    return d, serve


def test_wrong_year_file_does_not_block_an_agreed_download_and_is_left_alone(blanks):
    d, serve = blanks
    make_form(d / "f1040.pdf", 2025)
    before = (d / "f1040.pdf").read_bytes()
    with pytest.raises(pdf_filler.FormNotAvailable):
        pdf_filler.resolve_template(2026)
    serve(2026)
    got = pdf_filler.resolve_template(2026, allow_download=True)
    assert got == d / "f1040_2026.pdf" and pdf_filler.form_year(got) == 2026
    assert (d / "f1040.pdf").read_bytes() == before


def test_wrong_year_or_damaged_cached_form_is_replaced_by_a_download(blanks):
    d, serve = blanks
    serve(2026)
    make_form(d / "f1040_2026.pdf", 2025)
    assert pdf_filler.form_year(pdf_filler.resolve_template(2026, allow_download=True)) == 2026
    (d / "f1040_2026.pdf").write_bytes(b"not a pdf")
    assert pdf_filler.form_year(pdf_filler.resolve_template(2026, allow_download=True)) == 2026


def test_download_of_another_year_is_refused_and_not_kept(blanks):
    d, serve = blanks
    serve(2025)
    with pytest.raises(pdf_filler.FormYearMismatch, match="2026"):
        pdf_filler.resolve_template(2026, allow_download=True)
    assert list(d.iterdir()) == []


def test_current_year_form_placed_by_the_user_is_used_without_network(blanks, monkeypatch):
    d, _ = blanks
    no_network(monkeypatch)
    make_form(d / "f1040.pdf", 2026)
    assert pdf_filler.resolve_template(2026, allow_download=True) == d / "f1040.pdf"
