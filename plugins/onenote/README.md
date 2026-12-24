# onenote — read-only OneNote for Claude Code

Gives Claude Code read-only access to OneNote through Microsoft Graph. The skill is `onenote:reader`. The agent uses it
when you mention OneNote or your notebooks, and other tools can bind it as their OneNote reader. Both clients get a session header that tells the skill how to call the reader ([Session header](#session-header)). It is also supported in GitHub Copilot CLI, on Linux and Windows.

What it can do: list notebooks, sections (including section groups) and pages, find pages by title, read a page or a
whole section as text, and download a page's attachments and images. The same read commands are also offered as MCP
tools ([MCP tools](#mcp-tools)).

What it can't do: write anything. Only the `Notes.Read` permission is requested, any token with more is refused, and
the reader only sends HTTP GET requests to `graph.microsoft.com`.

| | Personal account | Work account |
|---|---|---|
| Linux | Verified live: browser and device-code sign-in, `status`, `sections`, `pages` | Not yet verified live |
| Windows 10/11 (Git Bash) | Verified live: browser sign-in, DPAPI-encrypted token, token refresh, all read commands incl. `section-export` and `files` | Not yet verified live (waiting for admin consent in the test tenant); the scope check's refusal of a broader token is verified |
| macOS | Should work (same code path as Linux), not tested | Not tested |
| Copilot CLI, Linux | Live run passed 2026-12-13, and the [MCP tools](#mcp-tools)' own live run after it | Not claimed yet |
| Copilot CLI, Windows | Live run passed 2026-12-24, signed out: the skill's `status` call and the [MCP tools](#mcp-tools) | Not claimed yet |

Scripted live run ([docs/live-tests.md](../../docs/live-tests.md), signed out): Claude Code and Copilot CLI, Windows, passed 2026-12-24.

All of it is also covered by automated tests against a fake Graph, on Linux and Windows in CI. Not yet verified
live: sections with more than 100 pages, and byte-identity of `page.txt` with the earlier reader on real pages (the
format is pinned by tests).

---

## Setup

**[docs/setup.md](docs/setup.md)** walks through the setup on Windows and Linux, with a personal Microsoft account
or a work account (through your own read-only app registration), and has the troubleshooting table. In short:

- **Prerequisites:** Python 3.9+. Claude Code on Windows also needs Git Bash. Copilot CLI on Windows needs PowerShell 7.3+ and `py` (the python.org launcher); Windows PowerShell 5.1 isn't supported. The MCP tools also need [uv](docs/setup.md#prerequisites); the skill and the commands don't.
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

It's never printed (except by `export-refresh`, [below](#cloud-environments)), never stored in the plugin folder, and never in any git repository. `%LOCALAPPDATA%` doesn't
roam between Windows machines, so each machine signs in separately. A plaintext token file from the earlier
PowerShell reader is encrypted the first time it's used.

**The threat model, honestly.** Nothing stored on disk stops a program running as you, Claude Code and Copilot CLI included: it can run
the reader, and on Windows it can ask DPAPI to decrypt the file just as the reader does. Encryption protects backups,
copies of the folder and stray reads, not a process running as you. The controls that matter are:

- the token can only read notes (`Notes.Read`, checked on every use),
- the reader only sends GET requests, only to `graph.microsoft.com`,
- the client asks before any command that isn't approved (sign-in always asks; Copilot CLI asks for every shell call, [setup step 5](docs/setup.md#5-permissions-recommended), and before it uses an MCP tool unless the tool is allowed),
- you can revoke access at any time (below).

The `deny` rules in [setup step 5](docs/setup.md#5-permissions-recommended), which also pre-approve the read
commands, keep Claude from reading the token folder by accident; they aren't a security boundary.

## Commands

All print compact JSON. Times are UTC, `YYYY-MM-DDTHH:MM:SSZ`.

| Command | Purpose |
|---|---|
| `status` | Account kind, `source` of the token, signed in?, granted scopes, `write` (must be `false`), notebook count. `source` is `token file`, `ONENOTE_ACCESS_TOKEN` or `ONENOTE_REFRESH_TOKEN`; in the refresh mode `refreshMode` is `network-secret` or `value` ([Cloud environments](#cloud-environments)) |
| `notebooks` | All notebooks |
| `sections [--notebook <id>]` | Sections with their path (`Notebook > Group > … > Section`) and modified time |
| `pages --section "<path>"` / `pages --id <id>` `[--top <n>]` | Every page of a section, oldest first, with created and modified times |
| `recent [--top 20]` | Most recently modified pages |
| `search --query "<text>"` | Pages whose **title** contains the text (no server-side full-text search) |
| `page --id <id> --out-dir <dir> [--no-attachments] [--no-images] [--walk <file>]` | One page: `page.txt`, `page.html`, `files/`, `metadata.json` |
| `section-export --section "<path>" --out-dir <dir> [--no-attachments] [--no-images] [--walk <file>]` | Every page of a section |
| `files --id <id> --out-dir <dir>` | Only a page's attachments and images |
| `signin --browser [--timeout <s>]` / `signin --device [--start \| --wait]` | Sign in |
| `signout` | Delete the cached sign-in |
| `export-refresh` | In your own terminal only: print this sign-in's new refresh token (a secret) for a cloud environment ([Cloud environments](#cloud-environments)) |

Every read is fresh: Graph keeps a personal account's page modified time at the created time even after edits, so
nothing is skipped as unchanged. `page.txt` keeps the text format of the earlier reader (pinned by a test), so
snapshots of it stay comparable. Attachments and images are only downloaded from OneNote resource links on
`graph.microsoft.com`; anything else is listed as skipped.

### Walk rows (`--walk <file>`)

With `--walk <file>`, `page` and `section-export` append one row per page to that file, in the reader's own format, so
a caller can keep per-page state as hashes:

```
<page id> TAB <section path>/<page id> TAB sha256:<64 hex digits>
```

- **One line per page**, UTF-8, ending in LF. The file is opened in append mode: rows are added, never rewritten, and
  its folder is created. It is opened before anything is fetched, so an unwritable file is refused first. The
  commands print the same JSON with or without `--walk`.
- **Section path:** the section list's spelling (`Notebook > [Group > …] > Section`, as `sections` prints it, never the
  argument you passed), with `%` written `%25`, then `/` written `%2F`, then every C0 control character, U+007F, every C1 control
  character and U+2028/U+2029 written as its UTF-8 bytes in `%XX` form, so a row stays one line.
- **Hash:** SHA-256 of the page's `page.txt` text, UTF-8, with every character of a fixed set removed: U+0009 to
  U+000D, U+0020, U+0085, U+00A0, U+1680, U+2000 to U+200A, U+2028, U+2029, U+202F, U+205F and U+3000. These are the 25
  code points of Unicode's White_Space property (`NET_WS_CHARS` in `onenote.py`, the set the page text format trims),
  fixed, so the hash doesn't depend on the Python version. An edit that only moves whitespace keeps the hash.
- **`unreadable`** in place of the hash: in `section-export`, a page listed as failed, or whose `page.txt` can't be
  read back. A failed page whose id isn't one the reader prints gets no row.
- **`section-export`** writes its rows in listing order once the loop ends; if it stops part way (an error or an
  interrupt), the rows of the pages read so far are still written.
- **`page`** looks its section up in the section list (one more listing of the sections), so one page gives the same row from both
  commands. If its section isn't in the list, the command fails before the page is read: nothing is fetched or
  written for it, and no row is added.
- **Listings per call:** `page --walk` lists the sections once per call, so reading a large section page by page with
  `--walk` lists them once per page; `section-export --walk` lists them once for the whole section.
- **Where:** the walk file must not lie in the reader's state folder, and with `out_root` set it must lie below
  `out_root`, as `--out-dir` must; a walk path that exists must be a regular file.

### `ONENOTE_ACCESS_TOKEN` (automation)

If this environment variable is set, the reader uses it as the bearer token: no sign-in, no token file, no refresh.
The token must be a JWT whose `scp` passes the same scope check, issued to the app and tenant in `config.json` with
Microsoft Graph as its audience, and requests stay GET-only. A personal account's access token is opaque (not a
JWT), so it is refused: the variable works with **work accounts only**, and the machine (or CI job) needs the work
`config.json`. It's meant for a CI job (e.g. GitHub Actions) in which an earlier step redeems a refresh token. The reader never prints it.

## MCP tools

The plugin ships one MCP config, `.mcp.json`, that Claude Code and Copilot CLI both read. It declares one stdio server,
key `onenote`, whose tools are the reader's read commands:

| Tool | Claude Code name | Copilot CLI name |
|---|---|---|
| `status`, `notebooks`, `sections`, `pages`, `recent`, `search`, `page`, `section-export`, `files` | `mcp__plugin_onenote_onenote__<tool>`, e.g. `mcp__plugin_onenote_onenote__section-export` | `onenote-<tool>`, e.g. `onenote-section-export` |

- **Always listed in Copilot CLI:** `deferTools: "never"` is meant to keep the tools out of Copilot's tool search, which
  otherwise hides MCP tools in sessions with many tools (not live-checked). Claude Code accepts the key and may load the
  tools through its own tool search.
- **Never sign-in:** there is no `signin` or `signout` tool. Sign in yourself in a terminal ([setup step 3](docs/setup.md#3-sign-in)).
- **Inputs** are the command's options in snake_case: `id`, `section`, `notebook`, `top`, `query`, `out_dir`, `walk`,
  `no_attachments`, `no_images` (`true` adds the flag). An unknown key or a wrong type is refused.
- **Results:** a tool's text is exactly what the command prints on stdout. A refusal is an `isError` result with the
  reader's `onenote: <message>`. The config and the sign-in are read on every call.
- **Start:** the client starts the server itself, as `uv run --no-config --script <plugin folder>/scripts/mcp_server.py`.
  [uv](docs/setup.md#prerequisites) is a prerequisite for the MCP tools only: the skill and the commands don't need it.
  The server is standard-library Python like the reader; uv finds a Python 3.9 or later for it (and downloads one if
  there is none), and `--no-config` keeps any `uv.toml` or `pyproject.toml` from changing how it starts.
- **out_root:** `out_dir` and `walk` must lie below out_root: the config's `out_root` ([setup](docs/setup.md#optional-out_root-either-account)),
  else `~/.cache`, the reader's own default when called through MCP. A path inside the reader's state folder is
  refused even below out_root, and so is a `walk` that exists but isn't a regular file. Like the reader's other checks,
  this is a guardrail, not a security boundary.
- **`signinCommand`:** through MCP, `status` adds one field, `signinCommand`: the line for you to run in your own
  terminal, `py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' signin <flag>` on Windows (in PowerShell 7,
  never cmd.exe) and `bash '<plugin folder>/scripts/onenote.sh' signin <flag>` elsewhere (in bash). The flag is
  `--browser` for a work account (`config.json` names `tenant` and `client_id`; work tenants often block the
  device-code flow), else `--device`; the config is read on each call, and one that can't be read makes the call an
  `isError` result. `null` when the
  plugin's folder path holds a quote or a control character, or on Windows isn't on a drive-letter path. The command's own `status` doesn't have it.
- **Large results:** `sections`, `pages`, `recent`, `search` and `section-export` carry
  `_meta["anthropic/maxResultSizeChars"]` (500,000), so Claude Code returns a long result inline instead of saving it
  to a file.
- **Approval:** Copilot CLI asks before it uses an MCP tool, unless the tool is allowed (not live-checked).
- **Long calls:** `section-export` of a large section can take minutes, and a client may time out a long MCP call. It
  reports its progress (pages done, of how many) to a client that asks for it; Copilot CLI then doesn't time the call
  out while progress arrives, Claude Code still does at its own limit (checked 2026-12-19 on Linux with a test server,
  Copilot CLI 1.0.121 and Claude Code 2.1.353): there, read a large section page by page. Progress comes per page, so
  one very long page can still time out. The server runs one call at a time.
- **Cancelling:** a call the client cancels (`notifications/cancelled`) stops once the request it has under way returns,
  so the next call needn't wait for the rest of it, and closing the server stops every call the same way (killing it
  outright, as any terminate does on Windows, doesn't wait); a client that gives up without saying so leaves the call
  running. A cancelled `section-export` leaves the pages it finished; the page it was reading may be incomplete, or hold
  an earlier export's text. A `walk` file is complete only if its call returned a result that isn't an error, so use a
  new file after a cancel. Once a later call is answered, the cancelled one has finished writing.
- **From a script:** the end of stdin stops the calls that are waiting or running, so keep stdin open until the answers
  are in.

Tested live: the MCP gate in [docs/live-tests.md](../../docs/live-tests.md) (M1-M3: the server listed, `status`
through MCP, a `PreToolUse` hook that sees the call's inputs) passed on Windows (Claude Code 2.1.346) and Linux (Claude
Code 2.1.345), with Copilot CLI 1.0.117 and 1.0.125 on both, on both install routes. Which clients are claimed on which OS is in the table at the top.

Walk rows, tested live on Windows (2026-12-13 and 14): 33 untouched pages in 3 sections of a work account, read a day
apart, gave the same hash for every page, and `--walk` wrote those hashes. Linux is not checked yet.

## Interface

The reader's public interface ([ADR 5](../../docs/adr.md#5-readers-are-general-with-a-versioned-public-interface)):
its commands, options, output fields, exit codes and `status` fields; the `page.txt` format (`tests/onenote/*.golden`);
the MCP tools, as above: the server key `onenote`, the tool names (the command words), their inputs and results, and
`signinCommand` (`tests/onenote/mcp-tools.json`); and the walk-row format (`tests/onenote/walk-rows.tsv`). Within one
interface version it only grows. The MCP tools and walk rows are additions to the first version, which has no
`interface` field.

## Cloud environments

For an environment with no sign-in of its own, such as a cloud environment that runs this plugin, the reader can redeem a
refresh token from the environment, for as long as it stays valid. Nothing is written to disk: the access token lives in
the reader's memory only, and the response's new refresh token is dropped.

**Not yet live-checked:** nothing in this section has been run against a real account or cloud environment: not the
`network-secret` route (the environment's secret proxy supplying the token), not the token-value mode, and not
`export-refresh` (ADR 15: nothing is claimed before a live run). The automated tests cover them against a fake Graph,
and the lifetimes and revocation below come from Microsoft's documentation.

### The two modes

Set `ONENOTE_REFRESH_TOKEN`. It counts only when `ONENOTE_ACCESS_TOKEN` is unset and there is no token file (a machine
with a local sign-in never silently takes this mode; a stale token file blocks it with the usual error).

- **`ONENOTE_REFRESH_TOKEN=network-secret`:** the reader sends the refresh request without a `refresh_token` field, and
  the environment's secret proxy fills it in on the way out. The token itself is never in the environment's variables.
- **Any other value:** the value is the refresh token (printable ASCII, no spaces). This is the fallback when the
  environment has no secret proxy. The value is readable by the environment's users and by the model, so prefer
  `network-secret`.

`status` shows the mode: `"source": "ONENOTE_REFRESH_TOKEN"`, with `refreshMode` `network-secret` or `value`. The reader asks the token endpoint once per command (again after the access
token expires or after a 401), and through the MCP tools once per tool call, since each call builds its own reader.

### Get the token: `export-refresh`

On a machine where you are signed in, in your own terminal (never through the agent):

```bash
bash '<plugin folder>/scripts/onenote.sh' export-refresh | clip        # Windows: in PowerShell 7 use py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' export-refresh | Set-Clipboard
bash '<plugin folder>/scripts/onenote.sh' export-refresh | xclip -selection clipboard    # Linux
```

It refreshes this sign-in, stores the result as usual, and prints **only the new refresh token** on stdout, so it
pipes to a clipboard and never shows on screen. On stderr it says what the token is, when it is valid up to (about 90
days; less with federated sign-in; a password change ends it; Microsoft doesn't document a personal account's limit),
when to re-seed, and how to revoke it. This machine's sign-in should keep working: Microsoft documents that redeeming
a refresh token doesn't revoke the old one.

It is not an MCP tool. It refuses to run when `CLAUDECODE`, `COPILOT_CLI` or `CLAUDE_PLUGIN_ROOT` is set, and when
`ONENOTE_ACCESS_TOKEN` or `ONENOTE_REFRESH_TOKEN` is set. The client check is a guardrail, not a boundary (a process can
unset a variable): `CLAUDECODE` was seen set in Claude Code's shell, and `COPILOT_CLI` in the shell tool of Copilot
CLI on Windows (Linux not checked).

### Set up the environment

Whatever the environment calls these settings:

1. **Setup script:** clone this repository at a pinned commit, and for a work account write
   `~/.config/onenote-graph/config.json` with the tenant and client id ([setup](docs/setup.md#2-choose-the-account)):
   `{"tenant": "<tenant>", "client_id": "<client id>"}`. A personal account needs no
   `config.json`.
2. **Variable:** `ONENOTE_REFRESH_TOKEN=network-secret` (or the token itself, the fallback above).
3. **Network:** allow `graph.microsoft.com` (the reads) and `login.microsoftonline.com` (the token request).
4. **Secret** (for `network-secret`, if the environment offers secrets filled in by a proxy; see its own documentation):
   type Body parameter, host `login.microsoftonline.com`, name `refresh_token`, value from `export-refresh`.

### The risk, and revoking

A refresh token is usable inside that environment until it expires, and any process there can redeem it. A work account:
up to 90 days for an app registered as a public client (Mobile and desktop applications, as [setup](docs/setup.md)
registers it; a single-page-app registration gets 24 hours), less with federated sign-in. Microsoft doesn't document a
personal account's limit. A password change ends it. With the fallback value, it also sits in a variable that the
environment's users and the model can read. The token can only read notes (`Notes.Read`; anything broader is refused). An access token
already issued lasts about an hour more.

- **Work account:** sign out of all sessions (the user's `revokeSignInSessions`; takes effect in minutes).
- **Personal account:** remove **"Microsoft Graph Command Line Tools"** at <https://account.live.com/consent/Manage>, or
  use Sign out everywhere (up to 24 hours).

Revoking ends your local sign-in too (sign in again with `signin`). Re-seed about every 80 days: run `export-refresh`
again and replace the secret. When the token has expired or been revoked, `status` shows `working: false` with an error.

## Sign out / revoke

- On this machine: ask the agent to sign out of OneNote, or in your own terminal run `bash '<plugin folder>/scripts/onenote.sh' signout` (on Windows in PowerShell 7: `py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' signout`).
- Personal account: remove **"Microsoft Graph Command Line Tools"** at <https://account.live.com/consent/Manage>.
- Work account: sign out of all sessions at <https://mysignins.microsoft.com> (takes minutes; ends every sign-in of the
  account, this one included), or have an admin remove the app's consent (or delete the app registration).

## Troubleshooting

See [docs/setup.md](docs/setup.md#troubleshooting).

## Limits

Ink drawings aren't exported, embedded videos appear as links only, and there's no server-side full-text
search (export a section and search the `page.txt` files).
