"""Depreciation (Form 4562): MACRS, Section 179, the special allowance and gain on a sale, from rules/<year>/depreciation.yaml.

Pure math on assets; nothing here reads a return. Not handled, and refused or warned instead: the gain on a
building or land improvement, trade-ins, a change in business use, leases, and fiscal or short tax years.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .paths import rules_path
from .privacy import label_problem

ZERO = Decimal(0)

Category = Literal["computer_office", "appliance_carpet", "furniture_equipment", "passenger_auto", "heavy_suv",
                   "truck_van", "land_improvement", "residential_building", "commercial_building"]
LIFE = {"computer_office": 5, "appliance_carpet": 5, "furniture_equipment": 7, "passenger_auto": 5, "heavy_suv": 5,
        "truck_van": 5, "land_improvement": 15, "residential_building": Decimal("27.5"), "commercial_building": 39}
BUILDINGS = ("residential_building", "commercial_building")
VEHICLES = ("passenger_auto", "heavy_suv", "truck_van")
ADS_5 = (10, 20, 20, 20, 20, 10)          # straight line, half-year: a vehicle used 50% or less for business


class DepreciableAsset(BaseModel):
    """One thing bought for the business or rental. Leave land out of the cost of a building."""
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    description: str = Field(max_length=80, description="Short, such as 'laptop'. No names or addresses.")
    category: Category = Field(description="passenger_auto is a car or light truck of 6,000 lb or less; heavy_suv "
                                           "is an SUV over 6,000 lb; truck_van is a heavier work truck or van")
    cost: Decimal = Field(ge=0, description="Full cost or depreciable basis; for a building, without the land")
    placed_in_service: date
    business_use_pct: Decimal = Field(default=Decimal(100), ge=0, le=100)
    section_179: Decimal = Field(default=ZERO, ge=0, description="Amount you choose to expense; this year's buys only")
    no_bonus: bool = Field(default=False, description="Elect out of the 100% special allowance, or (older asset) "
                                                      "none was taken")
    prior_179_and_bonus: Decimal = Field(default=ZERO, ge=0, description="Older asset: Section 179 and special "
                                                                         "allowance already taken")
    prior_depreciation: Decimal | None = Field(default=None, ge=0, description="Older asset: everything deducted "
                                               "before this year, including Section 179 and the special allowance")
    mid_quarter: bool = Field(default=False, description="Older asset: last year's report shows mid-quarter (MQ)")
    sold_on: date | None = Field(default=None, description="Date sold or retired (leave out if still in use)")
    sales_price: Decimal | None = Field(default=None, ge=0, description="What you got for it; 0 if scrapped")
    selling_expenses: Decimal = Field(default=ZERO, ge=0)
    land_cost: Decimal = Field(default=ZERO, ge=0, description="Building or land improvement sold with its land: what "
                                                               "the land cost. Land is never depreciated")

    @field_validator("description")
    @classmethod
    def _no_identifiers(cls, v: str) -> str:
        problem = label_problem(v)
        if problem:
            raise ValueError(problem)
        return v

    @model_validator(mode="after")
    def _check(self) -> "DepreciableAsset":
        if self.section_179 and self.category in BUILDINGS:
            raise ValueError("Section 179 does not apply to a building here.")
        if self.section_179 and self.business_use_pct <= 50:
            raise ValueError("Section 179 needs business use over 50%.")
        if self.section_179 > self.cost * self.business_use_pct / 100:
            raise ValueError("Section 179 cannot be more than the business part of the cost.")
        if (self.sold_on is None) != (self.sales_price is None):
            raise ValueError("A sale needs both sold_on and sales_price (0 if it was scrapped).")
        if self.sold_on and self.sold_on < self.placed_in_service:
            raise ValueError("sold_on is before placed_in_service.")
        return self


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def rules(year: int) -> dict[str, Any]:
    return _load(str(rules_path(year).with_name("depreciation.yaml")))


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _quarter(d: date) -> int:
    return (d.month - 1) // 3 + 1


def _business_cost(a: DepreciableAsset) -> Decimal:
    return _whole(a.cost * a.business_use_pct / 100)


def _kept_all_year(a: DepreciableAsset, year: int) -> bool:
    return a.sold_on is None or a.sold_on.year > year


def _sale_year_fraction(a: DepreciableAsset, convention: str) -> Decimal:
    """The part of a full year's depreciation allowed in the year of sale."""
    if convention == "MM":
        return (Decimal(a.sold_on.month) - Decimal("0.5")) / 12
    if convention == "MQ":
        return (Decimal(_quarter(a.sold_on)) - Decimal("0.5")) / 4
    return Decimal("0.5")


