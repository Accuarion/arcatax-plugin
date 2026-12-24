"""Pydantic v2 models for the local tax state.

The whole return lives in one JSON file (``user_data/return_2026.json``, git-ignored).
Money is ``Decimal``. SSNs are deliberately **not** modelled: the engine never needs
them, so they are never stored. Type them into the final PDF / e-file software yourself.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from .. import SUPPORTED_TAX_YEAR
from ..core.datastore import rotate_snapshot
from ..core.depreciation import DepreciableAsset
from ..core.paths import ensure_private_dir, state_path
from ..core.privacy import REDACTED, label_problem

ZERO = Decimal("0")


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, use_enum_values=False)


def _check_label(v: str) -> str:
    if label_problem(v):
        raise ValueError("That looks like an ID number, phone, email or address. Use a short nickname instead, such as "
                         "'day job', 'bank' or 'condo'; ArcaTax never stores SSNs, EINs or street addresses.")
    return v


# Free text the user picks for a person, payer, business or property. Never an identifier.
Label = Annotated[str, AfterValidator(_check_label)]


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


def money(description: str = "") -> Decimal:
    """A Decimal field defaulting to zero (negative values allowed where the form allows)."""
    return Field(default=ZERO, description=description)  # type: ignore[return-value]


def nonneg_money(description: str = "") -> Decimal:
    return Field(default=ZERO, ge=0, description=description)  # type: ignore[return-value]


class FilingStatus(str, Enum):
    SINGLE = "single"
    MFJ = "mfj"
    MFS = "mfs"
    HOH = "hoh"
    QSS = "qss"


class Owner(str, Enum):
    TAXPAYER = "taxpayer"
    SPOUSE = "spouse"


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
class Dependent(_Base):
    name: Label = Field(description="First name or nickname is enough; never an SSN.")
    birth_year: int = Field(ge=1900, le=2100)
    relationship: str = "child"
    months_lived_with_you: int = Field(default=12, ge=0, le=12)
    has_valid_ssn: bool = Field(
        default=True, description="Child Tax Credit requires an SSN valid for employment."
    )
    full_time_student: bool = Field(default=False, description="Matters for the earned income credit, ages 19-23.")
    permanently_disabled: bool = Field(default=False, description="Permanently and totally disabled.")


class TaxpayerProfile(_Base):
    filing_status: FilingStatus | None = None
    taxpayer_birth_year: int | None = Field(default=None, ge=1900, le=2100)
    spouse_birth_year: int | None = Field(default=None, ge=1900, le=2100)
    taxpayer_blind: bool = False
    spouse_blind: bool = False
    can_be_claimed_as_dependent: bool = False
    lived_apart_from_spouse_all_year: bool = False
    separated_last_six_months: bool = Field(
        default=False, description="Married filing separately: lived apart for the last 6 months of the year."
    )
    eitc_requirements_met: bool | None = Field(
        default=None, description="Earned income credit basics confirmed (SSNs, residency, no Form 2555 or ban)."
    )
    dependents: list[Dependent] = Field(default_factory=list)
    dependents_confirmed: bool = Field(
        default=False, description="True once the user has answered the dependents question."
    )

    @property
    def has_spouse(self) -> bool:
        return self.filing_status in (FilingStatus.MFJ, FilingStatus.MFS)


# ---------------------------------------------------------------------------
# Information returns
# ---------------------------------------------------------------------------
class Box12Entry(_Base):
    code: str = Field(min_length=1, max_length=2)
    amount: Decimal = money()


class W2Document(_Base):
    id: str = Field(default_factory=_new_id, description="Stable id; reuse it to update this W-2.")
    owner: Owner = Owner.TAXPAYER
    employer_name: Label = Field(default="W-2", description="Short alias you choose, e.g. 'day job'. Intake never reads real names.")
    box1_wages: Decimal = money("Wages, tips, other compensation")
    box2_federal_withheld: Decimal = nonneg_money()
    box3_ss_wages: Decimal = nonneg_money()
    box4_ss_withheld: Decimal = nonneg_money()
    box5_medicare_wages: Decimal = nonneg_money()
    box6_medicare_withheld: Decimal = nonneg_money()
    box7_ss_tips: Decimal = nonneg_money()
    box10_dependent_care: Decimal = nonneg_money("Box 10 Dependent care benefits")
    box12: list[Box12Entry] = Field(default_factory=list)
    box13_statutory_employee: bool = False
    box13_retirement_plan: bool = False
    box14: dict[str, Decimal] = Field(default_factory=dict, description="Other, free-form label -> amount")
    is_s_corp_owner_wage: bool = Field(
        default=False, description="True when this W-2 is from an S corp the taxpayer owns."
    )


class Form1099INT(_Base):
    form_type: Literal["1099-INT"] = "1099-INT"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = "1099-INT"
    box1_interest: Decimal = nonneg_money()
    box3_us_obligations_interest: Decimal = nonneg_money()
    box4_federal_withheld: Decimal = nonneg_money()
    box8_tax_exempt_interest: Decimal = nonneg_money()
    box6_foreign_tax_paid: Decimal = nonneg_money("Box 6")


class Form1099DIV(_Base):
    form_type: Literal["1099-DIV"] = "1099-DIV"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = "1099-DIV"
    box1a_ordinary_dividends: Decimal = nonneg_money()
    box1b_qualified_dividends: Decimal = nonneg_money()
    box2a_capital_gain_distributions: Decimal = nonneg_money()
    box2b_unrecaptured_1250_gain: Decimal = nonneg_money("Box 2b, part of box 2a")
    box2c_section_1202_gain: Decimal = nonneg_money("Box 2c, part of box 2a")
    box2d_collectibles_gain: Decimal = nonneg_money("Box 2d (28% gain), part of box 2a")
    box4_federal_withheld: Decimal = nonneg_money()
    box5_section_199a_dividends: Decimal = nonneg_money()
    box7_foreign_tax_paid: Decimal = nonneg_money("Box 7")
    box12_exempt_interest_dividends: Decimal = nonneg_money()


class Form1099B(_Base):
    """One sale (or one summarized broker line)."""

    form_type: Literal["1099-B"] = "1099-B"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    description: str
    term: Literal["short", "long"]
    proceeds: Decimal = nonneg_money()
    cost_basis: Decimal = nonneg_money()
    wash_sale_loss_disallowed: Decimal = nonneg_money("Box 1g")
    basis_reported: bool | None = Field(
        default=None, description="Box 12: the broker reported cost basis to the IRS. Leave out if not asked yet.")
    reported_to_you: bool = Field(default=True, description="False for a sale with no Form 1099-B or 1099-DA")
    digital_asset: bool = Field(default=False, description="A digital asset (Form 1099-DA)")
    date_acquired: date | None = None
    acquired_various: bool = False
    date_sold: date | None = None
    box4_federal_withheld: Decimal = nonneg_money()


class Form1099G(_Base):
    """Unemployment compensation and state or local income tax refunds."""

    form_type: Literal["1099-G"] = "1099-G"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = "1099-G"
    box1_unemployment: Decimal = nonneg_money("Box 1")
    box2_state_refund: Decimal = nonneg_money("Box 2, state or local income tax refund. The taxable part comes "
                                             "from other_income.state_refund")
    box4_federal_withheld: Decimal = nonneg_money("Box 4")


class Form1099K(_Base):
    """Payment card and app payments. Box 1a is gross receipts, not income by itself: ArcaTax never adds it to the
    return. The income belongs on the Schedule C or rental it came from."""

    form_type: Literal["1099-K"] = "1099-K"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = "1099-K"
    box1a_gross_payments: Decimal = nonneg_money("Box 1a")
    box4_federal_withheld: Decimal = nonneg_money("Box 4")
    received_for: Literal["business", "rental", "personal_items", "not_income", "unknown"] = Field(
        default="unknown", description="What the payments were for (the user's answer)")


class Form1099MISC(_Base):
    """Rents and royalties (boxes 1 and 2) are entered on a Schedule E or C; only boxes 3, 4 and 8 are used here."""

    form_type: Literal["1099-MISC"] = "1099-MISC"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = "1099-MISC"
    box1_rents: Decimal = nonneg_money("Box 1")
    box2_royalties: Decimal = nonneg_money("Box 2")
    box3_other_income: Decimal = nonneg_money("Box 3")
    box4_federal_withheld: Decimal = nonneg_money("Box 4")
    box8_substitute_payments: Decimal = nonneg_money("Box 8")


class Form1099NEC(_Base):
    form_type: Literal["1099-NEC"] = "1099-NEC"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = "1099-NEC"
    box1_nonemployee_compensation: Decimal = nonneg_money()
    box4_federal_withheld: Decimal = nonneg_money()
    business_id: str | None = Field(
        default=None, description="Id of the ScheduleCBusiness this income belongs to."
    )


class Answer(str, Enum):
    """A user's answer to a yes/no question: unknown until they say."""
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class Form1099R(_Base):
    """Distributions from pensions, annuities, retirement plans and IRAs. Typed by the user (not read from PDFs)."""
    form_type: Literal["1099-R"] = "1099-R"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    payer: Label = Field(default="1099-R", description="Short nickname, e.g. 'old 401k'. Never the payer's name or EIN.")
    box1_gross_distribution: Decimal = nonneg_money("Box 1")
    box2a_taxable_amount: Decimal = nonneg_money("Box 2a")
    box2b_taxable_not_determined: bool = Field(default=False, description="Box 2b first checkbox")
    box2b_total_distribution: bool = Field(default=False, description="Box 2b second checkbox")
    box4_federal_withheld: Decimal = nonneg_money("Box 4")
    box7_codes: str = Field(description="Box 7a distribution code(s), one or two characters, e.g. '7' or '1B'")
    box7_ira_sep_simple: bool = Field(default=False, description="Box 7b IRA/SEP/SIMPLE checkbox")
    rolled_over_amount: Decimal = nonneg_money("User's answer: amount rolled over within 60 days (not on the form)")
    taxable_amount_user: Decimal | None = Field(
        default=None, ge=0,
        description="User's taxable amount when box 2b 'taxable amount not determined' is checked, or for a code "
                    "ArcaTax does not model. ArcaTax does not run the IRS worksheet.")
    early_exception_claimed: Answer = Field(
        default=Answer.UNKNOWN,
        description="Codes 1 and S: does an exception to the additional tax apply? yes / no / unknown")
    early_exception_amount: Decimal | None = Field(
        default=None, ge=0, description="The part of the taxable amount the exception covers (Form 5329 line 2)")
    early_exception_number: str = Field(
        default="", pattern=r"^(\d{2})?$",
        description="Two-digit exception number from the Form 5329 instructions; 99 if more than one applies")
    qcd_any: Answer = Field(
        default=Answer.UNKNOWN,
        description="IRA distributions: did any part go directly to a charity (qualified charitable distribution)?")

    @model_validator(mode="after")
    def _check(self):
        from .retirement_codes import code_problem, normalize
        problem = code_problem(self.box7_codes)
        if problem:
            raise ValueError(problem)
        object.__setattr__(self, "box7_codes", normalize(self.box7_codes))
        if self.box2a_taxable_amount > self.box1_gross_distribution:
            raise ValueError("Box 2a (taxable amount) cannot be more than box 1 (gross distribution).")
        if self.rolled_over_amount > self.box1_gross_distribution:
            raise ValueError("The rolled-over amount cannot be more than box 1 (gross distribution).")
        return self


