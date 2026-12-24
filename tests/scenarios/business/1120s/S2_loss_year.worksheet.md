# S2: Loss year

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md).

## Inputs

- Tax year 2026, calendar year, cash method. 100 shares: "partner A" 60 shares and "partner B" 40 shares, both all
  year. Partner A is an officer and works in the business.
- Gross receipts $90,000. Officer compensation (to partner A) $40,000. Salaries and wages $30,000. Rent $24,000.
  Taxes and licenses $5,355. Advertising $4,000. Other deductions: supplies $8,002.
- Bank interest income $500. No distributions.
- AAA at the start of the year $15,000. No E&P, OAA or PTI. Total assets at year end $40,000.

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a / 1c / 3 / 6 | 90,000 - 0 - 0 | 90,000 |
| 7 | entered (Form 1125-E not required: total receipts 90,500 < 500,000) | 40,000 |
| 8 | entered | 30,000 |
| 11 | entered | 24,000 |
| 12 | entered | 5,355 |
| 16 | advertising | 4,000 |
| 20 | supplies | 8,002 |
| 21 | 40,000 + 30,000 + 24,000 + 5,355 + 4,000 + 8,002 | 111,357 |
| 22 | 6 - 21 = 90,000 - 111,357 | **(21,357)** |
| 23c, 24z, 26, 27 | | 0 |

## Schedule B Q11

Total receipts = 90,000 + K4 500 = **90,500** < $250,000; total assets **40,000** < $250,000. **Yes**: Schedules L and
M-1 not required [rule 4]. (A loss on page 1 line 22 does not reduce total receipts; the definition adds income and
gains only.)

## Schedule K

| Line | Computation | Amount |
|---|---|---|
| 1 | page 1 line 22 | (21,357) |
| 4 | entered | 500 |
| 17a | interest | 500 |
| 17d | 199A: QBI (21,357); W-2 wages 40,000 + 30,000 = 70,000; UBIA 0 | statement |
| 18 | (-21,357 + 500) - 0 - 0 | (20,857) |

## Allocation to K-1s (60% / 40% every day) [rules 6 and 7]

| Item | Total | A exact (x 0.6) | B exact (x 0.4) | Rounded A | Rounded B | Sum |
|---|---|---|---|---|---|---|
| Box 1 ordinary loss | (21,357) | (12,814.2) | (8,542.8) | (12,814) | **(8,543)** | (21,357) |
| Box 4 interest | 500 | 300 | 200 | 300 | 200 | 500 |
| Box 17 code A | 500 | 300 | 200 | 300 | 200 | 500 |
| Box 17 code V QBI | (21,357) | (12,814.2) | (8,542.8) | (12,814) | **(8,543)** | (21,357) |
| Box 17 code V W-2 wages | 70,000 | 42,000 | 28,000 | 42,000 | 28,000 | 70,000 |

Rounding a loss: the method works on the size of the amount and keeps the sign. 12,814 + 8,542 = 21,356 leaves 1
dollar; remainders A 0.2 and B 0.8, so B gets it (8,543).

Items: D 100 / 100 for both. G: A **60%**, B **40%**. H: A 60 / 60, B 40 / 40. Box 16 code D: 0 for both.

## Schedule M-2, column (a) AAA [rule 5]

| Line | Computation | Amount |
|---|---|---|
| 1 | entered | 15,000 |
| 2 | no ordinary income | 0 |
| 3 | interest | 500 |
| 4 | loss from page 1 line 22 | (21,357) |
| 5 | none | 0 |
| 6 | 15,000 + 0 + 500 - 21,357 | **(5,857)** |
| 7 | no distributions | 0 |
| 8 | 6 - 7 | **(5,857)** |

The AAA ends negative. That is allowed: "The AAA may have a negative balance at year end" [I, Schedule M-2]. The
not-below-zero limit applies only to distributions, and there are none. Because there are no distributions, the
net-negative-adjustment ordering does not change anything here.

## Personal-side expectation for M1-e (recorded, not part of the 1120-S figures)

If partner A imports this K-1 with a start-of-year stock basis of $5,000, the personal engine should allow a loss of
**$5,300** (basis 5,000 + interest 300; no distributions) and suspend **$7,514** (12,814 - 5,300), with the Form 7203
warning. Partner A's QBI for that year follows the allowed loss: **(5,300)**, with the suspended 7,514 kept out of QBI until it is allowed (owner decision 2026-11-13; cite Treas. Reg. 1.199A-3(b)(1)(iv) before coding). This follows the basis ordering in Treas. Reg. 1.1367-1(f) (increases, then distributions, then
nondeductible expenses, then losses) as the current personal engine implements it. *To be re-verified when M1-e is
built.*

## Checks

- K-1 sums: 12,814 + 8,543 = 21,357; 300 + 200 = 500; 42,000 + 28,000 = 70,000.
- K line 1 equals page 1 line 22 (-21,357). K line 18 = -21,357 + 500 = -20,857.
- M-2 line 2 is 0 and line 4 carries the loss (never both).
- Reasonable-compensation reminder appears for partner A (officer who works in the business); no number changes.
