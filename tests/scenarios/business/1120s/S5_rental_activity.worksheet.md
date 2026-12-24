# S5: Rental activity, with Schedules L and M-1

**Status: APPROVED 2026-11-13. Expected values frozen.** Sources and rules: see [README](README.md), plus:

| Tag | Source |
|---|---|
| [8825] | Form 8825 (Rev. December 2025): https://www.irs.gov/pub/irs-pdf/f8825.pdf |

## Inputs

- Tax year 2026, calendar year, cash method. Two shareholders, "partner A" and "partner B", 50 shares each of 100,
  all year. Neither works in the business.
- Operating business (lawn care): gross receipts $40,000; salaries and wages $10,000; taxes and licenses $1,000;
  supplies $4,000.
- One rental property, nickname **"the duplex"** (type code 2, multi-family residence [8825 page 2]); 365 fair rental
  days, 0 personal-use days. The property's street address is typed by the user on Form 8825 line 1(a); ArcaTax never
  stores it.
  - Gross rents $36,000; no other rental income.
  - Cleaning and maintenance $1,000; insurance $1,800; mortgage interest $9,000; real estate taxes $4,200; repairs
    $2,000; **tax** depreciation $7,000 (the user's figure from their Form 4562).
  - The rental is **not** a section 199A trade or business (user's answer).
- **Books** (for Schedules L and M-1): book depreciation is $5,000 (tax depreciation 7,000); every other item is the
  same on the books as on the return. Mortgage principal paid $6,000. Cash distributions $20,000 ($10,000 each).
- Balance sheet at the start of the year (books): cash 20,000; building 300,000 less accumulated depreciation 40,000;
  land 60,000; mortgage 200,000; capital stock 1,000; additional paid-in capital 99,000; retained earnings 40,000.
- **Mortgage split (asked by the interview for Schedule L, owner request 2026-11-13):** of the mortgage balance,
  $6,000 is due within one year at both the start and the end of the year (the loan amortizes $6,000 a year).
- AAA at the start of the year $30,000. No E&P, PTEP or OAA.

## Form 8825, property A ("the duplex")

| Line | Computation | Amount |
|---|---|---|
| 2a | gross rents | 36,000 |
| 2b | | 0 |
| 2c | 2a + 2b | 36,000 |
| 5 | cleaning and maintenance | 1,000 |
| 7 | insurance | 1,800 |
| 8 | interest | 9,000 |
| 10 | real estate taxes | 4,200 |
| 11 | repairs | 2,000 |
| 14 | depreciation (tax) | 7,000 |
| 18 | 1,000 + 1,800 + 9,000 + 4,200 + 2,000 + 7,000 | 25,000 |
| 19 | 2c - 18 = 36,000 - 25,000 | 11,000 |
| 20a | total income from line 2c | 36,000 |
| 20b | total expenses from line 18 | (25,000) |
| 21, 22a | none | 0 |
| 23 | 20a - 20b + 21 + 22a = 36,000 - 25,000 | **11,000** to Schedule K line 2 |

The rental stays off page 1 [I: "Report rental real estate activity income (loss) on Form 8825 and on Schedule K,
line 2"].

## Page 1 (operating business only)

| Line | Computation | Amount |
|---|---|---|
| 1a / 1c / 3 / 6 | 40,000 | 40,000 |
| 8 | | 10,000 |
| 12 | | 1,000 |
| 20 | supplies | 4,000 |
| 21 | 10,000 + 1,000 + 4,000 | 15,000 |
| 22 | 40,000 - 15,000 | 25,000 |

## Schedule L (books)

Year-end figures: cash = 20,000 + book net income 38,000 (below) + book depreciation 5,000 (not a cash cost) -
distributions 20,000 - mortgage principal 6,000 = **37,000**. Accumulated depreciation = 40,000 + 5,000 = 45,000.
Mortgage = 200,000 - 6,000 = 194,000, split into the portion due within one year (line 17) and the rest (line 20):
beginning 6,000 + 194,000 = 200,000; end 6,000 + 188,000 = 194,000. Retained earnings = 40,000 + 38,000 - 20,000 =
58,000.

| Line | Beginning (b) | End (d) |
|---|---|---|
| 1 Cash | 20,000 | 37,000 |
| 10a Buildings | 300,000 | 300,000 |
| 10b Less accumulated depreciation | (40,000) | (45,000) |
| 10 net (column b/d) | 260,000 | 255,000 |
| 12 Land | 60,000 | 60,000 |
| **15 Total assets** | **340,000** | **352,000** |
| 17 Mortgages, notes, bonds payable in less than 1 year | 6,000 | 6,000 |
| 20 Mortgages, notes, bonds payable in 1 year or more | 194,000 | 188,000 |
| 22 Capital stock | 1,000 | 1,000 |
| 23 Additional paid-in capital | 99,000 | 99,000 |
| 24 Retained earnings | 40,000 | 58,000 |
| **27 Total liabilities and shareholders' equity** | **340,000** | **352,000** |

Page 1 item F (total assets) = **352,000**.

## Schedule B Q11

Total receipts = 1a 40,000 + Form 8825 rental income 36,000 = **76,000** (under $250,000), but total assets are
**352,000** (not under $250,000). **No**: Schedules L and M-1 **are required** [rule 4].

*Open item: the 2025 instructions' list cites "Form 8825, lines 2, 21, and 22a", but the December 2025 revision of
Form 8825 splits line 2 into 2a-2c and totals it on 20a. This worksheet counts gross rental income (2c / 20a). It
does not change the Q11 answer here, which turns on total assets.*

## Schedule M-1

Book net income = operating 25,000 + rental on the books (36,000 - (1,000 + 1,800 + 9,000 + 4,200 + 2,000 + 5,000
book depreciation) = 36,000 - 23,000 = 13,000) = **38,000**.

| Line | Computation | Amount |
|---|---|---|
| 1 | net income per books | 38,000 |
| 2, 3a, 3b | | 0 |
| 4 | 1 + 2 + 3 | 38,000 |
| 5a | tax-exempt interest | 0 |
| 6a | depreciation on the return not charged on the books: 7,000 - 5,000 | 2,000 |
| 7 | 5 + 6 | 2,000 |
| 8 | 4 - 7 = 38,000 - 2,000 | **36,000** |

## Schedule K

| Line | Computation | Amount |
|---|---|---|
| 1 | page 1 line 22 | 25,000 |
| 2 | Form 8825 line 23 | 11,000 |
| 16d | 10,000 + 10,000 | 20,000 |
| 17d | 199A: QBI 25,000 (operating business only; the rental is not a 199A trade or business); W-2 wages 10,000; UBIA 0 | statement |
| 18 | 25,000 + 11,000 | **36,000** (= M-1 line 8) |

## K-1s (50% / 50% all year)

| Box | Total | Partner A | Partner B |
|---|---|---|---|
| 1 | 25,000 | 12,500 | 12,500 |
| 2 | 11,000 | 5,500 | 5,500 |
| 16 code D | 20,000 | 10,000 | 10,000 (actual amounts received) |
| 17 code V QBI / W-2 wages | 25,000 / 10,000 | 12,500 / 5,000 | 12,500 / 5,000 |

Items D, H: 100 / 100 and 50 / 50. G: 50% each.

## Schedule M-2, column (a) AAA

| Line | Computation | Amount |
|---|---|---|
| 1 | entered | 30,000 |
| 2 | page 1 line 22 | 25,000 |
| 3 | other additions: net rental income (K line 2) | 11,000 |
| 4, 5 | | 0 |
| 6 | 30,000 + 25,000 + 11,000 | 66,000 |
| 7 | distributions (66,000 - 20,000 >= 0) | 20,000 |
| 8 | 66,000 - 20,000 | 46,000 |

AAA uses tax amounts (K line 2 = 11,000), not book income; that is why it differs from retained earnings.

## Checks

- Form 8825 line 23 (11,000) = K line 2. Rental is not on page 1.
- Schedule L balances at both dates (340,000 and 352,000); end retained earnings ties to beginning + book income -
  distributions.
- M-1 line 8 (36,000) = K line 18 (36,000).
- K-1s sum to Schedule K.
- Personal side (M1-e): box 2 is passive for both partners (neither is a real estate professional).
