"""Who was on last year's return: filing status, dependents, Schedule C businesses and state returns.

Read locally, like ``prior_year``. Dependent names and SSNs, business names, addresses and EINs are never used: a
column or line is only checked for being filled in, a relationship is mapped to a fixed list of words, and a business
is known by its six-digit activity code.

Check boxes are found as marks (an X or check glyph, or strokes drawn in the box) beside the printed label, using the
layout of the IRS 2025 Form 1040 and Schedule C. A box that cannot be read is left for the user to answer.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from .intake import Page, Word, group_lines

D = Decimal
Mark = tuple[float, float]                                 # centre of a mark: (x, top)

MARK_CHARS = set("Xx\u2713\u2714\u2715\u2716\u2717\u2718\u2612\u25a0\u25cf")
MARK_FONTS = ("dingbat", "wingding")


def page_marks(path: Path, limit: int) -> list[list[Mark]]:
    """The centres of everything on each page that could be a tick in a check box."""
    import pdfplumber

    out: list[list[Mark]] = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages[:limit]:
            marks: list[Mark] = []
            ink = [c for c in page.chars if c["text"].strip()]
            for c in ink:
                font = str(c.get("fontname", "")).lower()
                if c.get("size", 0) <= 14 and (any(f in font for f in MARK_FONTS)
                                               or (c["text"] in MARK_CHARS and _stands_alone(c, ink))):
                    marks.append(((c["x0"] + c["x1"]) / 2, (c["top"] + c["bottom"]) / 2))
            if not marks:                               # drawn ticks, only where no typed ones exist
                for o in [*page.lines, *page.curves]:
                    if 2 < o["x1"] - o["x0"] <= 12 and 2 < o["bottom"] - o["top"] <= 12 and _has_diagonal(o):
                        marks.append(((o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2))
            out.append(marks)
    return out


def _stands_alone(c: dict, ink: list[dict]) -> bool:
    """False for a letter inside a word, such as the x in "tax"."""
    return not any(o is not c and o["text"].isalnum() and abs(o["top"] - c["top"]) <= 2
                   and (-1 <= o["x0"] - c["x1"] <= 1.2 or -1 <= c["x0"] - o["x1"] <= 1.2) for o in ink)


def _has_diagonal(o: dict) -> bool:
    """A stroke running across most of its shape both ways: part of an X or a check, not a box or rounded corner."""
    pts = o.get("pts") or [(o["x0"], o["top"]), (o["x1"], o["bottom"])]
    w, h = o["x1"] - o["x0"], o["bottom"] - o["top"]
    return any(abs(b[0] - a[0]) >= 0.5 * w and abs(b[1] - a[1]) >= 0.5 * h for a, b in zip(pts, pts[1:]))


def _marked(marks: list[Mark], x0: float, x1: float, mid: float, tol: float = 5.0) -> bool:
    return any(x0 <= x <= x1 and abs(y - mid) <= tol for x, y in marks)


def _text(line: Page) -> str:
    return " ".join(w.text for w in line).lower().replace("\u2019", "'")


def _find(words: Page, phrase: str) -> Word | None:
    """The first word of ``phrase`` where it is printed on one line, else None."""
    want = phrase.split()
    for line in group_lines(words):
        tokens = [w.text.lower().replace("\u2019", "'") for w in line]
        for i in range(len(tokens) - len(want) + 1):
            if all(t.startswith(p) for t, p in zip(tokens[i:], want)):
                return line[i]
    return None


def _mid(w: Word) -> float:
    return (w.top + w.bottom) / 2


# ---------------------------------------------------------------------------
# filing status
# ---------------------------------------------------------------------------
STATUS_LABELS = {
    "single": "single",
    "mfj": "married filing jointly",
    "mfs": "married filing separately",
    "hoh": "head of household",
    "qss": "qualifying surviving spouse",
}
STATUS_NAMES = {"single": "Single", "mfj": "Married filing jointly", "mfs": "Married filing separately",
                "hoh": "Head of household", "qss": "Qualifying surviving spouse"}


def filing_status(words: Page, marks: list[Mark]) -> str | None:
    """The one marked filing status box on page 1, or None."""
    got = set()
    for key, phrase in STATUS_LABELS.items():
        want = phrase.split()
        for line in group_lines(words):
            tokens = [w.text.lower() for w in line]
            for i in range(len(tokens) - len(want) + 1):
                if tokens[i:i + len(want)] == want and _marked(marks, line[i].x0 - 17, line[i].x0 - 1, _mid(line[i])):
                    got.add(key)
    return got.pop() if len(got) == 1 else None


def transcript_filing_status(pages: list[Page]) -> str | None:
    names = {"single": "single", "married filing joint": "mfj", "married filing separate": "mfs",
             "head of household": "hoh", "qualifying widow": "qss", "qualifying surviving spouse": "qss"}
    got = set()
    for words in pages:
        for line in group_lines(words):
            m = re.match(r"filing status\s*:\s*(.+)$", _text(line).strip())
            if m:
                got |= {v for k, v in names.items() if m.group(1).startswith(k)}
    return got.pop() if len(got) == 1 else None


# ---------------------------------------------------------------------------
# dependents
# ---------------------------------------------------------------------------
RELATIONSHIPS = {
    "son": "son", "daughter": "daughter", "child": "child",
    "stepson": "stepson", "stepdaughter": "stepdaughter", "stepchild": "stepchild",
    "foster child": "foster child", "fosterchild": "foster child",
    "grandson": "grandchild", "granddaughter": "grandchild", "grandchild": "grandchild",
    "brother": "brother", "sister": "sister", "half brother": "half brother", "half sister": "half sister",
    "stepbrother": "stepbrother", "stepsister": "stepsister",
    "niece": "niece", "nephew": "nephew",
    "mother": "parent", "father": "parent", "parent": "parent",
    "grandparent": "grandparent", "grandmother": "grandparent", "grandfather": "grandparent",
    "aunt": "aunt", "uncle": "uncle",
}


def dependents(words: Page, marks: list[Mark]) -> tuple[list[dict[str, Any]], bool] | None:
    """(rows, more_than_four) from page 1 of the 2025 Form 1040, or None if the table cannot be located.
    A row never holds a name or an SSN."""
    header = None
    for line in group_lines(words):
        xs = [w.x0 for w, nxt in zip(line, line[1:]) if w.text.lower() == "dependent" and nxt.text in "1234"]
        if len(xs) == 4:
            header = xs
            break
    rows = {n: _find(words, f"({n})") for n in (1, 2, 3, 4, 5, 6, 7)}
    if header is None or any(rows[n] is None for n in (1, 4, 5, 6, 7)):
        return None
    width = (header[3] - header[0]) / 3
    top = _mid(rows[1])
    out: list[dict[str, Any]] = []
    for i, hx in enumerate(header):
        left = hx - 34 * width / 108                       # just left of the first box in the column
        right = left + width

        def cell(n: int) -> list[Word]:
            row = rows[n]
            if row is None:
                return []
            return sorted((w for w in words if left <= (w.x0 + w.x1) / 2 < right and abs(_mid(w) - _mid(row)) <= 6
                           and w.top >= top - 8 and any(c.isalnum() for c in w.text)), key=lambda w: w.x0)

        rel_words = " ".join(w.text.lower().strip(".,").replace("-", " ") for w in cell(4) if len(w.text) > 1)
        if not (cell(1) or cell(2) or rel_words):
            continue

        ticked = _ticked_options(words, marks, rows, left, right)
        out.append({
            "key": f"dependent_{len(out) + 1}",
            "column": i + 1,
            "relationship": RELATIONSHIPS.get(rel_words, "other"),
            "lived_with_you_over_half_of_2025": "lived" in ticked,
            "full_time_student": "student" in ticked,
            "permanently_disabled": "disabled" in ticked,
            "child_tax_credit_2025": "ctc" in ticked,
            "credit_for_other_dependents_2025": "other" in ticked,
        })
    more = _find(words, "than four")
    more_marked = bool(more) and _marked(marks, more.x0 - 2, more.x0 + 40, _mid(more) + 4, 12)
    return out, more_marked


# option -> (table row, the words its label can start with)
OPTIONS = {"lived": (5, ("yes",)), "student": (6, ("full-time",)), "disabled": (6, ("permanently",)),
           "ctc": (7, ("child",)), "other": (7, ("credit", "other"))}


def _ticked_options(words: Page, marks: list[Mark], rows: dict[int, Word | None], left: float,
                    right: float) -> set[str]:
    """The options ticked in one dependent's column. Each tick goes to the one label just to its right, in its row."""
    tops = {n: _mid(rows[n]) for n in (5, 6, 7)}
    labels: list[tuple[str, float, float]] = []             # option, x, mid
    for option, (n, starts) in OPTIONS.items():
        end = tops.get(n + 1, tops[n] + 22)
        hits = [w for w in words if left <= w.x0 < right and tops[n] - 5 <= _mid(w) < min(end - 5, tops[n] + 17)
                and w.text.lower().startswith(starts)]
        if option == "other":                               # "Child tax credit" also has the word "credit"
            child = [x for name, x, _y in labels if name == "ctc"]
            hits = [w for w in hits if child and w.x0 > child[0] + 30]
        if hits:
            first = min(hits, key=lambda w: (w.x0, w.top))
            labels.append((option, first.x0, _mid(first)))
    got: set[str] = set()
    for x, y in marks:
        if not (left <= x < right):
            continue
        near = [(lx - x + abs(ly - y), option) for option, lx, ly in labels if 0 < lx - x <= 22 and -6 <= y - ly <= 13]
        if near:
            got.add(min(near)[1])
    return got


