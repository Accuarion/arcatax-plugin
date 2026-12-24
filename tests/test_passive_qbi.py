"""Losses suspended by the passive rules stay out of QBI (Treas. Reg. 1.199A-3(b)(1)(iv)). Made-up data.

Worked by hand. Single, wages 120,000, shop profit 30,000, so modified AGI before the rentals is
120,000 + 30,000 - 2,120 (half of 4,239 self-employment tax) = 147,880 and the special allowance is
25,000 - 50% x (147,880 - 100,000) = 1,060.
  Rental A lost 20,000 and rental B 10,000 (both active participation); passive K-1 loss 15,000. Total 45,000.
  Form 8582 Part VI: allowance 1,060 shared 2:1, so A 706.67 and B 353.33. Left: A 19,293.33, B 9,646.67, K-1 15,000.
  Part VII: 43,940 is unallowed, exactly what is left, so A is allowed 706.67, B 353.33 and the K-1 nothing.
"""

from decimal import Decimal as D

import pytest

from arcatax.personal.engine import compute_return
from arcatax.personal.schema import (
    ScheduleCBusiness, ScheduleERental, ScheduleK1_1120S, TaxpayerProfile, TaxReturnState, W2Document,
)


def _run(wages, rentals=(), k1s=()):
    return compute_return(TaxReturnState(
        profile=TaxpayerProfile(filing_status="single", taxpayer_birth_year=1980), w2s=[W2Document(box1_wages=D(wages))],
        schedule_c=[ScheduleCBusiness(name="shop", gross_receipts=D(30000))], schedule_e=list(rentals), k1_1120s=list(k1s)))


def _rental(name, rent, interest):
    return ScheduleERental(property_description=name, rents_received=D(rent), qbi_trade_or_business=True,
                           expenses={"mortgage_interest": D(interest)})


def _k1(box1, basis=100000, **kw):
    return ScheduleK1_1120S(entity_nickname="corp", box1_ordinary_business_income=D(box1), material_participation=False,
                            stock_basis_start_of_year=D(basis), **kw)


def _shop_qbi(r):
    return next(b["qbi"] for b in r["form_8995"]["businesses"] if b["business"] == "shop")


def test_fully_suspended_rental_loss_leaves_the_qbi_deduction_alone():
    alone, with_loss = _run(160000), _run(160000, [_rental("A", 10000, 30000)])
    assert with_loss["schedule_e"]["passive_suspended"] == 20000
    assert with_loss["line_13b"] == alone["line_13b"] == 5576            # 20% x (30,000 - 2,120)


def test_partly_allowed_losses_count_only_the_allowed_part():
    r = _run(120000, [_rental("A", 0, 20000), _rental("B", 0, 10000)], [_k1(-15000)])
    assert r["schedule_e"]["passive_allowed"] == -1060 and r["schedule_e"]["passive_suspended"] == 43940
    assert _shop_qbi(r) == 27880 - 1060
    assert r["line_13b"] == 5364                                         # 20% x 26,820


def test_a_gain_frees_losses_and_is_shared_over_what_is_left():
    # No allowance at these wages. C gains 9,000; A and B lost 30,000, so 21,000 is suspended: A 14,000, B 7,000.
    # QBI: 27,880 + 9,000 - 6,000 - 3,000 = 27,880.
    r = _run(160000, [_rental("A", 0, 20000), _rental("B", 0, 10000), _rental("C", 9000, 0)])
    assert r["schedule_e"]["passive_allowed"] == 0 and r["schedule_e"]["passive_suspended"] == 21000
    assert r["line_13b"] == 5576


@pytest.mark.parametrize("override", [None, D(-15000)])
def test_passive_k1_loss_with_and_without_its_own_qbi_figure(override):
    r = _run(160000, k1s=[_k1(-15000, qbi_override=override)])
    assert r["schedule_e"]["passive_suspended"] == 15000 and r["line_13b"] == 5576


def test_allowed_loss_still_reduces_qbi():
    # 70,000 wages: the whole 10,000 loss is allowed, so QBI is 27,880 - 10,000 = 17,880.
    r = _run(70000, [_rental("A", 0, 10000)])
    assert r["schedule_e"]["passive_suspended"] == 0 and r["line_13b"] == 3576
