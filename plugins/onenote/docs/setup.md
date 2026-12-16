# Setting up the onenote reader

How to set up the `onenote` plugin for Claude Code (GitHub Copilot CLI: being tested, not claimed yet) on Windows and Linux, with a personal Microsoft account or a work (or school)
account. What the plugin does, and how it protects your sign-in, is in the [README](../README.md).

## Quick start

Pick your path; each is a short list of the steps below, done once per machine. First check the
[prerequisites](#prerequisites).

| | Personal Microsoft account | Work or school account |
|---|---|---|
| **Windows** | [Windows, personal](#windows-personal-account) | [Windows, work](#windows-work-account) |
| **Linux** | [Linux, personal](#linux-personal-account) | [Linux, work](#linux-work-account) |

One account per machine: pick one column. The reader doesn't take an account from the command line, so neither
Claude nor a tool that calls the reader can switch it.

### Windows, personal account
1. [Install the plugin](#1-install-the-plugin).
2. Skip the config: a personal account is the default.
3. [Sign in](#3-sign-in): ask the agent *"check my OneNote status"*, or run `signin --browser` yourself.
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

### Windows, work account
1. [Install the plugin](#1-install-the-plugin).
2. [Create the app registration](#create-the-app-registration), then [write config.json](#write-configjson-on-windows) (bash or PowerShell).
3. [Sign in](#3-sign-in) with `signin --browser` in your own terminal (work tenants often block device code).
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

### Linux, personal account
1. [Install the plugin](#1-install-the-plugin).
2. Skip the config: a personal account is the default.
3. [Sign in](#3-sign-in): ask the agent *"check my OneNote status"*, or run `signin --browser` yourself.
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

### Linux, work account
1. [Install the plugin](#1-install-the-plugin).
2. [Create the app registration](#create-the-app-registration), then [write config.json](#write-configjson-on-linux).
3. [Sign in](#3-sign-in) with `signin --browser` (or `signin --device` on a machine without a browser).
4. [Check it](#4-check-it) and [set up permissions](#5-permissions-recommended).

---

## Prerequisites

- **Python 3.9 or later**, standard library only. Bash finds it as `python`, `python3` or `py -3`, and the launcher
  (`onenote.sh`) refuses older versions. On Windows, install it from python.org (that gives the `py` launcher the
  PowerShell line needs) and turn off the `python3` App execution alias (Settings → Apps → Advanced app settings),
  which answers without running anything.
- **Claude Code:** bash: Git Bash on Windows (Claude Code already uses it), any bash on Linux.
- **Copilot CLI:** a current version. On Linux, bash. On Windows, **PowerShell 7.3 or later** with the default
  argument passing (`$PSNativeCommandArgumentPassing` is `Windows` or `Standard`, not `Legacy`); Windows PowerShell
  5.1 isn't supported. Copilot CLI has only PowerShell there.
- **uv, for the MCP tools only** ([README](../README.md#mcp-tools)). The skill and the commands don't need it. The
  client starts the plugin's MCP server itself, through uv, at the start of a session; uv finds a Python 3.9 or later
  for it, and downloads one the first time if it finds none. Install it as uv's
  [installation guide](https://docs.astral.sh/uv/getting-started/installation/) says, then reopen the terminal and the
  client, and check `uv --version`:
  - Windows, in PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`, or
    `winget install --id=astral-sh.uv -e`.
  - Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`.
- **git**, to clone this repo (only for the clone routes).
- For a work account: permission to register an app in your tenant, or an admin who does it for you.

## 1. Install the plugin

Four routes: Claude Code or Copilot CLI, from GitHub or from a clone. Restart the client afterwards. The root
[README](../../../README.md#install) has the GitHub commands for every plugin.

**From GitHub**

| | Claude Code | Copilot CLI |
|---|---|---|
| Add the marketplace | `/plugin marketplace add draitchbar/aitchbar-ai-tools` | `copilot plugin marketplace add draitchbar/aitchbar-ai-tools` |
| Install | `/plugin install onenote@aitchbar-ai-tools` | `copilot plugin install onenote@aitchbar-ai-tools` |

In Claude Code, choose **user scope** so every project can use it, then run `/reload-plugins`.

**From a clone** (to try a change, or for a caller that calls the clone's launcher by path). Clone it somewhere permanent;
the commands below use `~/src/aitchbar-ai-tools` (in Git Bash, `~` is your Windows user folder).

```bash
git clone https://github.com/draitchbar/aitchbar-ai-tools.git ~/src/aitchbar-ai-tools
```

- **Claude Code:** in Claude Code, `/plugin marketplace add ~/src/aitchbar-ai-tools`, then
  `/plugin install onenote@aitchbar-ai-tools` (user scope) and `/reload-plugins`. Or, without installing, add the
  clone as a directory marketplace in `~/.claude/settings.json` as the repo's
  [CONTRIBUTING.md](../../../CONTRIBUTING.md#loading-plugins-from-a-clone) shows. On Windows, if `~` isn't accepted,
  give the full path, e.g. `C:\Users\<you>\src\aitchbar-ai-tools`.
- **Copilot CLI:** from a terminal, `copilot plugin marketplace add <clone path>`, then
  `copilot plugin install onenote@aitchbar-ai-tools`.

To update a clone later: `git pull`, then `/plugin marketplace update aitchbar-ai-tools` (Claude Code) or restart.

Then check the [session header](../README.md#session-header): ask *"quote the OneNote reader session header"*. It
shows the reader's call for each shell.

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

In **Git Bash**, with your two ids in place of the placeholders (or use PowerShell below):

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

In **PowerShell 7**, without bash (made-up ids here; put yours in). It writes UTF-8 without a byte order mark:

```powershell
$d = Join-Path $env:LOCALAPPDATA 'onenote-graph'
New-Item -ItemType Directory -Force -Path $d | Out-Null
$json = @'
{
  "tenant": "00000000-0000-0000-0000-000000000000",
  "client_id": "11111111-1111-1111-1111-111111111111"
}
'@
[IO.File]::WriteAllText((Join-Path $d 'config.json'), $json, [Text.UTF8Encoding]::new($false))
```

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
{ "out_root": "/home/<you>/.cache/onenote" }
```

On Windows write it with forward slashes, e.g. `"C:/Users/<you>/.cache/onenote"`. Every `--out-dir` must then
resolve to a folder below it (symbolic links resolved), or the command is refused before anything is fetched. So must
a `--walk` file.

Through the MCP tools, `out_dir` and `walk` must always lie below out_root: this `out_root`, or, when it isn't set,
`~/.cache` (`%USERPROFILE%\.cache` on Windows).

## 3. Sign in

Once per machine; the sign-in lasts until it's unused for a long time or revoked.

**Through the agent:** ask *"check my OneNote status"*. If you aren't signed in, the agent starts a device-code sign-in and
shows you a URL (<https://www.microsoft.com/link>) and a code. Open the URL, enter the code and sign in. You'll be
asked to allow **"Read your OneNote notebooks"** (`Notes.Read`) and nothing else. The client asks before running sign-in.
If the agent can't wait in the background, it asks you to sign in yourself, as below.

**Yourself, in your own terminal** (never cmd.exe). In bash (Linux, or Git Bash on Windows):

```bash
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh signin --browser   # opens your browser
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh signin --device    # shows a code and waits
```

In PowerShell 7 on Windows (the plugin folder is the clone, or the install folder the session header names):

```powershell
py -3 -I -S -X utf8 'C:/Users/<you>/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.py' signin --browser
py -3 -I -S -X utf8 'C:/Users/<you>/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.py' signin --device
```

If you installed from GitHub, use the plugin folder from the [session header](../README.md#session-header) in place
of the clone path.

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

On Windows in PowerShell 7 the same call is `py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' status`. Then try
`notebooks` or `sections` the same way, or ask the agent *"list my OneNote sections"*.

**The MCP server** (needs [uv](#prerequisites)): the client starts it, so check it from the client after a restart.
- **Claude Code:** `/mcp` lists the plugin's `onenote` server as connected, with its nine tools.
- **Copilot CLI:** `/mcp` in a session, or `copilot mcp list` (and `copilot mcp get onenote`) in a terminal, shows the
  `onenote` server.

Then ask *"check my OneNote status with the onenote MCP tool"*. If the server doesn't start, check `uv --version` in a
new terminal.

## 5. Permissions (recommended)

**Claude Code.** While the skill is in use, its read commands are pre-approved by the skill itself, and sign-in and sign-out always
ask. To keep Claude away from the token folder, and to pre-approve the read commands for a caller that calls the
clone's launcher by path, add this to your Claude Code user settings: `~/.claude/settings.json` on Linux,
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
      "Edit(~/AppData/Local/onenote-graph/**)",
      "Bash(bash */plugins/onenote/scripts/onenote.sh export-refresh*)"
    ]
  }
}
```

These rules are for a caller that calls the clone's launcher by path, unquoted; a caller that binds the MCP tools needs none of these rules. With a GitHub install, the skill's own `allowed-tools` pre-approve the reads while the skill is in use. Don't allowlist `signin`, `signout` or `export-refresh` (it prints a secret: the deny rule above refuses it, and it is yours to run in your own terminal). The deny rules guard against accidents; they aren't a security boundary (see
the README's threat model).

**Copilot CLI** asks before each call; answering "yes" approves that one call. Per Copilot's documentation (to be confirmed in the live run), its session approval and
`--allow-tool` approve by tool or command prefix, not by the plugin's path, so they would approve any `py` or `bash`
command: don't approve those broadly. Approve the reader's calls one at a time.

## Cloud environments

To run the reader where nothing is signed in (a cloud environment), see the README's [Cloud environments](../README.md#cloud-environments): a refresh token from `export-refresh` goes into the environment's secret, and the reader redeems it in memory.

## Switching accounts

To move a machine from a personal to a work account (or back, or to another tenant): sign out, change or remove
`config.json`, and sign in again.

```bash
bash ~/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.sh signout
```

Or, in PowerShell 7 on Windows:

```powershell
py -3 -I -S -X utf8 'C:/Users/<you>/src/aitchbar-ai-tools/plugins/onenote/scripts/onenote.py' signout
```

Until you sign in again, the reader refuses the old sign-in ("the cached sign-in is for another account").

## Troubleshooting

| Symptom | Fix |
|---|---|
| "no Python 3.9 or later found" | See the [prerequisites](#prerequisites). On Windows, turn off the App execution aliases, and reopen the terminal and the client after installing Python |
| No session header, and the skill stops | Hooks are off (`disableAllHooks`, a Claude Code setting), you are in a Claude Code subagent (ask in the main session), or the hook found no Python 3.9 or later (Copilot CLI on Windows: `py -3` only). See [Session header](../README.md#session-header) |
| The header says "no command offered" | Read the reason and follow the table in [Session header](../README.md#session-header): Python older than 3.9, or a plugin folder path with a quote or, on Windows, no drive letter |
| `bash` run from PowerShell gives odd errors or can't find the plugin | On Windows, `bash` in PowerShell is usually WSL's bash, which can't use `C:/...` paths. Use the PowerShell line from the header there, and the bash line only in Git Bash or Claude Code's Bash tool |
| The reader can't reach Microsoft inside the agent, but works in your terminal | The client's sandbox blocks the network. Allow `graph.microsoft.com` and `login.microsoftonline.com` (sign-in and token refresh) for the shell tool, or turn the sandbox off for the reader's calls |
| Copilot CLI asks for every reader call | That is intended ([step 5](#5-permissions-recommended)) |
| `status` shows `signedIn: false`, or `working: false` with a refresh error | Sign in again ([step 3](#3-sign-in)). Refresh tokens expire after long inactivity |
| `status` shows `source: ONENOTE_REFRESH_TOKEN` and `working: false` | The refresh token expired or was revoked. Don't sign in there: run `export-refresh` in your own terminal and replace the value ([README](../README.md#cloud-environments)) |
| "refusing token: expected only Notes.Read" | The app was granted more than `Notes.Read`. Personal: remove the app at <https://account.live.com/consent/Manage> and sign in again. Work: remove the extra permissions (e.g. `User.Read`) from the app registration |
| Device code refused, or "AADSTS…" mentioning Conditional Access (work) | Use `signin --browser` in a terminal |
| "AADSTS65001" or a consent prompt you can't accept (work) | Consent to `Notes.Read` hasn't been granted. Ask an admin to grant it on the app registration |
| "AADSTS50011 … redirect URI" (work) | The app registration lacks the `http://localhost` redirect under **Mobile and desktop applications** |
| "AADSTS7000218 … client_assertion or client_secret" (work) | **Allow public client flows** is off in the app's Authentication settings |
| Browser sign-in times out | Finish the sign-in within 5 minutes, or use `--timeout 600`. If the browser can't reach `http://localhost`, use `--device` |
| "…config.json: …" | Fix the file as the message says: `tenant` and `client_id` together, valid ids, `out_root` absolute |
| "the cached sign-in is for another account" | You changed `config.json`. Sign in again |
| "must be below …" | `out_root` is set (through the MCP tools, without it: `~/.cache`); use an `--out-dir` (`out_dir`, `walk`) below it |
| "can't decrypt" (Windows) | The token was encrypted by another Windows user or on another machine. Sign in again |
| "Could not restrict permissions" (Windows) | `icacls` failed on `%LOCALAPPDATA%\onenote-graph`. Check that the folder belongs to you |
| A notebook is missing | Only notebooks the account owns are visible. Notebooks shared from someone else's OneDrive aren't returned by Microsoft Graph |
| Export fails on Windows with a path error | The path is too long. Use a short `--out-dir`, or enable long paths in Windows |
