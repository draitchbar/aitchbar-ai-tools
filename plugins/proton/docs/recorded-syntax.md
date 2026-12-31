# The proton-drive CLI's recorded syntax

For whoever changes `drive.py`.

The reader, `scripts/drive.py`, has no version pin. On every call it checks that the CLI's help still shows the syntax below (`check_syntax` in the script), and refuses if it doesn't. If that happens after a CLI update: re-run these commands, paste the new output on this page, review `drive.py` against it, update `check_syntax` and `tests/proton/fake-proton-drive`, and run the tests.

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
