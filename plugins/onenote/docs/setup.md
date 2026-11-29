# Setting up the onenote reader

How to set up the `onenote` plugin on Windows and Linux, with a personal Microsoft account or a work (or school)
account. What the plugin does, and how it protects your sign-in, is in the [README](../README.md).

## Quick start

Pick your path; each is a short list of the steps below, done once per machine. First check the
[prerequisites](#prerequisites).

| | Personal Microsoft account | Work or school account |
|---|---|---|
| **Windows** | [Windows, personal](#windows-personal-account) | [Windows, work](#windows-work-account) |
| **Linux** | [Linux, personal](#linux-personal-account) | [Linux, work](#linux-work-account) |

One account per machine: pick one column. The reader doesn't take an account from the command line, so neither
Claude nor a wiki can switch it.

### Windows, personal account
1. [Clone the repo and install the plugin](#1-clone-the-repo-and-install-the-plugin).
2. Skip the config: a personal account is the default.
3. [Sign in](#3-sign-in): ask Claude *"check my OneNote status"*, or run `signin --browser` in Git Bash.
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

### Windows, work account
1. [Clone the repo and install the plugin](#1-clone-the-repo-and-install-the-plugin).
2. [Create the app registration](#create-the-app-registration), then [write config.json](#write-configjson-on-windows).
3. [Sign in](#3-sign-in) with `signin --browser` in Git Bash (work tenants often block device code).
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

### Linux, personal account
1. [Clone the repo and install the plugin](#1-clone-the-repo-and-install-the-plugin).
2. Skip the config: a personal account is the default.
3. [Sign in](#3-sign-in): ask Claude *"check my OneNote status"*, or run `signin --browser` in a terminal.
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

### Linux, work account
1. [Clone the repo and install the plugin](#1-clone-the-repo-and-install-the-plugin).
2. [Create the app registration](#create-the-app-registration), then [write config.json](#write-configjson-on-linux).
3. [Sign in](#3-sign-in) with `signin --browser` (or `signin --device` on a machine without a browser).
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

---

## Prerequisites

- **Python 3.9 or later** on PATH as `python`, `python3` or `py -3`; standard library only. The launcher
  (`onenote.sh`) refuses older versions. On Windows, turn off the `python3` App execution alias (Settings → Apps →
  Advanced app settings), which answers without running anything.
- **bash**: Git Bash on Windows (Claude Code already uses it), any bash on Linux.
- **git**, to clone this repo.
- For a work account: permission to register an app in your tenant, or an admin who does it for you.

PowerShell isn't needed.

## 1. Clone the repo and install the plugin

Machines load this repo's plugins from a local clone, not from `/plugin install` off GitHub. Clone it somewhere
permanent; the commands below use `~/src/aitchbar-ai-tools` (in Git Bash, `~` is your Windows user folder).

```bash
git clone https://github.com/draitchbar/aitchbar-ai-tools.git ~/src/aitchbar-ai-tools
```

Then, in Claude Code:

```
/plugin marketplace add ~/src/aitchbar-ai-tools
/plugin install onenote@aitchbar-ai-tools
```

Choose **user scope** so every project can use it, then run `/reload-plugins`. On Windows, if `~` isn't accepted,
give the full path, e.g. `C:\Users\<you>\src\aitchbar-ai-tools`.

To update later: `git pull` in the clone, then `/plugin marketplace update aitchbar-ai-tools`.

## 2. Choose the account

### Personal Microsoft account

Nothing to set up. Without a config file, the reader signs in at `/consumers` as **"Microsoft Graph Command Line
Tools"**, a public Microsoft app. Go on to [Sign in](#3-sign-in).

### Work or school account

Work tenants usually don't let users consent to Microsoft's public app, and you shouldn't want them to. Use a
dedicated app registration that can do nothing but read notes, then tell the reader about it in `config.json`.

#### Create the app registration

1. In the Entra admin center (<https://entra.microsoft.com>) → **App registrations** → **New registration**:
   - Name: e.g. `OneNote reader (read-only)`.
   - Supported account types: **Accounts in this organizational directory only** (single tenant).
   - Redirect URI: platform **Public client/native (mobile & desktop)**, URI `http://localhost`.
2. In the new app:
   - **Authentication** → **Allow public client flows: Yes** (device code needs it).
   - **API permissions**: remove `User.Read` (it's added by default), then **Add a permission** → Microsoft Graph →
     **Delegated permissions** → `Notes.Read`. Then grant consent for it (yourself, or ask an admin).
   - Nothing else: no client secrets, no certificates, no other permissions. The reader refuses a token with any
     scope besides `Notes.Read`, `offline_access`, `openid`, `profile` and `email`.
3. From the app's **Overview** page, copy the **Directory (tenant) ID** and the **Application (client) ID**.

#### Write config.json on Windows

In **Git Bash**, with your two ids in place of the placeholders:

```bash
d="$(cygpath -u "$LOCALAPPDATA")/onenote-graph"
mkdir -p "$d"
cat > "$d/config.json" <<'JSON'
{
  "tenant": "<Directory (tenant) ID>",
  "client_id": "<Application (client) ID>"
}
JSON
```

The file is `%LOCALAPPDATA%\onenote-graph\config.json`. It holds no secret, but it's yours alone: never put it in a
repo. The reader restricts the folder to your Windows user the first time it saves a sign-in.

#### Write config.json on Linux

```bash
d="${XDG_CONFIG_HOME:-$HOME/.config}/onenote-graph"
mkdir -p "$d" && chmod 700 "$d"
cat > "$d/config.json" <<'JSON'
{
  "tenant": "<Directory (tenant) ID>",
  "client_id": "<Application (client) ID>"
}
JSON
chmod 600 "$d/config.json"
```

### Optional: out_root (either account)

Add `out_root` to `config.json` (create the file with just this key for a personal account) to keep every download
in one folder:

```json
{ "out_root": "/home/<you>/.cache/wiki-sources" }
```

On Windows write it with forward slashes, e.g. `"C:/Users/<you>/.cache/wiki-sources"`. Every `--out-dir` must then
resolve to a folder below it (symbolic links resolved), or the command is refused before anything is fetched.

## 3. Sign in

Once per machine; the sign-in lasts until it's unused for a long time or revoked.

**Through Claude:** ask *"check my OneNote status"*. If you aren't signed in, Claude starts a device-code sign-in and
shows you a URL (<https://www.microsoft.com/link>) and a code. Open the URL, enter the code and sign in. You'll be
asked to allow **"Read your OneNote notebooks"** (`Notes.Read`) and nothing else. Claude asks before running sign-in.

**Yourself, in a terminal** (Git Bash on Windows):

```bash
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh signin --browser   # opens your browser
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh signin --device    # shows a code and waits
```

Use `--browser` for a work account: organisations often block device code (Conditional Access). It opens your
browser, listens on `http://localhost:<free port>/` for the answer (authorization code with PKCE), and gives up after
5 minutes (`--timeout <seconds>` to change). If the browser doesn't open, copy the URL it prints. Use `--device` on a
machine without a browser.

## 4. Check it

```bash
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh status
```

A working setup prints something like:

```json
{"account":"work","source":"token file","signedIn":true,"grantedScope":"Notes.Read offline_access","write":false,"notebookCount":3,"working":true}
```

- `account` is `personal` or `work`, as you chose in step 2.
- `write` must be `false`, and `grantedScope` must list only `Notes.Read` (plus `offline_access` and the like).
- `working: true` means Graph answered. With `false`, `error` says why; see [Troubleshooting](#troubleshooting).

Then try `notebooks` or `sections` the same way, or ask Claude *"list my OneNote sections"*.

## 5. Permissions (recommended)

While the skill is in use, its read commands are pre-approved by the skill itself, and sign-in and sign-out always
ask. To keep Claude away from the token folder, and to pre-approve the read commands for wikis (which call the reader
from the clone), add this to your Claude Code user settings: `~/.claude/settings.json` on Linux,
`%USERPROFILE%\.claude\settings.json` on Windows. Merge it into any `permissions` you already have:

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

Don't allowlist `signin` or `signout`. The deny rules guard against accidents; they aren't a security boundary (see
the README's threat model).

## Switching accounts

To move a machine from a personal to a work account (or back, or to another tenant): sign out, change or remove
`config.json`, and sign in again.

```bash
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh signout
```

Until you sign in again, the reader refuses the old sign-in ("the cached sign-in is for another account").

## Troubleshooting

| Symptom | Fix |
|---|---|
| "no Python 3.9 or later found" | See the [prerequisites](#prerequisites). On Windows, turn off the App execution aliases, and reopen Git Bash and Claude Code after installing Python |
| `status` shows `signedIn: false`, or `working: false` with a refresh error | Sign in again ([step 4](#3-sign-in)). Refresh tokens expire after long inactivity |
| "refusing token: expected only Notes.Read" | The app was granted more than `Notes.Read`. Personal: remove the app at <https://account.live.com/consent/Manage> and sign in again. Work: remove the extra permissions (e.g. `User.Read`) from the app registration |
| Device code refused, or "AADSTS…" mentioning Conditional Access (work) | Use `signin --browser` in a terminal |
| "AADSTS65001" or a consent prompt you can't accept (work) | Consent to `Notes.Read` hasn't been granted. Ask an admin to grant it on the app registration |
| "AADSTS50011 … redirect URI" (work) | The app registration lacks the `http://localhost` redirect under **Mobile and desktop applications** |
| "AADSTS7000218 … client_assertion or client_secret" (work) | **Allow public client flows** is off in the app's Authentication settings |
| Browser sign-in times out | Finish the sign-in within 5 minutes, or use `--timeout 600`. If the browser can't reach `http://localhost`, use `--device` |
| "…config.json: …" | Fix the file as the message says: `tenant` and `client_id` together, valid ids, `out_root` absolute |
| "the cached sign-in is for another account" | You changed `config.json`. Sign in again |
| "must be below …" | `out_root` is set; use an `--out-dir` below it |
| "can't decrypt" (Windows) | The token was encrypted by another Windows user or on another machine. Sign in again |
| "Could not restrict permissions" (Windows) | `icacls` failed on `%LOCALAPPDATA%\onenote-graph`. Check that the folder belongs to you |
| A notebook is missing | Only notebooks the account owns are visible. Notebooks shared from someone else's OneDrive aren't returned by Microsoft Graph |
| Export fails on Windows with a path error | The path is too long. Use a short `--out-dir`, or enable long paths in Windows |
