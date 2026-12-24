from urllib.parse import unquote

import pytest

from arcatax.personal import feedback
from arcatax.personal.schema import W2Document, load_state, save_state


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)


def test_draft_is_addressed_but_not_sent():
    out = feedback.draft("problem", "Form 8949 is blank", "The PDF for 2026 skips line 1 of Schedule D.")
    assert out["to"] == "arcatax@accuarion.com" and out["sent"] is False
    assert out["subject"] == "ArcaTax problem: Form 8949 is blank"
    assert "line 1 of Schedule D." in out["body"] and out["removed_something"] is False
    assert unquote(out["mailto_link"]).startswith("mailto:arcatax@accuarion.com?subject=ArcaTax problem")


@pytest.mark.parametrize("private", [
    "123-45-6789", "12-3456789", "pat@example.com", "801-555-0100", "$85,000", "85000", "85,000.50", "85k", "$400",
    "/Users/pat/ArcaTax/tax_docs/w2.pdf",
])
def test_identifiers_amounts_and_paths_are_removed(private):
    out = feedback.draft("problem", f"Wrong total {private}", f"It shows {private} on the W-2.")
    text = out["subject"] + out["body"] + unquote(out["mailto_link"])
    assert private not in text and out["removed_something"] is True
    assert f"It shows [redacted] on the W-2." in out["body"]
    assert "W-2" in out["body"]


def test_saved_nicknames_are_removed():
    state = load_state(2026)
    state.w2s.append(W2Document(employer_name="Riverbend job"))
    save_state(state)
    out = feedback.draft("idea", "riverbend JOB is missing", "My Riverbend job W-2 did not import.")
    assert "riverbend" not in (out["subject"] + out["body"]).lower()


def test_nothing_from_the_return_is_added():
    state = load_state(2026)
    state.w2s.append(W2Document(employer_name="Riverbend job", box1_wages=85000))
    save_state(state)
    out = feedback.draft("question", "Is AMT covered?", "Is AMT covered?")
    assert "85" not in out["body"] and "Riverbend" not in out["body"]


@pytest.mark.parametrize("kind,summary,details", [("rant", "a", "b"), ("idea", " ", "b"), ("idea", "a", "x" * 1501)])
def test_bad_input_is_refused(kind, summary, details):
    with pytest.raises(ValueError):
        feedback.draft(kind, summary, details)
