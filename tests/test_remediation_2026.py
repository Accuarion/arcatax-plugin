"""Fixes from the 2026 pre-submission audit: half-year mileage, line 32, saved-label privacy, deduction lines.
Synthetic data only; expected figures are worked out by hand in the comments."""

import asyncio
import json
from decimal import Decimal as D

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError

from arcatax import mcp_server as m
from arcatax.engine import IncompleteReturnError, compute_return, get_missing_or_clarifying_questions
from arcatax.filing_guide import build_guide
from arcatax.pdf_filler import load_field_map, resolve_fields
from arcatax.personal.engine import load_rules
from arcatax.schema import (
    Dependent,
    FilingStatus,
    Form1099DIV,
    Form1099INT,
    Form1099NEC,
    Form1099R,
    ItemizedDeductions,
    ScheduleCBusiness,
    ScheduleERental,
    TaxReturnState,
    W2Document,
    load_state,
    save_state,
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    return tmp_path / "ArcaTax"


def single(birth_year=1985, wages=0, withheld=0) -> TaxReturnState:
    s = TaxReturnState()
    s.profile.filing_status = FilingStatus.SINGLE
    s.profile.taxpayer_birth_year = birth_year
    s.profile.dependents_confirmed = True
    if wages:
        s.w2s.append(W2Document(employer_name="day job", box1_wages=D(wages), box2_federal_withheld=D(withheld),
                                box3_ss_wages=D(wages), box5_medicare_wages=D(wages)))
    return s


def business(**vehicle) -> ScheduleCBusiness:
    return ScheduleCBusiness(id="sc", name="design work", gross_receipts=D(20000), vehicle=vehicle)


# --- mileage ---------------------------------------------------------------------------------------------
def test_mileage_uses_each_half_years_rate():
    s = single()
    s.schedule_c.append(business(business_miles_h1=1000, business_miles_h2=2000))
    r = compute_return(s)
    assert r["schedule_c"][0]["net_profit"] == D(17755)            # 1,000 x 0.725 + 2,000 x 0.76 = 2,245
    sc = next(x for x in build_guide(s, r, load_rules(2026))["sections"] if x["form"].startswith("Schedule C"))
    line9 = next(e for e in sc["entries"] if "Line 9" in e["where"])
    assert line9["enter"] == 2245 and "0.725" in json.dumps(line9) and "0.76/" in json.dumps(line9)


def test_parking_and_tolls_are_added_to_standard_mileage():
    s = single()
    s.schedule_c.append(business(business_miles_h1=1000, business_miles_h2=2000, parking_and_tolls=100))
    r = compute_return(s)
    assert r["schedule_c"][0]["net_profit"] == D(17655)            # 2,245 of mileage + 100
    sc = next(x for x in build_guide(s, r, load_rules(2026))["sections"] if x["form"].startswith("Schedule C"))
    line9 = next(e for e in sc["entries"] if "Line 9" in e["where"])
    assert line9["enter"] == 2345 and "parking and tolls" in json.dumps(line9)


@pytest.mark.parametrize("vehicle", [{"business_miles": 3000},
                                     {"business_miles": 3000, "business_miles_h1": 1000, "business_miles_h2": 500}])
def test_full_year_miles_are_refused_not_guessed(home, vehicle):
    s = single()
    s.schedule_c.append(business(**vehicle))
    with pytest.raises(IncompleteReturnError, match="July 1, 2026"):
        compute_return(s)
    assert any("business_miles_h1" in q for q in get_missing_or_clarifying_questions(s))
    out = m.upsert_schedule_c(business(**vehicle))
    assert out["ok"] is False and load_state().schedule_c == []    # nothing was saved


def test_a_return_saved_with_full_year_miles_still_opens_and_asks(home):
    s = single()
    s.schedule_c.append(business(business_miles=3000))
    save_state(s)
    assert any("business_miles_h1" in q for q in m.get_return_status()["open_questions"])
    assert m.calculate_1040_return()["ok"] is False


def test_matching_total_or_actual_expenses_need_no_split():
    s = single()
    s.schedule_c.append(business(business_miles=3000, business_miles_h1=1000, business_miles_h2=2000))
    assert compute_return(s)["schedule_c"][0]["net_profit"] == D(17755)
    s.schedule_c[0] = business(business_miles=3000, use_standard_mileage=False)
    assert compute_return(s)["schedule_c"][0]["net_profit"] == D(20000)


# --- charity, senior deduction, QBI ----------------------------------------------------------------------
def test_charity_is_on_12f_or_schedule_a_never_both():
    s = single(wages=50000)
    s.itemized = ItemizedDeductions(charity_cash=D(5000))
    r = compute_return(s)
    assert r["deduction_method"] == "standard" and r["line_12f"] == 1000                 # capped at 1,000
    s.itemized = ItemizedDeductions(charity_cash=D(5000), home_mortgage_interest=D(20000))
    r = compute_return(s)
    assert r["deduction_method"] == "itemized" and r["line_12f"] == 0
    assert r["line_12e"] == 20000 + 5000 - 250                                           # 0.5% of 50,000 AGI


@pytest.mark.parametrize("wages, senior", [(75000, 6000), (100000, 4500), (175000, 0)])
def test_senior_deduction_phases_out_on_13a(wages, senior):
    r = compute_return(single(birth_year=1955, wages=wages))                             # 6% of AGI over 75,000
    assert r["line_13a"] == senior and r["line_13b"] == 0
    assert r["line_14"] == r["line_12e"] + r["line_12f"] + r["line_13a"] + r["line_13b"]


def test_qbi_is_20_percent_below_the_threshold():
    s = single()
    s.schedule_c.append(ScheduleCBusiness(id="sc", name="design work", gross_receipts=D(60000)))
    r = compute_return(s)                                  # SE tax 8,478, half 4,239; QBI 55,761
    assert r["line_11"] == 55761 and r["line_13a"] == 0
    assert r["line_13b"] == 7932                           # 20% of taxable income 39,661, less than 20% of QBI


def test_qbi_minimum_is_for_active_qualified_businesses_only():
    def qbi(wages, receipts, **kw):
        s = single(wages=wages)
        s.schedule_c.append(ScheduleCBusiness(id="sc", name="side work", gross_receipts=D(receipts), **kw))
        return compute_return(s)["line_13b"]
    assert qbi(50000, 1500) == 400                          # 20% of about 1,394 is 279, so the 400 minimum applies
    assert qbi(50000, 900) < 400                            # under 1,000 of active QBI: no minimum
    assert qbi(50000, 1500, material_participation=False) < 400
    assert qbi(400000, 60000, is_sstb=True) == 0            # above the phase-in range it is not a qualified business
    assert qbi(16000, 1500) == 400                          # the minimum is not reduced by the 20% income limit


# --- total tax, refund, owed, line 32 --------------------------------------------------------------------
@pytest.mark.parametrize("withheld, refund, owed", [(5000, 1177, 0), (3000, 0, 823)])
def test_total_tax_and_refund_or_owed(withheld, refund, owed):
    r = compute_return(single(wages=50000, withheld=withheld))      # taxable 33,900, tax table 3,823
    assert r["line_24a"] == r["line_24c"] == 3823
    assert (r["line_34"], r["line_37"]) == (refund, owed)
    assert r["line_32a"] == r["line_32c"] == 0 and not [w for w in r["warnings"] if "Schedule 3-A" in w]


def test_refundable_child_credit_fills_line_32_and_warns_about_schedule_3a():
    s = single(wages=20000)
    s.profile.filing_status = FilingStatus.HOH
    s.profile.dependents = [Dependent(name="Sam", birth_year=2018)]
    r = compute_return(s)
    assert r["line_28"] > 0 and r["line_32a"] == r["line_32c"] == r["line_28"]
    assert r["line_33"] == r["line_25d"] + r["line_26"] + r["line_32c"]
    assert any("Schedule 3-A" in w and "lower" in w for w in r["warnings"])
    g = build_guide(s, r, load_rules(2026))
    assert any(x["form"].startswith("Schedule 3-A") for x in g["sections"])


def test_line_32_maps_to_the_2026_fields_and_leaves_32b_alone():
    tips = {"f2_31": "32a. Add lines 27a, 28, 29, 30, and 31.",
            "f2_32": "32b. Amount from Schedule 3-A. If you entered an amount on line 27a, 28, 29, or 30, attach Sch. 3-A.",
            "f2_33": "32c. Subtract line 32b from line 32a.",
            "f2_34": "33. Add lines 25d, 26, and 32c. These are your total payments."}
    got, missing = resolve_fields(dict.fromkeys(tips, {}), load_field_map(), {"line_32a", "line_32c", "line_33"}, tips)
    assert got == {"line_32a": ["f2_31"], "line_32c": ["f2_33"], "line_33": ["f2_34"]} and not missing


# --- labels never hold identifiers -----------------------------------------------------------------------
BAD = ["123-45-6789", "12-3456789", "12 Main St", "Springfield, IL 62704", "pat@example.com"]
LABELS = [lambda v: Dependent(name=v, birth_year=2015), lambda v: W2Document(employer_name=v),
          lambda v: Form1099INT(payer=v), lambda v: Form1099DIV(payer=v), lambda v: Form1099NEC(payer=v),
          lambda v: Form1099R(payer=v, box7_codes="7"), lambda v: ScheduleCBusiness(name=v),
          lambda v: ScheduleERental(property_description=v)]


@pytest.mark.parametrize("make", LABELS)
def test_identifier_shaped_labels_are_rejected_everywhere(make):
    for bad in BAD:
        with pytest.raises(ValidationError, match="short nickname"):
            make(bad)
    make("condo")


def test_labels_saved_by_an_older_version_are_redacted_and_the_return_still_opens(home):
    s = single(wages=50000)
    s.schedule_e.append(ScheduleERental(id="r", property_description="condo", rents_received=D(100)))
    path = save_state(s)
    old = json.loads(path.read_text())
    old["w2s"][0]["employer_name"], old["schedule_e"][0]["property_description"] = "12-3456789", "12 Main St"
    path.write_text(json.dumps(old))
    out = m.get_return_status()
    text = json.dumps(out)
    assert "12-3456789" not in text and "12 Main St" not in text and "2 saved label(s)" in text
    assert load_state().w2s[0].box1_wages == 50000                                       # amounts untouched
    for f in path.parent.rglob("*.json"):                                                # live file and snapshots
        assert "12-3456789" not in f.read_text() and "12 Main St" not in f.read_text()


def test_a_rejected_label_is_not_echoed_in_the_tool_error(home):
    async def call():
        async with create_connected_server_and_client_session(m.mcp._mcp_server) as c:
            return await c.call_tool("upsert_w2", {"w2": {"employer_name": "123-45-6789", "box1_wages": 1}})
    res = asyncio.run(call())
    assert res.isError and "short nickname" in res.content[0].text and "123-45-6789" not in res.content[0].text
