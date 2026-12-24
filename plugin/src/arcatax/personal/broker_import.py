"""Read brokerage and crypto realized-gain CSV exports, and the 1099-B totals of a consolidated statement.

Deterministic and fail safe, like the rest of intake:
  * One row that cannot be understood stops the whole file. A partly imported list of sales would understate or
    overstate the gain without anyone noticing.
  * Nothing is guessed: whether basis was reported, whether a broker form was received, and (for crypto) whether the
    assets are digital assets come from the file or from the user.
  * Columns that are not needed (account numbers, names) are never read into any result.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ..core.privacy import label_problem, scrub_text

D = Decimal
ZERO = D(0)
MAX_ROWS = 5000
MAX_PROBLEMS = 10
HEADER_SEARCH_ROWS = 30
TOL = D("0.02")

# column -> accepted header names, lower-cased with everything but letters and digits removed
ALIASES: dict[str, tuple[str, ...]] = {
    "description": ("description", "descriptionofproperty", "securitydescription", "securityname", "security",
                    "assetname", "asset", "currencyname", "currency", "symbol"),
    "acquired": ("dateacquired", "acquireddate", "acquired", "acquisitiondate", "dateofacquisition", "opendate",
                 "datepurchased", "purchasedate"),
    "sold": ("datesold", "solddate", "datesoldordisposed", "dateofsale", "saledate", "closedate", "disposaldate",
             "datedisposed"),
    "proceeds": ("proceeds", "salesproceeds", "grossproceeds", "totalproceeds", "proceedsusd", "salesprice"),
    "basis": ("costbasis", "costorotherbasis", "adjustedcostbasis", "cost", "basis", "costbasisusd"),
    "wash": ("washsalelossdisallowed", "washsaledisallowed", "washsaleamount", "washsale", "disallowedloss"),
    "gain": ("gainloss", "gainorloss", "realizedgainloss", "netgainloss", "gainlossusd", "gain", "realizedgain"),
    "term": ("term", "holdingperiod", "longshortterm", "shortlongterm", "gaintype"),
    "covered": ("covered", "coveredstatus", "basisreported", "basisreportedtoirs", "coveredornoncovered"),
    "box": ("form8949box", "8949box", "box8949", "reportingcategory"),
    "withheld": ("federalincometaxwithheld", "federaltaxwithheld", "federalwithholding"),
    "code": ("adjustmentcode", "code"),
    "adjustment": ("adjustmentamount", "adjustment", "adjustments"),
    "discount": ("accruedmarketdiscount", "marketdiscount"),
}
CRYPTO_HEADERS = {"assetname", "asset", "currencyname", "currency"}

# Form 8949 box letter -> (term, reported_to_you, basis_reported, digital_asset)
BOX_MEANING = {
    letter: (term, i % 3 != 2, {0: True, 1: False, 2: None}[i % 3], i >= 3)
    for term, letters in (("short", "ABCGHI"), ("long", "DEFJKL")) for i, letter in enumerate(letters)
}


class BrokerFileError(ValueError):
    """Carries only fixed messages and row numbers, never text from the file."""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _decode(path: Path) -> str:
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _rows(path: Path) -> list[list[str]]:
    text = _decode(path)
    delimiter = "\t" if text[:4000].count("\t") > text[:4000].count(",") else ","
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def find_header(rows: list[list[str]]) -> tuple[int, dict[str, int], bool] | None:
    """(row number of the header, column -> index, looks like a crypto export). None if this is not a sales file."""
    for n, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        names = [_norm(c) for c in row]
        columns: dict[str, int] = {}
        crypto = False
        for key, aliases in ALIASES.items():
            for alias in aliases:                       # alias order is the preference order
                if alias in names:
                    columns[key] = names.index(alias)
                    crypto |= key == "description" and alias in CRYPTO_HEADERS
                    break
        if {"proceeds", "basis"} <= columns.keys() and ("sold" in columns or "term" in columns or "box" in columns):
            return n, columns, crypto
    return None


def looks_like_broker_csv(path: Path) -> bool:
    try:
        return find_header(_rows(path)) is not None
    except (OSError, UnicodeError, csv.Error):
        return False


def money(cell: str) -> Decimal | None:
    """None for an empty cell. Raises for text that is not an amount."""
    t = cell.strip().replace("$", "").replace(",", "").replace(" ", "")
    if t in ("", "-", "--", "N/A", "n/a"):
        return None
    negative = t.startswith("(") and t.endswith(")")
    if negative:
        t = t[1:-1]
    value = D(t)                                        # InvalidOperation for anything else
    if not value.is_finite() or abs(value) >= D("1000000000"):
        raise InvalidOperation
    return -value if negative else value


def parse_date(cell: str) -> date | None:
    t = cell.strip()
    if t.lower() in ("", "various", "var", "-", "--", "n/a"):
        return None
    t = re.split(r"[ T]", t, maxsplit=1)[0]
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%d-%b-%Y", "%m-%d-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    raise ValueError("date")


def is_long_term(acquired: date, sold: date) -> bool:
    """Held more than one year."""
    try:
        anniversary = acquired.replace(year=acquired.year + 1)
    except ValueError:                                  # acquired on February 29
        anniversary = acquired.replace(year=acquired.year + 1, day=28)
    return sold > anniversary


def _term(text: str) -> str | None:
    t = _norm(text)
    if not t:
        return None
    if t.startswith("short") or t in ("st", "s"):
        return "short"
    if t.startswith("long") or t in ("lt", "l"):
        return "long"
    raise ValueError("term")


def _covered(text: str) -> bool | None:
    t = _norm(text)
    if not t or t == "unknown":
        return None
    if t in ("covered", "yes", "y", "true", "reported", "basisreported", "basisreportedtoirs"):
        return True
    if t in ("noncovered", "uncovered", "no", "n", "false", "notreported", "basisnotreported",
             "basisnotreportedtoirs"):
        return False
    raise ValueError("covered")


def _label(text: str) -> str:
    t = scrub_text(" ".join(text.split()))[:60]
    return "sale" if not t or label_problem(t) else t


def read_sales(path: Path, tax_year: int) -> dict[str, Any]:
    """Every sale in the file, or BrokerFileError. Returns JSON-ready rows (amounts as strings)."""
    rows = _rows(path)
    found = find_header(rows)
    if found is None:
        raise BrokerFileError("I could not find columns for proceeds, cost basis and the date sold (or term).")
    start, columns, crypto = found
    sales: list[dict[str, Any]] = []
    problems: list[str] = []
    other_years = 0

    for number, row in enumerate(rows[start + 1:], start=start + 2):
        def cell(key: str) -> str:
            i = columns.get(key)
            return row[i].strip() if i is not None and i < len(row) else ""

        filled = [c.strip() for c in row if c.strip()]
        if not filled or re.match(r"(grand\s+|sub)?total", filled[0], re.I):
            continue
        if not cell("proceeds") and not cell("basis") and not cell("sold"):
            continue                                    # a footnote or a section heading: no sale on it
        what = "an amount"
        try:
            proceeds, basis = money(cell("proceeds")), money(cell("basis"))
            wash, gain = money(cell("wash")) or ZERO, money(cell("gain"))
            withheld = money(cell("withheld")) or ZERO
            adjustment, discount = money(cell("adjustment")) or ZERO, money(cell("discount")) or ZERO
            what = "a date"
            sold, acquired = parse_date(cell("sold")), parse_date(cell("acquired"))
            what = "the short/long term column"
            term = _term(cell("term"))
            what = "the covered / basis reported column"
            covered = _covered(cell("covered"))
        except (InvalidOperation, ValueError):
            problems.append(f"row {number}: could not read {what}")
            continue
        code = cell("code").upper()
        box = cell("box").upper().replace("BOX", "").strip()
        reported: bool | None = None
        digital: bool | None = None
        if box:
            if box not in BOX_MEANING:
                problems.append(f"row {number}: unknown Form 8949 box")
                continue
            box_term, reported, box_covered, digital = BOX_MEANING[box]
            if (term and term != box_term) or (covered is not None and box_covered is not None
                                               and covered != box_covered):
                problems.append(f"row {number}: the Form 8949 box disagrees with another column")
                continue
            term, covered = box_term, box_covered if covered is None else covered
        if proceeds is None or basis is None:
            problems.append(f"row {number}: proceeds or cost basis is empty")
            continue
        if proceeds < 0 or basis < 0 or wash < 0:
            problems.append(f"row {number}: negative proceeds, basis or wash sale amount")
            continue
        if discount:
            problems.append(f"row {number}: accrued market discount is not supported")
            continue
        if adjustment or code:
            if code == "W" and not wash:
                wash = abs(adjustment)
            elif code != "W" or (adjustment and abs(adjustment) != wash):
                problems.append(f"row {number}: only wash sale adjustments (code W) are supported")
                continue
        if term is None:
            if not (sold and acquired):
                problems.append(f"row {number}: cannot tell short term from long term")
                continue
            term = "long" if is_long_term(acquired, sold) else "short"
        if gain is not None and min(abs(proceeds - basis + wash - gain), abs(proceeds - basis - gain)) > TOL:
            problems.append(f"row {number}: gain does not equal proceeds minus cost basis")
            continue
        if sold and sold.year != tax_year:
            other_years += 1
            continue
        sales.append({
            "description": _label(cell("description")), "term": term, "proceeds": str(proceeds),
            "cost_basis": str(basis), "wash": str(wash), "withheld": str(withheld),
            "date_acquired": acquired.isoformat() if acquired else None,
            "date_sold": sold.isoformat() if sold else None,
            "basis_reported": covered, "reported_to_you": reported, "digital_asset": digital,
        })
        if len(sales) > MAX_ROWS:
            raise BrokerFileError(f"The file has more than {MAX_ROWS} sales, which is more than ArcaTax imports.")

    if problems:
        more = f" (and {len(problems) - MAX_PROBLEMS} more)" if len(problems) > MAX_PROBLEMS else ""
        raise BrokerFileError("Nothing was imported. " + "; ".join(problems[:MAX_PROBLEMS]) + more + ".")
    if not sales:
        raise BrokerFileError(f"The file has no sales dated in {tax_year}.")
    return {"rows": sales, "crypto": crypto, "other_year_rows": other_years}


def totals(sales: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Totals the user checks against the broker's statement, by term and reporting category."""
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for s in sales:
        groups.setdefault((s["term"], s["basis_reported"], s["reported_to_you"]), []).append(s)
    out = []
    for (term, covered, reported), rows in sorted(groups.items(), key=lambda kv: str(kv[0])):
        proceeds = sum((D(r["proceeds"]) for r in rows), ZERO)
        basis = sum((D(r["cost_basis"]) for r in rows), ZERO)
        wash = sum((D(r["wash"]) for r in rows), ZERO)
        out.append({"term": term, "basis_reported": covered, "reported_on_a_1099": reported, "sales": len(rows),
                    "proceeds": float(proceeds), "cost_basis": float(basis), "wash_sale_disallowed": float(wash),
                    "gain_or_loss": float(proceeds - basis + wash)})
    return out


