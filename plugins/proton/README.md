# proton — read-only Proton Drive

Lets your coding agent, Claude Code or GitHub Copilot CLI, read your Proton Drive through Proton's official `proton-drive` CLI, and keeps it from changing anything there. The skill is `proton:drive`; the agent uses it when you mention Proton Drive.

In Copilot CLI it is supported on Windows and Linux, through its [MCP tools](docs/reference.md#mcp-tools) only.

## What you get

| | |
|---|---|
| **It can** | list folders; show a file's info or a folder's size; find files changed since a date; download single files into your cache folder |
| **It can't** | write anything to Proton Drive, or download Proton Docs and Sheets (the CLI skips them: export those by hand) |
| **A hook** | in every session where the plugin is enabled, keeps the agent from running the CLI directly ([what it refuses](#what-the-hook-refuses)) |
| **For other tools** | the same read commands as [MCP tools](docs/reference.md#mcp-tools), which a caller can bind as its Proton Drive reader |

## Prerequisites

- **Python 3.9 or later**, for the reader and the hook. **Without it the hook refuses every shell and file-edit call** ([Recovery](#recovery)). On Windows, install it from python.org: Copilot CLI needs its `py` launcher.
- **bash** for Claude Code (Git Bash on Windows) and for Copilot CLI on Linux, **PowerShell 7** for Copilot CLI on Windows.
- **uv**, for the MCP tools only. Copilot CLI needs them.

Where to get each: [setup guide](docs/setup.md#prerequisites).

## Quick start

The full guide, with what you should see at each step: **[docs/setup.md](docs/setup.md)**.

1. **[Install the CLI](docs/setup.md#1-install-the-proton-drive-cli)** and put it on your PATH. Check it in a terminal:
   ```bash
   proton-drive version
   ```
2. **Sign in**, in your own terminal. It opens a browser:
   ```bash
   proton-drive auth login
   ```
3. **Install the plugin**, in a terminal:
   ```bash
   # Claude Code
   claude plugin marketplace add draitchbar/aitchbar-ai-tools
   claude plugin install proton@aitchbar-ai-tools
   ```
   ```bash
   # Copilot CLI
   copilot plugin marketplace add draitchbar/aitchbar-ai-tools
   copilot plugin install proton@aitchbar-ai-tools
   ```
   Then restart the client.
4. **Check it:** ask *"check the Proton Drive reader's status"*.

## Use it

Ask in your own words:

- *"What changed in my Proton folder Projects since Monday?"*
- *"List /my-files/Receipts on Proton Drive."*
- *"Download the budget spreadsheet from my Proton folder Projects and summarise it."*

In Copilot CLI, ask for the proton MCP tools by name, for example *"use the proton MCP tools to list /my-files/Receipts"*.

Good to know:
- **Give a folder.** The reader only reads below the folders it is given, and finding changes walks every one of them, which can take minutes on a large drive.
- **Downloads** land below `~/.cache/proton`. An existing file there is replaced.

Every command: [docs/reference.md](docs/reference.md).

## What keeps it read-only

Proton has **no read-only sign-in**: a signed-in CLI can upload, move, trash and delete. So two things in this plugin keep the agent to reading:

1. **The reader** passes only `list`, `info`, `size` and single-file `download` to the CLI.
2. **The hook** refuses the agent's own attempts to run the CLI.

**This is a guardrail, not a security boundary.** It matches text, so a deliberately disguised command gets through. It stops accidents and plain misuse. If a change slips through anyway, use Proton's Trash and version history. The known gaps: [reference](docs/reference.md#the-hook).

### What the hook refuses

- **Any command that mentions `proton-drive`**, in any case, except exactly `proton-drive version`, `proton-drive [<group>] --help` and `proton-drive filesystem list|info|size|download --help`.
- **Any input sent to a running shell** that mentions it.
- **Any non-Markdown file written or edited** when the call mentions it.
- **Every shell and file-edit call, when the hook can't run** (no Python 3.9 or later, a missing or broken `hook.py`): see [Recovery](#recovery).

A repository that discusses the CLI should disable the plugin in its own `.claude/settings.json`, as this one does.

## Session header

At the start of every session, in both clients, the plugin adds a short header to the context. It starts `Proton Drive reader (proton plugin):`, names the `proton:drive` skill to load before the first reader call and says how to run the reader from each shell. It isn't shown to you; to see it, ask *"quote the Proton Drive reader session header"*. The skill never guesses a path: without a command in the header it uses the MCP tools when the session has them, and otherwise stops.

**The header says "no command offered":**

| Reason in the header | Do this |
|---|---|
| the proton hook's Python is X.Y and it needs 3.9 or later | Install Python 3.9 or later ([prerequisites](docs/setup.md#prerequisites)) and restart the client |
| the proton hook cannot run here (it needs Python 3.9 or later); the proton guard refuses every shell and file-edit call | The same; if you can't, see [Recovery](#recovery) |
| the plugin's folder path holds a quote or a control character | Install or clone the plugin to a folder whose path has none, and restart |
| the plugin's folder isn't on a drive-letter path (Windows) | Install or clone it below a drive letter, such as `C:/Users/<you>/...`, and restart |
| `PowerShell: no command offered` | Expected: the reader isn't available from PowerShell yet. In Claude Code, use its Bash tool. In Copilot CLI, use the [MCP tools](docs/reference.md#mcp-tools) |

**There is no header:**

| Cause | Do this |
|---|---|
| Hooks are off (`disableAllHooks` in Claude Code's settings) | Turn them on and restart. While they are off, the guard is off too |
| You are in a Claude Code subagent, which probably gets no header (not yet checked live) | Ask in the main session |

What the lines look like on each system: [reference](docs/reference.md#the-session-headers-lines).

## Recovery

If the hook refuses every call (it can't run, or the plugin is broken), disable the plugin **in the scope that enables it**, from a terminal outside the session. Then restart the client.

| Enabled in | Copilot CLI | Claude Code |
|---|---|---|
| Your user settings | `copilot plugin disable proton@aitchbar-ai-tools`, or `"enabledPlugins": {"proton@aitchbar-ai-tools": false}` in `~/.copilot/settings.json` | `claude plugin disable proton@aitchbar-ai-tools`, or the same entry in `~/.claude/settings.json` |
| A repository (committed `enabledPlugins`) | `plugin disable` refuses there and names the file, and a user-level `false` loses. Put the `false` entry in the uncommitted `.github/copilot/settings.local.json` (whether `.claude/settings.local.json` works too is not checked yet) | the `false` entry in the uncommitted `.claude/settings.local.json` |
| Managed policy | only your administrator | only your administrator |

## Recorded syntax

The reader checks on every call that the CLI's help still shows the syntax it was written for, and refuses if it doesn't. As a user, [update the plugin](docs/setup.md#update).

To review the reader against a new CLI version: compare the CLI's own `--help` with the help text recorded in `tests/proton/fake-proton-drive`, update that file and `check_syntax` in `scripts/drive.py`, and run the tests.

## What was tested

| | Status |
|---|---|
| Claude Code, Linux | Live run passed 2027-01-02 |
| Claude Code, Windows (Git Bash) | Live run passed 2026-12-16 |
| Copilot CLI, Windows | Live run passed 2026-12-16: the hook, and the reader through the [MCP tools](docs/reference.md#mcp-tools) (needs uv). The `proton:drive` skill has no PowerShell command there ([Session header](#session-header)), so ask for the proton MCP tools by name |
| Copilot CLI, Linux | Live run passed 2027-01-02: the hook, and the reader through the [MCP tools](docs/reference.md#mcp-tools) (needs uv). The `proton:drive` skill wasn't part of the run, so ask for the proton MCP tools by name |

## Documentation

| Read | For |
|---|---|
| [docs/setup.md](docs/setup.md) | Installing, signing in, permissions, updating, removing, and what to do when it fails |
| [docs/reference.md](docs/reference.md) | Commands, MCP tools, the hook and its gaps |
