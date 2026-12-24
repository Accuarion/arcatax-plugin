"""ArcaTax MCP server (stdio). Every tool reads/writes only local files; nothing is sent anywhere
except the optional one-time download of the blank IRS form from irs.gov.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from .. import SUPPORTED_TAX_YEAR
from . import broker_import, checklist, feedback, intake, k1_import, prior_year
from ..state import engine as state_engine
from ..state.pdf import fill_state_return
from .filing_guide import build_guide
from .engine import (
    IncompleteReturnError,
    compute_return,
    get_missing_or_clarifying_questions,
    mileage_split_message,
    render_audit_markdown,
    load_rules,
    to_jsonable,
)
from ..core.form_gate import mark_guide, readiness, stamp
from .needed_forms import needed_forms
from ..core.k1_handoff import newest_by_record
from ..core.datastore import PURGE_PHRASES, hide_home, home_info, purge, purge_preview, scope_for_phrase
from .intake import consistency_problem
from .admin_forms import fill_admin_forms
from .schedule_pdfs import fill_schedules
from ..core.paths import skill_text
from ..core.privacy import label_problem
from ..core.pdf_filler import fill_form_1040
from .schema import (
    Adjustments,
    FiledReturn,
    NewDeductions,
    TaxFacts,
    Adoption,
    CanceledDebt,
    EVCharger,
    HouseholdEmployer,
    IRABasis,
    UncollectedWages,
    CapitalLossCarryovers,
    DependentCare, Marketplace, Education, RetirementSavings,
    ChecklistMark,
    Dependent,
    FilingStatus,
    ForeignEarnedIncome,
    ForeignTax,
    HomeSale,
    HSAAccount,
    Form1099,
    Form1099B,
    Form1099G,
    Form1099K,
    Form1099MISC,
    Form1099R,
    FormSSA1099,
    Form1099DIV,
    Form1099INT,
    Form1099NEC,
    ItemizedDeductions,
    OtherIncome,
    Owner,
    Payments,
    PriorYearAnswers,
    ScheduleCBusiness,
    ScheduleERental,
    ScheduleFFarm,
    ScheduleK1_1041,
    ScheduleK1_1065,
    ScheduleK1_1120S,
    StateInputs,
    TaxReturnState,
    W2Document,
    load_state,
    pop_migration_notes,
    save_state,
)
from ..core.tool_meta import adds, reads, replaces
from ..core.tool_schema import inline_all_tool_schemas
from .txf_exporter import export_txf

_INSTRUCTIONS = (
    "ArcaTax prepares a US federal 2026 Form 1040 entirely on the user's computer. "
    "Never do tax math yourself: enter documents with the upsert_* tools and get every figure from "
    "calculate_1040_return. Never ask for or store SSNs or bank numbers. You are not a tax professional; "
    "say so, and recommend professional review before filing. Follow the 'tax_interview' prompt for the "
    "full interview procedure."
)

mcp = FastMCP("ArcaTax", instructions=_INSTRUCTIONS)


@mcp.prompt(name="tax_interview", description="Start the guided 2026 federal tax interview with ArcaTax.")
def tax_interview() -> str:
    return skill_text() or _INSTRUCTIONS


def _check_year(tax_year: int) -> None:
    if tax_year != SUPPORTED_TAX_YEAR:
        raise ValueError(f"ArcaTax currently supports tax year {SUPPORTED_TAX_YEAR} only (got {tax_year}).")


def _counts(s: TaxReturnState) -> dict[str, int]:
    return {"w2": len(s.w2s), "form_1099": len(s.forms_1099), "schedule_c": len(s.schedule_c), "schedule_f": len(s.schedule_f),
            "schedule_e": len(s.schedule_e), "k1_1120s": len(s.k1_1120s),
            "k1_1065": len(s.k1_1065), "k1_1041": len(s.k1_1041)}


def _saved(state: TaxReturnState, what: str, replaced: bool | None = None) -> dict[str, Any]:
    save_state(state)
    out: dict[str, Any] = {"ok": True, "saved": what, "document_counts": _counts(state),
                           "next_questions": get_missing_or_clarifying_questions(state)[:5],
                           "reminder": "Call calculate_1040_return for numbers; never compute tax yourself."}
    if replaced is not None:
        out["replaced_existing"] = replaced
    return out


@mcp.tool(**reads("Show return status"))
def get_return_status(tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Summarize what is on file for the return and list the open gap-analysis questions."""
    _check_year(tax_year)
    s = load_state(tax_year)
    p = s.profile
    return to_jsonable({
        "tax_year": tax_year,
        "profile": p.model_dump(mode="json"),
        "document_counts": _counts(s),
        "documents": {
            "w2": [{"id": w.id, "employer": w.employer_name, "owner": w.owner.value} for w in s.w2s],
            "form_1099": [{"id": f.id, "type": f.form_type} for f in s.forms_1099],
            "schedule_c": [{"id": b.id, "name": b.name} for b in s.schedule_c],
            "schedule_f": [{"id": b.id, "name": b.name} for b in s.schedule_f],
            "schedule_e": [{"id": r.id, "property": r.property_description} for r in s.schedule_e],
            "k1_1120s": [{"id": k.id, "nickname": k.entity_nickname} for k in s.k1_1120s],
            "k1_1065": [{"id": k.id, "nickname": k.entity_nickname} for k in s.k1_1065],
            "k1_1041": [{"id": k.id, "nickname": k.entity_nickname} for k in s.k1_1041],
        },
        "data_location": home_info(),
        "pending_unconfirmed_documents": intake.pending_count(),
        "has_itemized_deductions": s.itemized is not None,
        "ready_to_calculate": p.filing_status is not None,
        "open_questions": k1_import.staleness(s) + get_missing_or_clarifying_questions(s),
        "checklist": checklist.summary_line(s),
        "last_updated": s.updated_at,
        "migration_notes": pop_migration_notes(),
    })


