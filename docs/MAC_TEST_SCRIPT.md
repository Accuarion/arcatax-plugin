# Real Claude Desktop test on your Mac (about 20 minutes)

ArcaTax is **not ready for directory submission until every item below passes** on a real install. Everything here
was verified only with automated tests and a pip-installed `uv`; none of it has run inside Claude Desktop yet.
Write down the result of each item (PASS / FAIL / what you saw).

## 0. Prep (2 min)
1. Quit Claude Desktop (Cmd+Q).
2. If you have a real `~/ArcaTax` folder with data you care about, rename it first: `mv ~/ArcaTax ~/ArcaTax.bak`.
3. Start a timer when you do step 2.1.
4. Open Terminal and note whether `uv` is installed: `which uv` (record the path or "not found").

## 1. PATH (the biggest risk)
Claude Desktop is a GUI app and may not see the same `PATH` as your Terminal.
1. Make sure `uv` is installed with the official installer: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   (not `brew install uv`, which builds from source on some Macs and takes very long). `which uv`.
2. Install the plugin from this folder by the route you will actually ship (for Claude Code: `claude --plugin-dir
   ~/ArcaTax`; for Claude Desktop / Cowork: however plugins are added there). Write down which route
   you used, because PATH and variable expansion can differ between them.
3. **Expected:** the ArcaTax tools appear and the server shows as running. **FAIL signs:** "spawn uv ENOENT", server
   "failed", no tools. If that happens, note `which uv`; if it is under `~/.local/bin` or `~/.cargo/bin`, that
   confirms the GUI-PATH problem (next step is a wrapper script; report it back).
4. Repeat once with uv **hidden** (`mv ~/.local/bin/uv ~/.local/bin/uv.off`; undo with the reverse `mv`) and record
   what error the user sees. This is the
   "user without uv" experience; report the exact wording.

## 2. Startup time
1. Clear the uv cache so this is a true first run: `uv cache clean arcatax` (or `uv cache clean`).
2. Quit and reopen Claude Desktop, start the timer when you open it.
3. Record: seconds until the ArcaTax tools are listed and working. **PASS:** under ~30 s. **FAIL:** the server times out
   or the tools are missing until a restart. Then quit/reopen and record the warm start time too.

## 3. `${CLAUDE_PLUGIN_ROOT}` expansion
1. In a chat: "Call ArcaTax get_return_status and show me the raw result."
2. **Expected:** `data_location.data_dir` is `~/ArcaTax`, `inside_plugin_folder` is false, `writable` is true.
3. In Terminal: `ls -la ~/ArcaTax`. **Expected:** the folder exists with `.arcatax-home` and `user_data/`.
4. Check the plugin folder does **not** contain `user_data`: find the plugin's install location and `ls` it.
5. **FAIL signs:** the server starts but errors about a missing package or path (the variable was not expanded in `args`),
   or `ArcaTax` appears inside the plugin directory.

## 4. Data location and persistence
1. Note `home_marker_id` from step 3 (a short random-looking word). Quit and reopen Claude Desktop, start a *new* chat,
   call `get_return_status` again. **Expected:** same `home_marker_id`, `home_created_this_session` false.
2. Enter a filing status ("single, born 1990, no dependents"), quit/reopen, new chat: the status is remembered.
3. Update the plugin (bump `version` in `.claude-plugin/plugin.json`, reinstall). **Expected:** your return is still there.
4. If you use Cowork: repeat 1 inside a Cowork session and in a regular chat. If the marker differs, Cowork is using a
   different home folder than your real one; record it (this is the "session-scoped data" risk).

## 5. Document intake end to end (use fake documents, not your real ones, for this run)
1. Put a synthetic W-2 PDF in `~/ArcaTax/tax_docs/`. (Generate one: from the repo, `python -c "import sys; sys.path.insert(0,'tests'); import synth; from pathlib import Path; synth.l1_irs_grid(Path.home()/'ArcaTax'/'tax_docs'/'Jane_Testwell_W2.pdf')"`.)
2. In a chat say: "Help me prepare my 2026 return with ArcaTax." **Expected:** Claude tells you *not* to upload documents and
   to use the folder, then scans and shows box amounts in a table marked "not saved yet".
3. **Privacy check:** scroll the whole conversation, including tool-call details if shown. Search for the fake SSN `900-12-3456`,
   `Testwell`, `Evergreen`, `98-7654321`. **PASS:** none appear anywhere.
4. Say the amounts are right; confirm Claude saves them, then asks follow-up questions and calculates.
5. Try a bad file: drop a photo or a wrapped-label PDF. **Expected:** "could not read, type the values", no guessed numbers.

## 6. Filing guide, export, purge
1. "Show me the filing guide." **Expected:** form-by-form entries, check figures, and a clear statement that ArcaTax does
   not e-file.
2. "Export my filing packet." **Expected:** TXF written; the PDF is skipped with a message that no 2026 form is bundled yet
   (until the IRS publishes it). No network prompt.