def _sale_gain(a: DepreciableAsset, row: dict[str, Any]) -> None:
    """Split the gain on a sale into ordinary income (section 1245 recapture, or held a year or less) and section 1231."""
    taken = (a.prior_depreciation or ZERO) + row["total"] if a.placed_in_service.year < a.sold_on.year else row["total"]
    price = _whole((a.sales_price - a.selling_expenses) * a.business_use_pct / 100)
    gain = price - max(ZERO, row["basis"] - taken) - _whole(a.land_cost * a.business_use_pct / 100)
    selling = _whole(a.selling_expenses * a.business_use_pct / 100)
    anniversary_of = date(a.placed_in_service.year + 1, a.placed_in_service.month, min(a.placed_in_service.day, 28))
    row["sale"] = {"gross": price + selling,
                   "cost": row["basis"] + _whole(a.land_cost * a.business_use_pct / 100) + selling,
                   "depreciation": min(taken, row["basis"]), "gain": gain, "sold_on": a.sold_on.isoformat(),
                   "one_year": a.sold_on <= anniversary_of,
                   "section": "1250" if a.category in BUILDINGS or a.category == "land_improvement" else "1245"}
    try:
        anniversary = a.placed_in_service.replace(year=a.placed_in_service.year + 1)
    except ValueError:                                                  # February 29
        anniversary = date(a.placed_in_service.year + 1, 2, 28)
    if a.sold_on <= anniversary:
        row["ordinary_gain"] = gain
    elif a.category in BUILDINGS:                       # section 1250, straight line: nothing is recaptured as ordinary
        row["gain_1231"] = gain
        row["unrecaptured_1250"] = min(max(gain, ZERO), taken)
    elif a.category == "land_improvement":              # only depreciation above straight line is ordinary
        years = a.sold_on.year - a.placed_in_service.year
        straight = min(row["basis"], _whole(row["basis"] * years / LIFE[a.category]))
        row["ordinary_gain"] = min(max(gain, ZERO), max(ZERO, taken - straight))
        row["gain_1231"] = gain - row["ordinary_gain"]
        row["unrecaptured_1250"] = min(max(row["gain_1231"], ZERO), taken, straight)
    else:                                               # section 1245
        row["ordinary_gain"] = min(max(gain, ZERO), taken)
        row["gain_1231"] = gain - row["ordinary_gain"]


def _rate(a: DepreciableAsset, year: int, mid_quarter: bool, table: dict) -> Decimal:
    """The year's MACRS percentage for ``a`` (0 when the recovery period is over)."""
    n = year - a.placed_in_service.year            # 0 in the first year
    life = LIFE[a.category]
    if a.category in BUILDINGS:                    # straight line, mid-month (Tables A-6 and A-7a)
        if n == 0:
            months = Decimal("12.5") - a.placed_in_service.month
            return (months / 12 / life * 100).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        return (Decimal(100) / life).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if a.category in VEHICLES and a.business_use_pct <= 50:
        row = ADS_5
    else:
        key = f"mid_quarter_{_quarter(a.placed_in_service)}" if mid_quarter else "half_year"
        row = table["tables"][key][int(life)]
    return Decimal(str(row[n])) if n < len(row) else ZERO


def _auto_cap(a: DepreciableAsset, year: int, bonus_year_one: bool, table: dict) -> Decimal:
    limits = table["auto_limits"][a.placed_in_service.year]
    n = year - a.placed_in_service.year
    key = ("first" if bonus_year_one else "first_no_bonus") if n == 0 else {1: "second", 2: "third"}.get(n, "later")
    return _whole(Decimal(limits[key]) * a.business_use_pct / 100)


def mid_quarter_applies(assets: list[DepreciableAsset], year: int) -> bool:
    """More than 40% of this year's property (buildings and Section 179 left out) placed in the last quarter."""
    new = [a for a in assets if a.placed_in_service.year == year and a.category not in BUILDINGS
           and _kept_all_year(a, year)]
    total = sum((_business_cost(a) - a.section_179 for a in new), ZERO)
    late = sum((_business_cost(a) - a.section_179 for a in new if _quarter(a.placed_in_service) == 4), ZERO)
    return total > 0 and late / total > Decimal("0.40")


