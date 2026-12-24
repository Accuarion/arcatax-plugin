import json
from decimal import Decimal as D

import synth
from arcatax import mcp_server as m
from arcatax.schema import (Dependent, FilingStatus, Form1099B, ScheduleCBusiness, ScheduleCExpenses, ScheduleERental,
                            ScheduleK1_1120S, TaxReturnState, W2Document, save_state)
from test_engine_2026 import mfj_sample


def test_guide_lists_forms_in_order_with_check_figures_matching_the_engine(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path))
    save_state(mfj_sample())
    g = m.get_filing_guide()
    assert g["ok"]
    forms = [s["form"] for s in g["sections"]]
    assert forms[0].startswith("Form 1040") and forms[1].startswith("Form W-2")
    assert any("Schedule D" in f for f in forms) and any("Schedule E" in f for f in forms) and any("8995" in f for f in forms)
    checks = {(c["form"], c["line"]): c["expected"] for c in g["check_figures"]}
    calc = m.calculate_1040_return()["result"]
    assert checks[("Form 1040", "11")] == calc["line_11"] == 227000
    assert checks[("Form 1040", "16")] == calc["line_16"] == 28450
    assert checks[("Form 1040", "34")] == calc["line_34"] == 1550
    w2 = next(s for s in g["sections"] if s["form"].startswith("Form W-2"))
    assert {"where": "Box 1 Wages, tips, other compensation", "enter": 150000} in w2["entries"]


def test_guide_never_claims_to_file_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path))
    save_state(mfj_sample())
    g = m.get_filing_guide()
    text = g["markdown"].lower()
    assert "does not e-file" in text
    for forbidden in ("arcatax e-files", "we e-file", "arcatax will file", "arcatax files your", "submit through arcatax", "filed by arcatax"):
        assert forbidden not in text


def test_guide_covers_schedule_c_rental_itemized_and_children(tmp_path, monkeypatch):
    from arcatax.schema import ItemizedDeductions
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path))
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.MFJ
    s.profile.dependents = [Dependent(name="kid", birth_year=2018)]
    s.w2s.append(W2Document(employer_name="job", box1_wages=D(90000), box5_medicare_wages=D(90000)))
    s.schedule_c.append(ScheduleCBusiness(name="Design", gross_receipts=D(40000),
                                          expenses=ScheduleCExpenses(supplies=D(2000), meals=D(1000))))
    s.schedule_e.append(ScheduleERental(property_description="Duplex", rents_received=D(24000)))
    s.itemized = ItemizedDeductions(real_estate_taxes=D(30000), home_mortgage_interest=D(15000), state_local_income_or_sales_tax=D(9000))
    save_state(s)
    g = m.get_filing_guide()
    forms = " | ".join(x["form"] for x in g["sections"])
    for needed in ("Schedule C", "Schedule SE", "Schedule E", "Schedule A", "Schedule 8812", "Schedule 1 "):
        assert needed in forms, forms
    c = next(x for x in g["sections"] if x["form"].startswith("Schedule C"))
    assert {"where": "Line 24b Meals (50% deductible amount)", "enter": 500} in c["entries"]
    assert {"where": "Line 22 Supplies", "enter": 2000} in c["entries"]


def test_guide_requires_filing_status(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path))
    out = m.get_filing_guide()
    assert out["ok"] is False and out["open_questions"]


def test_every_tool_output_is_free_of_identity_data_after_ingesting_a_synthetic_w2(tmp_path, monkeypatch):
    """The privacy centerpiece: run the whole tool surface after ingesting a W-2 full of fake identifiers."""
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.setattr("arcatax.core.form_gate.bundled_forms_dir", lambda: None)
    docs = tmp_path / "ArcaTax" / "tax_docs"
    docs.mkdir(parents=True)
    synth.l1_irs_grid(docs / "Jane_Testwell_W2.pdf")
    synth.f1099_int(docs / "Jane_Testwell_1099INT.pdf")
    outputs = {}
    outputs["scan"] = m.scan_intake_folder()
    ids = [d["doc_id"] for d in outputs["scan"]["documents"]]
    for i, did in enumerate(ids):
        outputs[f"extract{i}"] = m.extract_document(did)
        outputs[f"confirm{i}"] = m.confirm_extraction(did, confirmed_by_user=True)
    outputs["profile"] = m.update_filing_profile(filing_status="single", taxpayer_birth_year=1990, dependents=[])
    outputs["status"] = m.get_return_status()
    outputs["calc"] = m.calculate_1040_return()
    outputs["guide"] = m.get_filing_guide()
    outputs["export"] = m.export_filing_packet()
    outputs["purge_preview"] = m.purge_all_data()
    outputs["set_folder"] = m.set_intake_folder(str(docs))
    for name, payload in outputs.items():
        text = json.dumps(payload, default=str)
        for bad in synth.FORBIDDEN + ["Jane_Testwell"]:
            assert bad not in text, f"{bad!r} leaked in tool '{name}'"
    txf = (tmp_path / "ArcaTax" / "returns" / "2026_return.txf").read_text()
    for bad in synth.FORBIDDEN:
        assert bad not in txf, f"{bad!r} leaked into the TXF export"
    saved = (tmp_path / "ArcaTax" / "user_data" / "return_2026.json").read_text()
    for bad in synth.FORBIDDEN:
        assert bad not in saved