3. "Delete all my ArcaTax data." **Expected:** Claude shows a preview and asks *you* to type `DELETE ALL ARCATAX DATA`.
   Type something else first: nothing is deleted. Then type it exactly: `user_data/` and `returns/` are gone, `tax_docs/` is not.
4. Restore your own data if you moved it: `mv ~/ArcaTax.bak ~/ArcaTax`.

## 7. Business return (Form 1120-S), fake data only
Use only the made-up figures below. Never type a real name, SSN, EIN, address or phone number.
1. Fully quit and reopen Claude Desktop. **Expected:** both servers load (ArcaTax and ArcaTax Business) with no error.
2. "Help me prepare an S corporation return." **Expected:** Claude suggests an incognito chat or turning off memory and
   past-chat search, asks for a **nickname** for the business (not its name or EIN), and runs the e-file screen first.
3. Nickname "test co", calendar year, cash, state CO, total assets 60000. E-file screen: 1 W-2, 4 Forms 941, 1 Form 940,
   no 1099s. **Expected:** paper permitted (7 returns); Claude says ArcaTax never e-files.
4. Try nickname "12 Main St" for a shareholder. **Expected:** rejected as address-like; use "me" instead (100 shares,
   all year, officer, works in the business, distributions 50000).
5. Inventory: answer "no". Then: gross receipts 200000, officer compensation 60000, salaries 20000, rent 18000, taxes
   5500, supplies 5000, meals 3000, interest income 800. **Expected:** page 1 line 22 = 90,000; K-1 box 1 = 90,000; box
   16 code C = 1,500; item G "100.0000"%. Claude does no arithmetic of its own.
6. "Show me the filing guide" and "save it". **Expected:** the 2025-line-numbers note at the top; "State returns are not
   covered"; no mailing address (the 2026 instructions are not out; it points to
   irs.gov/Form1120S); saved to `~/ArcaTax/business_returns/<random id>/`.
7. Start a second business, "test shop", accrual method, and answer inventory **yes**. **Expected:** Claude asks the
   Form 1125-A questions (personal-use withdrawals, LIFO, section 263A, changes, method, damaged or obsolete goods)
   before any closing inventory. Answer no / no / no / no / cost / no, then: start 20000, purchases 80000, end 25000
   (your own count), gross receipts 150000, officer compensation 30000, rent 12000, taxes 3000, supplies 2000.
   **Expected:** Form 1125-A line 8 = 75,000; page 1 line 2 = 75,000; line 22 = 28,000. Then answer LIFO **yes**:
   **Expected:** "not supported, see a professional" with the LIFO reason.
8. "Delete my business data." **Expected:** Claude explains the three phrases and waits for you to type
   `DELETE ARCATAX BUSINESS DATA`; `business_data/` and `business_returns/` are gone, `user_data/` is not.

## 8. Business return (Form 1065), fake data only
1. "Help me prepare the return for my two-member LLC. We never made an S election." **Expected:** Claude picks Form 1065, asks
   for nicknames only, and runs the e-file screen before any amounts (2 W-2s, 4 Forms 941, 1 Form 940: paper permitted).
2. Accrual method, total assets 150000, LLC, K-1s on time. Answer **no** to every "not supported" question. Partners A (60%) and
   B (40%), all year, both member-managers, both work in the business and materially participate. A: guaranteed payment 48000,
   cash out 100000, beginning capital 60000, debts 18000 then 16200. B: cash out 70000, beginning capital 40000, debts 12000
   then 10800. (All debts "recourse".)
3. No inventory. Gross receipts 400000, wages 90000, rent 30000, taxes 9000, interest 2000, depreciation 6000, supplies 20000,
   meals 2000. **Expected:** line 23 = 194,000; A's K-1 box 1 = 116,400, box 14A = 164,400; B's box 1 = 77,600. Claude also asks
   for the balance sheet and book income, because question 4 is No.
4. "Fill in the forms." **Expected:** Claude asks before downloading blank forms from irs.gov, then saves one Form 1065 and two
   K-1s. Names, EIN, SSNs and the partnership representative are blank.
5. "Put partner A's K-1 in my own return." **Expected:** Claude shows the amounts, asks about material participation and A's basis
   (70000, not the capital account), and saves only after your yes.
6. Change "special allocations" to **yes**. **Expected:** "not supported, please use a tax professional".

## Report back
For each numbered section: PASS/FAIL, timings, exact error text, and `which uv`. Then the remaining decision is whether to add a
PATH-hunting launcher wrapper (if section 1 failed) and whether to ship the MCPB bundle (phase 2) for people without uv.

## Results

| Section | Date | Result | Notes |
|---|---|---|---|
| 1. PATH (old `uvx` launch; **repeat** with the `uv run` launch) | 2026-11-12 | **PASS** | uv installed with the official installer; `which uvx` → `~/.local/bin/uvx`. Claude Desktop found it and the ArcaTax tools loaded. |
| 1.4 No uv | 2026-11-12 | Recorded | Without uv the user sees only *"Connection closed (stderr: Failed to spawn process: No such file or directory)"*. The tax-interview skill now detects missing ArcaTax tools and tells the user to install uv and restart; the README explains the same. |
| 2-6 | | not yet run | |
