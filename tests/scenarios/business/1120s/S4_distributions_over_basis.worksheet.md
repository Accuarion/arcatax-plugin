# S4: Distributions over AAA and over basis

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md).

## Inputs

- Tax year 2026, calendar year, cash method. One shareholder, "me", 100 of 100 shares all year; officer, works in
  the business.
- Gross receipts $100,000. Officer compensation $30,000. Rent $12,000. Taxes and licenses $2,500. Other deductions:
  supplies $5,500.
- Cash distributions to "me" $90,000 during the year.
- AAA at the start of the year $10,000. No E&P, PTEP or OAA. Total assets at year end $20,000.
- Personal side (for the M1-e round trip only): "me" has stock basis of $15,000 at the start of 2026 and has held the
  stock for more than one year.

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a / 1c / 3 / 6 | 100,000 - 0 - 0 | 100,000 |
| 7 | entered (Form 1125-E not required: total receipts 100,000 < 500,000) | 30,000 |
| 11 | entered | 12,000 |
| 12 | entered | 2,500 |
| 20 | supplies | 5,500 |
| 21 | 30,000 + 12,000 + 2,500 + 5,500 | 50,000 |
| 22 | 100,000 - 50,000 | 50,000 |
| 23c, 24z, 26, 27 | | 0 |

## Schedule B Q11

Total receipts = 100,000 (no other income items) < $250,000; total assets 20,000 < $250,000. **Yes**: Schedules L and
M-1 not required [rule 4].

## Schedule K and K-1 (one shareholder, 100%)

| Line / box | Amount |
|---|---|
| K 1 / box 1 | 50,000 |
| K 16d / box 16 code D | **90,000** (all distributions are reported, whatever their tax effect) |
| K 17d / box 17 code V | QBI 50,000; W-2 wages 30,000; UBIA 0 |
| K 18 | 50,000 |

Items D, H: 100 / 100. G: 100%.

## Schedule M-2, column (a) AAA

The corporation has no AE&P, PTEP or OAA, so distributions reduce AAA (not below zero) and the rest is not entered on
Schedule M-2. Source: [IP page 51, Distributions, General rule 1 and 4-5] and the instructions' example: "The remaining
$60,000 of distributions aren't entered on Schedule M-2."

| Line | Computation | Amount |
|---|---|---|
| 1 | entered | 10,000 |
| 2 | page 1 line 22 | 50,000 |
| 3, 4, 5 | | 0 |
| 6 | 10,000 + 50,000 | 60,000 |
| 7 | distributions 90,000, limited so AAA does not go below zero: min(90,000, 60,000) | **60,000** |
| 8 | 60,000 - 60,000 | **0** |

The other **30,000** of distributions (90,000 - 60,000) appears on K line 16d and K-1 box 16 code D but nowhere on
Schedule M-2.

## Personal-side expectation for M1-e (recorded, not part of the 1120-S figures)

Shareholder basis is separate from AAA. With start-of-year stock basis 15,000: basis increases by box 1 income 50,000
to 65,000; distributions of 90,000 reduce it to zero, and the **25,000** excess (90,000 - 65,000) is treated as gain
from the sale of stock (IRC 1368(b)(2)), long-term because the stock was held more than one year. The current personal
engine does this today ("distributions exceed basis ... treated as long-term capital gain") and flags Form 7203.
Box 1 income of 50,000 is fully taxable; no loss is limited. *To be re-verified when M1-e is built.*

## Checks

- K line 16d (90,000) = K-1 box 16 code D (90,000).
- M-2 line 8 = 6 - 7 = 0, and AAA never goes below zero from distributions.
- AAA (60,000 before distributions) and stock basis (65,000 before distributions) differ; the worksheet does not mix
  them.
