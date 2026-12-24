# S10: Capital sales through Form 8949 (basis not reported, an adjustment, no 1099-B)

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md), plus:

| Tag | Source |
|---|---|
| [8949] | Form 8949 (2025): https://www.irs.gov/pub/irs-pdf/f8949.pdf |
| [I8949] | Instructions for Form 8949 (2025): https://www.irs.gov/pub/irs-pdf/i8949.pdf |
| [SD] | Schedule D (Form 1120-S) (2025): https://www.irs.gov/pub/irs-pdf/f1120ssd.pdf |

## Why this scenario exists

S6 uses Schedule D lines 1a and 8a, which skip Form 8949 when basis was reported and no adjustment is needed. This
scenario covers the cases that **must** go through Form 8949: basis not reported (Box B), an adjustment (code W wash
sale, Box D), and a sale with no Form 1099-B (Box F).

## Rules

- Form 8949 Part I (short-term) boxes A, B, C; Part II (long-term) boxes D, E, F; one form page per box [8949].
  Lines 1a/8a may be used only for 1099-B sales with basis reported "and for which no adjustments or codes are
  required" [8949 notes]. Totals from Box A, B, C go to Schedule D lines 1b, 2, 3; Box D, E, F to lines 8b, 9, 10
  [SD; 8949 line 2].
- Column (h) = (d) - (e), combined with (g) [8949 column headings].
- Code W: "enter the amount of the nondeductible loss as a positive number in column (g)" [I8949, code W].
- Holding period: more than 1 year is long-term [8949 Part II].

## Inputs

- Tax year 2026, calendar year, cash method. One shareholder, "me", 100% all year; officer, works in the business.
- Operating business: gross receipts $50,000; officer compensation $30,000; rent $6,000.
- Sales by the corporation (descriptions are plain labels; no account numbers):
  1. "100 sh. stock P": acquired 2026-02-01, sold 2026-09-01; proceeds 10,000; cost 7,000; Form 1099-B **without**
     basis reported -> short-term, **Box B**.
  2. "200 sh. stock Q": acquired 2023-05-10, sold 2026-06-15; proceeds 20,000; cost 26,000; Form 1099-B with basis
     reported, wash sale loss disallowed 2,000 -> long-term, **Box D** with code **W**, column (g) +2,000.
  3. "investment land": acquired 2019-03-01, sold 2026-10-01; proceeds 50,000; cost 30,000; no Form 1099-B ->
     long-term, **Box F**.
- No built-in gains. AAA at the start of the year $0. Cash distributions to "me" $10,000. Total assets at year end
  $200,000.

## Form 8949

| Part / box | Item | (d) Proceeds | (e) Cost | (f) Code | (g) Adjustment | (h) Gain or (loss) |
|---|---|---|---|---|---|---|
| I, Box B | stock P | 10,000 | 7,000 | | 0 | 10,000 - 7,000 = **3,000** |
| II, Box D | stock Q | 20,000 | 26,000 | W | 2,000 | 20,000 - 26,000 + 2,000 = **(4,000)** |
| II, Box F | investment land | 50,000 | 30,000 | | 0 | 50,000 - 30,000 = **20,000** |

## Schedule D (Form 1120-S)

| Line | (d) | (e) | (g) | (h) |
|---|---|---|---|---|
| 1a | 0 | 0 | | 0 |
| 1b (Box A) | 0 | 0 | 0 | 0 |
| 2 (Box B) | 10,000 | 7,000 | 0 | 3,000 |
| 3 (Box C) | 0 | 0 | 0 | 0 |
| **7** net short-term | | | | **3,000** -> K line 7 |
| 8a | 0 | 0 | | 0 |
| 8b (Box D) | 20,000 | 26,000 | 2,000 | (4,000) |
| 9 (Box E) | 0 | 0 | 0 | 0 |
| 10 (Box F) | 50,000 | 30,000 | 0 | 20,000 |
| **15** net long-term | | | | (4,000) + 20,000 = **16,000** -> K line 8a |
| Part III | | | | 0 (no built-in gains) |

## Page 1

| Line | Computation | Amount |
|---|---|---|
| 1a / 6 | | 50,000 |
| 7 | | 30,000 |
| 11 | | 6,000 |
| 21 | 30,000 + 6,000 | 36,000 |
| 22 | 50,000 - 36,000 | 14,000 |

## Schedule B Q11

Total receipts = 50,000 + net gain on K7 3,000 + K8a 16,000 = **69,000** < $250,000; total assets 200,000 < $250,000.
**Yes**.

## Schedule K / K-1 (one shareholder)

| Line / box | Amount |
|---|---|
| 1 | 14,000 |
| 7 | 3,000 |
| 8a | 16,000 |
| 16d / box 16 code D | 10,000 |
| 17a | 0 (gains are not investment income on line 17a) |
| 17d | QBI 14,000; W-2 wages 30,000; UBIA 0 |
| 18 | 14,000 + 3,000 + 16,000 = **33,000** |

## Schedule M-2, column (a)

| Line | Computation | Amount |
|---|---|---|
| 1 | | 0 |
| 2 | | 14,000 |
| 3 | net gains 3,000 + 16,000 | 19,000 |
| 6 | | 33,000 |
| 7 | distributions (33,000 - 10,000 >= 0) | 10,000 |
| 8 | | 23,000 |

## Checks

- Each 8949 row: (h) = (d) - (e) + (g). Box totals match Schedule D lines 2, 8b, 10.
- Schedule D line 7 = K7; line 15 = K8a.
- A sale with an adjustment code is never put on line 1a or 8a; a sale held 1 year or less is never long-term.
