# onenote — read-only OneNote for Claude Code

Gives Claude Code read-only access to OneNote through Microsoft Graph. The skill is `onenote:reader`. The agent uses it
when you mention OneNote or your notebooks, and wiki source contracts use it as their OneNote reader. Both clients get a session header that tells the skill how to call the reader ([Session header](#session-header)). GitHub Copilot CLI support is being tested and not claimed yet.

What it can do: list notebooks, sections (including section groups) and pages, find pages by title, read a page or a
whole section as text, and download a page's attachments and images.

What it can't do: write anything. Only the `Notes.Read` permission is requested, any token with more is refused, and
the reader only sends HTTP GET requests to `graph.microsoft.com`.

| | Personal account | Work account |
|---|---|---|
| Linux | Verified live: browser and device-code sign-in, `status`, `sections`, `pages` | Not yet verified live |
| Windows 10/11 (Git Bash) | Verified live: browser sign-in, DPAPI-encrypted token, token refresh, all read commands incl. `section-export` and `files` | Not yet verified live (waiting for admin consent in the test tenant); the scope check's refusal of a broader token is verified |
| macOS | Should work (same code path as Linux), not tested | Not tested |
| Copilot CLI, Linux | Not claimed yet: the scripted live run passed (1.0.117 and 1.0.124, both install routes: skill offered, offline `status` through the header's line, the skill stops without a header); the by-hand checks are pending | Not claimed yet |
| Copilot CLI, Windows | Not claimed yet: the live run is pending | Not claimed yet |

All of it is also covered by automated tests against a fake Graph, on Linux and Windows in CI. Not yet verified
live: sections with more than 100 pages, and byte-identity of `page.txt` with the earlier reader on real pages (the
format is pinned by tests).

---

## Setup

**[docs/setup.md](docs/setup.md)** walks through the setup on Windows and Linux, with a personal Microsoft account
or a work account (through your own read-only app registration), and has the troubleshooting table. In short:

- **Prerequisites:** Python 3.9+. Claude Code on Windows also needs Git Bash. Copilot CLI on Windows needs PowerShell 7.3+ and `py` (the python.org launcher); Windows PowerShell 5.1 isn't supported.
- **Install:** from GitHub, in Claude Code `/plugin marketplace add draitchbar/aitchbar-ai-tools` then `/plugin install onenote@aitchbar-ai-tools`; in Copilot CLI `copilot plugin marketplace add draitchbar/aitchbar-ai-tools` then `copilot plugin install onenote@aitchbar-ai-tools`. From a clone: [setup step 1](docs/setup.md#1-install-the-plugin). The root [README](../../README.md#install) has the same commands.
- **Account:** one per machine. A personal account needs no setup. A work account needs an app registration with only
  `Notes.Read`, and a `config.json` naming it.
- **Sign in:** ask the agent *"check my OneNote status"*, or sign in yourself in a terminal ([setup step 3](docs/setup.md#3-sign-in)).

## Session header

At the start of every session, in Claude Code and in Copilot CLI alike, the plugin adds one short header to the context. It starts `OneNote reader (onenote plugin):` and says how to run the reader from each shell. The skill writes that call `{onenote}` and finds it only in this header: Copilot CLI doesn't fill in the plugin's path in the skill text, so one header serves both clients. One SessionStart hook (`scripts/session_start.py`) writes it. The hook is fail-open: if it can't run, it prints nothing and the session goes on, but then there is no header and the skill stops.

| Where | Call lines in the header |
|---|---|
| Linux | `Run the reader from bash as: bash '<plugin folder>/scripts/onenote.sh'`, the quoting rule for bash (single quotes; a `'` inside one is written `'\''`), and the line to sign in yourself, in bash |
| Windows | the same bash line, for a bash tool (Claude Code's Bash tool, Git Bash), with `<plugin folder>` as a drive-letter path with forward slashes (`C:/Users/<you>/...`); and `Run the reader from PowerShell as: py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py'`, with its own quoting rule (single quotes; a `'` inside one is doubled), for PowerShell 7.3 or later (Copilot CLI's shell, Claude Code's PowerShell tool). Sign-in is the PowerShell line, in PowerShell 7 |

On Windows, Copilot CLI has only PowerShell, so it uses the PowerShell line; Claude Code prefers its Bash tool and the bash line. Never run the bash line from PowerShell or the other way round.

### When the header says "no command offered"

The skill stops and shows the reason. What to do:

| Reason in the header | What to do |
|---|---|
| the onenote hook's Python is X.Y and it needs 3.9 or later | install Python 3.9 or later ([prerequisites](docs/setup.md#prerequisites)), restart the client |
| the plugin's folder path holds a quote or a control character | install or clone the plugin to a folder whose path has none, restart |
| the plugin's folder isn't on a drive-letter path (Windows) | install or clone it below a drive letter such as `C:/Users/<you>/...`, restart |

### Troubleshooting: no header, no reader

The skill never guesses a path, so with no header it stops:
- **Hooks disabled** (`disableAllHooks`, a Claude Code setting): no SessionStart hook runs, so there is no header. Turn hooks back on and restart.
- **A Claude Code subagent** may get no SessionStart context, so the skill stops there. Ask in the main session.
- **No Python 3.9 or later** that the hook can start (`python`, `python3` or `py -3`; Copilot CLI on Windows: `py -3` only): the hook prints nothing. See the [prerequisites](docs/setup.md#prerequisites).
- **A plugin path the hook refuses** gives "no command offered" (table above), not silence.

More in the [setup guide's troubleshooting](docs/setup.md#troubleshooting).

## Where the sign-in is stored, and what protects it

The refresh token is cached in `token.json` in the state folder:

| OS | Location | Protection |
|---|---|---|
| Windows | `%LOCALAPPDATA%\onenote-graph\token.json` | Encrypted with DPAPI for your Windows user; the folder's inherited permissions are removed and only your user has access |
| Linux / macOS | `~/.config/onenote-graph/token.json` (or under `$XDG_CONFIG_HOME`) | Folder `700`, file `600`. **Not encrypted**: it relies on your disk encryption |

It's never printed, never stored in the plugin folder, and never in any git repository. `%LOCALAPPDATA%` doesn't
roam between Windows machines, so each machine signs in separately. A plaintext token file from the earlier
PowerShell reader is encrypted the first time it's used.

**The threat model, honestly.** Nothing stored on disk stops a program running as you, Claude Code and Copilot CLI included: it can run
the reader, and on Windows it can ask DPAPI to decrypt the file just as the reader does. Encryption protects backups,
copies of the folder and stray reads, not a process running as you. The controls that matter are:

- the token can only read notes (`Notes.Read`, checked on every use),
- the reader only sends GET requests, only to `graph.microsoft.com`,
- the client asks before any command that isn't approved (sign-in always asks; Copilot CLI asks for every call, [setup step 5](docs/setup.md#5-permissions-recommended)),
- you can revoke access at any time (below).

The `deny` rules in [setup step 5](docs/setup.md#5-permissions-recommended), which also pre-approve the read
commands, keep Claude from reading the token folder by accident; they aren't a security boundary.

## Commands

All print compact JSON. Times are UTC, `YYYY-MM-DDTHH:MM:SSZ`.

| Command | Purpose |
|---|---|
| `status` | Account kind, signed in?, granted scopes, `write` (must be `false`), notebook count |
| `notebooks` | All notebooks |
| `sections [--notebook <id>]` | Sections with their path (`Notebook > Group > … > Section`) and modified time |
| `pages --section "<path>"` / `pages --id <id>` `[--top <n>]` | Every page of a section, oldest first, with created and modified times |
| `recent [--top 20]` | Most recently modified pages |
| `search --query "<text>"` | Pages whose **title** contains the text (no server-side full-text search) |
| `page --id <id> --out-dir <dir> [--no-attachments] [--no-images]` | One page: `page.txt`, `page.html`, `files/`, `metadata.json` |
| `section-export --section "<path>" --out-dir <dir> [--no-attachments] [--no-images]` | Every page of a section |
| `files --id <id> --out-dir <dir>` | Only a page's attachments and images |
| `signin --browser [--timeout <s>]` / `signin --device [--start \| --wait]` | Sign in |
| `signout` | Delete the cached sign-in |

Every read is fresh: Graph keeps a personal account's page modified time at the created time even after edits, so
nothing is skipped as unchanged. `page.txt` keeps the text format of the earlier reader (pinned by a test), so wiki
snapshots stay comparable. Attachments and images are only downloaded from OneNote resource links on
`graph.microsoft.com`; anything else is listed as skipped.

### `ONENOTE_ACCESS_TOKEN` (automation)

If this environment variable is set, the reader uses it as the bearer token: no sign-in, no token file, no refresh.
The token must be a JWT whose `scp` passes the same scope check, issued to the app and tenant in `config.json` with
Microsoft Graph as its audience, and requests stay GET-only. A personal account's access token is opaque (not a
JWT), so it is refused: the variable works with **work accounts only**, and the machine (or CI job) needs the work
`config.json`. It's meant for a CI job (e.g. GitHub Actions) in which an earlier step redeems a refresh token. The reader never prints it.

## Sign out / revoke

- On this machine: ask the agent to sign out of OneNote, or in your own terminal run `bash '<plugin folder>/scripts/onenote.sh' signout` (on Windows in PowerShell 7: `py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' signout`).
- Personal account: remove **"Microsoft Graph Command Line Tools"** at <https://account.live.com/consent/Manage>.
- Work account: sign out of the app's sessions at <https://mysignins.microsoft.com>, or have an admin remove the
  app's consent (or delete the app registration).

## Troubleshooting

See [docs/setup.md](docs/setup.md#troubleshooting).

## Limits

Ink drawings aren't exported, embedded videos appear as links only, and there's no server-side full-text
search (export a section and search the `page.txt` files).
