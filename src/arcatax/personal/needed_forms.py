"""Every IRS form a Form 1040 return needs, including the ones ArcaTax does not fill (core/form_gate.py)."""

from __future__ import annotations

from typing import Any

from .schedule_pdfs import FORMS, schedules
from .schema import Form1099B, TaxReturnState


def needed_forms(s: TaxReturnState, r: dict[str, Any]) -> dict[str, str]:
    """{irs.gov file stem: form name}."""
    need = {"f1040": "Form 1040"}
    for sch in schedules(s, r)[0]:
        need[FORMS[sch.form][1]] = FORMS[sch.form][0]
    if r["deduction_method"] == "itemized":
        need["f1040sa"] = "Schedule A"
    over_basis = any(p["gain_over_basis"] for p in r["partnerships"])
    if over_basis or (r.get("home_sale") or {}).get("reported") or any(isinstance(f, Form1099B) for f in s.forms_1099):
        need["f8949"] = "Form 8949"
        need["f1040sd"] = "Schedule D"
    q = r.get("form_8995")
    if q:
        # Below the threshold the simplified form applies; above it, 8995-A.
        from .engine import load_rules
        over = q["taxable_income_before_qbi"] > load_rules(s.tax_year)["qbi"]["threshold"][r["filing_status"]]
        need["f8995a" if over else "f8995"] = "Form 8995-A" if over else "Form 8995"
    if any(b.expenses.depreciation_and_179 or b.assets for b in (*s.schedule_c, *s.schedule_f)) or any(
            p.expenses.depreciation or p.assets for p in s.schedule_e):
        need["f4562"] = "Form 4562"
    if r.get("form_4797"):
        need["f4797"] = "Form 4797"
    other = r.get("other_credits") or {}
    for wanted, stem, name in ((r.get("schedule_h"), "f1040sh", "Schedule H"), (r.get("form_8606"), "f8606", "Form 8606"),
                               ((r.get("form_982") or {}).get("excluded"), "f982", "Form 982"),
                               (other.get("adoption") or other.get("adoption_refundable"), "f8839", "Form 8839"),
                               (other.get("elderly"), "f1040sr", "Schedule R"), (other.get("charger"), "f8911", "Form 8911")):
        if wanted:
            need[stem] = name
    for x in r.get("uncollected_wages") or []:
        number = "4137" if x["kind"] == "unreported_tips" else "8919"
        need[f"f{number}"] = f"Form {number}"
    if r.get("form_2555"):
        need["f2555"] = "Form 2555"
    if r.get("form_1116"):
        need["f1116"] = "Form 1116"
    if any(b.home_office.method == "actual" for b in s.schedule_c):
        need["f8829"] = "Form 8829"
    if r.get("schedule_2", {}).get("form_5329_required"):
        need["f5329"] = "Form 5329"
    if r["line_27"] or r["line_28"]:
        need["f1040s3a"] = "Schedule 3-A"
    return need
