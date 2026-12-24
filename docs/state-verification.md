# State figure verification, 2026-12-24

Each figure in `rules/2026/states/<xx>.yaml` names its `source`, and the file's `sources:` block gives the URL.
This pass compared rates, brackets, deductions, exemptions and credits, including numbers written inside
line formulas, with those official documents.

It checks numbers only. It does not check that a state's calculation is complete or follows the form.

## Changes made

- **Washington (wrong figure):** the 2026 capital gains deduction is $290,000 and the charitable cap $116,000.
  The rules still used the 2025 $278,000 and $111,000, which overstated tax by up to $840, or $1,188 for gains in the 9.9% tier (more with donations).
- Illinois: the $2,925 exemption is right, but its link now serves the 2027 booklet. It now cites IDOR's bulletin.
- Marked verified after checking: New Jersey brackets, New York, Oklahoma brackets, Virginia exemptions and thresholds.

## By state

"Verified" means the figure was read from final 2026 guidance or current statute. The others match the newest
official document found, which is a draft, an earlier year or a withholding publication.

| State | How read | Blocks verified | Not yet verified |
|---|---|---|---|
| AL | exact text | 2 of 3 | personal_exemption |
| AR | exact text | 4 of 5 | personal_credits |
| AZ | exact text | 1 of 5 | std_deduction, rate, age65, blind |
| CA | exact text | 0 of 12 | std_deduction, personal_credit, dependent_credit, renter_credit, renter_limit, phaseout_start, phaseout_step, phaseout_per_step, mhs_threshold, mhs_rate, medical_floor, main |
| CO | summary reader | 1 of 2 | rate |
| CT | exact text | 1 of 9 | exemption_max, exemption_start, po_start, po_step, po_amount, po_max, recapture_start, ss_limit |
| DC | exact text | 2 of 3 | addl_ded |
| DE | exact text | 4 of 4 | none |
| GA | exact text | 4 of 4 | none |
| HI | exact text | 2 of 3 | exemption |
| IA | exact text | 1 of 5 | personal_credit, aged_blind_credit, dependent_credit, eitc_pct |
| ID | exact text | 2 of 3 | threshold |
| IL | exact text | 2 of 6 | aged_blind, exemption_agi_limit, eitc_pct, ctc_pct |
| IN | exact text | 1 of 5 | exemption, child_extra, rent_max, property_max |
| KS | exact text | 5 of 5 | none |
| KY | exact text | 2 of 4 | pension_max, aged_blind_credit |
| LA | exact text | 2 of 4 | retirement_max, eitc_pct |
| MA | summary reader | 5 of 12 | exemption, dependent, aged, blind, rent_max, eitc_pct, child_credit |
| MD | exact text | 28 of 28 | none |
| ME | exact text; exemption and standard deduction limit by summary reader | 9 of 9 | none |
| MI | exact text | 2 of 3 | eitc_pct |
| MN | exact text | 6 of 6 | none |
| MO | exact text | 5 of 5 | none |
| MS | exact text | 0 of 4 | exemption, extra_exemption, std, main |
| MT | exact text | 1 of 1 | none |
| NC | exact text | 4 of 4 | none |
| ND | exact text | 1 of 1 | none |
| NE | exact text | 0 of 3 | std, exemption_credit, main |
| NJ | exact text | 4 of 4 | none |
| NM | exact text | 1 of 3 | dependent_deduction, lmi_limit |
| NY | exact text | 25 of 25 | none |
| OH | exact text | 1 of 3 | exemption_credit, joint_max |
| OK | exact text | 4 of 4 | none |
| OR | exact text | 5 of 8 | extra_std, phase_start, phase_width |
| PA | exact text | 1 of 3 | forgive_base, forgive_dependent |
| RI | exact text | 5 of 5 | none |
| SC | exact text | 5 of 6 | age65_deduction |
| UT | exact text | 1 of 3 | personal_exemption, threshold |
| VA | exact text | 7 of 7 | none |
| VT | exact text | 3 of 4 | main |
| WA | exact text | 6 of 6 | none |
| WI | exact text | 7 of 7 | none |
| WV | exact text | 3 of 3 | none |

No income tax, nothing numeric to check: AK, FL, NH, NV, SD, TN, TX, WY.

## Recheck

- January 2027: California (2026 Form 540 booklet and exemption phaseout), Massachusetts (final Form 1, age 65
  amount), Nebraska and Ohio (final forms), and every block listed as not yet verified.
- Ohio: the draft booklet says both $26,050 and $26,650 for the 0% bracket. The statute page's $26,050 is used.
