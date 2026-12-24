"""The box layout of the IRS 1099-DIV and 1099-INT: each box prints its own "$" a line or two under the label,
with the amount to its right. Positions were taken from the IRS PDFs; every value here is made up."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

canvas = pytest.importorskip("reportlab.pdfgen.canvas")
pytest.importorskip("pdfplumber")

from arcatax.personal import intake  # noqa: E402


def _draw(path, items):
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont("Helvetica", 7)
    for x, top, text in items:
        c.drawString(x, 792 - top - 7, text)
    c.save()
    return intake.pdf_pages(path)


def test_dividend_boxes_in_the_irs_layout(tmp_path):
    pages = _draw(tmp_path / "div.pdf", [
        (299, 39, "1a Total ordinary dividends"), (415, 53, "1099-DIV"), (299, 61, "$"), (361, 61, "2,000.00"),
        (299, 76, "1b Qualified dividends"), (402, 87, "For calendar year"), (299, 97, "$"), (361, 97, "1,500.00"),
        (427, 97, "26"),
        (299, 111, "2a Total capital gain distr."), (400, 111, "2b Unrecap. Sec. 1250 gain"),
        (299, 121, "$"), (368, 121, "600.00"), (400, 121, "$"),
        (299, 231, "7 Foreign tax paid"), (400, 231, "8 Foreign country"), (299, 253, "$"), (372, 253, "37.00"),
    ])
    assert intake.detect_year(pages) == 2026
    res = intake.read_boxes(pages, "1099-DIV")
    assert res.ok, res.unresolved
    assert res.boxes["box1a_ordinary_dividends"] == D(2000)
    assert res.boxes["box1b_qualified_dividends"] == D(1500)
    assert res.boxes["box2a_capital_gain_distributions"] == D(600)
    assert res.boxes["box7_foreign_tax_paid"] == D(37)
    assert "box2b_unrecaptured_1250_gain" in res.blank_or_unread          # not borrowed from its neighbor


def test_interest_box_that_spans_both_columns(tmp_path):
    pages = _draw(tmp_path / "int.pdf", [
        (301, 75, "1 Interest income"), (296, 97, "$"), (361, 97, "1,250.75"),
        (301, 147, "3 Interest on U.S. Savings Bonds and Treasury obligations"), (296, 169, "$"),
        (469, 169, "300.00"),
        (301, 182, "4 Federal income tax withheld"), (400, 182, "5 Investment expenses"), (296, 193, "$"),
        (397, 193, "$"), (372, 196, "25.00"),
    ])
    res = intake.read_boxes(pages, "1099-INT")
    assert res.ok, res.unresolved
    assert res.boxes["box1_interest"] == D("1250.75")
    assert res.boxes["box3_us_obligations_interest"] == D(300)
    assert res.boxes["box4_federal_withheld"] == D(25)
