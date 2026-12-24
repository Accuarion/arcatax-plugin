# Installing ArcaTax (about 10 minutes)

ArcaTax runs **on your own computer**. Your tax documents and numbers are saved in a folder on your
machine (`ArcaTax` in your home folder) and the math is done by a program you install, not by an AI guess.
You need three things: **Python**, the **ArcaTax package**, and **Claude Desktop**.

> **Before you start:** ArcaTax is a free, open-source tool, not a CPA or tax advice. Have a qualified
> professional review anything before you file. The tax engine and your files stay on your computer. **Claude sees
> only the numbers we discuss, never your name, SSN, address or employer IDs, unless you type them into the chat
> yourself.** Anything you type or attach in the chat goes to Anthropic under your account's terms, so do not attach
> your tax documents (see below).

You will type three short commands. Where it says "terminal":

- **Mac:** open the **Terminal** app (press `Cmd + Space`, type *Terminal*, press Return).
- **Windows:** open **Command Prompt** (press the Windows key, type *cmd*, press Enter).

---

## Step 1. Install Python (skip if you already have version 3.11 or newer)

1. Go to **https://www.python.org/downloads/** and download the latest Python 3 installer.
2. Run it.
   - **Windows:** on the first screen, tick **"Add python.exe to PATH"** *before* clicking Install Now.
   - **Mac:** just click through the installer.
3. Check it worked. In a terminal type:

   | Mac | Windows |
   |---|---|
   | `python3 --version` | `py --version` |

   You should see `Python 3.11` or higher (3.12, 3.13, ...). If you see something lower, install the newer one.

## Step 2. Install ArcaTax

In a terminal:

| Mac | Windows |
|---|---|
| `python3 -m pip install https://github.com/Accuarion/arcatax-plugin/archive/refs/heads/main.zip` | `py -m pip install https://github.com/Accuarion/arcatax-plugin/archive/refs/heads/main.zip` |

Wait for "Successfully installed". (If you see an *"externally-managed-environment"* message on a Mac, use
`brew install pipx` then `pipx install https://github.com/Accuarion/arcatax-plugin/archive/refs/heads/main.zip` instead, and carry on to Step 3.)

## Step 3. Connect it to Claude Desktop

1. Install **Claude Desktop** from **https://claude.com/download** and open it once, if you haven't already.
2. In the terminal, run the setup tool:

   | Mac | Windows |
   |---|---|
   | `python3 -m arcatax.installer` | `py -m arcatax.installer` |

   (If you used pipx, just type `arcatax-setup`.)

   It finds Claude Desktop's settings, saves a backup copy, adds ArcaTax **without touching any other tools you
   have connected**, and creates your private `ArcaTax` folder. Want to preview first? Add `--dry-run` to the end.
3. **Fully quit Claude Desktop** (Mac: `Cmd + Q`; Windows: right-click its icon near the clock and choose Quit)
   and open it again.

## Start your tax interview

In a new Claude chat, say:

> Help me prepare my 2026 federal tax return with ArcaTax.

Claude will use the tax tools and walk you through it, asking about your filing status and then your documents
(W-2, 1099). **Don't upload or attach your documents to the chat.** Drop the PDFs into the `tax_docs` folder inside
your `ArcaTax` folder; ArcaTax reads them on your computer and Claude only sees the box amounts, which you check
against your paper copy before anything is saved. (Scans and photos, K-1s and brokerage 1099-Bs aren't read
automatically yet; you type those numbers in.) Every dollar figure
comes from the ArcaTax calculator; Claude is instructed never to do tax math itself. If Claude doesn't pick up the
procedure automatically, click the **+** in the chat box, choose the **ArcaTax** connector, and select the
**tax_interview** prompt.

Tip: if you don't see an ArcaTax tools icon after restarting, open Claude Desktop **Settings → Developer** to check
that `arcatax` shows as "running".

---

## Where your data lives

| What | Where |
|---|---|
| Your return as you build it | `~/ArcaTax/user_data/return_2026.json` (Windows: `C:\Users\<you>\ArcaTax\user_data\`) |
| Exported files (draft PDF, TXF) | `~/ArcaTax/returns/` |

These are plain files on your computer. Back them up like any financial record, and delete the folder when you're
done if you want them gone. Social Security numbers are never asked for or stored; you type those into the final
form yourself.

## Updating, removing, troubleshooting

- **Update:** run the Step 2 command again with `--force-reinstall` added at the end, then restart Claude Desktop.
- **Remove from Claude:** `python3 -m arcatax.installer --uninstall` (your tax data is kept).
- **"Claude Desktop does not seem to be installed":** open Claude Desktop once, then rerun Step 3.
- **"Not valid JSON":** Claude's settings file was hand-edited and has a typo. The tool deliberately changes nothing;
  fix the file it names (or restore the `.arcatax-backup-...` copy next to it) and rerun.
- **Nothing shows up in Claude:** make sure you *fully quit* and reopened it, and that you ran Step 3 with the same
  Python you used in Step 2.
- **No draft PDF:** ArcaTax needs the blank 2026 form. Export again and say yes when Claude asks to download it from
  irs.gov. A blank form for another year in your `ArcaTax` folder is ignored.

## Help and privacy

- **Questions and bugs:** [open an issue](https://github.com/Accuarion/arcatax-plugin/issues). Never put tax documents, names, SSNs or real amounts in an issue.
- **Security problems:** report them privately, as described in [SECURITY.md](https://github.com/Accuarion/arcatax-plugin/blob/main/SECURITY.md).
- **Privacy policy:** [docs/PRIVACY.md](https://github.com/Accuarion/arcatax-plugin/blob/main/docs/PRIVACY.md).
