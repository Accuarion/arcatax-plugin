"""E-file mandate screen for business returns. Deterministic: counts in, plain-language decision out.

Rule: an S corporation (Treas. Reg. 301.6037-2) or a partnership (Treas. Reg. 301.6011-3) must e-file if it is required to
file 10 or more returns of any type during the calendar year ending with or within its tax year. A partnership with more than
100 partners must e-file whatever the count. The numbers and wording come from ``rules/<year>/business/`` with their sources. ArcaTax never e-files; when e-filing is required it says
so plainly and offers the waiver steps and a summary for a preparer.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .schema import EfileScreenAnswers, EfileScreenResult

COUNTED_FIELDS = ("forms_w2", "forms_1099", "forms_941", "form_944", "form_940", "excise_returns", "other_returns")


def reason(result: EfileScreenResult, rules: dict[str, Any]) -> str:
    """Why e-filing is required, as a sentence without its full stop."""
    if result.total_returns < result.threshold:
        return f"The partnership had more than {rules['efile_mandate']['partner_threshold']} partners during the year"
    return (f"The {rules['metadata'].get('entity', 'corporation')} files {result.total_returns} returns in "
            f"{rules['metadata']['tax_year']} (e-filing is required at {result.threshold} or more)")


def screen(answers: EfileScreenAnswers, rules: dict[str, Any], tax_year: int) -> tuple[EfileScreenResult,
                                                                                        dict[str, Any]]:
    """Return (stored result, user-facing explanation)."""
    m = rules["efile_mandate"]
    threshold = int(m["threshold_returns"])
    breakdown = {f: getattr(answers, f) for f in COUNTED_FIELDS}
    own = 1 if m.get("count_own_return", True) else 0
    total = sum(breakdown.values()) + own
    entity = rules["metadata"].get("entity", "corporation")
    many = "partner_threshold" in m and answers.over_100_partners
    required = total >= threshold or many
    close = (not required) and (answers.not_sure or total >= threshold - int(m.get("close_margin", 2)))

    result = EfileScreenResult(answers=answers, total_returns=total, threshold=threshold, efile_required=required,
                               close_to_threshold=close,
                               screened_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    if required:
        decision = (f"This return must be filed electronically. {reason(result, rules)}, so paper is not permitted unless the IRS grants a "
                    "hardship waiver for this tax year before you file, or the religious exemption applies. "
                    "ArcaTax does not e-file: use an authorized IRS e-file provider or a preparer. ArcaTax can "
                    "give them a summary of the return.")
        status = "efile_required"
    elif close:
        decision = (f"Paper filing is permitted on these numbers ({total} returns; e-filing is required at "
                    f"{threshold}), but the count is close or uncertain. Please confirm the count, ideally with a "
                    "professional, before mailing a paper return.")
        status = "paper_permitted_close"
    else:
        decision = (f"Paper filing is permitted for this return ({total} returns; e-filing is required at "
                    f"{threshold}). You can also e-file through a provider if you prefer.")
        status = "paper_permitted"

    explanation: dict[str, Any] = {
        "status": status,
        "decision": decision,
        "count": {**breakdown, "this_return": own, "total": total},
        "what_counts": m["counted"],
        "what_does_not_count": m["not_counted"],
        "counting_period": (f"Returns the {entity} must file during calendar year {tax_year}, for example the "
                            f"Forms W-2 and 1099 for {tax_year - 1} filed in January {tax_year}."),
        "no_asset_size_exception": not m["asset_size_exception"],
        "arcatax_does_not_file": True,
        "sources": [v for k, v in rules["metadata"]["sources"].items() if k.startswith(("reg_", "i1"))],
    }
    if m.get("count_own_return", True):
        explanation["assumption"] = ("The count includes this return itself. The regulation excludes only "
                                     "schedules attached to the return, so counting it is the cautious reading.")
    if required:
        w = rules["hardship_waiver"]
        explanation["exceptions"] = m["exceptions"]
        explanation["hardship_waiver"] = {k: w[k] for k in ("standard", "request", "heading", "contents", "mail_to",
                                                             "fax", "help", "timing", "scope", "response", "caveat")}
        explanation["paper_when_required"] = m["paper_when_required"]
    return result, explanation
