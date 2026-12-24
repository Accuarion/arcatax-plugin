# S11: Form 1125-A, purchases only

**Status: APPROVED 2026-11-13. Expected values frozen.** Synthetic data only.

## Sources

| Tag | Source |
|---|---|
| [A] | Form 1125-A, Cost of Goods Sold (**Rev. November 2024**, the current revision; it is a continuous-use form, not a "2025" form), with its instructions on pages 1-3: https://www.irs.gov/pub/irs-pdf/f1125a.pdf |
| [IP] | Instructions for Form 1120-S (2025), PDF: https://www.irs.gov/pub/irs-pdf/i1120s.pdf |
| [471] | Treas. Reg. 1.471-4 (lower of cost or market): https://www.law.cornell.edu/cfr/text/26/1.471-4 |
| [263A] | IRC 263A(i) (small business exemption): https://www.law.cornell.edu/uscode/text/26/263A |

Rules used (quoted or closely paraphrased from the source):

1. **Form arithmetic** [A]: "6 Total. Add lines 1 through 5"; "8 Cost of goods sold. Subtract line 7 from line 6.
   Enter here and on Form 1120, page 1, line 2, or the appropriate line of your tax return." Instructions, Line 8:
   "Filers of Form 1120, 1120-C, 1120S, and 1065, enter cost of goods sold on page 1, line 2." Also [IP] Line 2:
   "Enter on line 2 the amount from Form 1125-A, line 8."
2. **Line 2 purchases** [A]: "Reduce purchases by items withdrawn for personal use."
3. **Line 5 other costs** [A]: "Enter on line 5 any costs paid or incurred during the tax year not entered on lines 2
   through 4. Attach a statement listing details of the costs."
4. **No double counting of wages** [IP PDF p. 17]: "Don't include salaries and wages reported elsewhere on the return,
   such as amounts included in cost of goods sold". So production labor on 1125-A line 3 is **not** also on page 1
   line 8. *[UNV] whether this sentence sits under the line 7 or the line 8 heading; the two-column PDF text is
   ambiguous. The rule applies the same either way.*
5. **Valuation methods, line 9a** [A]: "Inventories can be valued at: Cost, Cost or market value (whichever is lower),
   or Any other method approved by the IRS". Lower of cost or market is applied **item by item**: "the market value
   of each article on hand at the inventory date shall be compared with the cost of the article, and the lower of
   such values shall be taken as the inventory value of the article" [471(c)].
6. **Section 263A, line 9e** [A]: "A small business taxpayer is not required to capitalize costs under section 263A.
   See section 263A(i)." [263A(i)(1)]: the section does not apply to a taxpayer "which meets the gross receipts test
   of section 448(c)". ArcaTax does not test 448(c); it asks the line 9e question and routes "Yes" or "not sure" to a
   professional.
7. **Accrual for inventory** [IP PDF p. 6]: "A corporation must use an accrual method for sales and purchases of
   inventory items unless it is a small business taxpayer".

8. **Section 199A W-2 wages** [1.199A-2]: W-2 wages are "the amounts described in section 6051(a)(3) and (8) paid
   by such person with respect to employment of employees" (Treas. Reg. 1.199A-2(b)(2)(i)), and "W-2 wages are
   properly allocable to QBI if the associated wage expense is taken into account in computing QBI" (1.199A-2(b)(4)).
   Production wages in cost of goods sold reduce ordinary business income, so ArcaTax counts them when the user says
   the workers were paid on Form W-2. Source: https://www.law.cornell.edu/cfr/text/26/1.199A-2 (read 2026-11-13).
   *[UNV] The application to wages capitalized into inventory is ArcaTax's reading of (b)(4); the regulation text
   does not mention cost of goods sold.*
9. **Closing inventory** is always the user's own count and valuation; ArcaTax never estimates it.

Common facts for S11-S13: tax year 2026, calendar year, **accrual** method, one shareholder "me" (100 shares all year,
officer, works in the business), no distributions, AAA at the start 0, no section 263A (line 9e No), no LIFO, no
change in method or quantities (line 9f No), no subnormal goods (line 9b unchecked), no goods withdrawn for personal
use.


## Worksheet

Inputs: inventory at the start of the year 20,000; purchases 80,000; inventory at the end of the year (at cost)
25,000; method: cost. Gross receipts 150,000; officer compensation 30,000; rent 12,000; taxes and licenses 3,000;
supplies 2,000. Total assets at year end 60,000.

| Form 1125-A line | Computation | Amount |
|---|---|---|
| 1 Inventory at beginning of year | entered | 20,000 |
| 2 Purchases | entered (no personal-use withdrawals) | 80,000 |
| 3 Cost of labor | | 0 |
| 4 Additional section 263A costs | line 9e No | 0 |
| 5 Other costs | | 0 |
| 6 Total | 20,000 + 80,000 + 0 + 0 + 0 | 100,000 |
| 7 Inventory at end of year | entered, at cost | 25,000 |
| **8 Cost of goods sold** | 100,000 - 25,000 | **75,000** |
| 9a | (i) Cost | checked |
| 9b, 9c, 9e, 9f | | unchecked / No / No |

| Form 1120-S page 1 | Computation | Amount |
|---|---|---|
| 1a / 1c | | 150,000 |
| 2 | Form 1125-A line 8 | 75,000 |
| 3 | 150,000 - 75,000 | 75,000 |
| 6 | | 75,000 |
| 7 / 11 / 12 / 20 | 30,000 / 12,000 / 3,000 / 2,000 | |
| 21 | 30,000 + 12,000 + 3,000 + 2,000 | 47,000 |
| 22 | 75,000 - 47,000 | **28,000** |

Schedule K line 1 = 28,000; 17d QBI 28,000, W-2 wages 30,000. Schedule B Q11: total receipts 150,000 (cost of goods
sold does not reduce it; the list adds gross receipts on line 1a) < 250,000 and assets 60,000 < 250,000: **Yes**.
