"""Opening figures read from last year's 1120-S or 1065. Layouts follow the IRS 2025 forms; all values are made up."""
from __future__ import annotations

import json
from decimal import Decimal as D

import pytest

canvas = pytest.importorskip("reportlab.pdfgen.canvas")
pytest.importorskip("pdfplumber")

from arcatax.business import mcp_server as b  # noqa: E402
from arcatax.business.prior_year import parse  # noqa: E402
from arcatax.business.schema import (EntityProfile, Form1065Inputs, Form1120SInputs, Partner,  # noqa: E402
                                     load_entity)
from arcatax.core.paths import business_docs_dir  # noqa: E402
from arcatax.personal.intake import pdf_pages  # noqa: E402

SECRETS = ["Widgets of Nowhere", "Jane Testwell", "12-3456789"]


def _pdf(path, pages):
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for items in pages:
        c.setFont("Helvetica", 7)
        for x, top, text in items:
            if x < 0:                                     # negative x: right-aligned amount ending at -x
                c.drawRightString(-x, 792 - top - 7, text)
            else:
                c.drawString(x, 792 - top - 7, text)
        c.showPage()
    c.save()
    return path


def _cover(title):
    return [(40, 30, f"{title} 2025"), (40, 50, "Widgets of Nowhere 12-3456789 Jane Testwell")]


def _schedule_l(rows, centers):
    page = [(40, 100, "Schedule L Balance Sheets per Books Beginning of tax year End of tax year")]
    page += [(x - 4, 115, m) for x, m in zip(centers, ("(a)", "(b)", "(c)", "(d)"))]
    for i, (label, column, amount) in enumerate(rows):
        page.append((40, 130 + 12 * i, label))
        if amount:
            page.append((-(centers["abcd".index(column)] + 36), 130 + 12 * i, amount))
    return page


def _s_corp(cash="40,000", aaa="52,000"):
    sheet = _schedule_l([("1 Cash", "d", cash), ("10a Buildings and other depreciable assets", "c", "50,000"),
                         ("b Less accumulated depreciation", "c", "20,000"), ("15 Total assets", "d", "70,000"),
                         ("16 Accounts payable", "d", "5,000"), ("22 Capital stock", "d", "1,000"),
                         ("24 Retained earnings", "d", "64,000"), ("27 Total liabilities and equity", "d", "70,000")],
                        (298, 378, 457, 536))
    m2 = [(40, 100, "Schedule M-2 Analysis of Accumulated Adjustments Account"),
          (271, 120, "(a)"), (351, 120, "(b)"), (430, 120, "(c)"), (500, 120, "(d)"),
          (40, 140, "8 Balance at end of tax year. Subtract line 7 from"), (-335, 150, aaa), (-573, 150, "1,500")]
    return [_cover("Form 1120-S U.S. Income Tax Return for an S Corporation"), sheet, m2]


def _partnership():
    sheet = _schedule_l([("1 Cash", "d", "30,000"), ("14 Total assets", "d", "30,000"),
                         ("15 Accounts payable", "d", "4,000"), ("21 Partners' capital accounts", "d", "26,000"),
                         ("22 Total liabilities and capital", "d", "30,000")], (324, 396, 468, 540))
    k1 = [(40, 30, "Schedule K-1 (Form 1065) 2025"), (40, 60, "Partner name Jane Testwell"),
          (160, 100, "Beginning"), (250, 100, "Ending"), (58, 114, "Profit"), (-286, 114, "60"),
          (58, 140, "Nonrecourse"), (-214, 140, "1,000"), (-300, 140, "2,000"),
          (58, 200, "L Partner's Capital Account Analysis"), (58, 214, "Ending capital account"), (-300, 214, "14,300")]
    return [_cover("Form 1065 U.S. Return of Partnership Income"), sheet, k1]


def test_m2_is_read_when_the_column_header_is_split_over_two_lines(tmp_path):
    """Some software prints "(b)" higher than (a), (c) and (d), because its column title runs to more lines."""
    pages = _s_corp(aaa="-12,000")
    pages[2] = [(x, y - 7, text) if text == "(b)" else (x, y, text) for x, y, text in pages[2]]
    got = parse(pdf_pages(_pdf(tmp_path / "a.pdf", pages), 150), False)
    assert (got["aaa"], got["oaa"]) == (D(-12000), D(1500))


