# ArcaTax

Prepare US federal tax returns for tax year 2026 with Claude. Claude interviews you; a deterministic Python program on your
computer does all the math, gives you a line-by-line filing guide, and can fill in a draft of the official form.

- **Form 1040** for individuals.
- **Form 1120-S** for S corporations, with a Schedule K-1 for each shareholder.
- **Form 1065** for partnerships and LLCs taxed as partnerships, with a Schedule K-1 for each partner.
- **State income tax (drafts)** for full-year residents of the states and DC. Many 2026 state figures are not final, so check
  them against your state's instructions. Only New Jersey and Georgia forms are filled (totals only, stamped NOT FOR
  FILING). Part-year, nonresident and business state returns are not computed.

**ArcaTax is experimental software, not a CPA or tax advice, and it does not e-file yet.** E-filing is not available yet: it is pending IRS approval of Accuarion as a transmitter, with no date. Have a qualified professional review
any return before you file it. It does not compute AMT, the kiddie tax, energy credits, Form 1116 and
[several other items](https://github.com/Accuarion/arcatax-plugin#modelling-notes-and-known-gaps).

**Business returns:** calendar years only. A business that must file 10 or more returns a year, counting each W-2 and 1099, has
to e-file through a provider; ArcaTax then gives you a summary for them. ArcaTax refuses, and says why, when a return needs
something it does not support, such as the sale of business property, special allocations between partners, a partner that is
not an individual, or health insurance paid for a partner. It does not compute depreciation: you bring your own figure.

## Where it works

This plugin runs a program on your computer, so it works in **Claude Code** and in **Cowork tasks that run on your computer**.
It does not work in ordinary Claude chat, on the web, on a phone or in the desktop app.

## Set up

ArcaTax needs **uv**, a small launcher from Astral, and **Python 3.11 to 3.14**.

**Claude Code:** say *"set up ArcaTax"*. Claude checks what you have, shows the commands, and installs only if you say yes.
It uses Astral's official installer (`https://astral.sh/uv/install.sh` on Mac and Linux, `https://astral.sh/uv/install.ps1`
on Windows), then `uv python install 3.13` if you have no suitable Python. Then it starts ArcaTax once to check it, which
downloads the packages pinned in `uv.lock`. Restart Claude afterwards.

**Cowork:** Claude cannot install on your computer from there. You paste one line, once.

- Mac (Terminal): `curl -LsSf https://astral.sh/uv/install.sh | sh && ~/.local/bin/uv python install 3.13`
- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"; & "$HOME\.local\bin\uv.exe" python install 3.13`

Then quit Claude completely and open it again.

**Recommended:** on Claude Free, Pro or Max, turn off **Help Improve our AI models** under **Settings > Privacy**, so your
new chats are not used to train future models. It does not make a chat private: it still goes to Anthropic, chats flagged for
safety review may still be used, and a thumbs up or down stores the whole conversation.
[Anthropic's explanation](https://privacy.claude.com/en/articles/10023580-is-my-data-used-for-model-training).

## Try it

1. *"Help me prepare my 2026 federal tax return with ArcaTax. I'm single, born in 1985, with one W-2."*
2. *"I put my W-2 in the tax_docs folder. Read it and show me the amounts before you save anything."*
3. *"Calculate my Form 1040 and show me the filing guide, line by line."*
4. *"Help me prepare the 2026 return for my LLC. There are two of us and we never made an S election."*

To try it without real data, ask: *"Use made-up numbers: a single filer born in 1985 with one W-2, wages 85,000 and federal
withholding 9,500. Calculate the Form 1040, then delete the data."*

## Where your data goes

| What | Where it goes |
|---|---|
| Your saved return, PDFs and filing guide | Stay on your computer, in the `ArcaTax` folder |
| W-2s and 1099s you put in `ArcaTax/tax_docs` | Read on your computer. Claude gets only the box amounts |
| Last year's return or IRS transcript in `ArcaTax/tax_docs` (optional) | Read on your computer. Claude gets the names and counts of the forms in it and the figures to check (amounts, basis, carryovers, asset dates), never names, SSNs or addresses |
| Last year's 1120-S or 1065 in `ArcaTax/business_docs` (optional) | Read on your computer. Claude gets the opening balance figures, never names or ID numbers |
| What you type or attach in the chat, and the results ArcaTax returns | Go to Anthropic, under your Claude account's terms |
| Filing with IRS Free File Fillable Forms, other software or by mail | You enter or send the return yourself. Nothing goes to Accuarion |
| Accuarion, the publisher | **Receives nothing.** ArcaTax has no Accuarion server to send data to |

ArcaTax uses the internet only to install its software packages and, if you ask, to download blank forms from irs.gov and, for a state return, from that state's own website.
None of these requests contains tax data. ArcaTax does not e-file yet.

Keep tax documents out of the chat: put them in `ArcaTax/tax_docs` instead. Your data is never saved inside the plugin.

## Help

- **Questions and bugs:** [open an issue](https://github.com/Accuarion/arcatax-plugin/issues). Never put tax documents, names, SSNs or real amounts in an issue.
- **Security problems:** report them privately, as described in [SECURITY.md](https://github.com/Accuarion/arcatax-plugin/blob/main/SECURITY.md).
- **Privacy policy:** [docs/PRIVACY.md](https://github.com/Accuarion/arcatax-plugin/blob/main/docs/PRIVACY.md).
- **Terms of use:** [docs/TERMS.md](https://github.com/Accuarion/arcatax-plugin/blob/main/docs/TERMS.md).
