"""Form 8949 and the Schedule D sale lines, and the IRS draft fallback."""
from datetime import date

from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import Form1099B, TaxpayerProfile, TaxReturnState


def _sale(name="10 sh", **k):
    return Form1099B(description=name, **({"term": "short", "proceeds": 1000, "cost_basis": 600,
                                           "date_sold": date(2026, 5, 1), "basis_reported": True} | k))


def _build(*sales):
    state = TaxReturnState(profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1985),
                           forms_1099=list(sales))
    found, _ = sp.schedules(state, compute_return(state))
    return {s.form + s.suffix: s for s in found}


def test_clean_reported_sales_go_straight_to_schedule_d():
    forms = _build(_sale(), _sale(term="long"))
    d = forms["schedule_d"].lines
    assert not forms["schedule_d"].skip and "form_8949" not in forms
    assert (d["1a_h"], d["8a_h"], d["16"]) == (400, 400, 800)


def test_wash_sales_and_unreported_basis_go_on_8949():
    forms = _build(_sale(wash_sale_loss_disallowed=50), _sale(term="long", basis_reported=False, digital_asset=True))
    page = forms["form_8949"].lines
    assert (page["box_A"], page["1_f_1"], page["1_g_1"], page["1_h_1"]) == ("/1", "W", 50, 450)
    assert page["box_K"] == "/5"
    assert (forms["schedule_d"].lines["1b_h"], forms["schedule_d"].lines["9_h"]) == (450, 400)


def test_twelve_sales_need_a_second_copy():
    forms = _build(*[_sale(f"lot {n}", basis_reported=False) for n in range(12)])
    assert forms["form_8949_2"].lines["1_a_1"] == "lot 11"


def test_unanswered_basis_question_blocks_both_forms():
    assert "box 12" in _build(_sale(basis_reported=None))["schedule_d"].skip
