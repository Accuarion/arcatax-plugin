"""Form 1065 through the tools: e-file check, filing guide, the official 2026 PDFs. Made-up data only."""

import shutil
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml
from pypdf import PdfReader

from arcatax.business import mcp_server as biz
from arcatax.business.engine_1065 import compute_1065
from arcatax.business.pdf_1065 import NETS, form_values, k1_values
from arcatax.business.pdf_forms import blank_path, field_map
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import (
    BusinessReturnState, EfileScreenAnswers, EntityProfile, Form1065Inputs, Form1120SInputs, Liabilities, Partner, Shareholder,
    save_entity,
)
from arcatax.core.paths import project_root

SCEN = Path(__file__).parent / "scenarios" / "business" / "1065"
BLANK = Path(__file__).parent / "irs_blank"
SCENARIOS = sorted(p.stem for p in SCEN.glob("*.yaml"))
RULES = load_business_rules(2026, "form_1065")


def _ready(name, w2=1, **screen):
    sp = yaml.safe_load((SCEN / f"{name}.yaml").read_text())
    s = BusinessReturnState(profile=EntityProfile(**sp["profile"]), partners=[Partner(**p) for p in sp["partners"]],
                            inputs_1065=Form1065Inputs(**sp["inputs"]))
    if s.inputs_1065.sells_products_or_holds_inventory is None:
        s.inputs_1065.sells_products_or_holds_inventory = False
    for p in s.partners:
        p.liabilities_beginning = p.liabilities_beginning or Liabilities(recourse=11)
        p.liabilities_end = p.liabilities_end or Liabilities(recourse=12, nonrecourse=13)
    save_entity(s)
    biz.screen_efile_mandate(s.entity_id, EfileScreenAnswers(forms_w2=w2, **screen))
    return s, compute_1065(s, RULES)


def _blanks():
    for form, name in (("1065", "f1065.pdf"), ("1065_k1", "f1065sk1.pdf")):
        dest = blank_path(form, 2026)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BLANK / name, dest)


def _read(rel):
    fields = PdfReader(str(project_root() / rel)).get_fields()
    fmap = field_map(2026)["1065_k1" if "_K1_" in rel else "1065"]
    got = {k: str(fields[f["field"]].get("/V") or "") for k, f in fmap.items()}
    mapped = {f["field"] for f in fmap.values()}
    other = {n for n, f in fields.items() if f.get("/FT") and n not in mapped and str(f.get("/V") or "") not in ("", "/Off")}
    return {k: v for k, v in got.items() if v not in ("", "/Off")}, other


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_figure_lands_on_its_own_field_and_nothing_else_is_filled(name):
    _blanks()
    s, r = _ready(name)
    out = biz.fill_business_forms(s.entity_id)
    assert out["ok"], out
    show = r["schedule_b"]["q4_answer_yes"] is not True
    want = [form_values(s, r)] + [k1_values(k, show) for k in r["k1s"]]
    assert len(out["files"]) == len(want) == 1 + len(s.partners)
    for f, w in zip(out["files"], want):
        fmap = field_map(2026)["1065_k1" if "_K1_" in f["file"] else "1065"]
        got, other = _read(f["file"])
        assert got == {k: fmap[k].get("check", v) for k, v in w.items()} and not other


def test_printed_columns_add_up():
    name = next(n for n in SCENARIOS if _ready(n)[1]["schedule_l"])
    s, r = _ready(name)
    v = form_values(s, r)

    def n(key):
        return D(v.get(key, 0))
    for col in "bd":
        assets = sum(n(f"l.{x}.{col}") for x in ("1", "2b", "3", "4", "5", "6", "7a", "7b", "8", "9b", "10b", "11", "12b", "13"))
        assert assets == n(f"l.14.{col}") == n(f"l.22.{col}")
    assert NETS and n("m1.1") + n("m1.2") + n("m1.3") + n("m1.4") == n("m1.5")
    assert n("m1.5") - n("m1.6") - n("m1.7") == n("m1.9") == n("an.1")
    assert n("m2.1") + n("m2.2a") + n("m2.3") + n("m2.4") - n("m2.6a") - n("m2.7") == n("m2.9")


