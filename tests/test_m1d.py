"""M1-d: business server entry point and plugin entry, business-interview skill, business filing guide.
Synthetic data only."""

import asyncio
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

from arcatax.business import mcp_server as biz
from arcatax.business.engine_1120s import compute_1120s
from arcatax.business.filing_guide import build_guide
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    BusinessReturnState,
    EfileScreenAnswers,
    EntityProfile,
    Form1120SInputs,
    OwnershipPeriod,
    Shareholder,
)
from arcatax.core.paths import skill_text
from arcatax.personal import mcp_server as personal
from test_handshake import _env  # noqa: E402  (shared helper)

REPO = Path(__file__).resolve().parents[1]
SCEN = REPO / "tests" / "scenarios" / "business" / "1120s"
RULES = load_business_rules(2026, "form_1120s")
BUSINESS_TOOLS = {"get_business_status", "upsert_business", "upsert_shareholder", "remove_shareholder",
                  "screen_efile_mandate", "upsert_1120s_inputs", "calculate_1120s_return", "finalize_k1",
                  "get_business_filing_guide", "export_business_filing_guide", "fill_business_forms",
                  "upsert_partner", "remove_partner", "upsert_1065_inputs", "calculate_1065_return",
                  "purge_business_data",
                  "read_prior_business_return", "confirm_prior_business_return"}


# ---------------------------------------------------------------------------
# 1. Stdio handshake for both servers
# ---------------------------------------------------------------------------
async def _handshake(command, args, env, status_tool):
    async with stdio_client(StdioServerParameters(command=command, args=args, env=env)) as (r, w):
        async with ClientSession(r, w) as s:
            await asyncio.wait_for(s.initialize(), 240)
            tools = {t.name for t in (await s.list_tools()).tools}
            prompts = {p.name for p in (await s.list_prompts()).prompts}
            payload = json.loads((await s.call_tool(status_tool, {})).content[0].text)
            prompt_text = ""
            if "business_interview" in prompts:
                got = await s.get_prompt("business_interview")
                prompt_text = got.messages[0].content.text
            return tools, prompts, payload, prompt_text