def test_balance_sheet_must_add_up(tmp_path):
    good = parse(pdf_pages(_pdf(tmp_path / "a.pdf", _s_corp()), 150), False)
    assert good["schedule_l_end_of_2025"] == {"1": D(40000), "10a": D(50000), "10b": D(20000), "16": D(5000),
                                              "22": D(1000), "24": D(64000)}
    assert (good["aaa"], good["oaa"]) == (D(52000), D(1500))
    bad = parse(pdf_pages(_pdf(tmp_path / "b.pdf", _s_corp(cash="41,000")), 150), False)
    assert bad["schedule_l_end_of_2025"] is None and bad["ask"]


def _place(pages):
    folder = business_docs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    _pdf(folder / "Widgets of Nowhere 2025.pdf", pages)


def _business(kind):
    return b.upsert_business(EntityProfile(nickname="shop", entity_type=kind))["entity_id"]


def test_s_corp_opening_figures_survive_a_later_save(tmp_path):
    eid = _business("s_corp")
    _place(_s_corp())
    read = b.read_prior_business_return(eid)
    assert read["status"] == "read_needs_confirmation", read
    assert not [s for s in SECRETS if s in json.dumps(read)]
    assert b.confirm_prior_business_return(eid)["status"] == "needs_user_confirmation"
    assert b.confirm_prior_business_return(eid, confirmed_by_user=True)["ok"]
    b.upsert_1120s_inputs(eid, Form1120SInputs(gross_receipts=D(1000)))
    saved = load_entity(eid, 2026).inputs_1120s
    assert (saved.aaa_beginning, saved.oaa_beginning) == (D(52000), D(1500))
    assert saved.schedule_l_beginning.lines["24"] == D(64000)
    b.upsert_1120s_inputs(eid, Form1120SInputs(aaa_beginning=D(9)))          # the user's own figure wins
    assert load_entity(eid, 2026).inputs_1120s.aaa_beginning == D(9)
    assert b.confirm_prior_business_return(eid, confirmed_by_user=True)["ok"] is False     # nothing pending


def test_partner_capital_goes_to_the_partner_the_user_names(tmp_path):
    eid = _business("partnership")
    b.upsert_partner(eid, Partner(id="me", nickname="me"))
    _place(_partnership())
    read = b.read_prior_business_return(eid)
    assert read["partners"] == [{"key": "partner_k1_1", "capital": 14300.0, "nonrecourse": 2000.0,
                                 "profit_percent_ending": 60.0}]
    assert not [s for s in SECRETS if s in json.dumps(read)]
    assert b.confirm_prior_business_return(eid, confirmed_by_user=True, partner_for_k1={"partner_k1_1": "me"})["ok"]
    b.upsert_partner(eid, Partner(id="me", nickname="me", cash_distributions=D(500)))
    me = load_entity(eid, 2026).partners[0]
    assert me.beginning_capital == D(14300) and me.liabilities_beginning.nonrecourse == D(2000)
    b.upsert_1065_inputs(eid, Form1065Inputs())
    assert load_entity(eid, 2026).inputs_1065.schedule_l_beginning.lines["21"] == D(26000)


def test_wrong_year_and_wrong_form_are_refused(tmp_path):
    eid = _business("partnership")
    _place(_s_corp())
    assert b.read_prior_business_return(eid)["reason_code"] == "no_return"


def test_an_amount_typed_over_dot_leaders_is_still_read(tmp_path):
    """Some software types the amount on top of the printed dot leaders, so the dots land between its digits."""
    pages = _s_corp(aaa="-12,000")
    pages[2] += [(x, 150, ".") for x in range(290, 340, 5)]
    got = parse(pdf_pages(_pdf(tmp_path / "a.pdf", pages), 150), False)
    assert (got["aaa"], got["oaa"]) == (D(-12000), D(1500))