class FormSSA1099(_Base):
    """Social Security benefit statement. Typed by the user. It has no payer field: the payer is always the SSA,
    and the claim number is never stored."""
    form_type: Literal["SSA-1099"] = "SSA-1099"
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    box3_benefits_paid: Decimal = nonneg_money("Box 3")
    box4_benefits_repaid: Decimal = nonneg_money("Box 4")
    box5_net_benefits: Decimal = money("Box 5 = box 3 minus box 4. Filled in for you when left out.")
    box6_voluntary_withheld: Decimal = nonneg_money("Box 6 voluntary federal income tax withheld")
    includes_prior_year_lump_sum: Answer = Field(
        default=Answer.UNKNOWN,
        description="Does box 3 include benefits for an earlier year (footnote on the form)? yes / no / unknown")

    @model_validator(mode="after")
    def _check(self):
        net = self.box3_benefits_paid - self.box4_benefits_repaid
        if "box5_net_benefits" not in self.model_fields_set:
            self.__dict__["box5_net_benefits"] = net
        elif self.box5_net_benefits != net:
            raise ValueError("Box 5 must equal box 3 minus box 4. Please re-check the three boxes.")
        return self


Form1099 = Annotated[
    Union[Form1099INT, Form1099DIV, Form1099B, Form1099NEC, Form1099R, FormSSA1099,
          Form1099G, Form1099K, Form1099MISC], Field(discriminator="form_type")
]


# ---------------------------------------------------------------------------
# Schedule C
# ---------------------------------------------------------------------------
class ScheduleCExpenses(_Base):
    advertising: Decimal = nonneg_money()
    car_and_truck_actual: Decimal = nonneg_money("Only if NOT using the standard mileage rate")
    commissions_and_fees: Decimal = nonneg_money()
    contract_labor: Decimal = nonneg_money()
    depletion: Decimal = nonneg_money()
    depreciation_and_179: Decimal = nonneg_money()
    employee_benefit_programs: Decimal = nonneg_money()
    insurance_other_than_health: Decimal = nonneg_money()
    interest_mortgage: Decimal = nonneg_money()
    interest_other: Decimal = nonneg_money()
    legal_and_professional: Decimal = nonneg_money()
    office_expense: Decimal = nonneg_money()
    pension_profit_sharing_employees: Decimal = nonneg_money()
    rent_vehicles_equipment: Decimal = nonneg_money()
    rent_other_property: Decimal = nonneg_money()
    repairs_and_maintenance: Decimal = nonneg_money()
    supplies: Decimal = nonneg_money()
    taxes_and_licenses: Decimal = nonneg_money()
    travel: Decimal = nonneg_money()
    meals: Decimal = nonneg_money("Enter the full amount; the engine applies the 50% limit")
    utilities: Decimal = nonneg_money()
    wages: Decimal = nonneg_money()
    other: Decimal = nonneg_money()


class HomeOffice(_Base):
    method: Literal["none", "simplified", "actual"] = "none"
    square_feet: int = Field(default=0, ge=0)
    actual_expenses: Decimal = nonneg_money("Business-use portion already computed (Form 8829)")
    operating_carryover: Decimal = nonneg_money("Operating expenses not allowed in 2025 (Form 8829 line 43). Used "
                                                "only with the actual method")
    depreciation_carryover: Decimal = nonneg_money("Excess casualty losses and depreciation not allowed in 2025 "
                                                   "(Form 8829 line 44). Used only with the actual method")


