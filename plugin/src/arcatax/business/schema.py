"""Business return inputs (Forms 1120-S and 1065).

Privacy by construction, as on the personal side: entities and owners are known only by nicknames the user picks.
No legal names, EINs, SSNs or addresses are modelled; the user types those onto the paper form themselves.
Each entity is saved under ``business_data/<entity id>/`` (an opaque id, so a nickname never becomes a path).
"""

from __future__ import annotations

import os
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .. import SUPPORTED_TAX_YEAR
from ..core.depreciation import DepreciableAsset
from ..core.datastore import rotate_snapshot
from ..core.paths import business_data_dir, ensure_private_dir
from ..core.privacy import label_problem

SCHEMA_VERSION = 1


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, use_enum_values=False)


def new_id(prefix: str) -> str:
    """Letters-only random id (digit runs would look like identifiers to the privacy scrubber)."""
    return prefix + "-" + secrets.token_hex(4).translate(str.maketrans("0123456789", "ghijklmnop"))


def normalize_nickname(v: str) -> str:
    """Trim and collapse runs of whitespace to one space (used for storing and for duplicate checks)."""
    return " ".join(v.split())


def _nickname(v: str) -> str:
    v = normalize_nickname(v)
    if not v:
        raise ValueError("Give a short nickname, for example 'the S corp' or 'partner A'.")
    if len(v) > 40:
        raise ValueError("Keep the nickname under 40 characters.")
    if label_problem(v):
        raise ValueError("That looks like an ID number, phone, email or address. Use a nickname instead; "
                         "ArcaTax never stores legal names, EINs or SSNs.")
    return v


class EntityType(str, Enum):
    S_CORP = "s_corp"               # Form 1120-S
    PARTNERSHIP = "partnership"     # Form 1065, including an LLC taxed as a partnership


class AccountingMethod(str, Enum):
    CASH = "cash"
    ACCRUAL = "accrual"
    OTHER = "other"


US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA",
    "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR",
    "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
}