# ---------------------------------------------------------------------------
# Schedule C
# ---------------------------------------------------------------------------
def activity_code(words: Page) -> str | None:
    """Line B: the six digits printed under 'Enter code from instructions'."""
    label = _find(words, "enter code")
    if label is None:
        return None
    digits = sorted((w for w in words if label.x0 - 10 <= w.x0 <= label.x0 + 110
                     and 3 <= w.top - label.top <= 20 and w.text.isdigit()), key=lambda w: w.x0)
    code = "".join(w.text for w in digits)
    return code if len(code) == 6 else None


def material_participation(words: Page, marks: list[Mark]) -> bool | None:
    for line in group_lines(words):
        if "materially" not in _text(line):
            continue
        answers = {}
        for w in line:
            if w.text in ("Yes", "No"):
                answers[w.text] = _marked(marks, w.x0 - 17, w.x0 - 1, _mid(w))
        if answers.get("Yes") != answers.get("No"):
            return bool(answers.get("Yes"))
    return None


# ---------------------------------------------------------------------------
# Form 4562: Section 179 items and vehicles
# ---------------------------------------------------------------------------
_AMOUNT = re.compile(r"^\$?(\d{1,3}(,\d{3})+|\d+)(\.\d{0,2})?$")
_DATE = re.compile(r"^\d{1,2}[/-]\d{1,2}[/-](\d\d|\d{4})$")


