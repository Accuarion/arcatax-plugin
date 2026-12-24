"""Proof obligations for document intake:
  1. Every tool output, the saved return and the pending files are free of SSN/name/address/EIN/account data.
  2. Wherever a document is not read with certainty, NO values come back (fail safe), across many layouts.
  3. Nothing reaches the return until the user confirms.
"""

import json
import shutil
from pathlib import Path

import pytest

import synth
from arcatax import intake, mcp_server as m
from arcatax.privacy import contains_sensitive, deep_scrub
from arcatax.schema import load_state

NAMEY = "Jane_Testwell_W2.pdf"          # file names often contain people's names; they must never be echoed


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "ArcaTax"
    monkeypatch.setenv("ARCATAX_HOME", str(home))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    (home / "tax_docs").mkdir(parents=True)
    return home


def drop(env: Path, builder, name=NAMEY, **kw) -> Path:
    p = env / "tax_docs" / name
    builder(p, **kw)
    return p


def only_doc_id() -> str:
    docs = m.scan_intake_folder()["documents"]
    assert len(docs) == 1
    return docs[0]["doc_id"]


def assert_no_identity(obj, where=""):
    text = json.dumps(obj, default=str)
    for bad in synth.FORBIDDEN + [NAMEY, "Testwell"]:
        assert bad not in text, f"{bad!r} leaked {where}"
    assert not contains_sensitive(obj), f"identifier-shaped string {where}: {text[:200]}"


# ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("layout", sorted(synth.WORKING_W2_LAYOUTS))
def test_w2_layouts_read_correctly_and_leak_nothing(env, layout):
    drop(env, synth.WORKING_W2_LAYOUTS[layout])
    scan = m.scan_intake_folder()
    assert_no_identity(scan, "in scan")
    assert scan["documents"][0]["kind_guess"] == "W-2"
    doc_id = scan["documents"][0]["doc_id"]

    out = m.extract_document(doc_id)
    assert out["ok"] and out["status"] == "read_needs_confirmation", out
    assert {b["key"]: b["amount"] for b in out["boxes"]} == synth.GOOD_NUM
    assert_no_identity(out, "in extract")

    # nothing is in the return until the user confirms
    assert load_state().w2s == []
    assert m.get_return_status()["pending_unconfirmed_documents"] == 1
    assert m.confirm_extraction(doc_id, confirmed_by_user=False)["status"] == "needs_user_confirmation"
    assert load_state().w2s == []

    saved = m.confirm_extraction(doc_id, confirmed_by_user=True, alias="day job")
    assert saved["ok"] and saved["status"] == "saved"
    assert_no_identity(saved, "in confirm")
    w2 = load_state().w2s[0]
    assert float(w2.box1_wages) == 52310.45 and w2.employer_name == "day job"

    m.update_filing_profile(filing_status="single", taxpayer_birth_year=1990, dependents=[])
    for name, payload in (("status", m.get_return_status()), ("calc", m.calculate_1040_return())):
        assert_no_identity(payload, f"in {name}")

    # the stored return and every file the tools wrote contain no identity data either
    for f in (env / "user_data").rglob("*.json"):
        if f.name == "intake_index.json":
            continue                                    # local-only map from opaque id to the user's own file path
        assert_no_identity(f.read_text(), f"in {f.name}")


@pytest.mark.parametrize("layout", sorted(synth.FAIL_SAFE_W2_LAYOUTS))
def test_unreliable_documents_fail_safe_with_no_values(env, layout):
    drop(env, synth.FAIL_SAFE_W2_LAYOUTS[layout])
    doc_id = only_doc_id()
    out = m.extract_document(doc_id)
    assert out["ok"] is False and out["status"] == "could_not_read", out
    assert "type the values" in out["message"]
    text = json.dumps(out)
    for amount in ("52310", "52,310", "6120", "3243", "758.5", "4243", "7000"):
        assert amount not in text, f"amount {amount} leaked from an unreadable document"
    assert "boxes" not in out
    assert_no_identity(out)
    assert intake.pending_count() == 0                    # nothing pending, nothing guessed


def test_reason_codes_for_fail_safe_cases(env):
    reasons = {}
    for name, builder in synth.FAIL_SAFE_W2_LAYOUTS.items():
        for f in (env / "tax_docs").glob("*"):
            f.unlink()
        drop(env, builder)
        reasons[name] = m.extract_document(only_doc_id())["reason_code"]
    assert reasons == {"copies_disagree": "doc_ambiguous_or_missing_boxes", "image_only_scan": "doc_needs_ocr",
                       "wrapped_label": "doc_ambiguous_or_missing_boxes", "inconsistent_values": "doc_inconsistent_values",
                       "wrong_year": "doc_wrong_tax_year"}


def test_ocr_fallback_feeds_the_same_parser(env, monkeypatch):
    """A scan has no text layer; with an OCR engine present the same label/amount rules apply."""
    scan = drop(env, synth.l6_image_only, name="scan.pdf")
    reference = env / "ref.pdf"
    synth.l5_labels_left_values_far_right(reference)
    fake_pages = intake.pdf_pages(reference)
    monkeypatch.setattr(intake, "OCR_ENGINE", lambda p: fake_pages)
    out = m.extract_document(only_doc_id())
    assert out["ok"] and out["read_with_ocr"] is True
    assert {b["key"]: b["amount"] for b in out["boxes"]} == synth.GOOD_NUM
    assert_no_identity(out)
    assert scan.exists()