class VehicleUse(_Base):
    business_miles_h1: Decimal = nonneg_money("Business miles driven January 1 to June 30, 2026")
    business_miles_h2: Decimal = nonneg_money("Business miles driven July 1 to December 31, 2026")
    business_miles: Decimal = nonneg_money(
        "Older full-year total. Leave it out: 2026 has two mileage rates, so ArcaTax needs the two half-year amounts.")
    use_standard_mileage: bool = True
    parking_and_tolls: Decimal = nonneg_money("Business parking fees and tolls. Deductible on top of the standard "
                                              "mileage rate; with actual expenses include them there instead")

    @property
    def split_miles(self) -> Decimal:
        return self.business_miles_h1 + self.business_miles_h2

    @property
    def total_miles(self) -> Decimal:
        return self.split_miles or self.business_miles

    @property
    def needs_split(self) -> bool:
        """A full-year total that the half-year miles do not account for cannot be priced."""
        return self.use_standard_mileage and self.business_miles not in (ZERO, self.split_miles)


class ScheduleCBusiness(_Base):
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    name: Label
    principal_activity: Label = ""
    gross_receipts: Decimal = nonneg_money("Receipts NOT already reported on a 1099-NEC entry")
    returns_and_allowances: Decimal = nonneg_money()
    cost_of_goods_sold: Decimal = nonneg_money()
    other_income: Decimal = nonneg_money()
    expenses: ScheduleCExpenses = Field(default_factory=ScheduleCExpenses)
    home_office: HomeOffice = Field(default_factory=HomeOffice)
    vehicle: VehicleUse = Field(default_factory=VehicleUse)
    material_participation: bool = True
    is_sstb: bool = Field(default=False, description="Specified service trade or business (199A)")
    qbi_w2_wages: Decimal = nonneg_money("W-2 wages paid by the business (199A)")
    qbi_ubia: Decimal = nonneg_money("Unadjusted basis immediately after acquisition of qualified property")
    section_179_carryover: Decimal = nonneg_money("Section 179 not allowed in earlier years: line 13 of last "
                                                  "year's Form 4562 for this business")
    assets: list[DepreciableAsset] = Field(default_factory=list, description="Equipment, vehicles and buildings "
                                           "to depreciate. When given, ArcaTax computes the depreciation line.")


class FarmExpenses(_Base):
    car_and_truck: Decimal = nonneg_money("Line 10")
    chemicals: Decimal = nonneg_money()
    conservation: Decimal = nonneg_money()
    custom_hire: Decimal = nonneg_money("Machine work you paid others for")
    depreciation_and_179: Decimal = nonneg_money("Line 14")
    employee_benefits: Decimal = nonneg_money()
    feed: Decimal = nonneg_money()
    fertilizers_and_lime: Decimal = nonneg_money()
    freight_and_trucking: Decimal = nonneg_money()
    gasoline_fuel_oil: Decimal = nonneg_money()
    insurance: Decimal = nonneg_money()
    mortgage_interest: Decimal = nonneg_money("Line 21a")
    vehicle_loan_interest: Decimal = nonneg_money("Line 21b")
    other_interest: Decimal = nonneg_money("Line 21c")
    labor_hired: Decimal = nonneg_money()
    pension_plans: Decimal = nonneg_money("Line 23")
    rent_vehicles_equipment: Decimal = nonneg_money("Line 24a")
    rent_land_animals: Decimal = nonneg_money("Line 24b")
    repairs: Decimal = nonneg_money()
    seeds_and_plants: Decimal = nonneg_money()
    storage: Decimal = nonneg_money()
    supplies: Decimal = nonneg_money()
    taxes: Decimal = nonneg_money()
    utilities: Decimal = nonneg_money()
    veterinary: Decimal = nonneg_money("Veterinary, breeding and medicine")
    other: Decimal = nonneg_money("Line 32")


class ScheduleFFarm(_Base):
    """A farm you work yourself, on the cash method. Not handled: the accrual method, a farm you do not materially
    participate in, Form 4835 crop-share rent, income averaging and the optional self-employment methods."""
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    name: Label
    principal_activity: Label = Field(default="", description="Principal crop or activity")
    livestock_resale_sales: Decimal = nonneg_money("Line 1a: livestock and items bought for resale, sold this year")
    livestock_resale_cost: Decimal = nonneg_money("Line 1b: what those cost")
    raised_sales: Decimal = nonneg_money("Line 2: livestock, produce and grain you raised")
    cooperative_distributions: Decimal = nonneg_money("Line 3b: taxable amount from Form 1099-PATR")
    program_payments: Decimal = nonneg_money("Line 4b: taxable agricultural program payments")
    ccc_loans: Decimal = nonneg_money("Lines 5a and 5c: CCC loans reported as income or forfeited")
    crop_insurance: Decimal = nonneg_money("Line 6b: crop insurance and disaster payments taxable this year")
    custom_hire_income: Decimal = nonneg_money("Line 7")
    other_income: Decimal = nonneg_money("Line 8")
    expenses: FarmExpenses = Field(default_factory=FarmExpenses)
    material_participation: Literal[True] = True
    qbi_w2_wages: Decimal = nonneg_money("W-2 wages paid by the farm (199A)")
    qbi_ubia: Decimal = nonneg_money("Unadjusted basis of qualified property (199A)")
    section_179_carryover: Decimal = nonneg_money("Section 179 not allowed in earlier years")
    assets: list[DepreciableAsset] = Field(default_factory=list, description="Farm equipment, vehicles and buildings "
                                           "to depreciate. When given, ArcaTax computes line 14.")

    @property
    def is_sstb(self) -> bool:
        return False

    @property
    def gross_income(self) -> Decimal:
        return (self.livestock_resale_sales - self.livestock_resale_cost + self.raised_sales
                + self.cooperative_distributions + self.program_payments + self.ccc_loans + self.crop_insurance
                + self.custom_hire_income + self.other_income)


# ---------------------------------------------------------------------------
# Schedule E: rentals and S-corp pass-throughs
# ---------------------------------------------------------------------------
class RentalExpenses(_Base):
    advertising: Decimal = nonneg_money()
    auto_and_travel: Decimal = nonneg_money()
    cleaning_and_maintenance: Decimal = nonneg_money()
    commissions: Decimal = nonneg_money()
    insurance: Decimal = nonneg_money()
    legal_and_professional: Decimal = nonneg_money()
    management_fees: Decimal = nonneg_money()
    mortgage_interest: Decimal = nonneg_money()
    other_interest: Decimal = nonneg_money()
    repairs: Decimal = nonneg_money()
    supplies: Decimal = nonneg_money()
    taxes: Decimal = nonneg_money()
    utilities: Decimal = nonneg_money()
    depreciation: Decimal = nonneg_money()
    other: Decimal = nonneg_money()


class ScheduleERental(_Base):
    prior_unallowed_passive_loss: Decimal = nonneg_money("Passive loss from earlier years still suspended (Form 8582)")
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    property_description: Label
    rents_received: Decimal = nonneg_money()
    royalties_received: Decimal = nonneg_money("Oil, gas, mineral, book or similar royalties (1099-MISC box 2). Enter "
                                               "a royalty as its own entry, not mixed with rent")
    expenses: RentalExpenses = Field(default_factory=RentalExpenses)
    active_participation: bool = True
    real_estate_professional: bool = Field(
        default=False, description="Treated as non-passive (and not NIIT) when true."
    )
    qbi_trade_or_business: bool = Field(default=False, description="Rental rises to a 199A trade or business")
    qbi_w2_wages: Decimal = nonneg_money()
    qbi_ubia: Decimal = nonneg_money()
    assets: list[DepreciableAsset] = Field(default_factory=list, description="Building, appliances and other "
                                           "things to depreciate. When given, ArcaTax computes the depreciation line.")

    @model_validator(mode="after")
    def _one_kind(self) -> "ScheduleERental":
        if self.royalties_received and (self.rents_received or self.qbi_trade_or_business):
            raise ValueError("Enter royalties as their own entry, without rent or the business (199A) box.")
        return self


