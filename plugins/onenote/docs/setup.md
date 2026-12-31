# Setting up the onenote reader

How to set up the `onenote` plugin for Claude Code and GitHub Copilot CLI on Windows and Linux, step by step. Do it once per machine.

**TL;DR**
- **Personal Microsoft account:** steps 1, 3, 4 and 5. Skip step 2.
- **Work or school account:** all five steps. Step 2 may need an admin.
- One account per machine. Neither the agent nor a tool that calls the reader can switch it.
- Signing in asks for one permission, to read your notebooks. Decline a sign-in that asks for more.
- Something fails: [If it fails](#if-it-fails).

## Prerequisites

| Tool | Needed for | Linux | Windows |
|---|---|---|---|
| Python 3.9 or later | everything | `python3`, from your distribution | [python.org](https://www.python.org/downloads/windows/), with its `py` launcher |
| bash | Claude Code; Copilot CLI on Linux | already there | Git Bash, part of [Git for Windows](https://git-scm.com/downloads/win) |
| PowerShell 7.3 or later | Copilot CLI on Windows | not needed | [PowerShell](https://github.com/PowerShell/PowerShell#get-powershell) |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | the [MCP tools](reference.md#mcp-tools) only, which other tools bind | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `winget install --id=astral-sh.uv -e` |

- **Python on Windows:** turn off the `python3` App execution alias (Settings → Apps → Advanced app settings). It answers without running anything.
- **PowerShell:** Windows PowerShell 5.1 isn't supported. Keep the default argument passing (`$PSNativeCommandArgumentPassing` is `Windows` or `Standard`, not `Legacy`).
- **uv:** reopen the terminal and the client after installing it, and check `uv --version`. It downloads a Python the first time if it finds none.
- **Work or school account:** you need permission to register an app in your tenant, or an admin who does it for you.

## 1. Install the plugin

Run these in a terminal, for each client you use.

**Claude Code**
```bash
claude plugin marketplace add draitchbar/aitchbar-ai-tools
claude plugin install onenote@aitchbar-ai-tools
```
This installs it for your user, so every project can use it.

**Copilot CLI**
```bash
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install onenote@aitchbar-ai-tools
```

Then:

1. Restart the client.
2. Check that the plugin loaded. Ask:
   ```text
   Quote the OneNote reader session header.
   ```
   **You should see** a text that starts `OneNote reader (onenote plugin):`, with a line such as `Run the reader from bash as: bash '<plugin folder>/scripts/onenote.sh'`. If not, see [Session header](../README.md#session-header).
3. Note the **plugin folder** in that line. You need it in steps 3 to 5.

To try a change to the plugin, load it from a clone instead: [CONTRIBUTING.md](../../../CONTRIBUTING.md#loading-plugins-from-a-clone). The plugin folder is then `<clone>/plugins/onenote`.

## 2. Work or school account only: register an app

**Personal Microsoft account:** skip this step. The reader signs in as **"Microsoft Graph Command Line Tools"**, a public Microsoft app.

### Work or school account

Work tenants usually don't let users consent to Microsoft's public app. Use an app registration of your own that can do nothing but read notes, and tell the reader about it in `config.json`.

#### Create the app registration

1. Open the [Entra admin center](https://entra.microsoft.com) → **App registrations** → **New registration**, and fill in:
   - **Name:** for example `OneNote reader (read-only)`.
   - **Supported account types:** Accounts in this organizational directory only (single tenant).
   - **Redirect URI:** platform **Public client/native (mobile & desktop)**, URI `http://localhost`.
2. In the new app, open **Authentication** and set **Allow public client flows** to **Yes**. Device-code sign-in needs it.
3. Open **API permissions**:
   1. Remove `User.Read`, which is there by default.
   2. **Add a permission** → Microsoft Graph → **Delegated permissions** → `Notes.Read`.
   3. Grant consent for it, or ask an admin to.
4. Add nothing else: no client secrets, certificates or other permissions. The reader refuses a token with any scope besides `Notes.Read`, `offline_access`, `openid`, `profile` and `email`.
5. From the app's **Overview** page, copy the **Directory (tenant) ID** and the **Application (client) ID**.

#### Write config.json on Linux

In bash, with your two ids in place of the placeholders:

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

#### Write config.json on Windows

In PowerShell 7, with your two ids in place of the placeholders:

```powershell
$d = Join-Path $env:LOCALAPPDATA 'onenote-graph'
New-Item -ItemType Directory -Force -Path $d | Out-Null
$json = @'
{
  "tenant": "<Directory (tenant) ID>",
  "client_id": "<Application (client) ID>"
}
'@
[IO.File]::WriteAllText((Join-Path $d 'config.json'), $json, [Text.UTF8Encoding]::new($false))
```

Or in Git Bash:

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

The file is `~/.config/onenote-graph/config.json` on Linux and `%LOCALAPPDATA%\onenote-graph\config.json` on Windows. It holds no secret, but it is yours alone: never put it in a repository. On Windows the reader restricts the folder to your user the first time it saves a sign-in.

## 3. Sign in

The sign-in lasts until it is unused for a long time or you revoke it.

**In your own terminal.** This works for both kinds of account; use it for a work account, since organisations often block device codes. Replace `<plugin folder>` with the one from step 1.

Linux, or Git Bash on Windows:
```bash
bash '<plugin folder>/scripts/onenote.sh' signin --browser
```
PowerShell 7 on Windows (never cmd.exe):
```powershell
py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' signin --browser
```

1. Your browser opens. If it doesn't, copy the URL the command prints.
2. Sign in, and check that you are asked to allow only **"Read your OneNote notebooks"**.
3. Finish within 5 minutes, or add `--timeout <seconds>`.

**You should see** in the terminal: `Signed in. Granted scope: …` with `Notes.Read`, then `Test OK: <n> notebook(s) visible.`

On a machine without a browser, use `signin --device` instead. It shows a code to enter at <https://www.microsoft.com/link> on any device.

**Or through the agent** (personal account). Ask *"check my OneNote status"*. If you aren't signed in, it starts a device-code sign-in and shows you the address and the code. The client asks before it runs the sign-in. If the agent can't wait in the background, it asks you to use your own terminal.

## 4. Check it

1. **The reader.** In your terminal:
   ```bash
   # Linux, or Git Bash on Windows
   bash '<plugin folder>/scripts/onenote.sh' status
   ```
   ```powershell
   # PowerShell 7 on Windows
   py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' status
   ```
   **You should see** something like:
   ```json
   {"account":"work","source":"token file","signedIn":true,"grantedScope":"Notes.Read offline_access","write":false,"notebookCount":3,"working":true}
   ```
   | Field | Should be |
   |---|---|
   | `account` | `personal`, or `work` if you did step 2 |
   | `grantedScope` | only `Notes.Read`, plus `offline_access` and the like |
   | `write` | `false` |
   | `working` | `true`: Microsoft Graph answered. With `false`, `error` says why |
2. **The agent.** In a session, ask *"list my OneNote sections"*.
3. **The MCP server,** if you installed uv. Restart the client, then:
   - Claude Code: `/mcp` lists the plugin's `onenote` server as connected, with nine tools.
   - Copilot CLI: `/mcp` in a session, or `copilot mcp list` in a terminal, shows the `onenote` server.

   Then ask *"check my OneNote status with the onenote MCP tool"*.

## 5. Set permissions (recommended)

**Claude Code.** The skill's read commands are already approved while the skill is in use, and sign-in and sign-out always ask. Add these rules to keep Claude away from the token folder:

1. Open your user settings: `~/.claude/settings.json` on Linux, `%USERPROFILE%\.claude\settings.json` on Windows.
2. Merge this into any `permissions` you already have, and keep the file valid JSON:
   ```json
   {
     "permissions": {
       "deny": [
         "Read(~/.config/onenote-graph/**)",
         "Edit(~/.config/onenote-graph/**)",
         "Read(~/AppData/Local/onenote-graph/**)",
         "Edit(~/AppData/Local/onenote-graph/**)",
         "Bash(bash *onenote.sh* export-refresh*)"
       ]
     }
   }
   ```

They guard against accidents; they aren't a security boundary ([why](../README.md#how-your-sign-in-is-protected)).

**Optional: approve the read commands outside the skill too,** for a tool that calls the reader by its path. A tool that binds the MCP tools needs none of this. Add to `permissions.allow`, one line for each of `status`, `notebooks`, `sections`, `pages`, `recent`, `search`, `page`, `section-export` and `files`:

```json
"Bash(bash '<plugin folder>/scripts/onenote.sh' status *)"
```

- Write the full plugin folder. A rule that starts with `*` would also approve a lookalike `onenote.sh` somewhere else.
- The rule must match the command as it is called, quotes included. Check it again after an update, which may change the folder.
- Never allow `signin`, `signout` or `export-refresh`. The last one prints a secret.

**Copilot CLI** asks before each call; answering "yes" approves that one. Approve the reader's calls one at a time. Its session approval and `--allow-tool` work by tool or command prefix (per its documentation), so they would approve every `py` or `bash` command.

## Optional: keep downloads in one folder

Add `out_root` to `config.json`, which is where [step 2](#work-or-school-account) puts it. For a personal account, create the file with just this key:

```json
{ "out_root": "/home/<you>/.cache/onenote" }
```

- On Windows, write it with forward slashes: `"C:/Users/<you>/.cache/onenote"`.
- Every `--out-dir` and `--walk` file must then lie below it (symbolic links resolved), or the command is refused before anything is fetched.
- Through the MCP tools there is always such a folder: this one, or `~/.cache` when it isn't set (`%USERPROFILE%\.cache` on Windows).

## Update the plugin

**Claude Code**
```bash
claude plugin marketplace update aitchbar-ai-tools
claude plugin update onenote@aitchbar-ai-tools
```

**Copilot CLI**
```bash
copilot plugin marketplace update aitchbar-ai-tools
copilot plugin update onenote@aitchbar-ai-tools
```

Then restart the client. The plugin folder may have changed: ask for the session header again before you use it in a command or a rule. Your sign-in and `config.json` stay.

## Switch accounts

To move from a personal to a work account, back, or to another tenant:

1. [Sign out](#sign-out-and-remove).
2. Change `config.json`, or delete it for a personal account.
3. [Sign in](#3-sign-in) again. Until then the reader refuses the old sign-in.

## Sign out and remove

1. **Sign out on this machine.** Ask the agent to sign out of OneNote, or run:
   ```bash
   # Linux, or Git Bash on Windows
   bash '<plugin folder>/scripts/onenote.sh' signout
   ```
   ```powershell
   # PowerShell 7 on Windows
   py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' signout
   ```
2. **Revoke the access.**
   - Personal account: remove **"Microsoft Graph Command Line Tools"** at <https://account.live.com/consent/Manage>.
   - Work account: sign out of all sessions at <https://mysignins.microsoft.com> (takes minutes, and ends every sign-in of the account), or have an admin remove the app's consent or the app registration.
3. **Remove the plugin:**
   ```bash
   # Claude Code
   claude plugin uninstall onenote@aitchbar-ai-tools
   ```
   ```bash
   # Copilot CLI
   copilot plugin uninstall onenote@aitchbar-ai-tools
   ```

## If it fails

**Starting the reader**

| You see | Do this |
|---|---|
| "no Python 3.9 or later found" | Install it ([prerequisites](#prerequisites)). On Windows, turn off the App execution aliases. Then reopen the terminal and the client |
| No session header, or one that says "no command offered" | Follow the tables in [Session header](../README.md#session-header) |
| `bash` run from PowerShell gives odd errors or can't find the plugin | In PowerShell, `bash` is usually WSL's, which can't use `C:/...` paths. Use the PowerShell line there, and the bash line only in Git Bash or Claude Code's Bash tool |
| The MCP server doesn't start | Check `uv --version` in a new terminal, then restart the client |
| It works in your terminal, but the agent can't reach Microsoft | The client's sandbox blocks the network. Allow `graph.microsoft.com` and `login.microsoftonline.com` for the shell tool, or turn the sandbox off for the reader's calls |
| Copilot CLI asks for every reader call | That is intended ([step 5](#5-set-permissions-recommended)) |

**Signing in**

| You see | Do this |
|---|---|
| `signedIn: false`, or `working: false` with a refresh error | [Sign in](#3-sign-in) again. Sign-ins expire after long inactivity |
| `source: ONENOTE_REFRESH_TOKEN` and `working: false` | The refresh token expired or was revoked. Don't sign in there: run `export-refresh` in your own terminal and replace the value ([cloud.md](cloud.md)) |
| The browser sign-in times out | Finish within 5 minutes, or add `--timeout 600`. If the browser can't reach `http://localhost`, use `--device` |
| "refusing token: expected only Notes.Read" | The app was granted more. Personal: remove it at <https://account.live.com/consent/Manage> and sign in again. Work: remove the extra permissions (such as `User.Read`) from the app registration |
| "the cached sign-in is for another account" | You changed `config.json`. Sign in again |
| "can't decrypt" (Windows) | Another Windows user or machine encrypted the token. Sign in again |
| "Could not restrict permissions" (Windows) | `icacls` failed on `%LOCALAPPDATA%\onenote-graph`. Check that the folder belongs to you |

**Work or school account**

| You see | Do this |
|---|---|
| Device code refused, or "AADSTS…" mentioning Conditional Access | Use `signin --browser` in a terminal |
| "AADSTS65001", or a consent prompt you can't accept | Ask an admin to grant consent to `Notes.Read` on the app registration |
| "AADSTS50011 … redirect URI" | Add the `http://localhost` redirect under **Mobile and desktop applications** in the app registration |
| "AADSTS7000218 … client_assertion or client_secret" | Set **Allow public client flows** to **Yes** in the app's Authentication settings |

**Reading and downloading**

| You see | Do this |
|---|---|
| "…config.json: …" | Fix the file as the message says: `tenant` and `client_id` together, valid ids, an absolute `out_root` |
| "must be below …" | Use a folder below `out_root`, or below `~/.cache` through the MCP tools ([why](#optional-keep-downloads-in-one-folder)) |
| A notebook is missing | Only notebooks the account owns are visible. Microsoft Graph doesn't return ones shared from someone else's OneDrive |
| An export fails on Windows with a path error | The path is too long. Use a short `--out-dir`, or enable long paths in Windows |

## What has been checked

The live runs are listed under [What was tested](../README.md#what-was-tested). Beyond those, on 2026-12-31:

- **Tried on Linux:** installing, updating (it was already the latest version) and removing the plugin with Claude Code 2.1.358.
- **Not tried:** updating and removing it in Copilot CLI; the deny rule for `export-refresh` in step 5, and the optional allow rule there.