def test_corrupt_file_error_is_generic_and_leaks_no_filename(env):
    p = env / "tax_docs" / NAMEY
    p.write_bytes(b"%PDF-1.4\n" + b"\x00garbage" * 50)
    docs = m.scan_intake_folder()["documents"]
    out = m.extract_document(docs[0]["doc_id"])
    assert out["ok"] is False
    assert_no_identity(out)


def test_composite_and_unsupported_forms_are_declined(env):
    drop(env, synth.composite_int_div)
    out = m.extract_document(only_doc_id())
    assert out["reason_code"] == "doc_composite_or_unsupported" and "boxes" not in out


def test_1099s_read_and_qualified_dividends_not_confused_with_ordinary(env):
    expected = {
        synth.f1099_int: {"box1_interest": 1250.75, "box3_us_obligations_interest": 300.0,
                          "box4_federal_withheld": 0.0, "box8_tax_exempt_interest": 45.10},
        synth.f1099_div: {"box1a_ordinary_dividends": 2000.0, "box1b_qualified_dividends": 1500.0,
                          "box2a_capital_gain_distributions": 400.0, "box4_federal_withheld": 0.0,
                          "box5_section_199a_dividends": 120.0},
        synth.f1099_nec: {"box1_nonemployee_compensation": 18500.0, "box4_federal_withheld": 0.0},
    }
    for builder, want in expected.items():
        for f in (env / "tax_docs").glob("*"):
            f.unlink()
        drop(env, builder, name="Jane_Testwell_1099.pdf")
        doc_id = only_doc_id()
        out = m.extract_document(doc_id)
        got = {b["key"]: b["amount"] for b in out["boxes"]}
        assert out["ok"] and {k: v for k, v in got.items() if k in want} == want, out
        assert_no_identity(out)
        assert m.confirm_extraction(doc_id, confirmed_by_user=True)["ok"]
    state = load_state()
    assert len(state.forms_1099) == 3


def test_corrections_alias_guard_and_idempotent_confirm(env):
    drop(env, synth.l2_vendor_rows)
    doc_id = only_doc_id()
    m.extract_document(doc_id)
    bad = m.confirm_extraction(doc_id, confirmed_by_user=True, corrections={"not_a_box": 1})
    assert bad["ok"] is False
    ok = m.confirm_extraction(doc_id, confirmed_by_user=True, alias="900-12-3456",
                              corrections={"box2_federal_withheld": 6000})
    assert ok["ok"]
    w2 = load_state().w2s[0]
    assert w2.employer_name == "W-2"                     # an SSN-shaped alias is refused
    assert float(w2.box2_federal_withheld) == 6000
    # re-extract + re-confirm replaces, not duplicates
    m.scan_intake_folder()
    m.extract_document(doc_id)
    m.confirm_extraction(doc_id, confirmed_by_user=True)
    assert len(load_state().w2s) == 1


def test_discard_pending_leaves_return_untouched(env):
    drop(env, synth.l1_irs_grid)
    doc_id = only_doc_id()
    m.extract_document(doc_id)
    assert m.discard_pending(doc_id)["discarded"] is True
    assert intake.pending_count() == 0 and load_state().w2s == []


def test_set_intake_folder_guards(env, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    (tmp_path / "h" / "Documents" / "taxes").mkdir(parents=True)
    (tmp_path / "h" / ".ssh").mkdir()
    assert m.set_intake_folder(str(tmp_path / "h"))["ok"] is False                 # home itself
    assert m.set_intake_folder("/etc")["ok"] is False                              # outside home
    assert m.set_intake_folder(str(tmp_path / "h" / ".ssh"))["ok"] is False        # denied location
    ok = m.set_intake_folder(str(tmp_path / "h" / "Documents" / "taxes"))
    assert ok["ok"] and ok["intake_folder"] == "~/Documents/taxes"
    assert str(tmp_path) not in json.dumps(ok)


def test_doc_ids_are_never_mangled_by_the_scrubber(tmp_path):
    """Regression: hex ids with long digit runs used to be redacted, making documents unreachable at random."""
    for i in range(300):
        f = tmp_path / f"f{i}.pdf"
        f.write_bytes(f"%PDF-{i}-{i * 7919}".encode())
        did = intake._file_id(f)
        assert deep_scrub(did) == did and not any(ch.isdigit() for ch in did)


def test_scrubber_catches_identifier_shapes():
    dirty = {"a": "SSN 900-12-3456", "b": ["EIN 98-7654321", "acct 4111222233334444"], "c": "call 801-555-0100",
             "d": "me@example.com", "amount": 52310.45, "ok": "Box 1 Wages"}
    clean = deep_scrub(dirty)
    assert not contains_sensitive(clean)
    assert clean["amount"] == 52310.45 and clean["ok"] == "Box 1 Wages"
    for bad in ("900-12-3456", "98-7654321", "4111222233334444", "801-555-0100", "me@example.com"):
        assert bad not in json.dumps(clean)


def test_purge_removes_pending_extractions_too(env):
    drop(env, synth.l1_irs_grid)
    doc_id = only_doc_id()
    m.extract_document(doc_id)
    assert intake.pending_count() == 1
    m.purge_all_data("DELETE ALL ARCATAX DATA")
    assert intake.pending_count() == 0 and not (env / "user_data").exists()
    assert (env / "tax_docs" / NAMEY).exists()           # the user's original is theirs; never deleted
