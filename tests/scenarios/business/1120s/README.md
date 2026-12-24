# Form 1120-S hand-checked scenarios

Each worksheet carries its own status line. A worksheet marked `APPROVED <date>` has frozen expected values; a
`DRAFT` worksheet does not, and no engine code may be written against its numbers until the owner approves it.

| Scenario | Status |
|---|---|
| S1 simple profitable year | APPROVED 2026-11-13 |
| S2 loss year | APPROVED 2026-11-13 |
| S3 mid-year ownership change | APPROVED 2026-11-13 (item G to 4 decimals is ArcaTax's convention, "confirm with a preparer") |
| S4 distributions over AAA and basis | APPROVED 2026-11-13 |
| S5 rental, Schedules L and M-1 | APPROVED 2026-11-13 (Schedule L line 17/20 mortgage split added at the owner's request) |
| S6 capital gains and dividends | APPROVED 2026-11-13 |
| S9 net negative adjustment with distributions | APPROVED 2026-11-13 |
| S10 Form 8949 path (Box B, Box D with code W, Box F) | APPROVED 2026-11-13 |
| S11 Form 1125-A, purchases only | APPROVED 2026-11-13 |
| S12 Form 1125-A, labor and other costs | APPROVED 2026-11-13 |
| S13 Form 1125-A, lower of cost or market (revised: ordinary market decline) | APPROVED 2026-11-13 |
| S14 Form 1125-A refusal cases (no figures) | APPROVED 2026-11-13 |

Scenario `.yaml` files hold the frozen values for the lines the engine computes so far: all approved scenarios.

Each worksheet derives every computed line by hand from the IRS form and instructions, without using ArcaTax.
All amounts are whole dollars. Line numbers and titles are from the **2025** Form 1120-S and Schedule K-1 (Form 1120-S),
the latest finals; recheck against the 2026 finals when published.

## Sources used in the worksheets

| Tag | Source |
|---|---|
| [F] | Form 1120-S (2025), pages 1-5: https://www.irs.gov/pub/irs-pdf/f1120s.pdf |
| [K1] | Schedule K-1 (Form 1120-S) (2025): https://www.irs.gov/pub/irs-pdf/f1120ssk.pdf |
| [I] | Instructions for Form 1120-S (2025): https://www.irs.gov/instructions/i1120s |
| [IK1] | Shareholder's Instructions for Schedule K-1 (Form 1120-S) (2025): https://www.irs.gov/instructions/i1120ssk |
| [274] | IRC 274(n)(1), 50% limit on meals; restated in [I] "Travel, meals, and entertainment" |
| [1377] | Treas. Reg. 1.1377-1(a)(2)(ii) and (c) Example 1: https://www.law.cornell.edu/cfr/text/26/1.1377-1 |
| [IP] | Instructions for Form 1120-S (2025), PDF: https://www.irs.gov/pub/irs-pdf/i1120s.pdf (page numbers below refer to this file) |

## Rules the worksheets rely on, with what the source says

1. **Page 1 arithmetic** is printed on the form [F]: 1c = 1a - 1b; 3 = 1c - 2; 6 = 3 + 4 + 5; 21 = 7 through 20;
   22 = 6 - 21.
2. **Meals:** "Generally, the corporation can deduct only 50% of the amount otherwise allowable for meal expenses"
   [I, Travel, meals, and entertainment; 274]. The deductible half goes on line 20 (other deductions) [I, line 20].
   Nondeductible expenses go on Schedule K line 16c and K-1 box 16 code C [I, line 16c; IK1]. Schedule M-1 line 3b is
   "Travel and entertainment" [F page 5].
3. **Schedule K line 18.** Form wording [F page 4]: "Income (loss) reconciliation. Combine the total amounts on lines
   1 through 10. From the result, subtract the sum of the amounts on lines 11 through 12e and 16f." Line 16f is
   "Foreign taxes paid or accrued" [F page 3], and the instructions confirm it: "To the extent the corporation has an
   amount on Schedule K, line 16f (foreign taxes paid and accrued), subtract that amount" [IP page 49, Line 18].
4. **Schedule B question 11:** if total receipts and total assets at year end are both under $250,000, Schedules L
   and M-1 are not required [F page 2]. The Question 11 instructions [IP page 24] define it: "Total receipts is the
   sum of the following amounts": gross receipts or sales (page 1, line 1a); all other income (page 1, lines 4 and 5);
   income reported on Schedule K, lines **3a**, 4, 5a and 6; income or net gain reported on Schedule K, lines 7, 8a, 9
   and 10; income or net gain reported on Form 8825, lines 2, 21 and 22a. The same list is used for the Form 1125-E
   test [IP, line 7]. (An earlier draft of this README left out line 3a; S1-S3 have no line 3a income, so no number
   changes.)
5. **AAA (Schedule M-2 column (a))** [I, Schedule M-2]: "Increase the AAA by income (other than tax-exempt income)";
   decrease it by deductible losses and expenses and by "nondeductible expenses (other than expenses related to
   tax-exempt income)"; decrease it "(but not below zero)" by distributions; "The AAA may have a negative balance at
   year end." When reductions exceed increases (a net negative adjustment), distributions are applied before the net
   negative adjustment [I, M-2 example]. M-2 line 2 takes page 1 line 22 income and line 4 takes a page 1 line 22 loss
   [F page 5].
6. **Allocation to shareholders:** per share, per day; "A shareholder who disposes of stock in an S corporation is
   treated as the shareholder for the day of the disposition" [1377].
7. **Rounding to shareholders (largest remainder; approved by the owner 2026-11-13).** For each Schedule K amount:
   (a) compute each shareholder's exact share as a fraction (share-days / total share-days); (b) round the size of
   each share down to whole dollars, keeping the sign; (c) hand the leftover dollars, one each, to the shareholders
   with the largest fractional remainders; (d) **tie-break:** when remainders are exactly equal, the shareholder who
   comes first in the business's shareholder list (the order in which shareholders were added) gets the dollar
   first. The K-1s then add up exactly to Schedule K. The IRS requires whole-dollar rounding [I, Rounding Off to Whole
   Dollars] but does not prescribe how to make shares add up; this is ArcaTax's method.
8. **K-1 item G** [IP page 27, Item G]: with no change in ownership, item G is each shareholder's percentage of stock;
   with a change, "Each shareholder's percentage of ownership is weighted for the number of days in the tax year
   that stock was owned." The instructions' example uses whole percentages and states no rule for decimals.
   **ArcaTax convention (owner decision 2026-11-13, not an IRS rule):** show four decimals and label it "confirm
   with a preparer".
