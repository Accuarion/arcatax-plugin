"""State engine: every rules file is well formed and sourced, and every hand-worked scenario reproduces."""

from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from arcatax.personal.schema import TaxReturnState
from arcatax.state import engine, formulas

SCENARIOS = sorted((Path(__file__).parent / "scenarios" / "states").glob("*/*.yaml"))


@pytest.mark.parametrize("code", engine.available_states())
def test_rules_file_is_well_formed_and_sourced(code):
    rules = engine.load_state_rules(code)
    assert rules["state"] == code and rules["tax_year"] == 2026 and rules["name"]
    sources = rules["sources"]
    assert sources and all(s["url"].startswith("https://") and s["title"] for s in sources.values())
    if not rules.get("income_tax", True):
        return
    blocks = [*(rules.get("constants") or {}).values(), *(rules.get("brackets") or {}).values()]
    for block in blocks:
        assert block["source"] in sources and isinstance(block["verified"], bool)
    if any(not b["verified"] for b in blocks):
        assert rules.get("unverified"), "say what is unverified"
    ids = [line["id"] for line in rules["lines"]]
    assert len(ids) == len(set(ids))
    for line in rules["lines"]:
        formulas.parse(line["value"])
    for block in [*(rules.get("unsupported") or []), *(rules.get("warnings") or [])]:
        formulas.parse(block["when"])
    assert {rules["summary"]["total_tax"], rules["summary"]["taxable_income"]} <= set(ids)
    for table in (rules.get("brackets") or {}).values():
        for status in engine.STATUSES:
            rows = engine._by_status({k: v for k, v in table.items() if k in engine.STATUSES}, status)
            if rows is None:     # left out on purpose: the state must refuse that status
                assert any(status in b["when"] for b in rules.get("unsupported") or []), status
                continue
            tops = [r["up_to"] for r in rows]
            assert tops[-1] is None and tops[:-1] == sorted(tops[:-1])


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_scenario(path):
    case = yaml.safe_load(path.read_text(encoding="utf-8"))
    state = TaxReturnState.model_validate(case["return"])
    result = engine.compute_state_return(state, path.parent.name)
    got = {line["id"]: line["value"] for line in result["lines"]} | {
        k: result[k] for k in ("total_tax", "refund", "amount_owed", "taxable_income") if k in result}
    assert {k: got[k] for k in case["expect"]} == {k: Decimal(str(v)) for k, v in case["expect"].items()}


@pytest.mark.parametrize("text", ["__import__('os')", "fed.__class__", "(1).real", "[1, 2]", "a.b.c", "min(x=1)",
                                  "lambda: 1", "2 ** 999999"])
def test_formulas_reject_anything_but_arithmetic(text):
    with pytest.raises(formulas.FormulaError):
        formulas.evaluate(text, {"fed": {}}, {"min": min})


def test_an_unknown_state_is_refused():
    with pytest.raises(engine.IncompleteReturnError):
        engine.load_state_rules("ZZ")


@pytest.mark.parametrize("code", ["AK", "FL", "NV", "NH", "SD", "TN", "TX", "WY"])
def test_states_without_an_income_tax(code):
    result = engine.compute_state_return(TaxReturnState(), code)
    assert result["income_tax"] is False and result["total_tax"] == 0 and result["sources"]
