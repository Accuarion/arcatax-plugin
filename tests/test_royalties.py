"""Royalties: Schedule E line 4, not passive, investment income."""
from decimal import Decimal as D

import pytest

from arcatax.personal import schedule_pdfs as sp
from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (RentalExpenses, ScheduleERental, ScheduleK1_1120S, TaxpayerProfile,
                                     TaxReturnState, W2Document)


def _state(**kw):
    return TaxReturnState(tax_year=2026, profile=TaxpayerProfile(filing_status="single"), **kw)


def test_royalty_net_is_income_and_counts_for_niit():
    royalty = ScheduleERental(id="r", property_description="mineral rights", royalties_received=D(12000),
                              expenses=RentalExpenses(taxes=D(2000)))
    r = compute_return(_state(schedule_e=[royalty], w2s=[W2Document(box1_wages=D(250000))]))
    assert r["line_8"] == 10000
    assert r["form_8960"]["net_investment_income"] == 10000
    lines = {x.form: x for x in sp.schedules(_state(schedule_e=[royalty]),
                                             compute_return(_state(schedule_e=[royalty])))[0]}["schedule_e"].lines
    assert (lines["4_A"], lines["23b"], lines["26"]) == (12000, 12000, 10000)


def test_a_k1_royalty_prints_in_part_1():
    k = ScheduleK1_1120S(id="s", entity_nickname="my corp", box6_royalties=D(3000))
    state = _state(k1_1120s=[k])
    r = compute_return(state)
    assert r["line_8"] == 3000
    sheet = {x.form: x for x in sp.schedules(state, r)[0]}["schedule_e"]
    assert not sheet.skip, sheet.skip
    assert sheet.lines["4_A"] == sheet.lines["26"] == sheet.lines["41"] == 3000


def test_royalty_is_not_mixed_with_rent():
    with pytest.raises(ValueError):
        ScheduleERental(property_description="x", rents_received=D(1), royalties_received=D(1))
