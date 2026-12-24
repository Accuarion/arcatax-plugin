---
name: setup
description: Set up ArcaTax when its tools are missing or will not start (for example "Failed to spawn process", "Connection closed" or "uv not found"), or when the user asks to install or set up ArcaTax. Checks for uv, installs it only with the user's permission, and confirms the server runs.
---

# Set up ArcaTax

ArcaTax is a program on the user's own computer. It is started by `uv`, a small launcher made by Astral, and needs
Python 3.11 to 3.14, which `uv` can fetch. This skill gets both in place. It needs no ArcaTax tools.

Use plain words. The user may never have opened a terminal. Do not interview them or do any tax math until the
tools work.

## 1. Is anything wrong?

If `get_return_status` or `get_business_status` answers, ArcaTax is running. Say so and stop.

## 2. Can your shell reach the user's computer?

- **Claude Code** runs commands on the user's computer. Go to step 3.
- **Cowork** runs your commands in a separate virtual machine, not on the user's computer, even when a folder is
  connected. Installing there does nothing, so never do it. A Linux shell for a user on a Mac or Windows PC is the
  sign. Go to "If you cannot run commands on their computer".
- **No shell at all** (ordinary chat, web, phone): say the ArcaTax plugin needs Claude Code or Cowork on a computer.

## 3. Look before installing

Run these checks. They change nothing.

| | Mac or Linux | Windows (PowerShell) |
|---|---|---|
| Is uv there? | `command -v uv \|\| ls ~/.local/bin/uv` | `where.exe uv; Test-Path "$HOME\.local\bin\uv.exe"` |
| Is a usable Python there? | `<uv> python find --system --no-project ">=3.11,<3.15"` | the same |

`<uv>` is the full path you found. If your shell on Windows is bash, run the Windows commands through
`powershell -NoProfile -Command '...'`.

## 4. Ask, then install only what is missing

Show the exact commands you are about to run, say what each does, and wait for a clear yes. For example:

> ArcaTax needs a small free program called **uv**, from a company called Astral. I can install it with Astral's
> official installer, which downloads uv and puts it in a folder in your user account. No administrator password is
> needed. Then uv downloads Python, which ArcaTax is written in. Neither step sends any of your tax information.
> Should I go ahead?

If they say no, stop. Give them the official page: https://docs.astral.sh/uv/getting-started/installation/

Use only these commands. Never install uv from another site, a mirror, or a different script.

- Mac or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
- Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- Python, only if step 3 found none: `<uv> python install 3.13`

Do not use Homebrew (on some Macs it builds uv from source, which can take a very long time) and do not use `sudo`.
If a command fails, show the error as it is and stop. Do not try other ways to install.

## 5. Confirm the server runs

This starts ArcaTax once, the same way Claude does, and closes it at once. It also downloads the packages listed in
the plugin's lockfile, so the next start is quick. The plugin folder is `${CLAUDE_PLUGIN_ROOT}`.

Mac or Linux:

```
<uv> run --directory "${CLAUDE_PLUGIN_ROOT}" --project "${CLAUDE_PLUGIN_ROOT}" --frozen --isolated --no-dev --no-build --no-config --no-python-downloads "${CLAUDE_PLUGIN_ROOT}/server.py" < /dev/null
```

Windows (PowerShell): the same line, starting with `$null | & "<uv>"` and without `< /dev/null`.

It worked if the command ends with no error. Download progress is normal. If it fails, show the error and stop.

## 6. Restart

Claude only looks for new programs when it starts. Tell the user:

- **Claude Code:** type `/exit`, close the terminal window, open a new one and start `claude` again.
- **Desktop app:** quit it completely (Mac: Cmd+Q; Windows: right-click the icon near the clock, then Quit) and
  open it again.

Then ask them to say "set up ArcaTax" once more, so you can check the tools answer (step 1). Do not say ArcaTax
is ready until a tool has answered. If it still does not after the restart, say so, and ask them to check that the
plugin is enabled.

## If you cannot run commands on their computer

Say plainly that you cannot install it for them here, and that it takes one copy and paste, once:

1. Open the terminal. **Mac:** press Cmd+Space, type `Terminal`, press Return. **Windows:** press the Windows key,
   type `PowerShell`, press Enter.
2. Paste this and press Return (give only the line for their computer):
   - Mac: `curl -LsSf https://astral.sh/uv/install.sh | sh && ~/.local/bin/uv python install 3.13`
   - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"; & "$HOME\.local\bin\uv.exe" python install 3.13`
3. When it finishes, quit Claude completely, open it again, and say "set up ArcaTax".
