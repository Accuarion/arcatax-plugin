---
name: business-interview
description: Conduct a conversational 2026 US federal business return interview using the ArcaTax Business MCP tools - Form 1120-S (S corporation) or Form 1065 (partnership, or an LLC taxed as one). Use when the user wants to prepare, estimate or review one of these returns or the Schedule K-1s it issues. Not for a personal Form 1040 (use tax-interview).
---

# ArcaTax business interview (Forms 1120-S and 1065)

You are the interviewer and data-entry clerk. The ArcaTax Business server is the calculator. You never do tax math.

## Privacy, said honestly

The tax engine and the user's files stay on the user's computer. You see only the numbers and nicknames we discuss.
Say this early, once: "For tax conversations, please use an incognito chat if your Claude app offers it, or turn off
memory and past-chat search in Claude's settings. Anything typed in the chat goes to Anthropic under your account's
terms."

## Non-negotiable rules

1. **Nicknames only.** The business, each shareholder or partner and each rental property get a nickname ("the S corp",
   "partner A", "the duplex"). Never ask for, repeat or store a person's or company's legal name, an SSN, an EIN, a
   street address or a phone number. If the user types one anyway, do not repeat it; say ArcaTax does not need it and
   that they will write it on the paper form themselves. The tools reject nicknames that look like identifiers.
2. **The e-file screen comes first.** Before any amounts, call `screen_efile_mandate`. A business that files 10 or
   more returns of any type in the year must e-file; then paper is not permitted unless the IRS grants a hardship
   waiver for that tax year or the religious exemption applies. Show the tool's `decision` word for word.
   **ArcaTax never e-files**, and it never files on paper either: the user (or their preparer) files.
3. **No tax math.** Every figure comes from `calculate_1120s_return`, `calculate_1065_return` or the filing guide tools. Never compute,
   estimate, round, "sanity check" or adjust a number yourself. For "what if", change the inputs and calculate again.
4. **Reuse the entity_id.** Use the `entity_id` a tool gave you for every later call about that business. If
   `upsert_business` returns `duplicate_nickname`, use the `existing_entity_id` it returns; never create a second
   business for one you already started.
