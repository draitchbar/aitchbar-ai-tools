# Live tests

How the owner proves that a plugin works in Claude Code and GitHub Copilot CLI before its README claims a client and OS (`docs/adr.md`, 15). CI can't run either client with an account, so this is run by hand, per plugin pull request. Each plugin's PR lists its own checks and puts the results table in the PR description (`docs/plans/copilot-dual-client.md`, section 4).

A **lane** is (client, client version, OS). A **cell** is one lane on one install route. Every lane a PR claims must pass the plugin's required checks on **both** routes; for a reader plugin these include its reader checks (offline `status` and the real-account reads), not only discovery.

## Redacted evidence

PR descriptions and results tables hold pass/fail, client versions, OS, route, commit SHAs and file hashes only. Never publish:
- raw paths: write `<home>`, `<clone>`, `<install dir>`;
- hook captures or payloads;
- sign-in output: URLs, codes, tokens, account or tenant names;
- page, file or folder names.

Examples in this repo use made-up names and reserved domains (`example.com`, `.invalid`).

## Setup per cell

1. **Tested commit.** `<sha>` is the PR head, fixed before the run. A new push means a rerun.
2. **Working directory.** Run normal cells from a trusted scratch working directory outside the marketplace clone: the clone's `.claude/settings.json` disables proton. Use the repo checkout only for an explicit disabled-plugin check, if any.
3. **Disposable profile.** A fresh one per cell, deleted afterwards with `<scratch>`:
   - Copilot: `COPILOT_HOME=<scratch>/copilot-<cell>`
   - Claude: `CLAUDE_CONFIG_DIR=<scratch>/claude-<cell>` (assumed to work; confirm with `/status`, and that `/plugin` shows the plugin from the expected source, since a claude.ai login can sync plugins in).
   - Reader state is isolated too: for onenote, `LOCALAPPDATA` / `XDG_CONFIG_HOME` point into `<scratch>` and `ONENOTE_ACCESS_TOKEN` is unset (check in the agent's shell before the reader checks; `status` must not name an environment token).
4. **Pinned Copilot.** Every Copilot command, setup and session alike, goes through one wrapper per cell:
   - PowerShell: `function cop { npx -y @github/copilot@<ver> @args }`
   - bash: `cop() { npx -y @github/copilot@<ver> "$@"; }`

   `<ver>` is the floor and the current version. Record `cop --version` for each.
5. **Floor.** It starts at **1.0.117**, also the repo's contributor floor. If it fails and a later version passes, that version becomes the floor in the README, the ADR and the results, and the whole matrix reruns.

## Routes (both, before merge)

| | Copilot CLI | Claude Code |
|---|---|---|
| GitHub, branch ref | `cop plugin marketplace add draitchbar/aitchbar-ai-tools#<branch>`, then `cop plugin install <plugin>@aitchbar-ai-tools` | `/plugin marketplace add draitchbar/aitchbar-ai-tools#<branch>`, then `/plugin install <plugin>@aitchbar-ai-tools` |
| Clone at `<sha>` | `cop plugin marketplace add <clone>`, then install | add `<clone>` as a directory marketplace, then install |

For the clone route, check out `<sha>` first. If a client refuses the `#<branch>` ref, the `extraKnownMarketplaces` settings recipe is documented only if the CLI route fails.

## Source and revision check (every cell)

Run it in **every** cell, including `misc`, hookless plugins and cells where no command is offered:

1. **Discovery.** Copilot: `/skills get <plugin>:<skill>` and `cop plugin list --json`. Claude: `/plugin` confirms the source, and `claude plugin list --json` shows the same facts.
2. **Loaded folder.** `readFromFolder` when present, else `installPath`. It is the expected one: the client's install dir for the GitHub route, `<clone>/plugins/<plugin>` for the clone route.
3. **Revision.** Where `gitCommitSha` is present, it equals `<sha>`.
4. **Bytes.** Every file of the plugin in the loaded folder is byte-equal to `git show <sha>:<path>`; hash both sides and compare.
5. **Header root.** Only where the Copilot SessionStart header offers a call line, its root must also equal the loaded folder. A "no command offered" or absent header is not a source-check failure.

## Hook shell

In one Copilot/Windows cell per hooked plugin, a scratch capture hook records `$PSVersionTable.PSVersion` of the shell that runs hook lines. Expect 7.x (assumed). Keep the capture out of the evidence.

## Gotchas

- An untrusted folder under `-p` loads no plugin, silently.
- `--resume` can't be combined with `--trust-folder`.
- Copilot occasionally crashes before the first hook: retry once.
- A permission denial in prompt mode looks like a hook denial. Deny probes pre-allow the command against an isolated fake and check its marker file.

## Release gate

All required cells pass before merge; then merge with the claim.

If a client refuses the `#<branch>` ref: merge without the claim for the affected lanes, rerun the missing GitHub cells on the merged commit, and only then add **both** the README claim and the matching ADR status line, in a follow-up PR. Clone-route evidence from `<sha>` carries over to the merged commit `<merged-sha>` only if `git diff --quiet <sha> <merged-sha> -- plugins/<plugin>` shows the plugin tree unchanged; otherwise rerun both routes there.

ADR and status lines describe only what the PR's live run proved. A deferred cell keeps its claim waiting.
