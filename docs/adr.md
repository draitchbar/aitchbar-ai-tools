# Architecture decisions

The decisions that shape this repo, numbered. An entry is never renumbered or deleted: a replaced decision is marked "Superseded by N", and a change to one is written into it with its date. Decisions inside a single pull request stay in its description (the squash commit on `main`); only decisions that shape the repo come here. Plans live in `docs/plans/` until their work is done.

Each entry: the decision, why, the alternatives turned down, and what it costs.

## 1. A plugin marketplace, installed from GitHub or a local clone
*2026-11-07; both install routes required since 2026-12-05; Copilot CLI routes since 2026-12-06; session header in both clients since 2026-12-08; one MCP config for both clients since 2026-12-13; `proton`'s MCP server since 2026-12-16.*

**Decision.** The repo is a Claude Code plugin marketplace (`.claude-plugin/marketplace.json`), one folder per plugin under `plugins/`. Every plugin must work when installed either way:
- **From GitHub:** `/plugin marketplace add draitchbar/aitchbar-ai-tools`, then `/plugin install <plugin>@aitchbar-ai-tools`. The plugin then runs from Claude Code's plugin cache.
- **From a local clone:** the clone added as a directory marketplace, updated with `git pull`.
- **In Copilot CLI:** from GitHub, `copilot plugin marketplace add draitchbar/aitchbar-ai-tools`, then `copilot plugin install <plugin>@aitchbar-ai-tools` (installed under `~/.copilot/installed-plugins/`); from a clone, `copilot plugin marketplace add <clone path>`, which loads the plugin live from the clone.

A plugin therefore never assumes where it's installed. Hooks find its files through `${CLAUDE_PLUGIN_ROOT}`, which both clients set, and scripts relative to themselves; a reader skill gets its call line from the plugin's own SessionStart header, in both clients (entry 13). Its README gives both routes. Since 2026-12-13, a plugin that offers MCP tools ships **one** `.mcp.json` at its root, which both clients read, with the plugin root passed in `args` through `${CLAUDE_PLUGIN_ROOT}`, never in `command`; `onenote` and `proton` ship one (entry 13).

**Why.**
- **GitHub:** the usual route for anyone, and no clone to keep.
- **A clone:** lets a change be tried on every machine before it's merged. It's also what wikis need today: wiki-tools' guard refuses every command that names `.claude/plugins/`, so a reader installed from GitHub can't be called from inside a wiki until wiki-tools allows it.
- **One MCP config (2026-12-13):** one file to change. The live gate showed both clients start the server from it on both install routes (Windows and Linux): Copilot CLI reads `.mcp.json` for a plugin without its Agent Plugins schema and expands `${CLAUDE_PLUGIN_ROOT}` in its `args`. Its `"tools": ["*"]` is for Copilot, which requires the key; Claude Code doesn't need it and starts the server with it.

**Turned down.** Supporting one route only: clone-only made GitHub installs second-class, and GitHub-only would break callers that use a clone today. A config file per client (2026-12-13): not needed once one file worked, and Copilot's Agent Plugins format, whose `mcp.json` is the documented one, would change how Copilot reads the whole plugin.

**Cost.**
- The owner's live run (`tests/live-test.py`, entry 15) tests one route per client, GitHub's by default (2026-12-17; before, both); CI tests neither.
- A permission rule written with a clone's absolute path doesn't match a GitHub install, so a README that gives such a rule gives one for each route.
- Copilot CLI reading a plugin's `.mcp.json` and expanding `${CLAUDE_PLUGIN_ROOT}` in it isn't documented, only live-checked (2026-12-13), so a Copilot update could break the MCP route; the live run catches that.

## 2. Each plugin stands alone
*2026-11-07.*

**Decision.** A plugin shares no file, script or helper with another plugin, and doesn't depend on one. Something two plugins need, such as the Python launcher, is copied, not shared. Tests are per plugin, with fakes in `tests/<plugin>/`.

**Why.** A plugin can't reliably find another plugin's folder. Coupled plugins can no longer be read, tested or changed alone.

**Turned down.** A shared helper library. A dependency from wiki-tools' `wiki` plugin on a reader here: it would need cross-marketplace dependencies and would couple the two repos.

**Cost.** Copies can drift, and a fix in one copy has to be carried to the others by hand.

## 3. Bash and standard-library Python, on Linux and Windows
*2026-11-07; Python everywhere since 2026-11-29 (entry 6); CI amended 2026-12-05; direct launch from PowerShell since 2026-12-09; MCP server started by uv since 2026-12-13.*

