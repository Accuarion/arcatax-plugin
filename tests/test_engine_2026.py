"""Hand-checked 2026 scenarios. Every expected number below is derived by hand in the comments
from Rev. Proc. 2025-32 (brackets, standard deduction, capital gains thresholds) - not by running the engine.
"""

from decimal import Decimal as D

import pytest

from arcatax.engine import (
    IncompleteReturnError,
    bracket_tax,
    compute_return,
    get_missing_or_clarifying_questions,
    load_rules,
    regular_tax,
    tax_table_midpoint,
)
from arcatax.schema import (
    Dependent,
    FilingStatus,
    Form1099B,
    Form1099INT,
    ScheduleCBusiness,
    ScheduleK1_1120S,
    TaxReturnState,
    W2Document,
    load_state,
    save_state,
)


@pytest.fixture(scope="module")
def rules():
    return load_rules(2026)


def mfj_sample() -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.MFJ
    s.profile.taxpayer_birth_year = 1980
    s.profile.spouse_birth_year = 1982
    s.profile.dependents_confirmed = True
    s.w2s.append(W2Document(
        employer_name="Acme", box1_wages=D(150000), box2_federal_withheld=D(25000),
        box3_ss_wages=D(150000), box4_ss_withheld=D(9300),
        box5_medicare_wages=D(150000), box6_medicare_withheld=D(2175)))
    s.forms_1099.append(Form1099B(description="LT lot", term="long", proceeds=D(30000), cost_basis=D(10000)))
    s.forms_1099.append(Form1099B(description="ST lot", term="short", proceeds=D(5000), cost_basis=D(8000)))
    s.k1_1120s.append(ScheduleK1_1120S(
        entity_nickname="Spouse Co", box1_ordinary_business_income=D(60000), w2_wages=D(40000)))
    s.payments.estimated_tax_payments = D(5000)
    return s


def test_mfj_wages_schedule_d_and_scorp_k1():
    r = compute_return(mfj_sample())
    # Schedule D: LT +20,000, ST -3,000 -> net +17,000, all of it taxed at preferential rates
    assert r["line_7"] == 17000
    assert r["schedule_d"]["gain_taxed_at_preferential_rates"] == 17000
    # Income: 150,000 + 17,000 + 60,000 (K-1 via Sch 1 line 8)
    assert r["line_8"] == 60000
    assert r["line_9"] == 227000
    assert r["line_10"] == 0 and r["line_11"] == 227000
    # Standard deduction MFJ, no one 65+ or blind
    assert r["deduction_method"] == "standard" and r["line_12e"] == 32200
    # QBI: below the 403,500 threshold -> 20% x 60,000 = 12,000
    # (income cap 20% x (194,800 - 17,000) = 35,560 is not binding)
    assert r["line_13b"] == 12000
    assert r["line_14"] == 44200 and r["line_15"] == 182800
    # Ordinary TI = 165,800: 2,480 + 12%*(100,800-24,800)=9,120 + 22%*65,000=14,300 -> 25,900
    # Pref 17,000 sits above the 98,900 zero-rate cap -> 15% = 2,550.  Total 28,450
    q = r["qdcg_worksheet"]
    assert q["ordinary_taxable_income"] == 165800
    assert q["amount_at_15pct"] == 17000 and q["amount_at_0pct"] == 0
    assert r["line_16"] == 28450
    # No SE tax, no NIIT (AGI 227,000 < 250,000), no Additional Medicare (150,000 < 250,000)
    assert r["line_23"] == 0 and r["line_24a"] == 28450
    # Payments: 25,000 withheld + 5,000 estimated = 30,000 -> refund 1,550
    assert r["line_25a"] == 25000 and r["line_26"] == 5000 and r["line_33"] == 30000
    assert r["line_34"] == 1550 and r["line_37"] == 0


def test_self_employment_tax_qbi_and_tax_table():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.schedule_c.append(ScheduleCBusiness(name="Consulting", gross_receipts=D(100000)))
    r = compute_return(s)
    # SE earnings 100,000 x .9235 = 92,350; SS 12.4% = 11,451.40; Medicare 2.9% = 2,678.15 -> 14,129.55 -> 14,130
    assert r["schedule_se"]["total_se_tax"] == 14130
    assert r["line_10"] == 7065                   # half of SE tax
    assert r["line_11"] == 92935
    # TI before QBI = 92,935 - 16,100 = 76,835; QBI = 100,000 - 7,065 = 92,935 -> 20% = 18,587
    # income cap = 20% x 76,835 = 15,367  (binding)
    assert r["line_13b"] == 15367
    assert r["line_15"] == 61468
    # Tax Table row 61,450-61,500, midpoint 61,475: 5,800 + 22% x 11,075 = 8,236.50 -> 8,237
    assert r["line_16"] == 8237
    assert r["line_23"] == 14130 and r["line_24a"] == 22367
    assert r["line_37"] == 22367


