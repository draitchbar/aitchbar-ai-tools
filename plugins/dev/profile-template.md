# Agent pull request profile

What the `dev` plugin's skills (`fix-issues-ai`, `implement-feature-ai`, `design-feature-ai`) need to know about this repo beyond its agent instructions and `CONTRIBUTING.md`. Commands and CI checks are not here: the skills take them from the agent instructions (and the CI workflows). Keep every heading; write "none" where one doesn't apply.

## Plans and decisions
Where an issue too large to fix goes (a roadmap file and its sections, or a label), where a plan lives (`docs/plans/<slug>.md`) and when it is deleted, and where a decision is recorded when its work is done (an ADR file, or the pull request description).

## Severity
What goes wrong for someone using what this repo ships, and who that is. Examples of silent wrong results, loud refusals and cosmetics here.

## Cost of maintenance
The parts that must stay apart (what coupling means here), the guardrails a fix must not weaken, and the interfaces that could regress (exit codes, messages tests pin, formats other repos read, platforms).

## Hard to revert
What can't be undone with a follow-up pull request: user data and installed state, guardrails, what is public, interfaces others depend on, lasting cost (dependencies, services).

## Design session
The signs that a goal needs a design before any code, beyond the skills' own (a new mechanism, dependency or migration; a decision that would be recorded; real trade-offs left).

## Models
Work that needs `opus` here beyond the flow's table, or "none".

## The brief
What every implementer's brief adds here: rules a reviewer checks the diff against (a neutrality rule, golden files, a guard's commit-message rule), or "none".

## Live tests
What can only be checked in a real session or account, how the user runs it, and the steps an agent can't start (manual-only skills), or "none".
