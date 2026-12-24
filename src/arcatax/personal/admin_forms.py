"""Fill Form 4868 (extension), Form 1040-V (payment voucher), the January 2027 Form 1040-ES voucher and Form 1040-X.

Amounts only, like every other form: the user adds names, addresses, social security numbers and signatures. These are
not part of the return, so they never change whether the return is ready to file.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from pypdf import PdfReader, PdfWriter

from ..core.form_gate import is_tested, stamp
from ..core.paths import ensure_private_dir, returns_dir
from .engine import rnd
from .schema import TaxReturnState
from .schedule_pdfs import FORMS, _blank, _nonzero, _write, field_map

ZERO = Decimal(0)
ADMIN = ("form_4868", "form_1040v", "form_1040es", "form_1040x")
VOUCHER_PAGE = {"form_1040es": 13}       # index of the January voucher in the 16-page 1040-ES package
LAST_VOUCHER_DUE = date(2027, 1, 15)
# 1040-X detail the originally filed return must supply, beyond the five figures always asked
FILED_DETAIL = ("deduction", "charity_nonitemizer", "schedule_1a", "qbi", "tax", "credits", "other_taxes",
                "withholding", "estimated_payments", "eic", "refundable_credits", "paid_with_return", "overpayment")


def balance_for_january(s: TaxReturnState, r: dict[str, Any]) -> Decimal:
    """What is still needed by January 15, 2027 to reach the Form 2210 required annual payment."""
    p = r["form_2210"]
    paid = s.payments.estimated_tax_payments + s.payments.prior_year_overpayment_applied
    return max(ZERO, rnd(p["required_annual_payment"] - p["withholding"] - paid)) if p["required_annual_payment"] else ZERO


def form_1040x_lines(s: TaxReturnState, r: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Columns A (as filed), B (change) and C (correct), and why it cannot be filled."""
    filed = s.filed_return
    missing = [f for f in FILED_DETAIL if getattr(filed, f) is None]
    if missing:
        return {}, ("To fill Form 1040-X, also give these from the return as filed (filed_return): "
                    + ", ".join(missing) + ". The filing guide shows the comparison meanwhile.")
    excess_ss = r["schedule_3_line_11"]
    was = {"1": filed.agi, "2a": filed.deduction, "2b": filed.charity_nonitemizer, "4a": filed.schedule_1a,
           "4b": filed.qbi, "6": filed.tax, "7": filed.credits, "10": filed.other_taxes,
           "12": filed.withholding, "13": filed.estimated_payments, "14": filed.eic, "15": filed.refundable_credits}
    now = {"1": r["line_11"], "2a": r["line_12e"], "2b": r["line_12f"], "4a": r["line_13a"], "4b": r["line_13b"],
           "6": r["line_18"], "7": r["line_21"], "10": r["line_23"], "12": r["line_25d"] + excess_ss,
           "13": r["line_26"], "14": r["line_27"], "15": r["line_28"] + r["line_29"] + r["line_30"] + r["line_31"] - excess_ss}
    for col in (was, now):          # each column adds up the same way
        col["2c"] = col["2a"] + col["2b"]
        col["3"] = col["1"] - col["2c"]
        col["5"] = max(ZERO, col["3"] - col["4a"] - col["4b"])
        col["8"] = max(ZERO, col["6"] - col["7"])
        col["11a"] = col["11c"] = col["8"] + col["10"]
    lines: dict[str, Any] = {"year": str(s.tax_year)}
    for k in was:
        a, c = rnd(was[k]), rnd(now[k])
        if a or c:
            lines |= {f"{k}_a": a, f"{k}_b": c - a, f"{k}_c": c}
    total = sum((rnd(now[k]) for k in ("12", "13", "14", "15")), ZERO) + rnd(filed.paid_with_return)
    after = total - rnd(filed.overpayment)
    tax = rnd(now["11c"])
    over = max(ZERO, after - tax)
    lines |= _nonzero({"16": rnd(filed.paid_with_return), "17a": total, "17c": total, "18": rnd(filed.overpayment),
                       "19": after, "20": max(ZERO, tax - after), "21": over, "22": over})
    return lines, ""


def _wanted(s: TaxReturnState, r: dict[str, Any], extension: bool, today: date) -> list[tuple[str, dict, str, str]]:
    """(form, lines, why it cannot be filled, what to finish by hand)."""
    out = []
    if extension:
        out.append(("form_4868", {"4": r["line_24a"], "5": r["line_33"], "6": max(ZERO, r["line_24a"] - r["line_33"])}, "",
                    "Form 4868: add names, address and social security numbers, and on line 7 the amount you are "
                    "paying. It must be in by April 15, 2027. It extends the time to file, not to pay."))
    if r["line_37"]:
        out.append(("form_1040v", {"3": r["line_37"]}, "",
                    "Form 1040-V: add your names, address and social security numbers. Send it only with a check or "
                    "money order; skip it if you pay online."))
    voucher = balance_for_january(s, r)
    if voucher and today <= LAST_VOUCHER_DUE:
        out.append(("form_1040es", {"amount": voucher}, "",
                    "Form 1040-ES voucher 4: add your names, address and social security numbers. Due January 15, 2027; "
                    "skip it if you pay online or file and pay in full by February 1, 2027."))
    if s.filed_return is not None:
        lines, why = form_1040x_lines(s, r)
        out.append(("form_1040x", lines, why,
                    "Form 1040-X: add your names, address and social security numbers, tick the filing status, explain "
                    "the changes in Part II, attach the changed schedules and sign."))
    return out


def fill_admin_forms(s: TaxReturnState, r: dict[str, Any], download: bool = False, extension: bool = False,
                     today: date | None = None) -> dict[str, Any]:
    year = s.tax_year
    folder = ensure_private_dir(returns_dir())
    for form in ADMIN:
        for old in folder.glob(f"{year}_{FORMS[form][0].replace(' ', '')}_*.pdf"):
            old.unlink()
    written: list[str] = []
    skipped: list[dict[str, str]] = []
    notes: list[str] = []
    fmap = field_map(year)
    for form, lines, reason, note in _wanted(s, r, extension, today or date.today()):
        name = FORMS[form][0]
        if not reason:
            blank = _blank(form, year, download)
            if isinstance(blank, str):
                reason = blank
            else:
                draft = blank.name.endswith("_draft.pdf")
                kind = "IRS_DRAFT_NOT_FOR_FILING" if draft else "Draft"
                dest = folder / f"{year}_{name.replace(' ', '')}_{kind}.pdf"
                reason = _write(blank, fmap[form], _nonzero(lines), dest)
                if not reason:
                    if form in VOUCHER_PAGE:
                        _keep_page(dest, VOUCHER_PAGE[form])
                    if draft or not is_tested(blank, FORMS[form][1], year):
                        stamp(dest)
                        notes.append(f"{name} is filled on a form ArcaTax has not tested as final, so it is stamped "
                                     "NOT FOR FILING. Make it again once the IRS posts the final form.")
                    written.append(str(dest))
                    notes.append(note)
        if reason:
            skipped.append({"form": name, "reason": reason})
    return {"files": written, "not_filled": skipped, "finish_by_hand": notes}


def _keep_page(path, index: int) -> None:
    writer = PdfWriter()
    writer.append(PdfReader(str(path)), pages=[index])
    writer.set_need_appearances_writer(True)
    with open(path, "wb") as fh:
        writer.write(fh)