def test_business_server_stdio_handshake(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    tools, prompts, payload, text = asyncio.run(_handshake(
        sys.executable, ["-m", "arcatax.business.mcp_server"], _env(home, REPO), "get_business_status"))
    assert tools == BUSINESS_TOOLS and "business_interview" in prompts
    assert "Reuse the entity_id" in text and "DELETE ARCATAX BUSINESS DATA" in text
    assert payload["data_location"]["data_dir"] == "~/ArcaTax" and payload["businesses"] == []


def test_personal_server_stdio_handshake_unchanged(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    tools, prompts, _, _ = asyncio.run(_handshake(
        sys.executable, ["-m", "arcatax.mcp_server"], _env(home, REPO), "get_return_status"))
    assert len(tools) == 32 and "tax_interview" in prompts and "business_interview" not in prompts


@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx not installed")
def test_business_server_via_uvx_from_the_source_folder(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home, REPO)
    env["UV_CACHE_DIR"] = str(tmp_path / "uvcache")
    tools, prompts, _, _ = asyncio.run(_handshake(
        "uvx", ["--from", str(REPO), "arcatax-business-mcp"], env, "get_business_status"))
    assert tools == BUSINESS_TOOLS and "business_interview" in prompts


def test_business_server_is_in_the_plugin_and_the_package():
    m = json.loads((REPO / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert list(m["mcpServers"]) == ["arcatax", "arcatax-business"] and "./skills/business-interview" in m["skills"]
    toml = (REPO / "pyproject.toml").read_text()
    assert 'arcatax-business-mcp = "arcatax.business.mcp_server:main"' in toml


# ---------------------------------------------------------------------------
# 2. Tool count and schema diff
# ---------------------------------------------------------------------------
async def _tools(server):
    async with create_connected_server_and_client_session(server.mcp._mcp_server) as c:
        return (await c.list_tools()).tools


def test_personal_tools_identical_to_c6306c0_snapshot():
    snap = json.loads((REPO / "tests" / "fixtures" / "personal_tools_c6306c0.json").read_text())["tools"]
    now = sorted([{"name": t.name, "description": t.description, "inputSchema": t.inputSchema}
                  for t in asyncio.run(_tools(personal))], key=lambda t: t["name"])
    assert len(now) == 32
    # Added since the snapshot: the optional intake checklist, state returns and the feedback draft.
    added = {"get_checklist", "update_checklist", "list_state_returns", "update_state_inputs", "calculate_state_return",
             "read_prior_year_return", "confirm_prior_year", "draft_feedback"}
    assert added <= {t["name"] for t in now} and not added & {t["name"] for t in snap}
    # Changed on purpose since the snapshot: mileage by half-year (2026 has two rates); K-1 import tools and the
    # rental part of QBI; SSA-1099 records (upsert_1099) and a separate student loan interest field;
    # export_filing_packet now says it fills Schedules 1, 2, 3 and SE; earned income credit inputs; brokerage and
    # sales CSV import (intake folder, extract, confirm answers, removing a whole import).
    changed = {"upsert_schedule_c", "upsert_k1_1120s", "list_k1_handoffs", "stage_k1_handoff", "confirm_k1_handoff",
               "upsert_k1_1065", "upsert_k1_1041", "upsert_schedule_f", "upsert_1099", "update_other_inputs", "export_filing_packet", "upsert_w2",
               "update_filing_profile", "upsert_schedule_e", "set_intake_folder", "extract_document",
               "confirm_extraction", "remove_document"} | added
    now, snap = ([t for t in tools if t["name"] not in changed] for tools in (now, snap))
    assert json.dumps(now, sort_keys=True) == json.dumps(snap, sort_keys=True)


def test_business_tools_exact_and_self_contained():
    tools = asyncio.run(_tools(biz))
    assert {t.name for t in tools} == BUSINESS_TOOLS
    assert not [t.name for t in tools if "$ref" in json.dumps(t.inputSchema) or "$defs" in json.dumps(t.inputSchema)]


def test_reuse_entity_id_moved_from_server_instructions_to_skill():
    assert "Reuse the entity_id" not in biz._INSTRUCTIONS and "business_interview" in biz._INSTRUCTIONS
    assert "Reuse the entity_id" in skill_text("business-interview")
    assert skill_text() == skill_text("tax-interview")                    # personal prompt unchanged


# ---------------------------------------------------------------------------
# 3. Skill privacy lint
# ---------------------------------------------------------------------------
IDENT = r"(names?|ssns?|social security|eins?|employer identification|(street )?address(es)?|phone( numbers?)?)"
IMPERATIVE = re.compile(r"\b(ask (the user )?for|enter your|provide your|type your|give (me )?your)\b[^.\n]*?\b"
                        + IDENT + r"\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(never|don't|do not|not|no)\b[^.\n]{0,40}$", re.IGNORECASE)
REQUIRED = [
    "nickname", "DELETE ARCATAX BUSINESS DATA", "DELETE ARCATAX PERSONAL DATA", "DELETE ALL ARCATAX DATA",
    "incognito", "memory", "past-chat search", "never e-files", "screen_efile_mandate", "10", "calculate_1120s_return", "finalize_k1",
    "Reuse the entity_id", "existing_entity_id", "Form 4797", "depreciation", "accumulated earnings and profits",
    "previously taxed income", "not_yet_computed", "Form 1125-A", "inventory",
]


def lint_skill(text: str) -> list[str]:
    """Problems found in a skill's text. Empty means it passes."""
    from arcatax.core.privacy import STREET_SUFFIXES, looks_sensitive
    street = re.compile(rf"\b\d+[a-z]?(?:\s+[A-Za-z0-9]+){{0,4}}?\s+(?:{STREET_SUFFIXES})\b\.?", re.IGNORECASE)
    problems = []
    for line in text.splitlines():
        if looks_sensitive(line) or street.search(line):
            problems.append(f"identifier-shaped text: {line.strip()[:60]}")
        for m in IMPERATIVE.finditer(line):
            if not NEGATION.search(line[:m.start()]):
                problems.append(f"imperative ask for an identifier: {m.group(0)[:60]}")
    return problems


def test_business_skill_passes_lint_and_has_required_content():
    text = (REPO / "skills" / "business-interview" / "SKILL.md").read_text()
    assert lint_skill(text) == []
    missing = [r for r in REQUIRED if r not in text]
    assert missing == []


def test_tax_interview_skill_passes_lint():
    assert lint_skill((REPO / "skills" / "tax-interview" / "SKILL.md").read_text()) == []


@pytest.mark.parametrize("bad", [
    "Ask the user for their full name and SSN.",
    "Next, ask for the corporation's EIN.",
    "Please enter your street address so we can fill line 1.",
    "Provide your phone number for the IRS.",
    "Type your social security number here.",
    "Example: 123-45-6789 is a valid SSN.",
    "The office is at 12 Main St.",
])
def test_lint_rejects_bad_skill_text(bad):
    assert lint_skill(bad), bad


@pytest.mark.parametrize("ok", [
    "Never ask for, repeat or store a person's or company's legal name, an SSN or an EIN.",
    "Do not ask for the street address; the user writes it on the form.",
    "Use a nickname such as 'partner A'.",
])
def test_lint_allows_negated_sentences(ok):
    assert lint_skill(ok) == []


# ---------------------------------------------------------------------------
# 4. claude plugin validate
# ---------------------------------------------------------------------------
@pytest.mark.skipif(shutil.which("claude") is None, reason="claude CLI not installed")
def test_claude_plugin_validate():
    out = subprocess.run(["claude", "plugin", "validate", str(REPO)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Validation passed" in out.stdout + out.stderr


# ---------------------------------------------------------------------------
# 5. Filing guide
# ---------------------------------------------------------------------------
def _scenario(name, efile_total=7):
    spec = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    s = BusinessReturnState(profile=EntityProfile(**spec["profile"]),
                            shareholders=[Shareholder(**sh) for sh in spec["shareholders"]],
                            inputs_1120s=Form1120SInputs(**spec["inputs"]))
    from arcatax.business.efile_screen import screen
    s.efile_screen, _ = screen(EfileScreenAnswers(forms_941=efile_total - 1), RULES, 2026)
    return spec["expected"], s


def _entries(guide, title_start):
    secs = [sec for sec in guide["sections"] if sec["title"].startswith(title_start)]
    assert secs, title_start
    return {e["where"]: e for sec in secs for e in sec["entries"]}


@pytest.mark.parametrize("name", ["S1_simple_profitable", "S5_rental_activity", "S6_capital_gain",
                                  "S9_net_negative_adjustment", "S10_form_8949_path"])
def test_guide_values_equal_frozen_scenario_values(name):
    exp, s = _scenario(name)
    g = build_guide(s, compute_1120s(s, RULES), RULES)
    p1 = _entries(g, "Form 1120-S, page 1")
    for line, v in exp["page1"].items():
        hit = [e for w, e in p1.items() if w.startswith(f"Line {line},")]
        if v or hit:
            assert hit and hit[0]["enter"] == v, f"{name} page 1 line {line}"
    k = _entries(g, "Schedule K")
    for line, v in exp["schedule_k"].items():
        hit = [e for w, e in k.items() if w.startswith(f"Line {line},")]
        if v:
            assert hit and hit[0]["enter"] == v, f"{name} K line {line}"
    for nick, e in exp["k1"].items():
        k1 = _entries(g, f"Schedule K-1 for '{nick}'")
        assert k1["Item G, current year allocation percentage"]["enter"] == e.get("item_g", k1[
            "Item G, current year allocation percentage"]["enter"][:-1]) + "%"
        if e.get("1"):
            assert k1["Box 1, Ordinary business income (loss)"]["enter"] == e["1"]
        v = k1["Box 17 code V, section 199A information (attach statement)"]["enter"]
        assert f"QBI {e['qbi']};" in v and f"W-2 wages {e['w2_wages']};" in v
    m2 = _entries(g, "Schedule M-2, column (a)")
    for line, v in exp["schedule_m2_a"].items():
        hit = [e for w, e in m2.items() if w.startswith(f"Line {line},")]
        assert hit[0]["enter"] == v, f"{name} M-2 line {line}"
    sd = exp.get("schedule_d")
    if sd:
        d = _entries(g, "Schedule D")
        assert d["Line 7, net short-term capital gain (loss)"]["enter"] == sd["7"]
        assert d["Line 15, net long-term capital gain (loss)"]["enter"] == sd["15"]
    if "form_8949" in exp:
        for box, e in exp["form_8949"].items():
            tot = _entries(g, f"Form 8949, {'Part I' if box in 'ABC' else 'Part II'}, Box {box}")["Line 2 totals"]
            assert tot["enter"] == f"(d) {e['d']}; (e) {e['e']}; (g) {e['g']}; (h) {e['h']}"
    if "form_8825" in exp:
        t = _entries(g, "Form 8825, totals")
        assert t["Line 23, to Schedule K line 2"]["enter"] == exp["form_8825"]["23"]
    if "schedule_l" in exp:
        L = _entries(g, "Schedule L")
        assert L["Line 15, Total assets (beginning / end)"]["enter"] == \
            f"{exp['schedule_l']['beginning']['15']} / {exp['schedule_l']['end']['15']}"
        assert _entries(g, "Schedule M-1")["Line 8, Income (loss) (Schedule K, line 18)"]["enter"] == \
            exp["schedule_m1"]["8"]


def test_guide_top_note_not_computed_and_state_lines():
    _, s = _scenario("S1_simple_profitable")
    g = build_guide(s, compute_1120s(s, RULES), RULES)
    md = g["markdown"]
    assert md.count("checked against the final 2026 forms") == 1 and md.index("follow the 2025") < md.index("## ")
    assert "is not yet computed" not in md                                # Form 1125-A is computed now
    assert "State returns are not covered" in md
    assert "Not shown" in g["filing"]["mailing_address"] and "irs.gov/Form1120S" in g["filing"]["mailing_address"]
    assert "Kansas City" not in md and "Ogden" not in md                 # addresses withheld (2025 instructions)


def test_guide_efile_required_has_no_mailing_address():
    _, s = _scenario("S1_simple_profitable", efile_total=12)
    g = build_guide(s, compute_1120s(s, RULES), RULES)
    assert g["filing"]["status"] == "efile_required" and "mailing_address" not in g["filing"]
    assert "ArcaTax does not e-file" in g["filing"]["how_to_file"] and "preparer" in g["title"]
    assert "Hardship waiver" in g["markdown"]


def test_guide_waits_for_efile_screen():
    _, s = _scenario("S1_simple_profitable")
    s.efile_screen = None
    g = build_guide(s, compute_1120s(s, RULES), RULES)
    assert g["status"] == "efile_screen_needed" and "sections" not in g


def test_guide_output_has_no_identifiers():
    from arcatax.core.privacy import contains_sensitive
    for name in ("S1_simple_profitable", "S5_rental_activity", "S10_form_8949_path"):
        _, s = _scenario(name)
        g = build_guide(s, compute_1120s(s, RULES), RULES)
        assert not contains_sensitive({"sections": g["sections"], "markdown_body": g["markdown"].split(
            "## How to file")[0]})


# ---------------------------------------------------------------------------
# Inventory question (Form 1125-A not computed)
# ---------------------------------------------------------------------------
def test_inventory_yes_now_asks_the_form_1125a_questions(tmp_path, monkeypatch):
    _, s = _scenario("S1_simple_profitable")
    s.inputs_1120s = s.inputs_1120s.model_copy(update={"sells_products_or_holds_inventory": True})
    s.profile = s.profile.model_copy(update={"accounting_method": "accrual"})
    from arcatax.business.engine_1120s import NeedsAnswer
    with pytest.raises(NeedsAnswer, match="Form 1125-A"):
        compute_1120s(s, RULES)


def test_inventory_unanswered_marks_lines_2_and_3_not_final():
    _, s = _scenario("S1_simple_profitable")
    s.inputs_1120s = s.inputs_1120s.model_copy(update={"sells_products_or_holds_inventory": None})
    r = compute_1120s(s, RULES)
    assert r["page1_lines_2_3_final"] is False
    g = build_guide(s, r, RULES)
    p1 = _entries(g, "Form 1120-S, page 1")
    for line in ("2", "3"):
        e = [e for w, e in p1.items() if w.startswith(f"Line {line},")][0]
        assert "NOT FINAL" in e["note"]
    _, s2 = _scenario("S1_simple_profitable")                          # answered "no": lines are final
    p1 = _entries(build_guide(s2, compute_1120s(s2, RULES), RULES), "Form 1120-S, page 1")
    assert not any("NOT FINAL" in e.get("note", "") for e in p1.values())


def test_inventory_question_is_asked_early_by_status(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    biz.upsert_business(EntityProfile(nickname="shop co"))
    qs = biz.get_business_status()["businesses"][0]["open_questions"]
    assert any("[Inventory]" in q and "sell products or hold inventory" in q for q in qs)


# ---------------------------------------------------------------------------
# Server guide tools and export
# ---------------------------------------------------------------------------
def test_export_writes_private_file_under_business_returns(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    spec = yaml.safe_load((SCEN / "S1_simple_profitable.yaml").read_text())
    eid = biz.upsert_business(EntityProfile(**spec["profile"]))["entity_id"]
    for sh in spec["shareholders"]:
        biz.upsert_shareholder(eid, Shareholder(**sh))
    biz.upsert_1120s_inputs(eid, Form1120SInputs(**spec["inputs"]))
    assert biz.export_business_filing_guide(eid)["status"] == "efile_screen_needed"     # nothing written yet
    biz.screen_efile_mandate(eid, EfileScreenAnswers(forms_w2=1, forms_941=4, form_940=1))
    out = biz.export_business_filing_guide(eid)
    path = tmp_path / "ArcaTax" / "business_returns" / eid / "2026_Form1120S_filing_guide.md"
    assert out["ok"] and path.exists() and out["saved_to"] == f"business_returns/{eid}/2026_Form1120S_filing_guide.md"
    assert (path.stat().st_mode & 0o777) == 0o600
    assert biz.get_business_filing_guide(eid)["markdown"] == path.read_text()
    assert biz.purge_business_data("DELETE ARCATAX BUSINESS DATA")["deleted"] and not path.exists()


# ---------------------------------------------------------------------------
# 6. Wheel
# ---------------------------------------------------------------------------
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")
def test_wheel_bundles_business_skill_and_rules(tmp_path):
    out = subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(tmp_path), str(REPO)],
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    import zipfile
    names = zipfile.ZipFile(next(tmp_path.glob("*.whl"))).namelist()
    assert "arcatax/_bundled_skills/business-interview/SKILL.md" in names
    assert "arcatax/_bundled_rules/2026/business/form_1120s.yaml" in names
    assert "arcatax/business/filing_guide.py" in names
