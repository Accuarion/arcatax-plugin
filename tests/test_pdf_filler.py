"""Offline checks of the PDF field-map resolver using descriptions copied from the IRS Form 1040 (2025)."""

from arcatax.pdf_filler import _leaf, load_field_map, resolve_fields

FAKE = {
    "p1.f1_47[0]": "Income. Attach Form(s) W-2 here. If you did not get a Form W-2, see instructions. 1a.",
    "p1.f1_70[0]": "7a. Capital gain or (loss). Attach Schedule D if required.",
    "p1.f1_71[0]": "7b. Amount.",
    "p1.f1_73[0]": "9. Add lines 1z, 2b, 3b, 4b, 5b, 6b, 7a, and 8. This is your total income.",
    "p1.f1_75[0]": "11a. Subtract line 10 from line 9. This is your adjusted gross income.",
    "p2.f2_01[0]": "Page 2. Tax and Credits. 11b. Amount from line 11a.",
    "p2.f2_07[0]": "16. 3. (specify).",
    "p2.f2_08[0]": "16. Amount.",
    "p2.f2_17[0]": "Payments and Refundable Credits. 25. Federal income tax withheld from: a. Form(s) W-2.",
    "p2.f2_21[0]": "26. 2025 estimated tax payments and amount applied from 2024 return.",
    "p2.f2_22[0]": "26. If you made estimated tax payments with your former spouse in 2025, enter their S S N:",
}


def test_resolver_picks_the_amount_fields_and_skips_look_alikes():
    fields = {k: {} for k in FAKE}
    m, missing = resolve_fields(fields, load_field_map(), {"line_1a", "line_7", "line_9", "line_11", "line_16",
                                                          "line_25a", "line_26", "line_37"}, FAKE)
    assert m["line_1a"] == ["p1.f1_47[0]"]
    assert m["line_7"] == ["p1.f1_70[0]"]                      # not 7b
    assert m["line_9"] == ["p1.f1_73[0]"]                      # "line 9." inside a sentence is not a label
    assert sorted(m["line_11"]) == ["p1.f1_75[0]", "p2.f2_01[0]"]   # 11a and 11b
    assert m["line_16"] == ["p2.f2_08[0]"]                     # not the "(specify)" field
    assert m["line_25a"] == ["p2.f2_17[0]"]
    assert m["line_26"] == ["p2.f2_21[0]"]                     # not the former-spouse SSN field
    assert missing == ["line_37"]


def test_leaf_name():
    assert _leaf("topmostSubform[0].Page1[0].f1_47[0]") == "f1_47"
