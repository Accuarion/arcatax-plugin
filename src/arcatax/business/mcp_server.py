"""ArcaTax business-return MCP server (stdio). Forms 1120-S and 1065: entity and owner records, the e-file mandate
screen, the calculation, the filing guide, and deleting business data. Every tool reads/writes only local files under
``business_data/``; nothing is sent anywhere.

Started by the ``arcatax-business-mcp`` command and used with the business-interview skill.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import SUPPORTED_TAX_YEAR
from ..core.form_gate import mark_guide, readiness, stamp
from ..core.paths import ensure_private_dir, skill_text
from ..core.datastore import PURGE_PHRASES, display_path, hide_home, home_info, purge, purge_preview, scope_for_phrase
from ..core.paths import business_returns_dir
from ..core.pdf_filler import FormNotAvailable
from ..core.privacy import SAFE_ERROR
from ..core.tool_meta import adds, reads, replaces
from ..core.tool_schema import inline_all_tool_schemas
from . import prior_year
from .efile_screen import screen
from .filing_guide import build_guide
from .handoff import finalize
from .engine_1065 import compute_1065
from .engine_1065 import open_questions as partnership_questions
from .engine_1065 import refusal as partnership_refusal
from .filing_guide_1065 import build_guide_1065
from .pdf_1065 import fill_1065_forms
from .pdf_forms import fill_1120s_forms, needed_forms
from .engine_1120s import SCHEDULE_L_DEBT_QUESTION, NeedsAnswer, OutOfScope, compute_1120s
from .rules import load_business_rules
from .schema import (
    BusinessReturnState,
    EfileScreenAnswers,
    EntityProfile,
    EntityType,
    Form1065Inputs,
    Form1120SInputs,
    Partner,
    Shareholder,
    list_entity_ids,
    load_entity,
    normalize_nickname,
    save_entity,
)

_INSTRUCTIONS = (
    "ArcaTax Business prepares US federal business returns (Form 1120-S for S corporations, Form 1065 for partnerships and LLCs taxed as one) entirely on the user's computer. "
    "Never do tax math yourself. Never ask for or store EINs, SSNs, legal names or addresses; use nicknames. "
    "Follow the 'business_interview' prompt for the full interview procedure. "
    "Run the e-file mandate screen early: it decides whether paper filing is allowed at all. ArcaTax never "
    "e-files. You are not a tax professional; say so, and recommend professional review before filing."
)

mcp = FastMCP("ArcaTax Business", instructions=_INSTRUCTIONS)


@mcp.prompt(name="business_interview", description="Start the guided 2026 Form 1120-S (S corporation) or Form 1065 (partnership) interview.")
def business_interview() -> str:
    return skill_text("business-interview") or _INSTRUCTIONS


def _check_year(tax_year: int) -> None:
    if tax_year != SUPPORTED_TAX_YEAR:
        raise ValueError(f"ArcaTax currently supports tax year {SUPPORTED_TAX_YEAR} only (got {tax_year}).")


def _load(entity_id: str, tax_year: int) -> BusinessReturnState:
    try:
        return load_entity(entity_id, tax_year)
    except (KeyError, ValueError):
        raise ValueError(f"No business with id {entity_id!r}. Call get_business_status to list them.") from None


def _is_partnership(s: BusinessReturnState) -> bool:
    return s.profile.entity_type == EntityType.PARTNERSHIP


def _rules(s: BusinessReturnState) -> dict[str, Any]:
    return load_business_rules(s.tax_year, "form_1065" if _is_partnership(s) else "form_1120s")


def _compute(s: BusinessReturnState) -> dict[str, Any]:
    return (compute_1065 if _is_partnership(s) else compute_1120s)(s, _rules(s))


def _wrong_kind(s: BusinessReturnState, partnership: bool) -> dict[str, Any] | None:
    """An error when a tool for one kind of business is used on the other."""
    if _is_partnership(s) == partnership:
        return None
    is_a, use = (("a partnership", "upsert_partner, upsert_1065_inputs and calculate_1065_return") if _is_partnership(s) else
                 ("an S corporation", "upsert_shareholder, upsert_1120s_inputs and calculate_1120s_return"))
    return {"ok": False, "error": f"'{s.profile.nickname}' is recorded as {is_a}. Use {use}, or correct entity_type with "
                                  "upsert_business after asking the user. Nothing was saved."}


def _calculated(s: BusinessReturnState) -> dict[str, Any]:
    try:
        result = _compute(s)
    except NeedsAnswer as exc:
        return {"ok": False, "question": str(exc)}
    except OutOfScope as exc:
        return {"ok": False, "out_of_scope": str(exc)}
    return {"ok": True, "result": _jsonable(result),
            "reminder": "These are draft figures computed locally. ArcaTax is not a tax professional and does not "
                        "file returns; have a professional review before filing."}


def _scope_problems(s: BusinessReturnState) -> list[str]:
    """Things that put this return outside what ArcaTax handles. Said plainly, never approximated."""
    if _is_partnership(s):
        why = partnership_refusal(s)
        return [why] if why else []
    out = []
    if not s.profile.calendar_year:
        out.append("Fiscal tax years are not supported yet; ArcaTax handles calendar-year S corporations only.")
    if s.profile.files_schedule_m3:
        out.append("Returns with Schedule M-3 (generally total assets of $10 million or more) are not supported.")
    return out


def _open_questions(s: BusinessReturnState) -> list[str]:
    q: list[str] = []
    p = s.profile
    if s.efile_screen is None:
        q.append("[E-file] How many returns of each kind does the business file during the year (Forms W-2, 1099, "
                 "941, 940 and any others)? This decides whether paper filing is allowed.")
    inputs = s.inputs_1065 if _is_partnership(s) else s.inputs_1120s
    if inputs is None or inputs.sells_products_or_holds_inventory is None:
        q.append("[Inventory] Does the business sell products or hold inventory? (If yes, ArcaTax asks the Form "
                 "1125-A questions next.)")
    if p.accounting_method is None:
        q.append("[Profile] Cash or accrual accounting?")
    if p.principal_state is None:
        q.append("[Profile] Which state is the principal business office in? (It decides the IRS mailing address.)")
    if p.total_assets_end_of_year is None:
        q.append("[Profile] Total assets at the end of the year (from the balance sheet)?")
    if inputs:
        for sale in inputs.capital_sales:
            if sale.used_in_business is None:
                q.append(f"[Sale '{sale.description}'] Was this asset used in the business? If yes, it needs Form "
                         "4797, which ArcaTax does not support.")
    if _is_partnership(s):
        return q + [f"[Partnership] {text}" for text in partnership_questions(s)]
    if (p.total_assets_end_of_year or 0) >= 250000:   # Schedule B Q11 cannot be Yes: Schedule L is required
        q.append("[Balance sheet] " + SCHEDULE_L_DEBT_QUESTION)
    if not s.shareholders:
        q.append("[Shareholders] Who owns the corporation? Give each shareholder a nickname and their shares.")
    for sh in s.shareholders:
        if not sh.ownership_periods:
            q.append(f"[Shareholder '{sh.nickname}'] How many shares did they hold, and from when to when this year?")
        if sh.works_in_business:
            q.append(f"[Shareholder '{sh.nickname}'] Reminder, not a calculation: the IRS expects an S corporation to "
                     "pay reasonable wages to shareholders who work in the business before taking distributions. "
                     "If unsure what is reasonable, ask a tax professional.")
    return q


def _summary(s: BusinessReturnState) -> dict[str, Any]:
    return {
        "entity_id": s.entity_id,
        "nickname": s.profile.nickname,
        "entity_type": s.profile.entity_type.value,
        "profile": s.profile.model_dump(mode="json"),
        "shareholders": [{"id": sh.id, "nickname": sh.nickname, "is_officer": sh.is_officer,
                          "works_in_business": sh.works_in_business,
                          "ownership_periods": [p.model_dump(mode="json") for p in sh.ownership_periods]}
                         for sh in s.shareholders],
        "partners": [p.model_dump(mode="json") for p in s.partners],
        "efile_screen": (None if s.efile_screen is None else
                         {"efile_required": s.efile_screen.efile_required, "total_returns": s.efile_screen.total_returns,
                          "close_to_threshold": s.efile_screen.close_to_threshold}),
        "out_of_scope": _scope_problems(s),
        "open_questions": _open_questions(s),
        "last_updated": s.updated_at,
    }


@mcp.tool(**reads("Show business return status"))
def get_business_status(tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """List the businesses on file (by nickname and id), what is known about each, and the open questions."""
    _check_year(tax_year)
    entities = [_summary(load_entity(e, tax_year)) for e in list_entity_ids(tax_year)]
    return {"tax_year": tax_year, "businesses": entities, "data_location": home_info(),
            "supported": "Form 1120-S (S corporation) and Form 1065 (partnership, or an LLC taxed as one), calendar year. "
                         "Form 1120 is not supported.",
            "next_step": ("Create a business with upsert_business." if not entities else
                          "Work through open_questions one or two at a time.")}


@mcp.tool(**replaces("Add or update a business", idempotent=False))
def upsert_business(profile: EntityProfile, entity_id: str | None = None,
                    tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Create a business (omit entity_id) or replace its profile (pass the entity_id you were given earlier).
    `entity_type` is how it is taxed: s_corp (Form 1120-S) or partnership (Form 1065). For an LLC, ask which one; never guess.
    Nicknames only: never a legal name or EIN. Creating a second business with a nickname already used this tax
    year is refused; pass that business's entity_id to update it instead."""
    _check_year(tax_year)
    if not entity_id:
        wanted = normalize_nickname(profile.nickname).casefold()
        for eid in list_entity_ids(tax_year):
            existing = load_entity(eid, tax_year)
            if normalize_nickname(existing.profile.nickname).casefold() == wanted:
                return {"ok": False, "error": "duplicate_nickname", "existing_entity_id": eid,
                        "message": (f"A business nicknamed {existing.profile.nickname!r} already exists for "
                                    f"{tax_year} (entity_id {eid!r}). To update it, call upsert_business again "
                                    "with that entity_id. To add a different business, use a different nickname.")}
    if entity_id:
        s = _load(entity_id, tax_year)
        s.profile = profile
    else:
        s = BusinessReturnState(tax_year=tax_year, profile=profile)
    save_entity(s)
    return {"ok": True, "saved": "business profile", **_summary(s)}


