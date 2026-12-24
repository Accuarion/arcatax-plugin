"""Filing stays locked until every form a return needs is a tested IRS final (core/form_gate.py)."""

import hashlib
import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from arcatax.business import pdf_forms
from arcatax.core import form_gate
from arcatax.personal import mcp_server as m
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.needed_forms import needed_forms
from arcatax.personal.schema import (FilingStatus, Form1099B, TaxReturnState, TaxpayerProfile, W2Document, save_state)

FORMS = Path(__file__).resolve().parents[1] / "forms" / "manifest.json"


def _state(**extra):
    return TaxReturnState(profile=TaxpayerProfile(filing_status=FilingStatus.SINGLE, dependents_confirmed=True),
                          w2s=[W2Document(box1_wages=D(50000), box2_federal_withheld=D(4000))], **extra)


def _pdf(path, text="Form1040 2026"):
    c = canvas.Canvas(str(path))
    c.drawString(40, 800, text)
    c.acroForm.textfield(name="f1_47", tooltip="1a.", x=40, y=700, width=80, height=12)
    c.save()
    return path


def _text(path):
    return " ".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def test_every_form_arcatax_fills_has_a_pinned_checksum():
    pinned = json.loads(FORMS.read_text())["forms"]["2026"]
    wanted = {"f1040"} | {f[1] for f in sp.FORMS.values()} | set(pdf_forms.STEMS.values())
    not_final = {"f1040sa", "f8949", "f4562", "f8995", "f8995a", "f1040s3a", "f1040x", "f4797", "f1065sd"}   # on irs.gov, 2026-12-24
    assert wanted - not_final <= set(pinned) and not set(pinned) & not_final


def test_wage_return_is_ready_and_a_return_with_sales_is_not():
    s = _state()
    assert form_gate.readiness(needed_forms(s, compute_return(s)), 2026) == {"filing_ready": True, "waiting_on": []}
    s = _state(forms_1099=[Form1099B(description="shares", proceeds=D(900), cost_basis=D(500), term="long")])
    ready = form_gate.readiness(needed_forms(s, compute_return(s)), 2026)
    assert not ready["filing_ready"] and "Form 8949" in ready["waiting_on"]


def test_nothing_is_ready_without_a_manifest_entry(monkeypatch):
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: None)
    s = _state()
    assert form_gate.readiness(needed_forms(s, compute_return(s)), 2026)["waiting_on"] == ["Form 1040"]


def test_only_the_pinned_bytes_count_as_tested(tmp_path, monkeypatch):
    blank = _pdf(tmp_path / "b.pdf")
    (tmp_path / "manifest.json").write_text(json.dumps(
        {"forms": {"2026": {"f1040": {"sha256": hashlib.sha256(blank.read_bytes()).hexdigest()}}}}))
    monkeypatch.setattr(form_gate, "bundled_forms_dir", lambda: tmp_path)
    assert form_gate.is_tested(blank, "f1040", 2026)
    assert not form_gate.is_tested(_pdf(tmp_path / "other.pdf", "Form1040 2026 DRAFT"), "f1040", 2026)


def test_stamp_marks_the_page_and_keeps_the_fields(tmp_path):
    path = _pdf(tmp_path / "a.pdf")
    form_gate.stamp(path)
    assert "NOT FOR FILING" in _text(path) and "f1_47" in PdfReader(str(path)).get_fields()


@pytest.mark.parametrize("sales, ready", [(False, True), (True, False)])
def test_guide_and_packet_say_whether_the_return_may_be_filed(sales, ready, monkeypatch):
    extra = {"forms_1099": [Form1099B(description="shares", proceeds=D(900), cost_basis=D(500), term="long")]} if sales else {}
    save_state(_state(**extra))
    g = m.get_filing_guide()
    assert g["filing_ready"] is ready
    assert ("NOT READY TO FILE" in g["markdown"]) is (not ready) and ("Ways to file" in g["markdown"]) is ready
    # A blank that is not the pinned one (here a made-up form) is never file-ready, whatever the return needs.
    from arcatax.core.paths import templates_dir
    templates_dir().mkdir(parents=True, exist_ok=True)
    blank = _pdf(templates_dir() / "f1040_2026.pdf")
    monkeypatch.setattr("arcatax.core.pdf_filler.resolve_template", lambda year, allow_download=False: blank)
    out = m.export_filing_packet()
    assert out["filing_ready"] is False and "Form 1040" in out["waiting_on"]
    assert "NOT FOR FILING" in _text(out["pdf"]["path"])