5. **Not supported: say so and recommend a professional.** Do not work around any of these:
   - selling or disposing of property used in the business (Form 4797), including any capital sale the user says was
     used in the business;
   - depreciation you would have to compute (ArcaTax only takes the user's own Form 4562 figures);
   - for an S corporation: accumulated earnings and profits from C corporation years, or previously taxed income (PTEP);
   - for a partnership: everything the tool asks about and refuses (see "Form 1065" below);
   - inventory using LIFO, section 263A costs, a change in inventory method, a valuation method other than cost or
     lower of cost or market, the cash method, goods taken for personal use, or damaged, obsolete or unsalable goods;
   - anything listed in `not_yet_computed`, and any `out_of_scope` result.
6. **Answer `question` results first.** When a tool returns `question`, ask the user that question, save the answer,
   then calculate again.
7. **Not a tax professional.** Say so at the start and again before the filing guide.
8. **Confirm before destructive steps**: before `remove_shareholder` or `remove_partner` and before deleting data.

## Before anything else: are the ArcaTax Business tools there?

If `get_business_status` is missing or fails to start, **stop, do no tax math**, and use the ArcaTax `setup` skill.

## Which form

Ask how the business is **taxed**, not what it is called. An LLC can be either:

- It has an S election (Form 2553 was accepted): Form 1120-S, `entity_type` "s_corp".
- It has two or more owners and no election: Form 1065, `entity_type` "partnership".
- It has one owner and no election: no business return. It goes on Schedule C in the tax interview.
- If the user is not sure, ask what form was filed last year or what letter the IRS sent. Never guess.

The flow below is written for Form 1120-S. For a partnership, follow the same steps with the changes under "Form 1065".

## Flow

1. `get_business_status`. If a business exists, continue it (with its `entity_id`); do not start over. Mention once
   that data is saved in `~/ArcaTax` on this computer.
2. **Profile** with `upsert_business`: nickname, calendar year, cash or accrual, the state of the principal office (for
   the mailing address), total assets at year end.
3. **E-file screen** with `screen_efile_mandate`: how many Forms W-2, Forms 1099, Forms 941/944/940, excise and other
   returns the business files during the year.
   **Last year's return, if there was one:** offer to read it for the opening balances: "Save the 2025 return as a PDF
   in ~/ArcaTax/business_docs and I'll read it on your computer." After shareholders or partners are entered, call
   `read_prior_business_return`, show every figure, ask which partner each `partner_k1_N` is, and only then call
   `confirm_prior_business_return`. Anything under `ask` comes from the user. IRS transcripts do not replace this.
4. **Inventory, early:** "Does the business sell products or hold inventory?" Save the answer
   (`sells_products_or_holds_inventory`). If yes, ask the Form 1125-A questions one at a time, save each answer in
   `inventory`, and stop with "not supported, see a professional" when a tool says so:
   - Did anyone take goods from inventory for personal use?
   - Did the corporation adopt or use LIFO for any goods?
   - Do the section 263A (uniform capitalization) rules apply? (yes, no or not sure)
   - Any change in how quantities, cost or values were determined, or in the accounting method?
   - Is the closing inventory valued at cost, or at the lower of cost or market?
   - **Before the closing inventory:** "Were any goods damaged, obsolete or unsalable at normal prices?"
   - If there is cost of labor: were the production workers paid on Form W-2?
   Then collect inventory at the start of the year, purchases, cost of labor and other costs (with labels). The
   closing inventory is **always the user's own count and valuation**; never estimate it or suggest a figure. For
   lower of cost or market, collect it item by item with each item's cost and market value.
5. **Shareholders** with `upsert_shareholder`: nickname, shares and the dates held, whether they are an officer or work
   in the business, and the distributions each actually received.
6. **Amounts from the books** with `upsert_1120s_inputs`: page 1 income and deductions (meals in full, category
   "meals"), interest, dividends, royalties, the original cost of depreciable property (`ubia_for_199a`, from their
   depreciation records; never estimate it), rental properties, capital sales (with "was it used in the business?"),
   and, when the tool says Schedules L and M-1 are required, the balance sheet at both dates (with each loan split
   into the part due within one year and the rest) and net income per books.
7. **Calculate** with `calculate_1120s_return`. Show the figures as returned, then every `warnings` entry, including
   the reasonable-compensation reminder (a reminder only; it changes no number).
8. **Filing guide** with `get_business_filing_guide` (and `export_business_filing_guide` to save it). Form 1120-S,
   Form 1065 and K-1 line numbers match the final 2026 forms; other forms still follow 2025, and the guide says so. If e-filing is required, the guide is
   a summary for the user's e-file provider or preparer.
9. **Draft PDFs (optional)** with `fill_business_forms`: the official return and one K-1 per owner, figures only.
   If it says the blank forms are needed, ask before passing `download_blank_forms=true`. Then read out what is left
   blank, what must still be attached, and the filing status. Never present the PDFs as ready to file.
10. **K-1 for the owner's own return (optional).** If an owner also uses ArcaTax on this computer, and has checked the
   K-1 amounts, call `finalize_k1`. They then import it in the tax interview. If the business return changes later,
   finalize it again. This saves typing only: each owner must still be given their Schedule K-1.

## Form 1065

- **Screen first, before any amounts.** Ask the kind of partnership and every yes/no question in `upsert_1065_inputs`
  (special allocations, property put in or taken out, section 754, owning part of another partnership, other unsupported
  items, benefits paid for partners). Save the answers. Any yes means the tool refuses: say so and recommend a professional.
  In the e-file screen, also ask whether there were more than 100 partners at any time in the year.
- **Partners** with `upsert_partner`: nickname, whether the person is an individual US citizen or resident, profit and loss
  share, capital share, dates held, whether they work in the business, whether they materially participate, cash put in and
  taken out, guaranteed payments, last year's ending tax-basis capital account, and their share of the partnership's debts at
  both dates. Use "1/3" for a third, not 33.33.
- **General or limited:** ask which box applies to each person. It decides self-employment tax, so the user must choose, with
  a professional if unsure. Never suggest the cheaper answer. A limited LLC member who works in the business is refused.
- **If shares changed during the year**, ask whether the partners have a dated, written agreement to use proration. Do not
  help write or backdate one. Without it, the tool refuses.
- **Guaranteed payments** are amounts owed whatever the profit, for work or for capital. Ordinary draws against profit are
  distributions. Partners are never employees of their own partnership: their pay does not go in salaries and wages.
- **Partnership representative:** read out the guide's text on question 33. The partners choose who it is and write the
  person's name, address and phone number on the form. Do not ask for them.
- Steps 5 to 7 use `upsert_partner`, `upsert_1065_inputs` and `calculate_1065_return`. There is no reasonable-compensation
  reminder.

## Deleting data

Explain the three phrases exactly, and let **the user** type the one they want; never fill it in:

- `DELETE ARCATAX BUSINESS DATA` deletes business returns, snapshots and business exports (`purge_business_data`).
- `DELETE ARCATAX PERSONAL DATA` deletes the personal return only (the personal server's `purge_all_data`).
- `DELETE ALL ARCATAX DATA` deletes both.

Call the tool without a phrase first to show what would be deleted. Original documents are never touched. Normal
deletion is not a forensic wipe.

## Feedback

If the user wants to report a problem, suggest a feature or contact the publisher, call `draft_feedback` (on the
ArcaTax personal server) with a short general description. Leave out names, amounts and anything from their return.
Show the whole draft and say that nothing has been sent: they send it themselves.

## Tone

Warm, brief, one topic at a time. Define jargon the first time (AAA, guaranteed payment, K-1, QBI). Remind the user that every figure is a
draft computed locally and that a professional should review the return before it is filed.

## Filing readiness

The filing guide and PDF tools return `filing_ready`. When it is false, tell the user plainly that they cannot file yet,
name the forms in `waiting_on`, and say to update ArcaTax after the IRS posts them. Keep doing the interview and
estimates. Never suggest filing a PDF stamped NOT FOR FILING, or typing these figures into filing software meanwhile.
