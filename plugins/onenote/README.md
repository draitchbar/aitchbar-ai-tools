# onenote — read-only OneNote for Claude Code

Gives Claude Code read-only access to OneNote through Microsoft Graph. The skill is `onenote:reader`. Claude uses it
when you mention OneNote or your notebooks, and wiki source contracts use it as their OneNote reader.

What it can do: list notebooks, sections (including section groups) and pages, find pages by title, read a page or a
whole section as text, and download a page's attachments and images.

What it can't do: write anything. Only the `Notes.Read` permission is requested, any token with more is refused, and
the reader only sends HTTP GET requests to `graph.microsoft.com`.

| | Status |
|---|---|
| Linux | Automated tests against a fake Graph in CI; the PowerShell predecessor was used live. Live sign-in to be confirmed |
| Windows 10/11 (Git Bash) | Automated tests against a fake Graph (incl. DPAPI), locally and in CI. Live sign-in to be confirmed |
| macOS | Should work (same code path as Linux), not tested |

---

## 1. Requirements

- **Python 3.9 or later**, standard library only. The launcher (`onenote.sh`) tries `python`, `python3` and `py -3`
  and refuses older versions.
  - Windows: install from <https://www.python.org/downloads/> (tick "Add python.exe to PATH"), then turn off the
    `python3` App execution alias (Settings → Apps → Advanced app settings → App execution aliases).
  - Linux: your distribution's `python3`.
- **bash**: Git Bash on Windows (Claude Code uses it already), any bash on Linux.

PowerShell is no longer needed.

## 2. Install the plugin

Machines load this repo's plugins from a local clone (see the repo README):

```
/plugin marketplace add <path to your clone>
/plugin install onenote@aitchbar-ai-tools
```

Choose **user scope**, then run `/reload-plugins`.

## 3. Choose the account (once per machine)

One account per machine. Nothing on the command line can change it, so neither Claude nor a wiki can switch
accounts (`ONENOTE_ACCESS_TOKEN`, below, must belong to the same work account).

### A personal Microsoft account (the default)

Nothing to set up. Without a config file, the reader signs in at `/consumers` as **"Microsoft Graph Command Line
Tools"**, a public Microsoft app.

### A work or school account

Work tenants usually don't let users consent to Microsoft's public app, and you shouldn't want them to: use a
dedicated app registration that can do nothing but read notes.