def test_guide_shows_every_nonzero_figure_and_asks_for_the_representative():
    s, r = _ready("P2_guaranteed_payment")
    g = biz.get_business_filing_guide(s.entity_id)
    assert g["ok"] and "partnership representative" in g["markdown"]
    assert g["waiting_on"] == ["Form 4562"] and "NOT READY TO FILE" in g["markdown"] and "Mailing address" not in g["markdown"]
    page = {e["where"]: e["enter"] for sec in g["sections"] if sec["title"] == "Form 1065, page 1" for e in sec["entries"]}
    assert page["Line 23, Ordinary business income (loss)"] == r["page1"]["23"]
    for k1 in r["k1s"]:
        sec = next(x for x in g["sections"] if x["title"] == f"Schedule K-1 for '{k1['nickname']}'")
        shown = {e["enter"] for e in sec["entries"]}
        assert {int(v) for n, v in k1["boxes"].items() if n != "20Z" and v} <= shown
    (m2,) = [x for x in g["sections"] if x["title"].startswith("Schedule M-2 line 7")]
    assert sum(e["enter"] for e in m2["entries"]) == r["schedule_m2"]["7"]
    assert biz.export_business_filing_guide(s.entity_id)["saved_to"].endswith("2026_Form1065_filing_guide.md")


@pytest.mark.parametrize("name", SCENARIOS)
def test_guide_builds_for_every_scenario(name):
    s, _ = _ready(name)
    assert biz.get_business_filing_guide(s.entity_id)["ok"]


def test_efile_check_speaks_about_the_partnership_and_counts_partners():
    s, _ = _ready("P2_guaranteed_payment", w2=25)
    g = biz.get_business_filing_guide(s.entity_id)
    assert g["filing"]["status"] == "efile_required" and "The partnership files 26 returns" in g["filing"]["how_to_file"]
    assert "Form 1065" in g["title"] and "corporation" not in g["filing"]["how_to_file"]
    out = biz.screen_efile_mandate(s.entity_id, EfileScreenAnswers(over_100_partners=True))
    assert out["status"] == "efile_required" and "more than 100 partners" in out["decision"]
    assert "Do not mail" in (_blanks() or biz.fill_business_forms(s.entity_id))["filing_status"]


def test_tools_for_the_other_kind_of_business_are_refused():
    s, _ = _ready("P2_guaranteed_payment")
    e = s.entity_id
    assert "partnership" in biz.calculate_1120s_return(e)["error"]
    assert not biz.upsert_1120s_inputs(e, Form1120SInputs())["ok"]
    assert not biz.upsert_shareholder(e, Shareholder(nickname="x"))["ok"]
    corp = biz.upsert_business(EntityProfile(nickname="the corp"))["entity_id"]
    assert "S corporation" in biz.calculate_1065_return(corp)["error"]
    assert not biz.upsert_partner(corp, Partner(nickname="x"))["ok"] and not biz.upsert_1065_inputs(corp, Form1065Inputs())["ok"]


def test_interview_path_from_empty():
    e = biz.upsert_business(EntityProfile(nickname="the llc", entity_type="partnership"))["entity_id"]
    assert "question" in biz.calculate_1065_return(e)
    sp = yaml.safe_load((SCEN / "P2_guaranteed_payment.yaml").read_text())
    for p in sp["partners"]:
        out = biz.upsert_partner(e, Partner(**p))
    assert len(out["partners"]) == len(sp["partners"])
    out = biz.upsert_1065_inputs(e, Form1065Inputs(**{**sp["inputs"], "has_special_allocations": True}))
    assert "special allocation" in out["out_of_scope"][0]
    biz.upsert_1065_inputs(e, Form1065Inputs(**sp["inputs"]))
    assert biz.calculate_1065_return(e)["ok"]
    assert biz.remove_partner(e, out["partners"][0]["id"])["ok"] and "question" in biz.calculate_1065_return(e)
