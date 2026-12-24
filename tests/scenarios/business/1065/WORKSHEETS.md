# Form 1065 worksheets P1-P6

Status: **APPROVED by the owner, 2026-12-19.** Worked by hand, not by ArcaTax. These are the calculator's expected answers.
All people, businesses and amounts are made up. Calendar year 2026. Whole dollars.

Lines follow the final **2026** Form 1065 and Schedule K-1. Rules come from the **2025** instructions (i1065), the latest the IRS has published.

## Decisions (approved 2026-12-19)

| # | Question | What these worksheets assume |
|---|---|---|
| 1 | A partner joins or leaves mid-year. Closing the books is the default; proration needs a dated written agreement of the partners, kept with the records by the return's due date (Reg. 1.706-4(a)(3)(iii), (f)). | Support proration by day only, after the user says that agreement exists. Otherwise refuse (P4, P6). |
| 2 | Who owes self-employment tax in an LLC? The exclusion is for a "limited partner, as such" (IRC 1402(a)(13)), which the statute does not define. | The user says how each partner is classified. A member marked limited who works in the business is refused and sent to a professional (P3, P6). |
| 3 | How profit is shared. | One percentage per partner for profit and loss, another for capital. Any special allocation is refused (P6). |
| 4 | Partners that are companies, trusts, estates, IRAs or foreign persons. | Refused in the first version: individual US partners only (P6). |

## Method used throughout

- **Splitting an amount:** by percentage, or percentage times days when ownership changed. Whole dollars by largest remainder, ties to the partner added first. Same method the owner approved for 1120-S.
- **Meals:** entered in full, half deducted on line 21, half on Schedule K line 18c.
- **Guaranteed payments:** deducted on page 1 line 10, then added back to the partner who got them in box 4. Not shared by percentage.
- **Self-employment (line 14a):** the instructions' worksheet. General partners and LLC member-managers: share of line 23 plus guaranteed payments. Limited partners: guaranteed payments for services only.
- **QBI (box 20 code Z):** line 23, already reduced by guaranteed payments. The payments themselves are not QBI (Reg. 1.199A-3(b)(2)(ii)(I)).
- **Item L, current-year net income:** the partner's share of income minus deductions *and* nondeductible expenses, without guaranteed payments.
- **Schedule M-2:** line 3 equals the Analysis of Net Income, line 1. Guaranteed payments and nondeductible expenses come back out on line 7, so line 9 equals the partners' ending capital.

---

## P1. Two equal members, profitable year

LLC; A and B are member-managers, 50% each all year, both active. Services only, no inventory. Assets at year end 60,000.

| Input | Amount | | Input | Amount |
|---|---:|---|---|---:|
| Receipts | 200,000 | | Supplies | 6,000 |
| Wages | 40,000 | | Meals, in full | 3,000 |
| Repairs | 1,000 | | Interest income | 801 |
| Rent | 24,000 | | Cash gifts to charity | 1,000 |
| Taxes and licenses | 4,060 | | Cash distributions | A 50,000; B 40,000 |

**Page 1.** Lines 1a, 1c, 3, 8 = 200,000. Line 9 = 40,000; 11 = 1,000; 13 = 24,000; 14 = 4,060; 21 = 6,000 + 1,500 = 7,500.
Line 22 = 76,560. **Line 23 = 123,440.**

**Schedule B.** Q4 receipts = 200,000 + 801 = 200,801, under 250,000; assets under 1,000,000. If the K-1s are also on time and no Schedule M-3 is needed, **Yes**: Schedules L, M-1, M-2, item F and item L are not required. Q2b = **Yes** (each owns 50%), so Schedule B-1 lists both.

| Schedule K | Total | A | B |
|---|---:|---:|---:|
| 1 Ordinary income | 123,440 | 61,720 | 61,720 |
| 5 Interest | 801 | 401 | 400 |
| 13a Cash contributions | 1,000 | 500 | 500 |
| 14a Self-employment | 123,440 | 61,720 | 61,720 |
| 18c Nondeductible | 1,500 | 750 | 750 |
| 19a Distributions | 90,000 | 50,000 | 40,000 |
| 20a Investment income | 801 | 401 | 400 |
| 20c code Z: QBI | 123,440 | 61,720 | 61,720 |
| 20c code Z: W-2 wages | 40,000 | 20,000 | 20,000 |

