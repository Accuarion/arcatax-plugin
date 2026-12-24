# Data handling (for users and for directory review)

## In one paragraph
The tax engine and your files stay on your computer. Claude sees only the numbers we discuss, never your name, SSN,
address or employer IDs, unless you type them into the chat yourself. ArcaTax has no accounts, no servers, no
telemetry and no analytics.

## What is stored, where, for how long
| Data | Location (your computer) | Contents | Retention |
|---|---|---|---|
| The return | `~/ArcaTax/user_data/return_2026.json` | Amounts you entered or confirmed, nicknames you chose, birth years, filing status, and your optional yes/no answers about last year and checklist marks (these only decide which checklist items appear; they never change a number). **No SSN, name, address, EIN or account numbers.** | Until you delete it |
| Snapshots | `~/ArcaTax/user_data/backups/` | Up to 10 earlier copies of the return (at most one per 5 minutes) | Rotated automatically; deleted with the return |
| Pending extractions | `~/ArcaTax/user_data/pending/` | Box amounts read from a document, awaiting your confirmation | Removed when you confirm or discard |
| Intake index | `~/ArcaTax/user_data/intake_index.json` | Maps an opaque document id to the file's path on your disk | Until you delete it. This is the only place a file name can appear, and it never leaves your computer |
| Exports | `~/ArcaTax/returns/` | Draft PDF (numbers only) and TXF file | Until you delete them |
| Your original documents | `~/ArcaTax/tax_docs/` (or the folder you choose) | Your own W-2s, 1099s | **You control these. ArcaTax only reads them and never deletes them** |

Business returns (Forms 1120-S and 1065, from the ArcaTax Business server) keep their data apart from the personal return:

| Data | Location (your computer) | Contents | Retention |
|---|---|---|---|
| Business returns | `~/ArcaTax/business_data/<random id>/return_2026.json` | Amounts, business, shareholder and partner nicknames, shares and dates, e-file screen answers. **No legal names, EINs, SSNs or addresses.** The folder name is a random id, never the nickname | Until you delete it |
| Finished K-1s | `~/ArcaTax/business_data/handoff/` | Each K-1 you confirmed on the business side: amounts, nicknames and fingerprints of the inputs, so the owner's Form 1040 can import it. Read by the personal return on this computer only | Until you delete the business data |
| Business snapshots | `~/ArcaTax/business_data/<random id>/backups/` | Up to 10 earlier copies (at most one per 5 minutes) | Rotated automatically; deleted with the business data |
| Business exports | `~/ArcaTax/business_returns/<random id>/` | The filing guide you chose to save (amounts, nicknames and form line labels only), and draft Form 1120-S, Form 1065 and K-1 PDFs (figures and checkboxes only) | Until you delete them |
| Your business documents | `~/ArcaTax/business_docs/` | Your own books and statements | **ArcaTax never deletes them** |

Files are written readable only by your user account where the operating system supports it. They are not encrypted by
ArcaTax; use full-disk encryption (FileVault / BitLocker) if the computer is shared or portable.

## Deleting everything
Ask Claude to delete your ArcaTax data. It will show what will be removed and wait until **you** type one of these
exact phrases:

| Phrase | Removes |
|---|---|
| `DELETE ARCATAX PERSONAL DATA` | `user_data/` (personal return, pending extractions, snapshots) and `returns/` (exports) |
| `DELETE ARCATAX BUSINESS DATA` | `business_data/` (business returns and snapshots) and `business_returns/` (business exports) |
| `DELETE ALL ARCATAX DATA` | All of the above |

None of them deletes your original documents (`tax_docs/`, `business_docs/`) or the program. This is ordinary file
deletion, not a forensic wipe. You can also delete the `~/ArcaTax` folder yourself at any time. Uninstalling the plugin
does not delete your data, because it lives in your home folder, not in the plugin.

## What Claude receives
- Tool results with box labels and amounts, filing status, the questions to ask next, and the computed return.
- Nicknames you give your employers (for example "day job"). Real employer names, names, addresses, SSNs and EINs are
  never read from your documents and are never put in a tool result.
- A final scrubber blocks identifier-shaped text (SSN/EIN/long digit runs/emails/phones) in every document-intake result
  and error, and file names are never shown.
- If a document cannot be read with certainty, ArcaTax returns no values and asks you to type them; it never guesses.

## What does NOT stay local
- **Anything you type or attach in the chat** goes to Anthropic under your account's terms. That is why ArcaTax tells you
  not to attach tax documents and reads them from a folder instead. If you type your SSN into the chat, Claude sees it.
- **Installing** ArcaTax downloads packages: from GitHub and PyPI when you install with `pip`, or from PyPI on the
  plugin's first launch, when `uv` fetches the versions pinned in its lockfile. This sends no tax data.
- **Blank IRS forms:** the 2026 Forms 1040, 1120-S and 1065 and the Schedules K-1 are not bundled with ArcaTax, so PDFs are
  skipped until you get the forms. A download of a blank form from `irs.gov` happens only if you explicitly ask
  for it, and it sends no tax data (it is a plain request for a public file).
- **Blank state forms:** where ArcaTax can fill a state's form (New Jersey and Georgia), and only if you ask, it
  downloads the blank from that state's own website and checks it is the exact file ArcaTax was tested with. No tax data
  is sent.

## Feedback you choose to send
If you ask, ArcaTax drafts an email to arcatax@accuarion.com. It adds only the ArcaTax version, tax year and operating
system to your description, and removes ID numbers, amounts, file paths and the nicknames saved on your returns. It
cannot spot every name, so read the draft first. Nothing is sent unless you send it, and Accuarion then receives your
email address and whatever the message says.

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

## Network summary
Runtime network calls with your data: **none**. Optional runtime call without your data: one explicit blank-form
download from `irs.gov`. Optional local OCR (`arcatax[ocr]`) runs on your computer.

## Limits to be honest about
ArcaTax is experimental software, not a tax professional, and does not e-file. See the README for what is not modelled.
