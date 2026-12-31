# Architecture

How the plugins are built, for whoever changes one. The reasons are in the [decisions](adr.md), cited here by number; the rules for working in the repo are in [AGENTS.md](../AGENTS.md).

## The parts of a plugin

`misc` is only a manifest and a skill. The two readers, `onenote` and `proton`, have all of these:

| Part | What it does |
|---|---|
| `.claude-plugin/plugin.json` | The manifest. `.claude-plugin/marketplace.json` at the repo root lists every plugin |
| `skills/<skill>/SKILL.md` | Tells the model when and how to call the reader. It names no path: the session header gives the call |
| `hooks/hooks.json` | SessionStart prints the session header (`onenote`: `session_start.py`; `proton`: `hook.py`). `proton` also has a PreToolUse guard: `guard.sh`, or PowerShell on Windows in Copilot CLI, starts `hook.py`, which decides |
| `scripts/onenote.sh`, `scripts/drive.sh` | The launcher: finds Python 3.9 or later on every call and runs the reader, or refuses |
| `scripts/onenote.py`, `scripts/drive.py` | The reader: all commands, checks and output |
| `.mcp.json`, `scripts/mcp_server.py` | The reader's read commands as MCP tools, over stdio |

A plugin shares no file with another (2). The launchers and the MCP servers are copies.

## A call's way

```mermaid
flowchart LR
  header["SessionStart hook"] -->|"session header: the call line"| skill["Skill"]
  skill -->|"bash"| launcher["Launcher (.sh)"]
  skill -->|"PowerShell, onenote only"| reader["Reader (.py)"]
  skill -->|"proton, without a call line"| tool
  launcher --> reader
  tool["MCP tool"] -->|"stdio"| server["MCP server"]
  server -->|"same process"| reader
  reader -->|"onenote: GET"| msgraph["Microsoft Graph"]
  reader -->|"proton: read operations"| cli["proton-drive CLI"]
  cli --> drive["Proton Drive"]
  guard["PreToolUse hook, proton only"] -.->|"checks shell and file-edit calls"| skill
```

The files are the same in both clients (13). What differs:

| | Claude Code | Copilot CLI |
|---|---|---|
| Shell on Windows | Git Bash, or its PowerShell tool | PowerShell 7.3 or later only, so `proton` is reached through MCP |
| Where the header goes | `hookSpecificOutput.additionalContext` | `additionalContext`; the hook prints one JSON object with the same text under both |
| Hook line in `hooks.json` | `command` (bash) | `command`, on Windows `powershell` |
| MCP tool name | `mcp__plugin_<plugin>_<server>__<tool>` | `<server>-<tool>` |
| A guard that times out | the call is refused | the call runs |

- **The session header** has a call line per shell, or says why no command is offered. Without a line for its shell a skill never guesses: `onenote`'s stops, `proton`'s uses the MCP tools and stops when there are none. `misc` calls no script, so it has no header.
- **The direct line.** On Windows `onenote`'s header also offers `py -3 -I -S -X utf8 '<root>/scripts/onenote.py'` for PowerShell. It has no launcher, so no version check: a Python older than 3.9 may stop with a raw error.
- **The MCP server** is started by the client, as `uv run --no-config --script <root>/scripts/mcp_server.py` (3). uv passes no `-I -S -X utf8`, so the server sets up binary UTF-8 stdio and puts its own folder first on `sys.path`; `PYTHONPATH` still applies, and the user site may.
- **`.mcp.json`** passes the plugin root in `args`, never in `command`. Its `"tools": ["*"]` is for Copilot CLI, which requires the key.

## Inside a reader

A caller's words go through the same layers on every route:

1. **MCP server** (that route only): checks the arguments against the tool's schema, turns them into the command line's arguments and calls the reader's `main`. `onenote`'s also confines `out_dir` and `walk` to `out_root`. Calls run one at a time in a worker thread; the main thread reads on and answers the rest (16).
2. **Commands** (`main`): the allowed commands, their options and the scope: `proton`'s `--root` and `--base`, `onenote`'s ids.
3. **Operations:** what a command does, such as `proton`'s walk (`op_changed`) or `onenote`'s page export (`export_page`).
4. **The way out,** one place per reader: `onenote`'s `Graph.get`, on top of `http_request`; `proton`'s `Cli`.

## Where a sign-in lives

- **`onenote`:** `token.json` in the user's state folder, encrypted with DPAPI on Windows, a `600` file on Linux. An environment variable can stand in for it: `ONENOTE_ACCESS_TOKEN`, or `ONENOTE_REFRESH_TOKEN` in a cloud environment, where the access token stays in memory (6).
- **`proton`:** the CLI's own session, in the OS keychain. The plugin never handles it, and the user signs in by hand.
- No MCP tool signs in or out.

## The readers' interface

