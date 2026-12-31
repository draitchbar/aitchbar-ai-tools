# proton reference

The `proton` reader's commands, MCP tools and hook. Installing and signing in: [setup.md](setup.md).

**TL;DR**
- The reader passes only `list`, `info`, `size` and single-file `download` to the CLI. Start with `status`.
- The same read commands are MCP tools. Sign-in never is: you do it in your own terminal.
- The hook is a guardrail with known gaps, not a security boundary.

## Commands

```
{drive} status
{drive} list|info|size '<remote path>' --root '<root>'...
{drive} download '<remote file>' [--to '<dir below ~/.cache>'] [--base '<root>']
{drive} changed '<YYYY-MM-DD|never>' --root '<root>'...
```

`{drive}` is the call line from the [session header](../README.md#session-header). What each command does and prints: [`skills/drive/SKILL.md`](../skills/drive/SKILL.md). Every path must be below a `--root` you give; downloads go only below `~/.cache` (`${XDG_CACHE_HOME}`), where an existing file is replaced.

## MCP tools

The plugin ships one MCP config, `.mcp.json`, that Claude Code and Copilot CLI both read. It declares one stdio server,
key `proton`, whose tools are the reader's read commands:

| Tool | Claude Code name | Copilot CLI name |
|---|---|---|
| `status`, `list`, `info`, `size`, `changed`, `download` | `mcp__plugin_proton_proton__<tool>`, e.g. `mcp__plugin_proton_proton__changed` | `proton-<tool>`, e.g. `proton-changed` |

- **Always listed in Copilot CLI:** `deferTools: "never"` keeps the tools out of Copilot's tool search, which otherwise hides MCP tools in sessions with many tools. Claude Code ignores the key and may load them through its own tool search.
- **Never sign-in:** there is no sign-in tool, and no tool for any CLI command outside the reader's allowlist. Sign in yourself in your own terminal (`proton-drive auth login`, [setup step 2](setup.md#2-sign-in)); `status` says so when the CLI isn't signed in.
- **Inputs:** `status` takes none. `list`, `info` and `size` take `path` and `root`; `changed` takes `since` (`YYYY-MM-DD` or `never`) and `root`; `download` takes `path` and, optionally, `to` and `base`. `root` is a non-empty array of strings, one per `--root`, and `"/"` means the whole drive, as on the command line. Remote paths travel as plain JSON strings, so they need no quoting. An unknown key, a wrong type, an empty `root` or a missing input is refused before the reader runs, and every value goes through the reader's own checks unchanged.
- **Results:** a tool's first text item is exactly what the command prints on stdout. On success a second text item carries the notes from stderr when there are any: the reader's (`changed`'s "skipped a node whose name cannot be decrypted" and "walked N folders": read the skip note, it means the walk was incomplete) and the CLI's warnings. A refusal or a failed CLI call is an `isError` result: the reader's `proton: <message>`, or the CLI's own error text from stderr and then stdout, else `proton: exit code N`.
- **Start:** the client starts the server itself, as `uv run --no-config --script <plugin folder>/scripts/mcp_server.py`. [uv](setup.md#prerequisites) is a prerequisite for the MCP tools only: the skill, the reader and the hook don't need it. The server is standard-library Python like the reader; uv finds a Python 3.9 or later for it, and `--no-config` keeps any `uv.toml` or `pyproject.toml` from changing how it starts.
- **`proton-drive` on the PATH:** the server runs the CLI with the `PATH` the client started with. If that `PATH` lacks `proton-drive`, a tool returns the reader's "not found on PATH" refusal; start the client from a terminal where `proton-drive version` works.
- **`to`:** `download` writes only below your cache folder (`XDG_CACHE_HOME`, else `~/.cache`; on Windows `USERPROFILE` stands for `~` when `HOME` is unset), as the command does; without `to` it is `<cache folder>/proton`. Anything else is refused. Like the reader's other checks, this is a guardrail, not a security boundary.
- **Large results:** `list` and `changed` carry `_meta["anthropic/maxResultSizeChars"]` (500,000), so Claude Code returns a long result inline instead of saving it to a file.
- **Long calls:** `changed` walks every folder and can take minutes; a client may time out a long MCP call. Use smaller roots. `changed` reports its progress (folders walked and waiting) to a client that asks for it; Copilot CLI then doesn't time the call out while the walk goes on, Claude Code still does at its own limit (checked 2026-12-19 on Linux with a test server, Copilot CLI 1.0.121 and Claude Code 2.1.353). The server runs one call at a time. A call the client cancels (`notifications/cancelled`) is stopped, its CLI processes too, so the next call needn't wait for it, and closing the server stops every call; a client that gives up without saying so leaves the walk running.
- **Approval:** Copilot CLI asks before it uses an MCP tool, unless the tool is allowed (not live-checked).

Tested live: the MCP checks in [docs/live-tests.md](../../../docs/live-tests.md) passed on Linux (Claude Code 2.1.348, Copilot CLI 1.0.117 and 1.0.128) and on Windows (Claude Code 2.1.350, Copilot CLI 1.0.128, from two runs of the same plugin files), on both install routes. Which clients are claimed on which OS: [README](../README.md#what-was-tested).

Callers that bind the reader use these tools, not a script path. A repository that guards every command naming `.claude/plugins/`, where an installed plugin runs, can't run the shell route from the installed copy; there, load the plugin from a clone ([CONTRIBUTING.md](../../../CONTRIBUTING.md#loading-plugins-from-a-clone)).

## The hook

A PreToolUse hook on shell calls, input sent to a running shell, and file writes and edits: `Bash`, `PowerShell`, `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `write_bash`, `write_powershell`. `scripts/guard.sh` starts `scripts/hook.py`; in Copilot CLI on Windows the hook's PowerShell line starts `hook.py` with `py -3`.

It first checks that the call is well-formed and from a tool it knows, and refuses anything else (fail closed). What it then refuses is in the [README](../README.md#what-the-hook-refuses). Help for write commands stays blocked, since it's unverified whether the CLI ignores `--help` there.

It matches text, so a deliberately disguised command gets through. Known gaps:
- names built at run time (`proton-dri""ve` is caught, but a variable or a string joined by the shell isn't);
- aliases and functions that persist in Copilot CLI's PowerShell session;
- a renamed or copied binary;
- a patch that only renames a Markdown file holding the name to another extension (no content in the call);
- tools outside the hook's matcher (reading files, for example);
- the timeout: if the hook takes longer than 30 s, Claude Code refuses the call, but Copilot CLI runs it unchecked.

## The session header's lines

The skill writes the reader's call `{drive}` and finds it only in the [session header](../README.md#session-header): Copilot CLI doesn't fill in the plugin's path in the skill text, so one header serves both clients. Its label names neither client. Before its call lines it says to load the `proton:drive` skill first.

| Where | Call lines in the header |
|---|---|
| Linux | `Run the reader from bash as: bash '<plugin folder>/scripts/drive.sh'`, plus the quoting rule for bash (single quotes; a `'` inside one is written `'\''`) |
| Windows | the same bash line, for a bash tool (Claude Code's Bash tool, Git Bash), with `<plugin folder>` as a drive-letter path with forward slashes (`C:/Users/<you>/...`); and `PowerShell: no command offered`, because the reader doesn't run from PowerShell yet |

On Windows, Claude Code uses the bash line through its Bash tool. Copilot CLI on Windows has only PowerShell, so the skill has no call line there: use the [MCP tools](#mcp-tools) instead. The hook runs in Copilot CLI there too and needs `py -3` with Python 3.9 or later ([Prerequisites](../README.md#prerequisites)); without it every shell and file-edit call is refused ([Recovery](../README.md#recovery)).

The reader itself is still callable without the skill or the header: by its path, `bash '<plugin folder>/scripts/drive.sh' <command> ...`, as a caller on the shell route calls it (from a clone).

## Tests

The tests ([docs/tests.md](../../../docs/tests.md)) run the reader against a fake CLI (`tests/proton/fake-proton-drive`, never the real one or your account), the hook against both clients' hook inputs (through its real `bash` and PowerShell lines), and the golden transcript that pins the reader's interface for its callers (`tests/proton/interface.golden`).