@mcp.tool(**replaces("Add or replace a shareholder"))
def upsert_shareholder(entity_id: str, shareholder: Shareholder,
                       tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add a shareholder, or replace one with the same id. Nicknames only; ArcaTax never stores names or SSNs."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    if wrong := _wrong_kind(s, partnership=False):
        return wrong
    replaced = False
    for i, old in enumerate(s.shareholders):
        if old.id == shareholder.id:
            s.shareholders[i] = shareholder
            replaced = True
    if not replaced:
        s.shareholders.append(shareholder)
    save_entity(s)
    return {"ok": True, "saved": "shareholder", "replaced": replaced, **_summary(s)}


@mcp.tool(**replaces("Remove a shareholder"))
def remove_shareholder(entity_id: str, shareholder_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Remove a shareholder record. Ask the user first."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    before = len(s.shareholders)
    s.shareholders = [sh for sh in s.shareholders if sh.id != shareholder_id]
    if len(s.shareholders) == before:
        return {"ok": False, "error": f"No shareholder with id {shareholder_id!r}."}
    save_entity(s)
    return {"ok": True, "removed": shareholder_id, **_summary(s)}


@mcp.tool(**replaces("Add or replace a partner"))
def upsert_partner(entity_id: str, partner: Partner, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Add a partner or LLC member, or replace one with the same id (send the whole record). Nicknames only. The user says
    whether each is a general partner or LLC member-manager, or a limited partner or other LLC member; never decide it for
    them. When shares change, the new period starts the day AFTER the change."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    if wrong := _wrong_kind(s, partnership=True):
        return wrong
    partner = prior_year.carry_into_partner(entity_id, partner)
    ids = [p.id for p in s.partners]
    replaced = partner.id in ids
    if replaced:
        s.partners[ids.index(partner.id)] = partner
    else:
        s.partners.append(partner)
    save_entity(s)
    return {"ok": True, "saved": "partner", "replaced": replaced, **_summary(s)}


@mcp.tool(**replaces("Remove a partner"))
def remove_partner(entity_id: str, partner_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Remove a partner entered by mistake. Ask the user first. A partner who left during the year stays on file, with the
    dates they held their share: they still get a Schedule K-1."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    kept = [p for p in s.partners if p.id != partner_id]
    if len(kept) == len(s.partners):
        return {"ok": False, "error": f"No partner with id {partner_id!r}."}
    s.partners = kept
    save_entity(s)
    return {"ok": True, "removed": partner_id, **_summary(s)}


@mcp.tool(**replaces("Check whether paper filing is allowed"))
def screen_efile_mandate(entity_id: str, answers: EfileScreenAnswers,
                         tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Decide whether this business return may be filed on paper. Ask the user how many of each return the business
    must file during the calendar year (Forms W-2 one per employee, Forms 1099 one per recipient, Forms 941, 944, 940,
    excise and any others), then pass the counts. Show the user `decision` word for word. ArcaTax never e-files."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    result, explanation = screen(answers, _rules(s), tax_year)
    s.efile_screen = result
    save_entity(s)
    return {"ok": True, **explanation}


def _jsonable(o: Any) -> Any:
    from decimal import Decimal
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else str(o)
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    return o


@mcp.tool(**adds("Read last year's business return"))
def read_prior_business_return(entity_id: str, doc_number: int | None = None,
                               tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Read this business's 2025 Form 1120-S or 1065 PDF (saved in ~/ArcaTax/business_docs) on this computer, for the
    opening figures of 2026: the balance sheet at the end of 2025, the accumulated and other adjustments accounts, or
    each partner's ending capital and debts. Returns numbers only, never names. Nothing is saved until the user checks
    them and you call confirm_prior_business_return."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    try:
        return prior_year.read(s, _is_partnership(s), doc_number)
    except Exception:
        return {"ok": False, "reason_code": "internal_error", "message": SAFE_ERROR}


@mcp.tool(**replaces("Save confirmed opening figures"))
def confirm_prior_business_return(entity_id: str, confirmed_by_user: bool = False,
                                  partner_for_k1: dict[str, str] | None = None,
                                  corrections: dict[str, float] | None = None, replace_existing: bool = False,
                                  tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save the figures from read_prior_business_return. Pass confirmed_by_user=true ONLY after the user has checked
    them. `partner_for_k1` maps partner_k1_N to a saved partner id, as the user assigns them. `corrections` uses aaa,
    oaa, line_<Schedule L line> or partner_k1_N_capital.

    Example: {"entity_id": "ent_1", "confirmed_by_user": true, "partner_for_k1": {"partner_k1_1": "pt_ab12"}}"""
    _check_year(tax_year)
    if not confirmed_by_user:
        return {"ok": False, "status": "needs_user_confirmation",
                "message": "Show the figures to the user and get their explicit OK first."}
    s = _load(entity_id, tax_year)
    out = prior_year.confirm(s, _is_partnership(s), partner_for_k1, corrections, replace_existing)
    if out["ok"]:
        save_entity(s)
    return out


@mcp.tool(**replaces("Save Form 1120-S amounts"))
def upsert_1120s_inputs(entity_id: str, inputs: Form1120SInputs,
                        tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save (replace) the Form 1120-S amounts from the corporation's books: gross receipts, deductions by line,
    other deductions (meals entered in full with category 'meals'), interest, dividends, royalties, payments.
    Whole dollars. Each shareholder's own distributions go on that shareholder (upsert_shareholder). Never compute
    tax yourself: call calculate_1120s_return next."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    if wrong := _wrong_kind(s, partnership=False):
        return wrong
    s.inputs_1120s = prior_year.carry_into_inputs(entity_id, inputs)
    save_entity(s)
    return {"ok": True, "saved": "1120-S amounts", "next": "Call calculate_1120s_return.", **_summary(s)}


@mcp.tool(**reads("Calculate Form 1120-S"))
def calculate_1120s_return(entity_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Compute Form 1120-S page 1, Schedule B question 11, Schedule K and every shareholder's Schedule K-1 on this
    computer. Show the figures exactly as returned; never recompute or adjust them."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    return _wrong_kind(s, partnership=False) or _calculated(s)


@mcp.tool(**replaces("Save Form 1065 amounts"))
def upsert_1065_inputs(entity_id: str, inputs: Form1065Inputs, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save (replace) the partnership's answers and the Form 1065 amounts from its books. Ask every yes/no question; never
    assume an answer. Whole dollars. Guaranteed payments, distributions and capital go on each partner (upsert_partner), not
    here. Never compute tax yourself: call calculate_1065_return next."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    if wrong := _wrong_kind(s, partnership=True):
        return wrong
    s.inputs_1065 = prior_year.carry_into_inputs(entity_id, inputs)
    save_entity(s)
    return {"ok": True, "saved": "1065 amounts", "next": "Call calculate_1065_return.", **_summary(s)}


@mcp.tool(**reads("Calculate Form 1065"))
def calculate_1065_return(entity_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Compute Form 1065 page 1, Schedule B question 4, Schedules K, L, M-1 and M-2 and every partner's Schedule K-1 on this
    computer. Show the figures exactly as returned; never recompute or adjust them."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    return _wrong_kind(s, partnership=True) or _calculated(s)


@mcp.tool(**replaces("Finish a K-1 for the owner's return"))
def finalize_k1(entity_id: str, owner_id: str, confirmed_by_user: bool = False,
                tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save one shareholder's or partner's K-1 so that person can import it into their own ArcaTax Form 1040 on this computer.
    Pass confirmed_by_user=true ONLY after the user has seen this K-1's calculated amounts and said they are right. If the business return changes later, finalize again. Nothing is sent anywhere."""
    _check_year(tax_year)
    if not confirmed_by_user:
        return {"ok": False, "status": "needs_user_confirmation",
                "message": "Show this K-1's amounts to the user and get their explicit OK first."}
    s = _load(entity_id, tax_year)
    try:
        result = _compute(s)
        h = finalize(s, result, owner_id)
    except NeedsAnswer as exc:
        return {"ok": False, "question": str(exc)}
    except OutOfScope as exc:
        return {"ok": False, "out_of_scope": str(exc)}
    except KeyError:
        return {"ok": False, "error": "No shareholder or partner with that id. Call get_business_status."}
    return {"ok": True, "handoff_id": h.handoff_id, "owner": h.shareholder_nickname,
            "warnings": result["warnings"],
            "next": "In the personal return, call list_k1_handoffs and stage_k1_handoff. Each owner still gets "
                    "a paper Schedule K-1; this only saves typing."}


def _guide(entity_id: str, tax_year: int) -> dict[str, Any]:
    s = _load(entity_id, tax_year)
    try:
        result = _compute(s)
    except NeedsAnswer as exc:
        return {"ok": False, "question": str(exc)}
    except OutOfScope as exc:
        return {"ok": False, "out_of_scope": str(exc)}
    guide = (build_guide_1065 if _is_partnership(s) else build_guide)(s, result, _rules(s))
    mark_guide(guide, readiness(needed_forms(s, result), tax_year))
    if not guide["filing_ready"] and guide.get("filing", {}).get("status") == "paper_permitted":
        guide["filing"] = {"status": "paper_permitted", "how_to_file": guide["message"]}
        if "markdown" in guide:   # drop the mailing address: there is nothing to send yet
            before, _, after = guide["markdown"].partition("## How to file")
            guide["markdown"] = before + after[after.find("\n## ") + 1:]
    return {"ok": True, **guide}


@mcp.tool(**reads("Show business filing guide"))
def get_business_filing_guide(entity_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Line-by-line values for Form 1120-S or Form 1065, the K-1s and the schedules and forms that apply, plus how to file (paper
    only when the e-file screen allows it). Show it as returned; never change a figure. ArcaTax does not file."""
    _check_year(tax_year)
    return _guide(entity_id, tax_year)


@mcp.tool(**replaces("Save business filing guide"))
def export_business_filing_guide(entity_id: str, tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Save the filing guide as a Markdown file in the business exports folder on this computer and say where."""
    _check_year(tax_year)
    g = _guide(entity_id, tax_year)
    if not g.get("ok") or "markdown" not in g:
        return g
    folder = ensure_private_dir(business_returns_dir())
    folder = ensure_private_dir(folder / entity_id)
    form = "1065" if _is_partnership(_load(entity_id, tax_year)) else "1120S"
    path = folder / f"{tax_year}_Form{form}_filing_guide.md"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(g["markdown"], encoding="utf-8")
    try:
        import os
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return {"ok": True, "saved_to": f"business_returns/{entity_id}/{path.name}",
            "data_location": display_path(business_returns_dir().parent),
            "status": g.get("status", g["filing"]["status"])}


@mcp.tool(**replaces("Fill the business return PDFs", open_world=True))
def fill_business_forms(entity_id: str, download_blank_forms: bool = False,
                        tax_year: int = SUPPORTED_TAX_YEAR) -> dict[str, Any]:
    """Recalculate, then fill the official IRS Form 1120-S or Form 1065 and one Schedule K-1 per owner as draft PDFs in the
    business exports folder. Numbers only: names, EIN, SSNs, addresses and signatures stay blank. If the blank forms are
    not on this computer, ask the user; only if they agree, retry with download_blank_forms=true, which downloads them
    from irs.gov (no tax data is sent). Show `still_to_attach`, `left_blank` and `filing_status` to the user."""
    _check_year(tax_year)
    s = _load(entity_id, tax_year)
    if s.efile_screen is None:
        return {"ok": False, "status": "efile_screen_needed",
                "message": "Run screen_efile_mandate first. It decides whether this return may be filed on paper."}
    try:
        result = _compute(s)
    except NeedsAnswer as exc:
        return {"ok": False, "question": str(exc)}
    except OutOfScope as exc:
        return {"ok": False, "out_of_scope": str(exc)}
    if not result["page1_lines_2_3_final"]:
        return {"ok": False, "question": "Does the business sell products or hold inventory? The forms are not filled until "
                                         "this is answered, because page 1 lines 2 and 3 depend on it."}
    if not result["k1s"]:
        return {"ok": False, "question": "Who owns the corporation? Add the shareholders first."}
    try:
        out = (fill_1065_forms if _is_partnership(s) else fill_1120s_forms)(s, result, download=download_blank_forms)
    except FormNotAvailable as exc:
        return {"ok": False, "status": "blank_forms_needed", "message": str(exc)}
    except Exception as exc:   # network, template or layout problem: the filing guide still works
        return hide_home({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    required = s.efile_screen.efile_required
    ready = readiness(needed_forms(s, result), tax_year, out.pop("untested"))
    if not ready["filing_ready"]:
        for f in out["files"]:
            stamp(business_returns_dir().parent / f["file"])
    return {"ok": True, **out, **ready, "data_location": display_path(business_returns_dir().parent),
            "filing_status": " ".join(filter(None, [
                ready.get("message"),
                "E-FILING IS REQUIRED for this business. Do not mail these PDFs; give them to an authorized e-file "
                "provider or preparer." if required else "Paper filing is permitted." if ready["filing_ready"] else ""])),
            "warnings": result["warnings"],
            "notice": "DRAFT for review. ArcaTax does not file returns and is not a tax professional; have a qualified "
                      "preparer review before filing."}


@mcp.tool(**replaces("Delete saved business data"))
def purge_business_data(confirmation: str = "") -> dict[str, Any]:
    """PERMANENTLY delete saved ArcaTax data from this computer. Destructive and irreversible. Call it first WITHOUT
    `confirmation` to get a preview, tell the user exactly what each choice deletes, and pass `confirmation` only if
    the user themselves types one of these exact phrases in chat:
    'DELETE ARCATAX BUSINESS DATA' deletes business returns, snapshots and business exports;
    'DELETE ALL ARCATAX DATA' deletes that AND the personal return.
    Never fill in a phrase on the user's behalf. Original documents (tax_docs, business_docs) are never touched."""
    scope = scope_for_phrase(confirmation, ("business", "all"))
    if scope is None:
        return {"ok": False, "deleted": False, "preview": purge_preview("all"),
                "how_to_confirm": (f"Ask the user to type exactly {PURGE_PHRASES['business']!r} (business data "
                                   f"only) or {PURGE_PHRASES['all']!r} (business and personal data).")}
    return {"ok": True, "deleted": True, **purge(scope),
            "note": "Normal file deletion, not a forensic wipe. Your original documents were not touched."}


inline_all_tool_schemas(mcp)   # after every @mcp.tool above: publish schemas without $ref/$defs


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
