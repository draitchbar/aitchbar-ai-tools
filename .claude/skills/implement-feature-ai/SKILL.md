---
name: implement-feature-ai
description: "Build a feature of this repo from a goal and hand back one pull request for approval. Argument, the goal: a description, an issue number (often one labelled needs-plan), or words naming a plan in docs/plans/ (`\"google reader\"`). Settles the open choices, asking the user only what it can't settle with confidence and would be hard to revert (and always about the ADR and large increases in maintenance cost), writes a spec, then either a reviewed design pull request for the owner to merge first or a plan, builds the plan's tasks in parallel subagents on task branches, each reviewed, merges them into one pull request, and follows it until CI is green and the review is answered. Resumable, run it again with the same goal. Never merges. Only for an aitchbar-ai-tools session, and only when the user runs /implement-feature-ai."
argument-hint: "<goal, issue number or plan>"
disable-model-invocation: true
---

# Implement feature: $ARGUMENTS

Run only when the user typed `/implement-feature-ai`; if you loaded this skill yourself, stop and ask whether to start it.

You coordinate: settle the goal's open choices, get it designed or planned, get each task built and reviewed by subagents, and follow the one pull request until it is ready for the user to merge. Facts you look up. What to ask the user and what to decide yourself is in `.claude/skills/agent-pr-flow.md`, "When to ask"; it holds for every question in the run. You never merge.

Repo rules: `CLAUDE.md`, `CONTRIBUTING.md` and `docs/adr.md`. They win over this skill where they differ. The parts this skill shares with `/fix-issues-ai` are in `.claude/skills/agent-pr-flow.md`; read it now (untrusted input, set up, when to ask, models, the brief, the pull request text, live tests, following a pull request).

