"""Local document intake: read W-2 / 1099 PDFs and images from a folder on this computer.

Privacy by construction
  * Only MONEY tokens are ever read from a document, and only when they sit under or beside a known box label.
    Names, addresses, SSNs, EINs and account numbers are never parsed, stored, or put in any result.
  * Results contain fixed box labels and numbers, plus opaque ids. File names are never returned (they often
    contain people's names).
  * Everything returned also passes through ``privacy.deep_scrub`` as a backstop.

Fail safe
  * If any required box is missing, ambiguous, disagrees between copies of the form, or fails an internal
    consistency check, NO values are returned: the result is "could_not_read, please type the values".
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from ..core.datastore import display_path
from ..core.paths import ensure_private_dir, project_root, user_data_dir
from ..core.privacy import SAFE_ERROR, deep_scrub
from . import broker_import, k1_reader

D = Decimal
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
SCAN_EXT = {".pdf", ".csv"} | IMAGE_EXT
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_FILES = 200
DENIED_PARTS = {".ssh", ".gnupg", ".aws", ".config", "library", "appdata", ".git", "node_modules"}  # lower case
PENDING_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")

COULD_NOT_READ = ("I could not read this document reliably, so I have not guessed. Please type the values from "
                  "your copy of the form and I will enter them.")


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------
@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float


Page = list[Word]

MONEY_RE = re.compile(r"^\(?-?\$?(?:\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2})\)?$")
ALPHA_RE = re.compile(r"[A-Za-z]")
BOXNUM_RE = re.compile(r"^\d{1,2}[a-z]?$", re.I)
LABEL_START_PREV_RE = re.compile(r"^(box|\d{1,2}[a-z]?\.?|[-–—:.)]+)$", re.I)


def parse_money(tok: str) -> Decimal | None:
    t = tok.strip()
    if not MONEY_RE.match(t):
        return None
    neg = t.startswith("(") or "-" in t
    v = D(re.sub(r"[^\d.]", "", t))
    if v >= D("100000000"):                    # 9+ digit "amounts" are far more likely IDs
        return None
    return -v if neg else v


def is_money(w: Word) -> bool:
    return parse_money(w.text) is not None


def group_lines(words: Page, tol: float = 3.0) -> list[Page]:
    lines: list[Page] = []
    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and abs(lines[-1][0].top - w.top) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(l, key=lambda w: w.x0) for l in lines]


@dataclass
class Anchor:
    key: str
    words: Page            # the label words
    line: Page             # the whole line it sits on
    prev: Word | None


def find_anchors(lines: list[Page], spec: dict[str, re.Pattern]) -> list[Anchor]:
    found: list[Anchor] = []
    for line in lines:
        text = ""
        spans: list[tuple[int, int]] = []
        for w in line:
            start = len(text)
            text += w.text.lower() + " "
            spans.append((start, len(text) - 1))
        for key, rx in spec.items():
            for m in rx.finditer(text):
                idx = [i for i, (s, e) in enumerate(spans) if s < m.end() and e > m.start()]
                if not idx:
                    continue
                prev = line[idx[0] - 1] if idx[0] > 0 else None
                if prev is not None and not LABEL_START_PREV_RE.match(prev.text):
                    continue           # mid-sentence mention, e.g. "(includes qualified dividends)"
                found.append(Anchor(key, [line[i] for i in idx], line, prev))
    return found


def _band_right(a: Anchor, page_right: float) -> float:
    last = a.words[-1]
    for i, w in enumerate(a.line):
        if w.x0 > last.x1 and BOXNUM_RE.match(w.text) and i + 1 < len(a.line) and ALPHA_RE.search(a.line[i + 1].text):
            return w.x0
    return page_right


def _value_right(a: Anchor, page_right: float) -> list[Decimal]:
    band = _band_right(a, page_right)
    out: list[Decimal] = []
    for w in a.line:
        if w.x0 < a.words[-1].x1 - 1 or w.x0 >= band:
            continue
        v = parse_money(w.text)          # label tails ("... and Treasury obligations") are skipped, not a stop
        if v is not None:
            out.append(v)
    return out


def _value_below(a: Anchor, lines: list[Page], page_right: float) -> list[Decimal]:
    band_l, band_r = a.words[0].x0 - 6, _band_right(a, page_right)
    bottom = max(w.bottom for w in a.words)
    for line in lines:
        if line[0].top <= bottom - 1 or line[0].top - bottom > 45:
            continue
        in_band = [w for w in line if w.x1 > band_l and w.x0 < band_r]
        if not in_band:
            continue
        if any(ALPHA_RE.search(w.text) for w in in_band):
            return []                       # next thing below is another label/text, not a value
        return [v for w in in_band if (v := parse_money(w.text)) is not None]
    return []


def _value_in_cell(a: Anchor, lines: list[Page], page_right: float) -> list[Decimal] | None:
    """IRS 1099 layout: each box prints its own "$" at the box's left edge, a line or two under the label, with the
    amount to its right. Returns the amount ([] for a blank box), or None if the label has no such cell."""
    left = a.prev.x0 if a.prev is not None and BOXNUM_RE.match(a.prev.text) else a.words[0].x0
    bottom = max(w.bottom for w in a.words)
    for line in lines:
        for d in line:
            if d.text != "$" or not (bottom - 1 < d.top <= bottom + 45 and abs(d.x0 - left) <= 8):
                continue
            row = [w for l in lines for w in l if abs(w.top - d.top) <= 5]
            # The cell ends at the next box's "$" or number; some boxes (1099-INT box 3) span both columns.
            right = min([w.x0 for w in row if w.text == "$" and w.x0 > d.x0] + [_band_right(a, page_right)])
            row = sorted((w for w in row if d.x1 <= w.x0 < right), key=lambda w: w.x0)
            return [v for w in row if (v := parse_money(w.text)) is not None]
    return None


@dataclass
class Spec:
    key: str
    rx: re.Pattern
    required: bool = False


def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


FORMS: dict[str, list[Spec]] = {
    "W-2": [
        Spec("box1_wages", _rx(r"wages,?\s*tips,?\s*other\s*comp"), True),
        Spec("box2_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld"), True),
        Spec("box3_ss_wages", _rx(r"social\s+security\s+wages"), True),
        Spec("box4_ss_withheld", _rx(r"social\s+security\s+tax\s+withheld"), True),
        Spec("box5_medicare_wages", _rx(r"medicare\s+wages(?:\s+and\s+tips)?"), True),
        Spec("box6_medicare_withheld", _rx(r"medicare\s+tax\s+withheld"), True),
        Spec("box7_ss_tips", _rx(r"social\s+security\s+tips")),
    ],
    "1099-INT": [
        Spec("box1_interest", _rx(r"interest\s+income"), True),
        Spec("box3_us_obligations_interest", _rx(r"interest\s+on\s+u\.?s\.?\s+savings\s+bonds")),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
        Spec("box6_foreign_tax_paid", _rx(r"foreign\s+tax\s+paid")),
        Spec("box8_tax_exempt_interest", _rx(r"tax-?exempt\s+interest")),
    ],
    "1099-DIV": [
        Spec("box1a_ordinary_dividends", _rx(r"total\s+ordinary\s+dividends"), True),
        Spec("box1b_qualified_dividends", _rx(r"qualified\s+dividends")),
        Spec("box2a_capital_gain_distributions", _rx(r"total\s+capital\s+gain\s+distr")),
        Spec("box2b_unrecaptured_1250_gain", _rx(r"unrecap\.?\s+sec\.?\s*1250\s+gain")),
        Spec("box2c_section_1202_gain", _rx(r"section\s+1202\s+gain")),
        Spec("box2d_collectibles_gain", _rx(r"collectibles\s*\(28%\)\s*gain")),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
        Spec("box5_section_199a_dividends", _rx(r"section\s+199a\s+dividends")),
        Spec("box7_foreign_tax_paid", _rx(r"foreign\s+tax\s+paid")),
        Spec("box12_exempt_interest_dividends", _rx(r"exempt-?interest\s+dividends")),
    ],
    "1099-NEC": [
        Spec("box1_nonemployee_compensation", _rx(r"nonemployee\s+compensation"), True),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
    ],
    "1099-R": [
        Spec("box1_gross_distribution", _rx(r"gross\s+distribution"), True),
        Spec("box2a_taxable_amount", _rx(r"taxable\s+amount(?!\s+not)"), True),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
    ],
    "SSA-1099": [
        Spec("box3_benefits_paid", _rx(r"benefits\s+paid\s+in"), True),
        Spec("box4_benefits_repaid", _rx(r"benefits\s+repaid")),
        Spec("box5_net_benefits", _rx(r"net\s+benefits"), True),
        Spec("box6_voluntary_withheld", _rx(r"voluntary\s+federal\s+income\s+tax")),
    ],
    "1099-G": [
        Spec("box1_unemployment", _rx(r"unemployment\s+compensation")),
        Spec("box2_state_refund", _rx(r"state\s+or\s+local\s+income\s+tax\s+refunds")),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
    ],
    "1099-K": [
        Spec("box1a_gross_payments", _rx(r"gross\s+amount\s+of\s+payment"), True),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
    ],
    "1099-MISC": [
        Spec("box1_rents", _rx(r"\brents\b")),
        Spec("box2_royalties", _rx(r"\broyalties\b")),
        Spec("box3_other_income", _rx(r"other\s+income")),
        Spec("box4_federal_withheld", _rx(r"federal\s+income\s+tax\s+withheld")),
        Spec("box8_substitute_payments", _rx(r"substitute\s+payments")),
    ],
    "1098": [
        Spec("box1_mortgage_interest", _rx(r"mortgage\s+interest\s+received"), True),
        Spec("box5_mortgage_insurance_premiums", _rx(r"mortgage\s+insurance\s+premiums")),
        Spec("box6_points", _rx(r"points\s+paid\s+on\s+purchase")),
    ],
    "1098-T": [
        Spec("box1_payments_received", _rx(r"payments\s+received\s+for"), True),
        Spec("box5_scholarships_or_grants", _rx(r"scholarships\s+or\s+grants")),
    ],
}

# Forms whose amounts feed an answer the user still has to give; they are shown, not saved by confirm_extraction.
REFERENCE_FORMS = {
    "1098": "Ask whether the loan is for their main or second home and within the debt limit, then pass the "
            "deductible interest in update_other_inputs itemized.home_mortgage_interest (with the rest of their "
            "itemized deductions, since that section is replaced). Mortgage insurance premiums are not computed.",
    "1098-T": "Ask who the student is, what scholarships were tax-free and the American opportunity questions, then "
              "call update_other_inputs education with box 1 less tax-free aid. Box 1 is not always what was paid "
              "for this year; confirm with the user.",
    "1095-A": "Call update_other_inputs marketplace with these periods (add poverty_table for Alaska or Hawaii and "
              "any dependents' income).",
}

BOX_LABELS = {  # fixed, human-readable; the only "text" that ever describes a value
    "box1_wages": "W-2 box 1 Wages, tips, other compensation",
    "box2_federal_withheld": "Box 2 Federal income tax withheld",
    "box3_ss_wages": "W-2 box 3 Social security wages",
    "box4_ss_withheld": "W-2 box 4 Social security tax withheld",
    "box5_medicare_wages": "W-2 box 5 Medicare wages and tips",
    "box6_medicare_withheld": "W-2 box 6 Medicare tax withheld",
    "box7_ss_tips": "W-2 box 7 Social security tips",
    "box1_interest": "1099-INT box 1 Interest income",
    "box3_us_obligations_interest": "1099-INT box 3 Interest on U.S. savings bonds and Treasury obligations",
    "box4_federal_withheld": "Box 4 Federal income tax withheld",
    "box6_foreign_tax_paid": "1099-INT box 6 Foreign tax paid",
    "box7_foreign_tax_paid": "1099-DIV box 7 Foreign tax paid",
    "box8_tax_exempt_interest": "1099-INT box 8 Tax-exempt interest",
    "box1a_ordinary_dividends": "1099-DIV box 1a Total ordinary dividends",
    "box1b_qualified_dividends": "1099-DIV box 1b Qualified dividends",
    "box2a_capital_gain_distributions": "1099-DIV box 2a Total capital gain distributions",
    "box2b_unrecaptured_1250_gain": "1099-DIV box 2b Unrecaptured section 1250 gain",
    "box2c_section_1202_gain": "1099-DIV box 2c Section 1202 gain",
    "box2d_collectibles_gain": "1099-DIV box 2d Collectibles (28%) gain",
    "box5_section_199a_dividends": "1099-DIV box 5 Section 199A dividends",
    "box12_exempt_interest_dividends": "1099-DIV box 12 Exempt-interest dividends",
    "box1_nonemployee_compensation": "1099-NEC box 1 Nonemployee compensation",
    "box1_gross_distribution": "1099-R box 1 Gross distribution",
    "box2a_taxable_amount": "1099-R box 2a Taxable amount",
    "box3_benefits_paid": "SSA-1099 box 3 Benefits paid",
    "box4_benefits_repaid": "SSA-1099 box 4 Benefits repaid",
    "box5_net_benefits": "SSA-1099 box 5 Net benefits",
    "box6_voluntary_withheld": "SSA-1099 box 6 Voluntary federal income tax withheld",
    "box1_unemployment": "1099-G box 1 Unemployment compensation",
    "box2_state_refund": "1099-G box 2 State or local income tax refunds",
    "box1a_gross_payments": "1099-K box 1a Gross amount of payments",
    "box1_rents": "1099-MISC box 1 Rents",
    "box2_royalties": "1099-MISC box 2 Royalties",
    "box3_other_income": "1099-MISC box 3 Other income",
    "box8_substitute_payments": "1099-MISC box 8 Substitute payments",
    "box1_mortgage_interest": "1098 box 1 Mortgage interest received",
    "box5_mortgage_insurance_premiums": "1098 box 5 Mortgage insurance premiums",
    "box6_points": "1098 box 6 Points paid on purchase of principal residence",
    "box1_payments_received": "1098-T box 1 Payments received",
    "box5_scholarships_or_grants": "1098-T box 5 Scholarships or grants",
}

NOT_READ = {"1099-R": ["box 7 codes, the box 2b check boxes and the IRA/SEP/SIMPLE box (ask the user)"],
            "SSA-1099": ["the note about benefits paid for an earlier year (ask the user)"],
            "W-2": ["boxes 8, 10, 12, 13 and 14 (not needed for the calculation; tell me if box 12 shows code W "
                    "or you have other unusual entries)"]}

TITLE_PATTERNS = {
    "W-2": re.compile(r"wage\s+and\s+tax\s+statement", re.I),
    "1099-INT": re.compile(r"1099-?\s*int\b", re.I),
    "1099-DIV": re.compile(r"1099-?\s*div\b", re.I),
    "1099-NEC": re.compile(r"1099-?\s*nec\b", re.I),
    "1099-R": re.compile(r"1099-?\s*r\b", re.I),
    "SSA-1099": re.compile(r"ssa-?\s*1099|social\s+security\s+benefit\s+statement", re.I),
    "1099-G": re.compile(r"1099-?\s*g\b|certain\s+government\s+payments", re.I),
    "1099-K": re.compile(r"1099-?\s*k\b(?!-)", re.I),
    "1099-MISC": re.compile(r"1099-?\s*misc\b", re.I),
    "1098": re.compile(r"mortgage\s+interest\s+statement", re.I),
    "1098-T": re.compile(r"1098-?\s*t\b|tuition\s+statement", re.I),
    "1095-A": re.compile(r"1095-?\s*a\b|health\s+insurance\s+marketplace\s+statement", re.I),
}
UNSUPPORTED_PATTERNS = {
    "1099-B": re.compile(r"1099-?\s*b\b|proceeds\s+from\s+broker", re.I),
    "K-1": re.compile(r"schedule\s+k-?1|\bk-?1\b\s*\(form\s*(?:1120|1065)", re.I),
}
# Forms a W-2's own instructions can mention: they never outrank a W-2 title.
MENTIONED_ON_W2 = {"1099-R", "SSA-1099", "1099-G", "1099-K", "1099-MISC", "1098", "1098-T", "1095-A"}


def classify(pages: list[Page]) -> tuple[str | None, list[str]]:
    text = " ".join(w.text for p in pages for w in p)
    hits = [k for k, rx in TITLE_PATTERNS.items() if rx.search(text)]
    if "W-2" in hits and set(hits) - {"W-2"} <= MENTIONED_ON_W2:
        hits = ["W-2"]
    if "SSA-1099" in hits:
        hits = ["SSA-1099"]
    if len(hits) > 1 and "W-2" in hits:
        hits.remove("W-2")                          # 1099s often say "W-2" in instructions
    unsupported = [k for k, rx in UNSUPPORTED_PATTERNS.items() if rx.search(text)]
    if len(hits) == 1 and not unsupported:
        return hits[0], []
    if len(hits) == 1 and unsupported and hits[0] in ("1099-INT", "1099-DIV") and "1099-B" in unsupported:
        return None, ["composite"]                  # brokerage composite statement
    if len(hits) > 1:
        return None, ["composite"]
    if unsupported:
        return None, unsupported
    return None, []


def detect_year(pages: list[Page]) -> int | None:
    if not pages or not pages[0]:
        return None
    top_cut = min(w.top for w in pages[0]) + 0.3 * (max(w.bottom for w in pages[0]) - min(w.top for w in pages[0]))
    years = {int(w.text) for w in pages[0] if re.fullmatch(r"20\d\d", w.text) and w.top <= top_cut}
    if not years:
        years = _two_digit_years(pages[0])
    return years.pop() if len(years) == 1 else None


def _two_digit_years(words: Page) -> set[int]:
    """Continuous-use IRS forms (Rev. January 2024) print "For calendar year" and the payer adds two digits."""
    found: set[int] = set()
    for c, y in zip(words, words[1:]):
        if c.text.lower() != "calendar" or y.text.lower() != "year":
            continue
        found |= {2000 + int(w.text) for w in words
                  if re.fullmatch(r"\d\d", w.text) and -3 <= w.top - y.top <= 20 and c.x0 - 10 <= w.x0 <= y.x1 + 30}
    return found


@dataclass
class ReadResult:
    ok: bool
    form: str | None = None
    boxes: dict[str, Decimal] = field(default_factory=dict)
    blank_or_unread: list[str] = field(default_factory=list)
    reason: str = ""
    unresolved: list[str] = field(default_factory=list)


def read_boxes(pages: list[Page], form: str) -> ReadResult:
    specs = {s.key: s for s in FORMS[form]}
    values: dict[str, list[Decimal]] = {k: [] for k in specs}
    anchored: set[str] = set()
    ambiguous: set[str] = set()
    for words in pages:
        if not words:
            continue
        lines = group_lines(words)
        page_right = max(w.x1 for w in words) + 1
        for a in find_anchors(lines, {k: s.rx for k, s in specs.items()}):
            anchored.add(a.key)
            cell = _value_in_cell(a, lines, page_right)
            if cell is None:
                right, below = _value_right(a, page_right), _value_below(a, lines, page_right)
            else:
                right, below = [], cell
            cands = {v for v in (right[0] if len(right) == 1 else None,
                                 below[0] if len(below) == 1 else None) if v is not None}
            if len(right) > 1 or len(below) > 1:
                ambiguous.add(a.key)
            elif len(cands) == 1:
                values[a.key].append(cands.pop())
            elif len(cands) > 1:
                ambiguous.add(a.key)
    boxes: dict[str, Decimal] = {}
    unresolved: list[str] = []
    blank: list[str] = []
    for key, spec in specs.items():
        got = set(values[key])
        if len(got) > 1 or (key in ambiguous and not got):
            unresolved.append(key)                       # copies disagree, or layout ambiguous
        elif len(got) == 1:
            boxes[key] = got.pop()
        elif spec.required:
            unresolved.append(key)
        elif key in anchored:
            blank.append(key)                             # label present, no readable amount: probably blank
            boxes[key] = D(0)
    if unresolved:
        return ReadResult(False, form, reason="ambiguous_or_missing_boxes", unresolved=sorted(unresolved))
    reason = consistency_problem(form, boxes)
    if reason:
        return ReadResult(False, form, reason="inconsistent_values", unresolved=[reason])
    return ReadResult(True, form, boxes, blank_or_unread=blank)


def consistency_problem(form: str, b: dict[str, Decimal], ss_wage_base: Decimal = D("184500")) -> str | None:
    """Return a FIXED description of a failed check (never text from the document), or None if all pass."""
    tol = D("1.00")
    if form == "W-2":
        if b["box3_ss_wages"] > ss_wage_base + tol:
            return "box 3 exceeds the Social Security wage base"
        if abs(b["box4_ss_withheld"] - b["box3_ss_wages"] * D("0.062")) > tol:
            return "box 4 is not 6.2% of box 3"
        expected6 = b["box5_medicare_wages"] * D("0.0145") + max(D(0), b["box5_medicare_wages"] - 200000) * D("0.009")
        if abs(b["box6_medicare_withheld"] - expected6) > tol:
            return "box 6 is not 1.45% of box 5 (plus 0.9% over $200,000)"
        if b["box1_wages"] < 0 or b["box2_federal_withheld"] < 0:
            return "negative wages or withholding"
    if form == "1099-DIV" and b.get("box1b_qualified_dividends", D(0)) > b["box1a_ordinary_dividends"] + tol:
        return "qualified dividends exceed ordinary dividends"
    return None


# ---------------------------------------------------------------------------
# loading pages (text layer first, OCR only as a fallback)
# ---------------------------------------------------------------------------
def _without_overprinted_spaces(page: Any) -> Any:
    """A form's blank "(   )" keeps its spaces under an amount typed into it, which splits "14,000" into single
    digits; its dot leaders do the same and leave "-1.2,00.0". Drop the spaces that sit under another character,
    and the dots that sit under part of a number."""
    ink: dict[int, list[tuple[float, float]]] = {}
    figures: dict[int, list[tuple[float, float]]] = {}
    for c in page.chars:
        if c["text"].strip():
            ink.setdefault(round(c["top"] / 4), []).append((c["x0"], c["x1"]))
            if c["text"].isdigit() or c["text"] in ",-()":
                figures.setdefault(round(c["top"] / 4), []).append((c["x0"], c["x1"]))

    def keep(o: dict[str, Any]) -> bool:
        if o.get("object_type") != "char" or (o["text"].strip() and o["text"] != "."):
            return True
        under = figures if o["text"] == "." else ink
        mid, row = (o["x0"] + o["x1"]) / 2, round(o["top"] / 4)
        return not any(a < mid < b for r in (row - 1, row, row + 1) for a, b in under.get(r, ()))

    return page.filter(keep)


def pdf_pages(path: Path, limit: int = 12) -> list[Page]:
    import pdfplumber

    pages: list[Page] = []
    with pdfplumber.open(str(path)) as pdf:
        for p in pdf.pages[:limit]:
            pages.append([Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"])
                          for w in _without_overprinted_spaces(p).extract_words(x_tolerance=2, y_tolerance=2)])
    return pages


def ocr_pages(path: Path, limit: int = 6) -> list[Page] | None:  # pragma: no cover - needs the optional OCR extra
    """Optional local OCR (``pip install arcatax[ocr]``). Returns None when no OCR engine is installed."""
    try:
        from PIL import Image
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        return None
    import numpy as np

    engine = RapidOCR()
    images = []
    if path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        images = [pdf[i].render(scale=2.5).to_pil() for i in range(min(len(pdf), limit))]
    else:
        images = [Image.open(path).convert("RGB")]
    pages: list[Page] = []
    for img in images:
        result, _ = engine(np.array(img))
        words: Page = []
        for box, text, score in result or []:
            if float(score) < 0.80:
                continue                                    # low-confidence text is dropped, not guessed
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            x0, x1, top, bottom = min(xs), max(xs), min(ys), max(ys)
            toks = text.split()
            total = sum(len(t) for t in toks) or 1
            cur = x0
            for t in toks:
                w = (x1 - x0) * len(t) / total
                words.append(Word(t, cur, cur + w, top, bottom))
                cur += w
        pages.append(words)
    return pages


OCR_ENGINE: Callable[..., list[Page] | None] = ocr_pages   # tests inject a fake


def load_pages(path: Path) -> tuple[list[Page] | None, bool]:
    """Return (pages, used_ocr). pages is None when the file is image-only and no OCR engine is available."""
    if path.suffix.lower() == ".pdf":
        pages = pdf_pages(path)
        if sum(len(p) for p in pages) >= 8:
            return pages, False
    return OCR_ENGINE(path), True


# ---------------------------------------------------------------------------
# folder, index, pending store
# ---------------------------------------------------------------------------
def _config_path() -> Path:
    return user_data_dir() / "intake_config.json"


def _index_path() -> Path:
    return user_data_dir() / "intake_index.json"


def _pending_dir() -> Path:
    return user_data_dir() / "pending"


def _read_json(p: Path, default: Any) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, obj: Any) -> None:
    ensure_private_dir(p.parent)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(p)


def default_intake_folder() -> Path:
    return project_root() / "tax_docs"


def intake_folder() -> Path:
    cfg = _read_json(_config_path(), {})
    return Path(cfg["folder"]) if cfg.get("folder") else default_intake_folder()


def set_folder(path_str: str) -> dict[str, Any]:
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        p = Path.home() / p
    p = p.resolve()
    home = Path.home().resolve()
    if p == home or home not in p.parents:
        return _fail("folder_not_allowed", "Choose a folder inside your home folder (not the home folder itself).")
    # macOS and Windows ignore case in file names, so "library" opens the same folder as "Library".
    if any(part.lower() in DENIED_PARTS for part in p.relative_to(home).parts):
        return _fail("folder_not_allowed", "That location is not allowed for tax documents.")
    if not p.is_dir():
        return _fail("folder_missing", "That folder does not exist. Create it, put your tax documents in it, then try again.")
    _write_json(_config_path(), {"folder": str(p)})
    return {"ok": True, "intake_folder": display_path(p)}


def _fail(reason: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "status": "could_not_read" if reason.startswith("doc_") else "error",
            "reason_code": reason, "message": message, **extra}


def _file_id(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    # Letters only: a hex id with 8+ digits in a row would look like an identifier to the privacy scrubber.
    return "d" + h.hexdigest()[:10].translate(str.maketrans("0123456789", "ghijklmnop"))


def _list_files(folder: Path) -> list[Path]:
    out: list[Path] = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.rglob("*")):
        try:
            rel_depth = len(p.relative_to(folder).parts)
            if rel_depth > 2 or p.is_symlink() or not p.is_file():
                continue
            if p.suffix.lower() in SCAN_EXT and p.stat().st_size <= MAX_FILE_BYTES:
                out.append(p)
        except OSError:
            continue
        if len(out) >= MAX_FILES:
            break
    return out


def scan() -> dict[str, Any]:
    from . import prior_year                      # here, not at the top: prior_year builds on this module

    folder = intake_folder()
    files = _list_files(folder)
    index = _read_json(_index_path(), {"files": {}, "saved": {}})
    index["files"] = {}
    items = []
    for p in files:
        did = _file_id(p)
        index["files"][did] = str(p)
        status = "saved" if did in index.get("saved", {}) else (
            "pending_confirmation" if (_pending_dir() / f"{did}.json").exists() else "new")
        kind, pages_n, has_text = "unknown", None, None
        try:
            if p.suffix.lower() == ".csv":
                kind, has_text = ("brokerage_csv" if broker_import.looks_like_broker_csv(p) else "unknown"), True
            elif p.suffix.lower() == ".pdf":
                all_pages = pdf_pages(p, prior_year.SCAN_PAGES)
                pages = all_pages[:12]
                pages_n, has_text = len(all_pages), sum(len(x) for x in pages) >= 8
                if has_text:
                    # A full return mentions 1099s and K-1s, so it has to be recognized first.
                    k, flags = ((prior_year.KIND, []) if prior_year.looks_like_prior_year_document(all_pages)
                                else classify(pages))
                    if k is None and _k1_kind(p):
                        k = _k1_kind(p)
                    kind = k or ("consolidated_1099" if flags == ["composite"] else
                                 "unsupported_yet" if flags else "unknown")
                else:
                    kind = "scanned_image (needs OCR)"
            else:
                kind, has_text = "image (needs OCR)", False
        except Exception:
            kind = "unreadable"
        items.append({"doc_id": did, "kind_guess": kind, "pages": pages_n, "has_text_layer": has_text,
                      "status": status})
    _write_json(_index_path(), index)
    if folder == default_intake_folder():
        ensure_private_dir(folder)
    return {"ok": True, "intake_folder": display_path(folder), "count": len(items), "documents": items,
            "note": "File names are intentionally not shown. Use doc_id with extract_document."}


def extract(doc_id: str, tax_year: int) -> dict[str, Any]:
    index = _read_json(_index_path(), {"files": {}, "saved": {}})
    path_str = index.get("files", {}).get(doc_id)
    if not path_str or not Path(path_str).is_file():
        return _fail("unknown_doc", "I do not know that document. Run scan_intake_folder again.")
    path = Path(path_str)
    if path.suffix.lower() == ".csv":
        return _extract_csv(doc_id, path, tax_year)
    pages, used_ocr = load_pages(path)
    if pages is None:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_needs_ocr", "needs_ocr": True,
                "message": COULD_NOT_READ + " (This looks like a scan or photo; reading it needs the optional "
                           "local OCR add-on, which is not installed.)"}
    from . import prior_year

    if prior_year.looks_like_prior_year_document(pages):
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_is_tax_return",
                "message": "This is a tax return or IRS transcript. Read it with read_prior_year_return."}
    if path.suffix.lower() == ".pdf" and not used_ocr:
        if (k1 := _extract_k1(doc_id, path, tax_year)) is not None:
            return k1
    form, flags = classify(pages)
    if form is None and flags == ["composite"]:
        return _extract_composite(doc_id, pages, tax_year, used_ocr)
    if form is None:
        why = "doc_composite_or_unsupported" if flags else "doc_unknown_form"
        return {"ok": False, "status": "could_not_read", "reason_code": why,
                "message": COULD_NOT_READ + (" (A K-1 is read only when it follows the IRS form layout. For sales, use the "
                                             "broker's CSV export.)" if flags else "")}
    year = detect_year(pages)
    if year is not None and year != tax_year:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_wrong_tax_year",
                "message": f"This looks like a form for a different tax year than {tax_year}. {COULD_NOT_READ}"}
    if form == "1095-A":
        return _extract_1095a(pages, year, used_ocr)
    res = read_boxes(pages, form)
    if not res.ok:
        return {"ok": False, "status": "could_not_read", "reason_code": f"doc_{res.reason}",
                "form": form, "unresolved": res.unresolved, "message": COULD_NOT_READ}
    shown = [{"key": k, "label": BOX_LABELS[k], "amount": float(v)} for k, v in res.boxes.items()]
    if form in REFERENCE_FORMS:
        return {"ok": True, "status": "read_for_reference", "doc_id": doc_id, "form": form, "boxes": shown,
                "blank_or_unread_boxes": [BOX_LABELS[k] for k in res.blank_or_unread], "read_with_ocr": used_ocr,
                "next_step": "Nothing was saved. Ask the user to check each amount. " + REFERENCE_FORMS[form]}
    _write_json(_pending_dir() / f"{doc_id}.json",
                {"form": form, "boxes": {k: str(v) for k, v in res.boxes.items()}, "used_ocr": used_ocr})
    return {
        "ok": True, "status": "read_needs_confirmation", "doc_id": doc_id, "form": form,
        "tax_year_detected": year,
        "boxes": shown,
        "blank_or_unread_boxes": [BOX_LABELS[k] for k in res.blank_or_unread],
        "not_read": NOT_READ.get(form, []), "read_with_ocr": used_ocr,
        "answers_needed": ANSWERS_NEEDED.get(form, []),
        "next_step": "Show these amounts to the user and ask them to check each against their copy. After "
                     "they say they are correct (or give corrections), call confirm_extraction with "
                     "confirmed_by_user=true. Nothing is in the return until then.",
    }


ANSWERS_NEEDED = {
    "1099-R": ["box7_codes", "box7_ira_sep_simple"],
    "SSA-1099": ["includes_prior_year_lump_sum"],
    "1099-K": ["received_for"],
}
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")


def read_1095a(pages: list[Page]) -> tuple[list[dict[str, Any]], str]:
    """Part III of Form 1095-A: (periods of equal months, problem). Every month row must have three amounts or none,
    and the rows must add up to the annual totals line."""
    rows: dict[int, tuple[Decimal, ...]] = {}
    annual: tuple[Decimal, ...] | None = None
    for words in pages:
        for line in group_lines(words):
            text = [w.text.lower().strip(".") for w in line]
            values = tuple(v for w in line if (v := parse_money(w.text)) is not None)
            head = text[:3]
            month = next((i + 1 for i, m in enumerate(MONTHS) if m in head), None)
            is_total = "annual" in head
            if (month is None and not is_total) or not values:
                continue
            if len(values) != 3:
                return [], "a month row does not have all three amounts"
            if is_total:
                annual = values
            elif rows.setdefault(month, values) != values:
                return [], "two rows for one month disagree"
    if not rows or annual is None:
        return [], "I could not find the monthly rows and the annual totals"
    if any(abs(sum(r[i] for r in rows.values()) - annual[i]) > D("1.00") for i in range(3)):
        return [], "the months do not add up to the annual totals"
    periods: dict[tuple[Decimal, ...], list[int]] = {}
    for month, values in sorted(rows.items()):
        if any(values):
            periods.setdefault(values, []).append(month)
    return [{"months": months, "premium": float(v[0]), "benchmark_premium": float(v[1]),
             "advance_payment": float(v[2])} for v, months in periods.items()], ""


def _extract_1095a(pages: list[Page], year: int | None, used_ocr: bool) -> dict[str, Any]:
    periods, problem = read_1095a(pages)
    if problem:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_inconsistent_values", "form": "1095-A",
                "unresolved": [problem], "message": COULD_NOT_READ}
    return {"ok": True, "status": "read_for_reference", "form": "1095-A", "tax_year_detected": year,
            "periods": periods, "read_with_ocr": used_ocr,
            "next_step": "Nothing was saved. Ask the user to check the months and amounts. " + REFERENCE_FORMS["1095-A"]}


K1_ANSWERS = {"1120-S": ["material_participation"], "1065": ["material_participation", "limited_partner"]}


def _k1_kind(path: Path) -> str | None:
    try:
        data = k1_reader.read(path)
    except k1_reader.K1Error:
        return "K-1"
    return f"K-1 ({data['form']})" if data else None


def _extract_k1(doc_id: str, path: Path, tax_year: int) -> dict[str, Any] | None:
    try:
        data = k1_reader.read(path)
    except k1_reader.K1Error as exc:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_k1", "message": str(exc)}
    if data is None:
        return None
    if data["year"] is not None and data["year"] != tax_year:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_wrong_tax_year",
                "message": f"This looks like a form for a different tax year than {tax_year}. {COULD_NOT_READ}"}
    form = data["form"]
    boxes = {k: str(v) for k, v in data["amounts"].items()}
    _write_json(_pending_dir() / f"{doc_id}.json",
                {"form": f"K-1 {form}", "boxes": boxes, "cannot_be_imported": data["cannot_be_imported"]})
    basis = ("stock_basis_start_of_year" if form == "1120-S" else
             "basis_start_of_year, the liabilities_beginning / liabilities_end / nonrecourse_end from item K1, "
             "cash_contributed, and rental_active_participation if there is a rental")
    qbi = (f"Box {k1_reader.QBI_CODE[form][:2]} has a Section 199A statement: ask for w2_wages, ubia, is_sstb and, if "
           "it differs from box 1, qbi_override from that statement. " if data["has_qbi_statement"] else "")
    return {
        "ok": True, "status": "read_needs_confirmation", "doc_id": doc_id, "form": f"Schedule K-1 ({form})",
        "tax_year_detected": data["year"],
        "boxes": [{"key": k, "label": k.replace("_", " "), "amount": float(D(v))} for k, v in boxes.items()],
        "cannot_be_imported": data["cannot_be_imported"], "answers_needed": K1_ANSWERS[form],
        "next_step": "Show every amount and everything under cannot_be_imported, and ask the user to check them "
                     f"against the K-1. {qbi}Also ask (optional, never guess) for {basis}; pass any of these in "
                     "answers. Then call confirm_extraction with confirmed_by_user=true.",
    }


def _extract_csv(doc_id: str, path: Path, tax_year: int) -> dict[str, Any]:
    try:
        data = broker_import.read_sales(path, tax_year)
    except broker_import.BrokerFileError as exc:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_broker_file", "message": str(exc)}
    _write_json(_pending_dir() / f"{doc_id}.json", {"form": "broker_csv", **data})
    return {
        "ok": True, "status": "read_needs_confirmation", "doc_id": doc_id, "form": "brokerage sales (CSV)",
        "sales": len(data["rows"]), "totals": broker_import.totals(data["rows"]),
        "sales_dated_in_other_years_left_out": data["other_year_rows"],
        "answers_needed": broker_import.questions(data["rows"], data["crypto"]),
        "next_step": "Show the totals and ask the user to check them against the broker's 1099-B or tax report. Ask "
                     "for every item in answers_needed (never guess): reported_to_you = did a Form 1099-B or 1099-DA "
                     "cover these sales; basis_reported = did it report cost basis to the IRS; digital_asset = are "
                     "these crypto or other digital assets. Then call confirm_extraction with confirmed_by_user=true "
                     "and answers.",
    }


SECTION_TITLES = {"1099-INT": re.compile(r"1099-?\s*int\b", re.I), "1099-DIV": re.compile(r"1099-?\s*div\b", re.I),
                  "1099-B": re.compile(r"1099-?\s*b\b|proceeds\s+from\s+broker", re.I),
                  "other": re.compile(r"1099-?\s*(misc|oid|nec)\b", re.I)}


def split_sections(pages: list[Page]) -> dict[str, list[Page]]:
    """Cut a consolidated statement at its section headings. A line naming exactly one form starts that section, which
    runs to the next heading (across pages)."""
    sections: dict[str, list[Page]] = {}
    current: str | None = None
    for words in pages:
        chunk: dict[str, Page] = {}
        for line in group_lines(words):
            text = " ".join(w.text for w in line)
            named = [k for k, rx in SECTION_TITLES.items() if rx.search(text)]
            if len(named) == 1 and not any(parse_money(w.text) is not None for w in line):
                current = named[0]
            elif len(named) > 1:
                current = None                               # a cover page listing the forms inside
            if current:
                chunk.setdefault(current, []).extend(line)
        for key, value in chunk.items():
            sections.setdefault(key, []).append(value)
    return sections


def _extract_composite(doc_id: str, pages: list[Page], tax_year: int, used_ocr: bool) -> dict[str, Any]:
    year = detect_year(pages)
    if year is not None and year != tax_year:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_wrong_tax_year",
                "message": f"This looks like a form for a different tax year than {tax_year}. {COULD_NOT_READ}"}
    sections = split_sections(pages)
    parts: dict[str, dict[str, str]] = {}
    not_read: list[str] = []
    for form in ("1099-INT", "1099-DIV"):
        if form in sections:
            res = read_boxes(sections[form], form)
            if res.ok:
                if any(res.boxes.values()):
                    parts[form] = {k: str(v) for k, v in res.boxes.items()}
            else:
                not_read.append(f"{form} section: could not be read reliably; type those boxes")
    sales: list[dict[str, Any]] = []
    if "1099-B" in sections:
        lines = [" ".join(w.text for w in line) for page in sections["1099-B"] for line in group_lines(page)]
        sales, problem = broker_import.read_summary(lines)
        if problem:
            not_read.append(f"1099-B sales NOT imported: {problem}. Import the broker's CSV export of the sales instead")
    if "other" in sections:
        not_read.append("1099-MISC / 1099-OID / 1099-NEC sections are not read; check them and type any amounts")
    if not parts and not sales:
        return {"ok": False, "status": "could_not_read", "reason_code": "doc_composite_or_unsupported",
                "message": COULD_NOT_READ, "not_read": not_read}
    stored_sales = [{k: str(v) if isinstance(v, Decimal) else v for k, v in row.items()} for row in sales]
    _write_json(_pending_dir() / f"{doc_id}.json",
                {"form": "composite", "parts": parts, "sales": stored_sales, "used_ocr": used_ocr})
    return {
        "ok": True, "status": "read_needs_confirmation", "doc_id": doc_id, "form": "consolidated 1099",
        "tax_year_detected": year,
        "boxes": [{"key": f"{form}:{k}", "label": BOX_LABELS[k], "amount": float(D(v))}
                  for form, boxes in parts.items() for k, v in boxes.items()],
        "sales_totals": [{"term": r["term"], "proceeds": float(r["proceeds"]), "cost_basis": float(r["cost_basis"]),
                          "basis_reported": True} for r in sales],
        "not_read": not_read, "read_with_ocr": used_ocr,
        "next_step": "Show the amounts and everything under not_read, and ask the user to check them against the "
                     "statement. After they say they are correct, call confirm_extraction with confirmed_by_user=true "
                     "(corrections use the keys shown, e.g. '1099-DIV:box1a_ordinary_dividends').",
    }


def _pending_path(doc_id: str) -> Path | None:
    """Where a pending extraction is kept, or None if ``doc_id`` is not an id. The id comes back from the model, so it
    must never be able to name a file outside the pending folder."""
    return _pending_dir() / f"{doc_id}.json" if PENDING_ID_RE.fullmatch(doc_id) else None


def save_pending(doc_id: str, data: dict[str, Any]) -> None:
    p = _pending_path(doc_id)
    if p is None:
        raise ValueError("bad document id")
    _write_json(p, data)


def load_pending(doc_id: str) -> dict[str, Any] | None:
    p = _pending_path(doc_id)
    return _read_json(p, None) if p else None


def discard(doc_id: str) -> dict[str, Any]:
    p = _pending_path(doc_id)
    if p is None:
        return {"ok": True, "discarded": False}
    existed = p.exists()
    p.unlink(missing_ok=True)
    return {"ok": True, "discarded": existed}


def mark_saved(doc_id: str, record_id: str) -> None:
    index = _read_json(_index_path(), {"files": {}, "saved": {}})
    index.setdefault("saved", {})[doc_id] = record_id
    _write_json(_index_path(), index)
    if p := _pending_path(doc_id):
        p.unlink(missing_ok=True)


def pending_count() -> int:
    d = _pending_dir()
    return len(list(d.glob("*.json"))) if d.is_dir() else 0


def safe(result: dict[str, Any]) -> dict[str, Any]:
    return deep_scrub(result)


def safe_call(fn: Callable[..., dict[str, Any]], *a: Any, **k: Any) -> dict[str, Any]:
    """Run an intake step; any failure becomes a fixed, text-free message (exception text could echo a document)."""
    try:
        return safe(fn(*a, **k))
    except Exception:
        return {"ok": False, "status": "could_not_read", "reason_code": "internal_error", "message": SAFE_ERROR}