class ScheduleK1_1120S(_Base):
    prior_unallowed_passive_loss: Decimal = nonneg_money("Passive loss from earlier years still suspended (Form 8582)")
    prior_suspended_basis_loss: Decimal = nonneg_money("Ordinary loss suspended by stock basis in earlier years")
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    entity_nickname: Label = Field(
        default="", description="A short nickname such as 'my S corp'. Not the legal name: ArcaTax does not store "
                                "entity names or EINs; you type those onto the final form yourself."
    )
    ownership_pct: Decimal = Field(default=ZERO, ge=0, le=100)
    box1_ordinary_business_income: Decimal = money("Negative = loss")
    box2_net_rental_real_estate: Decimal = money()
    box11_section_179: Decimal = nonneg_money("Box 11 Section 179 deduction")
    section_179_carryover: Decimal = nonneg_money("This business's Section 179 not allowed in earlier years")
    box6_royalties: Decimal = nonneg_money("Box 6 Royalties")
    box3_other_net_rental: Decimal = money()
    box4_interest: Decimal = nonneg_money()
    box5a_ordinary_dividends: Decimal = nonneg_money()
    box5b_qualified_dividends: Decimal = nonneg_money()
    box7_net_short_term_gain: Decimal = money()
    box8a_net_long_term_gain: Decimal = money()
    box16c_nondeductible: Decimal = nonneg_money("Box 16 code C, nondeductible expenses")
    box16d_distributions: Decimal = nonneg_money()
    material_participation: bool = True
    # --- Section 199A (K-1 box 17 code V and its statement: QBI, W-2 wages, UBIA). Per the 2025 Shareholder's
    # Instructions for Schedule K-1 (Form 1120-S), W-2 wages and UBIA are parts of code V; codes W-Z are reserved. ---
    qbi_override: Decimal | None = Field(
        default=None, description="Box 17 code V QBI if different from box 1."
    )
    qbi_from_rentals: Decimal = money("The part of the QBI that comes from rentals, if any. The stock-basis limit on "
                                      "the box 1 loss does not reduce it.")
    w2_wages: Decimal = nonneg_money("This shareholder's share of W-2 wages (box 17 code V statement)")
    ubia: Decimal = nonneg_money("This shareholder's share of UBIA (box 17 code V stmt)")
    is_sstb: bool = False
    # --- Basis tracking ---
    stock_basis_start_of_year: Decimal | None = Field(
        default=None, description="Stock basis before this year's activity; enables loss/distribution limits."
    )
    stock_contributions: Decimal = nonneg_money("Money or property put into the corporation for stock this year")

    @model_validator(mode="before")
    @classmethod
    def _drop_legacy_corporation_name(cls, data):
        # Older files stored free-text `corporation_name`, which could hold a legal name. Drop it rather than
        # carry it into `entity_nickname`; the user can give a nickname again.
        if isinstance(data, dict) and "corporation_name" in data:
            data = {k: v for k, v in data.items() if k != "corporation_name"}
        return data

    @property
    def label(self) -> str:
        """Display name: the nickname, or the record id when no nickname was given."""
        return self.entity_nickname.strip() or f"K-1 {self.id}"


class ScheduleK1_1065(_Base):
    """A partner's Schedule K-1 (Form 1065), including an LLC taxed as a partnership."""
    prior_unallowed_passive_loss: Decimal = nonneg_money("Passive loss from earlier years still suspended (Form 8582)")
    id: str = Field(default_factory=_new_id)
    owner: Owner = Owner.TAXPAYER
    entity_nickname: Label = Field(default="", description="A short nickname such as 'my LLC'. Not the legal name.")
    limited_partner: bool = Field(default=False, description="K-1 item G: true if 'Limited partner or other LLC member' is "
                                                             "checked.")
    material_participation: bool = True
    rental_active_participation: bool = Field(default=False, description="Did the partner actively participate in the "
                                              "partnership's rental real estate and own at least 10%? Never for a limited "
                                              "partner.")
    box1_ordinary_business_income: Decimal = money("Negative = loss")
    box2_net_rental_real_estate: Decimal = money()
    box12_section_179: Decimal = nonneg_money("Box 12 Section 179 deduction")
    section_179_carryover: Decimal = nonneg_money("This business's Section 179 not allowed in earlier years")
    box7_royalties: Decimal = nonneg_money("Box 7 Royalties")
    box3_other_net_rental: Decimal = money()
    box4a_guaranteed_services: Decimal = nonneg_money()
    box4b_guaranteed_capital: Decimal = nonneg_money()
    box5_interest: Decimal = nonneg_money()
    box6a_ordinary_dividends: Decimal = nonneg_money()
    box6b_qualified_dividends: Decimal = nonneg_money()
    box8_net_short_term_gain: Decimal = money()
    box9a_net_long_term_gain: Decimal = money()
    box13a_cash_contributions: Decimal = nonneg_money("Box 13 code A")
    box14a_self_employment: Decimal = money("Box 14 code A. Negative = loss")
    box18c_nondeductible: Decimal = nonneg_money("Box 18 code C")
    box19a_distributions: Decimal = nonneg_money("Box 19 code A")
    # --- Section 199A (box 20 code Z statement) ---
    qbi_override: Decimal | None = Field(default=None, description="QBI from the box 20 code Z statement if different from box 1.")
    qbi_from_rentals: Decimal = money("The part of the QBI that comes from rentals, if any.")
    w2_wages: Decimal = nonneg_money()
    ubia: Decimal = nonneg_money()
    is_sstb: bool = False
    # --- Basis in the partnership interest ---
    basis_start_of_year: Decimal | None = Field(default=None, ge=0, description="The partner's adjusted basis at the start of "
                                                "the year, share of debts included, plus the price paid for any interest "
                                                "bought from another partner this year. It is not the item L capital account.")
    cash_contributed: Decimal = nonneg_money("Cash put into the partnership this year (item L)")
    liabilities_beginning: Decimal = nonneg_money("Item K1 beginning, all three kinds added up")
    liabilities_end: Decimal = nonneg_money("Item K1 ending, all three kinds added up")
    nonrecourse_end: Decimal = nonneg_money("Item K1 ending, the 'Nonrecourse' line only")

    @model_validator(mode="after")
    def _limited_cannot_be_active(self) -> "ScheduleK1_1065":
        if self.limited_partner and self.rental_active_participation:
            raise ValueError("A limited partner does not count as actively participating in a rental.")
        return self

    @property
    def guaranteed(self) -> Decimal:
        return self.box4a_guaranteed_services + self.box4b_guaranteed_capital

    @property
    def label(self) -> str:
        return self.entity_nickname.strip() or f"K-1 {self.id}"


# ---------------------------------------------------------------------------
# Health Savings Accounts (Form 8889)
# ---------------------------------------------------------------------------
class HSAAccount(_Base):
    """One person's HSA activity for the year: the inputs of their Form 8889. Typed by the user."""
    owner: Owner = Owner.TAXPAYER
    months_self_only: int = Field(
        default=0, ge=0, le=12,
        description="Months eligible on the 1st with self-only high-deductible coverage. Not months on Medicare.")
    months_family: int = Field(
        default=0, ge=0, le=12, description="Months eligible on the 1st with family high-deductible coverage.")
    your_contributions: Decimal = nonneg_money(
        "Line 2: what you put in yourself for 2026. Not employer or payroll (W-2 box 12 code W) amounts, not rollovers.")
    family_share_pct: Decimal = Field(
        default=Decimal("50"), ge=0, le=100,
        description="Spouses with two HSAs and family coverage: this person's share of the family limit. "
                    "50 unless you agreed otherwise.")
    excess_withdrawn_by_due_date: Answer = Field(
        default=Answer.UNKNOWN,
        description="Only if you put in more than the limit: will the extra and its earnings be withdrawn by the due date?")
    distributions: Decimal = nonneg_money("Line 14a: Form 1099-SA box 1")
    rolled_over_or_excess_returned: Decimal = nonneg_money("Line 14b: rollovers and returned excess contributions")
    qualified_medical_expenses: Decimal = nonneg_money("Line 15: unreimbursed medical costs paid from the HSA")
    penalty_exception_amount: Decimal | None = Field(
        default=None, ge=0,
        description="Line 17a: the part of a non-medical withdrawal taken after age 65, disability or death. "
                    "0 if none; leave out if not asked yet.")

    @model_validator(mode="after")
    def _check(self):
        if self.months_self_only + self.months_family > 12:
            raise ValueError("Self-only and family months together cannot be more than 12.")
        if self.rolled_over_or_excess_returned > self.distributions:
            raise ValueError("Line 14b cannot be more than the distributions on line 14a.")
        return self