def _amount(text: str) -> Decimal | None:
    return D(text.replace("$", "").replace(",", "").rstrip(".")) if _AMOUNT.match(text) else None


def _between(words: Page, start: str, end: str) -> list[Page]:
    """The printed rows after the one containing ``start`` and before the one containing ``end``."""
    out: list[Page] = []
    inside = False
    for line in group_lines(words):
        text = _text(line)
        if inside and end in text:
            return out
        if inside:
            out.append(line)
        inside = inside or start in text
    return []


def section_179_items(words: Page) -> list[dict[str, Decimal]]:
    """Line 6: cost and elected cost of each item. The description column is never used."""
    cost_head = _find(words, "(b) cost")
    elected_head = _find(words, "(c) elected")
    if cost_head is None or elected_head is None:
        return []
    out = []
    for line in _between(words, "(c) elected", "listed property"):
        cost = [v for w in line if cost_head.x0 - 20 <= w.x0 < elected_head.x0 - 10 and (v := _amount(w.text)) is not None]
        elected = [v for w in line if w.x0 >= elected_head.x0 - 10 and (v := _amount(w.text)) is not None]
        if len(cost) == 1 and len(elected) == 1 and cost[0] > 40 and elected[0] <= cost[0]:
            out.append({"cost": cost[0], "section_179_2025": elected[0]})
    return out