def compute(assets: list[DepreciableAsset], year: int) -> tuple[list[dict[str, Any]], list[str]]:
    """One row per asset (same order) and warnings. The Section 179 dollar limit is applied across all of them;
    the business-income limit is the caller's (``limit_179``)."""
    table, warnings, rows = rules(year), [], []
    mq_now = mid_quarter_applies(assets, year)
    s179 = table["section_179"]
    bought = sum((_business_cost(a) for a in assets
                  if a.placed_in_service.year == year and a.category not in BUILDINGS and _kept_all_year(a, year)), ZERO)
    room = max(ZERO, Decimal(s179["limit"]) - max(ZERO, bought - s179["phase_out_start"]))
    for a in assets:
        placed = a.placed_in_service.year
        row = {"description": a.description, "category": a.category, "placed_in_service": a.placed_in_service.isoformat(),
               "recovery_period": LIFE[a.category], "basis": _business_cost(a), "new": placed == year,
               "section_179": ZERO, "bonus": ZERO, "macrs": ZERO, "total": ZERO, "convention": "", "method": "",
               "not_computed": "", "elected_179": ZERO, "cost": _whole(a.cost), "business_use_pct": a.business_use_pct,
               "sold": False, "ordinary_gain": ZERO, "gain_1231": ZERO, "unrecaptured_1250": ZERO}
        rows.append(row)
        ads = a.category in VEHICLES and a.business_use_pct <= 50
        building = a.category in BUILDINGS
        mq = not building and not ads and (mq_now if placed == year else a.mid_quarter)
        row["convention"] = "MM" if building else "MQ" if mq else "HY"
        row["method"] = "S/L" if building or ads else "200DB" if LIFE[a.category] <= 10 else "150DB"
        sold = a.sold_on is not None and a.sold_on.year == year
        if a.sold_on is not None and a.sold_on.year < year:
            continue                                                    # gone before this year
        if sold and placed == year:                                     # bought and sold the same year: no depreciation
            row["sold"] = True
            _sale_gain(a, row)
            continue
        if placed > year:
            row["not_computed"] = f"placed in service after {year}"
        elif placed < year and a.prior_depreciation is None:
            row["not_computed"] = "needs the depreciation already taken (from last year's depreciation report)"
        elif a.category == "passenger_auto" and placed not in table["auto_limits"]:
            row["not_computed"] = f"no car limit on file for {placed}"
        elif placed < year and a.section_179:
            row["not_computed"] = "Section 179 can only be chosen for this year's purchases"
        if row["not_computed"]:
            warnings.append(f"Depreciation not computed for '{a.description}': {row['not_computed']}.")
            continue
        cap = None
        if placed == year:
            elected = min(a.section_179, room, Decimal(s179["suv_limit"]) if a.category == "heavy_suv" else a.section_179)
            if elected < a.section_179:
                warnings.append(f"'{a.description}': Section 179 limited to {elected:,.0f}.")
            room -= elected
            left = row["basis"] - elected
            bonus = ZERO
            if not (a.no_bonus or building or ads or LIFE[a.category] > 20):
                bonus = _whole(left * Decimal(str(table["bonus_rate"])))
            macrs = _whole((left - bonus) * _rate(a, year, mq, table) / 100)
            if a.category == "passenger_auto":
                cap = _auto_cap(a, year, bonus > 0, table)
                elected = min(elected, cap)
                bonus = min(bonus, cap - elected)
                macrs = min(macrs, cap - elected - bonus)
            row |= {"elected_179": elected, "section_179": elected, "bonus": bonus, "macrs": macrs}
        else:
            depreciable = row["basis"] - a.prior_179_and_bonus
            remaining = max(ZERO, row["basis"] - a.prior_depreciation)
            rate = _rate(a, year, mq, table)
            if sold:
                rate *= _sale_year_fraction(a, row["convention"])
            macrs = _whole(max(ZERO, depreciable) * rate / 100)
            if a.category == "passenger_auto":
                cap = _auto_cap(a, year, False, table)
                if year - placed >= 6:             # recovery is over: the leftover comes out at the yearly cap
                    macrs = cap
                macrs = min(macrs, cap)
            row["macrs"] = min(macrs, remaining)
        row["total"] = row["section_179"] + row["bonus"] + row["macrs"]
        if sold:
            row["sold"] = True
            _sale_gain(a, row)
    return rows, warnings


def dollar_limit(rows: list[dict[str, Any]], year: int) -> Decimal:
    """The year's Section 179 ceiling after the phase-out."""
    s179 = rules(year)["section_179"]
    bought = sum((r["basis"] for r in rows if r["new"] and r["category"] not in BUILDINGS), ZERO)
    return max(ZERO, Decimal(s179["limit"]) - max(ZERO, bought - s179["phase_out_start"]))


def limit_179(rows: list[dict[str, Any]], income: Decimal) -> Decimal:
    """Hold the Section 179 deductions to active business income. Returns the amount carried to next year."""
    room, carried = max(ZERO, _whole(income)), ZERO
    for row in rows:
        allowed = min(row["section_179"], room)
        room -= allowed
        carried += row["section_179"] - allowed
        row["total"] -= row["section_179"] - allowed
        row["section_179"] = allowed
    return carried
