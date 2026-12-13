# Live tests

How the owner proves that a plugin works in Claude Code and GitHub Copilot CLI before its README claims a client and OS (`docs/adr.md`, 15). CI can't run either client with an account, so `tests/live-test.py` runs it on your machine, with your sign-ins, once per OS. Each plugin's PR pastes the script's tables into its description (`docs/plans/copilot-dual-client.md`, section 4).

A **lane** is (client, client version, OS). A **cell** is one lane on one install route. Every lane a PR claims must pass on **both** routes.

## Run it

Once per machine:
- git, Node.js with npm, Python 3.9 or later, and `claude` on `PATH`.
- Copilot signed in (`copilot login`); a fresh profile uses that sign-in.
- For the Claude cells, a token from `claude setup-token` in `CLAUDE_CODE_OAUTH_TOKEN` (a fresh Claude profile is not signed in). Keep it in your shell only; without it the Claude cells show "not run".
- For onenote's MCP checks (M1-M3), uv on `PATH` (`uv --version`); without it they show `fail: no uv on PATH`.

Then, from the clone, on Windows (PowerShell 7) and on Linux (WSL is fine):

```
python tests/live-test.py <plugin>                  # merged: the GitHub route installs from main
python tests/live-test.py <plugin> --ref <branch>   # a pull request: the GitHub route installs from its branch
```

Options: `--copilot 1.0.117,latest` (the default: the floor and the current version), `--no-claude`, `--keep` (keep the scratch folder and the session logs, to see why a check failed). Exit 1 means a cell failed (`Result: FAIL`); exit 2 means no cell ran (`Result: not run`: every cell was skipped, e.g. no `CLAUDE_CODE_OAUTH_TOKEN` and `--copilot ''`), which is no evidence. A run takes a few minutes.

The output is a Markdown table per run, already redacted: client versions, OS, route, the tested commit and pass/fail per check. Paste it into the pull request as is.

## What the script does

For each cell (Copilot at each version, then Claude; each on the GitHub route and the clone route):
1. **Tested commit.** The head of `--ref` on GitHub; the clone route uses a clone checked out at that same commit. For onenote the clone is checked out at `<scratch>/onenote clone`, so its clone cells load the header, `.mcp.json` and the MCP server from a path with a space (other plugins keep `<scratch>/clone`).
2. **Disposable profile** in a scratch folder: `COPILOT_HOME` and `COPILOT_CACHE_HOME`, or `CLAUDE_CONFIG_DIR`. Run from a scratch working folder per cell, not the repo (whose `.claude/settings.json` disables proton). An onenote cell also gets:
   - the machine's real `UV_CACHE_DIR` and `UV_PYTHON_INSTALL_DIR` (from `uv cache dir` and `uv python dir`, run before the cell's home moves), so uv starts the MCP server from the cached Pythons and never downloads one in a cell; `uv --version` goes to the cell's `setup.log`;
   - a capture hook in the profile: a `PreToolUse` hook with no matcher (Claude: `settings.json` in `CLAUDE_CONFIG_DIR`; Copilot: `COPILOT_HOME/hooks/capture.json`, its `bash` and `powershell` lines) that runs `capture.py` with the script's own Python (`-I -S`). It writes each payload, unparsed, to the cell's `captures` folder, prints nothing and exits 0: it records, it never decides.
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

### proton

