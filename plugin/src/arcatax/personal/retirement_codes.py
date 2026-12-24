"""Form 1099-R box 7 distribution codes: validation against the IRS code table in the rules file.

The table (codes and permitted pairings) is data from the Instructions for Forms 1099-R and 5498 (2026), kept in
``rules/2026/federal_1040.yaml`` under ``retirement_distributions`` with its citation.
"""

from __future__ import annotations

from functools import lru_cache

import yaml

from ..core.paths import rules_path


@lru_cache(maxsize=4)
def code_rules(year: int = 2026) -> dict:
    with open(rules_path(year), encoding="utf-8") as fh:
        return yaml.safe_load(fh)["retirement_distributions"]


def normalize(codes: str) -> str:
    return "".join(codes.split()).upper()


def code_problem(codes: str, year: int = 2026) -> str | None:
    """Return why ``codes`` is not a valid box 7 entry, or None if it is valid."""
    table = code_rules(year)
    known: dict[str, list[str]] = table["codes"]
    c = normalize(codes)
    if not 1 <= len(c) <= 2:
        return "Box 7 holds one or two distribution codes (for example '7' or '1B')."
    unknown = [x for x in c if x not in known]
    if unknown:
        return f"'{''.join(unknown)}' is not an IRS distribution code for box 7."
    if len(c) == 2:
        a, b = c
        if a == b:
            return "The same code appears twice."
        if b not in known[a]:
            return f"Codes {a} and {b} cannot be combined on one Form 1099-R."
    else:
        must = table.get("must_pair", {}).get(c)
        if must:
            return f"Code {c} is always paired with one of: {', '.join(must)}."
    return None
