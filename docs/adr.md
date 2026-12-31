# Architecture decisions

The decisions that shape this repo, numbered. An entry is never renumbered or deleted: a replaced decision is marked "Superseded by N", a withdrawn one says why. An entry says what holds now, in at most 250 words, heading and date line not counted; the date line gives the first date and the latest change, and earlier wording is in git. Decisions inside a single pull request stay in its description (the squash commit on `main`); only decisions that shape the repo come here. Plans live in `docs/plans/` until their work is done. How the plugins are built is in `docs/architecture.md`.

Each entry: the decision, why, the alternatives turned down, and what it costs.

## 1. A plugin marketplace, installed from GitHub or a local clone
*2026-11-07; last changed 2026-12-31.*

**Decision.** The repo is a Claude Code plugin marketplace (`.claude-plugin/marketplace.json`), one folder per plugin under `plugins/`. Every plugin must work installed either way, in both clients (13):
- **from GitHub:** it then runs from the client's own copy;
- **from a local clone.**

A plugin never assumes where it is installed. Hooks find its files through `${CLAUDE_PLUGIN_ROOT}`, which both clients set, scripts relative to themselves, and a reader skill through the session header (13). A plugin with MCP tools ships **one** `.mcp.json` at its root, which both clients read, with the plugin root in `args`, never in `command`. READMEs give the GitHub route, `CONTRIBUTING.md` the clone's.

**Why.** GitHub is the usual route. A clone lets a change be tried before it is merged, and wikis need it today: wiki-tools' guard refuses every command that names `.claude/plugins/`, where a GitHub install runs.

**Turned down.**
- One route only: clone-only makes GitHub installs second-class, GitHub-only breaks callers that use a clone.
- An MCP config per client: one file works in both.
- Copilot's Agent Plugins format: it changes how Copilot reads the whole plugin.

**Cost.**
- The live run tests one route per client (15); CI tests neither.
- A permission rule with a clone's absolute path doesn't match a GitHub install, so a README that gives such a rule gives one for each route.
- That Copilot reads `.mcp.json` and expands `${CLAUDE_PLUGIN_ROOT}` in it is live-checked, not documented: an update could break it, and the live run would show it.

## 2. Each plugin stands alone
*2026-11-07; last changed 2026-12-30.*

**Decision.** A plugin shares no file, script or helper with another plugin, and doesn't depend on one. Something two plugins need, such as the Python launcher, is copied, not shared. Tests are per plugin, with fakes in `tests/<plugin>/`, but for one that compares the copies (`tests/test_plugin_copies.py`): a deliberate change to one plugin's copy needs the other changed too, or the test's list of differences extended.

**Why.** A plugin can't reliably find another plugin's folder. Coupled plugins can no longer be read, tested or changed alone.

**Turned down.** A shared helper library. A dependency from wiki-tools' `wiki` plugin on a reader here: it would need cross-marketplace dependencies and would couple the two repos.

**Cost.** A fix in one copy has to be carried to the others by hand. Copies can drift: the test compares the launchers and MCP servers of `onenote` and `proton` and lists the intended differences.

## 3. Bash and standard-library Python, on Linux and Windows
*2026-11-07; last changed 2026-12-16.*

**Decision.**
- Shell scripts are POSIX-style bash for Linux bash and Git Bash on Windows, without `jq` or GNU-only flags. Files use LF: Windows machines load the plugins from their clone.
- Python is standard library only, 3.9 or later, started through a `.sh` launcher that looks for a suitable interpreter on every call and fails closed. The launchers are the readers' public entry (5).
- From PowerShell 7.3 or later on Windows a reader is launched directly: `py -3 -I -S -X utf8 '<root>/scripts/<reader>.py'`. This has no version check and doesn't fail closed, but a reader can't write. `onenote` offers the line, `proton` not yet.
- An MCP server is started with uv: `uv run --no-config --script <root>/scripts/mcp_server.py`. Its script block lists no dependencies.

**Why.** One clone serves both OSes. A cached interpreter path would be an unguarded file deciding what a pre-approved command runs. `uv` has one name on both OSes and finds a Python; `--no-config` ignores a nearby `uv.toml` or `pyproject.toml`.

**Turned down.** PowerShell readers (6). A plugin `bin/` command: a bare name can be shadowed on `PATH`. A version gate in each reader: no write risk. For the server: `python3` or `py -3` (no name fits both OSes), the launcher (it needs bash), the `mcp` SDK (a dependency).