**Decision.**
- Shell scripts are POSIX-style bash that runs under Linux bash and Git Bash on Windows, without `jq` or GNU-only flags.
- Python is standard library only, 3.9 or later, started through a launcher that fails closed: it looks for a suitable interpreter on every call and refuses to run without one.
- **From PowerShell on Windows, readers are launched directly**, as `py -3 -I -S -X utf8 '<root>/scripts/<reader>.py'` in PowerShell 7.3 or later (Copilot CLI's shell, Claude Code's PowerShell tool); from bash they go through their `.sh` launcher. The direct launch has no version check and **doesn't fail closed on an old Python**: it may stop with a raw error. Readers are read-only, so that can't write; Python 3.9+ is a documented prerequisite. The `.sh` launchers stay unchanged and remain the readers' public entry (entry 5). So far `onenote` offers this line; `proton`'s reader doesn't yet.
- **An MCP server is started with uv** (2026-12-13): the client starts a reader's server (`onenote`'s, and since 2026-12-16 `proton`'s) as `uv run --no-config --script <root>/scripts/mcp_server.py`. uv is a prerequisite for the server only. The server stays standard-library Python 3.9+ (its inline script block lists no dependencies); since uv passes it no `-I -S -X utf8`, it sets up binary UTF-8 stdio and puts its own folder first on `sys.path` itself. The launcher rule above is unchanged for the CLI and the skill.
- Files use LF line endings, because Windows machines load the plugins straight from their clone.

**Why.** The same clone serves Linux and Windows. A standard-library-only plugin has nothing to install. The launcher doesn't cache the interpreter it found, because a cache file outside the plugin folder would be an unguarded file deciding what a pre-approved command runs. An MCP server is started by one command in one config file for both OSes: `uv` is the same name on Linux and Windows, where `python3` and `py` are not, and it finds a suitable Python itself; `--no-config` keeps a `uv.toml` or `pyproject.toml` near the working folder from changing how the server starts.