class EntityProfile(_Base):
    nickname: str = Field(description="A short nickname such as 'the S corp'. Not the legal name.")
    entity_type: EntityType = EntityType.S_CORP
    calendar_year: bool = Field(default=True, description="Tax year is the calendar year. Fiscal years are not "
                                                          "supported yet.")
    accounting_method: AccountingMethod | None = None
    principal_state: str | None = Field(
        default=None, description="Two-letter state of the principal business office (decides the IRS mailing "
                                  "address). 'foreign' for a foreign country or US territory.")
    total_assets_end_of_year: Decimal | None = Field(default=None, ge=0,
                                                     description="Page 1, item F.")
    files_schedule_m3: bool = Field(default=False, description="Schedule M-3 is not supported.")

    @field_validator("nickname")
    @classmethod
    def _nick(cls, v: str) -> str:
        return _nickname(v)

    @field_validator("principal_state")
    @classmethod
    def _state(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if v.lower() == "foreign":
            return "foreign"
        if v.upper() not in US_STATES:
            raise ValueError("Use a two-letter state code (or 'foreign').")
        return v.upper()


class OwnershipPeriod(_Base):
    start: date
    end: date
    shares: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def _order(self) -> "OwnershipPeriod":
        if self.end < self.start:
            raise ValueError("An ownership period cannot end before it starts.")
        return self


class Shareholder(_Base):
    id: str = Field(default_factory=lambda: new_id("sh"))
    nickname: str = Field(description="A nickname such as 'me' or 'partner A'. Not the person's name.")
    is_officer: bool = False
    works_in_business: bool = Field(default=False, description="Provides services to the corporation (drives the "
                                                               "reasonable-compensation reminder).")
    ownership_periods: list[OwnershipPeriod] = Field(
        default_factory=list, description="Date ranges and share counts held during the tax year. Under Treas. Reg. "
                                          "1.1377-1(a)(2)(ii) a seller still holds the shares on the day of sale.")
    distributions_received: Decimal = Field(
        default=Decimal(0), ge=0, description="Cash distributions this shareholder actually received during the "
                                              "year (Schedule K-1 box 16 code D). Not allocated by share-days.")

    @field_validator("nickname")
    @classmethod
    def _nick(cls, v: str) -> str:
        return _nickname(v)

    @model_validator(mode="after")
    def _no_overlap(self) -> "Shareholder":
        ps = sorted(self.ownership_periods, key=lambda p: p.start)
        for a, b in zip(ps, ps[1:]):
            if b.start <= a.end:
                raise ValueError(f"Ownership periods for '{self.nickname}' overlap; give one period per share count.")
        return self


class EfileScreenAnswers(_Base):
    """Counts of returns the entity must file during the calendar year ending with or within its tax year."""
    forms_w2: int = Field(default=0, ge=0, description="One per employee (officers included).")
    forms_1099: int = Field(default=0, ge=0, description="Every kind (NEC, MISC, INT, DIV, ...), one per recipient "
                                                         "per form.")
    forms_941: int = Field(default=0, ge=0, description="Quarterly payroll returns filed (usually 4 with payroll).")
    form_944: int = Field(default=0, ge=0)
    form_940: int = Field(default=0, ge=0)
    excise_returns: int = Field(default=0, ge=0, description="Form 720 and other excise tax returns.")
    other_returns: int = Field(default=0, ge=0, description="Any other income, employment, excise or information "
                                                            "returns.")
    over_100_partners: bool = Field(default=False, description="Partnerships only: did it have more than 100 partners at any "
                                                               "time during the year?")
    not_sure: bool = Field(default=False, description="True if the user is unsure about any count.")


class EfileScreenResult(_Base):
    answers: EfileScreenAnswers
    total_returns: int
    threshold: int
    efile_required: bool
    close_to_threshold: bool
    screened_at: str


def _money(description: str = "") -> Decimal:
    return Field(default=Decimal(0), ge=0, description=description)  # type: ignore[return-value]


class DeductionCategory(str, Enum):
    GENERAL = "general"
    MEALS = "meals"          # entered in full; ArcaTax applies the 50% limit (IRC 274(n)(1))


class OtherDeduction(_Base):
    description: str = Field(max_length=60, description="Short label such as 'supplies'. No names or addresses.")
    amount: Decimal = Field(ge=0)
    category: DeductionCategory = DeductionCategory.GENERAL

    @field_validator("description")
    @classmethod
    def _desc(cls, v: str) -> str:
        v = normalize_nickname(v)
        if not v or label_problem(v):
            raise ValueError("Use a short plain label such as 'supplies' or 'business meals'.")
        return v


def _label(v: str) -> str:
    v = normalize_nickname(v)
    if not v or len(v) > 60 or label_problem(v):
        raise ValueError("Use a short plain label (no names, addresses or ID numbers).")
    return v


class RentalProperty(_Base):
    """One rental real estate property for Form 8825. Known by a nickname: the street address is written on the
    form by the user and never stored by ArcaTax."""
    nickname: str = Field(description="For example 'the duplex'. Not the address.")
    property_type: int = Field(ge=1, le=8, description="Form 8825 line 1(b) code: 1 single-family, 2 multi-family, "
                                                       "3 vacation/short-term, 4 commercial, 5 land, 6 royalties, "
                                                       "7 self-rental, 8 other")
    fair_rental_days: int = Field(default=0, ge=0, le=366)
    personal_use_days: int = Field(default=0, ge=0, le=366)
    gross_rents: Decimal = _money("Line 2a")
    other_rental_income: Decimal = _money("Line 2b")
    advertising: Decimal = _money("Line 3")
    auto_and_travel: Decimal = _money("Line 4")
    cleaning_and_maintenance: Decimal = _money("Line 5")
    commissions: Decimal = _money("Line 6")
    insurance: Decimal = _money("Line 7")
    interest: Decimal = _money("Line 8")
    legal_and_professional: Decimal = _money("Line 9")
    real_estate_taxes: Decimal = _money("Line 10")
    repairs: Decimal = _money("Line 11")
    utilities: Decimal = _money("Line 12")
    wages_and_salaries: Decimal = _money("Line 13")
    depreciation: Decimal = _money("Line 14: your figure from your own Form 4562")
    assets: list[DepreciableAsset] = Field(default_factory=list, description="Things to depreciate. When given, "
                                           "ArcaTax computes the depreciation figure.")
    other_deductions: Decimal = _money("Line 17 (attach Schedule A (Form 8825))")
    book_depreciation: Decimal | None = Field(default=None, ge=0, description="Depreciation on the books, if "
                                              "different from line 14 (for Schedule M-1).")
    qbi_trade_or_business: bool = Field(default=False, description="True only if the rental is a section 199A "
                                                                   "trade or business (your answer).")

    @field_validator("nickname")
    @classmethod
    def _nick(cls, v: str) -> str:
        return _nickname(v)


class CapitalSale(_Base):
    """A sale of a capital asset held by the corporation (Schedule D / Form 8949)."""
    description: str = Field(description="Plain label such as '100 sh. XYZ Co.' (no account numbers).")
    date_acquired: date
    date_sold: date
    proceeds: Decimal = _money("Column (d)")
    cost: Decimal = _money("Column (e)")
    form_1099b: bool = Field(description="Reported to the corporation on Form 1099-B (or 1099-DA).")
    basis_reported_to_irs: bool = Field(default=False, description="The 1099-B shows basis was reported to the IRS.")
    used_in_business: bool | None = Field(default=None, description="Was this asset used in the corporation's "
                                          "trade or business? Must be answered. If yes, the sale belongs on Form "
                                          "4797, which ArcaTax does not support.")
    adjustment_code: str | None = Field(default=None, max_length=8, description="Form 8949 column (f) code. M1 "
                                        "supports only W (wash sale).")
    adjustment_amount: Decimal = Field(default=Decimal(0), description="Form 8949 column (g); a wash-sale loss "
                                                                       "disallowed (code W) is positive.")

    @field_validator("description")
    @classmethod
    def _desc(cls, v: str) -> str:
        return _label(v)

    @model_validator(mode="after")
    def _dates(self) -> "CapitalSale":
        if self.date_sold < self.date_acquired:
            raise ValueError("A sale cannot be before the asset was acquired.")
        if self.basis_reported_to_irs and not self.form_1099b:
            raise ValueError("Basis can be reported to the IRS only on a Form 1099-B.")
        if self.adjustment_amount and not self.adjustment_code:
            raise ValueError("An adjustment in column (g) needs a code in column (f).")
        return self


SCHEDULE_L_ASSET_LINES = ("1", "2a", "2b", "3", "4", "5", "6", "7", "8", "9", "10a", "10b", "11a", "11b", "12",
                          "13a", "13b", "14")
SCHEDULE_L_LIABILITY_LINES = ("16", "17", "18", "19", "20", "21", "22", "23", "24", "25", "26")
SCHEDULE_L_CONTRA = ("2b", "10b", "11b", "13b", "26")   # entered as positive amounts, subtracted


class ScheduleLColumn(_Base):
    """One date of Schedule L (books), by line number. Contra lines (2b, 10b, 11b, 13b, 26) are entered as positive
    amounts. Line 17 is debt due in less than one year; line 20 is debt due in one year or more."""
    lines: dict[str, Decimal] = Field(default_factory=dict)

    @field_validator("lines")
    @classmethod
    def _keys(cls, v: dict[str, Decimal]) -> dict[str, Decimal]:
        allowed = set(SCHEDULE_L_ASSET_LINES) | set(SCHEDULE_L_LIABILITY_LINES)
        bad = sorted(set(v) - allowed)
        if bad:
            raise ValueError(f"Unknown Schedule L lines {bad}; lines 15 and 27 are totals ArcaTax computes.")
        for k, amt in v.items():
            if amt != amt.to_integral_value():
                raise ValueError("Enter whole dollars.")
            if k in SCHEDULE_L_CONTRA and amt < 0:
                raise ValueError(f"Enter line {k} as a positive amount; ArcaTax subtracts it.")
        return v


class BookIncome(_Base):
    """What Schedule M-1 needs from the books."""
    net_income_per_books: Decimal = Field(description="Schedule M-1 line 1")
    book_depreciation: Decimal | None = Field(default=None, ge=0, description="Total book depreciation if different "
                                              "from the return (page 1 line 14 plus Form 8825 line 14)")
    other_book_tax_differences: Decimal = Field(default=Decimal(0), description="Must be zero in M1: other "
                                                "differences between book and tax income are not supported.")


class InventoryMethod(str, Enum):
    COST = "cost"                                   # Form 1125-A line 9a(i)
    LOWER_OF_COST_OR_MARKET = "lower_of_cost_or_market"  # 9a(ii)
    OTHER = "other"                                 # 9a(iii)        - not supported
    NONINCIDENTAL_MATERIALS = "nonincidental_materials"  # 9a(iv) - not supported
    AFS = "afs"                                     # 9a(v)          - not supported
    NON_AFS = "non_afs"                             # 9a(vi)         - not supported


class Section263A(str, Enum):
    YES = "yes"
    NO = "no"
    NOT_SURE = "not_sure"


class OtherCost(_Base):
    label: str = Field(description="Short plain label for the line 5 statement, e.g. 'factory utilities'.")
    amount: Decimal = Field(ge=0)

    @field_validator("label")
    @classmethod
    def _lbl(cls, v: str) -> str:
        return _label(v)


class ClosingItem(_Base):
    """One line of the user's own closing inventory count, valued by the user (ArcaTax never estimates it)."""
    label: str
    cost: Decimal = Field(ge=0)
    market: Decimal = Field(ge=0, description="Current bid price on the inventory date for the usual volume "
                                              "(Form 1125-A instructions).")

    @field_validator("label")
    @classmethod
    def _lbl(cls, v: str) -> str:
        return _label(v)


class InventoryCOGS(_Base):
    """Form 1125-A inputs. Every amount is the user's own figure; closing inventory is the user's own count or
    valuation and ArcaTax never estimates it."""
    valuation_method: InventoryMethod | None = None
    inventory_beginning: Decimal = _money("Line 1")
    purchases: Decimal = _money("Line 2 (after removing any goods withdrawn for personal use)")
    cost_of_labor: Decimal = _money("Line 3")
    cost_of_labor_is_w2_wages: bool | None = Field(default=None, description="Were the production workers paid on "
                                                   "Form W-2? Required when cost_of_labor is above zero.")
    other_costs: list[OtherCost] = Field(default_factory=list, description="Line 5 statement")
    inventory_end: Decimal | None = Field(default=None, ge=0, description="Line 7 at cost (cost method).")
    closing_items: list[ClosingItem] = Field(default_factory=list, description="Lower of cost or market: the "
                                             "closing count item by item.")
    goods_damaged_obsolete_or_unsalable: bool | None = Field(default=None, description="Any goods damaged, obsolete "
                                                             "or unsalable at normal prices? (line 9b)")
    lifo_used: bool | None = Field(default=None, description="LIFO adopted or used for any goods (lines 9c/9d)")
    section_263a_applies: Section263A | None = Field(default=None, description="Line 9e")
    change_in_inventory_method: bool | None = Field(default=None, description="Any change in determining "
                                                    "quantities, cost or valuations, or in accounting method (9f)")
    goods_withdrawn_for_personal_use: bool | None = Field(default=None, description="Did anyone take goods for "
                                                          "personal use?")

    @model_validator(mode="after")
    def _whole_dollars(self) -> "InventoryCOGS":
        amounts = [self.inventory_beginning, self.purchases, self.cost_of_labor, *(c.amount for c in self.other_costs),
                   *(i.cost for i in self.closing_items), *(i.market for i in self.closing_items)]
        if self.inventory_end is not None:
            amounts.append(self.inventory_end)
        if any(a != a.to_integral_value() for a in amounts):
            raise ValueError("Enter whole dollars.")
        return self


class Form1120SInputs(_Base):
    """Amounts from the corporation's books, as entered by the user. Whole dollars (the form rounds to dollars)."""
    # --- Inventory (asked early: Form 1125-A is not computed by ArcaTax) ---
    sells_products_or_holds_inventory: bool | None = Field(
        default=None, description="Does the business sell products or hold inventory? If yes, fill in "
                                  "`inventory` (Form 1125-A).")
    inventory: InventoryCOGS | None = Field(default=None, description="Form 1125-A, when the business sells "
                                            "products or holds inventory.")
    # --- Page 1 income ---
    gross_receipts: Decimal = _money("Page 1 line 1a")
    returns_and_allowances: Decimal = _money("Page 1 line 1b")
    other_income: Decimal = Field(default=Decimal(0), description="Page 1 line 5 (attach a statement)")
    # --- Page 1 deductions (lines 7-18; line 19 is out of scope) ---
    officer_compensation: Decimal = _money("Line 7")
    salaries_and_wages: Decimal = _money("Line 8, less employment credits")
    repairs_and_maintenance: Decimal = _money("Line 9")
    bad_debts: Decimal = _money("Line 10")
    rents: Decimal = _money("Line 11")
    taxes_and_licenses: Decimal = _money("Line 12")
    interest_expense: Decimal = _money("Line 13")
    depreciation: Decimal = _money("Line 14: your figure from your own Form 4562 (or list `assets`)")
    section_179_carryover: Decimal = _money("Section 179 of earlier years not yet allowed")
    assets: list[DepreciableAsset] = Field(default_factory=list, description="Things to depreciate. When given, "
                                           "ArcaTax computes the depreciation figure.")
    depletion: Decimal = _money("Line 15 (not oil and gas)")
    advertising: Decimal = _money("Line 16")
    pension_profit_sharing: Decimal = _money("Line 17")
    employee_benefit_programs: Decimal = _money("Line 18")
    other_deductions: list[OtherDeduction] = Field(default_factory=list, description="Line 20 items. Enter meals "
                                                   "in full with category 'meals'.")
    # --- Separately stated (Schedule K) ---
    interest_income: Decimal = _money("Schedule K line 4")
    ordinary_dividends: Decimal = _money("Schedule K line 5a")
    qualified_dividends: Decimal = _money("Schedule K line 5b (part of 5a)")
    royalties: Decimal = _money("Schedule K line 6")
    # --- Section 199A ---
    is_sstb: bool = Field(default=False, description="Specified service trade or business (your answer).")
    w2_wages_for_199a: Decimal | None = Field(default=None, ge=0, description="Leave empty to use officer "
                                              "compensation plus salaries and wages.")
    ubia_for_199a: Decimal = _money("Unadjusted basis (original cost) of depreciable property still counted for section "
                                    "199A at year end, from the user's records. It can raise the owners' QBI limit.")
    # --- Rentals, capital sales, books ---
    rental_properties: list[RentalProperty] = Field(default_factory=list, description="Form 8825")
    capital_sales: list[CapitalSale] = Field(default_factory=list, description="Schedule D / Form 8949")
    capital_gain_distributions: Decimal = _money("Schedule D line 13")
    schedule_l_beginning: ScheduleLColumn | None = None
    schedule_l_end: ScheduleLColumn | None = None
    books: BookIncome | None = None
    # --- Schedule M-2 ---
    aaa_beginning: Decimal = Field(default=Decimal(0), description="Accumulated adjustments account at the start of "
                                   "the year (last year's Schedule M-2 line 8, column (a)); may be negative.")
    oaa_beginning: Decimal = Field(default=Decimal(0), ge=0, description="Other adjustments account at the start of "
                                   "the year (column (d)).")
    has_accumulated_earnings_and_profits: bool = Field(default=False, description="Accumulated E&P from C "
                                                       "corporation years. Not supported.")
    has_previously_taxed_income: bool = Field(default=False, description="Pre-1983 PTEP. Not supported.")
    # --- Payments ---
    estimated_tax_payments: Decimal = _money("Line 24a")
    tax_deposited_with_7004: Decimal = _money("Line 24b")

    @model_validator(mode="after")
    def _checks(self) -> "Form1120SInputs":
        for name, f in type(self).model_fields.items():
            v = getattr(self, name)
            if isinstance(v, Decimal) and v != v.to_integral_value():
                raise ValueError(f"{name}: enter whole dollars.")
        if self.qualified_dividends > self.ordinary_dividends:
            raise ValueError("Qualified dividends are part of ordinary dividends and cannot be larger.")
        if self.returns_and_allowances > self.gross_receipts:
            raise ValueError("Returns and allowances cannot exceed gross receipts.")
        return self


# ---------------------------------------------------------------------------
# Form 1065
# ---------------------------------------------------------------------------
class PartnershipKind(str, Enum):
    """Schedule B question 1."""
    GENERAL_PARTNERSHIP = "general_partnership"
    LIMITED_PARTNERSHIP = "limited_partnership"
    LLC = "llc"
    LLP = "llp"


class PartnerClass(str, Enum):
    """Schedule K-1 item G. The user says which; ArcaTax never decides it."""
    GENERAL_OR_MANAGER = "general_partner_or_llc_member_manager"
    LIMITED_OR_OTHER_MEMBER = "limited_partner_or_other_llc_member"


def _share(v: object) -> str:
    """A share as a percentage ('40', '33.5') or an exact fraction of the whole ('1/3')."""
    text = str(v).strip().removesuffix("%").strip()
    try:
        f = Fraction(text) if "/" in text else Fraction(text) / 100
    except (ValueError, ZeroDivisionError):
        raise ValueError("Give a share as a percentage such as 40 or 33.5, or a fraction such as 1/3.") from None
    if not 0 <= f <= 1:
        raise ValueError("A share must be between 0% and 100%.")
    return text


def share_fraction(v: str) -> Fraction:
    return Fraction(v) if "/" in v else Fraction(v) / 100


class PartnerPeriod(_Base):
    """One stretch of the year with the same shares. A change counts at the end of the day it happens, so the new shares
    start the NEXT day: a partner who joins on July 1 has a first period starting July 2 (Treas. Reg. 1.706-4(c))."""
    start: date
    end: date
    profit_and_loss_share: str = Field(description="Percentage such as '40', or an exact fraction such as '1/3'. One share "
                                                   "for both profit and loss.")
    capital_share: str = Field(description="Share of capital on liquidation, in the same form.")

    @field_validator("profit_and_loss_share", "capital_share", mode="before")
    @classmethod
    def _shares(cls, v: object) -> str:
        return _share(v)

    @model_validator(mode="after")
    def _order(self) -> "PartnerPeriod":
        if self.end < self.start:
            raise ValueError("A period cannot end before it starts.")
        return self


class Liabilities(_Base):
    """Schedule K-1 item K1, at one date. The user's own figures: who bears a debt's risk decides them."""
    nonrecourse: Decimal = _money()
    qualified_nonrecourse: Decimal = _money()
    recourse: Decimal = _money()


class Partner(_Base):
    id: str = Field(default_factory=lambda: new_id("pt"))
    nickname: str = Field(description="A nickname such as 'me' or 'partner A'. Not the person's name.")
    partner_class: PartnerClass | None = Field(default=None, description="Schedule K-1 item G. It decides self-employment "
                                               "tax, so the user must say which.")
    is_individual_us_person: bool | None = Field(default=None, description="True for a US citizen or resident who owns the "
                                                 "interest personally. Companies, trusts, estates, IRAs and foreign "
                                                 "partners are not supported.")
    works_in_business: bool | None = Field(default=None, description="Does this partner provide services to the business?")
    materially_participates: bool | None = Field(default=None, description="The partner's own answer. Used only to sort "
                                                 "the Analysis of Net Income, line 2.")
    periods: list[PartnerPeriod] = Field(default_factory=list)
    guaranteed_payments_services: Decimal = _money("Paid for work whatever the profit (K-1 box 4a).")
    guaranteed_payments_capital: Decimal = _money("Paid for the use of capital whatever the profit (K-1 box 4b).")
    cash_distributions: Decimal = _money("Cash taken out this year, not counting guaranteed payments (K-1 box 19).")
    cash_contributed: Decimal = _money("Cash put in this year.")
    beginning_capital: Decimal | None = Field(default=None, description="Last year's ending tax-basis capital account (K-1 "
                                              "item L). Zero for a partner who joined this year. May be negative.")
    capital_transferred: Decimal = Field(default=Decimal(0), description="Tax-basis capital that moved with a sale or gift of an "
                                         "interest between partners: positive for the buyer, the same amount negative for "
                                         "the seller.")
    interest_decrease_was_sale: bool | None = Field(default=None, description="For a partner who passed capital to another "
                                                    "partner: was it a taxable sale? (K-1 item J box)")
    liabilities_beginning: Liabilities | None = None
    liabilities_end: Liabilities | None = None

    @field_validator("nickname")
    @classmethod
    def _nick(cls, v: str) -> str:
        return _nickname(v)

    @model_validator(mode="after")
    def _checks(self) -> "Partner":
        ps = sorted(self.periods, key=lambda p: p.start)
        for a, b in zip(ps, ps[1:]):
            if b.start <= a.end:
                raise ValueError(f"The periods for '{self.nickname}' overlap.")
        _whole_dollars(self)
        return self


def _whole_dollars(m: BaseModel) -> None:
    for name in type(m).model_fields:
        v = getattr(m, name)
        if isinstance(v, Decimal) and v != v.to_integral_value():
            raise ValueError(f"{name}: enter whole dollars.")


PARTNERSHIP_L_ASSET_LINES = ("1", "2a", "2b", "3", "4", "5", "6", "7a", "7b", "8", "9a", "9b", "10a", "10b", "11", "12a",
                             "12b", "13")
PARTNERSHIP_L_LIABILITY_LINES = ("15", "16", "17", "18", "19a", "19b", "20", "21")
PARTNERSHIP_L_CONTRA = ("2b", "9b", "10b", "12b")


class PartnershipScheduleLColumn(_Base):
    """One date of Form 1065 Schedule L (books), by line number. Lines 2b, 9b, 10b and 12b are entered as positive amounts.
    Line 16 is debt due within one year, 18 all nonrecourse loans, 19b other debt due later, 21 partners' capital."""
    lines: dict[str, Decimal] = Field(default_factory=dict)

    @field_validator("lines")
    @classmethod
    def _keys(cls, v: dict[str, Decimal]) -> dict[str, Decimal]:
        bad = sorted(set(v) - set(PARTNERSHIP_L_ASSET_LINES) - set(PARTNERSHIP_L_LIABILITY_LINES))
        if bad:
            raise ValueError(f"Unknown Schedule L lines {bad}; lines 14 and 22 are totals ArcaTax computes.")
        for k, amt in v.items():
            if amt != amt.to_integral_value():
                raise ValueError("Enter whole dollars.")
            if k in PARTNERSHIP_L_CONTRA and amt < 0:
                raise ValueError(f"Enter line {k} as a positive amount; ArcaTax subtracts it.")
        return v


class Form1065Inputs(_Base):
    """Amounts from the partnership's books, as entered by the user. Whole dollars."""
    # --- Things ArcaTax does not support. Each must be answered; a yes sends the user to a professional. ---
    has_special_allocations: bool | None = Field(default=None, description="Is any item shared differently from the profit "
                                                 "percentages?")
    property_contributed_or_distributed: bool | None = Field(default=None, description="Did a partner put in, or take out, "
                                                             "property other than cash this year, or does the partnership "
                                                             "still hold property a partner put in whose value then "
                                                             "differed from its tax basis?")
    has_section_754_or_basis_adjustment: bool | None = Field(default=None, description="Section 754 election in effect, or "
                                                             "any section 743(b) or 734(b) basis adjustment?")
    owns_partnership_interest: bool | None = Field(default=None, description="Does this partnership own part of another "
                                                   "partnership, trust or estate?")
    has_other_unsupported_items: bool | None = Field(default=None, description="Farm income, sale of business property (Form "
                                                     "4797), canceled debt, anything foreign, or publicly traded?")
    paid_partner_benefits: bool | None = Field(default=None, description="Did the partnership pay health insurance, retirement "
                                               "contributions or other benefits for a partner?")
    rental_dealer_or_services: bool | None = Field(default=None, description="Needed only with rental property: is the "
                                                   "partnership a real estate dealer, or does it provide services to "
                                                   "tenants beyond the usual ones such as heat, light and cleaning of "
                                                   "common areas?")
    partners_agreed_to_proration: bool | None = Field(default=None, description="Needed only if shares changed during the "
                                                      "year: is there a dated, written agreement of the partners (or of a "
                                                      "person they authorized) to use the proration method, kept with the "
                                                      "partnership's records?")
    # --- Schedule B ---
    partnership_kind: PartnershipKind | None = Field(default=None, description="Schedule B question 1")
    k1s_on_time: bool | None = Field(default=None, description="Will every Schedule K-1 be filed with the return and given "
                                     "to the partners by the due date, including extensions? (Schedule B question 4c)")
    # --- Inventory ---
    sells_products_or_holds_inventory: bool | None = None
    inventory: InventoryCOGS | None = Field(default=None, description="Form 1125-A")
    # --- Page 1 ---
    gross_receipts: Decimal = _money("Line 1a")
    returns_and_allowances: Decimal = _money("Line 1b")
    other_income: Decimal = Field(default=Decimal(0), description="Line 7 (attach a statement)")
    salaries_and_wages: Decimal = _money("Line 9: employees only, never partners; less employment credits")
    repairs_and_maintenance: Decimal = _money("Line 11")
    bad_debts: Decimal = _money("Line 12")
    rent: Decimal = _money("Line 13")
    taxes_and_licenses: Decimal = _money("Line 14")
    interest_expense: Decimal = _money("Line 15")
    depreciation: Decimal = _money("Line 16a: your figure from your own Form 4562 (or list `assets`)")
    section_179_carryover: Decimal = _money("Section 179 of earlier years not yet allowed")
    assets: list[DepreciableAsset] = Field(default_factory=list, description="Things to depreciate. When given, "
                                           "ArcaTax computes the depreciation figure.")
    depletion: Decimal = _money("Line 17 (not oil and gas)")
    retirement_plans: Decimal = _money("Line 18: for employees only; partners' own contributions go on their own returns")
    employee_benefit_programs: Decimal = _money("Line 19: for employees only")
    other_deductions: list[OtherDeduction] = Field(default_factory=list, description="Line 21 items, including advertising "
                                                   "and supplies. Enter meals in full with category 'meals'.")
    # --- Separately stated ---
    interest_income: Decimal = _money("Schedule K line 5")
    ordinary_dividends: Decimal = _money("Schedule K line 6a")
    qualified_dividends: Decimal = _money("Schedule K line 6b (part of 6a)")
    royalties: Decimal = _money("Schedule K line 7")
    cash_contributions_to_charity: Decimal = _money("Schedule K line 13a")
    # --- Section 199A ---
    is_sstb: bool = Field(default=False, description="Specified service trade or business (your answer).")
    w2_wages_for_199a: Decimal | None = Field(default=None, ge=0, description="Leave empty to use salaries and wages.")
    ubia_for_199a: Decimal = _money("Unadjusted basis (original cost) of depreciable property still counted for section "
                                    "199A at year end, from the user's records.")
    # --- Rentals, capital sales, books ---
    rental_properties: list[RentalProperty] = Field(default_factory=list, description="Form 8825")
    capital_sales: list[CapitalSale] = Field(default_factory=list, description="Schedule D / Form 8949")
    capital_gain_distributions: Decimal = _money("Schedule D capital gain distributions")
    schedule_l_beginning: PartnershipScheduleLColumn | None = None
    schedule_l_end: PartnershipScheduleLColumn | None = None
    books: BookIncome | None = None

    @model_validator(mode="after")
    def _checks(self) -> "Form1065Inputs":
        _whole_dollars(self)
        if self.qualified_dividends > self.ordinary_dividends:
            raise ValueError("Qualified dividends are part of ordinary dividends and cannot be larger.")
        if self.returns_and_allowances > self.gross_receipts:
            raise ValueError("Returns and allowances cannot exceed gross receipts.")
        return self


class BusinessReturnState(_Base):
    schema_version: int = SCHEMA_VERSION
    tax_year: int = SUPPORTED_TAX_YEAR
    entity_id: str = Field(default_factory=lambda: new_id("ent"))
    profile: EntityProfile
    shareholders: list[Shareholder] = Field(default_factory=list)
    efile_screen: EfileScreenResult | None = None
    inputs_1120s: Form1120SInputs | None = None
    partners: list[Partner] = Field(default_factory=list)
    inputs_1065: Form1065Inputs | None = None
    updated_at: str | None = None


# ---------------------------------------------------------------------------
# Persistence: business_data/<entity id>/return_<year>.json, snapshots in backups/ as on the personal side
# ---------------------------------------------------------------------------
def entity_state_path(entity_id: str, year: int = SUPPORTED_TAX_YEAR) -> Path:
    if not entity_id.replace("-", "").isalpha():
        raise ValueError("Unknown entity id.")
    return business_data_dir() / entity_id / f"return_{year}.json"


def list_entity_ids(year: int = SUPPORTED_TAX_YEAR) -> list[str]:
    root = business_data_dir()
    if not root.is_dir():
        return []
    return sorted(d.name for d in root.iterdir() if (d / f"return_{year}.json").is_file())


def load_entity(entity_id: str, year: int = SUPPORTED_TAX_YEAR) -> BusinessReturnState:
    p = entity_state_path(entity_id, year)
    if not p.exists():
        raise KeyError(entity_id)
    return BusinessReturnState.model_validate_json(p.read_text(encoding="utf-8"))


def save_entity(state: BusinessReturnState) -> Path:
    p = entity_state_path(state.entity_id, state.tax_year)
    ensure_private_dir(business_data_dir())
    ensure_private_dir(p.parent)
    rotate_snapshot(p)
    state.updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(p)
    return p