def questions(sales: list[dict[str, Any]], crypto: bool) -> list[str]:
    """Answers confirm_extraction needs because the file does not say."""
    needed = []
    if any(s["reported_to_you"] is None for s in sales):
        needed.append("reported_to_you")        # did a Form 1099-B / 1099-DA cover these sales?
    if any(s["basis_reported"] is None and s["reported_to_you"] is not False for s in sales):
        needed.append("basis_reported")         # box 12: was cost basis reported to the IRS?
    if crypto and any(s["digital_asset"] is None for s in sales):
        needed.append("digital_asset")
    return needed


def records(sales: list[dict[str, Any]], answers: dict[str, bool], prefix: str) -> list[dict[str, Any]]:
    """Form 1099-B record fields. Sales with basis reported and no adjustment are added into one record per term
    (they go on Schedule D line 1a or 8a without Form 8949); every other sale keeps its own Form 8949 row."""
    out: list[dict[str, Any]] = []
    direct: dict[str, list[dict[str, Any]]] = {}
    withheld = ZERO
    for s in sales:
        withheld += D(s["withheld"])
        reported = s["reported_to_you"] if s["reported_to_you"] is not None else answers.get("reported_to_you", True)
        covered = s["basis_reported"] if s["basis_reported"] is not None else answers.get("basis_reported")
        digital = s["digital_asset"] if s["digital_asset"] is not None else answers.get("digital_asset", False)
        covered = bool(covered) and reported
        row = {"description": s["description"], "term": s["term"], "proceeds": D(s["proceeds"]),
               "cost_basis": D(s["cost_basis"]), "wash_sale_loss_disallowed": D(s["wash"]),
               "basis_reported": covered if reported else None, "reported_to_you": reported,
               "digital_asset": digital, "date_acquired": s["date_acquired"],
               "acquired_various": s["date_acquired"] is None, "date_sold": s["date_sold"]}
        if covered and not row["wash_sale_loss_disallowed"]:
            direct.setdefault(s["term"], []).append(row)
        else:
            out.append(row)
    for term, rows in sorted(direct.items()):
        out.append({"description": f"broker total, {len(rows)} {term}-term sales", "term": term,
                    "proceeds": sum((r["proceeds"] for r in rows), ZERO),
                    "cost_basis": sum((r["cost_basis"] for r in rows), ZERO), "basis_reported": True,
                    "digital_asset": all(r["digital_asset"] for r in rows), "acquired_various": True})
    if withheld and out:
        out[0]["box4_federal_withheld"] = withheld
    for n, row in enumerate(out, 1):
        row["id"] = f"{prefix}-{n}"
    return out


