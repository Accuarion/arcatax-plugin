# S1: Simple profitable year

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md).

## Inputs (as the user would enter them)

- Tax year 2026, calendar year, cash method. One shareholder, "me", 100 of 100 shares from Jan 1 to Dec 31.
  "me" is an officer and works in the business. Landscaping service (not a specified service trade or business).
- Gross receipts $200,000; no returns and allowances; no cost of goods sold.
- Officer compensation (W-2 wages to "me") $60,000; other salaries and wages $20,000.
- Rent $18,000; taxes and licenses $5,500.
- Other deductions: supplies $5,000; business meals $3,000 (entered in full).
- Bank interest income $800.
- Cash distributions to "me" $50,000.
- AAA at the start of the year $20,000 (from the 2025 return). No accumulated E&P, no OAA, no PTI.
- Total assets at year end $60,000.

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a | entered | 200,000 |
| 1b | entered | 0 |
| 1c | 1a - 1b = 200,000 - 0 | 200,000 |
| 2 | no cost of goods sold (no Form 1125-A) | 0 |
| 3 | 1c - 2 = 200,000 - 0 | 200,000 |
| 4 | none | 0 |
| 5 | none | 0 |
| 6 | 3 + 4 + 5 = 200,000 + 0 + 0 | 200,000 |
| 7 | entered (Form 1125-E not required: total receipts 200,800 < 500,000 [I, line 7]) | 60,000 |
| 8 | entered | 20,000 |
| 9, 10 | none | 0 |
| 11 | entered | 18,000 |
| 12 | entered | 5,500 |
| 13-19 | none | 0 |
| 20 | supplies 5,000 + deductible meals (3,000 x 50% = 1,500) [rule 2] | 6,500 |
| 21 | 60,000 + 20,000 + 18,000 + 5,500 + 6,500 | 110,000 |
| 22 | 6 - 21 = 200,000 - 110,000 | 90,000 |
| 23a, 23b, 23c | no entity-level tax in scope | 0 |
| 24a-24z | no payments | 0 |
| 25 | none | 0 |
| 26 | 23c + 25 - 24z = 0 | 0 |
| 27 | | 0 |

## Schedule B

- Q1: cash. Q3, Q4a, Q4b, Q5a, Q5b, Q6, Q9, Q10, Q12, Q13, Q15, Q16: No. Q7: unchecked. Q8: $0.
- **Q11:** total receipts = 1a 200,000 + line 4 0 + line 5 0 + K4 800 + K5a 0 + K6 0 + K7, 8a, 9, 10 gains 0 + Form
  8825 0 = **200,800**, which is under $250,000; total assets **60,000**, under $250,000. **Yes**, so Schedules L
  and M-1 are not required [rule 4].
- Q14a/14b: answered by the user (not part of the arithmetic).

## Schedule K

| Line | Computation | Amount |
|---|---|---|
| 1 | page 1 line 22 | 90,000 |
| 4 | entered interest | 800 |
| 16c | nondeductible half of meals: 3,000 - 1,500 [rule 2] | 1,500 |
| 16d | entered distributions | 50,000 |
| 17a | investment income: interest 800 | 800 |
| 17d | section 199A statement: QBI 90,000 (line 1); W-2 wages 60,000 + 20,000 = 80,000; UBIA 0; not an SSTB | see statement |
| 18 | (1 through 10) - (11 through 12e) - 16f = (90,000 + 800) - 0 - 0 | 90,800 |

All other Schedule K lines are 0.

## Schedule K-1 for "me"

One shareholder holding 100% every day, so every box equals Schedule K [rule 6].

- Item D: shares 100 at the beginning and end of the year. Item G: **100%**. Item H: 100 at the beginning and
  end. Item I: loans from shareholder 0.
- Box 1: **90,000**. Box 4: **800**. Box 16 code C: **1,500**. Box 16 code D: **50,000**. Box 17 code A: **800**.
  Box 17 code V statement: QBI **90,000**, W-2 wages **80,000**, UBIA **0**, not an SSTB [IK1].

## Schedule M-2, column (a) AAA [rule 5]

| Line | Computation | Amount |
|---|---|---|
| 1 | balance at the beginning of the year, entered | 20,000 |
| 2 | ordinary income from page 1 line 22 | 90,000 |
| 3 | other additions: taxable interest (K line 4) | 800 |
| 4 | loss from page 1 line 22 | 0 |
| 5 | other reductions: nondeductible meals (K line 16c) | (1,500) |
| 6 | 1 + 2 + 3 - 4 - 5 = 20,000 + 90,000 + 800 - 0 - 1,500 | 109,300 |
| 7 | distributions 50,000; limit: not below zero, and 109,300 - 50,000 = 59,300 >= 0, so all 50,000 | 50,000 |
| 8 | 6 - 7 = 109,300 - 50,000 | 59,300 |

Columns (b), (c) and (d): 0 on every line.

## Checks (invariants)

- K-1 boxes equal Schedule K (one shareholder at 100%).
- K line 1 (90,000) equals page 1 line 22 (90,000).
- K line 18 (90,800) = 90,000 + 800.
- M-2 line 8 (59,300) = line 6 (109,300) - line 7 (50,000); AAA did not go below zero from distributions.
- Reasonable-compensation reminder appears for "me" (officer who works in the business). It is a note only and
  changes no number.
