# proton — read-only Proton Drive for Claude Code

Gives Claude Code read-only access to your Proton Drive through Proton's official `proton-drive` CLI. The skill is `proton:drive`. The agent uses it when you mention Proton Drive, and wiki-tools' `proton-files` source type uses it as its "Proton Drive reader". GitHub Copilot CLI support is being tested and not claimed yet ([Copilot CLI](#copilot-cli)).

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
| Claude Code, Linux | Tests pass against the fake CLI; the earlier Bash reader passed a real session 2026-11-07, the Python reader not yet |
| Claude Code, Windows (Git Bash) | Tests pass against the fake CLI; no real session yet |
| Copilot CLI, Linux and Windows | Not claimed yet: tests pass against fakes; the live run is pending. On Windows the reader isn't offered yet, only the hook runs ([Copilot CLI on Windows](#copilot-cli-on-windows)) |

---

## Prerequisites

- **Python 3.9 or later** (standard library only), for the reader and the hook. Claude Code finds it as `python`, `python3` or `py -3` (Windows: from python.org, with the `python3` App execution alias turned off). Copilot CLI on Windows needs `py -3` (the python.org launcher). Without it the hook refuses every shell and file-edit call ([Recovery](#recovery)).
- **bash**: Linux's own; on Windows, Git Bash for Claude Code. Copilot CLI on Windows runs the hook in PowerShell 7 instead; Windows PowerShell 5.1 isn't supported.
- To run the tests (§6): **pytest** on that Python: `python -m pip install pytest==8.4.2`.

## 1. Install the CLI and sign in (once per machine)

Download the CLI from <https://proton.me/download/drive/cli/index.html>.
- **Linux:** put the binary on PATH as `~/.local/bin/proton-drive` and make it executable.
- **Windows:** install Proton's Windows build so that `proton-drive.exe` is on PATH, and check it **in Git Bash**: `proton-drive version`. The reader runs only `proton-drive.exe`; it refuses a `.bat` or `.cmd` wrapper, since cmd would interpret characters such as `&` in file names.

Then sign in **by hand, in your own terminal** (it opens a browser; the session is kept in the OS keychain):
```
proton-drive auth login
```
The agent can't sign in for you, and the hook blocks it from trying.

## 2. Load the plugin from a local clone

Wikis guard every command that names `.claude/plugins/`, so a copy installed with `/plugin install` (which runs from `~/.claude/plugins/cache/…`) can't be used inside a wiki. For wikis, load the plugin from a clone of this repo, as wiki-tools itself is loaded. Outside wikis, installing from GitHub (§3) works too.

**Claude Code:**

1. Clone `draitchbar/aitchbar-ai-tools` (e.g. `~/src/aitchbar-ai-tools`).
2. In your **user settings** (`~/.claude/settings.json`, on Windows `%USERPROFILE%\.claude\settings.json`) add the marketplace as a directory and enable the plugin, **without** `claude plugin install`:
   ```json
   {
     "extraKnownMarketplaces": {
       "aitchbar-ai-tools": { "source": { "source": "directory", "path": "/home/<you>/src/aitchbar-ai-tools" } }
     },
     "enabledPlugins": { "proton@aitchbar-ai-tools": true }
   }
   ```
3. Restart Claude Code (or `/reload-plugins`). Updates are `git pull` in the clone, then a restart.

**Copilot CLI** (not claimed yet), from a terminal:
```
copilot plugin marketplace add <clone path>
copilot plugin install proton@aitchbar-ai-tools
```

The plugin is disabled in this repo's `.claude/settings.json`, which Copilot CLI reads too: its hook would refuse every edit here that mentions the CLI.

## 3. Or install it from GitHub

Not for use inside a wiki (§2). In Claude Code:
```
/plugin marketplace add draitchbar/aitchbar-ai-tools
/plugin install proton@aitchbar-ai-tools
```
In Copilot CLI (not claimed yet), from a terminal:
```
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install proton@aitchbar-ai-tools
```
Then restart the client. See also the [root README](../../README.md#install).

## 4. Permissions

While the skill is in use, its reader commands are pre-approved by the skill itself (`allowed-tools`). To pre-approve them outside the skill too (wiki source contracts call the reader directly), add one rule to `permissions.allow` in your user settings, with the **absolute path of your clone** (a leading `*` would also approve a lookalike `drive.sh` written anywhere):

```json
"Bash(bash \"/home/<you>/src/aitchbar-ai-tools/plugins/proton/scripts/drive.sh\" *)"
```

On Windows, write the path as Claude Code substitutes `${CLAUDE_PLUGIN_ROOT}` there (`C:/Users/<you>/src/…`, forward slashes). This form is not yet confirmed in a real session; check it once.

Copilot CLI asks before each shell call; answering "yes" approves that one call. Its session-wide approval and `--allow-tool` approve by tool or command prefix, not by plugin path, so approving `bash` broadly approves every bash command, not just the reader: don't.

Never allow `proton-drive` itself.

## 5. Use

Ask the agent e.g. *"what changed in my Proton folder Projects since Monday?"*. Run `status` first if something fails. The commands are in `skills/drive/SKILL.md`; in short:

```
bash "<plugin>/scripts/drive.sh" status
bash "<plugin>/scripts/drive.sh" list|info|size '<remote path>' --root '<root>'...
bash "<plugin>/scripts/drive.sh" download '<remote file>' [--to '<dir below ~/.cache>'] [--base '<root>']
bash "<plugin>/scripts/drive.sh" changed '<YYYY-MM-DD|never>' --root '<root>'...
```

## 6. Tests

`python -m pytest tests` from the repo root (Windows: with Git for Windows installed; the tests find its bash) runs the reader against a fake CLI (`tests/proton/fake-proton-drive`, never the real one or your account), the hook against both clients' hook inputs (through its real `bash` and PowerShell lines), and the golden transcript that wiki-tools' `proton-files` contract relies on (`tests/proton/wiki-contract.golden`).

---

## Copilot CLI

Not claimed yet: the tests pass, the live run is pending. Copilot CLI doesn't fill in the plugin path in the skill, so at session start the plugin adds a short header, starting `Proton Drive reader (proton plugin), Copilot CLI:`. On Linux it says how to run the reader (`bash '<plugin folder>/scripts/drive.sh'`) and how to quote arguments. Otherwise it says "no command offered" and why, and the skill stops. Claude Code gets no header.

### Copilot CLI on Windows

The reader isn't offered in Copilot CLI on Windows yet: the header says "no command offered", and the skill stops. The hook still runs there and needs `py -3` with Python 3.9 or later ([Prerequisites](#prerequisites)); without it every shell and file-edit call is refused ([Recovery](#recovery)). Use Claude Code to read Proton Drive on Windows for now.

## Recovery

If the hook refuses every call (it can't run, or the plugin is broken), disable the plugin **in the scope that enables it**, from a terminal outside the session, then restart the client:

| Enabled in | Copilot CLI | Claude Code |
|---|---|---|
| Your user settings | `copilot plugin disable proton@aitchbar-ai-tools`, or `"enabledPlugins": {"proton@aitchbar-ai-tools": false}` in `~/.copilot/settings.json` | `claude plugin disable proton@aitchbar-ai-tools`, or the same entry in `~/.claude/settings.json` |
| A repository (committed `enabledPlugins`) | `plugin disable` refuses there and names the file, and a user-level `false` loses. Put the `false` entry in the uncommitted `.github/copilot/settings.local.json` (whether `.claude/settings.local.json` works too is not checked yet) | the `false` entry in the uncommitted `.claude/settings.local.json` |
| Managed policy | only your administrator | only your administrator |

A repository that discusses the CLI should disable the plugin in its own `.claude/settings.json`, as this one does.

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
- **Proton Docs and Sheets are skipped by `download`.** Native Docs/Sheets must be exported by hand (Docs → .md, Sheets → .csv) and uploaded next to the originals.
- `filesystem --help` prints the usage but also reports `Command not found: filesystem --help`; that's cosmetic.
- **CLI processes started at once can collide in the CLI's cache database** (`~/.cache/proton-drive-cli/`; recorded 2026-11-12 on Windows, cli-drive@0.9.0: 9 of 24 `list` calls failed when started 6 at a time). The call exits 1 while opening the cache, before it reaches Proton, with a line of `=` on stderr and a stack trace on stdout containing `SQLiteError: database is locked` and `code: "SQLITE_BUSY_RECOVERY"`. `drive.py` retries such a call after 1, 2 and 4 s (plus up to 1 s at random), then refuses with `the CLI's local database was still locked after 3 retries`.
