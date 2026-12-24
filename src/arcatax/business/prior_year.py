"""Read last year's (2025) Form 1120-S or Form 1065 from the business documents folder, on this computer, for the
2026 opening figures: the Schedule L balance sheet at the end of 2025, the 1120-S accumulated adjustments and other
adjustments accounts (Schedule M-2 line 8), and each partner's ending capital and liabilities (Schedule K-1 items L
and K1).

Only line labels and numbers are used. Business, owner and partner names, addresses and ID numbers are never returned.
A balance sheet is kept only if its lines add up to the totals printed on it and it balances; anything that cannot be
read with certainty is left out for the user to type. Nothing is saved until the user confirms.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..core.paths import business_data_dir, business_docs_dir, ensure_private_dir
from ..core.privacy import deep_scrub
from ..personal.intake import MAX_FILE_BYTES, Page, group_lines, pdf_pages
from ..personal.prior_year import MAX_PAGES, PRIOR_YEAR, _norm, _number, _page_text, _top_text
from .schema import (
    PARTNERSHIP_L_CONTRA,
    SCHEDULE_L_CONTRA,
    BusinessReturnState,
    Form1065Inputs,
    Liabilities,
    PartnershipScheduleLColumn,
    ScheduleLColumn,
)

D = Decimal

S_ASSETS = {
    "1": r"1 cash\b", "2a": r"2a trade notes", "2b": r"less allowance for bad debts", "3": r"3 inventories",
    "4": r"4 u\.?s\.? government", "5": r"5 tax-exempt securities", "6": r"6 other current assets",
    "7": r"7 loans to shareholders", "8": r"8 mortgage and real estate", "9": r"9 other investments",
    "10a": r"10a buildings", "10b": r"less accumulated depreciation", "11a": r"11a depletable",
    "11b": r"less accumulated depletion", "12": r"12 land", "13a": r"13a intangible",
    "13b": r"less accumulated amortization", "14": r"14 other assets",
}
S_LIABILITIES = {
    "16": r"16 accounts payable", "17": r"17 mortgages", "18": r"18 other current liabilities",
    "19": r"19 loans from shareholders", "20": r"20 mortgages", "21": r"21 other liabilities", "22": r"22 capital stock",
    "23": r"23 additional paid-in", "24": r"24 retained earnings", "25": r"25 adjustments to shareholders",
    "26": r"less cost of treasury",
}
P_ASSETS = {
    "1": r"1 cash\b", "2a": r"2a trade notes", "2b": r"less allowance for bad debts", "3": r"3 inventories",
    "4": r"4 u\.?s\.? government", "5": r"5 tax-exempt securities", "6": r"6 other current assets",
    "7a": r"7a loans to partners", "7b": r"mortgage and real estate loans", "8": r"8 other investments",
    "9a": r"9a buildings", "9b": r"less accumulated depreciation", "10a": r"10a depletable",
    "10b": r"less accumulated depletion", "11": r"11 land", "12a": r"12a intangible",
    "12b": r"less accumulated amortization", "13": r"13 other assets",
}
P_LIABILITIES = {
    "15": r"15 accounts payable", "16": r"16 mortgages", "17": r"17 other current liabilities",
    "18": r"18 all nonrecourse", "19a": r"19a loans from partners", "19b": r"b mortgages",
    "20": r"20 other liabilities", "21": r"21 partners'? capital",
}
GROSS = {"2a", "10a", "11a", "13a", "9a", "12a"}       # their amount sits in the inner column, net beside the contra
S_GROSS = GROSS - {"9a", "12a"}
P_GROSS = GROSS - {"11a", "13a"}


def _columns(lines: list[Page], start: int) -> dict[str, float] | None:
    """Where the columns (a) to (d) divide, from the first header row at or after ``start``. Amounts are right-aligned,
    so one belongs to a column when it ends before the next column's letter. The four letters need not share a line:
    a column with a longer title can have its letter printed higher than the rest."""
    for i in range(start, len(lines)):
        band = [w for line in lines[i:] if line[0].top - lines[i][0].top <= 10 for w in line]
        marks = {w.text[1]: (w.x0 + w.x1) / 2 for w in band if w.text in ("(a)", "(b)", "(c)", "(d)")}
        if len(marks) == 4:
            return {"a": marks["b"], "b": marks["c"], "c": marks["d"], "start": marks["a"] - 45}
    return None


def _column_of(x1: float, edges: dict[str, float]) -> str:
    for name in ("a", "b", "c"):
        if x1 <= edges[name]:
            return name
    return "d"


def _cells(line: Page, edges: dict[str, float]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for w in line:
        v = _number(w.text)
        # A number left of column (a) is part of the label (a line number).
        if v is None or w.x0 < edges["start"]:
            continue
        out[_column_of(w.x1, edges)] = v
    return out


def balance_sheet(words: Page, partnership: bool) -> dict[str, Decimal] | None:
    """The end-of-year column of Schedule L, or None unless it adds up to its own totals and balances."""
    lines = group_lines(words)
    head = next((i for i, l in enumerate(lines) if "balance sheets per books" in _norm(l)[0]), None)
    if head is None:
        return None
    edges = _columns(lines, head)
    if edges is None:
        return None
    assets = P_ASSETS if partnership else S_ASSETS
    liabilities = P_LIABILITIES if partnership else S_LIABILITIES
    contra = PARTNERSHIP_L_CONTRA if partnership else SCHEDULE_L_CONTRA
    gross = P_GROSS if partnership else S_GROSS
    total_assets_rx = r"14 total assets" if partnership else r"15 total assets"
    total_liab_rx = r"22 total liabilities" if partnership else r"27 total liabilities"
    wanted = [*assets.items(), ("TA", total_assets_rx), *liabilities.items(), ("TL", total_liab_rx)]
    values: dict[str, Decimal] = {}
    position = head
    for key, rx in wanted:                                  # in printed order, so "b Less ..." rows cannot cross over
        found = next((i for i in range(position, len(lines)) if re.search(r"(^| )" + rx, _norm(lines[i])[0])), None)
        if found is None:
            continue
        position = found + 1
        cells = _cells(lines[found], edges)
        inner = key in gross or key in contra
        v = cells.get("c" if inner else "d")
        if v is not None:
            values[key] = abs(v) if key in contra else v
    if "TA" not in values or "TL" not in values:
        return None
    total = lambda keys: sum((-values.get(k, D(0)) if k in contra else values.get(k, D(0)) for k in keys), D(0))  # noqa: E731
    if abs(total(assets) - values["TA"]) > 2 or abs(total(liabilities) - values["TL"]) > 2 \
            or abs(values["TA"] - values["TL"]) > 2:
        return None
    return {k: v for k, v in values.items() if k not in ("TA", "TL")}


def adjustment_accounts(words: Page) -> tuple[Decimal | None, Decimal | None]:
    """Schedule M-2 line 8, columns (a) AAA and (d) OAA."""
    lines = group_lines(words)
    head = next((i for i, l in enumerate(lines) if "schedule m-2" in _norm(l)[0]), None)
    if head is None:
        return None, None
    edges = _columns(lines, head)
    end = next((i for i in range(head, len(lines)) if "balance at end of tax year" in _norm(lines[i])[0]), None)
    if edges is None or end is None:
        return None, None
    cells: dict[str, Decimal] = {}
    for line in lines[end:]:
        if line[0].top - lines[end][0].top > 20:
            break
        cells.update(_cells(line, edges))
    return cells.get("a"), cells.get("d")


def partner_k1(words: Page) -> dict[str, Any]:
    """Item L ending capital, item K1 ending liabilities and item J ending profit share of one Schedule K-1."""
    out: dict[str, Any] = {}
    middle = 307                                            # Part III is on the right half of the letter page
    lines = group_lines(words)
    ending_x = next((w.x0 for l in lines if "beginning" in _norm(l)[0] and "ending" in _norm(l)[0]
                     for w in l if w.text == "Ending" and w.x0 < middle), None)
    for line in lines:
        left = [w for w in line if w.x0 < middle]
        if not left:
            continue
        text = _norm(left)[0]
        numbers = [(w, v) for w in left if (v := _number(w.text)) is not None]
        if "ending capital account" in text and numbers:
            out["capital"] = numbers[-1][1]
            continue
        for key, rx in (("nonrecourse", r"^nonrecourse\b"), ("qualified_nonrecourse", r"^financing\b"),
                        ("recourse", r"^recourse\b")):
            if re.search(rx, text) and ending_x is not None:
                late = [v for w, v in numbers if w.x1 > ending_x - 10]
                if late:
                    out[key] = late[-1]
        if text.startswith("profit "):
            shares = [w.text for w in left if re.fullmatch(r"\d{1,3}(\.\d+)?", w.text.rstrip("%"))
                      and ending_x is not None and w.x1 > ending_x - 10]
            if shares:
                out["profit_percent_ending"] = float(shares[-1].rstrip("%"))
    return out


def return_kind(pages: list[Page]) -> str | None:
    for words in pages:
        if not words:
            continue
        top = _top_text(words)
        if "income tax return for an s corporation" in top:
            return "s_corp"
        if "return of partnership income" in top:
            return "partnership"
    return None


def parse(pages: list[Page], partnership: bool) -> dict[str, Any]:
    kind = return_kind(pages)
    wanted = "partnership" if partnership else "s_corp"
    form = "Form 1065" if partnership else "Form 1120-S"
    if kind != wanted:
        return {"ok": False, "reason_code": "not_that_return", "message": f"I did not find a {form} in this file."}
    front = next(_top_text(p) for p in pages if p and return_kind([p]))
    if str(PRIOR_YEAR) not in front:
        return {"ok": False, "reason_code": "wrong_tax_year", "message": f"I need the {PRIOR_YEAR} {form}."}
    sheet = None
    aaa = oaa = None
    partners: list[dict[str, Any]] = []
    seen: set[str] = set()
    ask: list[str] = []
    for words in pages:
        if not words:
            continue
        text = _page_text(words)
        if "balance sheets per books" in text and sheet is None:
            sheet = balance_sheet(words, partnership)
        if not partnership and "accumulated adjustments account" in text and "balance at end of tax year" in text:
            aaa, oaa = adjustment_accounts(words)
        if partnership and "schedule k-1" in _top_text(words) and "capital account" in text and text not in seen:
            seen.add(text)
            row = partner_k1(words)
            if row:
                partners.append({"key": f"partner_k1_{len(partners) + 1}", **row})
    if sheet is None:
        ask.append("Schedule L at the end of 2025 (not found, or its lines did not add up to its totals). If the "
                   "business was not required to complete it, take the opening balances from the books.")
    if not partnership:
        if aaa is None:
            ask.append("Accumulated adjustments account at the end of 2025 (Schedule M-2 line 8, column a)")
    else:
        if not partners:
            ask.append("Each partner's ending tax-basis capital (their 2025 Schedule K-1, item L)")
        ask += [f"Ending capital for {p['key']}" for p in partners if "capital" not in p]
    return {"ok": True, "schedule_l_end_of_2025": sheet, "aaa": aaa, "oaa": oaa, "partners": partners, "ask": ask}


# ---------------------------------------------------------------------------
# files, pending copy, confirmation
# ---------------------------------------------------------------------------
def _pdfs() -> list[Path]:
    folder = ensure_private_dir(business_docs_dir()) or business_docs_dir()
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink() and p.suffix.lower() == ".pdf"
                  and p.stat().st_size <= MAX_FILE_BYTES)


def _dir(entity_id: str) -> Path:
    return business_data_dir() / entity_id


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, obj: dict[str, Any]) -> None:
    ensure_private_dir(path.parent)
    path.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def saved_summary(entity_id: str) -> dict[str, Any]:
    return _read_json(_dir(entity_id) / f"prior_year_{PRIOR_YEAR}.json")


def _plain(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def read(s: BusinessReturnState, partnership: bool, doc_number: int | None) -> dict[str, Any]:
    form = "Form 1065" if partnership else "Form 1120-S"
    matches: list[list[Page]] = []
    for path in _pdfs():
        try:
            pages = pdf_pages(path, MAX_PAGES)
        except Exception:
            continue
        if return_kind(pages) == ("partnership" if partnership else "s_corp"):
            matches.append(pages)
    where = "~/ArcaTax/business_docs"
    if not matches:
        return {"ok": False, "reason_code": "no_return",
                "message": f"No {form} PDF found. Save the 2025 return as a PDF (from your tax software, 'print to "
                           f"PDF', including all K-1s) into {where}. Do not attach it to the chat."}
    if len(matches) > 1 and doc_number is None:
        return {"ok": False, "reason_code": "several_returns",
                "message": f"There are {len(matches)} {form} PDFs in {where}. Keep only this business's 2025 return "
                           "there, or pass doc_number (1 is the first file by name)."}
    if doc_number is not None and not 1 <= doc_number <= len(matches):
        return {"ok": False, "reason_code": "no_return", "message": "There is no document with that number."}
    res = parse(matches[(doc_number or 1) - 1], partnership)
    if not res["ok"]:
        return res
    _write_json(_dir(s.entity_id) / "pending_prior_year.json", res)
    return deep_scrub({
        **_plain(res), "status": "read_needs_confirmation",
        "next_step": "Show every figure and ask the user to check it against their return. For each partner_k1_N, ask "
                     "which partner it is (the profit share helps). Then call confirm_prior_business_return with "
                     "confirmed_by_user=true. Nothing is saved until then.",
    })


def carry_into_inputs(entity_id: str, inputs: Any) -> Any:
    """Fill opening figures the caller left out from the confirmed 2025 return, so re-saving amounts keeps them."""
    last = saved_summary(entity_id)
    if not last:
        return inputs
    update: dict[str, Any] = {}
    partnership = isinstance(inputs, Form1065Inputs)
    if last.get("schedule_l") and "schedule_l_beginning" not in inputs.model_fields_set:
        column = PartnershipScheduleLColumn if partnership else ScheduleLColumn
        update["schedule_l_beginning"] = column(lines={k: D(v) for k, v in last["schedule_l"].items()})
    for key, field in (("aaa", "aaa_beginning"), ("oaa", "oaa_beginning")):
        if not partnership and last.get(key) is not None and field not in inputs.model_fields_set:
            update[field] = D(last[key])
    return inputs.model_copy(update=update) if update else inputs


def _partner_figures(row: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "capital" in row:
        out["beginning_capital"] = D(row["capital"])
    debts = {k: D(row[k]) for k in ("nonrecourse", "qualified_nonrecourse", "recourse") if k in row}
    if debts:
        out["liabilities_beginning"] = Liabilities(**debts)
    return out


def carry_into_partner(entity_id: str, partner: Any) -> Any:
    row = saved_summary(entity_id).get("partners", {}).get(partner.id)
    if not row:
        return partner
    update = {k: v for k, v in _partner_figures(row).items() if k not in partner.model_fields_set}
    return partner.model_copy(update=update) if update else partner


def confirm(s: BusinessReturnState, partnership: bool, partner_for_k1: dict[str, str] | None,
            corrections: dict[str, float] | None, replace_existing: bool) -> dict[str, Any]:
    """Apply a pending read to ``s``. The caller saves the state."""
    pend = _read_json(_dir(s.entity_id) / "pending_prior_year.json")
    if not pend:
        return {"ok": False, "message": "Nothing to confirm. Call read_prior_business_return first."}
    sheet = {k: D(v) for k, v in (pend.get("schedule_l_end_of_2025") or {}).items()}
    accounts = {k: D(pend[k]) for k in ("aaa", "oaa") if pend.get(k) is not None}
    rows = {p["key"]: dict(p) for p in pend.get("partners", [])}
    for key, v in (corrections or {}).items():
        amount = D(str(v))
        if key in ("aaa", "oaa") and not partnership:
            accounts[key] = amount
        elif key.startswith("line_") and key[5:] in (P_ASSETS | P_LIABILITIES if partnership else S_ASSETS | S_LIABILITIES):
            sheet[key[5:]] = amount
        elif key.endswith("_capital") and key[:-8] in rows:
            rows[key[:-8]]["capital"] = amount
        else:
            return {"ok": False, "message": f"'{key}' is not a figure from this return. Use aaa, oaa, line_1, or "
                                            "partner_k1_1_capital."}
    assigned: dict[str, dict[str, Any]] = {}
    ids = {p.id: p for p in s.partners}
    for key, pid in (partner_for_k1 or {}).items():
        if key not in rows or pid not in ids or pid in assigned:
            return {"ok": False, "message": f"Cannot match '{key}' to partner '{pid}': use each K-1 and each saved "
                                            "partner id once."}
        assigned[pid] = rows[key]

    inputs = s.inputs_1065 if partnership else s.inputs_1120s
    last = {"schedule_l": {k: str(v) for k, v in sheet.items()} or None,
            "partners": {pid: {k: str(v) for k, v in row.items()
                               if k in ("capital", "nonrecourse", "qualified_nonrecourse", "recourse")}
                         for pid, row in assigned.items()},
            **{k: str(v) for k, v in accounts.items()}}
    conflicts = []
    if inputs is not None:
        old = inputs.schedule_l_beginning
        if sheet and old is not None and old.lines and {k: v for k, v in old.lines.items() if v} != \
                {k: v for k, v in sheet.items() if v}:
            conflicts.append("opening balance sheet")
        for key, v in accounts.items():
            now = getattr(inputs, f"{key}_beginning")
            if now and now != v:
                conflicts.append(f"{key.upper()} at the start of the year")
    for pid, row in assigned.items():
        capital = ids[pid].beginning_capital
        if capital is not None and "capital" in row and capital != D(str(row["capital"])):
            conflicts.append(f"beginning capital of '{ids[pid].nickname}'")
    if conflicts and not replace_existing:
        return {"ok": False, "status": "needs_answer",
                "question": f"The return already has a different value for: {', '.join(conflicts)}. Replace it with "
                            "last year's figure? If yes, call again with replace_existing=true."}

    before = saved_summary(s.entity_id)
    last["partners"] = {**before.get("partners", {}), **last["partners"]}
    _write_json(_dir(s.entity_id) / f"prior_year_{PRIOR_YEAR}.json", last)
    if inputs is not None:
        update: dict[str, Any] = {}
        if sheet:
            column = PartnershipScheduleLColumn if partnership else ScheduleLColumn
            update["schedule_l_beginning"] = column(lines=sheet)
        for key, v in accounts.items():
            update[f"{key}_beginning"] = v
        changed = inputs.model_copy(update=update)
        if partnership:
            s.inputs_1065 = changed
        else:
            s.inputs_1120s = changed
    for i, p in enumerate(s.partners):
        if p.id in assigned:
            s.partners[i] = p.model_copy(update=_partner_figures(last["partners"][p.id]))
    (_dir(s.entity_id) / "pending_prior_year.json").unlink(missing_ok=True)
    return {"ok": True, "status": "saved",
            "note": "Opening figures are kept and are filled in whenever the amounts or a matched partner are saved "
                    "without them. For a partner added later, pass the figures as beginning_capital and "
                    "liabilities_beginning."}
