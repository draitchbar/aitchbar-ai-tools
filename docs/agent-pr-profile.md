# Agent pull request profile

What the `dev` plugin's skills (`fix-issues-ai`, `implement-feature-ai`, `design-feature-ai`) need to know about this repo beyond `CLAUDE.md` and `CONTRIBUTING.md`. Commands and CI checks: `CLAUDE.md` (its rules on tests, linters and pushing) and `.github/workflows/ci.yml`.

## Plans and decisions
- Roadmap: `docs/roadmap.md`, created with its first item, in two sections: "Planned, not started" and "Parked, with triggers" (a row with what it waits for). An issue on it stays open.
- A plan: `docs/plans/<slug>.md`, linked from its roadmap item; deleted, with the item, when the work is done. A plan for one plugin may live in that plugin's folder instead, as `plugins/<name>/PLAN.md` (the `google` plan, which wiki-tools links to: keep its path and section numbers).
- Decisions: no decision log. A decision is recorded in the pull request description (it becomes the squash commit on `main`) and, where it changes how a plugin is installed or used, in that plugin's README.

## Severity
Users are people running Claude Code with these plugins, and the wikis of wiki-tools, which read the readers' output through its contracts.
- Silent wrong results: a reader that misses or garbles pages or files, output that no longer matches what a wiki's snapshot diff expects, a read-only check that lets a write through.
- Loud refusals: a guard or a scope check refusing a legitimate read, a launcher that fails closed on a working setup.
- Cosmetics: wording, README layout.

## Cost of maintenance
- Parts that stay apart: each plugin stands alone, with no file, script or helper shared with another; tests stay per plugin, with fakes in `tests/<plugin>/`.
- Guardrails: the `proton` reader's operation allowlist (`drive.py`) and its hook (`guard.sh`); the `onenote` reader's scope check, GET-only requests and resource-link check (`onenote.py`); the no-push-to-`main` hooks and the email check.
- Interfaces that could regress: `tests/proton/wiki-contract.golden` and `tests/onenote/*.golden` (wiki-tools' contracts read them), skill and plugin names, launcher exit codes, Windows with Git Bash, Python 3.9.

## Hard to revert
- Anything public: a push, a comment, a release.
- Reader output formats pinned by the golden files: wikis diff against them, so a change goes together with the wiki-tools contract.
- The readers' read-only posture, and where they keep tokens and caches on a user's machine.
- Plugin and skill names, which users install and type.
- A dependency beyond the standard library in a plugin, or a new service.

## Design session
A new plugin or reader; a change to a reader's sign-in, token storage or scopes; a change to a format a golden file pins.

## Models
`opus` for a reader's read-only checks, its sign-in or token code, and anything a golden file pins.

## The brief
- Never regenerate a golden file; change one only together with the wiki-tools contract that reads it (`CLAUDE.md`).
- A change that weakens a read-only check or guard says so in the commit message (`CLAUDE.md`).
- No plugin comes to depend on another's files.

## Live tests
A reader against a real account (OneNote, Proton Drive): the user runs the steps in a Claude Code session signed in to it; an agent never signs in. The steps are the user's.
