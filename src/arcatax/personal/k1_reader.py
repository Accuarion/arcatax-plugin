"""Read a Schedule K-1 (Form 1120-S or 1065) received as a PDF, by where each box sits on the IRS form.

Only words inside a Part III box are looked at, so names, addresses and ID numbers (all in Parts I and II) are never
read. The page must carry the IRS layout: printed labels are checked against their places first, and a K-1 drawn
differently is refused. A box holding anything other than an amount or a code is never guessed. Amounts ArcaTax cannot
use are listed back to the user instead of being dropped.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

D = Decimal
MAX_PAGES = 40
TOLERANCE = 4.0
AMOUNT_RE = re.compile(r"^\(?-?\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{2})?\.?\)?-?$")
CODE_RE = re.compile(r"^([A-Z]{1,2})\*?$")

# Where the printed label starts on the 2026 IRS form: (first words of the label, x, top)
ANCHORS = {
    "1120-S": (("ordinary business income", 334, 74.5), ("interest income", 334, 146.5), ("royalties", 334, 218.5),
               ("section 179 deduction", 334, 482.5)),
    "1065": (("ordinary business income", 334, 74.5), ("guaranteed payments for services", 334, 146.5),
             ("interest income", 334, 218.5), ("section 179 deduction", 334, 506.5)),
}
# box -> top of its row, for boxes holding one amount at x 331-446
SINGLE = {
    "1120-S": {"1": 82, "2": 106, "3": 130, "4": 154, "5a": 178, "5b": 202, "6": 226, "7": 250, "8a": 274,
               "8b": 298, "8c": 322, "9": 346, "11": 490},
    "1065": {"1": 82, "2": 106, "3": 130, "4a": 154, "4b": 178, "4c": 202, "5": 226, "6a": 250, "6b": 274,
             "6c": 298, "7": 322, "8": 346, "9a": 370, "9b": 394, "9c": 418, "10": 442, "12": 514},
}
# box -> (code column left, amount left, amount right, row (top, bottom) list)
_LEFT, _RIGHT = (310, 331, 446), (446, 468, 576)


def _rows(*tops: int, height: int = 14) -> list[tuple[int, int]]:
    return [(t, t + height) for t in tops]


CODED = {
    "1120-S": {
        "10": (_LEFT, _rows(370, 394, 418, 442, 466)),
        "12": (_LEFT, _rows(514, 538, 562, 586, 610, 634, 658, 682)),
        "13": (_RIGHT, _rows(82, 106, 130, 154, 178)),
        "15": (_RIGHT, _rows(226, 250, 274, 298, 322)),
        "16": (_RIGHT, _rows(346, 370, 394, 418, 442)),
        "17": (_RIGHT, _rows(466, 490, 514, 538, 562, 586, 610, 634, 658, 682)),
    },
    "1065": {
        "11": (_LEFT, [(466, 480), (480, 504)]),
        "13": (_LEFT, [(538, 552), (552, 576), (576, 600)]),
        "14": (_RIGHT, [(82, 96), (96, 120)]),
        "15": (_RIGHT, [(130, 144), (144, 168)]),
        "17": (_RIGHT, [(202, 216), (216, 240), (240, 264)]),
        "18": (_RIGHT, [(288, 300), (300, 324), (324, 348)]),
        "19": (_RIGHT, [(358, 372), (372, 396)]),
        "20": (_RIGHT, [(406, 432), (432, 456), (456, 480), (480, 504)]),
        "21": (_RIGHT, [(514, 528)]),
    },
}
FIELDS = {
    "1120-S": {"1": "box1_ordinary_business_income", "2": "box2_net_rental_real_estate",
               "3": "box3_other_net_rental", "4": "box4_interest", "5a": "box5a_ordinary_dividends",
               "5b": "box5b_qualified_dividends", "6": "box6_royalties", "7": "box7_net_short_term_gain",
               "8a": "box8a_net_long_term_gain", "11": "box11_section_179", "16C": "box16c_nondeductible",
               "16D": "box16d_distributions"},
    "1065": {"1": "box1_ordinary_business_income", "2": "box2_net_rental_real_estate", "3": "box3_other_net_rental",
             "4a": "box4a_guaranteed_services", "4b": "box4b_guaranteed_capital", "5": "box5_interest",
             "6a": "box6a_ordinary_dividends", "6b": "box6b_qualified_dividends", "7": "box7_royalties",
             "8": "box8_net_short_term_gain", "9a": "box9a_net_long_term_gain", "12": "box12_section_179",
             "13A": "box13a_cash_contributions", "14A": "box14a_self_employment", "18C": "box18c_nondeductible",
             "19A": "box19a_distributions"},
}
NEVER_NEGATIVE = {"4", "5", "5a", "5b", "6a", "6b", "4a", "4b", "6", "11", "12", "13A", "16C", "16D", "18C", "19A"}
QBI_CODE = {"1120-S": "17V", "1065": "20Z"}
# Entries that are information only and change nothing ArcaTax works out
IGNORED = {"1120-S": set(), "1065": {"4c", "14C"}}


class K1Error(ValueError):
    """Fixed messages and box numbers only."""


def _amount(text: str) -> Decimal | None:
    t = text.replace(" ", "")
    if not AMOUNT_RE.match(t):
        return None
    negative = t.startswith("(") or "-" in t
    value = D(re.sub(r"[^\d.]", "", t).rstrip("."))
    return -value if negative else value


def _lines(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    lines: list[list[dict[str, Any]]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def locate(words: list[dict[str, Any]]) -> tuple[str, float, float] | None:
    """(form, dx, dy) if this page has the IRS Part III layout of a K-1."""
    lines = _lines(words)
    for form, anchors in ANCHORS.items():
        offsets = []
        for label, x, top in anchors:
            want = label.split()
            for line in lines:
                text = [w["text"].lower() for w in line]
                hit = next((i for i in range(len(text) - len(want) + 1) if text[i:i + len(want)] == want), None)
                if hit is not None and abs(line[hit]["x0"] - x) < 40 and abs(line[hit]["top"] - top) < 40:
                    offsets.append((line[hit]["x0"] - x, line[hit]["top"] - top))
                    break
        if len(offsets) == len(anchors) and all(
                max(o[i] for o in offsets) - min(o[i] for o in offsets) <= TOLERANCE for i in (0, 1)):
            return form, sum(o[0] for o in offsets) / len(offsets), sum(o[1] for o in offsets) / len(offsets)
    return None


def _typed_values(path: Path, number: int) -> list[dict[str, Any]]:
    """Values typed into a fillable form (they are not part of the page's text)."""
    from pypdf import PdfReader

    page = PdfReader(str(path)).pages[number]
    height = float(page.mediabox.height)
    out = []
    for ref in page.get("/Annots") or []:
        a = ref.get_object()
        value = a.get("/V")
        if a.get("/FT") == "/Tx" or (a.get("/Parent") is not None and value is None):
            if value is None and a.get("/Parent") is not None:
                value = a["/Parent"].get_object().get("/V")
            if value and str(value).strip():
                x0, y0, x1, y1 = (float(v) for v in a["/Rect"])
                out.append({"text": str(value).strip(), "x0": x0, "x1": x1, "top": height - y1,
                            "bottom": height - y0})
    return out


def _inside(words: list[dict[str, Any]], left: float, top: float, right: float, bottom: float) -> str:
    hits = [w for w in words
            if left <= (w["x0"] + w["x1"]) / 2 < right and top - 1 <= (w["top"] + w["bottom"]) / 2 < bottom - 0.5]
    return " ".join(w["text"] for w in sorted(hits, key=lambda w: (w["top"], w["x0"])))


def _page_values(words: list[dict[str, Any]], form: str, dx: float, dy: float) -> dict[str, Any]:
    amounts: dict[str, Decimal] = {}
    other: list[str] = []                # boxes holding something ArcaTax cannot use
    qbi = False
    problems: list[str] = []
    for box, top in SINGLE[form].items():
        text = _inside(words, 331 + dx, top + dy, 446 + dx, top + 14 + dy)
        if not text:
            continue
        value = _amount(text)
        if value is None:
            problems.append(f"box {box} does not hold a plain amount")
        elif value:
            amounts[box] = value
    for box, ((code_left, left, right), rows) in CODED[form].items():
        for top, bottom in rows:
            code_text = _inside(words, code_left + dx, top + dy, left + dx, bottom + dy)
            text = _inside(words, left + dx, top + dy, right + dx, bottom + dy)
            if not code_text and not text:
                continue
            m = CODE_RE.match(code_text.replace(" ", ""))
            if not m:
                problems.append(f"box {box} has an entry whose code could not be read")
                continue
            key = f"{box}{m[1]}"
            if key == QBI_CODE[form]:
                qbi = True
                continue
            if key in IGNORED[form]:
                continue
            value = _amount(text)
            if value is None:
                other.append(f"box {box} code {m[1]}: see the statement attached to the K-1")
                if key in FIELDS[form]:
                    problems.append(f"box {box} code {m[1]} does not hold a plain amount")
            elif value:
                amounts[key] = amounts.get(key, D(0)) + value
    if form == "1065" and "4c" in amounts:
        if amounts["4c"] != amounts.get("4a", D(0)) + amounts.get("4b", D(0)):
            problems.append("box 4c is not box 4a plus box 4b")
        del amounts["4c"]
    for key in list(amounts):
        if key not in FIELDS[form]:
            other.append(f"box {key}: {amounts.pop(key):,} is not used by ArcaTax")
        elif key in NEVER_NEGATIVE and amounts[key] < 0:
            amounts[key] = -amounts[key]            # deductions and distributions are often printed in parentheses
    return {"amounts": {FIELDS[form][k]: v for k, v in amounts.items()}, "cannot_be_imported": sorted(set(other)),
            "has_qbi_statement": qbi, "problems": problems}


def read(path: Path) -> dict[str, Any] | None:
    """None if the file holds no K-1 in the IRS layout. Raises K1Error when it does but cannot be trusted."""
    import pdfplumber

    found: list[tuple[str, dict[str, Any]]] = []
    years: set[int] = set()
    with pdfplumber.open(str(path)) as pdf:
        for number, page in enumerate(pdf.pages[:MAX_PAGES]):
            words = page.extract_words(x_tolerance=1.5, y_tolerance=2)
            where = locate(words)
            if where is None:
                continue
            form, dx, dy = where
            footer = " ".join(w["text"] for line in _lines(words) if line[0]["top"] > 740 for w in line)
            years |= {int(y) for y in re.findall(r"Schedule K-1 \(Form (?:1120-S|1065)\) (20\d\d)", footer)}
            found.append((form, _page_values(words + _typed_values(path, number), form, dx, dy)))
    if not found:
        return None
    form, values = found[0]
    if any(f != form or v != values for f, v in found[1:]):
        raise K1Error("This file holds more than one different K-1. Save your own K-1 as a separate file.")
    if values["problems"]:
        raise K1Error("Nothing was imported: " + "; ".join(sorted(set(values["problems"]))) + ".")
    if not values["amounts"]:
        raise K1Error("I found a K-1 but no amounts in its boxes.")
    return {"form": form, "year": years.pop() if len(years) == 1 else None, **values}
