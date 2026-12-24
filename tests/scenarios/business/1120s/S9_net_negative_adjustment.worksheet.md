# S9: Distributions in a year with a net negative adjustment

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md).

## Why this scenario exists

It is the only scenario where the AAA decreases for the year exceed the increases (a **net negative adjustment**)
*and* there are distributions, so the order of steps changes the answer.

## Rule, as the 2025 instructions state it [IP pages 50-51, Schedule M-2, Column (a)]

1. Increase the AAA by income (other than tax-exempt income).
2. Decrease it by deductible losses and expenses and nondeductible expenses (other than those related to tax-exempt
   income). "If the total decreases under (2) exceed the total increases under (1) above, the excess is a 'net
   negative adjustment.' If the corporation has a net negative adjustment, don't take it into account under (2).
   Instead, take it into account only under (4) below."
3. "Decrease AAA (but not below zero) by property distributions". Distributions: "Reduce the AAA determined without
   regard to any net negative adjustment for the tax year (but not below zero)."
4. "Decrease AAA by any net negative adjustment."

Also IRC 1368(e)(1)(C). The instructions' own example (PDF page 51) follows this order: AAA "figured without regard to
distributions and the net negative adjustment of $6,000 is zero, and distributions can't reduce the AAA below zero."

In practice: when decreases exceed increases, the AAA available for distributions is the **beginning balance** (the
year's increases and decreases net to the net negative adjustment, which waits until after distributions).

## Inputs

- Tax year 2026, calendar year, cash method. One shareholder, "me", 100 of 100 shares all year; officer, works in
  the business.
- Gross receipts $30,000. Officer compensation $25,000. Rent $12,000. Other deductions: supplies $2,000; business
  meals $2,000 (entered in full).
- Bank interest income $2,000. Cash distributions to "me" $25,000.
- AAA at the start of the year $20,000. No E&P, PTEP or OAA. Total assets at year end $50,000.

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a / 1c / 3 / 6 | 30,000 | 30,000 |
| 7 | | 25,000 |
| 11 | | 12,000 |
| 20 | supplies 2,000 + meals 2,000 x 50% = 1,000 | 3,000 |
| 21 | 25,000 + 12,000 + 3,000 | 40,000 |
| 22 | 30,000 - 40,000 | **(10,000)** |

## Schedule B Q11

Total receipts = 30,000 + K4 2,000 = 32,000 < $250,000; total assets 50,000 < $250,000. **Yes**.

## Schedule K / K-1 (one shareholder)

| Line / box | Amount |
|---|---|
| 1 | (10,000) |
| 4 | 2,000 |
| 16c / box 16 code C | 1,000 (nondeductible half of meals) |
| 16d / box 16 code D | 25,000 |
| 17a / box 17 code A | 2,000 |
| 17d / box 17 code V | QBI (10,000); W-2 wages 25,000; UBIA 0 |
| 18 | (10,000) + 2,000 = **(8,000)** |

## AAA step by step

| Step | Computation | AAA |
|---|---|---|
| Beginning | | 20,000 |
| Increases (1) | interest 2,000 | |
| Decreases (2) | page 1 loss 10,000 + nondeductible meals 1,000 = 11,000 | |
| Net negative adjustment? | decreases 11,000 > increases 2,000, so yes: 11,000 - 2,000 = **9,000** | |
| AAA for distributions | beginning 20,000 (increases and decreases are set aside as the 9,000 net negative adjustment) | 20,000 |
| Distributions (3) | 25,000, limited to 20,000 (not below zero) | 0 |
| Net negative adjustment (4) | 0 - 9,000 | **(9,000)** |

The other 5,000 of distributions (25,000 - 20,000) is not entered on Schedule M-2.

## Schedule M-2, column (a), as printed

| Line | Computation | Amount |
|---|---|---|
| 1 | | 20,000 |
| 2 | | 0 |
| 3 | interest | 2,000 |
| 4 | page 1 line 22 loss | (10,000) |
| 5 | nondeductible meals | (1,000) |
| 6 | 20,000 + 2,000 - 10,000 - 1,000 | 11,000 |
| 7 | distributions, limited as above | **20,000** |
| 8 | 6 - 7 = 11,000 - 20,000 | **(9,000)** (matches the step-by-step result) |

**What the wrong order would give** (applying the loss before distributions): AAA 11,000 before distributions, line 7
limited to **11,000**, line 8 **0**. The invariant test must reject that.

## Checks

- Line 8 (-9,000) = line 6 (11,000) - line 7 (20,000) and equals the step-by-step result.
- Line 7 = min(distributions 25,000, max(AAA without the net negative adjustment 20,000, 0)).
- AAA may end negative; distributions alone never push it below zero.
- The reasonable-compensation warning does **not** fire: officer compensation is 25,000.
