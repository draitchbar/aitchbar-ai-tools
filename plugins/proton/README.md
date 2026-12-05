# proton — read-only Proton Drive for Claude Code

Gives Claude Code read-only access to your Proton Drive through Proton's official `proton-drive` CLI. The skill is `proton:drive`. Claude uses it when you mention Proton Drive, and wiki-tools' `proton-files` source type uses it as its "Proton Drive reader".

What it can do: list folders, show a file's info or a folder's size, find files changed since a date (one walk over the folders you name), and download single files into your cache folder.

What it can't do: write anything to Proton Drive. Proton has **no read-only sign-in**: a signed-in CLI can upload, move, trash and delete. So read-only rests on two things in this plugin:
1. **The reader** (`scripts/drive.sh`, a launcher for `scripts/drive.py`) passes only `list`, `info`, `size` and single-file `download` to the CLI. Every path must be below a `--root` you give it; downloads go only below `~/.cache` (`${XDG_CACHE_HOME}`), where an existing file is replaced.
2. **The hook** (`scripts/guard.sh`, PreToolUse on Bash, PowerShell, Write, Edit, MultiEdit) runs in **every session** where the plugin is enabled. It refuses:
   - any command that mentions `proton-drive`, in any case, except exactly `proton-drive version`, `proton-drive [<group>] --help` and `proton-drive filesystem list|info|size|download --help`. Help for write commands stays blocked, since it's unverified whether the CLI ignores `--help` there;
   - any non-Markdown file written or edited with the word in it.

This is a guardrail, not a security boundary: it matches text, so a deliberately disguised command (`proton-dri""ve`, a variable, a copied binary) gets through. It stops accidents and plain misuse. If a change slips through anyway, use Proton's Trash and version history.

| | Status |
|---|---|
| Linux | Tests pass against the fake CLI; the earlier Bash reader passed a real session 2026-11-07, the Python reader not yet |
| Windows (Git Bash) | Tests pass against the fake CLI; no real session yet |

**Copilot CLI on Windows, for now:** until the fix lands, this plugin's hook denies every tool call there and bricks the session. Keep it disabled in Copilot CLI on Windows: from a terminal outside the session, `copilot plugin disable proton@aitchbar-ai-tools`, then restart. Other scopes and a repository that enables it: [the recovery table](../../docs/plans/copilot-dual-client.md#311-recovery-settingslocaljson-per-client).

---

## 1. Install the CLI and sign in (once per machine)

The reader needs **Python 3.9 or later** (standard library only) as `python`, `python3` or `py -3` (Windows: from python.org, with the `python3` App execution alias turned off), and **bash** (Windows: Git Bash). To run the tests (§5) you also need **pytest** on that Python: `python -m pip install pytest==8.4.2`.

Download the CLI from <https://proton.me/download/drive/cli/index.html>.
- **Linux:** put the binary on PATH as `~/.local/bin/proton-drive` and make it executable.
- **Windows:** install Proton's Windows build so that `proton-drive.exe` is on PATH, and check it **in Git Bash**: `proton-drive version`. The reader runs only `proton-drive.exe`; it refuses a `.bat` or `.cmd` wrapper, since cmd would interpret characters such as `&` in file names.

Then sign in **by hand, in your own terminal** (it opens a browser; the session is kept in the OS keychain):
```
proton-drive auth login
```
Claude can't sign in for you, and the hook blocks it from trying.

## 2. Load the plugin from a local clone

Wikis guard every command that names `.claude/plugins/`, so a copy installed with `/plugin install` (which runs from `~/.claude/plugins/cache/…`) can't be used inside a wiki. Load the plugin from a clone of this repo instead, as wiki-tools itself is loaded:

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

The plugin is disabled in this repo's `.claude/settings.json`: its hook would refuse every edit here that mentions the CLI.

## 3. Permissions

While the skill is in use, its reader commands are pre-approved by the skill itself (`allowed-tools`). To pre-approve them outside the skill too (wiki source contracts call the reader directly), add one rule to `permissions.allow` in your user settings, with the **absolute path of your clone** (a leading `*` would also approve a lookalike `drive.sh` written anywhere):

```json
"Bash(bash \"/home/<you>/src/aitchbar-ai-tools/plugins/proton/scripts/drive.sh\" *)"
```

On Windows, write the path as Claude Code substitutes `${CLAUDE_PLUGIN_ROOT}` there (`C:/Users/<you>/src/…`, forward slashes). This form is not yet confirmed in a real session; check it once.

Never allow `proton-drive` itself.

## 4. Use

Ask Claude e.g. *"what changed in my Proton folder Projects since Monday?"*. Run `status` first if something fails. The commands are in `skills/drive/SKILL.md`; in short:

```
bash "<plugin>/scripts/drive.sh" status
bash "<plugin>/scripts/drive.sh" list|info|size "<remote path>" --root "<root>"...
bash "<plugin>/scripts/drive.sh" download "<remote file>" [--to "<dir below ~/.cache>"] [--base "<root>"]
bash "<plugin>/scripts/drive.sh" changed "<YYYY-MM-DD|never>" --root "<root>"...
```

## 5. Tests

`python -m pytest tests` from the repo root (Windows: with Git for Windows installed; the tests find its bash) runs the reader against a fake CLI (`tests/proton/fake-proton-drive`, never the real one or your account), the hook against hook inputs, and the golden transcript that wiki-tools' `proton-files` contract relies on (`tests/proton/wiki-contract.golden`).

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
