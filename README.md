# aitchbar-ai-tools

A plugin marketplace for [Claude Code](https://claude.com/claude-code) and [GitHub Copilot CLI](https://github.com/features/copilot/cli): read-only readers for OneNote and Proton Drive, and small everyday helpers. Each plugin names the clients it has been live-tested in ([docs/live-tests.md](docs/live-tests.md)).

## Plugins

| Plugin | Skill | What it does | Clients |
|---|---|---|---|
| [`onenote`](plugins/onenote/README.md) | `onenote:reader` | Read-only access to OneNote via Microsoft Graph: a personal Microsoft account, or one work account through your own app registration. Linux and Windows (Git Bash); needs Python 3.9+. | Claude Code; Copilot CLI (Windows, Linux) |
| [`proton`](plugins/proton/README.md) | `proton:drive` | Read-only access to Proton Drive through the official `proton-drive` CLI; its hook keeps the agent from running the CLI directly. Linux and Windows (Git Bash); needs Python 3.9+. | Claude Code; Copilot CLI (Windows, through its MCP tools) |
| [`misc`](plugins/misc/README.md) | `misc:tldr` | Small everyday helpers. `tldr`: an extremely concise, scannable TL;DR of a coding agent's response, pasted text or a file. | Claude Code; Copilot CLI (Windows, Linux) |

## Install

Add the marketplace once, then install the plugins you want. The Clients column above says which client each plugin has been tested in.

| | Claude Code | GitHub Copilot CLI |
|---|---|---|
| Add the marketplace | `/plugin marketplace add draitchbar/aitchbar-ai-tools` | `copilot plugin marketplace add draitchbar/aitchbar-ai-tools` |
| Install a plugin | `/plugin install misc@aitchbar-ai-tools` | `copilot plugin install misc@aitchbar-ai-tools` |

Then restart the client. Each plugin's README has its prerequisites and setup steps for Windows and Linux. Start with
[plugins/onenote/README.md](plugins/onenote/README.md).

## License and contributing

MIT ([LICENSE](LICENSE)). Anyone may read, fork and use the code; issues and pull requests are for invited
collaborators ([CONTRIBUTING.md](CONTRIBUTING.md)).

Developing with Claude Code or GitHub Copilot CLI, including loading the plugins from a clone: [CONTRIBUTING.md](CONTRIBUTING.md).

Changes go through pull requests; never push to `main`. Each PR gets:

- CI: `python -m pytest tests` on Linux and Windows (Git Bash), the latest Python 3 (and PowerShell 7 on Windows), `ruff`, `shellcheck`, and a
  check that its commits, title and description hold only noreply emails and no Claude session link.
- A review by Claude, posted as PR comments (needs the repo secret `CLAUDE_CODE_OAUTH_TOKEN`).

## Layout

How the parts work together: [docs/architecture.md](docs/architecture.md).

```
.claude-plugin/marketplace.json   marketplace manifest (read by both clients)
plugins/<name>/                   one folder per plugin
  .claude-plugin/plugin.json
  skills/<skill>/SKILL.md
  hooks/hooks.json                (readers) the session header; proton's guard hook
  .mcp.json                       (readers) the MCP server
  scripts/                        (readers)
  README.md                       install and usage guide
scripts/check-commit-emails.sh    refuses personal emails and Claude session links (pre-push hook and CI)
AGENTS.md                         rules for coding agents (CLAUDE.md imports it)
docs/architecture.md              how the plugins are built, and the rules that must hold
docs/adr.md                       the decisions that shape the repo, numbered
docs/plans/                       plans for work not yet done
.claude/skills/                   this repo's agent skills, for both clients: /fix-issues-ai, /implement-feature-ai
tests/                           the plugins' tests (pytest), with fakes in tests/<plugin>/
```
