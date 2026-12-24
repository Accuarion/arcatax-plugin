"""Deterministic state income tax calculator. The math comes from rules/<year>/states/<xx>.yaml; this module only
builds the names a formula can see, evaluates the lines in order and nets payments against the tax.

Full-year residents only. Anything a rules file cannot compute is listed there as unsupported (refused) or as a
warning, never guessed.
"""

from __future__ import annotations

import importlib
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ..core.paths import rules_path
from ..personal.engine import (
    IncompleteReturnError,
    _deep_dec,
    bracket_tax,
    compute_return,
    marginal_rate,
    pos,
    rnd,
)
from ..personal.schema import FilingStatus, ItemizedDeductions, StateInputs, TaxReturnState
from .formulas import FormulaError, evaluate

D = Decimal
ZERO = D(0)
STATUSES = tuple(s.value for s in FilingStatus)


def states_dir(year: int = 2026) -> Path:
    return rules_path(year).parent / "states"


def available_states(year: int = 2026) -> list[str]:
    return sorted(p.stem.upper() for p in states_dir(year).glob("*.yaml"))


@lru_cache(maxsize=64)
def _load_cached(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return _deep_dec(yaml.safe_load(fh))


def load_state_rules(code: str, year: int = 2026) -> dict:
    path = states_dir(year) / f"{code.lower()}.yaml"
    if len(code) != 2 or not code.isalpha() or not path.is_file():
        raise IncompleteReturnError(f"ArcaTax has no {year} rules for '{code}'. Supported: "
                                    f"{', '.join(available_states(year)) or 'none'}.")
    return _load_cached(str(path))


def _hooks(code: str) -> dict:
    name = f"{__package__}.hooks.{code.lower()}"
    try:
        return importlib.import_module(name).HOOKS
    except ModuleNotFoundError as exc:
        if exc.name == name:
            return {}
        raise


def _by_status(table: Any, status: str) -> Any:
    """A per-status table gives the filer's entry (following aliases such as `mfs: single`); anything else as is."""
    if not (isinstance(table, dict) and table and set(table) <= set(STATUSES)):
        return table
    value = table.get(status)          # a state may leave a status out and refuse it under `unsupported`
    seen = {status}
    while isinstance(value, str) and value in table and value not in seen:
        seen.add(value)
        value = table[value]
    return value


def _brackets(rules: dict, name: str, status: str) -> list[dict]:
    block = rules.get("brackets", {}).get(name)
    if block is None:
        raise IncompleteReturnError(f"{rules['state']} rules have no bracket table '{name}'.")
    rows = _by_status({k: v for k, v in block.items() if k in STATUSES}, status)
    if rows is None:
        raise IncompleteReturnError(f"{rules['name']}: rates for filing status '{status}' are not available.")
    return rows


def _answers(rules: dict, inputs: StateInputs) -> tuple[dict[str, Any], list[str]]:
    """The values of the state's questions, and the questions still open. Unknown or mistyped answers refuse."""
    spec = rules.get("inputs") or {}
    unknown = sorted(set(inputs.answers) - set(spec))
    if unknown:
        raise IncompleteReturnError(f"{rules['state']} has no question named {', '.join(unknown)}. "
                                    f"Questions: {', '.join(spec) or 'none'}.")
    values, missing = {}, []
    for name, q in spec.items():
        v = inputs.answers.get(name, q.get("default"))
        if v is None:
            missing.append(f"[{rules['state']}: {name}] {q['ask']}")
            continue
        kind = q["type"]
        if kind == "bool":
            if not isinstance(v, bool):
                raise IncompleteReturnError(f"{rules['state']} '{name}' needs true or false.")
        elif kind == "choice":
            v = str(v) if isinstance(v, D) else v
            if v not in q["choices"]:
                raise IncompleteReturnError(f"{rules['state']} '{name}' must be one of: {', '.join(q['choices'])}.")
        else:
            if isinstance(v, (bool, str)):
                raise IncompleteReturnError(f"{rules['state']} '{name}' needs a number.")
            v = D(str(v))
            if v < 0 and not q.get("negative"):
                raise IncompleteReturnError(f"{rules['state']} '{name}' cannot be negative.")
            if kind == "int" and v != v.to_integral_value():
                raise IncompleteReturnError(f"{rules['state']} '{name}' needs a whole number.")
        values[name] = v
    return values, missing


def _namespace(state: TaxReturnState, fed: dict, rules: dict, answers: dict) -> tuple[dict, dict]:
    prof, year = state.profile, state.tax_year
    status = prof.filing_status.value
    joint = status == "mfj"
    births = [prof.taxpayer_birth_year] + ([prof.spouse_birth_year] if joint else [])
    if any(b is None for b in births):
        raise IncompleteReturnError("Birth years are needed for the state return.")
    blinds = [prof.taxpayer_blind] + ([prof.spouse_blind] if joint else [])
    item = state.itemized or ItemizedDeductions()
    wages = sum((w.box1_wages for w in state.w2s), ZERO)
    hsa_w = sum((b.amount for w in state.w2s for b in w.box12 if b.code.upper() == "W"), ZERO)
    hsa_ded = sum((f["line_13"] for f in fed.get("form_8889") or []), ZERO) + state.adjustments.hsa_deduction
    profit = sum((r["net_profit"] for r in fed.get("schedule_c") or []), ZERO)
    constants = {k: _by_status(v["value"], status) for k, v in (rules.get("constants") or {}).items()}
    names: dict[str, Any] = {
        "fed": {k: v for k, v in fed.items() if k.startswith("line_")},
        "c": constants,
        "in_": answers,
        "item": {k: getattr(item, k) for k in ItemizedDeductions.model_fields},
        "status": status,
        "people": D(2 if joint else 1),
        "age65": D(sum(year - b >= 65 for b in births)),
        "blind": D(sum(blinds)),
        "dependents": D(len(prof.dependents)),
        "wages": wages,
        "hsa_employer": hsa_w,
        "hsa_deduction": hsa_ded,
        "earned_income": wages + pos(profit),
    }
    functions = {
        "min": min, "max": max, "abs": abs, "pos": pos, "rnd": rnd,
        "floor": lambda x: x.to_integral_value(rounding=ROUND_FLOOR),
        "ceil": lambda x: x.to_integral_value(rounding=ROUND_CEILING),
        "dependents_under": lambda n: D(sum(year - d.birth_year < n for d in prof.dependents)),
        "bracket_tax": lambda name, x: bracket_tax(pos(x), _brackets(rules, name, status)),
        "marginal_rate": lambda name, x: marginal_rate(pos(x), _brackets(rules, name, status)),
    }
    functions.update(_hooks(rules["state"]))
    return names, functions


def state_warnings(rules: dict) -> list[str]:
    out = [f"{rules['name']}: {note}" for note in rules.get("unverified") or []]
    blocks = [*(rules.get("constants") or {}).values(), *(rules.get("brackets") or {}).values()]
    if any(not b.get("verified") for b in blocks):
        out.append(f"{rules['name']}: DRAFT. Some {rules['tax_year']} figures are not verified against final 2026 "
                   "state guidance. Check them before filing.")
    return out


def compute_state_return(state: TaxReturnState, code: str, fed: dict | None = None) -> dict[str, Any]:
    """One full-year resident state return. Raises IncompleteReturnError when an answer is missing or the case is not
    modelled."""
    code = code.upper()
    rules = load_state_rules(code, state.tax_year)
    head = {"state": code, "name": rules["name"], "tax_year": state.tax_year}
    if not rules.get("income_tax", True):
        return {**head, "income_tax": False, "total_tax": ZERO, "lines": [], "warnings": [],
                "sources": list((rules.get("sources") or {}).values()),
                "note": rules.get("note", "")}
    inputs = state.states.get(code) or StateInputs()
    if inputs.residency != "full_year":
        raise IncompleteReturnError("Part-year and nonresident state returns are not modelled.")
    if state.profile.can_be_claimed_as_dependent:
        raise IncompleteReturnError("State returns for someone who can be claimed as a dependent are not modelled.")
    fed = fed or compute_return(state)
    answers, missing = _answers(rules, inputs)
    if missing:
        raise IncompleteReturnError("Answer these first: " + " ".join(missing))
    names, functions = _namespace(state, fed, rules, answers)

    unsupported = rules.get("unsupported") or []

    def refuse(block: dict) -> None:
        if evaluate(block["when"], names, functions):
            raise IncompleteReturnError(f"{rules['name']}: {block['message']}")

    later = []
    for block in unsupported:            # refuse before any math where the condition does not need a line
        try:
            refuse(block)
        except FormulaError:
            later.append(block)
    lines = []
    for line in rules["lines"]:
        if line["id"] in names:
            raise IncompleteReturnError(f"{code} rules reuse the name '{line['id']}'.")
        value = evaluate(line["value"], names, functions)
        if line.get("round", True):
            value = rnd(value)
        names[line["id"]] = value
        lines.append({"id": line["id"], "ref": str(line.get("ref", "")), "label": line["label"], "value": value})
    for block in later:
        refuse(block)

    summary = rules["summary"]
    total_tax = names[summary["total_tax"]]
    refundable = names[summary["refundable_credits"]] if summary.get("refundable_credits") else ZERO
    payments = rnd(inputs.withholding) + rnd(inputs.estimated_payments) + refundable
    warnings = state_warnings(rules)
    warnings += [w["text"] for w in rules.get("warnings") or [] if evaluate(w["when"], names, functions)]
    warnings.append(f"Assumes you were a {rules['name']} resident for all of {state.tax_year}. Credit for tax paid to "
                    "another state is not computed.")
    return {
        **head, "income_tax": True, "forms": rules.get("forms", []), "lines": lines,
        "taxable_income": names[summary["taxable_income"]], "total_tax": total_tax,
        "withholding": rnd(inputs.withholding), "estimated_payments": rnd(inputs.estimated_payments),
        "refundable_credits": refundable, "total_payments": payments,
        "refund": pos(payments - total_tax), "amount_owed": pos(total_tax - payments),
        "sources": [s for s in (rules.get("sources") or {}).values()], "warnings": warnings,
    }


def describe_state(code: str, year: int = 2026) -> dict[str, Any]:
    rules = load_state_rules(code, year)
    return {
        "state": rules["state"], "name": rules["name"], "income_tax": rules.get("income_tax", True),
        "forms": rules.get("forms", []),
        "questions": {k: {"type": v["type"], "ask": v["ask"], **({"choices": v["choices"]} if "choices" in v else {})}
                      for k, v in (rules.get("inputs") or {}).items()},
    }


