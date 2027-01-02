# onenote — read-only OneNote

Lets your coding agent read your OneNote notebooks through Microsoft Graph, and never change them. It is supported in Claude Code and in GitHub Copilot CLI, on Linux and Windows. The skill is `onenote:reader`; the agent uses it when you mention OneNote or your notebooks.

## What you get

| | |
|---|---|
| **It can** | list notebooks, sections (with section groups) and pages; find pages by title; read a page or a whole section as text; download a page's attachments and images |
| **It can't** | write anything. Only the `Notes.Read` permission is requested, a token with more is refused, and the reader only sends GET requests to `graph.microsoft.com` |
| **Accounts** | one per machine: a personal Microsoft account, or a work or school account through your own app registration |
| **For other tools** | the same read commands as [MCP tools](docs/reference.md#mcp-tools), which a caller can bind as its OneNote reader |

## Quick start

The full guide, with what you should see at each step: **[docs/setup.md](docs/setup.md)**.

1. **Install the plugin**, in a terminal. It needs Python 3.9 or later ([prerequisites](docs/setup.md#prerequisites)).
   ```bash
   # Claude Code
   claude plugin marketplace add draitchbar/aitchbar-ai-tools
   claude plugin install onenote@aitchbar-ai-tools
   ```
   ```bash
   # Copilot CLI
   copilot plugin marketplace add draitchbar/aitchbar-ai-tools
   copilot plugin install onenote@aitchbar-ai-tools
   ```
   Then restart the client.
2. **Work or school account only:** [create an app registration and write `config.json`](docs/setup.md#2-work-or-school-account-only-register-an-app). A personal account needs neither.
3. **Sign in:** ask the agent *"check my OneNote status"* and follow what it shows, or [sign in yourself in a terminal](docs/setup.md#3-sign-in). Use the terminal for a work account.
4. **Check it:** ask *"list my OneNote sections"*.

## Use it

Ask in your own words:

- *"List the pages in Garden > Meetings."*
- *"Read the page about the greenhouse and summarise it."*
- *"Export the section Garden > Meetings, with its attachments."*
- *"Which OneNote pages have 'budget' in the title?"*

Every command and its options: [docs/reference.md](docs/reference.md).

**Limits**
- Ink drawings aren't exported, and embedded videos appear as links only.
- Search covers page titles only. To search the text, export the section and search its `page.txt` files.
- Only notebooks the account owns are listed, not ones shared from someone else's OneDrive.

## Session header

At the start of every session, in both clients, the plugin adds a short header to the context. It starts `OneNote reader (onenote plugin):`, names the `onenote:reader` skill to load before the first reader call and says how to run the reader from each shell. It isn't shown to you; to see it, ask *"quote the OneNote reader session header"*. The skill never guesses a path, so without this header it stops.

**The header says "no command offered":**

| Reason in the header | Do this |
|---|---|
| the onenote hook's Python is X.Y and it needs 3.9 or later | Install Python 3.9 or later ([prerequisites](docs/setup.md#prerequisites)) and restart the client |
| the plugin's folder path holds a quote or a control character | Install or clone the plugin to a folder whose path has none, and restart |
| the plugin's folder isn't on a drive-letter path (Windows) | Install or clone it below a drive letter, such as `C:/Users/<you>/...`, and restart |

**There is no header:**

| Cause | Do this |
|---|---|
| Hooks are off (`disableAllHooks`, a Claude Code setting) | Turn them on and restart |
| You are in a Claude Code subagent, which may get no header | Ask in the main session |
| The hook found no Python 3.9 or later (`python`, `python3` or `py -3`; Copilot CLI on Windows: `py -3` only) | See the [prerequisites](docs/setup.md#prerequisites) |

What the lines look like on each system: [reference](docs/reference.md#the-session-headers-lines).

## How your sign-in is protected

The refresh token is kept in `token.json` in the state folder, never in the plugin folder or a git repository:

| System | Location | Protection |
|---|---|---|
| Windows | `%LOCALAPPDATA%\onenote-graph\token.json` | Encrypted with DPAPI for your Windows user; only your user has access to the folder |
| Linux, macOS | `~/.config/onenote-graph/token.json` (or under `$XDG_CONFIG_HOME`) | Folder `700`, file `600`. **Not encrypted**: it relies on your disk encryption |

It is never printed, except by [`export-refresh`](docs/cloud.md#get-the-token-export-refresh). `%LOCALAPPDATA%` doesn't roam, so each Windows machine signs in separately. A plaintext token file from the earlier PowerShell reader is encrypted the first time it is used.

**What this doesn't stop.** A program running as you, Claude Code and Copilot CLI included, can run the reader, and on Windows can ask DPAPI to decrypt the file just as the reader does. Encryption protects backups, copies of the folder and stray reads. What limits the damage:

- the token can only read notes (`Notes.Read`, checked on every use);
- the reader only sends GET requests, only to `graph.microsoft.com`;
- the client asks before any command you haven't approved. Sign-in always asks; Copilot CLI asks for every shell call, and before it uses an MCP tool unless the tool is allowed;
- you can [revoke access](docs/setup.md#sign-out-and-remove) at any time.

The rules in [setup step 5](docs/setup.md#5-set-permissions-recommended) keep Claude from reading the token folder by accident. They aren't a security boundary.

## Cloud environments

To run the reader where nothing is signed in, such as a cloud environment, put a refresh token in the environment's secret: [docs/cloud.md](docs/cloud.md). Not yet live-checked.

## What was tested

| | Personal account | Work account |
|---|---|---|
| Linux | Verified live: browser and device-code sign-in, `status`, `sections`, `pages` | Not yet verified live |
| Windows 10/11 (Git Bash) | Verified live: browser sign-in, DPAPI-encrypted token, token refresh, all read commands incl. `section-export` and `files` | Not yet verified live (waiting for admin consent in the test tenant); the scope check's refusal of a broader token is verified |
| macOS | Should work (same code path as Linux), not tested | Not tested |
| Copilot CLI, Linux | Live run passed 2027-01-01, signed out: the skill's `status` call and the [MCP tools](docs/reference.md#mcp-tools) | Not claimed yet |
| Copilot CLI, Windows | Live run passed 2026-12-24, signed out: the skill's `status` call and the [MCP tools](docs/reference.md#mcp-tools) | Not claimed yet |

- **Scripted live run** ([docs/live-tests.md](../../docs/live-tests.md), signed out): Claude Code and Copilot CLI, Windows, passed 2026-12-24; Linux, passed 2027-01-02 (Copilot CLI 2027-01-01).
- **Automated tests** cover all of it against a fake Graph, on Linux and Windows.
- **Not yet verified live:** sections with more than 100 pages, and byte-identity of `page.txt` with the earlier reader on real pages (the format is pinned by tests).

## Documentation

| Read | For |
|---|---|
| [docs/setup.md](docs/setup.md) | Installing, signing in, permissions, updating, removing, and what to do when it fails |
| [docs/reference.md](docs/reference.md) | Commands, MCP tools, walk rows, the interface callers can rely on |
| [docs/cloud.md](docs/cloud.md) | Running it in a cloud environment |