**Cost.** CI runs only the latest Python, so nothing checks 3.9. A launcher start takes 0.1–0.3 s on Windows. The MCP tools need uv, whose first start may download a Python, and the server runs without `-I`.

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
*2026-11-07; last changed 2026-12-16.*

**Decision.** The readers know nothing of their callers; wiki-tools is one caller, not a special case. A caller passes the scope (such as `proton`'s `--root`) and gets task-level commands with fixed output.

**The interface** (commands, output, exit codes, MCP tools, walk rows) is listed in full in `docs/architecture.md`, "The readers' interface".

**How it changes:**
- Within one version it only grows: new commands or fields. Renaming, removing or changing the meaning of anything is a new version.
- A new version replaces the old one in the same pull request, with a **migration path for the repos that rely on it**, there and in the reader's README: what a caller changes, and how it can tell which version it has. That is an `"interface": N` field in `status`, from a reader's first new version.
- A golden file (`mcp-tools.json` and `walk-rows.tsv` too) changes only with the interface, and is never regenerated to make a test pass.

**Why.** A reader is useful to any repo, and callers can rely on it without coordinating every change.

**Turned down.** A reader that reads a caller's own config: stronger, since a session can't choose its scope, but coupled to that caller; leaving out a root is a scope slip, not a write. MCP results of their own shape: a second interface to keep in step. A sign-in tool: sign-in stays in the user's own terminal.

**Cost.** A change costs a design pass and a migration path, and callers make their side.

## 6. OneNote: one reader in Python
*2026-11-29; last changed 2026-12-14.*

**Decision.** One read-only OneNote reader, `plugins/onenote`, in standard-library Python.
- **Format:** `page.txt` keeps the earlier PowerShell reader's format byte for byte. That reader rendered the goldens; they are never regenerated from `onenote.py`.
- **Accounts:** one per machine, a personal one or a work one through the user's own app registration.
- **Tokens:** encrypted with DPAPI on Windows, a `600` file in a `700` folder on Linux.
- **Cloud environments:** with no token file, `ONENOTE_REFRESH_TOKEN` selects a refresh mode. `network-secret` lets the environment's secret proxy supply the refresh token; any other value is the token. The access token stays in memory and nothing is written.
- **`export-refresh`** is the one command that prints a token, for the user to paste into that secret. It is refused inside Claude Code and Copilot CLI and never an MCP tool.
- **Requests:** GET-only to `graph.microsoft.com`, checked on every hop; attachments only from Graph's OneNote resource links.

**Why.** There were two readers for one job, one here and a personal one, and PowerShell tied this one to Windows.

**Cost.** .NET's text rules are reproduced in Python, pinned by the goldens. On Linux the token is unencrypted and relies on disk encryption. In a cloud environment any process can redeem the refresh token, for up to 90 days; how to revoke it, and how long that takes, is in the plugin's README.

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
*2026-12-03; withdrawn 2026-12-20, never built.*

**Withdrawn.** wiki-tools, the caller this reader was planned for, uses Google's own remote MCP servers directly, so no reader is needed here.

## 9. Tests use fakes; live tests are the owner's
*2026-11-07.*

**Decision.** Tests never call a real CLI or account. They run against fakes in `tests/<plugin>/`, in-process where they can (faster under Git Bash on Windows, 2026-11-29). Anything that needs a real account is a live test: the owner signs in and runs the steps, and an agent reads only output with account details hidden. Any change to a plugin's scripts or hooks comes with a test.

**Why.** No account data in a public repo or in CI, and tests that run the same on every machine.

**Cost.** A fake can drift from the real service. Recorded behaviour, `status` checks and live tests catch that.

## 10. A public repo with a fresh history and anonymous commits
*2026-11-28; last changed 2026-12-30.*

**Decision.**
- **History:** the repo went public from one cleaned commit. The old history stays in a private archive repo.
- **Commit emails:** every author, committer and message email is a GitHub noreply address, and no message links to a Claude session. `scripts/check-commit-emails.sh` checks this in the pre-push hook and as a required CI job, which also checks the pull request's title and description: they become the commit on `main`.
- **`main`:** protected by a ruleset. It requires a pull request and the `lint`, `emails` and `test` checks, and only squash merges are allowed. `.githooks/pre-push` catches a push to `main` locally.
- **Review:** Claude reviews each pull request, with comments only. It mentions personal data it happens to see, as advice.
- **Contributors:** issues and pull requests are limited to collaborators.

**Why.** Earlier commits carried personal names and addresses, and GitHub keeps old commits reachable after a force push.

**Turned down.**
- Rewriting the history.
- A personal-data scan like wiki-tools': anonymous emails were enough here.
- Checking emails in the Claude review: it read only the diff (2026-11-28, #3).
- A `SECURITY.md` with private vulnerability reporting: there is one contributor.

**Cost.** The repo's earlier history and its design notes aren't public.

## 11. Plans, decisions and work that needs a plan
*2026-12-05; last changed 2026-12-30.*

**Decision.**
- **Plans** go in `docs/plans/<slug>.md` and are deleted when their work is done.
- **Decisions that shape the repo** go in this file, written with the last task of the work that made them. An entry says what holds now, in at most 250 words; its history is in git. Smaller decisions stay in the pull request description.
- **Too big to fix:** an issue that is worth doing but needs a plan first gets the `needs-plan` label and a comment saying why, and stays open. There is no roadmap file.

**Why.** One place for each: plans while work is open, decisions afterwards. A label is lighter than a roadmap file edited by pull request. Short entries get read.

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
*2026-12-04; last changed 2026-12-31.*

**Decision.** Plugins are written for Claude Code and GitHub Copilot CLI from one folder:
- **Hooks** have a `powershell` line next to the `command` line and read both clients' tool names and fields. A guard denies with a JSON decision and fails closed with exit 2. No hook answers `allow`; Copilot asks per call.
- **Reader skills** get their call line from the plugin's SessionStart header: one JSON object with the same text under both clients' keys and a call line per shell. Without a line they use the MCP tools, where the skill says so, or stop. Skill bodies don't name `${CLAUDE_PLUGIN_ROOT}`.
- **Without skill or header** a reader stays callable as `<py> -I -S -X utf8 <reader>.py` or through its launcher, as wiki-tools does (5).
- **MCP:** a plugin's one server offers only the read commands, never sign-in. A caller that binds the reader uses those tools, not a script path; the header is for sessions without them.
- **PowerShell 7.3 or later** with default argument passing is Copilot's baseline on Windows.

The conventions are shared as documentation and tests, not code (2).

**Why.** The owner uses both clients. MCP gives the same tools in both, with no quoting rule, and each client's `PreToolUse` hook sees a call's inputs.

**Turned down.** MCP as the only route: every use would need uv.

**Cost.** Copilot lets a call through when a hook times out, so a guard must stay fast. `proton` has no PowerShell line yet, so on Windows Copilot reaches it only through MCP.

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
- **Cancel:** `notifications/cancelled` stops the call it names, running or waiting, without an answer. The end of stdin and SIGTERM do that to every call. A server that renews a token itself (`onenote`) never stops between redeeming the old one and saving the new one. On Windows only the end of stdin is a clean stop.
- **Progress:** a long call made of steps it can count (`proton`'s `changed`, `onenote`'s `section-export`) sends `notifications/progress`, at most about one a second, to a client that gave a `progressToken`. The result is the same without.
- **Ping:** everything that isn't a tool call is answered at once, also while a call runs.

**Why.** A server that handles one message at a time keeps working on a call its client gave up on, and later calls wait behind it. Both clients cancel a call that passes their time limit; with progress, Copilot CLI lets it finish.

**Turned down.**
- Only advising smaller calls: a stuck server stays stuck.
- MCP tasks or jobs to poll: new state for what the clients already handle.
- Parallel tool calls: `onenote`'s server captures output process-wide, and one at a time is simpler to stop.

**Cost.** Threads and signal handling in each server, fixes made twice (2). `onenote`'s stop waits for a request under way; `proton` kills its CLI processes. A script must keep stdin open until it has the answers.

## 17. Engineering principles, checked by machine first
*2026-12-30.*

**Decision.** Gather what changes for the same reason and separate what doesn't. Keep the logic in functions that take values and return values, with input, output and the clock at the edges. One home for each piece of knowledge inside a plugin; between plugins, copies that a test compares (2). A name comes before a comment; a comment is for what a name can't carry. ruff's complexity limits hold for new code; an older function over one carries a `noqa` naming this entry. Refactor what you touch; the rest becomes an issue labelled `refactor`. What a machine can check blocks the pull request, the rest is review.

**Why.** Rules kept only in prose are applied unevenly, and a check costs no attention.

**Turned down.** Strict typing, a cap on module size, and splitting the readers into model and view modules: large changes to sign-in and guard code for no bug found.

**Cost.** 17 `noqa` lines, which only go away when a function is changed.