# ---------------------------------------------------------------------------
# Deductions, adjustments, payments
# ---------------------------------------------------------------------------
class ItemizedDeductions(_Base):
    medical_and_dental: Decimal = nonneg_money("Total unreimbursed; the 7.5% AGI floor is applied for you")
    state_local_income_or_sales_tax: Decimal = nonneg_money()
    real_estate_taxes: Decimal = nonneg_money()
    personal_property_taxes: Decimal = nonneg_money()
    home_mortgage_interest: Decimal = nonneg_money("Deductible amount (after the $750k debt limit)")
    investment_interest: Decimal = nonneg_money()
    charity_cash: Decimal = nonneg_money()
    charity_noncash: Decimal = nonneg_money()
    casualty_loss_disaster: Decimal = nonneg_money()
    other_itemized: Decimal = nonneg_money()


class Adjustments(_Base):
    """Schedule 1 Part II adjustments the user supplies (SE tax deduction is computed)."""

    self_employed_health_insurance: Decimal = nonneg_money()
    sep_ira_contribution: Decimal = nonneg_money()
    solo_401k_employee_deferral: Decimal = nonneg_money()
    solo_401k_employer_contribution: Decimal = nonneg_money()
    hsa_deduction: Decimal = nonneg_money(
        "Legacy: a pre-computed Form 8889 line 13. Prefer update_other_inputs 'hsa'; ArcaTax refuses both.")
    ira_deduction: Decimal = nonneg_money(
        "Legacy: a pre-computed deduction. Prefer the two ira_contribution fields; ArcaTax refuses both.")
    ira_contribution_taxpayer: Decimal = nonneg_money("Traditional IRA contributions for 2026 (not Roth, not rollovers)")
    ira_contribution_spouse: Decimal = nonneg_money("Spouse's traditional IRA contributions, joint returns only")
    spouse_covered_by_workplace_plan: Literal["yes", "no", "unknown"] = Field(
        default="unknown", description="Married filing separately only: is your spouse in a retirement plan at work?")
    student_loan_interest: Decimal = nonneg_money(
        "Deductible student loan interest (Schedule 1 line 21), already limited. Kept apart from other_adjustments "
        "because the Social Security worksheet leaves it out.")
    student_loan_interest_paid: Decimal = nonneg_money(
        "Interest paid, Form 1098-E box 1. ArcaTax applies the $2,500 cap and the income phaseout.")
    other_adjustments: Decimal = nonneg_money("Pre-computed pass-through for any other adjustment")


class CarePerson(_Base):
    name: Label = Field(description="The dependent's name as entered in the profile")
    expenses: Decimal = nonneg_money("Care you paid for this person in 2026, including amounts your plan reimbursed")
    disabled: bool = Field(default=False, description="Not able to care for themselves (any age, or a spouse)")


class DependentCare(_Base):
    """Form 2441. Pass an empty `persons` list to record that there were no care expenses."""

    persons: list[CarePerson] = Field(default_factory=list)
    forfeited: Decimal = nonneg_money("Plan benefits forfeited or carried into 2027 (Form 2441 line 14)")
    student_or_disabled_months_taxpayer: int = Field(default=0, ge=0, le=12)
    student_or_disabled_months_spouse: int = Field(default=0, ge=0, le=12)


class EducationStudent(_Base):
    name: Label = Field(description="The student: you, your spouse or a dependent")
    expenses: Decimal = nonneg_money("Tuition and required fees paid for 2026, less tax-free scholarships and aid")
    american_opportunity_eligible: bool = Field(
        default=False, description="Confirmed: first 4 years of college not yet finished, at least half-time, credit "
                                   "claimed in fewer than 4 earlier years, no drug felony. Otherwise lifetime learning.")


class Education(_Base):
    """Form 8863. Pass an empty `students` list to record that there were no education expenses."""

    students: list[EducationStudent] = Field(default_factory=list)
    refundable_part_barred: bool | None = Field(
        default=None, description="Form 8863 line 7 box: under 24 and meeting the conditions that bar the refund")


class RetirementSavings(_Base):
    """Answers Form 8880 needs. Traditional IRA contributions and W-2 deferrals are already known."""

    roth_ira_taxpayer: Decimal = nonneg_money("Roth IRA and ABLE contributions for 2026")
    roth_ira_spouse: Decimal = nonneg_money("Spouse's Roth IRA and ABLE contributions for 2026")
    distributions: Decimal = nonneg_money("Retirement or ABLE distributions from 2024 through the 2026 return due date "
                                          "that Form 8880 line 4 counts (not rollovers)")
    student_taxpayer: bool = Field(default=False, description="Full-time student during 5 months of the year")
    student_spouse: bool = False


class MarketplacePeriod(_Base):
    """Months of one Form 1095-A with the same monthly amounts."""

    months: list[int] = Field(description="Months these amounts apply to, 1 = January")
    premium: Decimal = nonneg_money("Monthly enrollment premium, 1095-A column A")
    benchmark_premium: Decimal = nonneg_money("Monthly second lowest cost silver plan premium, column B")
    advance_payment: Decimal = nonneg_money("Monthly advance premium tax credit, column C")

    @field_validator("months")
    @classmethod
    def _real_months(cls, v: list[int]) -> list[int]:
        if not v or any(m < 1 or m > 12 for m in v) or len(set(v)) != len(v):
            raise ValueError("months are 1 to 12, each listed once")
        return v


class Marketplace(_Base):
    """Form 8962. Pass an empty `periods` list to record that there was no Marketplace coverage."""

    periods: list[MarketplacePeriod] = Field(default_factory=list)
    poverty_table: Literal["contiguous", "alaska", "hawaii"] = "contiguous"
    dependents_modified_agi: Decimal = nonneg_money("Modified AGI of dependents who had to file a return")
    abuse_or_abandonment_exception: bool = Field(
        default=False, description="Married filing separately: qualifies for the domestic abuse or abandonment exception")


class NewDeductions(_Base):
    """Schedule 1-A tips, overtime and car loan interest. W-2 box 12 codes TP and TT are read from the W-2s."""

    tips_not_on_w2: Decimal = nonneg_money("Qualified tips not in W-2 box 12 code TP, e.g. unreported tips on Form 4137")
    self_employed_tips: Decimal = nonneg_money("Qualified tips received in your own business")
    overtime_not_on_w2: Decimal = nonneg_money(
        "Qualified overtime (only the extra half of time-and-a-half) not in W-2 box 12 code TT")
    car_loan_interest: Decimal = nonneg_money("Interest paid on a loan for a new personal-use vehicle")
    vehicle_qualifies: bool | None = Field(default=None, description="Loan taken after 2024, vehicle new (you are the "
                                           "first user), final assembly in the United States, personal use")


