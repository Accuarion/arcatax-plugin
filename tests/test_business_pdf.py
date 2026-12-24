"""The official 2026 Form 1120-S and K-1, filled from made-up returns. tests/irs_blank/ holds the IRS's blank forms."""

import shutil
from decimal import Decimal as D
from pathlib import Path

import pytest
from pypdf import PdfReader

from arcatax.business import mcp_server as biz
from arcatax.business import pdf_forms
from arcatax.business.engine_1120s import compute_1120s
from arcatax.business.pdf_forms import FORMS, FormLayoutError, blank_path, field_map, form_values, k1_values
from arcatax.business.rules import load_business_rules
from arcatax.business.schema import EfileScreenAnswers, save_entity
from arcatax.core.paths import project_root
from test_k1_handoff import SCEN, _business

BLANK = Path(__file__).parent / "irs_blank"
NAMES = {"1120s": "f1120s.pdf", "1120s_k1": "f1120ssk.pdf"}
SCENARIOS = sorted(p.stem for p in SCEN.glob("*.yaml"))


def _blanks():
    for form, name in NAMES.items():
        dest = blank_path(form, 2026)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BLANK / name, dest)


def _ready(name, w2=1):
    s, d = _business(name)
    s.inputs_1120s.sells_products_or_holds_inventory = bool(s.inputs_1120s.sells_products_or_holds_inventory)
    save_entity(s)
    biz.screen_efile_mandate(s.entity_id, EfileScreenAnswers(forms_w2=w2))
    return s, d


def _read(rel):
    """{field map key: value} actually stored in a filled PDF, and the fields outside the map that hold anything."""
    form = "1120s_k1" if "_K1_" in rel else "1120s"
    fields = PdfReader(str(project_root() / rel)).get_fields()
    fmap = field_map(2026)[form]
    got = {k: str(fields[f["field"]].get("/V") or "") for k, f in fmap.items()}
    mapped = {f["field"] for f in fmap.values()}
    other = {n for n, f in fields.items() if f.get("/FT") and n not in mapped and str(f.get("/V") or "") not in ("", "/Off")}
    return {k: v for k, v in got.items() if v not in ("", "/Off")}, other


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_figure_lands_on_its_own_field_and_nothing_else_is_filled(name):
    _blanks()
    s, _ = _ready(name)
    out = biz.fill_business_forms(s.entity_id)
    assert out["ok"], out
    r = compute_1120s(s, load_business_rules(2026))
    want = [form_values(s, r)] + [k1_values(k) for k in r["k1s"]]
    assert len(out["files"]) == len(want)
    checks = {k: f["check"] for k, f in field_map(2026)["1120s"].items() if "check" in f}
    for f, w in zip(out["files"], want):
        got, other = _read(f["file"])
        assert got == {k: checks.get(k, v) for k, v in w.items()} and not other


def test_hand_checked_loss_year_on_the_form():
    _blanks()
    s, d = _ready("S2_loss_year")
    out = biz.fill_business_forms(s.entity_id)
    main, _ = _read(out["files"][0]["file"])
    k1, _ = _read(out["files"][1]["file"])
    assert main["p1.22"] == main["k.1"] == "-21357" and main["m2a.4"] == "21357"     # M-2 line 4 has printed parentheses
    assert main["b11.yes"] == "/1" and "b11.no" not in main and "l.15.d" not in main
    assert k1["box.1"] == "-12814" and k1["G"] == "60.0000" and k1["H.end"] == "60"
    assert (k1["box.17.1.code"], k1["box.17.1.amount"]) == ("A", "300")
    assert (k1["box.17.2.code"], k1["box.17.2.amount"]) == ("V*", "STMT")


def test_balance_sheet_nets_and_m1_totals():
    name = next(n for n in SCENARIOS if _result(n)["schedule_l"])
    s, _ = _business(name)
    r = _result(name)
    v = form_values(s, r)
    end = r["schedule_l"]["end"]
    for contra, cost in pdf_forms.NETS.items():
        if end[contra] or end[cost]:
            assert D(v[f"l.{contra}.d"]) == end[cost] - end[contra]
    net = sum(D(v.get(f"l.{n}.d", 0)) for n in ("1", "2b", "3", "4", "5", "6", "7", "8", "9", "10b", "11b", "12", "13b", "14"))
    assert net == D(v["l.15.d"]) == D(v["l.27.d"])                                  # the printed column really adds up
    m = r["schedule_m1"]
    assert D(v["m1.1"]) + D(v.get("m1.2", 0)) + D(v.get("m1.3", 0)) == D(v["m1.4"]) == m["4"]


def _result(name):
    s, _ = _business(name)
    return compute_1120s(s, load_business_rules(2026))


def test_refusals(monkeypatch):
    s, _ = _business("S2_loss_year")
    assert biz.fill_business_forms(s.entity_id)["status"] == "efile_screen_needed"
    biz.screen_efile_mandate(s.entity_id, EfileScreenAnswers(forms_w2=1))
    monkeypatch.setattr(pdf_forms.urllib.request, "urlopen", lambda *a, **k: pytest.fail("no download without a yes"))
    assert biz.fill_business_forms(s.entity_id)["status"] == "blank_forms_needed"
    _blanks()
    s.efile_screen = None
    s.inputs_1120s.sells_products_or_holds_inventory = None
    save_entity(s)
    biz.screen_efile_mandate(s.entity_id, EfileScreenAnswers(forms_w2=1))
    assert "inventory" in biz.fill_business_forms(s.entity_id)["question"]


def test_efile_required_is_said_plainly():
    _blanks()
    s, _ = _ready("S2_loss_year", w2=25)
    assert "Do not mail" in biz.fill_business_forms(s.entity_id)["filing_status"]


def test_wrong_year_or_changed_layout_fills_nothing(monkeypatch):
    _blanks()
    s, _ = _ready("S2_loss_year")
    changed = field_map(2026)
    changed["1120s_k1"]["box.1"]["description"] = "something else"
    monkeypatch.setattr(pdf_forms, "field_map", lambda year: changed)
    out = biz.fill_business_forms(s.entity_id)
    assert not out["ok"] and "changed" in out["error"]
    assert not list((project_root() / "business_returns").rglob("*.pdf*"))
    shutil.copyfile(BLANK / NAMES["1120s_k1"], blank_path("1120s", 2026))           # the wrong form under the right name
    assert biz.fill_business_forms(s.entity_id)["status"] == "blank_forms_needed"


def test_a_figure_without_a_place_is_refused(tmp_path):
    with pytest.raises(FormLayoutError, match="no place"):
        pdf_forms._fill("1120s", 2026, BLANK / NAMES["1120s"], {"k.99": "5"}, tmp_path / "x.pdf")
    assert set(FORMS) == {*NAMES, "1065", "1065_k1"}
