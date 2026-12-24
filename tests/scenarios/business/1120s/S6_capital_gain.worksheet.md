# S6: Capital gains and dividends from investments

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md), plus:

| Tag | Source |
|---|---|
| [SD] | Schedule D (Form 1120-S) (2025): https://www.irs.gov/pub/irs-pdf/f1120ssd.pdf |
| [ISD] | Instructions for Schedule D (Form 1120-S) (2025): https://www.irs.gov/pub/irs-pdf/i1120ssd.pdf |

## Inputs

- Tax year 2026, calendar year, cash method. One shareholder, "me", 100% all year; officer, works in the business.
- Operating business: gross receipts $60,000; officer compensation $20,000; rent $6,000; supplies $4,000.
- Investments held by the corporation (brokerage Form 1099-B, basis reported to the IRS, no adjustments):
  - Stock X, held 6 months: proceeds 15,000, cost 12,000.
  - Stock Y, held 3 years: proceeds 40,000, cost 25,000.
  - Stock Z, held 2 years: proceeds 8,000, cost 14,000.
- Dividends (Form 1099-DIV): ordinary 2,000, of which qualified 1,500. No capital gain distributions.
- No built-in gains (never a C corporation). AAA at the start of the year $5,000. No distributions.
  Total assets at year end $150,000.

## Schedule D (Form 1120-S)

Because basis was reported to the IRS and there are no adjustments, totals go directly on lines 1a and 8a without
Form 8949 [SD line 1a and 8a wording; ISD]. (A Form 8949 path is not exercised by this scenario.)

| Line | (d) Proceeds | (e) Cost | (h) Gain or (loss) |
|---|---|---|---|
| 1a short-term | 15,000 | 12,000 | 15,000 - 12,000 = **3,000** |
| 7 net short-term | | | **3,000** to Schedule K line 7 |
| 8a long-term (Y and Z) | 40,000 + 8,000 = 48,000 | 25,000 + 14,000 = 39,000 | 48,000 - 39,000 = **9,000** (Y +15,000, Z -6,000) |
| 13 capital gain distributions | | | 0 |
| 15 net long-term | | | **9,000** to Schedule K line 8a |
| Part III (lines 16-23) built-in gains | | | 0 (not applicable; screened) |

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a / 1c / 3 / 6 | 60,000 | 60,000 |
| 7 | | 20,000 |
| 11 | | 6,000 |
| 20 | supplies | 4,000 |
| 21 | 20,000 + 6,000 + 4,000 | 30,000 |
| 22 | 60,000 - 30,000 | 30,000 |
| 23b | tax from Schedule D line 23 | 0 |

Capital gains and dividends are portfolio items and stay off page 1 [I, line 1: "Line 1 shouldn't include ... portfolio
income (loss)"].

## Schedule B Q11

Total receipts = 1a 60,000 + K5a 2,000 + K7 3,000 + K8a 9,000 = **74,000** < $250,000; total assets 150,000 < $250,000.
**Yes**: Schedules L and M-1 not required [rule 4].

## Schedule K and K-1 (one shareholder, 100%)

| Line / box | Computation | Amount |
|---|---|---|
| 1 | page 1 line 22 | 30,000 |
| 5a | ordinary dividends | 2,000 |
| 5b | qualified dividends | 1,500 |
| 7 | Schedule D line 7 | 3,000 |
| 8a | Schedule D line 15 | 9,000 |
| 17a / box 17 code A | investment income on K lines 4, 5a, 6 and 10 only; "Don't include other portfolio gains or losses" [IP, Lines 17a and 17b] | 2,000 |
| 17d / box 17 code V | QBI 30,000 (operating business only; dividends and capital gains are not QBI); W-2 wages 20,000; UBIA 0 | statement |
| 18 | 30,000 + 2,000 + 3,000 + 9,000 (5b is part of 5a, not added again) | **44,000** |

Items D, H: 100 / 100. G: 100%.

## Schedule M-2, column (a) AAA

| Line | Computation | Amount |
|---|---|---|
| 1 | entered | 5,000 |
| 2 | page 1 line 22 | 30,000 |
| 3 | other additions: dividends 2,000 + short-term gain 3,000 + long-term gain 9,000 | 14,000 |
| 4, 5 | | 0 |
| 6 | 5,000 + 30,000 + 14,000 | 49,000 |
| 7 | no distributions | 0 |
| 8 | | 49,000 |

## Checks

- Schedule D line 7 = K line 7; line 15 = K line 8a; Part III and page 1 line 23b are 0.
- K line 18 counts 5a once (5b is a subset of 5a).
- Personal side (M1-e): boxes 5a, 5b, 7 and 8a are all fields the personal engine takes today.