class TaxFacts(_Base):
    """Facts that only raise a flag (AMT)."""

    iso_bargain_element: Decimal = nonneg_money(
        "Incentive stock options exercised and held: market value at exercise less the price paid (Form 3921)")
    private_activity_bond_interest: Decimal = nonneg_money("1099-INT box 9 and 1099-DIV box 13")


class FiledReturn(_Base):
    """The return as originally filed, to work out an amendment (Form 1040-X)."""

    agi: Decimal = money("Line 11")
    deductions: Decimal = nonneg_money("Line 14")
    taxable_income: Decimal = nonneg_money("Line 15")
    total_tax: Decimal = nonneg_money("Line 24")
    total_payments: Decimal = nonneg_money("Line 33")
    # Only needed to fill Form 1040-X; give 0 where the line was blank.
    deduction: Decimal | None = Field(default=None, description="Line 12e")
    charity_nonitemizer: Decimal | None = Field(default=None, description="Line 12f")
    schedule_1a: Decimal | None = Field(default=None, description="Line 13a")
    qbi: Decimal | None = Field(default=None, description="Line 13b")
    tax: Decimal | None = Field(default=None, description="Line 18")
    credits: Decimal | None = Field(default=None, description="Line 21")
    other_taxes: Decimal | None = Field(default=None, description="Line 23")
    withholding: Decimal | None = Field(default=None, description="Line 25d plus excess social security tax")
    estimated_payments: Decimal | None = Field(default=None, description="Line 26")
    eic: Decimal | None = Field(default=None, description="Line 27")
    refundable_credits: Decimal | None = Field(default=None, description="Lines 28 to 31, without excess social security")
    paid_with_return: Decimal | None = Field(default=None, description="Tax paid with the return, the extension or later")
    overpayment: Decimal | None = Field(default=None, description="Line 34, refunded or applied")


class StateRefund(_Base):
    """A 2025 state or local income tax refund received in 2026 (1099-G box 2)."""

    amount: Decimal = nonneg_money()
    itemized_last_year: bool = Field(default=False, description="False: the refund is not taxable")
    deducted_sales_tax: bool = Field(default=False, description="Deducted sales tax instead of income tax: not taxable")
    last_year_itemized_total: Decimal | None = Field(default=None, ge=0)
    last_year_standard_deduction: Decimal | None = Field(default=None, ge=0)
    last_year_salt_paid: Decimal | None = Field(default=None, ge=0, description="2025 Schedule A line 5d")
    last_year_salt_deducted: Decimal | None = Field(default=None, ge=0, description="2025 Schedule A line 5e")
    sales_tax_alternative: Decimal = nonneg_money("Sales tax you could have deducted instead, if known")


class Payments(_Base):
    prior_year_total_tax: Decimal | None = Field(default=None, ge=0, description="2025 total tax (Form 1040 line 24, less "
                                                 "refundable credits), for the Form 2210 safe harbor")
    prior_year_agi: Decimal | None = Field(default=None, description="2025 Form 1040 line 11")
    estimated_payments_by_quarter: list[Decimal] = Field(
        default_factory=list, max_length=4, description="Estimated payments for April, June, September and January")
    estimated_tax_payments: Decimal = nonneg_money("Total of 1040-ES payments made for 2026")
    prior_year_overpayment_applied: Decimal = nonneg_money()
    other_federal_withholding: Decimal = nonneg_money("e.g. SSA-1099, 1099-R, 1099-G box 4")

    @model_validator(mode="after")
    def _quarters_total(self) -> "Payments":
        if self.estimated_payments_by_quarter:
            if any(q < 0 for q in self.estimated_payments_by_quarter):
                raise ValueError("Quarterly payments cannot be negative.")
            total = sum(self.estimated_payments_by_quarter, ZERO)
            if not self.estimated_tax_payments:
                self.__dict__["estimated_tax_payments"] = total
            elif self.estimated_tax_payments != total:
                raise ValueError("estimated_tax_payments does not equal the sum of the quarterly payments.")
        return self


class OtherIncome(_Base):
    ira_pension_taxable: Decimal = nonneg_money(
        "Legacy: a pre-computed taxable 1099-R total. Prefer one upsert_1099 1099-R record per form; ArcaTax "
        "refuses to calculate when both are used.")
    social_security_taxable: Decimal = nonneg_money(
        "Legacy: a pre-computed line 6b. Prefer an upsert_1099 SSA-1099 record; ArcaTax refuses to calculate when both "
        "are used.")
    unemployment: Decimal = nonneg_money("1099-G box 1, less any repaid in 2026 (Schedule 1 line 7)")
    state_refund: StateRefund | None = None
    gambling_winnings: Decimal = nonneg_money("All gambling winnings, W-2G or not (Schedule 1 line 8b)")
    gambling_losses: Decimal = nonneg_money("Deducted only if you itemize: 90% of losses, up to winnings")
    other_income: Decimal = money("Any other income not listed above (Schedule 1 line 8z)")


class HomeSale(_Base):
    """The sale of your main home this year."""
    sales_price: Decimal = nonneg_money()
    selling_expenses: Decimal = nonneg_money("Commissions, fees and closing costs you paid as seller")
    cost_and_improvements: Decimal = nonneg_money("What you paid, plus buying costs and improvements")
    depreciation_after_may_1997: Decimal = nonneg_money("Depreciation taken for renting it or a home office")
    months_owned: int = Field(ge=0, le=1200)
    months_lived_in: int = Field(ge=0, le=60, description="Months it was your main home in the 5 years before the sale")
    nonqualified_months: int = Field(default=0, ge=0, le=1200, description="Months after 2008, before you last moved "
                                     "in, when it was not your main home (a second home or rental first)")
    excluded_another_sale_in_2_years: bool = False
    months_since_other_sale: int = Field(default=0, ge=0, le=24)
    spouse_also_qualifies: bool = Field(default=False, description="Joint return: your spouse also lived there 24 "
                                        "months and excluded no other sale in 2 years")
    reduced_exclusion_reason: bool = Field(default=False, description="You sold before qualifying because of work, "
                                           "health or an unforeseen event")
    received_1099_s: bool = False
    date_acquired: date | None = None
    date_sold: date | None = None


class ScheduleK1_1041(_Base):
    """A beneficiary's share from an estate or trust. Not handled: box 11 code B and NOL codes E and F, box 12 (AMT)
    and the box 13 business credits."""
    id: str = Field(default_factory=_new_id)
    entity_nickname: Label = Field(description="A nickname, never the estate's or trust's legal name")
    box1_interest: Decimal = nonneg_money("Box 1")
    box2a_ordinary_dividends: Decimal = nonneg_money("Box 2a")
    box2b_qualified_dividends: Decimal = nonneg_money("Box 2b")
    box3_short_term_gain: Decimal = nonneg_money("Box 3")
    box4a_long_term_gain: Decimal = nonneg_money("Box 4a")
    box4b_rate_28_gain: Decimal = nonneg_money("Box 4b")
    box4c_unrecaptured_1250_gain: Decimal = nonneg_money("Box 4c")
    box5_other_portfolio_income: Decimal = nonneg_money("Box 5")
    box6_business_income: Decimal = nonneg_money("Box 6")
    box7_rental_real_estate_income: Decimal = nonneg_money("Box 7")
    box8_other_rental_income: Decimal = nonneg_money("Box 8")
    box9_deductions: Decimal = nonneg_money("Box 9 depreciation, depletion and amortization")
    box11a_excess_deductions: Decimal = nonneg_money("Box 11 code A")
    box11c_short_term_loss_carryover: Decimal = nonneg_money("Box 11 code C, as a positive number")
    box11d_long_term_loss_carryover: Decimal = nonneg_money("Box 11 code D, as a positive number")
    box13a_estimated_tax: Decimal = nonneg_money("Box 13 code A")
    box13b_backup_withholding: Decimal = nonneg_money("Box 13 code B")
    box14a_tax_exempt_interest: Decimal = nonneg_money("Box 14 code A")
    box14b_foreign_tax: Decimal = nonneg_money("Box 14 code B")
    qbi_income: Decimal = money("Box 14 code I statement: qualified business income")
    w2_wages: Decimal = nonneg_money("Box 14 code I statement")
    ubia: Decimal = nonneg_money("Box 14 code I statement")

    @property
    def label(self) -> str:
        return self.entity_nickname