What callers may rely on. How it may change: decision [5](adr.md#5-readers-are-general-with-a-versioned-public-interface). Everything below is still each reader's first version, so neither `status` has an `interface` field.

- **Commands and arguments,** output fields and format, exit codes and `status` fields. The `.sh` launcher is the public entry (3).
- **What the golden files pin:** `tests/proton/interface.golden` (a transcript) and `tests/onenote/*.golden` (`page.txt`).
- **MCP tools:** the server key (the plugin's name), the tool names (the command words), their inputs (the options in snake_case) and results, pinned by `tests/onenote/mcp-tools.json` and `tests/proton/mcp-tools.json`.
  - A result's first text item is the command's stdout. A refusal is an `isError` result with the command's message.
  - `proton` adds a second text item with the notes from stderr, when there are any: a walk's "skipped" note says it wasn't complete.
  - `onenote`'s `status` adds `signinCommand`, the only field a server adds. `proton`'s adds none: its refusal names the sign-in command.
- **Walk rows** (`onenote`'s `--walk`): pinned by `tests/onenote/walk-rows.tsv`; the hash rule is part of it.

## Rules that must hold

Tests are in `tests/`, and CI runs them on Linux and Windows. "Review only": no machine checks it.

| Rule | Checked by |
|---|---|
| `proton` passes only read operations to the CLI (4) | `test_drive.py`: `test_refuse_write_ops`; the list of commands: `test_proton_mcp.py`: `test_tools_list_pinned` |
| `proton` reads only below the given roots (`download`: only when `--base` is given) and downloads only below the cache folder | `test_drive.py`: `test_refuse_exit`, `test_refuse_to`, `test_refuse_symlink` |
| `onenote` sends Graph only GET requests, and its access token to no other host | `test_onenote.py`: `test_only_get_to_graph_and_post_to_login`, `test_graph_refuses_other_hosts`, `test_redirect_off_graph_not_followed` |
| `onenote` downloads only from OneNote resource links | `test_onenote.py`: `test_resource_links`, `test_files` |
| `onenote`'s MCP tools write only below `out_root` | `test_onenote_mcp.py`: `test_out_dir_outside_root_refused`, `test_walk_outside_refused` |
| No `onenote` token is shown, but by `export-refresh`, which refuses inside a client; the token file is protected (6) | `test_onenote_refresh.py`: `test_token_never_shown`, `test_export_refused_inside_a_client`; `test_onenote.py`: `test_token_file_protection` |
| `onenote` uses no token with more than `Notes.Read` | `test_onenote.py`: `test_signin_refuses_extra_scopes`, `test_stored_token_scope_checked_again`, `test_env_token_refused`; `test_onenote_refresh.py`: `test_write_scope_refused` |
| The agent doesn't run the `proton-drive` CLI itself, but for its version and help | the PreToolUse hook; `test_proton_hook.py`: `test_guard_kept`, `test_spellings_denied` |
| The guard fails closed, but for a timeout in Copilot CLI (13), and no hook answers `allow` | `test_proton_e2e.py`: `test_failure_blocks`, `test_bad_stdout_blocks`, `test_hooks_json`; `test_onenote_header.py`: `test_hooks_json` |
| No MCP tool signs in | `test_onenote_mcp.py`, `test_proton_mcp.py`: `test_tools_list_pinned` |
| The interface doesn't change unnoticed (5) | the golden files and tests: `test_contract.py`: `test_golden`; `test_onenote.py`: `test_text_golden`, `test_status`, `test_sections_paths`; `test_onenote_walk.py`: `test_normalisation_pinned`, `test_rows_pinned`; `test_tools_list_pinned` in both MCP tests |
| A golden file changes only with the interface, and is never regenerated to pass | review only |
| A command gives the same result through MCP | `test_onenote_mcp.py`: `test_same_output_as_cli`; `test_proton_mcp.py`: `test_same_output_as_drive_sh` |
| A cancelled call stops, and so does every call when the server is closed (16) | `test_onenote_mcp.py`: `test_cancelled_export`, `test_closing_stops_every_call_but_saves_a_new_token`; `test_proton_mcp.py`: `test_cancelled_calls`, `test_closing_stops_every_call`. Not met by `proton` when a second SIGTERM follows at once: [#63](https://github.com/draitchbar/aitchbar-ai-tools/issues/63) |
| A renewed `onenote` token is saved, whatever stops the call | `test_onenote_mcp.py`: `test_cancel_during_a_token_refresh_saves_the_token`, and the closing test above. A server killed outright can lose it |
| The copies agree, but for listed differences (2) | `test_plugin_copies.py` |
| A plugin uses no file of another plugin, and a reader knows no caller (2, 5) | review only |
| A plugin runs from wherever it is installed (1) | no root in a skill's text: `test_skill_format.py`; the root in `.mcp.json`: `test_mcp_config` in both MCP tests; a real install: the live run (15) |
| The plugins need only Python's standard library | the server tests' `test_e2e_isolated_and_as_uv_starts_it` runs without site packages |
| Python 3.9 is enough | ruff's `target-version`, for syntax; the suite on 3.9 by hand ([tests.md](tests.md)) |
| Commits and pull request texts hold no personal email and no Claude session link (10) | `.githooks/pre-push` (commits) and CI's `emails` job; `test_push_guards.py` |
| `main` changes only through a pull request | the `main` ruleset on GitHub; `.githooks/pre-push`, `test_push_guards.py`: `test_prepush` |
| A README claims only a client and OS whose live run passed (15) | the claims are pinned by `test_proton_skill.py`: `test_readme_claims_match_the_live_runs` and `test_onenote_skill.py`: `test_readme_claims_copilot_for_personal_accounts_only`; that the run passed: review only |
| New code keeps ruff's complexity limits (17) | CI's `lint` job (`ruff.toml`); that a new `noqa` has a reason: review only |
| A decision has at most 250 words (11) | `test_agent_skills.py`: `test_adr_entries_are_short` |
| A script or hook change has a test, and a weakened safeguard is named in the commit message (4, 9) | review only |
