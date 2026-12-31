# Setting up the proton reader

How to set up the `proton` plugin, step by step: for Claude Code on Linux and Windows, and for GitHub Copilot CLI on Windows. Do it once per machine.

**TL;DR**
- Install Proton's CLI and sign in to it yourself (steps 1 and 2), then install the plugin (step 3).
- **Install Python first.** Without it the plugin's hook refuses every shell and file-edit call.
- Copilot CLI on Linux isn't claimed yet.
- The agent can't sign in for you. Never allow it to run `proton-drive` itself.
- Something fails: [If it fails](#if-it-fails).

## Prerequisites

| Tool | Needed for | Linux | Windows |
|---|---|---|---|
| Python 3.9 or later | everything | `python3`, from your distribution | [python.org](https://www.python.org/downloads/windows/), with its `py` launcher |
| bash | Claude Code | already there | Git Bash, part of [Git for Windows](https://git-scm.com/downloads/win) |
| PowerShell 7 | Copilot CLI on Windows | not needed | [PowerShell](https://github.com/PowerShell/PowerShell#get-powershell). Windows PowerShell 5.1 isn't supported |
| libsecret, with a running keyring (such as GNOME Keyring) | the CLI, to store its sign-in | your distribution's package, often already there on a desktop | not needed |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | the [MCP tools](reference.md#mcp-tools): required for Copilot CLI, and for other tools that bind the reader | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `winget install --id=astral-sh.uv -e` |

- **Python on Windows:** turn off the `python3` App execution alias (Settings → Apps → Advanced app settings). It answers without running anything.
- **uv:** reopen the terminal and the client after installing it, and check `uv --version`.

## 1. Install the proton-drive CLI

Proton's download page, with a checksum for each file: <https://proton.me/download/drive/cli/index.html>.

**Linux**

1. On the download page, copy the URL for your machine: `linux/x64` for most, `linux/arm64` for ARM.
2. Download it to `~/.local/bin`, with that URL in place of the placeholder:
   ```bash
   mkdir -p ~/.local/bin
   curl -fL -o ~/.local/bin/proton-drive '<URL>'
   ```
3. Compare its checksum with the one on the page:
   ```bash
   sha512sum ~/.local/bin/proton-drive
   ```
4. Make it executable, and check it in a new terminal:
   ```bash
   chmod +x ~/.local/bin/proton-drive
   proton-drive version
   ```

**Windows**

1. On the download page, download `proton-drive.exe` for your machine: `windows/x64` for most, `windows/arm64` for ARM.
2. Compare its checksum with the one on the page, in PowerShell:
   ```powershell
   Get-FileHash -Algorithm SHA512 "$HOME\Downloads\proton-drive.exe"
   ```
3. Move it to a folder of its own, for example `C:\Users\<you>\bin`. Keep the name `proton-drive.exe`: the reader refuses a `.bat` or `.cmd` wrapper.
4. Put that folder on your PATH: Start → "Edit environment variables for your account" → `Path` → **Edit** → **New**, and enter the folder.
5. Check it in a new terminal, in Git Bash for Claude Code:
   ```bash
   proton-drive version
   ```

**You should see** a version such as `Proton Drive CLI cli-drive@0.9.0+75612299`. "Command not found" means that the folder isn't on your PATH yet: open a new terminal, or check the folder.

## 2. Sign in

In your own terminal:

```bash
proton-drive auth login
```

It opens your browser; sign in there. The session is kept in your system's keychain. The agent can't do this for you: the plugin's hook blocks it from trying.

## 3. Install the plugin

Run these in a terminal, for each client you use.

**Claude Code**
```bash
claude plugin marketplace add draitchbar/aitchbar-ai-tools
claude plugin install proton@aitchbar-ai-tools
```
This installs it for your user, so the reader and the hook are on in every project.

**Copilot CLI, on Windows**
```bash
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install proton@aitchbar-ai-tools
```

Then restart the client, from a terminal where `proton-drive version` works: the MCP tools use the PATH the client started with.

To try a change to the plugin, load it from a clone instead: [CONTRIBUTING.md](../../../CONTRIBUTING.md#loading-plugins-from-a-clone).

## 4. Check it

1. **The plugin loaded.** Ask:
   ```text
   Quote the Proton Drive reader session header.
   ```
   **You should see** a text that starts `Proton Drive reader (proton plugin):`, with the line `Run the reader from bash as: bash '<plugin folder>/scripts/drive.sh'`. On Windows it also says `PowerShell: no command offered`; that is expected. Anything else: [Session header](../README.md#session-header).
2. **The reader works.**
   - Claude Code: ask *"check the Proton Drive reader's status"*.
   - Copilot CLI: ask *"check the status with the proton MCP tool"*.

   **You should see** a line like:
   ```text
   proton: ok: Proton Drive CLI cli-drive@0.9.0+75612299; syntax as recorded; signed in
   ```
3. **It reads your drive.** Ask *"list the top level of my Proton Drive"*. In Copilot CLI, add *"with the proton MCP tools"*.
4. **The MCP server,** if you use it: `/mcp` in a session shows the plugin's `proton` server, with six tools.

## 5. Set permissions (recommended)

**Claude Code.** The skill's reader commands are already approved while the skill is in use. **Never allow `proton-drive` itself.**

To approve the reader outside the skill too, for a tool that calls it by its path:

1. Copy the plugin folder from the session header's bash line. On Windows it is the `C:/…` form, with forward slashes.
2. Add one rule to `permissions.allow` in your user settings (`~/.claude/settings.json`; Windows `%USERPROFILE%\.claude\settings.json`):
   ```json
   "Bash(bash '<plugin folder>/scripts/drive.sh' *)"
   ```

- Write the full folder. A rule that starts with `*` would also approve a lookalike `drive.sh` somewhere else.
- The rule must match the header's bash line character for character, single quotes included. This form is not yet confirmed in a real session: check it once.
- Check it again after an update, which may change the folder.

**Copilot CLI** asks before each shell call, and before it uses an MCP tool unless the tool is allowed (not live-checked). Answering "yes" approves that one call. Its session approval and `--allow-tool` work by tool or command prefix, so don't approve `bash` broadly: that approves every bash command, not just the reader.

## Update

**The plugin, in Claude Code**
```bash
claude plugin marketplace update aitchbar-ai-tools
claude plugin update proton@aitchbar-ai-tools
```

**The plugin, in Copilot CLI**
```bash
copilot plugin marketplace update aitchbar-ai-tools
copilot plugin update proton@aitchbar-ai-tools
```

Then restart the client.

**The CLI:** repeat [step 1](#1-install-the-proton-drive-cli). The reader checks the CLI's syntax on every call and refuses if a new version changed it. Then update the plugin; if it still refuses, the reader has to be reviewed first ([recorded-syntax.md](recorded-syntax.md)).

## Remove

```bash
# Claude Code
claude plugin uninstall proton@aitchbar-ai-tools
```
```bash
# Copilot CLI
copilot plugin uninstall proton@aitchbar-ai-tools
```

This leaves the CLI installed and signed in, now without the hook that keeps an agent from running it. To remove that too, sign out in your own terminal, then delete the `proton-drive` file:

```bash
proton-drive auth logout
```

## If it fails

| You see | Do this |
|---|---|
| **Every shell and file-edit call is refused** | The hook can't run, most often for lack of Python 3.9 or later. Install it ([prerequisites](#prerequisites)) and restart. To turn the plugin off: [Recovery](../README.md#recovery) |
| "no Python 3.9 or later found" | Install it. On Windows, turn off the `python3` App execution alias. Then reopen the terminal and the client |
| "'proton-drive' not found on PATH" | Check `proton-drive version` in a new terminal ([step 1](#1-install-the-proton-drive-cli)), then start the client from that terminal |
| "only proton-drive.exe or .com is run" (Windows) | A `.bat` or `.cmd` wrapper is on your PATH. Install Proton's `proton-drive.exe` |
| "the CLI is installed … but can't list the drive" | [Sign in](#2-sign-in) again, in your own terminal |
| "libsecret not available" (Linux) | The CLI can't reach a keyring to store its sign-in. Install libsecret and a keyring, and use a desktop session where it is unlocked ([prerequisites](#prerequisites)) |
| "the CLI's syntax changed" | The CLI is newer than the reader knows. [Update the plugin](#update) |
| "the CLI's local database was still locked after 3 retries" | Several CLI processes ran at once. Wait a moment and try again |
| The guard refuses a command that mentions `proton-drive` | Intended ([what the hook refuses](../README.md#what-the-hook-refuses)). Run it in your own terminal |
| No session header, or one that says "no command offered" | Follow the tables in [Session header](../README.md#session-header) |
| The MCP server doesn't start | Check `uv --version` in a new terminal, then restart the client |
| Finding changes takes minutes, or times out | It walks every folder. Name a smaller folder ([long calls](reference.md#mcp-tools)) |
| A Proton Doc or Sheet can't be downloaded | The CLI can't. Export it by hand (Docs as `.md`, Sheets as `.csv`) and upload the export next to it |

## What has been checked

The live runs are listed under [What was tested](../README.md#what-was-tested). Beyond those, on 2026-12-31:

- **Tried on Linux (x64):** step 1, with CLI 0.9.0, its checksum included; installing and updating the plugin with Claude Code 2.1.358 (it was already the latest version). Without a keyring, the reader gave the "libsecret not available" message.
- **Not tried:** step 1 on Windows; which keyring packages a Linux system needs; `proton-drive auth logout`, which is from the CLI's help; removing the plugin; updating and removing it in Copilot CLI.
