"""A small, safe evaluator for the line formulas in state rules files. Python expression syntax, Decimal math.

Only the node types below are accepted, only registered functions can be called, and attribute access is limited to
one level on the namespaces the engine provides. There is no eval() and no access to builtins.
"""

from __future__ import annotations

import ast
import operator
from decimal import Decimal
from typing import Any, Callable, Mapping


class FormulaError(ValueError):
    """A rules file has a formula that cannot be read or evaluated."""


_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
            ast.Gt: operator.gt, ast.GtE: operator.ge}
_ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.Name,
            ast.Attribute, ast.Constant, ast.Load, ast.USub, ast.Not, ast.And, ast.Or, *_BINARY, *_COMPARE)


def parse(text: str) -> ast.Expression:
    try:
        tree = ast.parse(str(text), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"cannot read formula {text!r}: {exc.msg}") from exc
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise FormulaError(f"{type(node).__name__} is not allowed in formula {text!r}")
        if isinstance(node, ast.Call) and (not isinstance(node.func, ast.Name) or node.keywords):
            raise FormulaError(f"only plain function calls are allowed in formula {text!r}")
        if isinstance(node, ast.Attribute) and (not isinstance(node.value, ast.Name) or node.attr.startswith("_")):
            raise FormulaError(f"attribute access is not allowed in formula {text!r}")
    return tree


def evaluate(text: str, names: Mapping[str, Any], functions: Mapping[str, Callable]) -> Any:
    def walk(n: ast.AST) -> Any:
        if isinstance(n, ast.Constant):
            v = n.value
            if isinstance(v, (bool, str)) or v is None:
                return v
            if isinstance(v, (int, float)):
                return Decimal(str(v))
            raise FormulaError(f"unsupported constant in {text!r}")
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise FormulaError(f"unknown name {n.id!r} in {text!r}")
            return names[n.id]
        if isinstance(n, ast.Attribute):
            space = walk(n.value)
            if not isinstance(space, Mapping) or n.attr not in space:
                raise FormulaError(f"unknown name '{n.value.id}.{n.attr}' in {text!r}")
            return space[n.attr]
        if isinstance(n, ast.BinOp):
            return _BINARY[type(n.op)](walk(n.left), walk(n.right))
        if isinstance(n, ast.UnaryOp):
            return (not walk(n.operand)) if isinstance(n.op, ast.Not) else -walk(n.operand)
        if isinstance(n, ast.BoolOp):
            if isinstance(n.op, ast.And):
                return all(walk(v) for v in n.values)
            return any(walk(v) for v in n.values)
        if isinstance(n, ast.Compare):
            left = walk(n.left)
            for op, right_node in zip(n.ops, n.comparators):
                right = walk(right_node)
                if not _COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(n, ast.IfExp):
            return walk(n.body) if walk(n.test) else walk(n.orelse)
        if isinstance(n, ast.Call):
            if n.func.id not in functions:
                raise FormulaError(f"unknown function {n.func.id!r} in {text!r}")
            return functions[n.func.id](*[walk(a) for a in n.args])
        raise FormulaError(f"unsupported expression in {text!r}")

    return walk(parse(text).body)
