# S3: Mid-year ownership change

**Status: APPROVED 2026-11-13. Expected values frozen, including item G under ArcaTax's display convention (below).** Sources and rules: see [README](README.md).

## Inputs

- Tax year 2026 (365 days), calendar year, cash method. 100 shares outstanding all year (one class of stock).
- Shareholder "A" owns all 100 shares from Jan 1. On **Jul 1, 2026** A sells 40 shares to shareholder "B". No
  termination-of-interest election, no qualifying-disposition election. Neither A nor B works in the business.
- Gross receipts $120,000. Salaries and wages (employees, not officers) $60,000. Rent $18,000. Taxes and licenses
  $5,500. Bank interest income $365.
- Distributions: Jun 30, $10,000 to A ($100 per share on 100 shares). Dec 15, $6,000 to A and $4,000 to B ($100 per
  share on 60 and 40 shares).
- AAA at the start of the year $10,000. No E&P, OAA or PTI. Total assets at year end $90,000.

## Ownership periods and share-days [rule 6]

The seller is treated as the shareholder on the day of the sale, so Jul 1 belongs to A's 100-share period.

| Shareholder | Period | Days | Shares | Share-days |
|---|---|---|---|---|
| A | Jan 1 - Jul 1 | 31 + 28 + 31 + 30 + 31 + 30 + 1 (Jul 1) = **182** | 100 | 18,200 |
| A | Jul 2 - Dec 31 | 30 (Jul 2-31) + 31 + 30 + 31 + 30 + 31 = **183** | 60 | 10,980 |
| B | Jul 2 - Dec 31 | **183** | 40 | 7,320 |
| **Total** | | | | **36,500** |

Check: 100 shares x 365 days = 36,500. 182 + 183 = 365.

- A's share = (18,200 + 10,980) / 36,500 = 29,180 / 36,500 = **0.799452055 (79.9452%)**
- B's share = 7,320 / 36,500 = **0.200547945 (20.0548%)**

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a / 1c / 3 / 6 | 120,000 - 0 - 0 | 120,000 |
| 7 | no officer compensation | 0 |
| 8 | entered | 60,000 |
| 11 | entered | 18,000 |
| 12 | entered | 5,500 |
| 21 | 60,000 + 18,000 + 5,500 | 83,500 |
| 22 | 120,000 - 83,500 | 36,500 |
| 23c, 24z, 26, 27 | | 0 |

Item I (number of shareholders during any part of the year): **2**.

## Schedule B Q11

Total receipts = 120,000 + K4 365 = **120,365** < $250,000; total assets **90,000** < $250,000. **Yes**: Schedules L and
M-1 not required [rule 4].

## Schedule K

| Line | Computation | Amount |
|---|---|---|
| 1 | page 1 line 22 | 36,500 |
| 4 | entered | 365 |
| 16d | 10,000 + 6,000 + 4,000 | 20,000 |
| 17a | interest | 365 |
| 17d | 199A: QBI 36,500; W-2 wages 60,000; UBIA 0 | statement |
| 18 | 36,500 + 365 | 36,865 |

## Allocation to K-1s [rules 6 and 7]

| Item | Total | A exact (x 29,180/36,500) | B exact (x 7,320/36,500) | Rounded A | Rounded B | Sum |
|---|---|---|---|---|---|---|
| Box 1 ordinary income | 36,500 | 29,180.000 | 7,320.000 | 29,180 | 7,320 | 36,500 |
| Box 4 interest | 365 | 291.800 | 73.200 | **292** | 73 | 365 |
| Box 17 code A investment income | 365 | 291.800 | 73.200 | **292** | 73 | 365 |
| Box 17 code V QBI | 36,500 | 29,180.000 | 7,320.000 | 29,180 | 7,320 | 36,500 |
| Box 17 code V W-2 wages | 60,000 | 47,967.123 | 12,032.877 | 47,967 | **12,033** | 60,000 |
| Box 17 code V UBIA | 0 | 0 | 0 | 0 | 0 | 0 |

Rounding worked through: interest rounds down to 291 + 73 = 364, leaving 1 dollar; remainders are A 0.800 and B 0.200,
so A gets it (292). W-2 wages round down to 47,967 + 12,032 = 59,999, leaving 1 dollar; remainders A 0.123 and B
0.877, so B gets it (12,033).

**Distributions are not allocated by share-days.** Each shareholder reports what they actually received:
box 16 code D **A 16,000** (10,000 + 6,000), **B 4,000**. Sum 20,000 = K line 16d.

Other K-1 items:

| Item | A | B |
|---|---|---|
| D (total shares, beginning / end) | 100 / 100 | 100 / 100 |
| G (current year allocation percentage) | 79.9452% | 20.0548% |
| H (shareholder's shares, beginning / end) | 100 / 60 | 0 / 40 |

**Item G method (cited):** the 2025 instructions say that when ownership changes, "Each shareholder's percentage of
ownership is weighted for the number of days in the tax year that stock was owned" [IP page 27, Item G]. A:
100% x 182/365 + 60% x 183/365 = 79.9452...%; B: 40% x 183/365 = 20.0548...%. This matches the share-day fractions above.

**Decimals: ArcaTax's convention (owner decision 2026-11-13).** The instructions' example uses whole percentages
(25 + 20 = 45%) and states no rule for how many decimals to print. ArcaTax shows the day-weighted percentage to
**four decimals (A 79.9452%, B 20.0548%)**, labelled as ArcaTax's display convention with **"confirm with a
preparer"**. This is not an IRS rule. The dollar amounts in the boxes do not depend on this,
because they come from exact share-day fractions, not from the printed percentage.

## Schedule M-2, column (a) AAA [rule 5]

| Line | Computation | Amount |
|---|---|---|
| 1 | entered | 10,000 |
| 2 | page 1 line 22 | 36,500 |
| 3 | interest | 365 |
| 4, 5 | | 0 |
| 6 | 10,000 + 36,500 + 365 | 46,865 |
| 7 | distributions 20,000 (46,865 - 20,000 >= 0, no limit) | 20,000 |
| 8 | 46,865 - 20,000 | 26,865 |

## Checks

- Share-days total 36,500 = 100 x 365; A + B fractions = 1.
- Every K-1 box sums to Schedule K: 29,180 + 7,320 = 36,500; 292 + 73 = 365; 47,967 + 12,033 = 60,000;
  16,000 + 4,000 = 20,000.
- G percentages: 79.9452 + 20.0548 = 100.0000.
- Distributions were $100 per share outstanding on each date (consistent with one class of stock).
