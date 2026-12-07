# aitchbar-ai-tools

A plugin marketplace for [Claude Code](https://claude.com/claude-code) and [GitHub Copilot CLI](https://github.com/features/copilot/cli): read-only readers for OneNote and Proton Drive, and small everyday helpers. Each plugin names the clients it has been live-tested in ([docs/live-tests.md](docs/live-tests.md)).

## Plugins

| Plugin | Skill | What it does | Clients |
|---|---|---|---|
| [`onenote`](plugins/onenote/README.md) | `onenote:reader` | Read-only access to OneNote via Microsoft Graph: a personal Microsoft account, or one work account through your own app registration. Linux and Windows (Git Bash); needs Python 3.9+. | Claude Code |
| [`proton`](plugins/proton/README.md) | `proton:drive` | Read-only access to Proton Drive through the official `proton-drive` CLI; its hook keeps Claude from running the CLI directly. Linux and Windows (Git Bash); needs Python 3.9+. | Claude Code |
| [`misc`](plugins/misc/README.md) | `misc:tldr` | Small everyday helpers. `tldr`: an extremely concise, scannable TL;DR of a coding agent's response, pasted text or a file. | Claude Code; Copilot CLI 1.0.117+ (Windows, Linux) |

## Install

In Claude Code:

```
/plugin marketplace add draitchbar/aitchbar-ai-tools
/plugin install misc@aitchbar-ai-tools
```

In GitHub Copilot CLI (1.0.117 or later), for the plugins that name it under Clients:

```
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install misc@aitchbar-ai-tools
```

From a local clone instead, add the clone's path as the marketplace (`/plugin marketplace add <clone path>`, or
`copilot plugin marketplace add <clone path>`); the plugin then loads from the clone, and `git pull` updates it.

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

Developing with Claude Code or GitHub Copilot CLI: [CONTRIBUTING.md](CONTRIBUTING.md#coding-agents).

Changes go through pull requests; never push to `main`. Each PR gets:

- CI: `python -m pytest tests` on Linux and Windows (Git Bash), the latest Python 3 (and PowerShell 7 on Windows), `ruff`, `shellcheck`, and the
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
AGENTS.md                         rules for coding agents (CLAUDE.md imports it)
docs/adr.md                       the decisions that shape the repo, numbered
docs/plans/                       plans for work not yet done
.claude/skills/                   this repo's agent skills: /fix-issues-ai, /implement-feature-ai
tests/                           the plugins' tests (pytest), with fakes in tests/<plugin>/
```

Inside a wiki, the `proton` plugin must be loaded from a local clone, not installed: see [plugins/proton/README.md](plugins/proton/README.md#2-load-the-plugin-from-a-local-clone).