def vehicles(words: Page) -> list[dict[str, Any]]:
    """Part V: for each listed property row, date placed in service and business percentage; then the miles in
    Section B, matched by position. The type of property (first column) is never used."""
    out: list[dict[str, Any]] = []
    for line in _between(words, "special depreciation allowance for qualified listed", "add amounts in column (h)"):
        dates = [w for w in line if _DATE.match(w.text)]
        if len(dates) != 1:
            continue
        rest = " ".join(w.text for w in line if w.x0 > dates[0].x1)
        pct = re.match(r"\s*(\d{1,3}(?:\.\d+)?)\s*%?(?=\s|$)", rest)
        row: dict[str, Any] = {"placed_in_service": dates[0].text}
        if pct and D(pct.group(1)) <= 100:
            row["business_use_pct"] = D(pct.group(1))
        out.append(row)
    for key, start, end in (("business_miles_2025", "total business/investment miles", "total commuting miles"),
                            ("commuting_miles_2025", "total commuting miles", "total other personal")):
        found: list[Word] = []
        inside = False
        for line in group_lines(words):
            text = _text(line)
            if end in text:
                break
            inside = inside or start in text
            if inside:
                found += [w for prev, w in zip([None, *line], line) if w.x0 > 225 and _amount(w.text) is not None
                          and not (prev and prev.text.lower() == "vehicle")]     # the column headings
        values = [_amount(w.text) for w in sorted(found, key=lambda w: w.x0)]
        if len(values) == len(out):                        # otherwise a column is blank and order says nothing
            for row, v in zip(out, values):
                row[key] = v
    return out


# ---------------------------------------------------------------------------
# state returns
# ---------------------------------------------------------------------------
STATE_NAMES = {
    "alabama": "AL", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO", "connecticut": "CT",
    "delaware": "DE", "district of columbia": "DC", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "new hampshire": "NH",
    "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND",
    "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "west virginia": "WV", "wisconsin": "WI",
}
_STATE_RE = re.compile(r"\b(" + "|".join(sorted(STATE_NAMES, key=len, reverse=True)) + r")\b")
_FEDERAL_RE = re.compile(r"department of the treasury|u\.?s\.? individual income tax|\(form 1040\)|"
                         r"form 1040(-sr)? ?\(20\d\d\)|wage and tax statement")


def _top(words: Page) -> str:
    return " ".join(_text(line) for line in group_lines(words)[:8])


def state_pages(pages: list[Page]) -> dict[int, str]:
    """page index -> state code. A title page names the state; the pages after it belong to the same return until a
    federal page or another state's title page."""
    out: dict[int, str] = {}
    current: str | None = None
    for i, words in enumerate(pages):
        top = _top(words)
        if not top or _FEDERAL_RE.search(top):
            current = None
            continue
        names = {STATE_NAMES[n] for n in _STATE_RE.findall(top)}
        if len(names) == 1 and re.search(r"income tax|resident.{0,30}return", top):
            current = names.pop()
        if current:
            out[i] = current
    return out


_APPLIED_AMOUNT = re.compile(r"^\$?(\d{1,3}(,\d{3})+(\.\d{0,2})?|\d+\.\d\d|\d{3,}\.)$")


def state_applied(words_list: list[Page]) -> Decimal | None:
    """The overpayment one state return credits to 2026 estimated tax, or None if not clearly printed."""
    got: set[Decimal] = set()
    for words in words_list:
        lines = group_lines(words)
        for i, line in enumerate(lines):
            text = _text(line)
            joined, used = text, [line]
            if "2026" not in text or "estimat" not in text:
                nxt = lines[i + 1] if i + 1 < len(lines) else []
                if not nxt or nxt[0].top - line[0].top > 16:
                    continue
                joined, used = f"{text} {_text(nxt)}", [line, nxt]
            if not ("2026" in joined and "estimat" in joined and re.search(r"appl|credit", joined)):
                continue
            if used[0] is line and len(used) == 2 and "2026" in _text(used[1]) and "estimat" in _text(used[1]):
                continue                                    # the next line matches on its own
            amounts = [w.text for ln in used for w in ln if _APPLIED_AMOUNT.match(w.text)]
            if amounts:
                got.add(D(amounts[-1].replace("$", "").replace(",", "").rstrip(".")))
    return got.pop() if len(got) == 1 else None


def state_year_is(words: Page, year: int) -> bool:
    return str(year) in _top(words)


def state_residency_form(words_list: list[Page]) -> str:
    top = _top(words_list[0])
    if re.search(r"nonresident|part[- ]year", top):
        return "nonresident_or_part_year"
    return "resident" if "resident" in top else "not_stated"
