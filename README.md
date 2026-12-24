# ArcaTax

Open-source, **local-first** US federal tax engine (Form 1040 + Schedules A, B, C, D, E and S-corp K-1
pass-throughs) that Claude drives over the [Model Context Protocol](https://modelcontextprotocol.io).
Claude interviews you and enters your documents; **deterministic Python does all the math**; the
result can be written onto the official IRS Form 1040 PDF.

> ## ⚠️ Read this first
> **ArcaTax is not a CPA, enrolled agent, attorney, or tax software vendor, and nothing it produces is tax,
> legal, or financial advice.** It is experimental, unaudited software. Tax law is intricate and several
> features (Form 6251 for AMT, Form 8615, Form 1116, and more) are **not modelled**. The 2026 parameters were
> transcribed from IRS Rev. Proc. 2025-32 and statute, and items marked `[UNV]` in
> [`rules/2026/federal_1040.yaml`](rules/2026/federal_1040.yaml) were **not** independently verified.
> **Have a qualified professional review any return before you file it.** You alone are responsible for
> what you file. The software is provided "as is" under the license, with no warranty.
>
> **Privacy, stated carefully:** the tax engine and your files stay on your computer, in `~/ArcaTax`
> (`user_data/` and `returns/`; both git-ignored in this repo). ArcaTax has no telemetry and no cloud service, and
> never stores SSNs. **Claude sees only the numbers we discuss, never your name, SSN, address or employer IDs,
> unless you type them into the chat yourself.** To make that true for documents, put your W-2s and 1099s in
> the `tax_docs` folder and let ArcaTax read them on your computer; **do not upload or attach them to the chat**
> (anything attached goes to Anthropic under your account's terms). ArcaTax's own network use: installing the
> package (and, for the plugin, its dependencies from PyPI on first launch), plus an optional download of a
> blank IRS form that you must request. See [docs/DATA_HANDLING.md](docs/DATA_HANDLING.md).

## Architecture

```
 You ── chat ──► Claude (skills/tax-interview/SKILL.md)
                           │  MCP tool calls (stdio)
                           ▼
   personal/mcp_server.py      FastMCP("ArcaTax")
        │            │              │
        ▼            ▼              ▼
   schema.py     engine.py      pdf_filler.py / txf_exporter.py
   Pydantic      pure, no LLM   pypdf → returns/2026_Form1040_Draft.pdf
   state JSON    math + gap     TXF   → returns/2026_return.txf
        │        questions
        ▼            ▲
 user_data/       rules/2026/federal_1040.yaml   (all IRS numbers; edit here, not in code)
 return_2026.json rules/2026/f1040_field_map.json (result key → PDF field)
```

The Claude plugin in [`plugin/`](plugin/) ships all three returns: Form 1040, Form 1120-S and Form 1065.

Code lives in three subpackages of `src/arcatax/`: `core/` (shared: data folder layout, privacy scrubber, snapshots
and purge, PDF filling, MCP tool-schema publishing; no tax rules), `personal/` (the Form 1040 return) and `business/`
(Forms 1120-S and 1065). The old flat module names (`arcatax.engine`, `arcatax.mcp_server`, ...) still work as aliases.

The Python package has two MCP servers: **ArcaTax** (`arcatax-mcp`, Form 1040, `skills/tax-interview`) and **ArcaTax
Business** (`arcatax-business-mcp`, Forms 1120-S and 1065, `skills/business-interview`). Business tools:
`get_business_status`, `upsert_business`, `upsert_shareholder`, `remove_shareholder`, `screen_efile_mandate`,
`upsert_1120s_inputs`, `calculate_1120s_return`, `upsert_partner`, `remove_partner`, `upsert_1065_inputs`,
`calculate_1065_return`, `finalize_k1`, `get_business_filing_guide`, `export_business_filing_guide`, `fill_business_forms`,
`purge_business_data`. Business rules live in `rules/2026/business/`; hand-checked scenarios in `tests/scenarios/business/`.

| Piece | Responsibility |
|---|---|
| `rules/2026/federal_1040.yaml` | Standard deductions, brackets, capital-gain breakpoints, NIIT, payroll/SE, SALT cap, QBI, credits. Each section is tagged with its source. |
| `personal/schema.py` | Strict Pydantic v2 models: profile, W-2, 1099-INT/DIV/B/NEC, Schedule C, Schedule E, K-1 (1120-S), itemized deductions, adjustments, payments. Atomic, owner-only (0600) JSON persistence. |
| `personal/engine.py` | `compute_return(state)` → line-by-line `Form1040Result` (lines 1a-37) plus Schedule D/E/SE, Forms 8959/8960/8995, QDCG worksheet, credits. `get_missing_or_clarifying_questions(state)` powers the interview. |
| `core/pdf_filler.py` | Downloads the blank form from irs.gov, resolves AcroForm fields from the JSON map (exact id or tooltip regex), fills numbers only. |
| `personal/txf_exporter.py` | Exports source documents (W-2, 1099, Schedule C, estimated payments) as TXF v042. |
| `personal/mcp_server.py` | Tools: `get_return_status`, `update_filing_profile`, `upsert_w2`, `upsert_1099`, `upsert_schedule_c`, `upsert_k1_1120s`, `calculate_1040_return`, `export_filing_packet`, plus `upsert_schedule_e`, `update_other_inputs`, `remove_document`. |

Rounding follows the paper form (whole dollars, half up, rounded values carried forward), and income below
$100,000 uses the IRS Tax Table midpoint method.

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

ArcaTax uses the internet only to install its software packages and, if you ask, to download blank forms from irs.gov and,
for a state return, from that state's own website. None of these requests contains tax data. ArcaTax does not e-file yet.

**Recommended:** on Claude Free, Pro or Max, turn off **Help Improve our AI models** under **Settings > Privacy**, so your
new chats are not used to train future models. It does not make a chat private: it still goes to Anthropic, chats flagged for
safety review may still be used, and a thumbs up or down stores the whole conversation.
[Anthropic's explanation](https://privacy.claude.com/en/articles/10023580-is-my-data-used-for-model-training).

## Try it

1. *"Help me prepare my 2026 federal tax return with ArcaTax. I'm single, born in 1985, with one W-2."*
2. *"I put my W-2 in the tax_docs folder. Read it and show me the amounts before you save anything."*
3. *"Calculate my Form 1040 and show me the filing guide, line by line."*

To try it without real data, ask: *"Use made-up numbers: a single filer born in 1985 with one W-2, wages 85,000 and federal
withholding 9,500. Calculate the Form 1040, then delete the data."*

## Help, security and privacy

- **Questions and bugs:** [open an issue](https://github.com/Accuarion/arcatax-plugin/issues). Never put tax documents, names, SSNs or real amounts in an issue.
- **Feedback:** ask Claude to "send feedback about ArcaTax". It drafts an email to arcatax@accuarion.com without your tax
  data; you check it and send it yourself. Nothing is sent automatically.
- **Security problems:** report them privately, as described in [SECURITY.md](https://github.com/Accuarion/arcatax-plugin/blob/main/SECURITY.md).
- **Privacy policy:** [docs/PRIVACY.md](https://github.com/Accuarion/arcatax-plugin/blob/main/docs/PRIVACY.md).
- **Terms of use:** [docs/TERMS.md](https://github.com/Accuarion/arcatax-plugin/blob/main/docs/TERMS.md).

## Quick start (non-technical users)

Full walkthrough with screenshots-in-words and troubleshooting: **[docs/INSTALL.md](docs/INSTALL.md)**.

1. **Install Python 3.11+** from [python.org](https://www.python.org/downloads/) (Windows: tick *Add python.exe to PATH*).
2. **Install ArcaTax:** `python3 -m pip install https://github.com/Accuarion/arcatax-plugin/archive/refs/heads/main.zip`
   (Windows: use `py` instead of `python3`). ArcaTax is not on PyPI yet, so `pip install arcatax` does not work.
3. **Connect it to Claude Desktop:** `python3 -m arcatax.installer` (Windows: `py -m arcatax.installer`), then fully
   quit and reopen Claude Desktop and say *"Help me prepare my 2026 federal tax return with ArcaTax."*

The setup tool backs up your Claude Desktop config and adds only the `arcatax` entry; your other servers are left
untouched. Your data lives in `~/ArcaTax` (override with `--data-dir`). `--dry-run` previews, `--uninstall` removes it.

## Install as a Claude plugin

In Claude Code, install the plugin and say *"set up ArcaTax"*: Claude checks for what is missing and asks before
installing it. In Cowork, or to do it by hand, follow the steps below.

The plugin starts ArcaTax with `uv`, which installs the exact package versions pinned in `plugin/uv.lock`. Install `uv`
once with the official installer (macOS and Linux):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, in PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`.
You also need Python 3.11 to 3.14; if you don't have it, run `uv python install 3.13`.
Then fully quit and reopen Claude so it picks up the new command. (We do not recommend `brew install uv`: on some
Macs Homebrew builds uv from source, which can take a very long time.)

If Claude shows an error like *"Connection closed (stderr: Failed to spawn process: No such file or directory)"*,
or no ArcaTax tools appear, `uv` is missing or Claude cannot find it. Run the command above and restart Claude.

### About the "runs local code" warning

When you enable the plugin, Claude warns that it **runs code on your computer**. That is accurate, and it is the
point. Here is what it means in plain language:

- **What runs:** a small Python program (the ArcaTax tax engine in this repository) that Claude starts on your
  computer and talks to. It can read and write files on your computer like any program you install, so only enable
  plugins from sources you trust. ArcaTax's source code is all here for you, or anyone you trust, to read.
- **Why ArcaTax needs it:** the whole design is that the tax math and your documents never leave your computer.
  A plugin that ran in the cloud could not read the W-2s in your `tax_docs` folder without uploading them. Running
  locally is what lets ArcaTax read your documents and do the math on your machine and hand Claude only the numbers.
- **What it does with your data:** it stores your return in `~/ArcaTax` on your computer, has no telemetry and no
  cloud service, and makes no network calls with your tax data. The only network use is downloading its own
  packages on first launch and, only if you ask, a blank IRS form. Details in
  [docs/DATA_HANDLING.md](docs/DATA_HANDLING.md).
- **What it does not change:** anything you type or attach in the chat still goes to Anthropic under your account's
  terms, which is why ArcaTax asks you to put documents in the folder instead of attaching them.

## Your Claude chat history and memory

ArcaTax keeps your documents and return files on your computer. The conversation itself is different: anything you
type in the chat, and anything Claude shows you there (including the box amounts and figures ArcaTax returns), is
part of your Claude conversation and is handled under your own Claude chat history and memory settings, not by
ArcaTax.

For tax conversations we recommend one of these:

- Use an **incognito chat**, if your Claude app offers it.
- Or, in Claude's settings, turn off **memory** and **search and reference past chats** before you start.

Check your current Claude privacy and data settings, and Anthropic's own documentation, for how chats are stored and
used. ArcaTax cannot change or see those settings.

## Developer install

Requires Python 3.11+.

```bash
git clone <this repo> ArcaTax && cd ArcaTax
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m pytest
```

> `mcp` is pinned `<2` because 2.x renamed `FastMCP`.

## Claude Desktop (manual configuration)

`arcatax-setup` does this for you. To do it by hand instead, edit `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`,
Windows: `%APPDATA%\Claude\claude_desktop_config.json`), using **absolute paths**:

```json
{
  "mcpServers": {
    "arcatax": {
      "command": "/absolute/path/to/ArcaTax/.venv/bin/arcatax-mcp",
      "args": [],
      "env": { "ARCATAX_HOME": "/absolute/path/to/ArcaTax" }
    }
  }
}
```

Restart Claude Desktop. `ARCATAX_HOME` is where `user_data/`, `returns/` and `templates/` live (defaults to the
repo root in a source checkout, otherwise `~/ArcaTax`). Claude Desktop starts servers with an arbitrary working
directory, so set it explicitly. The interview procedure ships inside the server as the `tax_interview` prompt
(and as server instructions), so no copy-pasting is needed.

### Claude Code

```bash
claude mcp add arcatax --env ARCATAX_HOME=$PWD -- $PWD/.venv/bin/arcatax-mcp
```

### Cowork / plugin

The plugin is the [`plugin/`](plugin/) folder. Its [`plugin.json`](plugin/.claude-plugin/plugin.json) registers the MCP server
and the interview skill. `plugin/src` and `plugin/skills` are copies: edit the originals, then run
`python scripts/build_plugin.py`. Check the result with `claude plugin validate ./plugin`.

## The IRS PDF

```bash
.venv/bin/python -m arcatax.pdf_filler --download   # blank form → templates/irs_blank/f1040_2026.pdf
.venv/bin/python -m arcatax.pdf_filler --inspect    # list real field names + tooltips
```

IRS rewrites internal field ids every year, and its forms are XFA hybrids whose field descriptions
(`"1a. Total amount from Form(s) W-2..."`) live in the XFA template. The field map therefore matches on those
descriptions unless you pin an exact `field`. It was checked against the IRS's **2026** Form 1040 on 2026-12-19, and every mapped line was found.
**ArcaTax refuses to fill a form from the wrong year** (it reports why instead of writing 2026 numbers onto 2025
lines). The blank 2026 form is not bundled yet, so a PDF export needs the download above. If the IRS revises the form, run
`--inspect`, check the `keys_unmatched` list that `export_filing_packet`
returns, and adjust `rules/2026/f1040_field_map.json` if lines were renumbered.
Name, SSN, address and signature are intentionally left blank.

`export_filing_packet` also fills Schedules 1, 1-A, 2, 3, A, B, C, D, E, EIC, SE and 8812 and Forms 2441, 4562, 5329, 7203, 8582, 8863, 8880, 8889, 8949, 8959, 8960, 8962, 8995 and 8995-A when the return needs them. A schedule whose lines do not add
up to the Form 1040 is left unfilled, with the reason. Their blank forms are downloaded from irs.gov only with your OK.
ArcaTax does not e-file yet. E-filing is not available yet: it is pending IRS approval of Accuarion as a transmitter, with no date. For now, use IRS Free File, commercial software, or a preparer.

## Modelling notes and known gaps

- Single-year (2026), federal only. Filing status MFS assumes you lived with your spouse (no passive allowance).
- QBI: per-business W-2 wage/UBIA limits, SSTB phase-out, loss netting, REIT/PTP dividends, $400 minimum.
  Home-office, SE-deduction and retirement adjustments are allocated to businesses pro rata.
- Passive losses: simplified Form 8582 ($25k allowance with phase-out); enter suspended amounts from earlier years; this year's are reported for next year.
- S-corp K-1: ordinary loss and distribution limits apply only if `stock_basis_start_of_year` is supplied.
- Partnership K-1: losses and distributions are limited only if the partner's own basis is supplied. At-risk limits (Form 6198)
  is not computed.
- Form 1065: calendar years and individual US partners only. Special allocations, section 754, partners' health insurance and
  business property sales are refused. A change of shares is prorated by day, and only with a written agreement.
- Capital gains: 0/15/20% only (no 25%/28% collectibles or unrecaptured §1250 rates).
- Itemized: SALT cap with high-income phase-down, 7.5% medical floor, 0.5% charity floor; the 37%-bracket
  limitation is flagged, not computed.
- Schedule 3-A (required with the Additional Child Tax Credit) is not completed; line 32b is assumed to be zero, with a warning.
- Excess Social Security withholding is credited when two or more employers together pass the wage base.
- Not computed: AMT (screened and flagged only), kiddie tax (flagged only), energy credits, Form 1116 (foreign tax credit over $300, $600 joint), the Social Security lump-sum election,
  and the annualized method for the estimated-tax penalty. Forms 4868, 1040-V, the January 2027 1040-ES voucher and 1040-X (from the IRS draft) are filled with amounts only.
- State returns are drafts, for full-year residents of the states and DC. Many 2026 state figures are not final. Only New Jersey
  (Form NJ-1040) and Georgia (Form 500) forms are filled, totals only, stamped NOT FOR FILING. Part-year, nonresident and business state returns are not computed.

## Layout

```
rules/2026/        IRS parameters + PDF field map
src/arcatax/core/      paths, privacy, datastore, pdf_filler, tool_schema (shared)
src/arcatax/personal/  schema, engine, intake, filing_guide, txf_exporter, mcp_server (Form 1040)
src/arcatax/business/  schema, engine_1120s, engine_1065, efile_screen, filing guides, PDF filling, mcp_server
skills/            tax-interview/SKILL.md, business-interview/SKILL.md
plugin/            the Claude plugin; src/ and skills/ in it are generated copies
templates/irs_blank/  blank IRS forms you download (git-ignored)
tests/             hand-checked 2026 scenarios
user_data/ returns/ tax_docs/   YOUR data (git-ignored)
business_data/ business_returns/ business_docs/   YOUR business data (git-ignored)
```

## License

See [LICENSE](LICENSE).
