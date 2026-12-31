# proton — read-only Proton Drive for Claude Code and GitHub Copilot CLI

Gives the agent read-only access to your Proton Drive through Proton's official `proton-drive` CLI. The skill is `proton:drive`. The agent uses it when you mention Proton Drive. Both clients get a session header that tells the skill how to call the reader ([Session header](#session-header)). The same read commands are also offered as MCP tools ([MCP tools](#mcp-tools)). In GitHub Copilot CLI it is supported on Windows, through the MCP tools only; on Linux it is not claimed yet.

What it can do: list folders, show a file's info or a folder's size, find files changed since a date (one walk over the folders you name), and download single files into your cache folder.

What it can't do: write anything to Proton Drive. Proton has **no read-only sign-in**: a signed-in CLI can upload, move, trash and delete. So read-only rests on two things in this plugin:
1. **The reader** (`scripts/drive.sh`, a launcher for `scripts/drive.py`) passes only `list`, `info`, `size` and single-file `download` to the CLI. Every path must be below a `--root` you give it; downloads go only below `~/.cache` (`${XDG_CACHE_HOME}`), where an existing file is replaced.
2. **The hook** (PreToolUse on shell calls, input sent to a running shell, and file writes and edits: `Bash`, `PowerShell`, `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `write_bash`, `write_powershell`) runs in **every session** where the plugin is enabled. `scripts/guard.sh` starts `scripts/hook.py`; in Copilot CLI on Windows the hook's PowerShell line starts `hook.py` with `py -3`. It first checks that the call is well-formed and from a tool it knows, and refuses anything else (fail closed). Then it refuses:
   - any command that mentions `proton-drive`, in any case, except exactly `proton-drive version`, `proton-drive [<group>] --help` and `proton-drive filesystem list|info|size|download --help`. Help for write commands stays blocked, since it's unverified whether the CLI ignores `--help` there;
   - any input sent to a running shell that mentions it;
   - any non-Markdown file written or edited when the call mentions it.

   If the hook can't run (no Python 3.9 or later, a missing or broken `hook.py`), it refuses every shell and file-edit call: see [Prerequisites](#prerequisites) and [Recovery](#recovery).

This is a guardrail, not a security boundary: it matches text, so a deliberately disguised command gets through. It stops accidents and plain misuse. If a change slips through anyway, use Proton's Trash and version history. Known gaps:
- names built at run time (`proton-dri""ve` is caught, but a variable or a string joined by the shell isn't);
- aliases and functions that persist in Copilot CLI's PowerShell session;
- a renamed or copied binary;
- a patch that only renames a Markdown file holding the name to another extension (no content in the call);
- tools outside the hook's matcher (reading files, for example);
- the timeout: if the hook takes longer than 30 s, Claude Code refuses the call, but Copilot CLI runs it unchecked.

| | Status |
|---|---|
| Claude Code, Linux | Live run passed 2026-12-16 |
| Claude Code, Windows (Git Bash) | Live run passed 2026-12-16 |
| Copilot CLI, Windows | Live run passed 2026-12-16: the hook, and the reader through the [MCP tools](#mcp-tools) (needs uv). The `proton:drive` skill doesn't work there yet: it has no PowerShell command ([Session header](#session-header)), so ask for the proton MCP tools by name |
| Copilot CLI, Linux | Not claimed yet |

---

## Prerequisites

- **Python 3.9 or later** (standard library only), for the reader and the hook. Claude Code finds it as `python`, `python3` or `py -3` (Windows: from python.org, with the `python3` App execution alias turned off). Copilot CLI on Windows needs `py -3` (the python.org launcher). Without it the hook refuses every shell and file-edit call ([Recovery](#recovery)).
- **bash**: Linux's own; on Windows, Git Bash for Claude Code. Copilot CLI on Windows runs the hook in PowerShell 7 instead; Windows PowerShell 5.1 isn't supported.
- **uv**, for the MCP tools only ([MCP tools](#mcp-tools)): the skill, the reader and the hook don't need it.
- To run the tests (§5): **uv** ([docs/tests.md](../../docs/tests.md)).

## 1. Install the CLI and sign in (once per machine)

Download the CLI from <https://proton.me/download/drive/cli/index.html>.
- **Linux:** put the binary on PATH as `~/.local/bin/proton-drive` and make it executable.
- **Windows:** install Proton's Windows build so that `proton-drive.exe` is on PATH, and check it **in Git Bash**: `proton-drive version`. The reader runs only `proton-drive.exe`; it refuses a `.bat` or `.cmd` wrapper, since cmd would interpret characters such as `&` in file names.

Then sign in **by hand, in your own terminal** (it opens a browser; the session is kept in the OS keychain):
```
proton-drive auth login
```
The agent can't sign in for you, and the hook blocks it from trying.

## 2. Install the plugin

In Claude Code:
```
/plugin marketplace add draitchbar/aitchbar-ai-tools
/plugin install proton@aitchbar-ai-tools
```
In Copilot CLI (Windows; not claimed on Linux yet), from a terminal:
```
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install proton@aitchbar-ai-tools
```
Then restart the client. See also the [root README](../../README.md#install).

Callers that bind the reader use its MCP tools ([MCP tools](#mcp-tools)), not a script path. A repository that guards every command naming `.claude/plugins/`, where an installed plugin runs, can't run the shell route from the installed copy; there, load the plugin from a clone ([CONTRIBUTING.md](../../CONTRIBUTING.md#loading-plugins-from-a-clone)).

## 3. Permissions

While the skill is in use, its reader commands are pre-approved by the skill itself (`allowed-tools`). To pre-approve them outside the skill too (callers on the shell route call the reader directly), add one rule to `permissions.allow` in your user settings, with the **absolute path of the plugin folder**, the path in the session header's bash line (a leading `*` would also approve a lookalike `drive.sh` written anywhere). Check the rule again after the plugin updates:

```json
"Bash(bash '<plugin folder>/scripts/drive.sh' *)"
```

The rule must match the header's bash line character for character, single quotes included. On Windows the path is the header's `C:/…` form (forward slashes). This form is not yet confirmed in a real session; check it once.

Copilot CLI asks before each shell call; answering "yes" approves that one call. Its session-wide approval and `--allow-tool` approve by tool or command prefix, not by plugin path, so approving `bash` broadly approves every bash command, not just the reader: don't.

Never allow `proton-drive` itself.

## 4. Use

Ask the agent e.g. *"what changed in my Proton folder Projects since Monday?"*. Run `status` first if something fails. The commands are in `skills/drive/SKILL.md`; in short:

```
{drive} status
{drive} list|info|size '<remote path>' --root '<root>'...
{drive} download '<remote file>' [--to '<dir below ~/.cache>'] [--base '<root>']
{drive} changed '<YYYY-MM-DD|never>' --root '<root>'...
```

`{drive}` is the call line from the [session header](#session-header).

## 5. Tests

The tests ([docs/tests.md](../../docs/tests.md)) run the reader against a fake CLI (`tests/proton/fake-proton-drive`, never the real one or your account), the hook against both clients' hook inputs (through its real `bash` and PowerShell lines), and the golden transcript that pins the reader's interface for its callers (`tests/proton/interface.golden`).

---

## Session header

At the start of every session, in Claude Code and in Copilot CLI alike, the plugin adds one short header to the context. It starts `Proton Drive reader (proton plugin):` and says how to run the reader from each shell. The skill writes that call `{drive}` and finds it only in this header: Copilot CLI doesn't fill in the plugin's path in the skill text, so one header serves both clients. Its label names neither client.

| Where | Call lines in the header |
|---|---|
| Linux | `Run the reader from bash as: bash '<plugin folder>/scripts/drive.sh'`, plus the quoting rule for bash (single quotes; a `'` inside one is written `'\''`) |
| Windows | the same bash line, for a bash tool (Claude Code's Bash tool, Git Bash), with `<plugin folder>` as a drive-letter path with forward slashes (`C:/Users/<you>/...`); and `PowerShell: no command offered`, because the reader doesn't run from PowerShell yet |

On Windows, Claude Code uses the bash line through its Bash tool. Copilot CLI on Windows has only PowerShell, so the skill has no call line there: use the [MCP tools](#mcp-tools) instead. The hook runs in Copilot CLI there too and needs `py -3` with Python 3.9 or later ([Prerequisites](#prerequisites)); without it every shell and file-edit call is refused ([Recovery](#recovery)).

### When the header says "no command offered"

The skill uses the [MCP tools](#mcp-tools) when the session has them; otherwise it stops and shows the reason. What to do:

| Reason in the header | What to do |
|---|---|
| the proton hook's Python is X.Y and it needs 3.9 or later | install Python 3.9 or later ([Prerequisites](#prerequisites)), restart the client |
| the proton hook cannot run here (it needs Python 3.9 or later); the proton guard refuses every shell and file-edit call | the fixed text used when the hook can't start: see [Prerequisites](#prerequisites) and [Recovery](#recovery) |
| the plugin's folder path holds a quote or a control character | install or clone the plugin to a folder whose path has none, restart |
| the plugin's folder isn't on a drive-letter path (Windows) | install or clone it below a drive letter such as `C:/Users/<you>/...`, restart |
| `PowerShell: no command offered` | in Claude Code, use its Bash tool and the bash line; in Copilot CLI on Windows, which has no bash tool, use the [MCP tools](#mcp-tools). The reader isn't available from PowerShell yet |

If the hook itself can't run, the header is a fixed text saying so; see [Recovery](#recovery).

### Troubleshooting: no header, no reader

The skill never guesses a path, so with no header it stops:
- **Hooks disabled** (`disableAllHooks` in Claude Code settings): no SessionStart hook runs, so there is no header. Turn hooks back on and restart.
- **A Claude Code subagent** probably gets no SessionStart context (still to be checked in a live session), so the skill stops there. Ask in the main session, or give the subagent the reader's command by path.
- The reader itself is still callable without the skill or the header: by its path, `bash '<plugin folder>/scripts/drive.sh' <command> ...`, as a caller on the shell route calls it (from a clone).

## Recovery

If the hook refuses every call (it can't run, or the plugin is broken), disable the plugin **in the scope that enables it**, from a terminal outside the session, then restart the client:

| Enabled in | Copilot CLI | Claude Code |
|---|---|---|
| Your user settings | `copilot plugin disable proton@aitchbar-ai-tools`, or `"enabledPlugins": {"proton@aitchbar-ai-tools": false}` in `~/.copilot/settings.json` | `claude plugin disable proton@aitchbar-ai-tools`, or the same entry in `~/.claude/settings.json` |
| A repository (committed `enabledPlugins`) | `plugin disable` refuses there and names the file, and a user-level `false` loses. Put the `false` entry in the uncommitted `.github/copilot/settings.local.json` (whether `.claude/settings.local.json` works too is not checked yet) | the `false` entry in the uncommitted `.claude/settings.local.json` |
| Managed policy | only your administrator | only your administrator |

A repository that discusses the CLI should disable the plugin in its own `.claude/settings.json`, as this one does.

---

## MCP tools

The plugin ships one MCP config, `.mcp.json`, that Claude Code and Copilot CLI both read. It declares one stdio server,
key `proton`, whose tools are the reader's read commands:

| Tool | Claude Code name | Copilot CLI name |
|---|---|---|
| `status`, `list`, `info`, `size`, `changed`, `download` | `mcp__plugin_proton_proton__<tool>`, e.g. `mcp__plugin_proton_proton__changed` | `proton-<tool>`, e.g. `proton-changed` |

- **Always listed in Copilot CLI:** `deferTools: "never"` keeps the tools out of Copilot's tool search, which otherwise hides MCP tools in sessions with many tools. Claude Code ignores the key and may load them through its own tool search.
- **Never sign-in:** there is no sign-in tool, and no tool for any CLI command outside the reader's allowlist. Sign in yourself in your own terminal (`proton-drive auth login`, [step 1](#1-install-the-cli-and-sign-in-once-per-machine)); `status` says so when the CLI isn't signed in.
- **Inputs:** `status` takes none. `list`, `info` and `size` take `path` and `root`; `changed` takes `since` (`YYYY-MM-DD` or `never`) and `root`; `download` takes `path` and, optionally, `to` and `base`. `root` is a non-empty array of strings, one per `--root`, and `"/"` means the whole drive, as on the command line. Remote paths travel as plain JSON strings, so they need no quoting. An unknown key, a wrong type, an empty `root` or a missing input is refused before the reader runs, and every value goes through the reader's own checks unchanged.
- **Results:** a tool's first text item is exactly what the command prints on stdout. On success a second text item carries the notes from stderr when there are any: the reader's (`changed`'s "skipped a node whose name cannot be decrypted" and "walked N folders": read the skip note, it means the walk was incomplete) and the CLI's warnings. A refusal or a failed CLI call is an `isError` result: the reader's `proton: <message>`, or the CLI's own error text from stderr and then stdout, else `proton: exit code N`.
- **Start:** the client starts the server itself, as `uv run --no-config --script <plugin folder>/scripts/mcp_server.py`. [uv](../../docs/tests.md) is a prerequisite for the MCP tools only: the skill, the reader and the hook don't need it. The server is standard-library Python like the reader; uv finds a Python 3.9 or later for it, and `--no-config` keeps any `uv.toml` or `pyproject.toml` from changing how it starts.
- **`proton-drive` on the PATH:** the server runs the CLI with the `PATH` the client started with. If that `PATH` lacks `proton-drive`, a tool returns the reader's "not found on PATH" refusal; start the client from a terminal where `proton-drive version` works.
- **`to`:** `download` writes only below your cache folder (`XDG_CACHE_HOME`, else `~/.cache`; on Windows `USERPROFILE` stands for `~` when `HOME` is unset), as the command does; without `to` it is `<cache folder>/proton`. Anything else is refused. Like the reader's other checks, this is a guardrail, not a security boundary.
- **Large results:** `list` and `changed` carry `_meta["anthropic/maxResultSizeChars"]` (500,000), so Claude Code returns a long result inline instead of saving it to a file.
- **Long calls:** `changed` walks every folder and can take minutes; a client may time out a long MCP call. Use smaller roots. `changed` reports its progress (folders walked and waiting) to a client that asks for it; Copilot CLI then doesn't time the call out while the walk goes on, Claude Code still does at its own limit (checked 2026-12-19 on Linux with a test server, Copilot CLI 1.0.121 and Claude Code 2.1.353). The server runs one call at a time. A call the client cancels (`notifications/cancelled`) is stopped, its CLI processes too, so the next call needn't wait for it, and closing the server stops every call; a client that gives up without saying so leaves the walk running.
- **Approval:** Copilot CLI asks before it uses an MCP tool, unless the tool is allowed (not live-checked).

Tested live: the MCP checks in [docs/live-tests.md](../../docs/live-tests.md) passed on Linux (Claude Code 2.1.348, Copilot CLI 1.0.117 and 1.0.128) and on Windows (Claude Code 2.1.350, Copilot CLI 1.0.128, from two runs of the same plugin files), on both install routes. Which clients are claimed on which OS is in the table at the top.

---

## Recorded syntax

The reader, `scripts/drive.py`, has no version pin. On every call it checks that the CLI's help still shows the syntax below (`check_syntax` in the script), and refuses if it doesn't. If that happens after a CLI update: re-run these commands, paste the new output here, review `drive.py` against it, update `check_syntax` and `tests/proton/fake-proton-drive`, and run the tests.

```
$ proton-drive version
Proton Drive CLI cli-drive@0.9.0+75612299
Proton Drive SDK js@0.22.2+75612299
You are running the latest version.

$ proton-drive filesystem --help
Usage:
    filesystem list [-t TYPE] path
    filesystem info path
    filesystem size path
    filesystem create-folder parentPath name
    filesystem upload [-f STRATEGY] [-d STRATEGY] [-t] localPath... parentPath
    filesystem download [-f STRATEGY] [-d STRATEGY] path... localFolder
    filesystem rename path newName
    filesystem copy [-n NAME] sourcePath... targetParentPath
    filesystem move sourcePath... targetParentPath
    filesystem trash path...
    filesystem restore path...
    filesystem delete path...
    filesystem empty-trash

General options:
    -h|--help: Show extended help for a command (example fs upload --help)
    -j|--json: Output in JSON format
    -v|--verbose: Enable verbose output

Any short names are supported (as long as they are unique):
    filesystem upload -> fs up
    sharing invite -> s inv
Command not found: filesystem --help

$ proton-drive filesystem download --help
Usage:
    filesystem download [-f STRATEGY] [-d STRATEGY] path... localFolder

Downloads files and folders. It prompts for conflict resolution unless a
strategy option is set. Proton Docs or Sheets will be skipped.

Options:
    -f, --file-conflict-strategy STRATEGY
                             Conflict strategy applied to files. Values:
                             * rename: Add a unique suffix to the name.
                             * remove: Delete the local file or folder and
                             download the remote copy.
                             * skip: Skip the conflicting file or folder.
    -d, --folder-conflict-strategy STRATEGY
                             Conflict strategy applied to folders. Values:
                             * merge: Merge folder contents.
                             * rename: Add a unique suffix to the name.
                             * remove: Delete the local file or folder and
                             download the remote copy.
                             * skip: Skip the conflicting file or folder.

Remote paths:
    Posix paths are always used, regardless of the host OS.
    Node names are used for paths if available. When name cannot be decrypted
    or conflicts with other node(s), node UIDs can be used instead.
    Escape / in node names with a backslash.

    Examples:
    - /my-files/folder/file.txt
    - /my-files/folder/foo\/bar
    - /shared-with-me/NODE-UID/file.txt

$ proton-drive filesystem list --help
Usage:
    filesystem list [-t TYPE] path

Use / to list top-level sections. Your root folder is /my-files.

Options:
    -t, --type TYPE          Type of the node to filter by. Values: file,
                             folder, album, photo.

Remote paths:
    Posix paths are always used, regardless of the host OS.
    Node names are used for paths if available. When name cannot be decrypted
    or conflicts with other node(s), node UIDs can be used instead.
    Escape / in node names with a backslash.

    Examples:
    - /my-files/folder/file.txt
    - /my-files/folder/foo\/bar
    - /shared-with-me/NODE-UID/file.txt

$ proton-drive filesystem info --help
Usage:
    filesystem info path

Shows full node metadata including latest revision details.

Remote paths:
    Posix paths are always used, regardless of the host OS.
    Node names are used for paths if available. When name cannot be decrypted
    or conflicts with other node(s), node UIDs can be used instead.
    Escape / in node names with a backslash.

    Examples:
    - /my-files/folder/file.txt
    - /my-files/folder/foo\/bar
    - /shared-with-me/NODE-UID/file.txt
```

`drive.py changed` also reads the JSON of `list --json` and `info --json` (recorded 2026-10-25, cli-drive@0.9.0; uids, digests and other fields left out below):
- It relies on `name.value`, `type` and `modificationTime`, and refuses if the output isn't JSON or a node lacks one of them. Lines before the JSON are tolerated.
- It also uses `activeRevision.claimedSize` (or `totalStorageSize`) and `mediaType` when present.
- The plain (non-JSON) `list` output shows the creation time, not the modification time, so it can't be used.
- Folder times don't change when a file inside does, so every folder is walked.
- The walk runs up to 6 `list` calls at once (separate CLI processes) and reads their results in queue order, so the output is the same as a serial walk. Subfolders get no `info` call; their parent's `list` already says they are folders. Measured 2026-11-09 with cli-drive@0.9.0: 6 calls at once ran without errors and the session stayed signed in. The processes share the CLI's SQLite caches (`~/.cache/proton-drive-cli/`) and session; any failed call stops the walk with an error, so rerun it.

```
$ proton-drive filesystem list --json "/my-files/Projects/alpha/plan 2026/offers"
[
{"uid":"…","parentUid":"…","name":{"ok":true,"value":"offer budget.xlsx"},…,"type":"file","mediaType":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",…,"creationTime":"2026-04-20T17:32:02.000Z","modificationTime":"2026-08-13T07:25:37.000Z","totalStorageSize":15202,"activeRevision":{…,"claimedSize":15143,"claimedModificationTime":"2026-08-06T07:19:44.225Z",…},…},
{"uid":"…","parentUid":"…","name":{"ok":true,"value":"Alice mail 28062026"},…,"type":"file","mediaType":"application/vnd.proton.doc",…,"modificationTime":"2026-07-02T17:49:32.000Z",…},
{"uid":"…","parentUid":"…","name":{"ok":true,"value":"offers 04-2026"},…,"type":"folder",…,"creationTime":"2026-08-09T06:16:01.000Z","modificationTime":"2026-08-09T06:16:01.000Z","folder":{"isImported":false},…},
…
]
```

Recorded 2026-10-16 on Linux (linux/x64-baseline build). Notes for the reader (`drive.py`):
- `download` prompts on conflicts unless `-f`/`-d` is set, so the reader must always pass a strategy (a prompt would hang a Claude Bash call).
- `download` accepts folders as well as files; the reader checks the node type with `info` first to stay single-file.
- **Proton Docs and Sheets are skipped by `download`,** so the reader refuses them, by the media type `info` shows. Native Docs/Sheets must be exported by hand (Docs → .md, Sheets → .csv) and uploaded next to the originals.
- `filesystem --help` prints the usage but also reports `Command not found: filesystem --help`; that's cosmetic.
- **CLI processes started at once can collide in the CLI's cache database** (`~/.cache/proton-drive-cli/`; recorded 2026-11-12 on Windows, cli-drive@0.9.0: 9 of 24 `list` calls failed when started 6 at a time). The call exits 1 while opening the cache, before it reaches Proton, with a line of `=` on stderr and a stack trace on stdout containing `SQLiteError: database is locked` and `code: "SQLITE_BUSY_RECOVERY"`. `drive.py` retries such a call after 1, 2 and 4 s (plus up to 1 s at random), then refuses with `the CLI's local database was still locked after 3 retries`.