# ---------------------------------------------------------------------------
# consolidated statement: the 1099-B summary table
# ---------------------------------------------------------------------------
def _money_tokens(line: str) -> list[Decimal]:
    return [money(m) for m in re.findall(r"\(?-?\$?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\)?", line)]


def read_summary(lines: list[str]) -> tuple[list[dict[str, Any]], str]:
    """Rows of a 1099-B summary table: (records for basis-reported sales with no adjustment, problem). A problem means
    no record at all is returned: sales needing Form 8949 detail come from the broker's CSV instead."""
    header = None
    found: dict[str, dict[str, Any]] = {}
    for line in lines:
        low = line.lower()
        if "proceeds" in low and "cost" in low and "wash" in low and "gain" in low:
            positions = [low.index("proceeds"), low.index("cost"), low.index("wash"), low.rindex("gain")]
            if positions == sorted(positions):
                header = "discount" if "discount" in low else "plain"
                continue
        term = "short" if "short" in low else "long" if "long" in low else None
        covered = (False if re.search(r"non-?covered|not\s+reported", low)
                   else True if re.search(r"\bcovered\b|basis\s+(is\s+)?reported", low) else None)
        values = _money_tokens(line)
        if header is None or term is None or covered is None or not values or low.lstrip().startswith("total"):
            continue
        want = 5 if header == "discount" else 4
        if len(values) != want:
            return [], "a row of the sales summary does not have the expected number of amounts"
        proceeds, basis, wash, gain = values[0], values[1], values[-2], values[-1]
        if header == "discount" and values[2]:
            return [], "the statement shows accrued market discount, which is not supported"
        if abs(proceeds - basis + wash - gain) > TOL:
            return [], "the sales summary does not add up (proceeds - basis + wash sale is not the gain)"
        if not proceeds and not basis:
            continue
        if not covered or wash:
            return [], ("the statement has sales with basis not reported or wash sales, which need sale-by-sale "
                        "detail on Form 8949")
        row = {"description": f"broker statement total, {term}-term", "term": term, "proceeds": proceeds,
               "cost_basis": basis, "basis_reported": True, "acquired_various": True}
        if term in found and found[term] != row:
            return [], "the statement gives two different totals for the same term"
        found[term] = row
    if not found:
        return [], "I did not find a sales summary table I can read"
    return [found[t] for t in sorted(found, reverse=True)], ""
