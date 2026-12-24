"""State form filling, on a made-up fillable PDF: no real state form is needed to test the rules of when to fill."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

from arcatax.state import pdf as state_pdf

FIELDS = ("wages_box", "refund_box", "owed_box", "d1", "d2", "d3", "d4")


def blank(path: Path) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    refs = ArrayObject()
    for i, name in enumerate(FIELDS):
        refs.append(writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject(name),
            NameObject("/Rect"): ArrayObject([NumberObject(n) for n in (50, 700 - 30 * i, 200, 720 - 30 * i)])})))
    page[NameObject("/Annots")] = refs
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): refs})
    with open(path, "wb") as fh:
        writer.write(fh)


RESULT = {"state": "ZZ", "name": "Testland", "lines": [{"id": "wages", "value": Decimal("51000")}],
          "total_tax": Decimal(900), "withholding": Decimal(1000), "estimated_payments": Decimal(0),
          "total_payments": Decimal(1000), "refund": Decimal(100), "amount_owed": Decimal(0)}


ENTRIES = [{"line": "1", "value": "wages", "field": "wages_box"}, {"line": "2", "value": "refund", "field": "refund_box"},
           {"line": "3", "value": "amount_owed", "field": "owed_box"}]


def setup(tmp_path, monkeypatch, sha=None, entries=ENTRIES):
    pdf = tmp_path / "state_blank" / "zz40_2026.pdf"
    pdf.parent.mkdir()
    blank(pdf)
    (tmp_path / "zz.json").write_text(json.dumps({"forms": [{
        "stem": "zz40", "name": "Form ZZ-40", "url": "https://example.invalid/zz40.pdf",
        "sha256": sha or hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "entries": entries}]}))
    monkeypatch.setattr(state_pdf, "map_path", lambda code, year: tmp_path / "zz.json")
    monkeypatch.setattr(state_pdf, "templates_dir", lambda: tmp_path / "irs_blank")
    monkeypatch.setattr(state_pdf, "returns_dir", lambda: tmp_path / "returns")


def test_fills_numbers_and_stamps_a_form_that_is_not_pinned_final(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    out = state_pdf.fill_state_return(RESULT, 2026)
    assert out["not_filled"] == [] and out["waiting_on"] == ["Form ZZ-40"]
    reader = PdfReader(out["files"][0])
    values = {k: f.get("/V") for k, f in reader.get_fields().items()}
    assert values["wages_box"] == "51000" and values["refund_box"] == "100" and not values["owed_box"]
    assert "NOT FOR FILING" in reader.pages[0].extract_text()


def test_another_revision_of_the_blank_is_not_filled(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, sha="0" * 64)
    out = state_pdf.fill_state_return(RESULT, 2026)
    assert out["files"] == [] and "no blank form" in out["not_filled"][0]


def test_a_map_that_does_not_match_fills_nothing(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, entries=[{"line": "1", "value": "wages", "field": "no_such_field"}])
    out = state_pdf.fill_state_return(RESULT, 2026)
    assert out["files"] == [] and "field map is wrong" in out["not_filled"][0]


def test_a_state_without_a_map_says_so(monkeypatch):
    monkeypatch.setattr(state_pdf, "map_path", lambda code, year: None)
    out = state_pdf.fill_state_return(RESULT, 2026)
    assert out["files"] == [] and "cannot fill" in out["not_filled"][0]


def test_digit_boxes_are_right_aligned_with_cents():
    entry = {"line": "1", "value": "total_tax", "cents": 2, "boxes": ["a", "b", "c", "d", "e", "f"]}
    assert state_pdf.field_values([entry], RESULT) == {"a": "", "b": "9", "c": "0", "d": "0", "e": "0", "f": "0"}
    with pytest.raises(RuntimeError, match="no room"):
        state_pdf.field_values([{**entry, "boxes": ["a", "b"]}], RESULT)
    with pytest.raises(RuntimeError, match="two amounts"):
        state_pdf.field_values([entry, {**entry, "value": "withholding"}], RESULT)


def test_the_new_jersey_map_takes_a_computed_return():
    """Every mapped line exists in the NJ rules, and an ordinary return fits its boxes without a clash."""
    values = {k: 0 for k in ("gross", "exemptions", "taxable", "tax", *state_pdf.TOTALS)}
    values |= dict(gross=151000, exemptions=5000, taxable=146000, tax=5912, total_tax=5912, withholding=6400,
                   total_payments=6400, refund=488)
    for form in state_pdf.form_map("NJ", 2026):
        assert state_pdf.field_values(form["entries"], values)


def test_a_form_with_no_fields_is_printed_on(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, entries=[{"line": "8", "value": "wages", "page": 1, "y": 500,
                                           "cells": [100, 120, 140, 160, 180, 200]}])
    out = state_pdf.fill_state_return(RESULT, 2026)
    assert out["not_filled"] == []
    assert "51000" in "".join(PdfReader(out["files"][0]).pages[0].extract_text().split())


def test_the_georgia_map_matches_the_georgia_rules():
    from arcatax.state.engine import load_state_rules

    ids = {line["id"] for line in load_state_rules("GA", 2026)["lines"]} | {*state_pdf.TOTALS, "subtraction"}
    assert {e["value"] for f in state_pdf.form_map("GA", 2026) for e in f["entries"]} <= ids
