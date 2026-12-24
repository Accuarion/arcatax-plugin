"""Read last year's (2025) Form 1040 package, or IRS transcripts for 2025, from the intake folder, on this computer.

Same privacy rules as ``intake``: only form titles, MONEY tokens beside known line labels, check boxes and fixed words
are ever used (plus the in-service date column of a depreciation report and the activity code on Schedule C). Names,
SSNs, addresses, bank numbers, business names, payer names and asset descriptions are never returned; dependents are
known only by relationship and boxes (see ``prior_carry``). Every line that cannot be read unambiguously is left out
and listed for the user to answer.

What can reach the 2026 return, and only after the user confirms:
  * filing status, dependents and Schedule C businesses, as the user says they stand for 2026,
  * 2025 AGI and total tax (less refundable credits), for the Form 2210 safe harbor,
  * a state overpayment applied to 2026 estimated tax,
  * capital loss carryover (computed here from Schedule D and Form 1040 with the IRS carryover worksheet steps),
  * the 2025 overpayment applied to 2026 estimated tax (Form 1040 line 36),
  * S corporation stock basis (Form 7203 line 15),
  * partnership basis, only when the return includes a basis worksheet that states it.
Everything else (which forms were filed) only decides which questions the checklist asks. Depreciation, passive and
QBI loss carryforwards and 2025 estimated payments are kept as reference figures: no 2026 input uses them yet.
Vendor data files (TurboTax, H&R Block and the like) are not read; the PDF saved from that software is.

Line numbers and labels are those of the IRS 2025 forms. Form 7203 is Rev. December 2022.

Transcripts are IRS printouts of return data, not the forms. A tax return transcript has no carryover line, so the
carryover is computed from its figures; a wage and income transcript only says which documents exist. Neither shows
basis. The labels below come from published transcript samples of earlier years, so anything that does not match
is left for the user to type.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import Field

from ..core.paths import user_data_dir
from . import intake, prior_carry
from .intake import Page, Word, group_lines
from .schema import (CapitalLossCarryovers, ChecklistMark, Dependent, FilingStatus, Label, Owner, PriorYearAnswers, ScheduleCBusiness,
                     StateInputs, TaxReturnState, _Base)

D = Decimal
PRIOR_YEAR = 2025
MAX_PAGES = 150
SCAN_PAGES = 40                       # enough to find the 1040 behind a preparer's cover letters
KIND = "prior_year_1040"
NUMBER_RE = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{0,2})?\)?$")


def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


# form key -> (title near the top of the page, a form number that must also appear on the page)
TITLES: dict[str, tuple[re.Pattern, str]] = {
    "1040x": (_rx(r"amended u\.?s\.? individual income tax return"), "1040"),
    "1040": (_rx(r"u\.?s\.? individual income tax return|u\.?s\.? income tax return for seniors|"
                 r"form 1040(-sr)? ?\(20\d\d\)"), "1040"),
    "schedule_a": (_rx(r"itemized deductions"), "1040"),
    "schedule_c": (_rx(r"profit or loss from business"), "1040"),
    "schedule_d": (_rx(r"capital gains and losses|schedule d \(form 1040\)"), "1040"),
    "schedule_e": (_rx(r"supplemental income and loss"), "1040"),
    "schedule_f": (_rx(r"profit or loss from farming"), "1040"),
    "schedule_1": (_rx(r"additional income and adjustments"), "1040"),
    "schedule_3": (_rx(r"additional credits and payments"), "1040"),
    "form_1116": (_rx(r"foreign tax credit"), "1116"),
    "form_4562": (_rx(r"depreciation and amortization"), "4562"),
    "form_7203": (_rx(r"shareholder stock and"), "7203"),
    "form_8582": (_rx(r"passive activity loss limitations"), "8582"),
    "form_8829": (_rx(r"expenses for business use of your home"), "8829"),
    "form_8889": (_rx(r"health savings accounts"), "8889"),
    "form_8962": (_rx(r"premium tax credit"), "8962"),
    "form_8995": (_rx(r"qualified business income deduction"), "8995"),
}
SECOND_PAGE = _rx(r"form 1040(-sr)? ?\(20\d\d\)")
DEPRECIATION_TITLE = _rx(r"depreciation (and amortization )?(schedule|report|detail|summary)|"
                         r"asset (depreciation )?(report|list|schedule)")
PARTNER_TITLE = _rx(r"partner'?s'? (adjusted )?(tax )?basis|partnership (interest )?basis (worksheet|computation|schedule)|"
                    r"basis (worksheet|computation) (for|of) (a )?partner")
ENDING_BASIS = _rx(r"basis at (the )?end of (the )?(tax )?year|ending (adjusted )?(tax )?basis")

# key -> (form, line id printed beside the amount, label)
LINES: dict[str, tuple[str, str, re.Pattern]] = {
    "wages": ("1040", "1z", _rx(r"add lines 1a through 1h")),
    "interest": ("1040", "2b", _rx(r"taxable interest")),
    "dividends": ("1040", "3b", _rx(r"ordinary dividends")),
    "ira": ("1040", "4a", _rx(r"ira distributions")),
    "pensions": ("1040", "5a", _rx(r"pensions and annuities")),
    "social_security": ("1040", "6a", _rx(r"social security benefits")),
    "agi": ("1040", "11a", _rx(r"this is your adjusted gross income")),
    "agi_page2": ("1040", "11b", _rx(r"amount from line 11a")),
    "deductions": ("1040", "14", _rx(r"add lines 12e, 13a,? and 13b")),
    "taxable_income": ("1040", "15", _rx(r"this is your taxable income")),
    "total_tax": ("1040", "24", _rx(r"this is your total tax")),
    "applied_to_2026": ("1040", "36", _rx(r"applied to your 2026")),
    "d7": ("schedule_d", "7", _rx(r"net short-term capital gain or \(loss\)\. ?combine")),
    "d15": ("schedule_d", "15", _rx(r"net long-term capital gain or \(loss\)\. ?combine")),
    "d16": ("schedule_d", "16", _rx(r"combine lines 7 and 15")),
    "d21": ("schedule_d", "21", _rx(r"if line 16 is a loss, enter here")),
}
STOCK_LINES: dict[str, tuple[str, re.Pattern]] = {
    "beginning": ("1", _rx(r"stock basis at the beginning")),
    "ordinary_income": ("3a", _rx(r"ordinary business income")),
    "distributions": ("6", _rx(r"distributions \(excluding")),
    "ending": ("15", _rx(r"stock basis at the end of")),
}

LABELS = {
    "agi": "2025 adjusted gross income (Form 1040 line 11a)",
    "total_tax": "2025 total tax (Form 1040 line 24)",
    "refundable_credits": "2025 refundable credits (Form 1040 lines 27a to 30 and Schedule 3 lines 9 and 12)",
    "applied_to_2026": "Overpayment applied to 2026 estimated tax (Form 1040 line 36)",
    "carryover_short": "Short-term capital loss carryover into 2026",
    "carryover_long": "Long-term capital loss carryover into 2026",
}


# ---------------------------------------------------------------------------
# pages and lines
# ---------------------------------------------------------------------------
def _norm(line: Page) -> tuple[str, list[tuple[int, int]]]:
    text, spans = "", []
    for w in line:
        t = w.text.lower().replace("\u2019", "'")
        spans.append((len(text), len(text) + len(t)))
        text += t + " "
    return text, spans


def _page_text(words: Page) -> str:
    return " ".join(_norm(line)[0].strip() for line in group_lines(words))


def _top_text(words: Page) -> str:
    """The page's heading: its first few printed lines."""
    return " ".join(_norm(line)[0].strip() for line in group_lines(words)[:8])


