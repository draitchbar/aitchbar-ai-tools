# onenote reference

The `onenote` reader's commands, MCP tools, output formats and interface. Installing and signing in: [setup.md](setup.md).

**TL;DR**
- Every command only reads and prints compact JSON. Start with `status`.
- `page` and `section-export` save pages as text, with their attachments and images.
- The same read commands are MCP tools. Sign-in never is: you do it in your own terminal.
- Callers can rely on what is listed under [Interface](#interface).

## Commands

All print compact JSON. Times are UTC, `YYYY-MM-DDTHH:MM:SSZ`.

| Command | Purpose |
|---|---|
| `status` | Account kind, `source` of the token, signed in?, granted scopes, `write` (must be `false`), notebook count. `source` is `token file`, `ONENOTE_ACCESS_TOKEN` or `ONENOTE_REFRESH_TOKEN`; in the refresh mode `refreshMode` is `network-secret` or `value` ([Cloud environments](cloud.md)) |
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
| `export-refresh` | In your own terminal only: print this sign-in's new refresh token (a secret) for a cloud environment ([Cloud environments](cloud.md)) |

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
- **Never sign-in:** there is no `signin` or `signout` tool. Sign in yourself in a terminal ([setup step 3](setup.md#3-sign-in)).
- **Inputs** are the command's options in snake_case: `id`, `section`, `notebook`, `top`, `query`, `out_dir`, `walk`,
  `no_attachments`, `no_images` (`true` adds the flag). An unknown key or a wrong type is refused.
- **Results:** a tool's text is exactly what the command prints on stdout. A refusal is an `isError` result with the
  reader's `onenote: <message>`. The config and the sign-in are read on every call.
- **Start:** the client starts the server itself, as `uv run --no-config --script <plugin folder>/scripts/mcp_server.py`.
  [uv](setup.md#prerequisites) is a prerequisite for the MCP tools only: the skill and the commands don't need it.
  The server is standard-library Python like the reader; uv finds a Python 3.9 or later for it (and downloads one if
  there is none), and `--no-config` keeps any `uv.toml` or `pyproject.toml` from changing how it starts.
- **out_root:** `out_dir` and `walk` must lie below out_root: the config's `out_root` ([setup](setup.md#optional-keep-downloads-in-one-folder)),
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

Tested live: the MCP gate in [docs/live-tests.md](../../../docs/live-tests.md) (M1-M3: the server listed, `status`
through MCP, a `PreToolUse` hook that sees the call's inputs) passed on Windows (Claude Code 2.1.346) and Linux (Claude
Code 2.1.345), with Copilot CLI 1.0.117 and 1.0.125 on both, on both install routes. Which clients are claimed on which OS is in the [README](../README.md#what-was-tested)'s table.

Walk rows, tested live on Windows (2026-12-13 and 14): 33 untouched pages in 3 sections of a work account, read a day
apart, gave the same hash for every page, and `--walk` wrote those hashes. Linux is not checked yet.

## The session header's lines

One SessionStart hook (`scripts/session_start.py`) writes the [session header](../README.md#session-header). It is fail-open: if it can't run, it prints nothing and the session goes on, but then there is no header and the skill stops. The skill writes the reader's call `{onenote}` and finds it only in this header: Copilot CLI doesn't fill in the plugin's path in the skill text, so one header serves both clients. Before its call lines it says to load the `onenote:reader` skill first.

| Where | Call lines in the header |
|---|---|
| Linux | `Run the reader from bash as: bash '<plugin folder>/scripts/onenote.sh'`, the quoting rule for bash (single quotes; a `'` inside one is written `'\''`), and the line to sign in yourself, in bash |
| Windows | the same bash line, for a bash tool (Claude Code's Bash tool, Git Bash), with `<plugin folder>` as a drive-letter path with forward slashes (`C:/Users/<you>/...`); and `Run the reader from PowerShell as: py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py'`, with its own quoting rule (single quotes; a `'` inside one is doubled), for PowerShell 7.3 or later (Copilot CLI's shell, Claude Code's PowerShell tool). Sign-in is the PowerShell line, in PowerShell 7 |

On Windows, Copilot CLI has only PowerShell, so it uses the PowerShell line; Claude Code prefers its Bash tool and the bash line. Never run the bash line from PowerShell or the other way round.

## Interface

The reader's public interface ([ADR 5](../../../docs/adr.md#5-readers-are-general-with-a-versioned-public-interface)):
its commands, options, output fields, exit codes and `status` fields; the `page.txt` format (`tests/onenote/*.golden`);
the MCP tools, as above: the server key `onenote`, the tool names (the command words), their inputs and results, and
`signinCommand` (`tests/onenote/mcp-tools.json`); and the walk-row format (`tests/onenote/walk-rows.tsv`). Within one
interface version it only grows. The MCP tools and walk rows are additions to the first version, which has no
`interface` field.
