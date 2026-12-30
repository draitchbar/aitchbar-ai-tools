# Plan: what to take over from wiki-tools

The sibling repo [wiki-tools](https://github.com/draitchbar/wiki-tools) (read at `1d8424c`, 2026-12-30) has reworked how it is developed: short decisions, checked principles, size limits, a sharper review. This plan takes over what pays off here. Deleted when done (`docs/adr.md`, 11).

**TL;DR**
- Eight tasks, in two pull requests: the review first (task 2), so that it reviews the rest. No plugin behaviour, reader interface or golden file changes.
- **Most worth it:** check the pull request text, which becomes the commit on `main` and which nothing checks today; a review that remembers its earlier rounds; decisions short enough to be read; a test that keeps the plugins' copied code in step.
- **Left out:** strict typing, a locked dev venv, a module size cap, a second review job, a personal-data scan and one file per decision. They cost more than they give at this size, or were turned down here before.
- Approved by the owner: changes to entries 2, 10 and 11, shorter text for six entries, and one new entry (17).

## What was compared

wiki-tools' `AGENTS.md`, `CONTRIBUTING.md`, `docs/dev/architecture.md`, `development.md` and `agent-pr-flow.md`, its workflows and lint setup, its 12 general decisions, and the wiki decisions that touch plugins and clients. Numbers below were measured here at `2e339dc`, on Linux with Python 3.13.

| wiki-tools' practice (its decision) | Here today | Verdict |
|---|---|---|
| Pull request title and description checked in CI (8) | The squash commit takes both (`PR_BODY`); only the branch's commits are checked. Session links are forbidden in `CONTRIBUTING.md` and checked nowhere | **Take** (1) |
| The review reads earlier rounds, marks what blocks, checks the description against the diff, and fails when it posts nothing; a reviewer guide (14) | Runs on every push with none of these; its list of golden files has one of them | **Take**, with a short guide (2) |
| The suite in parallel, a last-stop timeout, superseded runs cancelled (6) | 20 s serial, 7 s with `-n auto` (4 cores); CI's Windows job 92–135 s | **Take** (3) |
| Dev tools locked in a venv (15) | Exact pins, throwaway `uvx` environments; the pins stand in `ci.yml` and again in `docs/tests.md` | **Adapt:** a test that they agree (3) |
| Complexity limits with a ratchet (22) | None; 17 plugin functions are over ruff's defaults | **Take**, without the module cap (4) |
| One home per piece of knowledge, checked (29) | Copies are deliberate (entry 2), "can drift", and have | **Adapt:** pin the copies (5) |
| An architecture page: parts, layers, "rules that must hold" and what checks each | None; it is spread over the decisions, `AGENTS.md` and the README | **Take** (6) |
| Short decisions that say what holds now (28) | 4,656 words; six entries over 250 words, the longest 583, dated history inside | **Take** (7) |
| Principles, checked by machine first (16, 29, 30) | "SOLID" and "DRY" in the review prompt only | **Take** as one entry (8) |
| Agent flow: no waiting for a model, a review at most on the strongest one (13) | A reviewer must be stronger than the implementer, which can't be met when the session runs the strongest model | **Take** (8) |

### Left out, and why

| Practice | Why not here |
|---|---|
| `mypy --strict` and annotations everywhere (15) | 556 missing annotations in about 3,500 lines, much of it sign-in and guard code. A non-strict run (`--check-untyped-defs`) gave 22 findings, none a bug on reading. Reconsider when a type error ships |
| `uv.lock` and `.venv` | Three files and a sync step for four tools; exact pins and `uvx` give the same versions, only without hashes |
| "An expected outcome is a return value" (30) | Refusals and stops are exceptions by design in both readers and the guard |
| A 600-line module cap; model/view modules (22, 30) | Only `onenote.py` (1,570) and `drive.py` (635) are over. Splitting a reader changes how it is started and loaded, for a number. New code follows the principle (8) |
| The refactoring review, a second job (29) | A second model run per pull request; the review already looks for duplication, and three plugins fit in one reader's head |
| The personal-data scan and its denylist (8) | Turned down in entry 10. Task 1 covers what is a fixed pattern; the review gets an advisory line (2) |
| One file per decision, a roadmap (28) | Turned down in entry 11; 17 short entries fit in one file |
| `/design-feature-ai` | Turned down in entry 12; step 2 of `/implement-feature-ai` does it |
| A table of contents on long pages, checked | GitHub shows an outline; one more list to keep in step |
| Process-start ceilings, plain and e2e jobs | For a suite many times this size |
| Python 3.11 as the floor (4) | A new prerequisite for users, for no feature needed. 3.9 is past its end of life, so this will come up: its own decision |

## Tasks

| # | Task | Depends on | Files owned | Implementer |
|---|---|---|---|---|
| 1 | Check the pull request text | 2 merged | `scripts/check-commit-emails.sh`, `.github/workflows/emails.yml` (new), `ci.yml` (the `emails` job), `tests/test_push_guards.py` | coordinator's model |
| 2 | A review that remembers (first pull request, alone) | – | `.github/workflows/claude-review.yml` | coordinator's model |
| 3 | Faster CI, one set of pins | 1 (`ci.yml`) | `ci.yml`, `docs/tests.md`, `tests/conftest.py` (docstring), `tests/test_live_test.py`, `tests/test_dev_tools.py` (new) | smaller |
| 4 | Complexity limits | 2 merged | `ruff.toml`, comments in `plugins/*/scripts/*.py`, four `noqa` lines in `tests/test_onenote*.py` | smaller |
| 5 | Pin the copied code | 4 (same scripts) | `tests/test_plugin_copies.py` (new) | smaller |
| 6 | The architecture page | 1–5 | `docs/architecture.md` (new), `README.md` (Layout) | coordinator's model |
| 7 | Short decisions | 6 | `docs/adr.md`, `tests/test_agent_skills.py`; what moves goes to `docs/architecture.md`, `docs/live-tests.md`, `plugins/*/README.md` | coordinator's model |
| 8 | Principles and the agent flow | 7 | `docs/adr.md` (17), `AGENTS.md`, `CONTRIBUTING.md`, `README.md`, `docs/architecture.md`, `.claude/skills/agent-pr-flow.md`, `implement-feature-ai/SKILL.md`, `fix-issues-ai/SKILL.md` | coordinator's model |

Tasks 1 and 4 can run in parallel. Two pull requests, not the skill's one: the review action doesn't run on a pull request that changes `claude-review.yml`, so in a single one nothing would be reviewed.

### 1. Check the pull request text
- `check-commit-emails.sh --text <label>` reads a text on stdin and applies the message rule: every email a noreply address. A hit names the label, never the text.
- Commit messages and texts are also refused for a line starting `Claude-Session:` and for a link to a Claude session (`claude.ai/code/session_…`). Prose that only names the rule passes: two commits on `main` do that.
- The `emails` job moves to a workflow of its own, `emails.yml`, on `opened`, `synchronize`, `reopened` and `edited`, so that an edited description is checked without rerunning the suite. It has its own `concurrency` group, so an older run can't report last. The job keeps the name `emails`, which the ruleset requires. It reads the title and description from the event file, not through `env:`, whose values GitHub prints in the public log.
- **Done when:** tests cover, for `--text` and for a commit message, a clean text, a bad email, a trailer, a link, and prose naming the rule; the hit never shows the text; the job is green on this pull request, and red when a session link is put into its description and taken out again (made-up id).
- **Gaps:** a re-run replays the old text, so a fixed description needs the new `edited` run; text edited in the merge box is never checked.
- Strengthens the push guard, weakens nothing; the commit message says so.

### 2. A review that remembers
The prompt keeps its present focus list and gains:
- **Earlier rounds:** read the earlier comments and threads first; repeat nothing that was fixed, answered or declined with a reason; after the first round review only what changed.
- **Severity:** 🚫 for a bug, a missing test, a weakened guardrail not named in the commit message, or a title or description that doesn't match the diff (it becomes the commit on `main`); 💡 for the rest, only when clearly worth it.
- **Loosened checks:** a new `noqa` or a new entry in a test's exceptions without a reason.
- **All golden files** (entry 5), not only `interface.golden`.
- **Personal data**, advisory: kind and place, never quoted.
- **Reviewer guide**, first in the summary once nothing blocks, at most ten lines: goal; blast radius (`none`, `contributors`, `one plugin`, `guard or sign-in`, `interface`); risk and what drives it; what to look at first. No merge advice.

The job around it:
- `fetch-depth: 0`; now 1, which holds no earlier commit to compare with.
- The tools the new prompt needs: `Read`, `Grep`, `Glob`, `git log`, `git diff`, and `gh api` on this pull request's comments only. As in wiki-tools, `--permission-mode default`, so the list is all the agent can run, and `--disallowedTools` for editing or deleting comments and for git's `--output`.
- A step after the review fails the job when `claude[bot]` posted no summary comment since the job started. It is skipped without the token, and when the pull request changes this file, since the action then doesn't run.

And:
- **Done when:** the prompt has been tried with `claude -p`, printing only, on two merged pull requests (one small, one with several pushes), and the output is judged in the pull request. That tests neither the permissions nor the last step, so the second pull request does: its second push gets a review of the new commits only, and the step's filter is run once against a pull request without a comment.
- **Risk:** this file's change is not reviewed by Claude, so the owner reads it.

### 3. Faster CI, one set of pins
- `pytest-xdist`, pinned, with `-n auto --dist loadfile` in CI and `docs/tests.md`; `timeout-minutes` on the test job; a `concurrency` group that cancels superseded runs; `ci.yml` also runs on pushes to `main`, since the ruleset lets a pull request merge without being up to date.
- `tests/test_dev_tools.py`: the versions of pytest, pytest-xdist, ruff and shellcheck-py in `docs/tests.md` are those in `ci.yml`.
- Two `test_proton_m3*` cases fail when run as `root` (cloud sessions are): the test's payload holds the word, which the redaction takes for the user's name. The tests replace `user_names` with a fixed name; `live-test.py` doesn't change.
- **Done when:** the suite is green as `root` and as another user, serial and parallel; the Windows job's time before and after is in the pull request. If Windows gains less than a quarter or turns flaky, it stays serial there.

### 4. Complexity limits
- `ruff.toml` adds `C901`, `PLR0911`, `PLR0912`, `PLR0913`, `PLR0915` at their defaults and `RUF100` (a `noqa` no longer needed). `tests/` is exempt from the limits.
- `RUF100` also reports 10 `noqa`s that stand today. The four `E402` in `tests/` go. The six in `plugins/` (`BLE001`, `N802`) stay, with their reasons, by enabling those two rules; a new hit of theirs is fixed or gets a reason.
- The 17 functions over a limit get a `noqa` on their `def` line naming entry 17. No function is rewritten.
- `SIM`, `RET`, `ARG`, `S` and the like stay out: about 25 hits, mostly style, in code that works.
- **Done when:** `ruff check .` is clean; the diff in `plugins/` is comments only.

### 5. Pin the copied code
`tests/test_plugin_copies.py` compares what `onenote` and `proton` copy from each other (entry 2):
- **The launchers** `onenote.sh` and `drive.sh`: the same code, once names and comments are normalised.
- **The MCP servers:** `Bad`, `_error`, `_p`, `_tool`, `answer` and `cancel` have the same syntax tree, docstrings aside. The functions that differ by design are listed, each with its reason or issue: `Job`, `serve`, `handle`, `main`, `reporter`, `reader`, `_result`, `call_tool`, `argv_for`. A function in both files and on neither list fails.
- **A bug this comparison turned up:** `onenote`'s server ignores further signals while it stops, `proton`'s doesn't. A second SIGTERM within a few milliseconds of the first cut the stop short and left the `proton-drive` process running in 11 of 12 runs (Linux, a fake CLI; one SIGTERM: 0 of 12). Entry 16 wants every call stopped. It gets its own issue and fix, outside this plan, and the list names that issue as the reason for `Job` and `serve`.
- Tests only: no plugin imports or reads another.

### 6. The architecture page
`docs/architecture.md`, about 1,000 words, for whoever changes a plugin: the parts of a plugin; a Mermaid diagram of a call's way (skill and header, launcher or MCP server, reader, service; the hook beside it), in both clients; the layers inside a reader; where a sign-in lives; the readers' interface in full (moved from entry 5); and a table **"Rules that must hold"** with what checks each (a test, CI, the hook, or review only). It links to decisions for the reasons. The README's Layout section keeps the folder list and links to it.

### 7. Short decisions
- An entry says what holds now, in at most 250 words, heading and date line not counted: decision, why, turned down, cost. The date line keeps the first date and the latest change. Older wording is in git, live results go to the plugins' READMEs (`onenote`'s has them; `proton`'s lacks the client versions in entry 13), detail to the architecture page or `docs/live-tests.md`.
- Cut: 1 (481 words), 3 (542), 5 (583), 6 (285), 13 (514), 16 (354). Numbers don't change. 8 becomes a stub: withdrawn, and why.
- Entry 5 keeps the rules for changing the interface and points to the architecture page for the list, which stays complete there: list and rules alone are 292 words.
- A test caps an entry at 250 words.
- **Done when:** the reviewer has compared each cut entry with the old one, rule by rule, and every rule is in the entry, on a named page, or listed in the pull request as dropped.

### 8. Principles and the agent flow
- Entry 17 (below). `AGENTS.md` gets one line for it. `AGENTS.md` with `CONTRIBUTING.md` is at 8,032 of the 8,192 bytes a test allows, so the line is paid for by moving detail to the architecture page and dropping the pytest version, a third copy of that pin; the limit stays.
- What tasks 1 and 3 make false: `AGENTS.md` and `CONTRIBUTING.md` say `ci.yml` runs the email check, and `CONTRIBUTING.md` and `README.md` describe what it checks.
- The label `refactor`, for a refactoring that doesn't fit the change at hand.
- `agent-pr-flow.md`: a review runs on a stronger model than the work it reviews, **at most the strongest**; when both are the strongest, a fresh context, and another model family where there is one. A model that is unavailable is replaced by the next most capable at once, and the hand-over says so. The two skills' sentences on this follow.

## Decisions to change

The owner said yes to all of them on 2026-12-30; written with the tasks named.

- **2 (task 5):** tests stay per plugin, but for one that compares the copies: a deliberate change to one plugin's copy then needs the other changed or the list extended. Its cost, "Copies can drift", gets: a test compares the copies and lists the intended differences.
- **10 (task 1):** the check also covers the pull request's title and description and refuses Claude session links. The review mentions personal data it happens to see, as advice; the scan stays turned down.
- **11 (task 7):** an entry says what holds now, in at most 250 words; its history is in git. This replaces "a change to one is written into it with its date" in the file's introduction. One file, as before.
- **The six cuts (task 7)** change no rule; the pull request lists anything dropped.
- **17, new (tasks 4 and 8). Engineering principles, checked by machine first:**

  > **Decision.** Gather what changes for the same reason and separate what doesn't. Keep the logic in functions that take values and return values, with input, output and the clock at the edges. One home for each piece of knowledge inside a plugin; between plugins, copies that a test compares (2). A name comes before a comment; a comment is for what a name can't carry. ruff's complexity limits hold for new code; an older function over one carries a `noqa` naming this entry. Refactor what you touch; the rest becomes an issue labelled `refactor`. What a machine can check blocks the pull request, the rest is review.
  >
  > **Why.** Rules kept only in prose are applied unevenly, and a check costs no attention.
  >
  > **Turned down.** Strict typing, a cap on module size, and splitting the readers into model and view modules: large changes to sign-in and guard code for no bug found.
  >
  > **Cost.** 17 `noqa` lines, which only go away when a function is changed.

## Grading

One design, since each practice can be dropped without the others; graded as `/implement-feature-ai` asks (maintenance cost 50%, requirements 30%, setup 20%; 1–5).

| Option | Maintenance | Requirements | Setup | Total |
|---|---|---|---|---|
| **This plan** | 4 | 4 | 5 | **4.2** |
| Everything wiki-tools has | 1 | 5 | 2 | 2.4 |
| Only tasks 1, 2 and 3 | 5 | 2 | 5 | 4.1 |

The small option is close: tasks 4–8 are the ones to drop if the owner wants less.

**Size estimate, net:** about 90 lines of script and workflow, 50 of review prompt, 150 of tests, 17 `noqa`s; docs stay about the same length, the decisions about 1,250 words shorter. No plugin code grows.

## Interface, clients and platforms
Interface unchanged. Nothing here differs between Claude Code and Copilot CLI or between the install routes: the plugins' files change only in `noqa` comments. `check-commit-emails.sh` runs on Linux and in Git Bash.

## Live checks
None with an account. Task 1's red run and task 2's prompt trial are done on GitHub and locally, as described.

## Demo
1. Put `Claude-Session: https://claude.ai/code/session_example` in an open pull request's description: `emails` turns red and doesn't print the line. Take it out: green.
2. Change one line of `onenote.sh`'s interpreter check only: `python -m pytest tests -k copies` fails and names the launcher.
3. Push a fix to a reviewed pull request: the review answers for the new commits only.

## Review of this plan
One reviewer with fresh context, given the spec and the repo: 2 blockers, 6 majors, 4 minors, all folded in.
- **Blockers:** one pull request would have gone unreviewed (now two); the review job lacked the history and tools its new prompt needs (task 2).
- **Majors:** `proton`'s double-signal bug; files that tasks 7 and 8 write but didn't own; entry 5 can't fit under the cap; today's unused `noqa`s; a draft principle that contradicted the readers' exceptions; docs that tasks 1 and 3 make false.
- **Minors:** the triggers of `emails.yml`; the fix for the tests run as `root`; two decisions touched but not named; CI on `main`.
- **Not checked:** anything on Windows, and the review action's own source for when it skips a pull request (taken from wiki-tools' note and three pull requests here that changed the file and got no review).
