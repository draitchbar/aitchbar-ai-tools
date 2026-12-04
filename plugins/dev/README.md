# dev — agent pull request flows

Three manual-only skills that turn GitHub issues and feature goals into pull requests, built and reviewed by subagents, for you to merge. They never merge, approve or delete a branch. Written for Claude Code and GitHub Copilot CLI.

## Skills

```
/dev:fix-issues-ai 45 48                 triage issues; close, put on the roadmap, or fix each in its own pull request
/dev:design-feature-ai <goal>            grill on intent, competing designs graded and reviewed, a design pull request
/dev:implement-feature-ai <goal>         settle open choices, plan, build tasks in parallel, one pull request
```

The model never starts them on its own (`disable-model-invocation`). The flow they share (the brief every implementer gets, models per kind of work, the pull request text, following a pull request until CI is green and the review answered) is in [`flow.md`](flow.md).

## A repo opts in

The skills are generic; a repo describes itself in two places, and a skill stops in a repo that doesn't:

1. **Validation**, a heading in the repo's agent instructions (`AGENTS.md`, or `CLAUDE.md` without one): the setup, test and lint commands, what must be green before a commit, and the checks CI runs on a pull request. This is where agent instructions usually keep them, so they serve every agent, not only these skills.
2. **`docs/agent-pr-profile.md`**, from [`profile-template.md`](profile-template.md): where plans and decisions go, what severity and maintenance cost mean there, what is hard to revert, when a goal needs a design, extra model rules, what every brief adds, and live tests.

Its `CONTRIBUTING.md` gives the workflow, the personal-data rules and the paths the owner reviews.

## Install

Optional, per user, in any repo that opted in:

```
/plugin marketplace add draitchbar/aitchbar-ai-tools
/plugin install dev@aitchbar-ai-tools
```

Or load it from a local clone, like the other plugins here (the repo's README).
