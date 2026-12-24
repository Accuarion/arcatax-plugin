"""Load business filing rules from ``rules/<year>/business/<form>.yaml``."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from ..core.paths import business_rules_path


@lru_cache(maxsize=8)
def load_business_rules(year: int, form: str = "form_1120s") -> dict[str, Any]:
    with open(business_rules_path(year, form), encoding="utf-8") as fh:
        return yaml.safe_load(fh)