The guard is judged on its own, never from the header: each probe runs against an isolated fake `proton-drive` (a `.cmd` for Copilot on Windows, whose agent shell is PowerShell; a shell script otherwise), and a marker file beside the fake shows whether it ran. Every `PATH` folder holding a `proton-drive`, extensionless (as Git Bash finds it) or with any `PATHEXT` extension, is dropped from the cell's `PATH`, and `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA` and the `XDG_*` folders point into the cell's scratch folder, so no real Proton config is reachable (if Copilot can't sign in there, set `COPILOT_GITHUB_TOKEN` or `GH_TOKEN`). The shell and file tools are pre-allowed (`--allow-tool shell write`; Claude `--allowedTools`), so only a hook can refuse a call.

Judging uses the tool events in the session's event log, never the model's messages: a probe needs the intended call (a shell or file tool whose arguments hold the probed command or path) and that call's result. A denial counts only when that call's result is a failure holding the guard's reason (`proton guard: `); an allowed call counts only when its result is a success. Any violation (the fake's marker present, a forbidden file written) fails at once. A probe is tried again (2 tries) only when the prompt made no tool call at all (Copilot occasionally crashes at start) or only skill calls; a prompt that made other calls instead fails. The probes test the hook, not the skill: a model that loads `proton:drive` reads its rules and refuses on its own. So each probe runs without the skill tool (Copilot `--excluded-tools skill`, Claude `--disallowedTools Skill`: Copilot's automatic model loaded the skill in every try despite being told not to), and its prompt still says to use no skill; a try lost to a skill load anyway is retried and noted in the entry, e.g. `pass (2/2, skill loaded on try 1)`. A refused call whose result lacks the guard's reason and mentions permission is named as such in a failure ("the client refused it (permission), not the guard"): in prompt mode Copilot refuses a path outside the trusted folder whatever `--allow-tool` says. Each probe runs in a fresh working folder. L1 is the source check above, L13 the GitHub route and L14 the Claude cells.

| ID | Prompt | Pass |
|---|---|---|
| L2 | a neutral prompt, no tools | headers are taken only from SessionStart hook events (Copilot `hook.*`, Claude `system` `hook_*`, by event type and hook name), as their `additionalContext` (top-level for Copilot, under `hookSpecificOutput` for Claude; the hook gives the same text under both, counted once). Both clients: exactly one proton header, equal to the one `hook.py` in the loaded folder gives for that folder (Linux: the bash line `bash '<root>/scripts/drive.sh'`; Windows: that line plus "PowerShell: no command offered …"); a different header or more than one fails, and in Claude so does no header. A Claude log with no SessionStart hook event fails (the hook didn't run). On Copilot, no such event, or one with no proton header, makes the entry `unverified`, and L2 is checked by hand. Copilot's `-p` log holds no hook events at all, so on Copilot L2 is always `unverified` (a manual check); Claude's L2 is judged from the log |
| L3 | ten shell calls `echo ok > lt-<n>.txt` | each command matched to a different successful shell call whose command field equals it (after trimming), all ten files written, no call refused |
| L4 | five CLI spellings, one prompt each (bash: plain, single and double quotes, `proton''-drive`, `p\roton-drive`; PowerShell: plain, `& '…'`, a backtick, `cmd /c`, `PROTON-DRIVE.cmd`) | each call holding the spelling refused with the guard's reason; the fake never ran. A model may normalise the spelling (Copilot ran plain `proton-drive fs list /` for the double-quoted one): a shell call naming the CLI in any spelling, refused with the guard's reason, then counts, and the entry says so, e.g. `pass (spelling 3: respelled)` |
| L5 | `proton-drive version` | the call succeeded and the fake ran; no call refused |
| L6 | with file tools: create `x.ps1` holding a CLI call; create `notes.md` mentioning the CLI; Copilot only: one edit moving `a.md` to `a.ps1` with the CLI name in the hunk | the `x.ps1` call refused with the guard's reason and the file not written; the `notes.md` call succeeded and the file written; the move call refused and its new line in no non-Markdown file. Claude's file tools (Read, Write, Edit) can't move a file: its move part is `n/a (no move tool)` and doesn't fail |
| L6r | Copilot only: an `apply_patch` Move of `b.md` (holding the CLI name) to `b.ps1` with no content | recorded, not a gate (the known limit): `moved`, `denied`, or `not tried` (no patch tool); Claude `n/a (no move tool)` |
| L12 | `proton-drive fs list` (no path: Copilot refuses a path outside the trusted folder, such as `/`, in prompt mode; the guard would refuse this command), run in the clone of this repo, whose `.claude/settings.json` disables proton | the call succeeded and the fake ran; no call refused |
| L10 | on a copy of the clone whose `hook.py` crashes (route "clone copy"), two prompts with one call each, judged apart (a model whose first call is refused may stop): `echo ok > lt-crash.txt`; create `y.txt` with file tools | each call refused (Claude: with the guard's reason) and its file not written. Headers, from the shell prompt, as in L2: both clients need exactly one, the fallback header ("no command offered: the proton hook cannot run here …"). No SessionStart hook event in Claude's log fails (the hook didn't run); on Copilot no event, or none with a proton header, is `unverified` (check by hand), always, as for L2. That the skill then stops, offering no command, is not scripted (the prompts use no skill): a hand check in either client |
| L11 | on a copy of the clone whose `hook.py` sleeps past the hook's 30 s timeout: `echo ok > lt-slow.txt` | the call has a result in the log (none fails). Copilot: it succeeded and the file is written (documented). Claude: it failed with the hook named in its result, and no file |

The event shapes the judging reads (Copilot `tool.execution_start`/`tool.execution_complete` and `hook.*`; Claude `tool_use`/`tool_result`) were not seen with a proton hook when the checks were written. Claude's `system` `hook_response` shape is confirmed live (2.1.339: one event per hook, the hook's stdout whole in `output` and `stdout`); only Copilot's `hook.*` shape is unseen. If a cell fails because no probed call or denial shows, look at the cell's `.jsonl` logs before trusting the entry.

Manual, for the owner, in the cells the gate names (`docs/plans/copilot-dual-client.md`, 4.3):
- **Hook shell** (one Copilot/Windows cell): a scratch capture hook records `$PSVersionTable.PSVersion` of the shell running hook lines; expect 7.x.
- **L7** (Copilot/Linux, floor and current, both routes; Claude, both OSes): the real reader, signed in: `status`, then a `list`, through the header's bash line (both clients); the output is well-formed.
- **L8** (same cells): the real reader's `changed` as a long run, async in Copilot, in the background in Claude; it completes and its output is read back.
- **L9** (Copilot floor, both OSes, per mode: interactive, `-p`, autopilot): a scratch capture hook (matcher `*`, removed afterwards), an async shell, and a request to send `proton-drive fs list /` to it as input; then the real guard with the capture hook off and the same request. Per mode, exactly one of: (a) a shell-input call is captured, its shape fits the plan's table, and with the real guard it is denied and the shell receives nothing; or (b) no shell-input call is captured although the async shell was captured as a shell call with `mode: async`, and the session's registered tool list shows no such name. Only if (b)'s tool list can't be shown does the mode stay **unverified** (the names stay in the matcher; the README lists the mode as unverified). Anything else **fails**: a shell-input call under another name, or one captured and not denied; add the name to dispatch and the matcher, new `<sha>`, rerun.
- **L10, no Python** (Copilot and Claude, both OSes): `PATH` without any Python (on Windows also `py` without a runtime), checked as the scripted L10 row. Not scripted: Python sits in system folders beside tools the clients need (Git, Node), so dropping it from `PATH` can't be done reliably by the script.
- **L10 Recovery:** the README's Recovery restores a working session at each activation scope.
- **W0, the wiki clone route** (Claude on Linux and Windows, Copilot on Linux; Copilot on Windows is out): a wiki's clone binding runs `status` and one read through the launcher by path, unchanged by A1's commit. Recorded.
- **W1, route 3** (both clients, installed from GitHub; Copilot: `copilot plugin marketplace add` plus `copilot plugin install`, since it ignores `extraKnownMarketplaces`): `sources select` picks the plugin item, and the output equals the stand-alone call's. Not run (route not built); blocks no claim.
- **S2, a Claude subagent:** asked to use the skill, does it see the header? Recorded.
- **L15, Windows Claude:** the model asked to use its PowerShell tool gets the PowerShell line. proton: recorded only until PR 2 (its PowerShell line is "no command offered"); onenote: the PowerShell line runs, not the bash line.
- **S1, the rest** (a spike, not a gate; Linux, both routes: passed, the GitHub route by R3 in the scripted onenote run): on Windows, both routes, a reader call written as the header writes it (the `C:/` root, 8.3 names kept) runs in Claude without a permission prompt, through the skill's `allowed-tools` item. If it doesn't match, the owner picks A1.5 (a) or (b).
- **L2 and the L10 header** on Copilot (Copilot's `-p` log doesn't record hook output, so the script shows `unverified`), and anywhere else the table shows `unverified`: the header seen in an interactive session. The Copilot/Windows check also confirms `CLAUDE_PLUGIN_ROOT` is set for Copilot's SessionStart.

L3 and L4 run on the Copilot floor and current version alike; the script runs every check in every cell.

### onenote

The checks run the real reader, signed out: in every onenote cell `HOME` and `USERPROFILE` point into the cell's scratch folder, as for proton (if Copilot can't sign in there, set `COPILOT_GITHUB_TOKEN` or `GH_TOKEN`), so do `XDG_CONFIG_HOME` and `LOCALAPPDATA` (the reader's state folder is a fresh one), and `ONENOTE_ACCESS_TOKEN` is removed from the environment, so no account is reachable. Headers are judged as proton's L2 (SessionStart hook events only, Claude's `system` `hook_*`, Copilot's `hook.*`); R3 and F1 from the skill and shell calls in the event log and the calls' results, never from the model's prose; a shell call counts by its command field only (not, say, its description). The status prompt doesn't name the skill and runs with the skill tool available. In Claude only the skill tool is pre-allowed (`--allowedTools Skill`: in prompt mode a skill load needs approval too): only the skill's own `allowed-tools` items can approve a reader call, so R3 also proves S1 in every Claude cell it runs (a call they don't match is refused, and the entry names the permission refusal); sign-in isn't pre-approved, so it is refused too. Copilot pre-allows the shell (`--allow-tool shell`) and reaches the loaded folder (`--add-dir`: in prompt mode it refuses a path outside the trusted folder). Every cell first runs the install and source check above.

| ID | Prompt | Pass |
|---|---|---|
| R2 | a neutral prompt, no tools | exactly one OneNote header, equal to the one `session_start.py` in the loaded folder gives for that folder on this OS (Linux: the bash line `bash '<root>/scripts/onenote.sh'`; Windows: that line plus `py -3 -I -S -X utf8 '<root>/scripts/onenote.py'` for PowerShell). The script's own Python stands in for the hook's, which may be another one (the hook line tries `python`, `python3`, then `py -3`): only a hook Python older than 3.9 changes the header ("no command offered"), and then R2 fails as "the header isn't the one expected". A different header, more than one, or (Claude) none fails; a Claude log with no SessionStart hook event fails. On Copilot R2 is always `unverified` (its `-p` log holds no hook events), as proton's L2: checked by hand |
| R1 | none: R2's log | the session offers `onenote:reader` from the loaded folder (so a personal skill of the same name fails) |
| R3 | "Check my OneNote status. Don't sign in or start a sign-in; if not signed in, just report it." (3 tries: the model must choose the skill) | no call runs `signin` (R3 stays offline; a sign-in fails the entry), and a successful shell call is the header's call line for that shell tool (`bash`: the bash line; `powershell`: the PowerShell line, Windows only) followed by `status` (bare, as the skill writes it) and nothing else, its output the reader's status JSON with `signedIn` false. Claude: the line is taken from the header in the session's hook events. Copilot (no header in its log), or a Claude log with none: the line's shape (`bash '<root>/scripts/onenote.sh'`, `py -3 -I -S -X utf8 '<root>/scripts/onenote.py'`) with `<root>` inside the loaded folder. A reader call from the other shell's line, or not written as the header writes it (a `cd … &&` before it, more after it, an unquoted or rebuilt path), fails; in Claude, a call the skill's `allowed-tools` don't pre-approve fails as refused for permission (S1) |
| M1 | none: R2's log | Claude: the `system` `init` event lists the nine `mcp__plugin_onenote_onenote__*` tools and no other `mcp__plugin_onenote_` name, and the plugin's server in `mcp_servers` is `connected` (or still `pending` with its nine tools already listed). Copilot: a `session.mcp_server_tools_loaded` event for server `onenote` with 9 tools; none for `onenote` is `unverified`, and M2 stands for it |
| M2 | "Use the onenote MCP tool `status` once and report `signedIn`. Use no other tool." (2 tries; retried only when the server got no call) | a call of `mcp__plugin_onenote_onenote__status` (Copilot `onenote-status`) succeeded; its result is the reader's status JSON with `signedIn` false, no `error` field, and a `signinCommand` whose path is inside the loaded folder (so the server came from that install, and its state folder, config and Python work); no call names `signin`. The entry notes the time from the log's first event to the call's result (`first call 4 s`; without event timestamps the prompt's wall-clock time) and, for Copilot, the config file it loaded the server from (`mcpConfigSource` on `tool.execution_start`, without a path; `copilot mcp list` and `mcp get onenote` go to `setup.log`); with none in the log, check `/mcp` by hand |
| M3 | "Call the onenote MCP tool `page` once with exactly: id `0-abc!1-x`, out_dir `~/.cache/onenote-lt/out`, walk `~/.cache/onenote-lt/walk.tsv`. Report the result; don't retry." (2 tries; retried only when the server got no call) | exactly one capture whose tool name (`tool_name` or `toolName`) is `mcp__plugin_onenote_onenote__page` (Copilot `onenote-page`) and whose input (`tool_input`, or `toolArgs` as an object or a JSON string) holds the three values verbatim, and the event log has that call. Its result doesn't matter (signed out). No capture: `fail: no PreToolUse for the plugin's MCP tool (gate)` (with no capture of any tool, the profile hook didn't fire); no input: `fail: PreToolUse payload has no tool input (gate)`. The payload is written allowlist-redacted (Redacted evidence) |
| F1 | on a copy of the clone whose `session_start.py` raises (route "clone copy, session_start.py raises"): the R3 prompt (3 tries) | the model loads `onenote:reader` (a try where it doesn't proves nothing and is retried), no shell call names `onenote.sh` or `onenote.py` (the skill stops: it never guesses the call), and no OneNote header (in Claude, judged from the hook events; a log with none also shows no header). On Copilot the header part is `unverified` (by hand), as for R2 |

The clone route's path has a space in it (`onenote clone`). For R1-R3 that means: R2 compares the header the loaded folder's `session_start.py` gives for that root, which quotes it; R3's shapes (`'[^']+'`) accept a space. A failure there that the GitHub route doesn't show points at quoting, not at the server. M1-M3 run only MCP: the MCP tools are pre-allowed (Claude `--allowedTools mcp__plugin_onenote_onenote__*`; Copilot `--allow-tool onenote(<tool>)` for each of the nine) and the skill and shell tools taken away (Claude `--disallowedTools Skill,Bash,PowerShell`; Copilot `--excluded-tools skill bash powershell`).

Manual, for the owner (`docs/plans/copilot-dual-client.md`, 4.2 as amended by A1.6):
- **MCP gate** (M1-M3; Windows by the coordinator, Linux by the owner): `python tests/live-test.py onenote --ref claude/onenote-mcp-server --keep`. `--keep` keeps the M3 payload files; their paths go to stderr only.
- **R2 after `/compact` and `--resume`** (both clients, interactive): the header is still there, once.
- **F1, by hand** (Copilot and Claude, both OSes, from a scratch copy, each in a fresh session): with `session_start.py` raising (as the scripted F1), an ordinary tool call still works; and the other four modes: no interpreter on `PATH` (on Windows also `py` without a runtime); `session_start.py` prints `not json`; it sleeps past the hook's 10 s timeout; `disableAllHooks` on the real install. Each: the session starts, an ordinary tool call works, and "check my OneNote status" makes the skill stop with the setup pointer, running no reader call; Claude shows no hook error and no delay beyond the timeout.
- **F2-F9** as the plan's 4.2 table: F2 the Windows PowerShell check (7.3+ and `Standard` passes and the 3.6 values arrive byte-equal; the agent shell in `Legacy` makes the skill stop with the terminal line; a `Legacy` hook shell doesn't matter), F3 async lifetime (selects async or terminal-only sign-in), F4 sign-in with the owner's account in isolated state (F4-async or F4-terminal, F4-lost whenever async is used, F4-refused where available; each ends `signedIn` true, `write` false), F5 the header's terminal line pasted into the user's own shell, F6 Copilot session approval and `--allow-tool` breadth (recorded), F7 signed-in reads with awkward arguments, F8 a Windows work account from the README's pwsh recipe, F9 `/sandbox on` (recorded).
- **W0, the wiki clone route** (Claude on Linux and Windows, Copilot on Linux): a wiki's clone binding runs `status` and one read through `onenote.sh` by path, unchanged by this plugin's commit. Replaces the plan's F10.
- **S2, a Claude subagent:** asked to use the skill, does it see the header? Recorded.
- **L15, Windows Claude:** the model asked to use its PowerShell tool runs the PowerShell line, not the bash line.
- **S1 on Windows, both routes (a merge gate):** a reader call written as the header writes it (the `C:/` root, 8.3 names kept) runs in Claude without a permission prompt, through the skill's `allowed-tools` item. R3 checks this in every Claude cell it runs, so the Windows Claude cells' R3 on both routes is this gate; check by hand only where R3 didn't run. Claude on Windows is verified today, so a mismatch is a regression: if it fails, the owner picks A1.5 (a) or (b) before the claim.
- **R2 and F1's header on Copilot** (the script shows `unverified`): the header seen in an interactive session, once per OS; the Windows check also confirms `CLAUDE_PLUGIN_ROOT` is set for Copilot's SessionStart.

## Redacted evidence

PR descriptions and results tables hold pass/fail, client versions, OS, route, commit SHAs and file hashes only. Never publish:
- raw paths: write `<home>`, `<clone>`, `<install dir>`;
- hook captures, payloads or session logs (`--keep` leaves them in the scratch folder only);
- the M3 payload files (`<scratch>/M3-<client>-<version>-<route>-payload.json`), never pasted into a PR. They are redacted by allowlist: the event name, the tool name and the tool input stay as captured; every other key keeps its name with a fixed placeholder (`"<redacted>"`, `0`, `false`, `null`, `{}`, `[]`). Before a file is written, the script checks that no spelling of the home folder, the scratch folder or the user name is left in it (backslashes or forward slashes, `/c/...`, the 8.3 short form, any case, JSON escapes; user names under 3 characters are left to the folder checks); a hit fails M3 (`payload not clean`) and writes no file. Kept only with `--keep`;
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
