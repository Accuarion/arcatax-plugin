"""Asset lists on business returns: the figure lands on Form 1120-S line 14 and Form 8825 line 14."""
from datetime import date
from decimal import Decimal as D

import yaml

from arcatax.business import asset_books
from arcatax.business.schema import BusinessReturnState, EntityProfile, Form1120SInputs, RentalProperty
from arcatax.core.depreciation import DepreciableAsset as A


def asset(category="computer_office", cost=10000, **kw):
    return A(description="item", category=category, cost=D(cost), placed_in_service=date(2026, 3, 1), **kw)


def test_assets_fill_the_return_and_each_rental():
    rental = RentalProperty(nickname="duplex", property_type=2,
                            assets=[asset("residential_building", 275000)])
    state = BusinessReturnState(
        profile=EntityProfile(nickname="the S corp"),
        inputs_1120s=Form1120SInputs(depreciation=D(5), rental_properties=[rental],
                                     assets=[asset(section_179=D(4000), no_bonus=True)]))
    out, detail, warnings = asset_books.apply(state)
    assert out.inputs_1120s.depreciation == 1200                        # 6,000 x 20%; the 4,000 passes through
    assert out.inputs_1120s.rental_properties[0].depreciation == 7917   # 27.5-year, placed in March: 2.879%
    assert set(detail) == {"business", "duplex"}
    assert any("replaced by 1,200" in w for w in warnings)
    assert state.inputs_1120s.depreciation == 5
    assert asset_books.apply(out)[0].inputs_1120s.depreciation == 1200


def test_no_assets_leaves_the_typed_figure():
    state = BusinessReturnState(profile=EntityProfile(nickname="co"), inputs_1120s=Form1120SInputs(depreciation=D(7)))
    assert asset_books.apply(state)[0] is state


def test_section_179_goes_to_schedule_k_and_the_k1s_and_is_held_to_income():
    from test_business_m1b import SCEN, _state, compute_1120s, RULES

    spec = yaml.safe_load((SCEN / "S1_simple_profitable.yaml").read_text())
    plain = compute_1120s(_state(spec), RULES)
    spec["inputs"]["assets"] = [asset(cost=8000, section_179=D(8000)).model_dump()]
    spec["inputs"]["depreciation"] = 0
    r = compute_1120s(_state(spec), RULES)
    assert r["schedule_k"]["11"] == 8000
    assert sum(k["boxes"]["11"] for k in r["k1s"]) == 8000
    assert r["page1"]["14"] == 0                                        # 179 is not on the depreciation line
    assert r["schedule_k"]["18"] == plain["schedule_k"]["18"] + plain["page1"]["14"] - 8000

    spec["inputs"]["section_179_carryover"] = 10_000_000
    held = compute_1120s(_state(spec), RULES)
    assert held["schedule_k"]["11"] == max(D(0), held["page1"]["22"] + held["page1"]["7"])
    assert any("carries to 2027" in w for w in held["warnings"])


def test_section_179_on_the_1065_k1s():
    from test_business_1065 import run, spec

    sp = spec("P2_guaranteed_payment")
    plain = run(sp)
    sp["inputs"]["assets"] = [asset(cost=1000, section_179=D(1000)).model_dump()]
    sp["inputs"]["depreciation"] = 0
    r = run(sp)
    assert r["schedule_k"]["12"] == 1000
    assert sum(k["boxes"]["12"] for k in r["k1s"]) == 1000
    assert r["schedule_k"]["14a"] == plain["schedule_k"]["14a"] + plain["page1"]["16a"]   # each partner deducts 179


def test_business_results_with_an_asset_list_are_json():
    import json

    from test_business_1065 import run, spec

    from arcatax.business.mcp_server import _jsonable

    sp = spec("P1_equal_members")
    sp["inputs"]["assets"] = [asset().model_dump()]
    json.dumps(_jsonable(run(sp)))


def test_form_4562_for_a_partnership_leaves_179_out_of_line_22():
    from test_business_1065 import run, spec

    from arcatax.core import depreciation
    from arcatax.personal import schedule_pdfs as sp_pdf

    sp = spec("P2_guaranteed_payment")
    sp["inputs"]["assets"] = [asset(cost=3000, section_179=D(1000), no_bonus=True).model_dump()]
    sp["inputs"]["depreciation"] = 0
    r = run(sp)
    sheet = sp_pdf._form_4562(r["depreciation"]["business"], depreciation.rules(2026)["section_179"], "Form 1065",
                              r["page1"]["16a"], 1, pass_through=True)
    assert not sheet.skip, sheet.skip
    assert (sheet.lines["12"], sheet.lines["22"]) == (1000, 400)          # 2,000 x 20%


def test_the_partnership_fill_writes_form_4562(tmp_path, monkeypatch):
    from test_business_1065 import spec, state

    from arcatax.business import pdf_4562
    from arcatax.business.engine_1065 import compute_1065
    from arcatax.business.rules import load_business_rules
    from test_schedule_pdfs import _fake_blank

    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path))
    _fake_blank("form_4562")
    sp = spec("P1_equal_members")
    sp["inputs"]["assets"] = [asset().model_dump()]
    st = state(sp)
    r = compute_1065(st, load_business_rules(2026, "form_1065"))
    out = pdf_4562.fill(st, r, tmp_path, download=False)
    assert not out["not_filled"], out
    assert len(out["files"]) == 1