def page_kinds(words: Page) -> list[str]:
    if not words:
        return []
    top, everything = _top_text(words), _page_text(words)
    kinds = [k for k, (rx, number) in TITLES.items() if rx.search(top) and number in everything]
    if "1040x" in kinds:
        return ["1040x"]
    # Page 2 of the return opens with lines naming itemized deductions and Form 8995; it is not those forms.
    if SECOND_PAGE.search(top) and "amount from line 11a" in top:
        return ["1040"]
    # "Schedule 1 ... (Form 1040)" and worksheets mention the return too; a schedule title wins over "1040".
    if len(kinds) > 1 and "1040" in kinds:
        kinds.remove("1040")
    if not kinds and PARTNER_TITLE.search(top):
        kinds = ["partner_basis"]
    if not kinds and DEPRECIATION_TITLE.search(top):
        kinds = ["depreciation_report"]
    return kinds


def index_pages(pages: list[Page]) -> dict[str, list[Page]]:
    out: dict[str, list[Page]] = {}
    seen: set[str] = set()
    for words in pages:
        kinds = page_kinds(words)
        if not kinds:
            continue
        text = _page_text(words)
        if text in seen:                               # a second identical copy adds nothing
            continue
        seen.add(text)
        for k in kinds:
            out.setdefault(k, []).append(words)
    return out


def looks_like_prior_return(pages: list[Page]) -> bool:
    return any("1040" in page_kinds(p) for p in pages)


def return_year(found: dict[str, list[Page]]) -> int | None:
    for words in found.get("1040", []):
        years = {int(y) for groups in re.findall(r"\b(20\d\d) u\.?s\.? (?:individual )?income tax|"
                                                 r"form 1040(?:-sr)? ?\((20\d\d)\)", _top_text(words))
                 for y in groups if y}
        if not years:
            years = {int(w.text) for line in group_lines(words)[:5] for w in line if re.fullmatch(r"20\d\d", w.text)}
        if len(years) == 1:
            return years.pop()
    return None


# ---------------------------------------------------------------------------
# amounts
# ---------------------------------------------------------------------------
def _number(tok: str) -> Decimal | None:
    t = tok.strip().replace("$", "")
    t = re.sub(r"^\.+(?=[-(]|\d{1,3},\d{3})", "", t)        # the end of a dot leader, run into the amount
    if not NUMBER_RE.match(t):
        return None
    v = D(re.sub(r"[^\d.]", "", t).rstrip("."))
    if v >= D("100000000"):                            # 9+ digits are far more likely an identifier
        return None
    return -v if ("-" in t or t.startswith("(")) else v


def _mid(w: Word) -> float:
    return (w.top + w.bottom) / 2


def _after(words: Page, start: Word) -> list[Decimal]:
    """Numbers to the right of ``start`` on its row, up to the next printed word."""
    row = sorted((w for w in words if w.x0 >= start.x1 - 1 and abs(_mid(w) - _mid(start)) <= 5), key=lambda w: w.x0)
    out: list[Decimal] = []
    for i, w in enumerate(row):
        if any(c.isalpha() for c in w.text):
            break
        # On a two-column form, a bare number followed by words is the next column's line number.
        if w.text.isdigit() and i + 1 < len(row) and row[i + 1].text[:1].isalpha():
            break
        if (v := _number(w.text)) is not None:
            out.append(v)
    return out


def _line_values(words: Page, line_id: str, label: re.Pattern) -> list[list[Decimal]]:
    """For each place the label is printed, the numbers beside its line id ([] for a blank line)."""
    lines = group_lines(words)
    found: list[list[Decimal]] = []
    for i, line in enumerate(lines):
        text, spans = _norm(line)
        m = label.search(text)
        if not m:
            continue
        first = next(w for w, (s, e) in zip(line, spans) if e > m.start())
        # An amount set a few points higher than its label can sort into the line above it.
        start = i - 1 if i and line[0].top - lines[i - 1][0].top <= 6 else i
        for below in lines[start:]:
            if below[0].top - line[0].top > 45:
                break
            ids = [w for w in below if w.text.lower() == line_id and w.x0 > first.x0 + 20]
            if ids:
                found.append(_after(words, ids[-1]))
                break
    return found


def _agree(values: list[list[Decimal]]) -> tuple[str, Decimal | None]:
    """('ok', v) | ('blank', None) | ('unreadable', None) across every copy of a line."""
    if not values or any(len(v) > 1 for v in values):
        return "unreadable", None
    got = {v[0] for v in values if v}
    if not got:
        return "blank", None
    return ("ok", got.pop()) if len(got) == 1 and all(values) else ("unreadable", None)


def read_line(pages: list[Page], line_id: str, label: re.Pattern) -> tuple[str, Decimal | None]:
    return _agree([v for p in pages for v in _line_values(p, line_id, label)])


def ending_partner_basis(words: Page) -> Decimal | None:
    """The one ending-basis amount a basis worksheet states, or None. Never the item L capital account."""
    got: set[Decimal] = set()
    for line in group_lines(words):
        text, spans = _norm(line)
        m = ENDING_BASIS.search(text)
        if not m or "capital account" in text:
            continue
        tail = [w for w, (s, _e) in zip(line, spans) if s >= m.end()]
        nums = [(w, v) for w in tail if (v := _number(w.text)) is not None]
        if not nums:
            return None
        word, value = nums[-1]
        if value < 0 or (value <= 40 and "," not in word.text and "." not in word.text):
            return None                                 # that is a worksheet line number, not an amount
        got.add(value)
    return got.pop() if len(got) == 1 else None


def carryover(taxable_income: Decimal, d7: Decimal, d15: Decimal, line21_loss: Decimal) -> tuple[Decimal, Decimal]:
    """Capital Loss Carryover Worksheet (Schedule D instructions). ``taxable_income`` may be negative (line 11b
    minus line 14); ``line21_loss`` is Schedule D line 21 as a positive number. Returns (short, long)."""
    zero = D(0)
    if line21_loss <= 0:
        return zero, zero
    w4 = min(line21_loss, max(zero, taxable_income + line21_loss))
    w5 = max(zero, -d7)
    short = max(zero, w5 - (w4 + max(zero, d15))) if w5 else zero
    w9 = max(zero, -d15)
    long_ = max(zero, w9 - (max(zero, d7) + max(zero, w4 - w5))) if w9 else zero
    return short, long_


# form, line id, label: subtracted from total tax for the Form 2210 safe harbor
REFUNDABLE_LINES = (
    ("1040", "27a", _rx(r"earned income credit \(eic\)")),
    ("1040", "28", _rx(r"additional child tax credit")),
    ("1040", "29", _rx(r"american opportunity credit")),
    ("1040", "30", _rx(r"refundable adoption credit")),
    ("schedule_3", "9", _rx(r"net premium tax credit")),
    ("schedule_3", "12", _rx(r"credit for federal tax paid on fuels")),
)


def refundable_credits(found: dict[str, list[Page]]) -> Decimal | None:
    """The sum of the refundable credits, or None when one of the lines is there but unreadable."""
    total = D(0)
    for form, line_id, label in REFUNDABLE_LINES:
        values = [v for p in found.get(form, []) for v in _line_values(p, line_id, label)]
        if not values:
            continue
        st, v = _agree(values)
        if st == "unreadable":
            return None
        total += v or D(0)
    return total


