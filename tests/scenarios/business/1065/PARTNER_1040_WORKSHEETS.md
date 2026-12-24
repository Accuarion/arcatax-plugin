# A partnership K-1 on the Form 1040: worksheets H1-H4, for review

Status: **Reviewed by the owner, 2026-12-24.** Worked by hand. Made-up people and amounts.
All four: single, born 1980, no dependents, standard deduction 16,100. Rules: 2025 Partner's Instructions for Schedule K-1 (Form 1065), the latest published.

## Method

- **Schedule E:** box 1 is nonpassive if the partner materially participates, otherwise passive. Guaranteed payments (box 4c) are always nonpassive. Rentals (boxes 2 and 3) are passive.
- **Self-employment:** box 14 code A goes to Schedule SE. If it contains a loss the partner cannot deduct this year, only the deductible part counts.
- **Basis in the partnership:** start + cash put in + change in the partner's share of debts + income - cash taken out. Below zero is a long-term gain. Then nondeductible expenses, then losses and gifts to charity, cut in proportion if basis runs out.
- **QBI:** box 20 code Z, less the half of self-employment tax that belongs to the profit share. Losses held back by the basis or passive limits stay out.
- **Charity (box 13 code A):** added to the partner's cash gifts.

## H1. Partner A of P2: profit, guaranteed payment, distribution

Box 1 116,400; 4a and 4c 48,000; 13A 500 (added for this example); 14A 164,400; 18C 600; 19A 100,000; QBI 116,400; W-2 wages 54,000. Basis at start 70,000. Share of debts 18,000, then 16,200.

- Schedule E = 116,400 + 48,000 = **164,400**.
- Self-employment: 164,400 x 0.9235 = 151,823; x 15.3% = **23,229**; half = **11,615**. AGI = **152,785**.
- Basis: 70,000 + 116,400 - 1,800 - 100,000 - 600 - 500 = 83,500. No limit, no gain.
- Before QBI: 152,785 - 16,100 - 500 = 136,185. QBI = 116,400 - 11,614.50 x 116,400 / 164,400 = 108,176.59; 20% = **21,635**.
- Taxable income **114,550**; tax 1,240 + 4,560 + 12,166 + 24% x 8,850 = **20,090**. Total tax = 20,090 + 23,229 = **43,319**.

## H2. Partner G of P3: loss larger than basis

Box 1 (17,501); box 5 210; 14A (17,501); QBI (17,501). Wages from another job 90,000. Basis at start 10,000, no debts. Materially participates.

- Basis before losses = 10,000 + 210 = 10,210. Loss allowed **10,210**; 7,291 waits for a later year.
- Self-employment earnings (10,210), so no self-employment tax. QBI (10,210), so no deduction.
- AGI = 90,000 + 210 - 10,210 = **80,000**. Taxable income **63,900**. Tax table: **8,776**.

## H3. Partner L of P3: limited partner paid for services

Box 1 (7,500); 4a and 4c 12,000; box 5 90; 14A 12,000; QBI (7,500). Wages from another job 50,000. Basis at start 20,000. Does not materially participate.

- The 7,500 loss is passive with no passive income, so all of it is suspended. Schedule E = **12,000**.
- Self-employment: 12,000 x 0.9235 = 11,082; x 15.3% = **1,696**; half = 848.
- AGI = 50,000 + 90 + 12,000 - 848 = **61,242**. The guaranteed payment is not QBI and the loss is suspended, so no QBI deduction.
- Taxable income **45,142**; tax table 5,167. Total tax = 5,167 + 1,696 = **6,863**.

## H4. Distribution larger than basis

Box 1 10,000; 13A 500; 14A 10,000; 19A 45,000; QBI 10,000. Basis at start 20,000. Share of debts 5,000, then 0. Materially participates.

- 20,000 + 10,000 - 45,000 - 5,000 = (20,000), so a **20,000** long-term gain. No basis is left, so the 500 gift waits.
- Self-employment: 9,235 x 15.3% = **1,413**; half = 707. AGI = 10,000 + 20,000 - 707 = **29,293**.
- Before QBI 13,193, all of it capital gain, so the income limit on the QBI deduction is zero. The 400 minimum for active businesses applies: **400**.
- Taxable income **12,793**, all in the 0% capital gain band. Total tax = **1,413**.

## Please check

1. **Half of self-employment tax and QBI (H1).** I split it between the profit share and the guaranteed payment in proportion. The sources I read do not spell this out for a partner who has both. Taking all of it off QBI would lower the H1 deduction by 678.
2. **Passive partner with a self-employment loss.** The loss is left out of self-employment earnings, which can only overstate the tax. ArcaTax says so in a warning.

Not handled, and said so to the user: at-risk limits (Form 6198), losses carried in from earlier years, royalties, and a partner's own retirement plan or health insurance through the partnership.