`<agent>` is `claude` or `copilot`; `<slug>` is two to four words naming the goal, nothing personal. Reuse the slug a goal already has (its plan `docs/plans/<slug>.md`, its pull requests or branches) before making one up. Branches: design `<agent>/design-<slug>`, integration `<agent>/<slug>`, tasks `<agent>/<slug>-<task>` (not `<agent>/<slug>/<task>`: git can't hold both refs).

## 0. Which goal, and where it stands
- No argument: ask for the goal. Start nothing the user didn't name.
- An issue number: read the issue and its comments (a `needs-plan` issue's comment says why it needs a plan). Words that may name a plan: match them against `docs/plans/*.md`; none or several, list the candidates and ask. A plan found is the starting draft.
- Set up as in `agent-pr-flow.md`, "Set up".
- Look for an earlier run of this goal (`gh pr list --state all --search <words>`, `git branch -a --list '<agent>/*<slug>*'`, `git worktree list`), and take the first that applies:
  1. an open goal pull request: carry on following it (step 6);
  2. an integration branch `<agent>/<slug>`, local or pushed, with no pull request (a run stopped in step 4 or 5): continue it, don't recreate it;
  3. an open design pull request: fold in the owner's review comments, push, follow it (step 2), stop again;
  4. a plan merged in `docs/plans/<slug>.md`: go to step 4, with that plan.
- Then remove local task branches and worktrees already merged into `<agent>/<slug>`; one with commits merged nowhere, ask.
- The scratchpad is per session: on a re-run, rebuild the spec file (step 1) and the plan from what the run left (the plan doc, the pull request description, the integration branch's commits), and settle only what is missing or changed.

## 1. Settle the open choices
Self-contained; don't start `/grilling`.
- Walk the design tree. Decide each choice that "When to ask" lets you decide, and note it with its reason. Ask the rest **one question at a time**, each with your recommended answer worded so "yes" accepts it. With a plan, settle only what is open.
- **Size it.** Estimate what the goal adds: mechanisms, shared helpers, options, lines per plugin. Past the large-increase line in "When to ask", show the estimate with a leaner alternative and wait for the user.
- Decide too whether a **design session** is needed, and why. Signs: a new plugin or reader; a new mechanism, hook, skill or dependency; a change to a read-only safeguard, a sign-in, token storage or scopes; a new reader interface version (with its migration path); an ADR entry to add or change; design choices with real trade-offs left.
- Done when nothing is open. Then show the user, once: the decisions you took (each with its reason, worded so the user can overrule it) and whether a design session follows. Wait only if you asked a question in this step; otherwise carry on, and the user can overrule at any time, at the latest at review.
- Write the **spec file** in the scratchpad (Claude Code names one; otherwise a new folder under the system temp directory, never in the repo): intent, decisions, acceptance criteria ("done when"); each decision marked as the user's or yours, with its reason. Every subagent reads this file, not your paraphrase.

## 2. Design session (only when needed)
- **Candidates:** for a small goal one design, by a research subagent (`opus`); for a large or contested one (a new mechanism or dependency, an ADR changed, a safeguard, several reasonable approaches) two or three competing designs, one subagent each. Each reads the spec file and the repo, researches (online best practice included, sources cited; nothing personal or project-specific in a search query), and covers as the goal needs: mechanism; the files it touches; read-only and failure modes (`docs/adr.md`, 4); platforms (Linux, Windows with Git Bash) and clients (Claude Code, Copilot CLI); both install routes; the reader's interface and any migration path; tests and live checks; what is removed or simplified, a size estimate, and the ADR entries it would add or change; risks. Under about 400 lines, with evidence (file and line, or URL).
- **Grading:** requirements as a gate (a design that can't meet them drops out), then **maintenance cost 50%, requirements 30%, ease of setup 20%**. Distill one design: the winner, plus what the others do better where it doesn't add a second mechanism for one job.
- **Review:** a reviewer on the strongest model (`fable`; Copilot CLI: rubber duck, as in step 4), with fresh context, given the spec and the designs, not your conclusions: adversarial, findings as blocker, major or minor with evidence and a fix. Fold them in; at most 3 rounds.
- **The user:** a TL;DR of the design, its grades and the delivery; then each proposed ADR entry or change, and each large increase in maintenance cost, for an explicit yes or no, one at a time. A "no" switches the design to its alternative.
- The **design pull request**, branch `<agent>/design-<slug>` from `origin/main`, its text as in `agent-pr-flow.md`, "The pull request text" (it becomes the commit on `main`): `docs/plans/<slug>.md` with the plan contents (step 3) plus the design with alternatives weighed and graded, the research with its sources, and the review's findings and how each was resolved. If it comes from an issue, the issue stays open (`Refs #<n>`). No ADR text: that comes with the last task.
- Follow it (`agent-pr-flow.md`, "Following a pull request") until ready, then **stop**: "design pull request ready for your review; run `/implement-feature-ai <slug>` again once it is merged", naming the slug. The owner merges it; the next run goes on from step 0.

## 3. Plan (no design session)
A planner subagent (`opus`) writes the plan into the scratchpad, never the repo; a reviewer subagent with fresh context reviews it, and the planner folds the findings in. The plan, on both paths:
- **Tasks** that can be built alone, each with its dependencies, the files it owns, its "done when", its tests (against the fakes in `tests/<plugin>/`, plus a live check where only a real account will do), its docs updates, and its model (`agent-pr-flow.md`, "Models"). Tasks that share a file are sequenced, never parallel.
- **Automate first:** every check that can be is a test; only what needs a real account stays a live check (`agent-pr-flow.md`, "Live tests").
- **Interface:** "unchanged", "additions only", or a new interface version with its migration path for the repos that rely on the reader.
- **Demo:** the user's steps, end to end, once the goal is built.

Show a TL;DR table (task, depends on, files owned, model) and carry on without waiting.

## 4. Implement
- Create `<agent>/<slug>` from `origin/main` (after a merged design, that has the plan), unless it exists (step 0): then continue it. It is the only branch pushed and the only pull request.
- One implementer subagent per task, on its own branch `<agent>/<slug>-<task>`, from the integration branch or, for a dependent task, from its upstream task's branch (or the integration branch once the upstream is merged in). Don't wait for approval between tasks.
  - **Claude Code:** each in its own worktree (`isolation: worktree`), in the background, on the plan's model. Independent tasks in parallel: start around 3; at most 4 at a time locally, 10 in a cloud session; the rest queue (parallel runs cost many times the tokens). A long docs-only task runs last.
  - **Copilot CLI:** subagents (`task`) share one working tree: run implementers one after another, each on its branch.
- The brief: `agent-pr-flow.md`, "The brief", written out, and: the spec file's path; the plan's path and the task's part; the files it owns; the base branch and commit to branch from (a worktree starts from the default branch otherwise); its "done when". Output: commits on its task branch, and the report. Locally an implementer never pushes; in a cloud session it may push its task branch.
- **Per-task review**, before merging: a reviewer subagent with fresh context, read-only, given the spec file, the task's part of the plan, the task branch, the diff (`git diff <base>..<agent>/<slug>-<task>`) and the worktree it is in. It reports correctness bugs and spec gaps with evidence, not style, and flags any edit to an existing test, fixture or golden file, any hard-coded or special-cased behaviour, and any coupling between plugins. Its model at least as strong as the implementer's, preferably stronger (`haiku` → `sonnet` or `opus`; `sonnet` → `opus`; `opus` → `fable`). **Copilot CLI:** rubber duck (`/rubber-duck`), which picks a different model family itself; you may invoke it only when "Proactive invocation" is on in `/subagents`, otherwise ask the user to run `/rubber-duck <prompt>` with your prompt.
- Real findings go back to the implementer. A task that fails review or CI twice has failed its attempt (`agent-pr-flow.md`, "Following a pull request": a retry on the next stronger model; on `fable`, stop and ask).
- Merge each reviewed task branch into `<agent>/<slug>` (`git merge`, no squash: the task commits stay). Delete a task branch pushed in a cloud session on GitHub once merged.

## 5. Integration
- The last task, or you here once every task is merged: delete `docs/plans/<slug>.md` if one was committed, and add or change the `docs/adr.md` entries the user said yes to.
- Then the checks of "The brief" on the integration branch, and the live checks the plan names; again after any later fix.
- One fresh-context review of the whole integration diff against the spec file, on the strongest model (`fable`; Copilot CLI: rubber duck), for clashes between tasks. Findings to a task's implementer, or a new task.

## 6. The pull request
Push `<agent>/<slug>` and open the pull request, base `main`. The description, TL;DR, in this order, as in `agent-pr-flow.md`, "The pull request text" (it becomes the commit on `main`):
1. The goal; the issue (`Closes #<n>`) or design pull request it comes from.
2. Tasks: a table of task and what changed. No model names; you give the models in the hand-over.
3. Demo.
4. Live checks run and what they showed; any left for the user, marked as theirs.
5. Interface: unchanged, additions, or the new version with its migration path.
6. Decisions made along the way, step 1's included, and how to overrule each; ADR entries added or changed.
7. What wasn't checked.
8. The owner-review flag, if `.github/workflows/`, `.githooks/` or `scripts/` changed.
Plus the evidence: the check commands and their results.

Follow it (`agent-pr-flow.md`, "Following a pull request"), fixing through the task's implementer or yourself on the integration branch, and update the description after every fix.

## 7. Hand over
When the pull request is ready or blocked, stop following it and tell the user: the slug; "ready", "ready, live check pending", or what blocks it; a table of task, implementer model, reviewer model; what to look at before merging (decisions made along the way, behaviour that changes, an interface change); what wasn't checked. Delete the local task branches and worktrees. Merging is the user's: don't merge, approve, or delete the integration branch.
