# onenote — read-only OneNote for Claude Code

Gives Claude Code read-only access to the OneNote notebooks of a **personal Microsoft account** through Microsoft
Graph. The skill is `onenote:reader`. Claude uses it automatically when you mention OneNote or your notebooks, and
wiki source contracts can use it as their "OneNote reader".

What it can do: list notebooks, sections (including section groups) and pages, find pages by title, and export pages
as text and HTML together with their attachments and images.

What it can't do: write anything. Only the `Notes.Read` permission is requested, any token with more is refused, and
the scripts only send HTTP GET requests to `graph.microsoft.com`.

| | Status |
|---|---|
| Linux | Tested (Ubuntu, PowerShell 7.6) |
| Windows 10/11 | **Not yet verified on a real machine.** The code paths have been reviewed, but not run |
| macOS | Should work (same code path as Linux), not tested |

---

## 1. Install PowerShell 7

The scripts need **PowerShell 7 or later** (`pwsh`). Windows PowerShell 5.1 (`powershell.exe`, built into Windows)
is **not** supported, and the scripts stop with a message saying they need version 7.

### Windows

1. Open **Windows Terminal** or a command prompt and run:
   ```powershell
   winget install --id Microsoft.PowerShell --source winget
   ```
   If you don't have `winget`, download the `.msi` for x64 from
   <https://github.com/PowerShell/PowerShell/releases/latest> and run it with the default options. Leave
   "Add PowerShell to Path Environment Variable" ticked.
2. **Close and reopen** the terminal and Claude Code so they pick up the new PATH.
3. Check it:
   ```powershell
   pwsh -NoProfile -Command '$PSVersionTable.PSVersion.ToString()'
   ```
   It should print `7.x.y`.

### Linux

Pick **one** of these.

**Ubuntu / Debian (Microsoft package repository):**
```bash
sudo apt-get update
sudo apt-get install -y wget
source /etc/os-release
# Ubuntu: .../config/ubuntu/$VERSION_ID/...   Debian: .../config/debian/$VERSION_ID/...
wget -q "https://packages.microsoft.com/config/$ID/$VERSION_ID/packages-microsoft-prod.deb"
sudo dpkg -i packages-microsoft-prod.deb
rm packages-microsoft-prod.deb
sudo apt-get update
sudo apt-get install -y powershell
```
If `wget` returns 404, Microsoft doesn't have a repository for your release yet. Use snap instead.

**Any distribution with snap (e.g. Ubuntu):**
```bash
sudo snap install powershell --classic
```

**Fedora / RHEL:**
```bash
sudo dnf install -y https://github.com/PowerShell/PowerShell/releases/download/v7.4.6/powershell-7.4.6-1.rh.x86_64.rpm
```
(Or pick the newest `.rpm` from <https://github.com/PowerShell/PowerShell/releases/latest>.)

Check it:
```bash
pwsh -NoProfile -Command '$PSVersionTable.PSVersion.ToString()'
```
It should print `7.x.y`. If `pwsh` isn't found right after a snap install, open a new terminal (`/snap/bin` must be
on PATH).

---

## 2. Install the plugin in Claude Code

In Claude Code (the same on Windows and Linux):
```
/plugin marketplace add draitchbar/aitchbar-ai-tools
/plugin install onenote@aitchbar-ai-tools
```
Choose **user scope** so every project can use it. Then run `/reload-plugins` or restart Claude Code.

To update later: `/plugin marketplace update aitchbar-ai-tools`, then reinstall or update the plugin from `/plugin`.

---

## 3. Sign in (once per machine)

