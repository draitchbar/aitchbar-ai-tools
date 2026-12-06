# Live tests

How the owner proves that a plugin works in Claude Code and GitHub Copilot CLI before its README claims a client and OS (`docs/adr.md`, 15). CI can't run either client with an account, so `tests/live-test.py` runs it on your machine, with your sign-ins, once per OS. Each plugin's PR pastes the script's tables into its description (`docs/plans/copilot-dual-client.md`, section 4).

A **lane** is (client, client version, OS). A **cell** is one lane on one install route. Every lane a PR claims must pass on **both** routes.

## Run it

Once per machine:
- git, Node.js with npm, Python 3.9 or later, and `claude` on `PATH`.
- Copilot signed in (`copilot login`); a fresh profile uses that sign-in.
- For the Claude cells, a token from `claude setup-token` in `CLAUDE_CODE_OAUTH_TOKEN` (a fresh Claude profile is not signed in). Keep it in your shell only; without it the Claude cells show "not run".

Then, from the clone, on Windows (PowerShell 7) and on Linux (WSL is fine):

```
python tests/live-test.py <plugin>                  # merged: the GitHub route installs from main
python tests/live-test.py <plugin> --ref <branch>   # a pull request: the GitHub route installs from its branch
```

Options: `--copilot 1.0.117,latest` (the default: the floor and the current version), `--no-claude`, `--keep` (keep the scratch folder and the session logs, to see why a check failed). Exit 1 means a cell failed. A run takes a few minutes.

The output is a Markdown table per run, already redacted: client versions, OS, route, the tested commit and pass/fail per check. Paste it into the pull request as is.

## What the script does

For each cell (Copilot at each version, then Claude; each on the GitHub route and the clone route):
1. **Tested commit.** The head of `--ref` on GitHub; the clone route uses a clone checked out at that same commit.
2. **Disposable profile** in a scratch folder: `COPILOT_HOME` and `COPILOT_CACHE_HOME`, or `CLAUDE_CONFIG_DIR`. Run from a scratch working folder, not the repo (whose `.claude/settings.json` disables proton).
3. **Pinned Copilot:** `npm install @github/copilot@<version>` into the scratch folder, started with `node`, with `COPILOT_AUTO_UPDATE=false`. Without that variable the pinned package runs a newer CLI it has cached, so `npx @github/copilot@<old>` alone does not pin. The cell fails unless `--version` shows the pinned version.
4. **Install** with the clients' own commands: `plugin marketplace add` (`draitchbar/aitchbar-ai-tools`, with `#<branch>` for a pull request, or the clone's path), then `plugin install <plugin>@aitchbar-ai-tools`.
5. **Source check.** The loaded folder (`plugin list --json`: Copilot `rootPath`, or `COPILOT_HOME/installed-plugins/...` for a GitHub install; Claude `readFromFolder`, else `installPath`) is the clone's `plugins/<plugin>` for the clone route and inside the profile for the GitHub route; Claude's `gitCommitSha`, where given, is the tested commit; every file of `plugins/<plugin>` at that commit is byte-equal in the loaded folder (git blob ids).
6. **Checks:** each of the plugin's prompts runs non-interactively (`copilot -p … --output-format json --trust-folder`; `claude -p … --output-format stream-json`) and is judged from the event log, never from the wording of the answer alone:
   - the session offers the skill, from the loaded folder (so a personal skill of the same name fails the check);
   - a prompt that doesn't name the skill must make the model load it (Copilot's `skill` tool, Claude's `Skill` tool);
   - the client exits 0 with an answer, matching a pattern where the check has one.

   Retries: a check that names the skill gets 2 tries (Copilot occasionally crashes at start); one that relies on the model choosing the skill gets 3, because small models choose it in only some runs. One load proves the client offers the skill; the table shows the tries used, e.g. `pass (2/3)`. Such a check is **recorded, not a gate**: whether a model picks a skill unasked depends on the model the client chooses (Copilot's automatic choice picked `misc:tldr` in 0 to 3 of 3 runs on the same bytes), so a miss shows as `recorded: …` and doesn't fail the run.

## Checks per plugin

Each plugin's PR adds its checks to `CHECKS` in `tests/live-test.py` and lists here what still needs a person.

### misc

| ID | Prompt | Pass |
|---|---|---|
| R2 | `/misc:tldr in Danish: <a short English text>` | the session offers `misc:tldr` from the loaded folder; the answer contains æ, ø or å, so the text after the skill name arrived |
| F4 | `tldr this please: <the same text>` | recorded, not a gate: whether the model loads `misc:tldr` itself, and on which try |

Nothing manual. Left out, because they test the model's summaries rather than the plugin in a client: no-argument, file and pasted-text summaries, `/compact`, and a live edit in the clone (the clone route's byte check already proves the clone's files are loaded).

## Redacted evidence

PR descriptions and results tables hold pass/fail, client versions, OS, route, commit SHAs and file hashes only. Never publish:
- raw paths: write `<home>`, `<clone>`, `<install dir>`;
- hook captures, payloads or session logs (`--keep` leaves them in the scratch folder only);
- sign-in output: URLs, codes, tokens, account or tenant names;
- page, file or folder names.

Examples in this repo use made-up names and reserved domains (`example.com`, `.invalid`).

## Floor

The Copilot floor starts at **1.0.117**, also the repo's contributor floor. If it fails and a later version passes, that version becomes the floor in the README, the ADR and the results, and the whole matrix reruns.

## Release gate

All required cells pass before merge; then merge with the claim. A new push to the pull request means a rerun.

If a client refuses the `#<branch>` ref, or the pull request merged first: merge without the claim for the affected lanes, rerun on `main`, and only then add **both** the README claim and the matching ADR status line, in a follow-up PR. Clone-route evidence from the PR's commit carries over to the merged commit `<merged-sha>` only if `git diff --quiet <sha> <merged-sha> -- plugins/<plugin>` shows the plugin tree unchanged; otherwise rerun both routes there.

ADR and status lines describe only what the PR's live run proved. A deferred cell keeps its claim waiting.

## Gotchas

- A fresh Copilot profile still loads some of your user-level customisation (custom agents, personal skills). The source check catches a personal skill that hides the plugin's.
- An untrusted folder under `-p` loads no plugin, silently: the script passes `--trust-folder`.
- A permission denial in prompt mode looks like a hook denial. Deny probes (proton) pre-allow the command against an isolated fake and check its marker file.