class ForeignEarnedIncome(_Base):
    """Form 2555, one per person working abroad. Enter the pay itself with `upsert_w2` (or a Schedule C); this record
    says how much of it can be excluded."""
    owner: Owner = Owner.TAXPAYER
    test: Literal["physical_presence", "bona_fide_residence"]
    foreign_earned_income: Decimal = nonneg_money("Foreign pay already entered as wages or business profit")
    qualifying_days: int = Field(ge=0, le=366, description="Days of the qualifying period that fall in this year")
    housing_expenses: Decimal = nonneg_money("Qualified foreign housing expenses (not for the self-employed)")
    housing_limit: Decimal = nonneg_money("The IRS annual housing limit for your city, if higher than the standard one")
    employee: bool = True


class ForeignTax(_Base):
    """Form 1116: foreign-source income and the foreign tax on it, passive (dividends, interest) and general (work)."""
    passive_income: Decimal = nonneg_money("Foreign-source dividends and interest, gross")
    passive_tax_paid: Decimal | None = Field(default=None, ge=0, description="Leave out to use the foreign tax on "
                                             "your 1099s and estate K-1s")
    passive_carryover: Decimal = nonneg_money("Unused passive foreign tax from the last 10 years")
    general_income: Decimal = nonneg_money("Foreign-source pay or business income, less any amount excluded")
    general_tax_paid: Decimal = nonneg_money()
    general_carryover: Decimal = nonneg_money()


class HouseholdEmployer(_Base):
    """Schedule H: you paid a nanny, housekeeper or other household employee."""
    social_security_wages: Decimal = nonneg_money("Cash wages to each employee paid $3,000 or more this year")
    federal_income_tax_withheld: Decimal = nonneg_money()
    paid_1000_in_a_quarter: bool = Field(default=False, description="Paid $1,000 or more to all household employees "
                                         "in any quarter of this year or last")
    futa_wages: Decimal = nonneg_money("The first $7,000 paid to each employee")
    state_unemployment_paid_on_time: bool = True


class UncollectedWages(_Base):
    """Tips you did not report to your employer (Form 4137), or pay you should have received as an employee
    (Form 8919). Enter the amount here only, not also as a W-2 or Schedule C."""
    owner: Owner = Owner.TAXPAYER
    kind: Literal["unreported_tips", "misclassified_wages"]
    amount: Decimal = nonneg_money()


class IRABasis(_Base):
    """Form 8606, one per person with after-tax money in a traditional, SEP or SIMPLE IRA."""
    owner: Owner = Owner.TAXPAYER
    basis_from_earlier_years: Decimal = nonneg_money("Line 14 of your last Form 8606")
    nondeductible_contributions: Decimal = nonneg_money("This year's contributions you did not deduct")
    year_end_value: Decimal = nonneg_money("Value of all your traditional, SEP and SIMPLE IRAs on December 31")
    distributions: Decimal = nonneg_money("Traditional IRA distributions this year, not rollovers or conversions")
    conversions: Decimal = nonneg_money("Amount converted to a Roth IRA this year")


class CanceledDebt(_Base):
    """A Form 1099-C."""
    amount: Decimal = nonneg_money("Box 2")
    exclusion: Literal["none", "insolvency", "bankruptcy", "principal_residence"] = "none"
    insolvent_by: Decimal = nonneg_money("How much your debts exceeded your assets just before the cancellation")


class Adoption(_Base):
    expenses: Decimal = nonneg_money("Qualified expenses that count this year")
    special_needs: bool = False
    claimed_in_earlier_years: Decimal = nonneg_money()


class EVCharger(_Base):
    cost: Decimal = nonneg_money()
    placed_in_service: date
    eligible_census_tract: bool = Field(description="The home is in a low-income or rural census tract")


class CapitalLossCarryovers(_Base):
    qbi_loss: Decimal = nonneg_money("Qualified business loss carried into 2026 (2025 Form 8995 line 16)")
    short_term: Decimal = nonneg_money("Positive number from last year's Schedule D worksheet")
    long_term: Decimal = nonneg_money()
    section_1231_losses_prior_5_years: Decimal = nonneg_money(
        "Net section 1231 losses (Form 4797) of the last 5 years not yet recaptured; ask when business property was sold")


class PriorYearAnswers(_Base):
    """The user's answers to the optional quick screen about last year. None means not answered (or "not sure").
    They only decide which checklist items appear; no answer changes a number on the return."""

    w2_job: bool | None = Field(default=None, description="Had a job with a W-2 last year")
    interest: bool | None = Field(default=None, description="Received interest (1099-INT) last year")
    dividends: bool | None = Field(default=None, description="Received dividends (1099-DIV) last year")
    sold_investments: bool | None = Field(default=None, description="Sold investments (1099-B) last year")
    capital_loss_carryover: bool | None = Field(default=None, description="Last year's return ended with a capital loss carryover")
    self_employment: bool | None = Field(default=None, description="Had self-employment income (Schedule C) last year")
    rental: bool | None = Field(default=None, description="Owned a rental property (Schedule E) last year")
    s_corp_k1: bool | None = Field(default=None, description="Owned part of an S corporation (K-1 from 1120-S) last year")
    partnership_k1: bool | None = Field(default=None, description="Was a partner (K-1 from 1065) last year")
    retirement_distributions: bool | None = Field(default=None, description="Took retirement distributions (1099-R) last year")
    social_security: bool | None = Field(default=None, description="Received Social Security benefits last year")
    itemized: bool | None = Field(default=None, description="Itemized deductions (Schedule A) last year")
    estimated_or_applied: bool | None = Field(default=None, description="Made 2026 estimated payments or applied a 2025 refund to 2026")
    hsa: bool | None = Field(default=None, description="Had a Health Savings Account last year")
    marketplace_insurance: bool | None = Field(default=None, description="Had Marketplace health insurance (1095-A) last year")
    other_carryforwards: bool | None = Field(default=None, description="Last year's return carried other losses or deductions forward")


class ChecklistMark(str, Enum):
    DONE = "done"
    NOT_THIS_YEAR = "not_this_year"


class ChecklistState(_Base):
    last_year: PriorYearAnswers = Field(default_factory=PriorYearAnswers)
    marks: dict[str, ChecklistMark] = Field(default_factory=dict, description="Item id -> the user's own mark")


class StateInputs(_Base):
    """What one state return needs beyond the federal data. Answers are numbers, yes/no or a listed choice only."""

    residency: Literal["full_year", "part_year", "nonresident"] = "full_year"
    withholding: Decimal = nonneg_money("State income tax withheld (W-2 box 17 and 1099 state boxes) for this state")
    estimated_payments: Decimal = nonneg_money("State estimated tax payments for this year")
    answers: dict[str, bool | Decimal | Label] = Field(
        default_factory=dict, description="Question name -> answer; see list_state_returns")

    @field_validator("answers", mode="before")
    @classmethod
    def _numbers(cls, v: Any) -> Any:
        """Amounts are saved as strings in the JSON file; read them back as numbers."""
        def number(x: Any) -> Any:
            if isinstance(x, (int, float)) and not isinstance(x, bool):
                return Decimal(str(x))     # left alone, 0 and 1 would be read as false and true
            if isinstance(x, str) and re.fullmatch(r"-?\d+(\.\d+)?", x.strip()):
                return Decimal(x.strip())
            return x
        return {k: number(x) for k, x in v.items()} if isinstance(v, dict) else v


