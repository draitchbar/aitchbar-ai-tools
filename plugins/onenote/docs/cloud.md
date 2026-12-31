# onenote in cloud environments

For an environment with no sign-in of its own, such as a cloud environment that runs this plugin, the reader can redeem a
refresh token from the environment, for as long as it stays valid. Nothing is written to disk: the access token lives in
the reader's memory only, and the response's new refresh token is dropped.

**TL;DR**
- In your own terminal, on a machine that is signed in, run `export-refresh` and put its token in the environment's secret.
- Set `ONENOTE_REFRESH_TOKEN=network-secret` and allow two hosts.
- Replace the token about every 80 days, and revoke it when you no longer need it.

**Not yet live-checked:** nothing on this page has been run against a real account or cloud environment: not the
`network-secret` route (the environment's secret proxy supplying the token), not the token-value mode, and not
`export-refresh` (ADR 15: nothing is claimed before a live run). The automated tests cover them against a fake Graph,
and the lifetimes and revocation below come from Microsoft's documentation.

## The two modes

Set `ONENOTE_REFRESH_TOKEN`. It counts only when `ONENOTE_ACCESS_TOKEN` is unset and there is no token file (a machine
with a local sign-in never silently takes this mode; a stale token file blocks it with the usual error).

- **`ONENOTE_REFRESH_TOKEN=network-secret`:** the reader sends the refresh request without a `refresh_token` field, and
  the environment's secret proxy fills it in on the way out. The token itself is never in the environment's variables.
- **Any other value:** the value is the refresh token (printable ASCII, no spaces). This is the fallback when the
  environment has no secret proxy. The value is readable by the environment's users and by the model, so prefer
  `network-secret`.

`status` shows the mode: `"source": "ONENOTE_REFRESH_TOKEN"`, with `refreshMode` `network-secret` or `value`. The reader asks the token endpoint once per command (again after the access
token expires or after a 401), and through the MCP tools once per tool call, since each call builds its own reader.

## Get the token: `export-refresh`

On a machine where you are signed in, in your own terminal (never through the agent):

```bash
bash '<plugin folder>/scripts/onenote.sh' export-refresh | clip        # Windows: in PowerShell 7 use py -3 -I -S -X utf8 '<plugin folder>/scripts/onenote.py' export-refresh | Set-Clipboard
bash '<plugin folder>/scripts/onenote.sh' export-refresh | xclip -selection clipboard    # Linux
```

It refreshes this sign-in, stores the result as usual, and prints **only the new refresh token** on stdout, so it
pipes to a clipboard and never shows on screen. On stderr it says what the token is, when it is valid up to (about 90
days; less with federated sign-in; a password change ends it; Microsoft doesn't document a personal account's limit),
when to re-seed, and how to revoke it. This machine's sign-in should keep working: Microsoft documents that redeeming
a refresh token doesn't revoke the old one.

It is not an MCP tool. It refuses to run when `CLAUDECODE`, `COPILOT_CLI` or `CLAUDE_PLUGIN_ROOT` is set, and when
`ONENOTE_ACCESS_TOKEN` or `ONENOTE_REFRESH_TOKEN` is set. The client check is a guardrail, not a boundary (a process can
unset a variable): `CLAUDECODE` was seen set in Claude Code's shell, and `COPILOT_CLI` in the shell tool of Copilot
CLI on Windows (Linux not checked).

## Set up the environment

Whatever the environment calls these settings:

1. **Setup script:** clone this repository at a pinned commit, and for a work account write
   `~/.config/onenote-graph/config.json` with the tenant and client id ([setup](setup.md#work-or-school-account)):
   `{"tenant": "<tenant>", "client_id": "<client id>"}`. A personal account needs no
   `config.json`.
2. **Variable:** `ONENOTE_REFRESH_TOKEN=network-secret` (or the token itself, the fallback above).
3. **Network:** allow `graph.microsoft.com` (the reads) and `login.microsoftonline.com` (the token request).
4. **Secret** (for `network-secret`, if the environment offers secrets filled in by a proxy; see its own documentation):
   type Body parameter, host `login.microsoftonline.com`, name `refresh_token`, value from `export-refresh`.

## The risk, and revoking

A refresh token is usable inside that environment until it expires, and any process there can redeem it. A work account:
up to 90 days for an app registered as a public client (Mobile and desktop applications, as [setup](setup.md)
registers it; a single-page-app registration gets 24 hours), less with federated sign-in. Microsoft doesn't document a
personal account's limit. A password change ends it. With the fallback value, it also sits in a variable that the
environment's users and the model can read. The token can only read notes (`Notes.Read`; anything broader is refused). An access token
already issued lasts about an hour more.

- **Work account:** sign out of all sessions (the user's `revokeSignInSessions`; takes effect in minutes).
- **Personal account:** remove **"Microsoft Graph Command Line Tools"** at <https://account.live.com/consent/Manage>, or
  use Sign out everywhere (up to 24 hours).

Revoking ends your local sign-in too (sign in again with `signin`). Re-seed about every 80 days: run `export-refresh`
again and replace the secret. When the token has expired or been revoked, `status` shows `working: false` with an error.
