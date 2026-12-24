"""ScheduleK1_1120S.corporation_name was renamed to entity_nickname; legacy values are dropped, not carried over."""
import json
from decimal import Decimal as D

from arcatax.engine import get_missing_or_clarifying_questions
from arcatax.schema import (FilingStatus, ScheduleK1_1120S, TaxReturnState, W2Document, load_state)


def test_legacy_corporation_name_is_blanked_and_file_rewritten(tmp_path):
    p = tmp_path / "return_2026.json"
    p.write_text(json.dumps({"tax_year": 2026, "k1_1120s": [
        {"id": "k1-a", "corporation_name": "Acme Widgets Holdings LLC", "box1_ordinary_business_income": "1000"}]}))
    s = load_state(path=p)
    k = s.k1_1120s[0]
    assert k.entity_nickname == "" and k.label == "K-1 k1-a"
    assert k.box1_ordinary_business_income == D(1000)
    on_disk = p.read_text()
    assert "corporation_name" not in on_disk and "Acme" not in on_disk


def test_new_field_round_trips():
    k = ScheduleK1_1120S(id="k1-b", entity_nickname="my S corp")
    assert ScheduleK1_1120S.model_validate_json(k.model_dump_json()).label == "my S corp"


def test_blank_nickname_does_not_match_every_w2():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.w2s.append(W2Document(employer_name="day job", box1_wages=D(50000)))
    s.k1_1120s.append(ScheduleK1_1120S(id="k1-c", box1_ordinary_business_income=D(20000)))
    qs = get_missing_or_clarifying_questions(s)
    assert any("Do you receive a W-2 from this S corp" in q for q in qs)


FAKE = "Zyxwv Fictional Holdings Corp"


def _legacy_return(name: str) -> str:
    return json.dumps({"tax_year": 2026, "k1_1120s": [
        {"id": "k1-x", "corporation_name": name, "box1_ordinary_business_income": "500"}]})


def test_name_removed_from_return_and_all_backups(tmp_path):
    import os
    from arcatax.schema import pop_migration_notes
    pop_migration_notes()
    ud = tmp_path / "user_data"
    bdir = ud / "backups"
    bdir.mkdir(parents=True)
    live = ud / "return_2026.json"
    live.write_text(_legacy_return(FAKE))
    snaps = []
    for i in range(4):
        f = bdir / f"return_2026010{i}-120000-000000.json"
        f.write_text(_legacy_return(FAKE))
        os.utime(f, (1_700_000_000 + i, 1_700_000_000 + i))
        snaps.append(f)
    clean = bdir / "return_20260105-120000-000000.json"       # already clean: left alone
    clean.write_text(json.dumps({"tax_year": 2026}))
    broken = bdir / "return_20260106-120000-000000.json"       # cannot be parsed: deleted and reported
    broken.write_text('{"corporation_name": "' + FAKE + '", ')

    load_state(path=live)

    hits = [p for p in tmp_path.rglob("*") if p.is_file() and FAKE in p.read_text(errors="ignore")]
    assert hits == []
    for i, f in enumerate(snaps):                              # rotation kept: same names and mtimes
        assert f.exists() and int(f.stat().st_mtime) == 1_700_000_000 + i
        assert json.loads(f.read_text())["k1_1120s"][0]["entity_nickname"] == ""
    assert clean.exists() and not broken.exists()
    notes = pop_migration_notes()
    assert len(notes) == 1 and broken.name in notes[0] and FAKE not in notes[0]


def test_empty_nickname_regression_label_and_questions():
    """An empty nickname must not print as '' nor match every W-2 employer in the owner-wage check."""
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.w2s.append(W2Document(employer_name="anything at all", box1_wages=D(1)))
    s.k1_1120s.append(ScheduleK1_1120S(id="k1-e", entity_nickname="  ",
                                       box1_ordinary_business_income=D(1000), box16d_distributions=D(10)))
    qs = get_missing_or_clarifying_questions(s)
    assert any("Do you receive a W-2 from this S corp" in q for q in qs)
    assert not any("K-1 ''" in q or "K-1 '  '" in q for q in qs)
