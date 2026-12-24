"""Export *source documents* from the return state as TXF (Tax Exchange Format, v042).

TXF carries inputs (W-2, 1099, Schedule C), not computed Form 1040 lines. Desktop tax
software recomputes the return on import. Reference numbers below come from the
GnuCash TXF tables; verify an import with a small test file before trusting a full one.
Schedule E / K-1 pass-throughs have no TXF codes we could verify, so they are skipped
and reported back in ``skipped``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from ..core.paths import ensure_private_dir, returns_dir
from .schema import (
    Form1099B,
    Form1099DIV,
    Form1099INT,
    Form1099NEC,
    Form1099R,
    FormSSA1099,
    Owner,
    TaxReturnState,
)

# (taxpayer code, spouse code)
W2_WAGES = ("N460", "N506")
W2_FED_WH = ("N461", "N507")
W2_SS_WH = ("N462", "N508")
W2_MEDICARE_WH = ("N480", "N510")
INTEREST = "N287"
INTEREST_EXEMPT = "N489"
INTEREST_WH = "N616"
DIVIDEND = "N286"
DIVIDEND_CAPGAIN = "N488"
DIVIDEND_EXEMPT = "N487"
DIVIDEND_WH = "N615"
ST_SALE = "N321"
LT_SALE = "N323"
ESTIMATED_TAX = "N521"

SCHED_C_INCOME = {"gross_receipts": "N293", "returns_and_allowances": "N296", "other_income": "N303"}
SCHED_C_EXPENSES = {
    "advertising": "N304", "car_and_truck_actual": "N306", "commissions_and_fees": "N307",
    "contract_labor": "N302", "depletion": "N309", "depreciation_and_179": "N302",
    "employee_benefit_programs": "N308", "insurance_other_than_health": "N310", "interest_mortgage": "N311",
    "interest_other": "N312", "legal_and_professional": "N298", "meals": "N294", "office_expense": "N313",
    "pension_profit_sharing_employees": "N314", "rent_vehicles_equipment": "N299",
    "rent_other_property": "N300", "repairs_and_maintenance": "N315", "supplies": "N301",
    "taxes_and_licenses": "N316", "travel": "N317", "utilities": "N318", "wages": "N297", "other": "N302",
}


def _amt(v: Decimal, negative: bool = False) -> str:
    v = Decimal(v).quantize(Decimal("0.01"))
    return f"{-v if negative else v:.2f}"


def _d(d: date | None) -> str:
    return d.strftime("%m/%d/%Y") if d else "VARIOUS"


def _rec(ref: str, amount: Decimal | str, label: str = "", copy: int = 1, line: int = 1) -> list[str]:
    amt = amount if isinstance(amount, str) else _amt(amount)
    rec = ["TD", ref, f"C{copy}", f"L{line}", f"${amt}"]
    if label:
        rec.append(f"X{label[:80]}")
    rec.append("^")
    return rec


def build_txf(state: TaxReturnState, today: date | None = None) -> tuple[str, list[str]]:
    today = today or date.today()
    out: list[str] = ["V042", "AArcaTax", f"D{today.strftime('%m/%d/%Y')}", "^"]
    skipped: list[str] = []

    for i, w in enumerate(state.w2s, start=1):
        s = 1 if w.owner is Owner.SPOUSE else 0
        out += _rec(W2_WAGES[s], w.box1_wages, w.employer_name, copy=i)
        out += _rec(W2_FED_WH[s], w.box2_federal_withheld, w.employer_name, copy=i)
        out += _rec(W2_SS_WH[s], w.box4_ss_withheld, w.employer_name, copy=i)
        out += _rec(W2_MEDICARE_WH[s], w.box6_medicare_withheld, w.employer_name, copy=i)

    for i, f in enumerate(state.forms_1099, start=1):
        if isinstance(f, Form1099INT):
            out += _rec(INTEREST, f.box1_interest + f.box3_us_obligations_interest, f.payer, copy=i)
            if f.box8_tax_exempt_interest:
                out += _rec(INTEREST_EXEMPT, f.box8_tax_exempt_interest, f.payer, copy=i)
            if f.box4_federal_withheld:
                out += _rec(INTEREST_WH, f.box4_federal_withheld, f.payer, copy=i)
        elif isinstance(f, Form1099DIV):
            out += _rec(DIVIDEND, f.box1a_ordinary_dividends, f.payer, copy=i)
            if f.box2a_capital_gain_distributions:
                out += _rec(DIVIDEND_CAPGAIN, f.box2a_capital_gain_distributions, f.payer, copy=i)
            if f.box12_exempt_interest_dividends:
                out += _rec(DIVIDEND_EXEMPT, f.box12_exempt_interest_dividends, f.payer, copy=i)
            if f.box4_federal_withheld:
                out += _rec(DIVIDEND_WH, f.box4_federal_withheld, f.payer, copy=i)
        elif isinstance(f, Form1099B):
            ref = ST_SALE if f.term == "short" else LT_SALE
            out += ["TD", ref, "C1", "L1", f"P{f.description[:60]}", f"D{_d(f.date_acquired)}",
                    f"D{_d(f.date_sold)}", f"${_amt(f.cost_basis - f.wash_sale_loss_disallowed)}",
                    f"${_amt(f.proceeds)}", "^"]
        elif isinstance(f, Form1099NEC):
            # NEC is attached to a Schedule C business below when linked; unlinked NEC goes in as receipts.
            if not f.business_id:
                out += _rec(SCHED_C_INCOME["gross_receipts"], f.box1_nonemployee_compensation,
                            f"1099-NEC {f.payer}", copy=i)
        elif isinstance(f, Form1099R):
            skipped.append(f"1099-R '{f.payer}' (no verified TXF code; enter it in your tax software).")
        elif isinstance(f, FormSSA1099):
            skipped.append("SSA-1099 (no verified TXF code; enter it in your tax software).")
        elif f.form_type in ("1099-G", "1099-K", "1099-MISC"):
            skipped.append(f"{f.form_type} (no verified TXF code; enter it in your tax software).")

    if any(getattr(f, "box6_foreign_tax_paid", 0) or getattr(f, "box7_foreign_tax_paid", 0) for f in state.forms_1099):
        skipped.append("Foreign tax paid on 1099-INT / 1099-DIV (enter it in your tax software).")

    nec_by_biz: dict[str, Decimal] = {}
    for f in state.forms_1099:
        if isinstance(f, Form1099NEC) and f.business_id:
            nec_by_biz[f.business_id] = nec_by_biz.get(f.business_id, Decimal(0)) + f.box1_nonemployee_compensation
    for i, b in enumerate(state.schedule_c, start=1):
        receipts = b.gross_receipts + nec_by_biz.get(b.id, Decimal(0))
        if receipts:
            out += _rec(SCHED_C_INCOME["gross_receipts"], receipts, b.name, copy=i)
        if b.returns_and_allowances:
            out += _rec(SCHED_C_INCOME["returns_and_allowances"], b.returns_and_allowances, b.name, copy=i)
        if b.other_income:
            out += _rec(SCHED_C_INCOME["other_income"], b.other_income, b.name, copy=i)
        for field_name, ref in SCHED_C_EXPENSES.items():
            v = getattr(b.expenses, field_name)
            if v:
                label = b.name if field_name not in ("depreciation_and_179", "contract_labor") else \
                    f"{b.name} - {field_name.replace('_', ' ')}"
                out += _rec(ref, v, label, copy=i)
        if b.vehicle.use_standard_mileage and b.vehicle.total_miles:
            skipped.append(f"Schedule C '{b.name}': standard-mileage deduction ({b.vehicle.total_miles} mi) "
                           "is not a TXF amount; enter miles in your tax software.")

    if state.payments.estimated_tax_payments:
        out += _rec(ESTIMATED_TAX, state.payments.estimated_tax_payments, "Federal estimated tax payments")

    for r in state.schedule_e:
        skipped.append(f"Schedule E rental '{r.property_description}' (no verified TXF codes).")
    for k in state.k1_1120s:
        skipped.append(f"K-1 (1120-S) '{k.label}' (no verified TXF codes).")
    for k in state.k1_1065:
        skipped.append(f"K-1 (1065) '{k.label}' (no verified TXF codes).")
    if state.itemized is not None:
        skipped.append("Itemized deductions (enter in your tax software).")

    return "\r\n".join(out) + "\r\n", skipped


def export_txf(state: TaxReturnState, out_path: Path | None = None) -> dict:
    out_path = out_path or (returns_dir() / f"{state.tax_year}_return.txf")
    ensure_private_dir(out_path.parent)
    text, skipped = build_txf(state)
    out_path.write_text(text, encoding="ascii", errors="replace", newline="")
    try:
        out_path.chmod(0o600)
    except OSError:
        pass
    return {"path": str(out_path), "records": text.count("^") - 1, "skipped": skipped}