def test_niit_and_additional_medicare():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.w2s.append(W2Document(
        employer_name="BigCo", box1_wages=D(300000), box3_ss_wages=D(184500), box5_medicare_wages=D(300000),
        # 1.45% x 300,000 = 4,350 regular + 0.9% x 100,000 = 900 additional
        box6_medicare_withheld=D(5250)))
    s.forms_1099.append(Form1099INT(payer="Bank", box1_interest=D(10000)))
    r = compute_return(s)
    assert r["form_8959"]["total"] == 900          # 0.9% x (300,000 - 200,000)
    assert r["line_25c"] == 900                    # excess Medicare withheld is credited back
    assert r["form_8960"]["niit"] == 380           # 3.8% x min(NII 10,000, MAGI 310,000 - 200,000)
    assert r["line_23"] == 1280


def test_capital_loss_limit_and_carryover():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.forms_1099.append(Form1099B(description="loss", term="short", proceeds=D(1000), cost_basis=D(6000)))
    s.forms_1099.append(Form1099B(description="gain", term="long", proceeds=D(3000), cost_basis=D(2000)))
    r = compute_return(s)
    # ST -5,000, LT +1,000 -> net -4,000, only 3,000 deductible, 1,000 carries over as short-term
    assert r["line_7"] == -3000
    assert r["schedule_d"]["carryover_to_next_year"] == {"short_term": 1000, "long_term": 0}


def test_child_tax_credit_and_phaseout_none():
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.MFJ
    s.profile.dependents = [Dependent(name="Kid", birth_year=2018)]
    s.w2s.append(W2Document(employer_name="X", box1_wages=D(120000)))
    r = compute_return(s)
    assert r["line_19"] == 2200                    # tax is far above $2,200 so fully nonrefundable


def test_itemized_beats_standard_with_salt_cap(rules):
    from arcatax.schema import ItemizedDeductions
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.w2s.append(W2Document(employer_name="X", box1_wages=D(200000)))
    s.itemized = ItemizedDeductions(state_local_income_or_sales_tax=D(15000), real_estate_taxes=D(30000),
                                    home_mortgage_interest=D(10000))
    r = compute_return(s)
    # SALT paid 45,000 capped at 40,400 (AGI under 505,000) + mortgage 10,000 = 50,400 > 16,100
    assert r["schedule_a"]["salt_deductible"] == 40400
    assert r["deduction_method"] == "itemized" and r["line_12e"] == 50400


def test_bracket_and_table_helpers(rules):
    assert tax_table_midpoint(D(61468)) == 61475
    assert tax_table_midpoint(D(2990)) == 2987.5
    # Rev. Proc. 2025-32 MFJ table: "$11,600 plus 22% of the excess over $100,800"
    assert bracket_tax(D(100800), rules["brackets"]["mfj"]) == D("11600")
    assert bracket_tax(D(100000), rules["brackets"]["mfj"]) == D("11504")   # 2,480 + 12% x 75,200
    # Rate schedule above the Tax Table cutoff. IRS: $200,000 single = 17,966 + 24% x (200,000 - 105,700) = 40,598
    assert regular_tax(D(200000), rules["brackets"]["single"], rules) == 40598


def test_filing_status_required_and_questions():
    s = TaxReturnState()
    with pytest.raises(IncompleteReturnError):
        compute_return(s)
    qs = get_missing_or_clarifying_questions(s)
    assert any("filing status" in q for q in qs)
    assert any("No income documents" in q for q in qs)


def test_scorp_owner_without_w2_triggers_reasonable_comp_question():
    qs = get_missing_or_clarifying_questions(mfj_sample())
    assert any("reasonable" in q and "Spouse Co" in q for q in qs)


def test_state_roundtrip_and_upsert(tmp_path):
    s = mfj_sample()
    p = save_state(s, tmp_path / "return_2026.json")
    loaded = load_state(path=p)
    assert compute_return(loaded)["line_34"] == 1550
    w = loaded.w2s[0].model_copy(update={"box1_wages": D(160000)})
    assert loaded.upsert("w2s", w) is True and len(loaded.w2s) == 1


def test_k1_199a_fields_point_to_box_17_code_v():
    """2025 K-1 (Form 1120-S) instructions: section 199A items, including W-2 wages and UBIA, are box 17 code V;
    codes W-Z are reserved. Field help shown to Claude must not send users to a code W."""
    from arcatax.schema import ScheduleK1_1120S
    for name in ("qbi_override", "w2_wages", "ubia"):
        desc = ScheduleK1_1120S.model_fields[name].description or ""
        assert "code V" in desc and "code W" not in desc, name