# ---------------------------------------------------------------------------
# Root state
# ---------------------------------------------------------------------------
class TaxReturnState(_Base):
    tax_year: int = SUPPORTED_TAX_YEAR
    profile: TaxpayerProfile = Field(default_factory=TaxpayerProfile)
    states: dict[str, StateInputs] = Field(default_factory=dict, description="State code -> that state's inputs")
    w2s: list[W2Document] = Field(default_factory=list)
    forms_1099: list[Form1099] = Field(default_factory=list)
    schedule_c: list[ScheduleCBusiness] = Field(default_factory=list)
    schedule_e: list[ScheduleERental] = Field(default_factory=list)
    k1_1120s: list[ScheduleK1_1120S] = Field(default_factory=list)
    k1_1065: list[ScheduleK1_1065] = Field(default_factory=list)
    k1_1041: list[ScheduleK1_1041] = Field(default_factory=list)
    schedule_f: list[ScheduleFFarm] = Field(default_factory=list)
    itemized: ItemizedDeductions | None = None
    adjustments: Adjustments = Field(default_factory=Adjustments)
    payments: Payments = Field(default_factory=Payments)
    other_income: OtherIncome = Field(default_factory=OtherIncome)
    new_deductions: NewDeductions | None = None
    tax_facts: TaxFacts | None = None
    filed_return: FiledReturn | None = None
    carryovers: CapitalLossCarryovers = Field(default_factory=CapitalLossCarryovers)
    home_sale: HomeSale | None = None
    foreign_earned_income: list[ForeignEarnedIncome] = Field(default_factory=list)
    foreign_tax: ForeignTax | None = None
    household_employer: HouseholdEmployer | None = None
    wages_without_withholding: list[UncollectedWages] = Field(default_factory=list)
    ira_basis: list[IRABasis] = Field(default_factory=list)
    canceled_debts: list[CanceledDebt] = Field(default_factory=list)
    adoptions: list[Adoption] = Field(default_factory=list)
    ev_charger: EVCharger | None = None
    k1_imports: dict[str, str] = Field(default_factory=dict, description="K-1 record id -> the business-side version "
                                       "it was imported from (core/k1_handoff.py).")
    hsa: list[HSAAccount] = Field(default_factory=list)
    dependent_care: DependentCare | None = None
    marketplace: Marketplace | None = None
    education: Education | None = None
    retirement_savings: RetirementSavings | None = None
    checklist: ChecklistState = Field(default_factory=ChecklistState)
    updated_at: str | None = None

    # -- convenience --------------------------------------------------------
    def all_documents(self) -> list[_Base]:
        return [*self.w2s, *self.forms_1099, *self.schedule_c, *self.schedule_e, *self.k1_1120s, *self.k1_1065, *self.k1_1041, *self.schedule_f]

    def upsert(self, collection: str, doc: _Base) -> bool:
        """Insert or replace by ``id``. Returns True if an existing record was replaced."""
        items: list = getattr(self, collection)
        for i, existing in enumerate(items):
            if existing.id == doc.id:  # type: ignore[attr-defined]
                items[i] = doc
                return True
        items.append(doc)
        return False

    def remove(self, doc_id: str) -> bool:
        for name in ("w2s", "forms_1099", "schedule_c", "schedule_e", "k1_1120s", "k1_1065", "k1_1041", "schedule_f"):
            items: list = getattr(self, name)
            for i, existing in enumerate(items):
                if existing.id == doc_id:
                    del items[i]
                    self.k1_imports.pop(doc_id, None)
                    return True
        return False


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def load_state(year: int = SUPPORTED_TAX_YEAR, path: Path | None = None) -> TaxReturnState:
    p = path or state_path(year)
    if not p.exists():
        return TaxReturnState(tax_year=year)
    text = p.read_text(encoding="utf-8")
    state, redacted = _parse_state(text)
    if _LEGACY_KEY in text or redacted:
        save_state(state, p)   # rewrite now so the removed value does not stay in the live file
    if redacted:
        _MIGRATION_NOTES.append(f"{redacted} saved label(s) looked like an ID number or address and were replaced with "
                                f"{REDACTED}. No amounts changed. Give each one a short nickname.")
    _MIGRATION_NOTES.extend(scrub_legacy_backups(p))
    return state


# ---------------------------------------------------------------------------
# Migration: K-1 `corporation_name` (could hold a legal name) -> `entity_nickname`
# ---------------------------------------------------------------------------
_LEGACY_KEY = '"corporation_name"'
_MIGRATION_NOTES: list[str] = []


def _parse_state(text: str) -> tuple[TaxReturnState, int]:
    """Parse a saved return. Labels saved before identifiers were refused are redacted, so the return still opens.
    Returns (state, number of labels redacted)."""
    data = json.loads(text)
    records = [(d, ("name",)) for d in (data.get("profile") or {}).get("dependents") or []]
    for collection, keys in (("w2s", ("employer_name",)), ("forms_1099", ("payer",)),
                             ("schedule_c", ("name", "principal_activity")), ("schedule_e", ("property_description",)),
                             ("k1_1120s", ("entity_nickname",)), ("k1_1065", ("entity_nickname",)),
                             ("k1_1041", ("entity_nickname",)),
                             ("schedule_f", ("name", "principal_activity"))):
        records += [(d, keys) for d in data.get(collection) or []]
    redacted = 0
    for record, keys in records:
        for k in keys:
            if isinstance(record.get(k), str) and label_problem(record[k]):
                record[k] = REDACTED
                redacted += 1
    return TaxReturnState.model_validate_json(json.dumps(data) if redacted else text), redacted


def pop_migration_notes() -> list[str]:
    """Return (and clear) user-facing notes from data migrations run since the last call."""
    notes = list(_MIGRATION_NOTES)
    _MIGRATION_NOTES.clear()
    return notes


def scrub_legacy_backups(state_file: Path) -> list[str]:
    """Rewrite snapshots in ``backups/`` that still hold ``corporation_name`` or an identifier-shaped label.

    File names and modification times are kept, so snapshot rotation order is unchanged. A snapshot that holds
    the legacy field but cannot be parsed is deleted, because it cannot be cleaned. Returns notes for the user
    (snapshot file names only, never their contents).
    """
    bdir = state_file.parent / "backups"
    notes: list[str] = []
    if not bdir.is_dir():
        return notes
    for snap in sorted(bdir.glob("return_*.json")):
        try:
            text = snap.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = None
        legacy = text is None or _LEGACY_KEY in text
        try:
            if text is None:
                raise ValueError("unreadable")
            snapshot, redacted = _parse_state(text)
            if not (legacy or redacted):
                continue
            clean = snapshot.model_dump_json(indent=2)
        except (ValueError, AttributeError, TypeError):
            if not legacy:
                continue
            snap.unlink(missing_ok=True)
            notes.append(f"Deleted backup {snap.name}: it could not be read, so an old S-corporation name in it "
                         "could not be removed.")
            continue
        st = snap.stat()
        tmp = snap.with_name(snap.name + ".tmp")
        tmp.write_text(clean, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        tmp.replace(snap)
    return notes


def save_state(state: TaxReturnState, path: Path | None = None) -> Path:
    p = path or state_path(state.tax_year)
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
