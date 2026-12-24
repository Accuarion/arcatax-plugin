"""Forms 1125-A and 8825 and business Schedule D are filled from the return."""
from decimal import Decimal as D

from arcatax.business import pdf_attachments
from arcatax.personal import schedule_pdfs as sp

ZERO_CELLS = {c: D(0) for c in "degh"}


def _result(form="1120s"):
    lines = {n: dict(ZERO_CELLS) for n in ("1a", "1b", "2", "3", "8a", "8b", "9", "10")}
    lines["8b"] = {"d": D(900), "e": D(400), "g": D(0), "h": D(500)}
    row = {"description": "shares", "date_acquired": "2020-01-02", "date_sold": "2026-03-04", "d": D(900),
           "e": D(400), "f": "", "g": D(0), "h": D(500)}
    return {"form": form,
            "form_1125a": {"lines": {"1": D(10), "2": D(100), "6": D(110), "7": D(20), "8": D(90)},
                           "line_9": {"9a": "cost"}},
            "form_8825": {"properties": [{"type_code": 1, "fair_rental_days": 365, "personal_use_days": 0,
                                          "lines": {"2a": D(12000), "2c": D(12000), "14": D(2000), "18": D(2000),
                                                    "19": D(10000)}}],
                          "20a": D(12000), "20b": D(2000), "21": D(0), "22a": D(0), "23": D(10000)},
            "schedule_d": {"lines": lines, "7": D(0), "13": D(0), "14": D(0), "15": D(500),
                           "form_8949": {"D": {"rows": [row]}}}}


def test_sheets_and_their_fields_exist():
    for form, name in (("1120s", "schedule_d_1120s"), ("1065", "schedule_d_1065")):
        sheets = {x.form: x for x in pdf_attachments.sheets(None, _result(form))}
        assert set(sheets) == {"form_1125a", "form_8825", name, "form_8949"}
        for sheet in sheets.values():
            assert not sheet.skip
            missing = set(sheet.lines) - set(sp.field_map(2026)[sheet.form])
            assert not missing, (sheet.form, missing)
        assert sheets[name].lines["15"] == 500
        assert sheets["form_8825"].lines["19_A"] == 10000


def test_each_8825_cell_has_its_own_field():
    fields = [v["field"] for v in sp.field_map(2026)["form_8825"].values()]
    assert len(fields) == len(set(fields))