**Turned down.**
- PowerShell readers: the OneNote reader was rewritten from PowerShell (entry 6).
- Caching the interpreter path.
- A plugin `bin/` command: a bare name can be shadowed on `PATH`.
- A version gate inside each reader for the direct launch: a refusal outside the supported interface, for no write risk.
- For the MCP server (2026-12-13): `python3` or `py -3` as its command (no one name for both OSes in one config); the `.sh` launcher (it needs bash, which Copilot CLI on Windows doesn't assume); the `mcp` SDK (a dependency).

**Cost.** CI runs the latest Python 3 only, plus PowerShell 7 on Windows (since 2026-12-05), so nothing checks the stated 3.9 minimum; that was accepted. Starting the launcher costs about 0.1–0.3 s per call on Windows. The MCP tools need uv, one more prerequisite, and its first start may download a Python (network, a slow first start). Under uv the server runs without `-I`, so `PYTHONPATH` applies to it and the user site may.

## 4. Readers are read-only through guardrails, not a security boundary
*2026-11-07 (Proton), 2026-11-29 (OneNote); the planned Google reader removed 2026-12-20 (entry 8).*

**Decision.** Every reader is read-only. Read-only rests on layers in the plugin itself:
- **What the reader sends:** an allowlist of operations (Proton), or fixed GET-only requests (OneNote). Caller text reaches the service only as checked IDs and paths.
- **A scope check,** where the service offers read-only credentials. OneNote accepts `Notes.Read` and nothing more.
- **The plugin's own `PreToolUse` hook,** where the service's CLI could write. It keeps the model from running the CLI directly or touching its config, in every session where the plugin is enabled.

A change that weakens any of these says so in its commit message. A repo whose own edits the hook would refuse, such as this one and wiki-tools, disables the plugin in its `.claude/settings.json`.

**Why.** Proton has no read-only credentials. Putting read-only in the plugin makes it hold in every session, not only inside wikis.

**Turned down** (for Proton, 2026-11-07):
- a separate reader account with the folders shared as viewer;
- deny rules in user settings, which a full path or `env` gets past;
- a separate OS user or sandbox, out of proportion.

**Cost.** These are guardrails: text matching misses a quoted or renamed command, a variable or a copied binary. The Proton hook matches its CLI name anywhere in a call, which brings false positives in repos that discuss the CLI.

## 5. Readers are general, with a versioned public interface
*2026-11-07; reworded 2026-12-05: the repo depends on no caller; MCP tools and walk rows added 2026-12-13; `proton`'s MCP tools and the stderr notes added 2026-12-16.*

**Decision.** The readers know nothing of their callers. A caller passes the scope (Proton's `--root`, the folder or label to read) and gets task-level commands with fixed output.

**The interface** is a reader's:
- commands and arguments;
- output fields and format;
- exit codes and `status` fields;
- the formats its golden files pin: `tests/proton/interface.golden` and `tests/onenote/*.golden`;
- its MCP tools, where it offers them (2026-12-13 `onenote`, 2026-12-16 `proton`): the server key (the plugin's name), the tool names (the command words), their inputs (the options in snake_case) and results. A result's first text item is the CLI's stdout; a refusal is an `isError` result with the CLI's message. `proton` adds a second text item with the reader's notes from stderr, when there are any (2026-12-16). `onenote`'s `status` adds `signinCommand`, the one field a server adds; `proton`'s adds none, since its refusal names the sign-in command. Pinned by `tests/onenote/mcp-tools.json` and `tests/proton/mcp-tools.json`;
- `onenote`'s walk-row format (`--walk`, 2026-12-13), pinned by `tests/onenote/walk-rows.tsv`.

**How it changes:**
- Within one interface version it only grows: new commands or fields.
- Renaming, removing or changing the meaning of anything is a new interface version.
- A new version replaces the old one in the same pull request; old interfaces are not kept. It always comes with a **migration path for the repos that rely on it**: what a caller changes, and how it can tell which version it has: an `"interface": N` field in the reader's `status`. No reader has it yet; one gets it with its first new interface version. The path goes in the pull request and in the reader's README.
- A golden file changes only with such a change, and is never regenerated to make a test pass. The same holds for both plugins' `mcp-tools.json` and `walk-rows.tsv`.
- The MCP tools and walk rows (2026-12-13), `proton`'s MCP tools and its stderr notes (2026-12-16) were additions: no new version, no `interface` field.

wiki-tools is one caller, not a special case.

**Why.** A reader is useful in any session and to any repo. Keeping callers out of the reader puts a change in a CLI in one place, and an interface that only grows within a version lets callers rely on it without coordinating every change. MCP tools named by the command words, with the CLI's output as their results, keep one interface rather than two (2026-12-13). The stderr notes (2026-12-16) keep a walk's "skipped" note, which a caller needs to know the walk wasn't complete, without changing the first item.

**Turned down.** A reader that reads a caller's own files, such as a caller's own config file. That is stronger, because a session can't choose its own scope, but it couples the reader to that caller. Passing the scope as an argument was accepted as weaker: leaving a root out is a scope slip, not a write. MCP tools with results of their own shape, or a sign-in tool (2026-12-13): a second interface to keep in step, and sign-in stays in the user's own terminal.

**Cost.** An interface change costs a design pass and a migration path. Callers still have to make their side of it. Since 2026-12-13 the tool list and the walk-row format count too: renaming a tool or changing the hash rule is a new interface version.

## 6. OneNote: one reader in Python
*2026-11-29.*

**Decision.** One read-only OneNote reader, `plugins/onenote`, in standard-library Python. It replaced the earlier PowerShell reader here and a personal Graph-SDK reader.
- **Format:** `page.txt` keeps the earlier reader's format byte for byte. The goldens were rendered by that reader and are never regenerated from `onenote.py`.
- **Accounts:** one per machine, a personal one or a work one through the user's own app registration.
- **Tokens:** encrypted with DPAPI on Windows, a `600` file in a `700` folder on Linux. *Since 2026-12-14:* in a cloud environment with no token file, `ONENOTE_REFRESH_TOKEN` selects a refresh mode: `network-secret` lets the environment's secret proxy supply the refresh token, any other value is the token. The access token is kept in memory only and nothing is written. `export-refresh`, refused inside Claude Code and Copilot and never an MCP tool, is the one command that prints a token, for the user to paste into that secret.
- **Requests:** GET-only to `graph.microsoft.com`, with a check on every hop; attachments only from Graph's OneNote resource links.

**Why.** It was two readers for one job, with PowerShell tying them to Windows.

**Cost.** Reproducing .NET's text rules in Python, pinned by the goldens. On Linux the token is unencrypted and relies on disk encryption. *Since 2026-12-14:* a refresh token is usable inside that environment for up to 90 days (less with federated sign-in; a password change ends it), and any process there can redeem it. Revoking it: a work account, by signing out of all sessions (the user's revokeSignInSessions; minutes); a personal account, by removing the app at account.live.com/consent/Manage or Sign out everywhere (up to 24 hours). An access token already issued lasts about an hour more.

## 7. Proton: the official CLI behind the reader
*2026-11-07, replacing a 2026-11-01 choice of a third-party MCP server; its own MCP server since 2026-12-16.*

**Decision.** `plugins/proton` reads Proton Drive through the official `proton-drive` CLI:
- **Allowlisted operations:** `list`, `info`, `size` and single-file `download`, plus its own `changed` walk and `status`.
- **Download target:** downloads only below the user cache folder.
- **Walk:** since 2026-11-09, the walk lists up to 6 folders at once. Output order and messages stay as before, and subfolders get no separate `info` call.
- **MCP server** (2026-12-16): the reader's commands as MCP tools (entries 5 and 13), through `drive.main` in-process, so the allowlist and checks above apply to every call. Never sign-in.

**Why.** The plugin can carry the safeguards that third-party servers lacked (entry 4). The walk was slow: about 3.5 s per folder, one after another. The 2026-11-01 third-party server lacked these safeguards; the plugin's own server is the reader, so it carries them.

**Cost.** The CLI's output and syntax are recorded and checked (`status`), so a CLI update can stop the reader until it's reviewed.

## 8. Google: a reader on gws that accepts a broader sign-in
*2026-12-03; scope rule changed 2026-12-04. Withdrawn 2026-12-20, never built.*

**Withdrawn.** wiki-tools, the caller this reader was planned for, now uses Google's own remote MCP servers directly, so no reader is needed here. The rest of this entry is kept as history.

**Decision.**
- **One plugin,** `google`: a shared core with a module and a skill per service (Drive, Gmail), built on the `gws` CLI.
- **The gate:** the sign-in isn't narrowed to read-only. A command runs when its service has a read scope, and `status` reports the write-capable scopes under `"writable"`.
- **Read-only** then rests on the reader's fixed GET-only method table and the plugin's hook (entry 4).
- **Not named `gws`:** the hook and wiki-tools' guard refuse that word.

**Why.** The owner keeps the existing sign-in for other uses of `gws`. One shared sign-in serves every service, and the runner, gate and hook can't be shared across plugins (entry 2).

**Turned down.** An exact allowlist of read-only scopes, which would have required a read-only re-sign-in. A plugin per service.

**Cost.** The token can write, send and delete. Getting past the hook, or a bug in the reader, could change Drive or send mail.

## 9. Tests use fakes; live tests are the owner's
*2026-11-07.*

**Decision.** Tests never call a real CLI or account. They run against fakes in `tests/<plugin>/`, in-process where they can (faster under Git Bash on Windows, 2026-11-29). Anything that needs a real account is a live test: the owner signs in and runs the steps, and an agent reads only output with account details hidden. Any change to a plugin's scripts or hooks comes with a test.

**Why.** No account data in a public repo or in CI, and tests that run the same on every machine.

**Cost.** A fake can drift from the real service. Recorded behaviour, `status` checks and live tests catch that.

## 10. A public repo with a fresh history and anonymous commits
*2026-11-28; the Claude push hook removed 2026-12-05 (entry 14).*

**Decision.**
- **History:** the repo went public from one cleaned commit. The old history stays in a private archive repo.
- **Commit emails:** every author, committer and trailer email is a GitHub noreply address. `scripts/check-commit-emails.sh` checks this in the pre-push hook and as a required CI job.
- **`main`:** protected by a ruleset. It requires a pull request and the `lint`, `emails` and `test` checks, and only squash merges are allowed. `.githooks/pre-push` catches a push to `main` locally; the Claude hook that also did was removed on 2026-12-05 (entry 14).
- **Review:** Claude reviews each pull request, with comments only.
- **Contributors:** issues and pull requests are limited to collaborators.

**Why.** Earlier commits carried personal names and addresses, and GitHub keeps old commits reachable after a force push.

**Turned down.**
- Rewriting the history.
- A personal-data scan like wiki-tools': anonymous emails were enough here.
- Checking emails in the Claude review: it reads only the diff (2026-11-28, #3).
- A `SECURITY.md` with private vulnerability reporting: there is one contributor.

**Cost.** The repo's earlier history and its design notes aren't public.

## 11. Plans, decisions and work that needs a plan
*2026-12-05.*

**Decision.**
- **Plans** go in `docs/plans/<slug>.md` and are deleted when their work is done.
- **Decisions that shape the repo** go in this file, written with the last task of the work that made them. Smaller decisions stay in the pull request description.
- **Too big to fix:** an issue that is worth doing but needs a plan first gets the `needs-plan` label and a comment saying why, and stays open. There is no roadmap file.

**Why.** One place for each: plans while work is open, decisions afterwards. A label is lighter than a roadmap file edited by pull request.

**Turned down.** Plans inside plugin folders (the Google plan moves to `docs/plans/`). A `docs/roadmap.md`, as in wiki-tools. One file per decision under `docs/adr/`.

## 12. The agent pull request skills are this repo's own
*2026-12-05.*

**Decision.** `fix-issues-ai` and `implement-feature-ai` are adapted from wiki-tools as project skills in `.claude/skills/`, written for this repo: its commands, CI jobs, golden files and readers named directly. What they share is in `.claude/skills/agent-pr-flow.md`. `implement-feature-ai` keeps its design step: a reviewed design pull request, merged before any code, with designs graded on maintenance cost first.

They run on their own and ask the owner only when they aren't confident and the choice is hard to revert. They always ask before:
- adding or changing an entry in this file;
- a large increase in maintenance cost or complexity: a new mechanism, a shared helper, new options, or more than about 150 lines.

Live checks run through the readers on the owner's real accounts. The owner is needed only to sign in.

**Why.** A general `dev` plugin that described each repo through a profile was tried and closed on 2026-12-04, as too dependent on the details of the repo for what it gave.

**Turned down.** The general plugin. A third skill for designs. A roadmap file. Asking about every choice, which wiki-tools tried first and dropped.

**Cost.** The skills name this repo's commands and files, so a change to CI, a plugin's layout or a safeguard may need a matching change in `agent-pr-flow.md`.

## 13. Copilot CLI is a target alongside Claude Code
*2026-12-04; one session header for both clients since 2026-12-08; readers through MCP in both clients since 2026-12-13.*

**Decision.** New and existing plugins are written for Claude Code and GitHub Copilot CLI from one folder:
- hooks have a `powershell` line next to the `command` line and read both clients' tool names and fields; a guard denies with a JSON decision and fails closed with exit 2;
- skills that call a plugin script (the readers) get their call line, in both clients, from the plugin's SessionStart header: one JSON object with the same text under Copilot's key and Claude's, with a call line per shell (the `.sh` launcher for bash; `py -3` direct for PowerShell, on Windows), and stop when there is none. Skill bodies don't name `${CLAUDE_PLUGIN_ROOT}`. A skill that calls no script (e.g. `misc`) needs neither. (The same context shape as wiki-tools' entry 23, with a call line per shell.)
- readers stay callable without any skill or header, as `<py> -I -S -X utf8 <reader>.py` or through their `.sh` launcher, which is how wiki-tools runs them (entry 5);
- readers also reach both clients through MCP (2026-12-13 `onenote`, 2026-12-16 `proton`): the plugin's one MCP server (entries 1 and 3) offers only the read commands, never sign-in, under each client's name for it (`mcp__plugin_<plugin>_<server>__<tool>` in Claude Code, `<server>-<tool>` in Copilot CLI). A caller that binds the reader uses those tools, not a script path; the header route stays for sessions without them;
- no hook answers `allow`; Copilot asks per call;
- PowerShell 7.3+ with default argument passing is the Windows baseline for Copilot.

The conventions are shared as documentation and tests, not code (entry 2).

**Why.** The owner uses both. MCP (2026-12-13) gives a caller and a model the same named tools in both clients and on both OSes, with no shell call into a plugin folder and no quoting rule, and each client's `PreToolUse` hook sees a call's inputs.

**Turned down.** (2026-12-13) MCP as the only route: it would make uv a prerequisite for every use and drop the skill's route that works today.

**Cost.** Copilot lets a call through when a hook times out, so a guard must stay fast. Not met yet: `proton`'s reader has no PowerShell line on Windows (its guard and session header run on both OSes). `proton` is claimed in Copilot on Windows since 2026-12-17, with its reader through MCP only; `onenote` on Linux since 2026-12-17 and on Windows since 2026-12-24. `misc` meets this since 2026-12-06, live-checked on Copilot 1.0.117 and 1.0.121 (Windows, Linux), both routes. The MCP route (2026-12-13) needs uv (entry 3); its live gate passed on Windows (Claude Code 2.1.346) and Linux (Claude Code 2.1.345), with Copilot 1.0.117 and 1.0.125 on both, both routes. `proton`'s MCP route (2026-12-16) passed its live gate on Linux (Claude Code 2.1.348, Copilot 1.0.117 and 1.0.128, both routes) and on Windows (Claude Code 2.1.350, Copilot 1.0.128, both routes, from two runs of the same plugin bytes); the CLI must be on the `PATH` the client starts with.

## 14. Two coding agents, one set of rules
*2026-12-05.*

**Decision.** The repo is developed from Claude Code and GitHub Copilot CLI alike.
- **Rules:** `AGENTS.md` holds them; `CLAUDE.md` is the single line `@AGENTS.md`.
- **Skills:** only in `.claude/skills/`, read by both agents.
- **No file only one agent reads:** no `.github/copilot-instructions.md`, `.github/skills`, `.github/agents` or `.github/copilot/settings.json`; no symlinks; no repo agent hooks or committed permissions.
- **Enforcement** stays where both agents meet it: the pre-push hook, CI and the review.
- **Not used:** Copilot's cloud agent, `/delegate` and GitHub MCP write tools: they commit on GitHub past the push hook.

**Why.** One source of truth. Imports, not symlinks, which don't work well on Windows. The same pattern as wiki-tools.

**Turned down.**
- Copies or symlinks of the rules files.
- Copilot-only files.
- A guard hook for both agents.

**Cost.** Copilot reads the rules twice (harmless). Claude loses its in-session push block. Plugin hooks (the `proton` guard) are unaffected: this entry is about the repo's own agent files.

## 15. Client support is claimed per plugin, per OS, after a live run
*2026-12-05.*

**Decision.** A plugin's README names a client and OS only after that plugin passed the scripted live run (`tests/live-test.py`, `docs/live-tests.md`) on it: disposable client profiles, the current client versions, one install route (GitHub's by default) and a byte comparison of the loaded files. The run is repeated only when the plugin's hooks, MCP config or install route change; docs and ordinary reader changes rely on CI. A failure from outside the plugin doesn't block the claim if that check passed in another run of the same plugin files. The record is one line in the plugin's README: client, OS, date. (2026-12-17: made lighter. Until then it also took both install routes, a rerun for every plugin change that touches a client, and a list of checks by hand; until 2026-12-16 also the Copilot floor 1.0.117.)

**Why.** CI can't run either client with an account; recorded behaviour from another repo isn't proof for this one.

**Turned down.**
- Claiming both clients on the strength of CI and fakes.
- A shared results file.

**Cost.** A break between runs, from a client update or on the route that wasn't run, shows up in use, not before. Only the current Copilot is tested, so READMEs name no minimum Copilot version, and an older one may not work.

## 16. Long calls in an MCP server: cancel, progress and ping
*2026-12-19.*

**Decision.** A plugin's MCP server with calls that can run long (a walk, an export) must support:
- **Cancel:** `notifications/cancelled` stops the call it names, running or waiting, and it gets no answer. So do the end of stdin and SIGTERM, for every call. A server that renews a token itself (`onenote`) never stops between redeeming the old one and saving the new one. On Windows SIGTERM can't be handled; there the end of stdin is the clean stop.
- **Progress:** a long call made of steps it can count (`proton`'s `changed`, `onenote`'s `section-export`) sends `notifications/progress`, at most about one a second, to a client that gave a `progressToken`.
- **Ping:** everything that isn't a tool call is answered at once, also while a call runs.

A call's result is the same with or without progress. Each server has its own copy of the code (entry 2): `proton` and `onenote` since 2026-12-19.

**Why.** A server that handles one message at a time keeps working on a call its client gave up on, and every later call waits behind it. Measured 2026-12-19 on Linux with a test server, one run each: when a call passed the client's time limit, Claude Code 2.1.353 and Copilot CLI 1.0.121 both sent `notifications/cancelled`; with progress arriving, Copilot CLI let the call finish, while Claude Code still ended it at its limit.

**Turned down.**
- Only advising callers to make smaller calls: it doesn't free a server that is already stuck.
- MCP tasks or background jobs the caller polls: new tools and state for something the two clients already handle.
- Running tool calls in parallel: `onenote`'s server captures a call's output process-wide, and one at a time is simpler to stop safely.

**Cost.** Threads and signal handling in each server, and the same fix made twice. `onenote` waits for a request already under way, so a stop can take as long as that request; `proton` kills its CLI processes instead. A script that pipes requests in must keep stdin open until it has the answers.
