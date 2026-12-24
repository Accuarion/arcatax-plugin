"""The file that carries a finished Schedule K-1 from a business return to the owner's personal return.

Both servers run on the same computer and share one folder, ``business_data/handoff/``. The business side writes a
file only after the user confirms the K-1; the personal side can only read it. Contents: amounts, nicknames and
fingerprints of the inputs. No legal names, EINs, SSNs or addresses, so the file has nowhere to put them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .paths import business_data_dir, ensure_private_dir
from .privacy import label_problem

HANDOFF_VERSION = 1
_ID_RE = re.compile(r"^k1s-[a-z-]+$")


class PartnerItems(BaseModel):
    """What a partner's K-1 carries besides the boxes (Form 1065 items G, K1 and L)."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    limited_partner: bool
    cash_contributed: Decimal
    liabilities_beginning: Decimal
    liabilities_end: Decimal
    nonrecourse_end: Decimal


class K1Handoff(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    handoff_version: int = HANDOFF_VERSION
    handoff_id: str
    record_id: str = Field(description="Same for every version of this shareholder's K-1, so importing replaces.")
    form: str = "1120-S"
    tax_year: int
    entity_nickname: str
    shareholder_nickname: str = Field(description="The owner's nickname: a shareholder or a partner.")
    item_g_allocation_pct: Decimal | None = None          # Form 1120-S only
    item_h_shares: dict[str, Decimal] = {}                # Form 1120-S only
    partner: PartnerItems | None = None                   # Form 1065 only
    boxes: dict[str, Decimal]
    section_199a: dict[str, Decimal]
    is_sstb: bool
    arcatax_version: str
    rules_fingerprint: str
    return_fingerprint: str
    finalized_at: str

    @field_validator("entity_nickname", "shareholder_nickname")
    @classmethod
    def _labels(cls, v: str) -> str:
        if label_problem(v):
            raise ValueError("label looks like an identifier")
        return v

    @field_validator("handoff_id", "record_id")
    @classmethod
    def _ids(cls, v: str) -> str:
        if not _ID_RE.match(v):
            raise ValueError("bad id")
        return v


def fingerprint(data: bytes | str | dict[str, Any]) -> str:
    """SHA-256 in letters only (a hex digest has digit runs that the privacy scrubber would take for an ID number)."""
    if isinstance(data, dict):
        data = json.dumps(data, sort_keys=True, separators=(",", ":"))
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest().translate(str.maketrans("0123456789", "ghijklmnop"))


def handoff_dir() -> Path:
    return business_data_dir() / "handoff"


def write_handoff(h: K1Handoff) -> Path:
    folder = ensure_private_dir(handoff_dir())
    path = folder / f"{h.handoff_id}_{h.tax_year}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(h.model_dump_json(indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return path


def read_handoffs(tax_year: int) -> list[K1Handoff]:
    """Every readable handoff for the year, newest first. A damaged file is skipped."""
    out = []
    for p in handoff_dir().glob(f"k1s-*_{tax_year}.json") if handoff_dir().is_dir() else []:
        try:
            h = K1Handoff.model_validate_json(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if h.handoff_version == HANDOFF_VERSION and h.tax_year == tax_year:
            out.append(h)
    return sorted(out, key=lambda h: (h.finalized_at, h.handoff_id), reverse=True)


def newest_by_record(tax_year: int) -> dict[str, K1Handoff]:
    out: dict[str, K1Handoff] = {}
    for h in read_handoffs(tax_year):
        out.setdefault(h.record_id, h)
    return out
