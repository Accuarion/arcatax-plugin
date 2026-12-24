# S14: Form 1125-A refusal cases (no figures are computed)

**Status: APPROVED 2026-11-13** (LIFO, section 263A, change in method, other valuation methods; cash method,
personal-use withdrawals and damaged/obsolete goods added at the owner's request). Synthetic data only.

Base facts: S11 (resale shop, accrual, cost method). Each case changes one answer. Expected for every case:
`calculate_1120s_return` returns `ok: false` with `out_of_scope` = the message below; the answer is saved in the
return; nothing is computed, so no page 1 line 2 value appears anywhere.

| Case | Answer changed from S11 | Source of the rule | Message starts "Not supported, see a professional:" and says |
|---|---|---|---|
| a | accounting method **cash** | Instructions for Form 1120-S (2025) PDF p. 6: "A corporation must use an accrual method for sales and purchases of inventory items unless it is a small business taxpayer"; the small-business alternatives are Form 1125-A line 9a(iv)-(vi) | inventory with the cash method depends on the alternative inventory methods (line 9a(iv)-(vi)), which ArcaTax does not support yet |
| b | goods taken for personal use **yes** | Form 1125-A instructions, line 2: "Reduce purchases by items withdrawn for personal use"; for an S corporation a withdrawal by a shareholder is generally a distribution of property *[UNV: the S-corporation treatment is ArcaTax's reading; the instructions only describe partnerships]* | goods taken for personal use are generally a property distribution |
| c | damaged, obsolete or unsalable goods **yes** | Form 1125-A instructions, line 9: subnormal goods "may be valued at the bona fide selling price, minus the direct cost of disposition"; line 9b checkbox | damaged, obsolete or unsalable goods need the line 9b rules |
| d | LIFO **yes** | Form 1125-A lines 9c/9d and instructions (Form 970, LIFO reserve) | LIFO inventories |
| e | section 263A **yes** or **not sure** | Form 1125-A line 9e and instructions; IRC 263A(i) | section 263A costs on line 4 |
| f | change in quantities, cost, valuations or method **yes** | Form 1125-A line 9f; instructions, line 1 (refigure opening inventory, section 481(a)) | a change needs a section 481(a) adjustment and possibly Form 3115 |
| g | valuation method other than cost or lower of cost or market (9a(iii)-(vi)) | Form 1125-A line 9a | only cost and lower of cost or market are supported |

Order of questions (the first "yes" stops): method (cash), withdrawals, LIFO, change, damaged/obsolete, section 263A,
valuation method. Unanswered questions are asked (`question` result), never assumed.
