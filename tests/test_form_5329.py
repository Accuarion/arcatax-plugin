"""Form 5329 Part I: exceptions to the early distribution tax."""
from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import Form1099R, TaxpayerProfile, TaxReturnState


def _state(**r):
    return TaxReturnState(
        profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1985),
        forms_1099=[Form1099R(payer="old 401k", box1_gross_distribution=20000, box2a_taxable_amount=20000,
                              box7_codes="1", **r)])


def test_partial_exception_taxes_the_rest_and_fills_part_i():
    state = _state(early_exception_claimed="yes", early_exception_amount=8000, early_exception_number="05")
    result = compute_return(state)
    assert result["schedule_2"]["line_8_additional_tax_on_retirement_distributions"] == 1200
    assert result["schedule_2"]["form_5329_required"] is True
    form = next(s for s in sp.schedules(state, result)[0] if s.form == "form_5329")
    assert form.lines == {"1": 20000, "2": 8000, "2_number": "05", "3": 12000, "4": 1200}


def test_no_exception_needs_no_form():
    result = compute_return(_state(early_exception_claimed="no"))
    assert not result["form_5329"] and result["schedule_2"]["form_5329_required"] is False