**Analysis of net income, line 1** = 123,440 + 801 - 1,000 = **123,241**.

---

## P2. Guaranteed payment, 60/40, all schedules

LLC; A 60%, B 40% all year, both member-managers. Capital shares also 60/40. A is paid 48,000 for services whatever the profit.

| Input | Amount | | Input | Amount |
|---|---:|---|---|---:|
| Receipts | 400,000 | | Interest expense | 2,000 |
| Wages | 90,000 | | Depreciation (user's figure) | 6,000 |
| Guaranteed payment to A | 48,000 | | Supplies | 20,000 |
| Rent | 30,000 | | Meals, in full | 2,000 |
| Taxes and licenses | 9,000 | | Cash distributions | A 100,000; B 70,000 |

**Page 1.** Line 8 = 400,000. Line 9 = 90,000; 10 = 48,000; 13 = 30,000; 14 = 9,000; 15 = 2,000; 16c = 6,000; 21 = 20,000 + 1,000 = 21,000.
Line 22 = 206,000. **Line 23 = 194,000.**

**Schedule B.** Q4 receipts = 400,000, so **No**: Schedules L, M-1, M-2 and item L are required. Q2b = Yes; Schedule B-1 lists A only.

| Schedule K | Total | A | B |
|---|---:|---:|---:|
| 1 Ordinary income | 194,000 | 116,400 | 77,600 |
| 4a and 4c Guaranteed payments | 48,000 | 48,000 | 0 |
| 14a Self-employment | 242,000 | 164,400 | 77,600 |
| 18c Nondeductible | 1,000 | 600 | 400 |
| 19a Distributions | 170,000 | 100,000 | 70,000 |
| 20c code Z: QBI | 194,000 | 116,400 | 77,600 |
| 20c code Z: W-2 wages | 90,000 | 54,000 | 36,000 |

**Analysis, line 1** = 194,000 + 48,000 = **242,000**.

**Schedule M-1.** Book income = 400,000 - 90,000 - 48,000 - 30,000 - 9,000 - 2,000 - 6,000 - 20,000 - 2,000 = 193,000.
Line 1 = 193,000; 3 = 48,000; 4b = 1,000; 5 = 242,000; 8 = 0; **9 = 242,000**, equal to the Analysis.

| Item L | A | B | Total |
|---|---:|---:|---:|
| Beginning capital | 60,000 | 40,000 | 100,000 |
| Current-year net income | 116,400 - 600 = 115,800 | 77,600 - 400 = 77,200 | 193,000 |
| Distributions | (100,000) | (70,000) | (170,000) |
| **Ending capital** | **75,800** | **47,200** | **123,000** |

**Schedule M-2.** 1 = 100,000; 3 = 242,000; 5 = 342,000; 6a = 170,000; 7 = 48,000 + 1,000 = 49,000; 8 = 219,000; **9 = 123,000**, equal to item L.

| Schedule L | Beginning | End |
|---|---:|---:|
| 1 Cash | 70,000 | 90,000 |
| 2a Receivables | 30,000 | 36,000 |
| 9a Equipment | 40,000 | 40,000 |
| 9b Accumulated depreciation | (10,000) | (16,000) |
| **14 Total assets** | **130,000** | **150,000** |
| 15 Accounts payable | 10,000 | 12,000 |
| 19b Long-term loan | 20,000 | 15,000 |
| 21 Partners' capital | 100,000 | 123,000 |
| **22 Total** | **130,000** | **150,000** |

Cash check: 70,000 + 193,000 + 6,000 - 6,000 + 2,000 - 5,000 - 170,000 = 90,000.

---

## P3. Loss year with a limited partner

Limited partnership; G is the general partner with 70%, L a limited partner with 30%, all year. L is paid 12,000 for services. Assets at year end 50,000.
Receipts 150,000; wages 80,000; rent 30,000; taxes 8,001; supplies 45,000; interest income 300; no distributions.

**Page 1.** Line 22 = 80,000 + 12,000 + 30,000 + 8,001 + 45,000 = 175,001. **Line 23 = (25,001).**

Split of 25,001: G 17,500.7, L 7,500.3. Rounded down that is 17,500 + 7,500; the spare dollar goes to G, which has the larger remainder.

**Self-employment worksheet.** 3a = (25,001); 3b, the limited partner's part = (7,500); 3c = (17,501); 4a = 12,000; 4b = 0; 4c = 12,000; **5 = (5,501)**.

| Schedule K | Total | G | L |
|---|---:|---:|---:|
| 1 Ordinary loss | (25,001) | (17,501) | (7,500) |
| 4a and 4c Guaranteed payments | 12,000 | 0 | 12,000 |
| 5 Interest | 300 | 210 | 90 |
| 14a Self-employment | (5,501) | (17,501) | 12,000 |
| 20a Investment income | 300 | 210 | 90 |
| 20c code Z: QBI | (25,001) | (17,501) | (7,500) |
| 20c code Z: W-2 wages | 80,000 | 56,000 | 24,000 |

**Analysis, line 1** = (25,001) + 12,000 + 300 = **(12,701)**. Line 2a general, active (if G materially participated) = (17,291); line 2b limited, passive = 4,590. They add to (12,701).

Q4 receipts = 150,300, so Yes if the K-1s are on time. Schedule B-1 lists G. How much of the loss each partner can deduct (basis, at-risk and passive limits) is decided on their own Form 1040.

---

## P4. A partner joins mid-year

LLC, cash method, all member-managers. A and B own 50% each. On **July 1** C joins for 60,000 cash, and the shares become 40/40/20 for profit, loss and capital.
The partners signed a dated agreement to prorate. No capital asset sale or other extraordinary item. The business owns only cash.

**Days.** A change counts at the **end** of the day it happens (calendar day convention, Reg. 1.706-4(c)). January 1 to July 1 is 182 days at 50/50/0; July 2 to December 31 is 183 days at 40/40/20.

Receipts 300,000; wages 100,000; rent 37,000; taxes 9,000; supplies 8,000; interest income 1,000.
**Line 22 = 154,000. Line 23 = 146,000**, which is 400 a day: 72,800 for the first period and 73,200 for the second.

- A and B each: 72,800 x 50% + 73,200 x 40% = 36,400 + 29,280 = **65,680**
- C: 73,200 x 20% = **14,640**

Interest of 1,000: A and B 449.86 each, C 100.27. Rounded down that is 449 + 449 + 100 = 998; the two spare dollars go to A and B.

| Schedule K | Total | A | B | C |
|---|---:|---:|---:|---:|
| 1 Ordinary income | 146,000 | 65,680 | 65,680 | 14,640 |
| 5 Interest, and 20a | 1,000 | 450 | 450 | 100 |
| 14a Self-employment | 146,000 | 65,680 | 65,680 | 14,640 |
| 19a Distributions | 85,000 | 40,000 | 40,000 | 5,000 |
| 20c code Z: QBI | 146,000 | 65,680 | 65,680 | 14,640 |

**Item J.** A and B: beginning 50%, ending 40%, not due to a sale. (Added after approval: the K-1 also has an "Exchange" box, and the instructions count a new partner joining for a contribution as an exchange, so that box is checked for A and B. No amount changes.) C: beginning 20% (the share right after joining), ending 20%. C's beginning share is left out of the 100% check.
**Item I** = 3 K-1s. **Q2b = No**: nobody owns 50% at year end. **Q4 = No**: receipts are 301,000.

| Item L | A | B | C | Total |
|---|---:|---:|---:|---:|
| Beginning capital | 30,000 | 30,000 | 0 | 60,000 |
| Contributed | 0 | 0 | 60,000 | 60,000 |
| Current-year net income | 66,130 | 66,130 | 14,740 | 147,000 |
| Distributions | (40,000) | (40,000) | (5,000) | (85,000) |
| **Ending capital** | **56,130** | **56,130** | **69,740** | **182,000** |

**Analysis, line 1 = 147,000.** M-1: lines 1, 5 and 9 = 147,000. M-2: 1 = 60,000; 2a = 60,000; 3 = 147,000; 5 = 267,000; 6a and 8 = 85,000; **9 = 182,000**.
Schedule L: cash and capital are 60,000 at the start and 182,000 at the end.

---

## P5. Rental partnership

LLC; A and B 50% each all year. One rental building, no services to tenants, not real estate dealers. The users say the rental is a trade or business for QBI.

**Form 8825.** Rents 120,000. Insurance 6,000; mortgage interest 30,000; real estate taxes 12,000; repairs 5,000; utilities 3,000; depreciation 40,000 (user's figure). Expenses 96,000. **Net 24,000.**

**Page 1** is all zero: rental real estate stays off it. Interest income is 400. Distributions are 10,000 each.

| Schedule K | Total | A | B |
|---|---:|---:|---:|
| 2 Net rental real estate income | 24,000 | 12,000 | 12,000 |
| 5 Interest, and 20a | 400 | 200 | 200 |
| 14a Self-employment | 0 | 0 | 0 |
| 19a Distributions | 20,000 | 10,000 | 10,000 |
| 20c code Z: QBI | 24,000 | 12,000 | 12,000 |
| 20c code Z: UBIA (user's figure, building cost) | 1,100,000 | 550,000 | 550,000 |

**Analysis, line 1 = 24,400.** Q4 = **No**: assets are 1,000,000 or more. Q2b = Yes; Schedule B-1 lists both.

**Schedule M-1.** Book depreciation is 36,000, so book income = 120,000 - 56,000 - 36,000 + 400 = 28,400. Line 1 and 5 = 28,400; 7a and 8 = 4,000; **9 = 24,400**.

**Item L (tax basis).** Each: 150,000 + 12,200 - 10,000 = **152,200**. **M-2:** 1 = 300,000; 3 = 24,400; 5 = 324,400; 6a and 8 = 20,000; **9 = 304,400**.

| Schedule L (books) | Beginning | End |
|---|---:|---:|
| 1 Cash | 30,000 | 59,400 |
| 9a Building | 1,100,000 | 1,100,000 |
| 9b Accumulated depreciation | (200,000) | (236,000) |
| 11 Land | 150,000 | 150,000 |
| **14 Total assets** | **1,080,000** | **1,073,400** |
| 19b Mortgage | 760,000 | 745,000 |
| 21 Partners' capital | 320,000 | 328,400 |
| **22 Total** | **1,080,000** | **1,073,400** |

Book capital (328,400) and tax capital (304,400) differ because the books depreciate differently. The instructions ask for a reconciliation only when Schedule L is kept on the tax basis, so none is needed here. The guide will say so.

---

## P6. Refusals (no numbers produced)

| Case | Message, in short |
|---|---|
| Ownership changed and there is no written proration agreement | Needs a closing of the books: use a professional |
| Ownership changed and a capital asset was sold | The sale cannot be prorated (Reg. 1.706-4(e)): use a professional |
| LLC member marked limited who works in the business | Self-employment treatment is unsettled: use a professional |
| An item shared differently from the profit percentage | Special allocation, not supported |
| Property contributed other than cash, or distributed | Built-in gain rules, not supported |
| Section 754 election or a basis adjustment | Not supported |
| A partner that is not an individual US person | Not supported in this version |
| Partnership owns part of another partnership | Tiered partnership, not supported |
| Farm income, sale of business property, canceled debt, foreign items, fiscal year, Schedule M-3, publicly traded | Not supported |
| Percentages that do not total 100% on every day | Asks the user to correct them |

## Not settled by the sources I read

1. **Analysis, line 2.** LLC members go on the limited partner line (2b), and the instructions call limited partners passive. They do not say which column an active LLC member belongs in. Proposed: use each member's own answer on material participation, marked "confirm with a preparer".
2. **Line 14c, gross nonfarm income.** It matters only for an optional self-employment method ArcaTax does not offer, and the instructions do not say how to compute it. Proposed: leave it to the user, with a note in the guide.
3. **Item K1, share of debts.** Depends on who bears the risk of loss. Proposed: the user enters each share, and ArcaTax only checks that the total matches the balance sheet.