1. In the Entra admin center (<https://entra.microsoft.com>) → **App registrations** → **New registration**:
   - Name: e.g. `OneNote reader (read-only)`.
   - Supported account types: **Accounts in this organizational directory only** (single tenant).
   - Redirect URI: platform **Public client/native (mobile & desktop)**, URI `http://localhost`.
2. In the new app:
   - **Authentication** → **Allow public client flows: Yes** (device code needs it).
   - **API permissions**: remove `User.Read` (it's added by default), then **Add a permission** → Microsoft Graph
     → **Delegated** → `Notes.Read`. Grant consent for it (yourself, or ask an admin).
   - Nothing else: no secrets, no certificates, no other permissions. The reader refuses a token with any scope
     besides `Notes.Read`, `offline_access`, `openid`, `profile` and `email`.
3. Note the **Directory (tenant) ID** and the **Application (client) ID** from the app's Overview page.
4. Create the config file (it's yours alone, never in a repo):

   | OS | File |
   |---|---|
   | Windows | `%LOCALAPPDATA%\onenote-graph\config.json` |
   | Linux / macOS | `~/.config/onenote-graph/config.json` (or under `$XDG_CONFIG_HOME`) |

   ```json
   {
     "tenant": "<Directory (tenant) ID>",
     "client_id": "<Application (client) ID>"
   }
   ```

Then sign in (step 4). After switching accounts (adding, changing or removing the config), sign in again: a
cached sign-in for another account is refused.

### `out_root` (optional, either account)

```json
{ "out_root": "C:/Users/you/.cache/wiki-sources" }
```

When set, every `--out-dir` must resolve to a folder below it (symbolic links resolved), or the command is refused
before anything is fetched. Use it to keep downloads in one place.

## 4. Sign in (once per machine)

Easiest: ask Claude *"check my OneNote status"*. If you aren't signed in, it starts a **device code** sign-in and
shows you a URL (<https://www.microsoft.com/link>) and a code; open the URL, enter the code and sign in. You'll be
asked to allow **"Read your OneNote notebooks"** (`Notes.Read`), nothing else.

Or sign in yourself in a terminal (`<clone>` is your clone of this repo):

```
bash <clone>/plugins/onenote/scripts/onenote.sh signin --browser   # opens your browser
bash <clone>/plugins/onenote/scripts/onenote.sh signin --device    # shows a code and waits
```

Use `--browser` if your organisation blocks device code (Conditional Access often does). It listens on
`http://localhost:<free port>/` (IPv4 and IPv6) for one answer from the browser (authorization code with PKCE), for at most 5
minutes (`--timeout <seconds>`).

## 5. Where the sign-in is stored, and what protects it

The refresh token is cached in `token.json` in the state folder:

| OS | Location | Protection |
|---|---|---|
| Windows | `%LOCALAPPDATA%\onenote-graph\token.json` | Encrypted with DPAPI for your Windows user; the folder's inherited permissions are removed and only your user has access |
| Linux / macOS | `~/.config/onenote-graph/token.json` (or under `$XDG_CONFIG_HOME`) | Folder `700`, file `600`. **Not encrypted**: it relies on your disk encryption |

It's never printed, never stored in the plugin folder, and never in any git repository. `%LOCALAPPDATA%` doesn't
roam between Windows machines, so each machine signs in separately. A plaintext token file from the earlier
PowerShell reader is encrypted the first time it's used.

**The threat model, honestly.** Nothing stored on disk stops a program running as you, Claude included: it can run
the reader, and on Windows it can ask DPAPI to decrypt the file just as the reader does. Encryption protects backups,
copies of the folder and stray reads, not a process running as you. The controls that matter are:

- the token can only read notes (`Notes.Read`, checked on every use),
- the reader only sends GET requests, only to `graph.microsoft.com`,
- Claude Code asks before any command that isn't allowlisted (sign-in always asks),
- you can revoke access at any time (below).

The `deny` rules in step 6 keep Claude from reading the token folder by accident; they aren't a security boundary.

## 6. Permissions (recommended)

While the skill is in use, its read commands are pre-approved by the skill itself; sign-in and sign-out always ask.
To keep Claude away from the token folder, and to pre-approve the read commands for wikis (which call the reader
from the clone), add this to your user settings (`~/.claude/settings.json`; on Windows
`%USERPROFILE%\.claude\settings.json`), merged into any `permissions` you already have:

```json
{
  "permissions": {
    "allow": [
      "Bash(bash */plugins/onenote/scripts/onenote.sh status)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh notebooks)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh sections*)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh pages *)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh recent*)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh search *)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh page *)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh section-export *)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh files *)"
    ],
    "deny": [
      "Read(~/.config/onenote-graph/**)",
      "Edit(~/.config/onenote-graph/**)",
      "Read(~/AppData/Local/onenote-graph/**)",
      "Edit(~/AppData/Local/onenote-graph/**)"
    ]
  }
}
```

Don't allowlist `signin` or `signout`.

## 7. Commands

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
`config.json`. It's meant
for a CI job (e.g. GitHub Actions) in which an earlier step redeems a refresh token. The reader never prints it.

## Sign out / revoke

- On this machine: `bash <clone>/plugins/onenote/scripts/onenote.sh signout`, or ask Claude to sign out of OneNote.
- Personal account: remove **"Microsoft Graph Command Line Tools"** at <https://account.live.com/consent/Manage>.
- Work account: sign out of the app's sessions at <https://mysignins.microsoft.com>, or have an admin remove the
  app's consent (or delete the app registration).

## Troubleshooting

| Symptom | Fix |
|---|---|
| "no Python 3.9 or later found" | Install Python (step 1); on Windows turn off the `python3` App execution alias |
| `status` shows `signedIn: false`, or `working: false` with a refresh error | Sign in again (step 4). Refresh tokens expire after long inactivity |
| "Refusing token: expected only Notes.Read" | The app was granted more than `Notes.Read`. Personal: remove the app at <https://account.live.com/consent/Manage> and sign in again. Work: remove the extra permissions (e.g. `User.Read`) from the app registration |
| Device code refused (work account) | Use `signin --browser` in a terminal |
| "the cached sign-in is for another account" | You changed `config.json`. Sign in again |
| "must be below …" | `out_root` is set; use an `--out-dir` below it |
| "can't decrypt" (Windows) | The token was encrypted by another Windows user or machine. Sign in again |
| A notebook is missing | Only notebooks the account owns are visible. Notebooks shared from someone else's OneDrive aren't returned by Microsoft Graph |
| Export fails on Windows with a path error | The path is too long. Use a short `--out-dir`, or enable long paths in Windows |

Limits: ink drawings aren't exported, embedded videos appear as links only, and there's no server-side full-text
search (export a section and search the `page.txt` files).