def businesses(found: dict[str, list[Page]], mark_of: dict[int, list]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for n, words in enumerate(found.get("schedule_c", []), 1):
        row: dict[str, Any] = {"key": f"business_{n}", "activity_code": prior_carry.activity_code(words),
                               "material_participation": prior_carry.material_participation(words,
                                                                                            mark_of.get(id(words), []))}
        for name, line_id, label in (("gross_receipts_2025", "1", _rx(r"gross receipts or sales")),
                                     ("net_profit_2025", "31", _rx(r"net profit or \(loss\)\. ?subtract")),
                                     ("vehicle_2025", "9", _rx(r"car and truck expenses")),
                                     ("home_office_2025", "30", _rx(r"expenses for business use of your home"))):
            st, v = read_line([words], line_id, label)
            if st == "ok":
                row[name] = v
        out.append(row)
    return out


HOME_LINES = (("operating", "43", _rx(r"operating expenses\. subtract line 27")),
              ("depreciation", "44", _rx(r"excess casualty losses and depreciation")))
SECTION_179_LINE = _rx(r"carryover of disallowed deduction to 2026")


def business_carryovers(found: dict[str, list[Page]], shops: list[dict[str, Any]]) -> tuple[list[dict[str, Any]],
                                                                                          list[str]]:
    """Home office and Section 179 carryovers. With one business they go on its row; otherwise they are asked."""
    figures: list[dict[str, Any]] = []
    ask: list[str] = []
    forms = found.get("form_8829", [])
    for n, words in enumerate(forms, 1):
        for kind, line_id, label in HOME_LINES:
            st, v = read_line([words], line_id, label)
            text = f"Home office {kind} carryover into 2026 (Form 8829 line {line_id})"
            if st == "unreadable":
                ask.append(text)
            elif v:
                figures.append({"key": f"home_office_{kind}_carryover_{n}", "label": text, "amount": v})
                if len(forms) == 1 and len(shops) == 1:
                    shops[0][f"home_office_{kind}_carryover"] = v
    for n, words in enumerate([w for w in found.get("form_4562", []) if _line_values(w, "13", SECTION_179_LINE)], 1):
        st, v = read_line([words], "13", SECTION_179_LINE)
        text = "Section 179 carryover into 2026 (Form 4562 line 13)"
        if st == "unreadable":
            ask.append(text)
        elif v:
            figures.append({"key": f"section_179_carryover_{n}", "label": text, "amount": v})
            if len(shops) == 1 and n == 1:
                shops[0]["section_179_carryover"] = v
    if len(shops) > 1 and figures:
        ask.append("Which business each home office or Section 179 carryover belongs to")
    return figures, ask


def loss_asks(found: dict[str, list[Page]], shops: list[dict[str, Any]], value: dict[str, Decimal]) -> list[str]:
    """Carryforwards a business loss usually leaves that no form in the file states. Never computed here."""
    loss = -sum((s["net_profit_2025"] for s in shops if s.get("net_profit_2025", D(0)) < 0), D(0))
    ask = []
    if loss and "form_8995" not in found:
        ask.append(f"QBI loss carryforward into 2026: there is no Form 8995 in this file, and Schedule C shows a loss "
                   f"of {loss}. Ask for the figure (usually that loss, less any other 2025 business profit) and pass "
                   f"it as the correction qbi_loss_carryforward.")
    # The standard or nonbusiness deductions alone never make an NOL; a business loss larger than the wages can.
    if loss > value.get("wages", D(0)) and value.get("taxable_income") == 0 and \
            value.get("agi", D(0)) < value.get("deductions", D(0)):
        ask.append("Net operating loss: the 2025 business loss is more than the wages and income was below the "
                   "deductions. Ask the preparer whether an NOL carries to 2026; ArcaTax does not calculate or apply "
                   "one.")
    return ask


def state_returns(pages: list[Page], codes: dict[int, str]) -> list[dict[str, Any]]:
    by_state: dict[str, list[Page]] = {}
    for i, code in codes.items():
        by_state.setdefault(code, []).append(pages[i])
    out = []
    for code, words in by_state.items():
        if not prior_carry.state_year_is(words[0], PRIOR_YEAR):
            continue
        row: dict[str, Any] = {"state": code, "form_2025": prior_carry.state_residency_form(words)}
        applied = prior_carry.state_applied(words)
        if applied is not None:
            row["applied_to_2026"] = applied
        out.append(row)
    return out


def _state_asks(states: list[dict[str, Any]]) -> list[str]:
    return [f"{s['state']}: any 2025 refund applied to 2026 state estimated tax, and 2026 state estimates paid"
            for s in states if "applied_to_2026" not in s]


# ---------------------------------------------------------------------------
# reference figures: carryforwards, depreciation, payments
# ---------------------------------------------------------------------------
REFERENCE_LINES: dict[str, tuple[str, str, re.Pattern, str]] = {
    "estimates_2025": ("1040", "26", _rx(r"estimated tax payments and amount applied from"),
                       "2025 estimated tax payments (Form 1040 line 26)"),
    "depreciation_rentals": ("schedule_e", "23d", _rx(r"reported on line 18 for all properties"),
                             "2025 rental depreciation, all properties (Schedule E line 23d)"),
    "qbi_loss_carryforward": ("form_8995", "16", _rx(r"total qualified business \(loss\) carryforward"),
                              "QBI loss carryforward into 2026 (Form 8995 line 16)"),
    "reit_ptp_loss_carryforward": ("form_8995", "17", _rx(r"reit dividends and ptp \(loss\) carryforward\. ?combine"),
                                   "REIT and PTP loss carryforward into 2026 (Form 8995 line 17)"),
}
PASSIVE_LOSS_LINES = {
    "1b": _rx(r"net loss \(enter the amount from part iv,"),
    "1c": _rx(r"unallowed losses \(enter the amount from part iv,"),
    "2b": _rx(r"net loss \(enter the amount from part v,"),
    "2c": _rx(r"unallowed losses \(enter the amount from part v,"),
}


def passive_carryforward(pages: list[Page]) -> Decimal | None:
    """Form 8582: every loss on lines 1b, 1c, 2b and 2c, less the losses allowed on line 11. None if unreadable."""
    st, line3 = read_line(pages, "3", _rx(r"combine lines 1d and 2d"))
    if st == "ok" and line3 >= 0:
        return D(0)
    losses = D(0)
    for line_id, label in PASSIVE_LOSS_LINES.items():
        st, v = read_line(pages, line_id, label)
        if st == "unreadable":
            return None
        losses += abs(v or D(0))
    st, allowed = read_line(pages, "11", _rx(r"total losses allowed from all passive"))
    if st == "unreadable" or not losses or (allowed or D(0)) > losses:
        return None
    return losses - (allowed or D(0))


DATE_RE = re.compile(r"^\d{1,2}[/-]\d{1,2}[/-](\d\d|\d{4})$")
ASSET_COLUMNS = {"cost": _rx(r"cost|basis"), "prior": _rx(r"prior"), "current": _rx(r"current|2025")}


def _column_centers(line: Page) -> dict[str, float]:
    """Where each money column sits, from a report's header row. Empty unless all three are unambiguous."""
    out: dict[str, float] = {}
    for name, rx in ASSET_COLUMNS.items():
        hits = [w for w in line if rx.search(w.text)]
        if len(hits) != 1:
            return {}
        out[name] = (hits[0].x0 + hits[0].x1) / 2
    return out


def read_assets(words: Page) -> list[dict[str, Any]]:
    """Rows of a software depreciation report: date placed in service and money columns, never the description.
    Returned only if the current-year column adds up to the report's own total line."""
    columns: dict[str, float] = {}
    rows: list[dict[str, Any]] = []
    total: Decimal | None = None
    for line in group_lines(words):
        if not columns:
            columns = _column_centers(line)
            continue
        cells: dict[str, Decimal] = {}
        for w in line:
            v = _number(w.text)
            if v is None:
                continue
            center = (w.x0 + w.x1) / 2
            name = min(columns, key=lambda n: abs(columns[n] - center))
            if abs(columns[name] - center) <= 30:
                cells[name] = v
        dates = [w.text for w in line if DATE_RE.match(w.text)]
        if len(dates) == 1 and "cost" in cells and "current" in cells:
            rows.append({"placed_in_service": dates[0], "cost": cells["cost"], "prior": cells.get("prior", D(0)),
                         "current": cells["current"]})
        elif not dates and "current" in cells and "total" in _norm(line)[0]:
            total = cells["current"]
    if not rows or total is None or abs(sum(r["current"] for r in rows) - total) > 1:
        return []
    return rows


def asset_starters(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Report rows as the start of a 2026 asset list: what was deducted through 2025. The user still says what each
    one is, which business it belongs to and how much of it was Section 179 or the special allowance."""
    out = []
    for r in rows:
        month, day, year = (int(x) for x in re.split(r"[/-]", r["placed_in_service"]))
        year += 0 if year > 99 else 2000 if year <= PRIOR_YEAR % 100 else 1900
        try:
            placed = date(year, month, day)
        except ValueError:
            continue
        if placed.year <= PRIOR_YEAR:
            out.append({"placed_in_service": placed.isoformat(), "cost": float(r["cost"]),
                        "prior_depreciation": float(r["prior"] + r["current"])})
    return out


def reference_figures(found: dict[str, list[Page]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """(figures, depreciation report rows, things to ask) beyond what feeds the 2026 return."""
    figures: list[dict[str, Any]] = []
    ask: list[str] = []

    def add(key: str, label: str, amount: Decimal) -> None:
        figures.append({"key": key, "label": label, "amount": amount})

    for key, (form, line_id, label, text) in REFERENCE_LINES.items():
        if form not in found:
            continue
        st, v = read_line(found[form], line_id, label)
        if st == "ok":
            add(key, text, abs(v))
        elif st == "unreadable":
            ask.append(text)
    for n, words in enumerate(found.get("schedule_c", []), 1):
        st, v = read_line([words], "13", _rx(r"depreciation and section 179"))
        if st == "ok":
            add(f"depreciation_business_{n}", f"2025 depreciation, business {n} (Schedule C line 13)", v)
    if "form_8582" in found:
        lost = passive_carryforward(found["form_8582"])
        if lost is None:
            ask.append("Passive losses carried into 2026 (Form 8582 worksheets)")
        elif lost:
            add("passive_loss_carryforward", "Passive losses carried into 2026 (Form 8582)", lost)
    nol = read_line(found.get("schedule_1", []), "8a", _rx(r"net operating loss"))
    if nol[0] == "ok" and nol[1]:
        ask.append("Net operating loss still unused after 2025 (your NOL carryover worksheet)")
    carried = read_line(found.get("schedule_a", []), "13", _rx(r"carryover from prior year"))
    if carried[0] == "ok" and carried[1]:
        ask.append("Charitable contributions still carried forward into 2026 (your carryover worksheet)")
    if "form_1116" in found:
        ask.append("Unused foreign tax credit carried into 2026 (Form 1116 Schedule B)")

    assets = [row for words in found.get("depreciation_report", []) for row in read_assets(words)]
    if not assets and ("depreciation_report" in found or "form_4562" in found):
        ask.append("Depreciation schedule: for each asset, date placed in service, cost and depreciation taken so far")
    return figures, assets, ask


# ---------------------------------------------------------------------------
# IRS transcripts
# ---------------------------------------------------------------------------
EXPORT_HELP = [
    "Use the PDF of your return, not the software's own data file: that file format is the vendor's and ArcaTax does "
    "not read it.",
    "TurboTax Online: under 'Tax returns and docs', choose 2025, then 'Download/print return (PDF)'. If it offers to "
    "include government and TurboTax worksheets, include them. Do not start or file an amendment to get them.",
    "TurboTax or H&R Block desktop software: open the 2025 return and print it to PDF. In H&R Block choose 'Official "
    "return plus worksheets'.",
    "Other software or a preparer: ask for the full client copy as a PDF, including the basis, carryover and "
    "depreciation worksheets.",
    "Save the PDF into your ArcaTax tax documents folder. Do not attach it to the chat.",
]

TRANSCRIPT_HELP = [
    "Go to https://www.irs.gov/individuals/get-transcript and sign in to your IRS Individual Online Account. "
    "If you do not have one, create it there; registration is through ID.me or Login.gov.",
    "Open the 'Tax Records' page, then the link for 'transcripts'.",
    "For tax year 2025, download the 'Tax Return Transcript'. The 'Wage & Income Transcript' is optional and lists "
    "the W-2s and 1099s the IRS received for you.",
    "Save each PDF into your ArcaTax tax documents folder. Do not attach it to the chat.",
    "If you cannot sign in, use 'Get transcript by mail' on the same page or call 800-908-9946. The IRS says it "
    "arrives in 5 to 10 calendar days at the address on file.",
    "A transcript is not a copy of your return and does not show basis. For stock or partnership basis, use Form 7203 "
    "or your tax preparer's basis worksheet.",
]

_RETURN_TRANSCRIPT = _rx(r"tax return transcript|record of account")
_WAGE_TRANSCRIPT = _rx(r"wage (and|&) income")
_ACCOUNT_TRANSCRIPT = _rx(r"account transcript")

# key -> label exactly as printed, without the colon; the IRS-corrected "PER COMPUTER" line wins when present
TRANSCRIPT_LINES = {
    "agi": "adjusted gross income",
    "taxable_income": "taxable income",
    "total_tax": "total tax liability tp figures",
    "applied_to_2026": "applied to next year's estimated tax",
    "capital_gain": "capital gain or loss: (schedule d)",
    "d7": "net short-term gain/loss",
    "d15": "net long-term gain/loss",
}
# information return named on a wage and income transcript -> the checklist question it answers
TRANSCRIPT_FORMS = {
    "w2_job": _rx(r"\bform w-2\b(?!g)"),
    "interest": _rx(r"\bform 1099-int\b"),
    "dividends": _rx(r"\bform 1099-div\b"),
    "sold_investments": _rx(r"\bform 1099-b\b"),
    "self_employment": _rx(r"\bform 1099-(nec|k)\b"),
    "retirement_distributions": _rx(r"\bform 1099-r\b"),
    "social_security": _rx(r"\bform ssa-1099\b"),
    "hsa": _rx(r"\bform (5498|1099)-sa\b"),
    "marketplace_insurance": _rx(r"\bform 1095-a\b"),
    "s_corp_k1": _rx(r"schedule k-1 \(form 1120-?s\)"),
    "partnership_k1": _rx(r"schedule k-1 \(form 1065\)"),
}


def transcript_kind(pages: list[Page]) -> str | None:
    if not pages or not pages[0]:
        return None
    top = _top_text(pages[0])
    if "transcript" not in " ".join(_page_text(p) for p in pages[:2] if p):
        return None
    for kind, rx in (("wage", _WAGE_TRANSCRIPT), ("return", _RETURN_TRANSCRIPT), ("account", _ACCOUNT_TRANSCRIPT)):
        if rx.search(top):
            return kind
    return None


def _transcript_year(pages: list[Page]) -> int | None:
    text = " ".join(_page_text(p) for p in pages[:2])
    years = {int(y) for y in re.findall(r"(?:tax period(?: ending| requested)?|tax year)\s*:?\s*"
                                        r"(?:dec(?:\.|ember)? 31, |12-31-|12/31/)?(20\d\d)", text)}
    return years.pop() if len(years) == 1 else None


def _labeled(pages: list[Page], label: str) -> tuple[str, Decimal | None]:
    rx = re.compile(re.escape(label) + r"\s*:?\s+(\S+)\s*$")
    got: set[Decimal] = set()
    seen = False
    for words in pages:
        for line in group_lines(words):
            text = _norm(line)[0].strip()
            if not text.startswith(label + ":") and not (text.startswith(label) and label.endswith(")")):
                continue
            seen = True
            m = rx.match(text)
            v = _number(m.group(1)) if m else None
            if v is not None:
                got.add(v)
    if len(got) == 1:
        return "ok", got.pop()
    return ("unreadable" if got or seen else "absent"), None


def parse_transcript(kind: str, pages: list[Page]) -> dict[str, Any]:
    if kind == "account":
        return _refuse("doc_account_transcript", "This is an account transcript, which does not have the line "
                                                 "items. Download the Tax Return Transcript for 2025 instead.")
    if _transcript_year(pages) != PRIOR_YEAR:
        return _refuse("doc_wrong_tax_year", f"I need the transcript for tax year {PRIOR_YEAR}, and this does not "
                                             "look like it.")
    base = {"ok": True, "stock_basis": [], "partnership_basis": [], "ask": [], "amounts": {}, "answers": {},
            "reference": [], "assets": []}
    if kind == "wage":
        text = " ".join(_page_text(p) for p in pages)
        answers = {field: True for field, rx in TRANSCRIPT_FORMS.items() if rx.search(text)}
        if not answers:
            return _refuse("doc_no_forms", "I did not recognize any forms on this wage and income transcript.")
        return {**base, "answers": answers, "forms": {"wage_and_income_transcript": 1},
                "notes": ["A wage and income transcript only shows which forms to expect. Amounts from it are not "
                          "used: they are 2025 figures, and the 2026 forms are needed for the 2026 return."]}

    value: dict[str, Decimal] = {}
    status: dict[str, str] = {}
    corrected = False
    for key, label in TRANSCRIPT_LINES.items():
        st, v = _labeled(pages, label)
        pst, pv = _labeled(pages, label + " per computer")
        if pst == "ok":
            corrected = corrected or (v is not None and v != pv)
            st, v = pst, pv
        status[key] = st
        if v is not None:
            value[key] = v
    if "agi" not in value:
        return _refuse("doc_no_amounts", "I could not read the amounts on this transcript reliably, so I have not "
                                         "guessed. You can type them instead.")
    amounts = {"agi": value["agi"]}
    ask: list[str] = []
    status_2025 = prior_carry.transcript_filing_status(pages)
    for key in ("total_tax", "applied_to_2026"):
        if key in value:
            amounts[key] = value[key]
        else:
            ask.append(LABELS[key])

    answers: dict[str, bool] = {}
    gain = value.get("capital_gain")
    if status["capital_gain"] == "ok" and gain is not None:
        if gain >= 0:
            amounts["carryover_short"] = amounts["carryover_long"] = D(0)
            answers["capital_loss_carryover"] = False
        # A transcript shows taxable income as zero when it was negative, so zero cannot be used.
        elif value.get("taxable_income", D(0)) > 0 and all(k in value for k in ("d7", "d15")):
            s, l = carryover(value["taxable_income"], value["d7"], value["d15"], -gain)
            amounts["carryover_short"], amounts["carryover_long"] = s, l
            answers["capital_loss_carryover"] = s + l > 0
    if "carryover_short" not in amounts and (gain is not None or status["capital_gain"] == "unreadable"):
        ask.append("Capital loss carryover into 2026 (from your Capital Loss Carryover Worksheet)")
    if amounts.get("applied_to_2026", D(0)) > 0:
        answers["estimated_or_applied"] = True
    notes = ["A transcript does not show stock or partnership basis. Ask the user for basis (Form 7203 or a basis "
             "worksheet).",
             "Refundable credits are not read from a transcript. Ask whether 2025 had any (earned income, additional "
             "child tax, American opportunity, premium tax): they lower the total tax used for the safe harbor."]
    if corrected:
        notes.append("The IRS changed at least one figure when processing the return; the corrected ones are shown.")
    return {**base, "amounts": amounts, "answers": answers, "ask": ask, "notes": notes, "filing_status": status_2025,
            "forms": {"tax_return_transcript": 1}}


def looks_like_prior_year_document(pages: list[Page]) -> bool:
    if transcript_kind(pages) is not None or looks_like_prior_return(pages):
        return True
    return any(prior_carry.state_year_is(pages[i], PRIOR_YEAR) for i in prior_carry.state_pages(pages))


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
def _fillable_values(path: Path) -> bool:
    """True when the PDF keeps its numbers in form fields, which the text layer does not show."""
    try:
        from pypdf import PdfReader

        fields = PdfReader(str(path)).get_fields() or {}
        return any(f.get("/FT") == "/Tx" and str(f.get("/V") or "").strip() for f in fields.values())
    except Exception:
        return False


def _load(path: Path) -> list[Page] | None:
    if path.suffix.lower() == ".pdf":
        pages = intake.pdf_pages(path, MAX_PAGES)
        if sum(len(p) for p in pages) >= 8:
            return pages
    return intake.OCR_ENGINE(path, SCAN_PAGES)


def _refuse(reason: str, message: str) -> dict[str, Any]:
    return {"ok": False, "status": "could_not_read", "reason_code": reason, "message": message}


def parse(pages: list[Page], marks: list[list] | None = None) -> dict[str, Any]:
    """Pure reading step: page lists (and the check box marks on each) in, fixed keys and Decimals out."""
    kind = transcript_kind(pages)
    if kind:
        return parse_transcript(kind, pages)
    codes = prior_carry.state_pages(pages)
    states = state_returns(pages, codes)
    mark_of = {id(words): m for words, m in zip(pages, marks or [])}
    found = index_pages([words for i, words in enumerate(pages) if i not in codes])
    if "1040" not in found:
        if states:                                          # a state return saved on its own
            return {"ok": True, "forms": {"state_return": len(states)}, "amounts": {}, "stock_basis": [],
                    "partnership_basis": [], "answers": {}, "ask": _state_asks(states), "notes": [], "reference": [],
                    "assets": [], "states": states}
        return _refuse("doc_not_prior_return", "I did not find a Form 1040 in this document.")
    if return_year(found) != PRIOR_YEAR:
        return _refuse("doc_wrong_tax_year", f"I need your {PRIOR_YEAR} Form 1040, and this does not look like it.")

    status: dict[str, str] = {}
    value: dict[str, Decimal] = {}
    for key, (form, line_id, label) in LINES.items():
        st, v = read_line(found.get(form, []), line_id, label)
        status[key] = st
        if v is not None:
            value[key] = v
    if "agi" not in value and "agi_page2" in value:
        value["agi"], status["agi"] = value["agi_page2"], "ok"
    if "agi" not in value or ("agi_page2" in value and value["agi_page2"] != value["agi"]):
        return _refuse("doc_no_amounts", "I could not read the amounts on this return reliably, so I have not "
                                         "guessed. A copy saved from your tax software with 'print to PDF' usually "
                                         "works. You can also answer the questions and type the amounts.")

    amounts: dict[str, Decimal] = {"agi": value["agi"]}
    ask: list[str] = []
    if "total_tax" in value:
        amounts["total_tax"] = value["total_tax"]
        credits = refundable_credits(found)
        if credits is None:
            ask.append(LABELS["refundable_credits"])
        else:
            if credits:
                amounts["refundable_credits"] = credits
    else:
        ask.append(LABELS["total_tax"])
    if status["applied_to_2026"] in ("ok", "blank"):
        amounts["applied_to_2026"] = value.get("applied_to_2026", D(0))
    else:
        ask.append(LABELS["applied_to_2026"])

    carry_known = False
    if "schedule_d" in found:
        d21_ok = status["d21"] in ("ok", "blank") and status["d16"] in ("ok", "blank")
        loss = abs(value.get("d21", D(0)))
        if d21_ok and value.get("d16", D(0)) < 0 and not loss:
            d21_ok = False                                  # a loss year must show line 21
        if d21_ok and not loss:
            amounts["carryover_short"], amounts["carryover_long"], carry_known = D(0), D(0), True
        elif d21_ok:
            ti = value.get("taxable_income")
            if ti is not None and ti == 0:                  # line 15 is zero when the true figure is negative
                ti = value["agi"] - value["deductions"] if "deductions" in value else None
            if ti is not None and all(status[k] in ("ok", "blank") for k in ("d7", "d15")):
                s, l = carryover(ti, value.get("d7", D(0)), value.get("d15", D(0)), loss)
                amounts["carryover_short"], amounts["carryover_long"], carry_known = s, l, True
        if not carry_known:
            ask.append("Capital loss carryover into 2026 (from your Capital Loss Carryover Worksheet)")

    stock: list[dict[str, Any]] = []
    for words in found.get("form_7203", []):
        if not _line_values(words, "1", STOCK_LINES["beginning"][1]):
            continue                                        # page 2 of the form
        row: dict[str, Any] = {"key": f"s_corp_{len(stock) + 1}"}
        for name, (line_id, label) in STOCK_LINES.items():
            _st, v = read_line([words], line_id, label)
            if v is not None:
                row[name] = v
        if "ending" not in row:
            ask.append(f"S corporation stock basis at the end of 2025 (Form 7203 line 15, form number {len(stock) + 1})")
        stock.append(row)

    partners: list[dict[str, Any]] = []
    for words in found.get("partner_basis", []):
        basis = ending_partner_basis(words)
        if basis is not None:
            partners.append({"key": f"partnership_{len(partners) + 1}", "ending": basis})

    figures, assets, more = reference_figures(found)
    ask += more

    status_2025 = None
    deps: list[dict[str, Any]] | None = None
    more_than_four = False
    for words in found["1040"]:
        status_2025 = status_2025 or prior_carry.filing_status(words, mark_of.get(id(words), []))
        table = prior_carry.dependents(words, mark_of.get(id(words), []))
        if table is not None:
            deps, more_than_four = table
    if status_2025 is None:
        ask.append("Filing status on the 2025 return")
    if deps is None:
        ask.append("Dependents on the 2025 return")
    elif more_than_four:
        ask.append("Dependents after the fourth (they are listed on a statement attached to the return)")
    shops = businesses(found, mark_of)
    carried, more = business_carryovers(found, shops)
    figures += carried
    ask += more + loss_asks(found, shops, value)
    ask += _state_asks(states)
    vehicle_rows = [row for i, words in enumerate(pages) if i not in codes for row in prior_carry.vehicles(words)]
    expensed = [row for words in found.get("form_4562", []) for row in prior_carry.section_179_items(words)]
    forms = {k: len(v) for k, v in found.items() if k not in ("1040", "1040x")}
    if stock:
        forms["form_7203"] = len(stock)
    answers: dict[str, bool] = {}
    for field, key in (("w2_job", "wages"), ("interest", "interest"), ("dividends", "dividends"),
                       ("retirement_distributions", "ira"), ("retirement_distributions", "pensions"),
                       ("social_security", "social_security")):
        if value.get(key, D(0)) > 0:
            answers[field] = True
    for field, form in (("itemized", "schedule_a"), ("self_employment", "schedule_c"), ("rental", "schedule_e"),
                        ("s_corp_k1", "form_7203"), ("partnership_k1", "partner_basis"), ("hsa", "form_8889"),
                        ("marketplace_insurance", "form_8962")):
        if form in forms:
            answers[field] = True
    # Schedule E also reports K-1 income, so it shows a rental only when it has rental depreciation or no K-1 does.
    if answers.get("rental") and (stock or partners) and not any(f["key"] == "depreciation_rentals" and f["amount"]
                                                                 for f in figures):
        del answers["rental"]
    if carry_known:
        answers["capital_loss_carryover"] = amounts["carryover_short"] + amounts["carryover_long"] > 0
    if amounts.get("applied_to_2026", D(0)) > 0:
        answers["estimated_or_applied"] = True

    notes = []
    if "1040x" in found:
        notes.append("This file also has an amended return (Form 1040-X). Ask which figures are final before saving.")
    if stock:
        notes.append("Debt basis and losses suspended by basis (Form 7203 Parts II and III) are not carried yet.")
    if figures or assets:
        notes.append("Carryforward, depreciation and 2025 payment figures are kept for reference. ArcaTax does not "
                     "apply them to 2026 yet, and 2026 depreciation is not the same as 2025's.")
    notes.append("Ask what 2026 estimated tax payments have actually been made; a 2025 return cannot show them. The "
                 "payment history in the IRS online account does.")
    if ("schedule_e" in forms or "form_8995" in forms) and not partners:
        notes.append("If you were a partner: this return does not show your partnership basis. Ask the user for it; "
                     "the K-1 capital account is not basis.")
    if states:
        forms["state_return"] = len(states)
    return {"ok": True, "forms": forms, "amounts": amounts, "stock_basis": stock, "partnership_basis": partners,
            "answers": answers, "ask": ask, "notes": notes, "reference": figures, "assets": assets,
            "filing_status": status_2025, "dependents": deps or [], "more_than_four_dependents": more_than_four,
            "businesses": shops, "states": states, "vehicles": vehicle_rows, "section_179_items": expensed}


def _floats(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, dict):
        return {k: _floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_floats(v) for v in obj]
    return obj


def _strings(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _strings(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_strings(v) for v in obj]
    return obj


def read(doc_id: str) -> dict[str, Any]:
    index = intake._read_json(intake._index_path(), {"files": {}, "saved": {}})
    path_str = index.get("files", {}).get(doc_id)
    if not path_str or not Path(path_str).is_file():
        return {"ok": False, "status": "error", "reason_code": "unknown_doc",
                "message": "I do not know that document. Run scan_intake_folder again."}
    path = Path(path_str)
    pages = _load(path)
    if pages is None:
        return _refuse("doc_needs_ocr", "This looks like a scan or photo; reading it needs the optional local OCR "
                                        "add-on, which is not installed. You can answer the questions instead.")
    marks = None
    if path.suffix.lower() == ".pdf" and sum(len(p) for p in pages) >= 8:
        marks = prior_carry.page_marks(path, len(pages))
    res = parse(pages, marks)
    if not res["ok"]:
        if res["reason_code"] == "doc_no_amounts" and path.suffix.lower() == ".pdf" and _fillable_values(path):
            res["message"] = ("The numbers in this PDF are in fillable form fields. Open it, choose Print, save as "
                              "PDF into the same folder, and read that copy.")
        return {**res, "how_to_export_from_tax_software": EXPORT_HELP, "how_to_get_a_transcript": TRANSCRIPT_HELP}
    intake.save_pending(doc_id, {"kind": KIND, "result": _strings(res)})
    return {
        "ok": True, "status": "read_needs_confirmation", "doc_id": doc_id, "tax_year_detected": PRIOR_YEAR,
        "forms_in_return": res["forms"],
        "amounts": [{"key": k, "label": LABELS[k], "amount": float(v)} for k, v in res["amounts"].items()],
        "stock_basis_from_form_7203": _floats(res["stock_basis"]),
        "partnership_basis_from_worksheet": _floats(res["partnership_basis"]),
        "other_figures_for_reference": _floats(res["reference"]),
        "depreciation_assets": _floats(res["assets"]),
        "asset_list_starters": asset_starters(res["assets"]),
        "last_year_answers": res["answers"],
        "filing_status_2025": res.get("filing_status"),
        "dependents_2025": res.get("dependents", []),
        "businesses_2025": _floats(res.get("businesses", [])),
        "state_returns_2025": _floats(res.get("states", [])),
        "vehicles_2025": _floats(res.get("vehicles", [])),
        "section_179_items_2025": _floats(res.get("section_179_items", [])),
        "could_not_read_please_ask": res["ask"],
        "notes": res["notes"],
        "next_step": "Show the user every amount and ask them to check it against their return. Ask what is true for "
                     "2026: filing status (filing_status_2026 if it changed); for each dependent, whether they are "
                     "still claimed, their birth year, months lived with the user in 2026 and whether they have an SSN "
                     "valid for work, which the 2025 form does not settle (dependents); for each "
                     "business, whether it is still operating and a short nickname (businesses). For each basis "
                     "figure, ask which S corporation or partnership it belongs to (the amounts beside it help them "
                     "tell). Then call confirm_prior_year with confirmed_by_user=true. Nothing is saved until then.",
    }


# ---------------------------------------------------------------------------
# confirming
# ---------------------------------------------------------------------------
def summary_path() -> Path:
    return user_data_dir() / f"prior_year_{PRIOR_YEAR}.json"


def saved_summary() -> dict[str, Any] | None:
    return intake._read_json(summary_path(), None)


def _error(message: str) -> dict[str, Any]:
    return {"ok": False, "status": "error", "message": message}


class CarriedDependent(_Base):
    """What the user says about a dependent listed on the 2025 return."""

    birth_year: int = Field(ge=1900, le=2100)
    months_lived_with_you: int = Field(ge=0, le=12, description="In 2026, as the user says. The 2025 form only shows "
                                       "more than half of that year.")
    has_valid_ssn: bool = Field(description="The user says whether they have an SSN valid for work")
    name: Label | None = Field(default=None, description="First name or nickname the user typed; never an SSN")
    relationship: Label | None = None


class CarriedBusiness(_Base):
    name: Label = Field(description="A short nickname the user gives the business")
    owner: Owner = Owner.TAXPAYER
    home_office_operating_carryover: Decimal | None = Field(default=None, ge=0, description="Only to correct or "
                                                            "supply 2025 Form 8829 line 43")
    home_office_depreciation_carryover: Decimal | None = Field(default=None, ge=0, description="Form 8829 line 44")
    section_179_carryover: Decimal | None = Field(default=None, ge=0, description="Form 4562 line 13")


def _carry_get(shop: ScheduleCBusiness, field: str) -> Decimal:
    if field == "section_179_carryover":
        return shop.section_179_carryover
    return getattr(shop.home_office, field.removeprefix("home_office_"))


def _carry_set(shop: ScheduleCBusiness, field: str, value: Decimal) -> None:
    if field == "section_179_carryover":
        shop.section_179_carryover = value
    else:
        setattr(shop.home_office, field.removeprefix("home_office_"), value)


def confirm(state: TaxReturnState, doc_id: str, corrections: dict[str, float] | None,
            basis_for_k1: dict[str, str] | None, replace_existing: bool,
            filing_status_2026: str | None = None,
            dependents: dict[str, CarriedDependent | None] | None = None,
            businesses: dict[str, CarriedBusiness] | None = None) -> dict[str, Any]:
    """Apply a pending prior-year read to ``state``. The caller saves the state, then calls ``finish``."""
    pend = intake.load_pending(doc_id)
    if not pend or pend.get("kind") != KIND:
        return _error("No pending prior-year return for that document. Run read_prior_year_return first.")
    res = pend["result"]
    amounts = {k: D(v) for k, v in res["amounts"].items()}
    basis = {r["key"]: D(r["ending"]) for r in res["stock_basis"] + res["partnership_basis"] if "ending" in r}
    reference = {r["key"]: D(r["amount"]) for r in res["reference"]}
    state_paid = {f"state_{r['state']}": D(r["applied_to_2026"]) for r in res.get("states", []) if "applied_to_2026" in r}
    state_keys = {f"state_{r['state']}" for r in res.get("states", [])}
    keys = (set(LABELS) | set(basis) | set(reference) | {r["key"] for r in res["stock_basis"]} | state_keys
            | {"qbi_loss_carryforward"})
    for k, v in (corrections or {}).items():
        if k not in keys:
            return _error(f"'{k}' is not a figure from this return. Valid keys: {', '.join(sorted(keys))}.")
        amount = D(str(v))
        if amount < 0 and k != "agi":
            return _error(f"'{k}' cannot be negative.")
        (state_paid if k in state_keys else amounts if k in LABELS
         else reference if k in reference or k == "qbi_loss_carryforward" else basis)[k] = amount

    targets = []
    for key, record_id in (basis_for_k1 or {}).items():
        if key not in basis:
            return _error(f"There is no basis figure '{key}'.")
        partner = key.startswith("partnership_")
        k1 = next((k for k in (state.k1_1065 if partner else state.k1_1120s) if k.id == record_id), None)
        if k1 is None:
            return _error(f"'{record_id}' is not a saved K-1 of the right kind for '{key}'.")
        targets.append((key, k1, "basis_start_of_year" if partner else "stock_basis_start_of_year"))
    if len({id(k1) for _, k1, _ in targets}) != len(targets):
        return _error("Two basis figures point at the same K-1. If they are two stock blocks of one company, add "
                      "them and pass the total as a correction on one key.")

    short, long_ = amounts.get("carryover_short", D(0)), amounts.get("carryover_long", D(0))
    applied = amounts.get("applied_to_2026", D(0))
    conflicts = []
    now = state.carryovers
    if (short or long_) and (now.short_term or now.long_term) and (now.short_term, now.long_term) != (short, long_):
        conflicts.append("capital loss carryover")
    if applied and state.payments.prior_year_overpayment_applied not in (0, applied):
        conflicts.append("overpayment applied to 2026")
    conflicts += [f"basis on a saved K-1 ({key})" for key, k1, field in targets
                  if getattr(k1, field) is not None and getattr(k1, field) != basis[key]]
    # filing status: what the user says for 2026 wins; otherwise last year's, never over a saved one unasked
    profile = state.profile
    new_status = FilingStatus(filing_status_2026 or res["filing_status"]) if (
        filing_status_2026 or res.get("filing_status")) else None
    if not filing_status_2026 and new_status and profile.filing_status not in (None, new_status):
        conflicts.append("filing status")

    read_deps = {r["key"]: r for r in res.get("dependents", [])}
    new_deps: list[Dependent] = []
    for key, answer in (dependents or {}).items():
        if key not in read_deps:
            return _error(f"There is no dependent '{key}' on the 2025 return.")
        if answer is None:
            continue                                        # not claimed for 2026
        row = read_deps[key]
        new_deps.append(Dependent(
            name=answer.name or key.replace("_", " "), birth_year=answer.birth_year,
            relationship=answer.relationship or row["relationship"],
            months_lived_with_you=answer.months_lived_with_you, has_valid_ssn=answer.has_valid_ssn,
            full_time_student=row["full_time_student"], permanently_disabled=row["permanently_disabled"]))
    if new_deps and profile.dependents and profile.dependents != new_deps:
        conflicts.append("dependents")

    read_shops = {r["key"]: r for r in res.get("businesses", [])}
    new_shops: list[ScheduleCBusiness] = []
    carry_shops: list[tuple[ScheduleCBusiness, dict[str, Decimal]]] = []
    for key, answer in (businesses or {}).items():
        if key not in read_shops:
            return _error(f"There is no business '{key}' on the 2025 return.")
        row = read_shops[key]
        carry = {field: D(row[field]) for field in ("home_office_operating_carryover",
                                                    "home_office_depreciation_carryover", "section_179_carryover")
                 if field in row}
        for field in ("home_office_operating_carryover", "home_office_depreciation_carryover",
                      "section_179_carryover"):
            if getattr(answer, field) is not None:
                carry[field] = getattr(answer, field)
        same = next((b for b in state.schedule_c if b.name.lower() == answer.name.lower()), None)
        if same:                                            # already set up; only the carryovers are added
            carry_shops.append((same, carry))
            continue
        code = row.get("activity_code")
        new_shops.append(ScheduleCBusiness(
            name=answer.name, owner=answer.owner, principal_activity=f"business code {code}" if code else "",
            material_participation=row.get("material_participation") is not False))
        carry_shops.append((new_shops[-1], carry))

    total = amounts.get("total_tax")
    safe_harbor = None if total is None else max(D(0), total - amounts.get("refundable_credits", D(0)))
    pay = state.payments
    if safe_harbor is not None and pay.prior_year_total_tax not in (None, safe_harbor):
        conflicts.append("2025 total tax")
    if "agi" in amounts and pay.prior_year_agi not in (None, amounts["agi"]):
        conflicts.append("2025 adjusted gross income")
    qbi = reference.get("qbi_loss_carryforward", D(0))
    if qbi and state.carryovers.qbi_loss not in (0, qbi):
        conflicts.append("QBI loss carryforward")
    for shop, carry in carry_shops:
        for field, v in carry.items():
            now_value = _carry_get(shop, field)
            if now_value not in (0, v):
                conflicts.append(f"{field.replace('_', ' ')} for {shop.name}")
    for key, paid in state_paid.items():
        saved = state.states.get(key[6:])
        if paid and saved and saved.estimated_payments not in (0, paid):
            conflicts.append(f"{key[6:]} estimated payments")

    if conflicts and not replace_existing:
        return {"ok": False, "status": "needs_answer",
                "question": f"The return already has a different value for: {', '.join(conflicts)}. Replace it with "
                            "last year's figure? If yes, call again with replace_existing=true."}

    applied_to: list[str] = []
    if new_status:
        profile.filing_status = new_status
        applied_to.append(f"filing status: {prior_carry.STATUS_NAMES[new_status.value]}")
    if new_deps:
        profile.dependents = new_deps
        applied_to.append(f"{len(new_deps)} dependent(s)")
    if read_deps and dependents is not None and set(read_deps) <= set(dependents) \
            and not res.get("more_than_four_dependents"):
        profile.dependents_confirmed = True
    for shop in new_shops:
        state.schedule_c.append(shop)
        applied_to.append(f"Schedule C business '{shop.name}' (no 2026 amounts yet)")
    for shop, carry in carry_shops:
        for field, v in carry.items():
            _carry_set(shop, field, v)
            applied_to.append(f"{field.replace('_', ' ')} on '{shop.name}'")
    if qbi:
        state.carryovers = state.carryovers.model_copy(update={"qbi_loss": qbi})
        applied_to.append("QBI loss carryforward")
    if safe_harbor is not None:
        pay.prior_year_total_tax = safe_harbor
        applied_to.append("2025 total tax for the estimated tax safe harbor")
    if "agi" in amounts:
        pay.prior_year_agi = amounts["agi"]
        applied_to.append("2025 adjusted gross income")
    for key, paid in state_paid.items():
        if paid:
            code = key[6:]
            inputs = state.states.get(code) or StateInputs()
            inputs.estimated_payments = paid
            state.states[code] = inputs
            applied_to.append(f"{code} 2025 overpayment as a 2026 estimated payment")
    if short or long_:
        state.carryovers = state.carryovers.model_copy(update={"short_term": short, "long_term": long_})
        applied_to.append("capital loss carryover")
    if applied:
        state.payments.prior_year_overpayment_applied = applied
        applied_to.append("overpayment applied to 2026 estimated tax")
    for key, k1, field in targets:
        setattr(k1, field, basis[key])
        applied_to.append(f"basis on K-1 '{k1.label}'")

    # The user's own answers always win over what the forms suggest.
    answers = state.checklist.last_year.model_dump()
    for field, v in res["answers"].items():
        if field == "capital_loss_carryover":
            v = bool(short or long_)
        if answers.get(field) is None:
            answers[field] = v
    state.checklist.last_year = PriorYearAnswers(**answers)
    state.checklist.marks["prior_year"] = ChecklistMark.DONE      # read and confirmed

    assigned = {key for key, _, _ in targets}
    # A second document (say a transcript after the return) adds to what was saved; it does not erase it.
    before = saved_summary() or {}
    unassigned = {**before.get("basis_not_yet_on_a_k1", {}), **{k: str(v) for k, v in basis.items()}}
    unassigned = {k: v for k, v in unassigned.items() if k not in assigned}
    summary = {
        "tax_year": PRIOR_YEAR, "forms": {**before.get("forms", {}), **res["forms"]},
        "amounts": {**before.get("amounts", {}), **{k: str(v) for k, v in amounts.items()}},
        "reference": {**before.get("reference", {}), **{k: str(v) for k, v in reference.items()}},
        "depreciation_assets": res["assets"] or before.get("depreciation_assets", []),
        "vehicles": res.get("vehicles") or before.get("vehicles", []),
        "section_179_items": res.get("section_179_items") or before.get("section_179_items", []),
        "basis_not_yet_on_a_k1": unassigned,
    }
    pending_deps = sorted(k for k in read_deps if k not in (dependents or {}))
    pending_shops = sorted(k for k in read_shops if k not in (businesses or {}))
    return {"ok": True, "status": "saved", "applied_to_2026_return": applied_to, "summary": summary,
            "still_to_answer": pending_deps + pending_shops,
            "basis_not_yet_on_a_k1": {k: float(v) for k, v in unassigned.items()},
            "note": "Anything still to answer: read the return again and confirm with those answers. "
                    "Basis not yet on a K-1: when the user enters that 2026 K-1, pass the figure as "
                    "stock_basis_start_of_year or basis_start_of_year after they confirm it."}


def finish(doc_id: str, summary: dict[str, Any]) -> None:
    intake._write_json(summary_path(), summary)
    intake.mark_saved(doc_id, f"prior-year-{PRIOR_YEAR}")
