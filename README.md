# aitchbar-ai-tools

A [Claude Code](https://claude.com/claude-code) plugin marketplace: read-only readers for OneNote and Proton Drive, agent pull request flows, and small everyday helpers.

## Plugins

| Plugin | Skill | What it does |
|---|---|---|
| [`onenote`](plugins/onenote/README.md) | `onenote:reader` | Read-only access to OneNote via Microsoft Graph: a personal Microsoft account, or one work account through your own app registration. Linux and Windows (Git Bash); needs Python 3.9+. |
| [`proton`](plugins/proton/README.md) | `proton:drive` | Read-only access to Proton Drive through the official `proton-drive` CLI; its hook keeps Claude from running the CLI directly. Linux and Windows (Git Bash); needs Python 3.9+. |
| [`dev`](plugins/dev/README.md) | `dev:fix-issues-ai`, `dev:design-feature-ai`, `dev:implement-feature-ai` | Agent pull request flows: GitHub issues and feature goals turned into pull requests by subagents, for you to merge. Generic; a repo opts in with `docs/agent-pr-profile.md`, and the skills take its test and CI commands from its `AGENTS.md` or `CLAUDE.md`. |
| [`misc`](plugins/misc/README.md) | `misc:tldr` | Small everyday helpers. `tldr`: an extremely concise, scannable TL;DR of a Claude response, pasted text or a file. |

## Install

In Claude Code:

```
/plugin marketplace add draitchbar/aitchbar-ai-tools
/plugin install onenote@aitchbar-ai-tools
```

In a clone you'll commit from, turn on the hook that refuses pushes to `main` (changes go through pull requests) and commits
with non-noreply emails:

```
git config core.hooksPath .githooks
```

Each plugin's README has its prerequisites and setup steps for Windows and Linux. Start with
[plugins/onenote/README.md](plugins/onenote/README.md).

## License and contributing

MIT ([LICENSE](LICENSE)). Anyone may read, fork and use the code; issues and pull requests are for invited
collaborators ([CONTRIBUTING.md](CONTRIBUTING.md)).

Changes go through pull requests; never push to `main`. Each PR gets:

- CI: `python -m pytest tests` on Linux and Windows (Git Bash), Python 3.13, `ruff`, `shellcheck`, and the
  noreply email check on its commits.
- A review by Claude, posted as PR comments (needs the repo secret `CLAUDE_CODE_OAUTH_TOKEN`).

## Layout

```
.claude-plugin/marketplace.json   marketplace manifest
plugins/<name>/                   one folder per plugin
  .claude-plugin/plugin.json
  skills/<skill>/SKILL.md
  hooks/hooks.json                (proton) the plugin's guard hook
  scripts/
  README.md                       install and usage guide
scripts/check-commit-emails.sh    the noreply email check (pre-push hook and CI)
docs/agent-pr-profile.md          this repo's profile for the dev plugin's skills
tests/                           the plugins' tests (pytest), with fakes in tests/<plugin>/
```

The `proton` plugin must be loaded from a local clone, not installed: see [plugins/proton/README.md](plugins/proton/README.md#2-load-the-plugin-from-a-local-clone).
