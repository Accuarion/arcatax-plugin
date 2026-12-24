"""Optional intake checklist: what to gather next, built from rules/<year>/checklist.yaml and the saved return.

It is advice, never a gate: no tool checks it, and the user can work in any order. Status is a pure function of the
saved return (documents on file, the user's answers about last year, and their own marks), so it is current on every
call. Nothing here changes a number on the return, and nothing in the output comes from a document: titles, notes and
questions are fixed text from the YAML, plus counts.

Conditions are tri-state (yes / no / unknown), the same rule the discovery layer uses: a fact that is not known yet
gives "unknown", never "no". Only "no" hides an item.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Any

import yaml

from ..core.paths import checklist_path
from .schema import ChecklistMark, PriorYearAnswers, ScheduleCBusiness, TaxReturnState

YES, NO, UNKNOWN = "yes", "no", "unknown"
OPS = ("eq", "gte", "gt")
STATUSES = ("to_do", "maybe", "done", "not_this_year")
COUNTED_1099 = ("1099-INT", "1099-DIV", "1099-B", "1099-NEC", "1099-R", "SSA-1099")


@lru_cache(maxsize=4)
def load_checklist(year: int) -> dict[str, Any]:
    data = yaml.safe_load(checklist_path(year).read_text(encoding="utf-8"))
    if data.get("tax_year") != year:
        raise ValueError(f"checklist.yaml is for {data.get('tax_year')}, not {year}")
    return data


def item_ids(year: int) -> set[str]:
    return {i["id"] for i in load_checklist(year)["items"]}


def _has_figures(business: ScheduleCBusiness, state: TaxReturnState) -> bool:
    """False for a business that only has its name and carryovers, as one set up from last year's return does."""
    amounts = (business.gross_receipts, business.other_income, business.cost_of_goods_sold,
               business.returns_and_allowances, business.vehicle.total_miles,
               *(getattr(business.expenses, f) for f in type(business.expenses).model_fields))
    return any(amounts) or any(f.form_type in ("1099-NEC", "1099-K")
                               and getattr(f, "business_id", None) == business.id for f in state.forms_1099)


def facts(state: TaxReturnState) -> dict[str, Any]:
    """The closed vocabulary the YAML may refer to. A value of None means "not known yet"."""
    p = state.profile
    last = state.checklist.last_year
    out: dict[str, Any] = {
        "profile.complete": bool(p.filing_status is not None and p.taxpayer_birth_year is not None
                                 and (not p.has_spouse or p.spouse_birth_year is not None)
                                 and (p.dependents_confirmed or bool(p.dependents))),
        "last_year.unanswered": sum(1 for f in PriorYearAnswers.model_fields if getattr(last, f) is None),
        "count.w2": len(state.w2s),
        "count.schedule_c": len(state.schedule_c),
        "count.schedule_c_with_figures": sum(1 for b in state.schedule_c if _has_figures(b, state)),
        "count.schedule_e": len(state.schedule_e),
        "count.k1_1120s": len(state.k1_1120s),
        "count.k1_1065": len(state.k1_1065),
        "count.hsa": len(state.hsa),
        "itemized.present": state.itemized is not None,
        "amount.capital_loss_carryover": state.carryovers.short_term + state.carryovers.long_term,
        "amount.ira_pension_taxable": state.other_income.ira_pension_taxable,
        "amount.social_security_taxable": state.other_income.social_security_taxable,
        "amount.estimated_or_applied": (state.payments.estimated_tax_payments
                                        + state.payments.prior_year_overpayment_applied),
        "amount.hsa_deduction": state.adjustments.hsa_deduction,
    }
    for form in COUNTED_1099:
        key = "count." + form.lower().replace("-", "_")
        out[key] = sum(1 for f in state.forms_1099 if f.form_type == form)
    for f in PriorYearAnswers.model_fields:
        out[f"last_year.{f}"] = getattr(last, f)
    return out


def _leaf(cond: dict[str, Any], known: dict[str, Any]) -> str:
    value = known[cond["fact"]]
    if value is None:
        return UNKNOWN
    (op,) = [o for o in OPS if o in cond]
    target = cond[op]
    if op == "eq":
        ok = value == target
    else:
        v, t = Decimal(str(value)), Decimal(str(target))
        ok = v >= t if op == "gte" else v > t
    return YES if ok else NO


def evaluate(cond: Any, known: dict[str, Any]) -> str:
    if cond == "always":
        return YES
    if cond == "never":
        return NO
    if "all" in cond:
        parts = [evaluate(c, known) for c in cond["all"]]
        return NO if NO in parts else UNKNOWN if UNKNOWN in parts else YES
    if "any" in cond:
        parts = [evaluate(c, known) for c in cond["any"]]
        return YES if YES in parts else UNKNOWN if UNKNOWN in parts else NO
    return _leaf(cond, known)


def build(state: TaxReturnState) -> dict[str, Any]:
    data = load_checklist(state.tax_year)
    known = facts(state)
    marks = state.checklist.marks
    items: list[dict[str, Any]] = []
    hidden = 0
    for item in data["items"]:
        iid = item["id"]
        if evaluate(item["done"], known) == YES:
            status = "done"
        elif marks.get(iid) == ChecklistMark.DONE:
            status = "done"
        elif marks.get(iid) == ChecklistMark.NOT_THIS_YEAR:
            status = "not_this_year"
        else:
            applies = evaluate(item["applies"], known)
            if applies == NO:
                hidden += 1
                continue
            status = "to_do" if applies == YES else "maybe"
        entry = {"id": iid, "title": item["title"], "status": status, "why": item["why"],
                 "gather": list(item.get("gather", [])), "tools": list(item.get("tools", []))}
        if item.get("note"):
            entry["note"] = item["note"]
        items.append(entry)
    summary = {s: sum(1 for i in items if i["status"] == s) for s in STATUSES}
    summary["not_applicable"] = hidden
    prior_open = any(i["id"] == "prior_year" and i["status"] in ("to_do", "maybe") for i in items)
    last = state.checklist.last_year
    quick = [{"id": q["id"], "question": q["question"]} for q in data["last_year"]
             if getattr(last, q["id"]) is None] if prior_open else []
    return {
        "tax_year": state.tax_year,
        "how_to_use": ("Optional, in any order: every tool works without this list. Suggest the next to_do item, "
                       "but follow the user. 'maybe' items depend on last year's answers. Last year's answers only "
                       "decide which items appear; they never change a number on the return."),
        "summary": summary,
        "items": items,
        "last_year_questions": quick,
        "how_to_answer": ("Save answers with update_checklist, e.g. {\"last_year\": {\"rental\": false, "
                          "\"w2_job\": true}}. Mark an item with {\"marks\": [{\"item_id\": \"hsa\", "
                          "\"status\": \"not_this_year\"}]}."),
    }


def summary_line(state: TaxReturnState) -> dict[str, Any]:
    s = build(state)["summary"]
    return {**s, "see": "get_checklist (optional, any order)"}