Easiest: ask Claude *"check my OneNote status"*. It runs `status`. If you aren't signed in, it starts the sign-in and
shows you a URL (<https://www.microsoft.com/link>) and a code. Open the URL, enter the code and sign in with your
Microsoft account. You'll be asked to allow **"Read your OneNote notebooks"** (`Notes.Read`). Nothing else is
requested.

Or sign in yourself in a terminal. The script path is inside the plugin folder Claude Code installed:

- Linux: `~/.claude/plugins/cache/aitchbar-ai-tools/onenote/<version>/scripts/Connect-OneNote.ps1`
- Windows: `%USERPROFILE%\.claude\plugins\cache\aitchbar-ai-tools\onenote\<version>\scripts\Connect-OneNote.ps1`

```
pwsh "<that path>"
```

### Where the sign-in is stored

The refresh token is cached in a file that only your user account can read:

| OS | Location | Protection |
|---|---|---|
| Windows | `%LOCALAPPDATA%\onenote-graph\token.json` | Inherited permissions removed; only your user has access |
| Linux / macOS | `$XDG_CONFIG_HOME/onenote-graph/token.json`, by default `~/.config/onenote-graph/token.json` | Folder `700`, file `600` |

It's never printed, never stored in the plugin folder, and never in any git repository. `%LOCALAPPDATA%` doesn't roam
between Windows machines, so each machine signs in separately.

> **Possible future extension:** keep the token in the OS credential store (Windows Credential Manager, the Linux
> Secret Service / keyring, the macOS Keychain) instead of a file. That isn't done yet, because it would add a module
> dependency and more setup steps.

---

## 4. Permissions (recommended)

While the skill is in use, its read commands (`onenote.ps1 …`) are pre-approved by the skill itself. Sign-in
(`Connect-OneNote.ps1`) always asks first.

To keep Claude away from the token file, and to pre-approve the read commands outside the skill too (e.g. for wiki
source contracts), add this to your **user settings**. That's `~/.claude/settings.json` on Linux and
`%USERPROFILE%\.claude\settings.json` on Windows. Merge it into any `permissions` you already have:

**Linux**
```json
{
  "permissions": {
    "allow": [
      "Bash(pwsh \"*/.claude/plugins/cache/aitchbar-ai-tools/onenote/*/scripts/onenote.ps1\" *)"
    ],
    "deny": [
      "Read(~/.config/onenote-graph/**)",
      "Edit(~/.config/onenote-graph/**)",
      "Bash(cat ~/.config/onenote-graph:*)"
    ]
  }
}
```

**Windows**
```json
{
  "permissions": {
    "allow": [
      "Bash(pwsh \"*\\.claude\\plugins\\cache\\aitchbar-ai-tools\\onenote\\*\\scripts\\onenote.ps1\" *)",
      "Bash(pwsh \"*/.claude/plugins/cache/aitchbar-ai-tools/onenote/*/scripts/onenote.ps1\" *)"
    ],
    "deny": [
      "Read(~/AppData/Local/onenote-graph/**)",
      "Edit(~/AppData/Local/onenote-graph/**)"
    ]
  }
}
```
On Windows the path can come through with `\` or `/`, depending on the shell Claude Code uses, so both forms are
listed. If Claude still asks every time, approve one `onenote.ps1` command with "don't ask again". Don't add an allow
rule for `Connect-OneNote.ps1`.

---

## 5. Using it

Just ask, for example: *"list my OneNote sections"*, *"find the OneNote page about the kitchen"*, or *"export the
Projects section"*. Claude writes exports to its session scratchpad unless you name a folder.

| Command | Purpose |
|---|---|
| `status` | Signed in? Granted scope, notebook count |
| `notebooks` | All notebooks |
| `sections [-Id <notebookId>]` | Sections, including those in section groups |
| `pages -Id <sectionId> [-Top 100]` | Pages in a section, with created/modified times |
| `recent [-Top 20]` | Most recently modified pages |
| `search -Query <text>` | Pages whose **title** contains the text (no server-side full-text search) |
| `page -Id <pageId> -OutDir <dir>` | Export one page: `page.md`, `page.html`, `files/`, `metadata.json` |
| `section-export -Id <sectionId> -OutDir <dir>` | Export every page in a section |

---

## Sign out / revoke

- Sign out on this machine (deletes the cached token): `pwsh "<plugin>/scripts/Connect-OneNote.ps1" -SignOut`, or ask
  Claude to sign out of OneNote.
- Revoke the app's access entirely: <https://account.live.com/consent/Manage>. Look for **"Microsoft Graph Command
  Line Tools"**, the public Microsoft app this plugin signs in as.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `pwsh: command not found` | PowerShell 7 isn't installed or not on PATH. See step 1, then restart the terminal and Claude Code |
| "...requires ... version 7.0" | Something started the script with Windows PowerShell 5.1. Use `pwsh`, not `powershell` |
| `status` shows `signedIn: false`, or `working: false` with a refresh error | Sign in again (step 3). Refresh tokens expire after long inactivity |
| "Refusing token: expected only Notes.Read" | The account granted more than `Notes.Read`. Remove the app at <https://account.live.com/consent/Manage> and sign in again |
| A notebook is missing | Only notebooks the account owns are visible. Notebooks shared from someone else's OneDrive aren't returned by Microsoft Graph |
| Export fails on Windows with a path error | The export path is too long. Use a short `-OutDir` such as `C:\tmp\on`, or enable long paths in Windows |
| "Could not restrict permissions" (Windows) | `icacls` failed on `%LOCALAPPDATA%\onenote-graph`. Check that the folder belongs to you |
| Æ, Ø, Å look garbled | Should not happen (output is UTF-8). Make sure you are on PowerShell 7.x |

Limits: ink drawings aren't exported, embedded videos appear as links only, and there's no server-side full-text
search (export a section and search the `page.md` files).