@mcp.tool(**reads("Show intake checklist"))
def get_checklist(tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Optional checklist of what to gather next, with a status for each item (to_do, maybe, done,
    not_this_year), plus the unanswered quick questions about last year. It is a guide, not a gate: every
    tool works without it, in any order. It never changes a number on the return."""
    _check_year(tax_year)
    out = checklist.build(load_state(tax_year))
    if any(i["id"] == "prior_year" and i["status"] in ("to_do", "maybe") for i in out["items"]):
        out["how_to_get_last_year"] = prior_year.TRANSCRIPT_HELP
    if "how_to_get_last_year" in out:
        out["how_to_export_from_tax_software"] = prior_year.EXPORT_HELP
    last = prior_year.saved_summary()
    if last and last.get("basis_not_yet_on_a_k1"):
        out["basis_from_last_year_not_yet_on_a_k1"] = {k: float(v) for k, v in last["basis_not_yet_on_a_k1"].items()}
    for key in ("vehicles", "section_179_items", "depreciation_assets"):
        if last and last.get(key):
            out[f"last_year_{key}"] = last[key]
    if last and last.get("reference"):
        out["last_year_reference_figures"] = {k: float(v) for k, v in last["reference"].items()}
    return intake.safe(out)


class ChecklistMarkInput(BaseModel):
    item_id: str = Field(description="An item id from get_checklist, e.g. 'hsa'")
    status: Literal["done", "not_this_year", "clear"] = Field(
        description="'done' or 'not_this_year' sets the user's own mark; 'clear' removes it")


@mcp.tool(**replaces("Save checklist answers"))
def update_checklist(
    last_year: PriorYearAnswers | None = None,
    marks: list[ChecklistMarkInput] | None = None,
    tax_year: int = SUPPORTED_TAX_YEAR,
) -> dict[str, Any]:
    """Save the user's answers to the quick questions about last year, and their own marks on checklist items.
    Only the answers you pass change (true, false, or null for "not sure"); others are kept. Answers decide which
    checklist items appear and never change a number on the return. Use the user's own answers; never guess.

    Example: {"last_year": {"w2_job": true, "rental": false}, "marks": [{"item_id": "hsa", "status": "not_this_year"}]}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    marks = [ChecklistMarkInput.model_validate(m) for m in marks or []]
    if isinstance(last_year, dict):
        last_year = PriorYearAnswers.model_validate(last_year)
    known = checklist.item_ids(tax_year)
    bad = sorted({m.item_id for m in marks or [] if m.item_id not in known})
    if bad:
        raise ValueError(f"Unknown checklist item id(s): {', '.join(bad)}. Valid ids: {', '.join(sorted(known))}.")
    if last_year is not None:
        merged = s.checklist.last_year.model_dump()
        merged.update({f: getattr(last_year, f) for f in last_year.model_fields_set})
        s.checklist.last_year = PriorYearAnswers(**merged)
    for m in marks or []:
        if m.status == "clear":
            s.checklist.marks.pop(m.item_id, None)
        else:
            s.checklist.marks[m.item_id] = ChecklistMark(m.status)
    save_state(s)
    return {"ok": True, "saved": "checklist answers", **checklist.build(s)}


@mcp.tool(**replaces("Update filing profile"))
def update_filing_profile(
    filing_status: FilingStatus | None = None,
    taxpayer_birth_year: int | None = None,
    spouse_birth_year: int | None = None,
    taxpayer_blind: bool | None = None,
    spouse_blind: bool | None = None,
    can_be_claimed_as_dependent: bool | None = None,
    lived_apart_from_spouse_all_year: bool | None = None,
    dependents: list[Dependent] | None = None,
    separated_last_six_months: bool | None = None,
    eitc_requirements_met: bool | None = None,
    tax_year: int = SUPPORTED_TAX_YEAR,
) -> dict[str, Any]:
    """Set filing status, birth years, blind flags and dependents. Only fields you pass are changed;
    passing `dependents` replaces the whole list (pass [] to record 'no dependents').

    `eitc_requirements_met`: set True only after the user confirms they (and a spouse) have Social Security numbers
    valid for work, were U.S. citizens or resident aliens all year, lived in the U.S. more than half the year,
    do not file Form 2555, are not someone else's qualifying child and have no IRS ban on the earned income credit.
    `filing_status` is a plain string: one of "single", "mfj", "mfs", "hoh", "qss".
    Example: {"filing_status": "single", "taxpayer_birth_year": 1985, "dependents": []}
    Example: {"filing_status": "mfj", "taxpayer_birth_year": 1980, "spouse_birth_year": 1982,
              "dependents": [{"name": "Sam", "birth_year": 2015}]}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    p = s.profile
    updates = {
        "filing_status": filing_status, "taxpayer_birth_year": taxpayer_birth_year,
        "spouse_birth_year": spouse_birth_year, "taxpayer_blind": taxpayer_blind, "spouse_blind": spouse_blind,
        "can_be_claimed_as_dependent": can_be_claimed_as_dependent,
        "lived_apart_from_spouse_all_year": lived_apart_from_spouse_all_year,
        "separated_last_six_months": separated_last_six_months, "eitc_requirements_met": eitc_requirements_met,
    }
    for k, v in updates.items():
        if v is not None:
            setattr(p, k, v)
    if dependents is not None:
        p.dependents = dependents
        p.dependents_confirmed = True
    return _saved(s, "profile")


@mcp.tool(**replaces("Add or replace a W-2"))
def upsert_w2(w2: W2Document, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace a W-2 (matched by `id`). Enter boxes exactly as printed; box 12 codes go in `box12`.

    Amounts may be numbers or numeric strings. `employer_name` is a nickname, never the real employer name.
    Example: {"w2": {"id": "w2-day-job", "employer_name": "day job", "box1_wages": 85000,
              "box2_federal_withheld": 9500, "box3_ss_wages": 85000, "box4_ss_withheld": 5270,
              "box5_medicare_wages": 85000, "box6_medicare_withheld": 1232.5,
              "box12": [{"code": "D", "amount": 6000}]}}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = s.upsert("w2s", w2)
    return _saved(s, f"W-2 {w2.id}", replaced)


@mcp.tool(**replaces("Add or replace 1099 forms"))
def upsert_1099(documents: list[Form1099], tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace one or more 1099-INT / 1099-DIV / 1099-B / 1099-NEC / 1099-R / SSA-1099 / 1099-G / 1099-K / 1099-MISC records (matched by `id`).
    For 1099-B, send one record per sale or per broker summary line. Set `basis_reported` (box 12), `digital_asset`
    for Form 1099-DA, and `reported_to_you` false for a sale with no broker form. `form_type` picks the record shape.
    Example: {"documents": [{"form_type": "1099-INT", "id": "int-bank", "payer": "bank", "box1_interest": 412},
              {"form_type": "1099-DIV", "id": "div-broker", "box1a_ordinary_dividends": 900,
               "box1b_qualified_dividends": 700}]}
    1099-R example (one record per form; `payer` is a nickname, never the payer's name or EIN):
    {"documents": [{"form_type": "1099-R", "id": "r-old-401k", "payer": "old 401k", "box1_gross_distribution": 12000,
               "box2a_taxable_amount": 12000, "box4_federal_withheld": 2400, "box7_codes": "1",
               "box7_ira_sep_simple": false, "early_exception_claimed": "no"}]}
    `early_exception_claimed` and `qcd_any` are "yes", "no" or "unknown" (the user's answer). With an exception,
    add `early_exception_amount` and the two-digit `early_exception_number` from the Form 5329 instructions.
    SSA-1099 example (no payer and never the claim number; ArcaTax works out the taxable part):
    {"documents": [{"form_type": "SSA-1099", "id": "ssa-me", "box3_benefits_paid": 24000, "box4_benefits_repaid": 0,
               "box5_net_benefits": 24000, "box6_voluntary_withheld": 2400,
               "includes_prior_year_lump_sum": "no"}]}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = [d.id for d in documents if s.upsert("forms_1099", d)]
    out = _saved(s, f"{len(documents)} 1099 record(s)")
    out["replaced_ids"] = replaced
    return out


@mcp.tool(**replaces("Add or replace a Schedule C business"))
def upsert_schedule_c(business: ScheduleCBusiness, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace a Schedule C business (matched by `id`): receipts, categorized expenses, home office, mileage.
    The 2026 mileage rate changed on July 1: ask for January-June and July-December business miles separately.

    Example: {"business": {"id": "sc-design", "name": "design work", "gross_receipts": 12000,
              "expenses": {"supplies": 300, "meals": 200},
              "vehicle": {"business_miles_h1": 1200, "business_miles_h2": 900}}}"""
    _check_year(tax_year)
    if business.vehicle.needs_split:
        return {"ok": False, "error": mileage_split_message(business)}
    s = load_state(tax_year)
    replaced = s.upsert("schedule_c", business)
    return _saved(s, f"Schedule C {business.id}", replaced)


@mcp.tool(**replaces("Add or replace an S corporation K-1"))
def upsert_k1_1120s(k1: ScheduleK1_1120S, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace an S-corporation Schedule K-1 (Form 1120-S): ordinary income, QBI, W-2 wages, UBIA, distributions.

    `entity_nickname` is a nickname, never the corporation's legal name.
    Example: {"k1": {"id": "k1-my-scorp", "entity_nickname": "my S corp", "ownership_pct": 100,
              "box1_ordinary_business_income": 40000, "w2_wages": 60000, "box16d_distributions": 20000}}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = s.upsert("k1_1120s", k1)
    return _saved(s, f"K-1 {k1.id}", replaced)


@mcp.tool(**replaces("Add or replace a partnership K-1"))
def upsert_k1_1065(k1: ScheduleK1_1065, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace a partner's Schedule K-1 (Form 1065), including an LLC taxed as a partnership. Copy the boxes as printed.
    `limited_partner` is item G. `basis_start_of_year` is the partner's own basis, never the item L capital account. Publicly
    traded partnerships and foreign items are not supported.
    Example: {"k1": {"id": "k1-my-llc", "entity_nickname": "my LLC", "box1_ordinary_business_income": 40000,
              "box14a_self_employment": 40000, "box19a_distributions": 20000, "w2_wages": 10000}}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = s.upsert("k1_1065", k1)
    return _saved(s, f"K-1 {k1.id}", replaced)


@mcp.tool(**replaces("Add or replace an estate or trust K-1"))
def upsert_k1_1041(k1: ScheduleK1_1041, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace a beneficiary's Schedule K-1 (Form 1041) from an estate or trust. Copy the boxes as printed.
    `entity_nickname` is a nickname, never the estate's or trust's legal name.
    Example: {"k1": {"id": "k1-family-trust", "entity_nickname": "family trust", "box1_interest": 500,
              "box4a_long_term_gain": 2000}}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = s.upsert("k1_1041", k1)
    return _saved(s, f"K-1 {k1.id}", replaced)


@mcp.tool(**replaces("Add or replace a farm"))
def upsert_schedule_f(farm: ScheduleFFarm, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace a farm (Schedule F, cash method), matched by `id`. For a farm the filer works themselves; cash
    rent from farm land goes on `upsert_schedule_e`.
    Example: {"farm": {"id": "farm-1", "name": "home farm", "principal_activity": "corn", "raised_sales": 90000,
              "expenses": {"seeds_and_plants": 12000, "feed": 0}}}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = s.upsert("schedule_f", farm)
    return _saved(s, f"farm {farm.id}", replaced)


@mcp.tool(**replaces("Add or replace a rental property"))
def upsert_schedule_e(rental: ScheduleERental, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add or replace a Schedule E rental property (matched by `id`).

    Example: {"rental": {"id": "rent-condo", "property_description": "condo", "rents_received": 18000}}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    replaced = s.upsert("schedule_e", rental)
    return _saved(s, f"Schedule E {rental.id}", replaced)


@mcp.tool(**replaces("Update deductions, payments and other income"))
def update_other_inputs(
    itemized: ItemizedDeductions | None = None,
    adjustments: Adjustments | None = None,
    payments: Payments | None = None,
    other_income: OtherIncome | None = None,
    carryovers: CapitalLossCarryovers | None = None,
    hsa: list[HSAAccount] | None = None,
    dependent_care: DependentCare | None = None,
    education: Education | None = None,
    retirement_savings: RetirementSavings | None = None,
    marketplace: Marketplace | None = None,
    home_sale: HomeSale | None = None,
    foreign_earned_income: list[ForeignEarnedIncome] | None = None,
    foreign_tax: ForeignTax | None = None,
    household_employer: HouseholdEmployer | None = None,
    wages_without_withholding: list[UncollectedWages] | None = None,
    ira_basis: list[IRABasis] | None = None,
    canceled_debts: list[CanceledDebt] | None = None,
    adoptions: list[Adoption] | None = None,
    ev_charger: EVCharger | None = None,
    new_deductions: NewDeductions | None = None,
    tax_facts: TaxFacts | None = None,
    filed_return: FiledReturn | None = None,
    tax_year: int = SUPPORTED_TAX_YEAR,
) -> dict[str, Any]:
    """Set itemized deductions, Schedule 1 adjustments, estimated payments, other income, or capital-loss
    carryovers, Health Savings Accounts (`hsa`, one record per person; pass [] to remove), or child and dependent
    care expenses (`dependent_care`; an empty persons list records that there were none), education expenses
    (`education`, for Form 8863), or the saver's credit answers (`retirement_savings`, for Form 8880), or Marketplace health coverage from Form 1095-A (`marketplace`, for
    Form 8962), the sale of your main home (`home_sale`), tips, overtime and car loan interest (`new_deductions`,
    Schedule 1-A; never enter these as adjustments), incentive stock options and private activity bond interest
    (`tax_facts`), pay earned abroad (`foreign_earned_income`, Form 2555; [] removes it), foreign-source income and tax
    (`foreign_tax`, Form 1116), household employees (`household_employer`), tips or pay with no payroll tax
    (`wages_without_withholding`), IRA after-tax basis (`ira_basis`), 1099-C (`canceled_debts`), `adoptions`,
    `ev_charger`, or the return as originally filed (`filed_return`, to compare for Form 1040-X). Each section you
    pass REPLACES that section; sections you omit are untouched.

    Example: {"payments": {"estimated_tax_payments": 4000}}
    Example: {"hsa": [{"owner": "taxpayer", "months_family": 12, "your_contributions": 3000}]}"""
    _check_year(tax_year)
    s = load_state(tax_year)
    if itemized is not None:
        s.itemized = itemized
    if adjustments is not None:
        s.adjustments = adjustments
    if payments is not None:
        s.payments = payments
    if other_income is not None:
        s.other_income = other_income
    if carryovers is not None:
        s.carryovers = carryovers
    if new_deductions is not None:
        s.new_deductions = new_deductions
    if tax_facts is not None:
        s.tax_facts = tax_facts
    if filed_return is not None:
        s.filed_return = filed_return
    if dependent_care is not None:
        s.dependent_care = dependent_care
    if marketplace is not None:
        s.marketplace = marketplace
    if home_sale is not None:
        s.home_sale = home_sale
    if foreign_earned_income is not None:
        s.foreign_earned_income = [ForeignEarnedIncome.model_validate(x) for x in foreign_earned_income]
    if foreign_tax is not None:
        s.foreign_tax = foreign_tax
    if household_employer is not None:
        s.household_employer = household_employer
    if wages_without_withholding is not None:
        s.wages_without_withholding = [UncollectedWages.model_validate(x) for x in wages_without_withholding]
    if ira_basis is not None:
        s.ira_basis = [IRABasis.model_validate(x) for x in ira_basis]
    if canceled_debts is not None:
        s.canceled_debts = [CanceledDebt.model_validate(x) for x in canceled_debts]
    if adoptions is not None:
        s.adoptions = [Adoption.model_validate(x) for x in adoptions]
    if ev_charger is not None:
        s.ev_charger = ev_charger
    if education is not None:
        s.education = education
    if retirement_savings is not None:
        s.retirement_savings = retirement_savings
    if hsa is not None:
        s.hsa = [HSAAccount.model_validate(a) for a in hsa]
    return _saved(s, "other inputs")


@mcp.tool(**replaces("Remove a saved document"))
def remove_document(document_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Delete a W-2, 1099, Schedule C, Schedule E or K-1 record by id. An import's record_id (intake-...) removes
    every record saved from that file. Confirm with the user first."""
    _check_year(tax_year)
    s = load_state(tax_year)
    imported = [f.id for f in s.forms_1099
                if document_id.startswith("intake-") and f.id.startswith(f"{document_id}-")]
    for rid in imported:
        s.remove(rid)
    if not s.remove(document_id) and not imported:
        return {"ok": False, "error": f"No document with id '{document_id}'."}
    return _saved(s, f"removed {document_id}")


@mcp.tool(**reads("Calculate Form 1040"))
def calculate_1040_return(tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Run the deterministic engine. Returns every Form 1040 line, supporting schedules, warnings, open
    questions and a ready-to-show Markdown audit table. This is the ONLY source of tax numbers."""
    _check_year(tax_year)
    s = load_state(tax_year)
    try:
        result = compute_return(s)
    except IncompleteReturnError as exc:
        return {"ok": False, "error": str(exc), "open_questions": get_missing_or_clarifying_questions(s)}
    return to_jsonable({
        "ok": True, "result": result, "audit_table_markdown": render_audit_markdown(result),
        "open_questions": get_missing_or_clarifying_questions(s, result),
    })


@mcp.tool(**reads("List state returns"))
def list_state_returns(state: str | None = None, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """List the states ArcaTax can compute. Pass a two-letter `state` to get the questions that state's return asks."""
    _check_year(tax_year)
    if state is None:
        return {"ok": True, "states": state_engine.available_states(tax_year)}
    try:
        return {"ok": True, **state_engine.describe_state(state, tax_year)}
    except IncompleteReturnError as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool(**replaces("Update state return inputs"))
def update_state_inputs(state: str, inputs: StateInputs, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Set one state's residency, withholding, estimated payments and answers. REPLACES that state's inputs.

    Example: {"state": "CA", "inputs": {"withholding": 4200, "answers": {"renter": true}}}"""
    _check_year(tax_year)
    code = state.upper()
    if code not in state_engine.available_states(tax_year):
        return {"ok": False, "error": f"No {tax_year} rules for '{state}'."}
    s = load_state(tax_year)
    s.states = {**s.states, code: StateInputs.model_validate(inputs)}
    return _saved(s, f"{code} inputs")


@mcp.tool(**reads("Calculate state return"))
def calculate_state_return(state: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Run the deterministic state engine for a full-year resident. This is the ONLY source of state tax numbers.
    Always show the warnings. export_filing_packet fills the state's form where it can. ArcaTax does not e-file
    state returns."""
    _check_year(tax_year)
    s = load_state(tax_year)
    try:
        return to_jsonable({"ok": True, "result": state_engine.compute_state_return(s, state)})
    except IncompleteReturnError as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool(**reads("Show filing guide"))
def get_filing_guide(tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Return the computed return as a form-by-form, line-by-line entry guide in the order to add forms in the
    IRS's Free File Fillable Forms (or any tax software), with check figures to compare against that software's
    totals. ArcaTax does NOT e-file: say so, and present the 'markdown' field to the user as-is."""
    _check_year(tax_year)
    s = load_state(tax_year)
    try:
        result = compute_return(s)
    except IncompleteReturnError as exc:
        return {"ok": False, "error": str(exc), "open_questions": get_missing_or_clarifying_questions(s)}
    guide = build_guide(s, result, load_rules(tax_year))
    mark_guide(guide, readiness(needed_forms(s, result), tax_year))
    return to_jsonable({"ok": True, **guide})


@mcp.tool(**replaces("Export draft PDF and TXF", open_world=True))
def export_filing_packet(tax_year: int = SUPPORTED_TAX_YEAR, download_blank_form: bool = False,
                         extension: bool = False) -> dict[str, Any]:
    """Recalculate, then write returns/2026_Form1040_Draft.pdf (the official IRS form with numbers only; for
    printing and mailing), Schedules 1, 1-A, 2, 3, A, B, C, D, E, EIC, SE and 8812 and Forms 2441, 4562, 5329, 7203, 8582, 8863, 8880, 8889, 8949, 8959, 8960, 8962, 8995 and 8995-A when the return needs them, and returns/2026_return.txf. Uses the
    blank form bundled with ArcaTax. If none exists for the year yet, the PDF is skipped with an explanation; only if the user explicitly agrees may you retry with
    download_blank_form=true, which downloads the blank forms from irs.gov and, for a state with saved inputs, from
    that state's own site (no tax data is sent). Show each state's 'not_filled' reasons. Also fills, under 'payment_forms',
    Form 1040-V when money is owed, the January 2027 Form 1040-ES voucher while it can still be paid, Form 1040-X when the
    originally filed figures are saved, and Form 4868 when `extension` is true."""
    _check_year(tax_year)
    s = load_state(tax_year)
    try:
        result = compute_return(s)
    except IncompleteReturnError as exc:
        return {"ok": False, "error": str(exc), "open_questions": get_missing_or_clarifying_questions(s)}
    out: dict[str, Any] = {"ok": True}
    try:
        out["pdf"] = fill_form_1040(result, year=tax_year, download=download_blank_form)
    except Exception as exc:  # network / template / field-map problems must not block the TXF export
        out["pdf"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        out["schedules"] = fill_schedules(s, result, download=download_blank_form)
    except Exception as exc:
        out["schedules"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        out["payment_forms"] = fill_admin_forms(s, result, download=download_blank_form, extension=extension)
    except Exception as exc:
        out["payment_forms"] = {"error": f"{type(exc).__name__}: {exc}"}
    untested = out["pdf"].pop("untested", []) + out["schedules"].pop("untested", [])
    ready = readiness(needed_forms(s, result), tax_year, untested)
    if not ready["filing_ready"]:
        written = ([out["pdf"]["path"]] if "path" in out["pdf"] else []) + out["schedules"].get("files", [])
        for path in written:
            stamp(path)
    out.update(ready)
    out["txf"] = export_txf(s)
    states = []
    for code in sorted(s.states):
        try:
            computed = state_engine.compute_state_return(s, code, result)
        except IncompleteReturnError as exc:
            states.append({"state": code, "files": [], "not_filled": [str(exc)]})
            continue
        states.append(fill_state_return(computed, tax_year, download=download_blank_form))
    if states:
        out["states"] = states
    out["notice"] = ("DRAFT for your review. Add name, SSN, address and signature yourself. ArcaTax does not "
                     "e-file and is not tax advice; have a qualified preparer review before filing.")
    return hide_home(to_jsonable(out))


@mcp.tool(**adds("Choose tax documents folder"))
def set_intake_folder(path: str) -> dict[str, Any]:
    """Choose the folder (inside the user's home folder) where they keep their tax documents. Default:
    ~/ArcaTax/tax_docs. The user puts W-2 / 1099 PDFs or photos, and brokerage sales CSV files, there; they must NOT upload documents into the chat."""
    return intake.safe_call(intake.set_folder, path)


@mcp.tool(**adds("List tax documents"))
def scan_intake_folder() -> dict[str, Any]:
    """List documents in the intake folder as opaque doc_ids with a guessed form type. File names are never shown."""
    return intake.safe_call(intake.scan)


@mcp.tool(**adds("Read a tax document"))
def extract_document(doc_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Read one W-2, 1099-INT/DIV/NEC/R/G/K/MISC, SSA-1099, 1098, 1098-T, 1095-A, Schedule K-1 (1120-S or 1065), consolidated brokerage statement, or brokerage / crypto sales CSV
    locally (PDF text layer; local OCR only if installed). Returns ONLY box labels, counts and amounts, held as PENDING (not in the return). If status is 'could_not_read', do not guess:
    tell the user to type the values and use the upsert_* tools. After the user checks the amounts, call
    confirm_extraction."""
    _check_year(tax_year)
    return intake.safe_call(intake.extract, doc_id, tax_year)


@mcp.tool(**replaces("Save confirmed document amounts", idempotent=False))
def confirm_extraction(doc_id: str, confirmed_by_user: bool = False, owner: Owner = Owner.TAXPAYER,
                       alias: str | None = None, corrections: dict[str, float] | None = None,
                       answers: dict[str, bool | str | float] | None = None, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save a pending extraction into the return. Pass confirmed_by_user=true ONLY after the user has compared
    each amount to their form and said it is correct. `corrections` maps a box key (e.g. 'box1_wages') to the
    amount the user says is right. `alias` is a short nickname the user chooses (e.g. 'day job'), not a real name.
    `answers` holds the user's own answers to the items in answers_needed: for a sales CSV reported_to_you,
    basis_reported, digital_asset (true/false); 1099-R box7_codes (text) and box7_ira_sep_simple (true/false);
    SSA-1099 includes_prior_year_lump_sum ("yes"/"no"/"unknown"); 1099-K received_for; K-1
    material_participation and limited_partner (true/false) plus the optional basis and 199A figures next_step names.

    Example: {"doc_id": "d1", "confirmed_by_user": true, "alias": "day job", "corrections": {"box1_wages": 85000}}"""
    _check_year(tax_year)
    if not confirmed_by_user:
        return {"ok": False, "status": "needs_user_confirmation",
                "message": "Show the amounts to the user and get their explicit OK first."}

    def _do() -> dict[str, Any]:
        pend = intake.load_pending(doc_id)
        if pend is not None and pend.get("form") in ("broker_csv", "composite"):
            return _confirm_brokerage(pend, doc_id, owner, alias, corrections or {}, answers or {}, tax_year)
        if pend is not None and str(pend.get("form", "")).startswith("K-1 "):
            return _confirm_k1_pdf(pend, doc_id, owner, alias, corrections or {}, answers or {}, tax_year)
        if pend is None or "boxes" not in pend:
            return {"ok": False, "status": "error", "message": "No pending extraction for that document."}
        form, boxes = pend["form"], {k: Decimal(v) for k, v in pend["boxes"].items()}
        for k, v in (corrections or {}).items():
            if k not in boxes:
                return {"ok": False, "status": "error", "message": f"'{k}' is not a box of this form."}
            boxes[k] = Decimal(str(v))
        nick = alias.strip()[:40] if alias and not label_problem(alias) else None
        rid = f"intake-{doc_id}"
        wanted = intake.ANSWERS_NEEDED.get(form, [])
        given = {k: v for k, v in (answers or {}).items() if k in wanted}
        if missing := [k for k in wanted if k not in given]:
            return {"ok": False, "status": "needs_answers", "answers_needed": missing,
                    "message": "Ask the user these and pass them in `answers`. Do not guess."}
        s = load_state(tax_year)
        if form == "W-2":
            doc: Any = W2Document(id=rid, owner=owner, employer_name=nick or "W-2", **boxes)
            s.upsert("w2s", doc)
        else:
            cls = {"1099-INT": Form1099INT, "1099-DIV": Form1099DIV, "1099-NEC": Form1099NEC, "1099-R": Form1099R,
                   "SSA-1099": FormSSA1099, "1099-G": Form1099G, "1099-K": Form1099K, "1099-MISC": Form1099MISC}[form]
            label = {} if form == "SSA-1099" else {"payer": nick or form}
            doc = cls(id=rid, owner=owner, **label, **boxes, **given)
            s.upsert("forms_1099", doc)
        problem = consistency_problem(form, boxes)
        save_state(s)
        intake.mark_saved(doc_id, rid)
        out = {"ok": True, "status": "saved", "form": form, "record_id": rid, "document_counts": _counts(s),
               "next_questions": get_missing_or_clarifying_questions(s)[:5]}
        if problem:
            out["warning"] = f"After your corrections: {problem}. Saved as you instructed; please double-check."
        return out

    return intake.safe_call(_do)


K1_EXTRA = {
    "1120-S": {"material_participation", "stock_basis_start_of_year", "stock_contributions", "w2_wages", "ubia",
               "is_sstb", "qbi_override", "qbi_from_rentals", "ownership_pct"},
    "1065": {"material_participation", "limited_partner", "rental_active_participation", "basis_start_of_year",
             "cash_contributed", "liabilities_beginning", "liabilities_end", "nonrecourse_end", "w2_wages", "ubia",
             "is_sstb", "qbi_override", "qbi_from_rentals"},
}


def _confirm_k1_pdf(pend: dict[str, Any], doc_id: str, owner: Owner, alias: str | None,
                    corrections: dict[str, float], answers: dict[str, Any], tax_year: int) -> dict[str, Any]:
    form = pend["form"].split()[-1]
    boxes = {k: Decimal(v) for k, v in pend["boxes"].items()}
    cls, collection = ((ScheduleK1_1120S, "k1_1120s") if form == "1120-S" else (ScheduleK1_1065, "k1_1065"))
    for key, value in corrections.items():
        if not key.startswith("box") or key not in cls.model_fields:
            return {"ok": False, "status": "error", "message": f"'{key}' is not a box of this form."}
        boxes[key] = Decimal(str(value))
    if missing := [k for k in intake.K1_ANSWERS[form] if k not in answers]:
        return {"ok": False, "status": "needs_answers", "answers_needed": missing,
                "message": "Ask the user these and pass them in `answers`. Do not guess."}
    if unknown := sorted(set(answers) - K1_EXTRA[form]):
        return {"ok": False, "status": "error", "message": f"Not an answer for this form: {', '.join(unknown)}."}
    nick = alias.strip()[:40] if alias and not label_problem(alias) else ""
    rid = f"intake-{doc_id}"
    s = load_state(tax_year)
    given = {k: Decimal(str(v)) if not isinstance(v, (bool, str)) else v for k, v in answers.items()}
    s.upsert(collection, cls(id=rid, owner=owner, entity_nickname=nick, **boxes, **given))
    save_state(s)
    intake.mark_saved(doc_id, rid)
    out = {"ok": True, "status": "saved", "record_id": rid, "document_counts": _counts(s),
           "next_questions": get_missing_or_clarifying_questions(s)[:5]}
    if pend.get("cannot_be_imported"):
        out["not_on_the_return"] = pend["cannot_be_imported"]
    others = len(getattr(s, collection)) - 1
    if others:
        out["warning"] = (f"{others} other K-1 record(s) of this kind are on the return. Make sure this one was not "
                          "already typed or imported (remove_document removes a duplicate).")
    return out


def _confirm_brokerage(pend: dict[str, Any], doc_id: str, owner: Owner, alias: str | None,
                       corrections: dict[str, float], answers: dict[str, bool], tax_year: int) -> dict[str, Any]:
    """Save a sales CSV or a consolidated statement, replacing anything saved earlier from the same file."""
    nick = alias.strip()[:40] if alias and not label_problem(alias) else None
    rid = f"intake-{doc_id}"
    docs: list[Any] = []
    if pend["form"] == "broker_csv":
        if corrections:
            return {"ok": False, "status": "error",
                    "message": "Sales cannot be corrected here. Fix the file and read it again, or save and then change "
                               "single records with upsert_1099."}
        missing = [q for q in broker_import.questions(pend["rows"], pend["crypto"]) if q not in answers]
        if missing:
            return {"ok": False, "status": "needs_answers", "answers_needed": missing,
                    "message": "Ask the user these and pass them in `answers`. Do not guess."}
        sales = broker_import.records(pend["rows"], answers, rid)
    else:
        parts = {form: {k: Decimal(v) for k, v in boxes.items()} for form, boxes in pend["parts"].items()}
        for key, value in corrections.items():
            form, _, box = key.partition(":")
            if box not in parts.get(form, {}):
                return {"ok": False, "status": "error", "message": f"'{key}' is not a box that was read."}
            parts[form][box] = Decimal(str(value))
        for form, boxes in parts.items():
            cls, suffix = {"1099-INT": (Form1099INT, "int"), "1099-DIV": (Form1099DIV, "div")}[form]
            docs.append(cls(id=f"{rid}-{suffix}", owner=owner, payer=nick or form, **boxes))
        sales = [{**row, "id": f"{rid}-{n}"} for n, row in enumerate(pend["sales"], 1)]
    docs += [Form1099B(owner=owner, **row) for row in sales]
    s = load_state(tax_year)
    s.forms_1099 = [f for f in s.forms_1099 if not f.id.startswith(f"{rid}-")] + docs
    save_state(s)
    intake.mark_saved(doc_id, rid)
    out = {"ok": True, "status": "saved", "record_id": rid, "records_saved": len(docs),
           "document_counts": _counts(s), "next_questions": get_missing_or_clarifying_questions(s)[:5]}
    earlier = sum(isinstance(f, Form1099B) and not f.id.startswith(f"{rid}-") for f in s.forms_1099)
    if sales and earlier:
        out["warning"] = (f"{earlier} other sale records are already on the return. Make sure none of them are the "
                          "same sales as this file (remove_document removes a whole import by its record_id).")
    return out


@mcp.tool(**adds("Read last year's return"))
def read_prior_year_return(doc_id: str) -> dict[str, Any]:
    """Read the user's 2025 Form 1040 package, or their 2025 IRS tax return or wage and income transcript, locally
    (scan_intake_folder shows each as 'prior_year_1040'). If they do not have the return, get_checklist gives the
    steps to download a transcript. Returns
    ONLY form names, check boxes, fixed words and amounts, held as PENDING: filing status, each dependent's
    relationship and boxes (never names or SSNs), Schedule C businesses by activity code, AGI and total tax, the
    capital loss carryover into 2026, the overpayment applied to 2026 (federal and state), S corporation stock basis
    from Form 7203, and partnership basis only if the return has a basis worksheet. A state return is read from the
    same PDF or its own. Anything it could not read is listed for you to ask. After the user checks, call
    confirm_prior_year."""
    return intake.safe_call(prior_year.read, doc_id)


@mcp.tool(**replaces("Save confirmed figures from last year"))
def confirm_prior_year(doc_id: str, confirmed_by_user: bool = False, corrections: dict[str, float] | None = None,
                       basis_for_k1: dict[str, str] | None = None, replace_existing: bool = False,
                       filing_status_2026: FilingStatus | None = None,
                       dependents: dict[str, prior_year.CarriedDependent | None] | None = None,
                       businesses: dict[str, prior_year.CarriedBusiness] | None = None,
                       tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save figures from read_prior_year_return. Pass confirmed_by_user=true ONLY after the user has compared them
    to their return. `corrections` maps a figure's key to the amount the user says is right. `basis_for_k1` maps a
    basis key to the id of a K-1 already saved for 2026, as the user assigns them.

    Ask before filling these; never guess. `filing_status_2026`: only if it differs from last year or could not be
    read. `dependents`: key from dependents_2025 -> {"birth_year", "months_lived_with_you",
    "has_valid_ssn"}, all from the user, if still claimed for 2026, or null if not.
    `businesses`: key from businesses_2025 -> {"name": nickname} only for a business still operating.

    Example: {"doc_id": "d1", "confirmed_by_user": true, "basis_for_k1": {"s_corp_1": "a1b2c3"},
    "corrections": {"carryover_long": 4200}, "dependents": {"dependent_1": {"birth_year": 2015, "months_lived_with_you": 12, "has_valid_ssn": true}},
    "businesses": {"business_1": {"name": "design work"}}}"""
    _check_year(tax_year)
    if not confirmed_by_user:
        return {"ok": False, "status": "needs_user_confirmation",
                "message": "Show the figures to the user and get their explicit OK first."}

    def _do() -> dict[str, Any]:
        s = load_state(tax_year)
        deps = None if dependents is None else {
            k: None if v is None else prior_year.CarriedDependent.model_validate(v) for k, v in dependents.items()}
        shops = None if businesses is None else {
            k: prior_year.CarriedBusiness.model_validate(v) for k, v in businesses.items()}
        out = prior_year.confirm(s, doc_id, corrections, basis_for_k1, replace_existing,
                                 filing_status_2026, deps, shops)
        if not out["ok"]:
            return out
        save_state(s)
        prior_year.finish(doc_id, out.pop("summary"))
        return {**out, "next_questions": get_missing_or_clarifying_questions(s)[:5]}

    return intake.safe_call(_do)


@mcp.tool(**replaces("Discard a pending document"))
def discard_pending(doc_id: str) -> dict[str, Any]:
    """Throw away a pending extraction the user rejected. Nothing was ever added to the return."""
    return intake.safe_call(intake.discard, doc_id)


@mcp.tool(**reads("List K-1s ready to import"))
def list_k1_handoffs(tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """List the Schedule K-1s the user finished in an ArcaTax business return on this computer and can import here.
    Shows nicknames and dates only, newest version of each K-1."""
    _check_year(tax_year)
    s = load_state(tax_year)
    return intake.safe({"ok": True, "k1s": [
        {**k1_import.summary(h), "already_imported": s.k1_imports.get(rid) == h.handoff_id}
        for rid, h in newest_by_record(tax_year).items()]})


@mcp.tool(**replaces("Preview a K-1 before importing"))
def stage_k1_handoff(handoff_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Show one finished K-1: the amounts that will be imported and the ones that cannot be. Nothing is added to the
    return yet. Show every amount to the user, then call confirm_k1_handoff (or discard_pending with this id)."""
    _check_year(tax_year)
    return intake.safe(to_jsonable(k1_import.stage(handoff_id, tax_year)))


@mcp.tool(**replaces("Import a confirmed K-1"))
def confirm_k1_handoff(handoff_id: str, materially_participates: bool, confirmed_by_user: bool = False,
                       owner: Owner = Owner.TAXPAYER, stock_basis_start_of_year: float | None = None,
                       partnership_basis_start_of_year: float | None = None,
                       actively_participates_in_rental: bool | None = None,
                       replace_record_id: str | None = None, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save a staged K-1 into the personal return. Pass confirmed_by_user=true ONLY after the user has checked the
    amounts. `materially_participates` is the user's own answer. Importing a newer version replaces the old one and keeps
    the basis unless a new one is given. Give the basis that fits the K-1: stock basis for an S corporation, or the partner's
    own basis in a partnership (share of debts included, not the item L capital account). `replace_record_id` is a K-1 typed by hand that the user wants replaced."""
    _check_year(tax_year)
    if not confirmed_by_user:
        return {"ok": False, "status": "needs_user_confirmation",
                "message": "Show the amounts to the user and get their explicit OK first."}
    s = load_state(tax_year)
    given = [v for v in (stock_basis_start_of_year, partnership_basis_start_of_year) if v is not None]
    if len(given) > 1 or any(v < 0 for v in given):
        return {"ok": False, "status": "error", "message": "Give one basis, zero or more: stock basis for an S corporation or "
                                                           "the partner's basis for a partnership."}
    basis = Decimal(str(given[0])) if given else None
    out = k1_import.confirm(s, handoff_id, materially_participates, owner, basis, replace_record_id,
                            actively_participates_in_rental)
    if out["ok"]:
        out = {**_saved(s, "K-1 from the business return"), **out}
        intake.discard(handoff_id)
    return intake.safe(to_jsonable(out))


@mcp.tool(**replaces("Delete saved ArcaTax data"))
def purge_all_data(confirmation: str = "") -> dict[str, Any]:
    """PERMANENTLY delete saved ArcaTax data from this computer. Destructive and irreversible. Call it first WITHOUT
    `confirmation` to get a preview, tell the user exactly what each choice deletes, and pass `confirmation` only if
    the user themselves types one of these exact phrases in chat:
    'DELETE ARCATAX PERSONAL DATA' deletes the personal return, pending extractions, snapshots and exports;
    'DELETE ALL ARCATAX DATA' deletes that AND any business-return data.
    Never fill in a phrase on the user's behalf. Original documents (tax_docs, business_docs) are never touched."""
    scope = scope_for_phrase(confirmation, ("personal", "all"))
    if scope is None:
        return {"ok": False, "deleted": False,
                "preview": purge_preview("all"),   # personal counts and business counts, listed separately
                "how_to_confirm": (f"Ask the user to type exactly {PURGE_PHRASES['personal']!r} (personal return "
                                   f"only) or {PURGE_PHRASES['all']!r} (personal and business data).")}
    return {"ok": True, "deleted": True, **purge(scope),
            "note": "Normal file deletion, not a forensic wipe. Your original tax documents were not touched."}


@mcp.tool(**reads("Draft feedback to send yourself"))
def draft_feedback(kind: Literal["problem", "idea", "question"], summary: str, details: str) -> dict[str, Any]:
    """Draft an email to the ArcaTax publisher when the user wants to report a problem, ask for something or ask a
    question. Nothing is sent: the user reviews the draft and sends it themselves. Describe the problem in general
    words. Never include names, ID numbers, amounts or anything copied from a return or document. Covers the
    personal and business returns."""
    return feedback.draft(kind, summary, details)


inline_all_tool_schemas(mcp)   # after every @mcp.tool above: publish schemas without $ref/$defs


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
