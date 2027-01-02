# aitchbar-ai-tools

A plugin marketplace for [Claude Code](https://claude.com/claude-code) and [GitHub Copilot CLI](https://github.com/features/copilot/cli): read-only readers for OneNote and Proton Drive, and small everyday helpers.

## What you get

| Plugin | Skill | What it does | Clients |
|---|---|---|---|
| [`onenote`](plugins/onenote/README.md) | `onenote:reader` | Read-only access to OneNote: a personal Microsoft account, or one work account through your own app registration | Claude Code; Copilot CLI (Windows, Linux) |
| [`proton`](plugins/proton/README.md) | `proton:drive` | Read-only access to Proton Drive through the official `proton-drive` CLI; its hook keeps the agent from running the CLI directly | Claude Code; Copilot CLI (Windows, Linux; through its MCP tools) |
| [`misc`](plugins/misc/README.md) | `misc:tldr` | Small everyday helpers. `tldr`: an extremely concise, scannable TL;DR of a response, pasted text or a file | Claude Code; Copilot CLI (Windows, Linux) |

- **Platforms:** Linux and Windows. The readers need Python 3.9 or later, and Git Bash for Claude Code on Windows.
- **Clients** are the ones each plugin has been live-tested in ([docs/live-tests.md](docs/live-tests.md)).

## Install

The readers need a few steps besides the install. Follow their guides, which include the commands below:

- **OneNote:** [Setting up the onenote reader](plugins/onenote/docs/setup.md)
- **Proton Drive:** [Setting up the proton reader](plugins/proton/docs/setup.md)

For `misc`, this is all. In a terminal:

**Claude Code**
```bash
claude plugin marketplace add draitchbar/aitchbar-ai-tools
claude plugin install misc@aitchbar-ai-tools
```

**Copilot CLI**
```bash
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install misc@aitchbar-ai-tools
```

Then restart the client. You add the marketplace once per client, for all its plugins.

## Update

For each plugin you use, here `misc`:

**Claude Code**
```bash
claude plugin marketplace update aitchbar-ai-tools
claude plugin update misc@aitchbar-ai-tools
```

**Copilot CLI**
```bash
copilot plugin marketplace update aitchbar-ai-tools
copilot plugin update misc@aitchbar-ai-tools
```

Then restart the client.

## Documentation

**Using the plugins**

| Read | For |
|---|---|
| [`onenote`](plugins/onenote/README.md): [setup](plugins/onenote/docs/setup.md), [reference](plugins/onenote/docs/reference.md), [cloud](plugins/onenote/docs/cloud.md) | Reading OneNote |
| [`proton`](plugins/proton/README.md): [setup](plugins/proton/docs/setup.md), [reference](plugins/proton/docs/reference.md) | Reading Proton Drive |
| [`misc`](plugins/misc/README.md) | The small helpers |

**Changing them**

| Read | For |
|---|---|
| [CONTRIBUTING.md](CONTRIBUTING.md) | Who can contribute, the workflow, loading the plugins from a clone |
| [AGENTS.md](AGENTS.md) | The rules for changing the code |
| [docs/architecture.md](docs/architecture.md) | How the plugins are built, and the rules that must hold |
| [docs/tests.md](docs/tests.md), [docs/live-tests.md](docs/live-tests.md) | Running the tests, and the live runs behind each claim |
| [docs/adr.md](docs/adr.md) | The decisions that shape the repo |

## Layout

```
.claude-plugin/marketplace.json   marketplace manifest (read by both clients)
plugins/<name>/                   one folder per plugin
  README.md                       what it is, quick start, use
  docs/                           (readers) setup guide, reference
  .claude-plugin/plugin.json
  .mcp.json                       (readers) the MCP server, for both clients
  skills/<skill>/SKILL.md
  hooks/hooks.json                (readers) session header; proton's guard
  scripts/
scripts/check-commit-emails.sh    refuses personal emails and Claude session links (pre-push hook and CI)
AGENTS.md                         rules for coding agents (CLAUDE.md imports it)
docs/architecture.md              how the plugins are built, and the rules that must hold
docs/adr.md                       the decisions that shape the repo, numbered
docs/plans/                       plans for work not yet done
.claude/skills/                   this repo's agent skills, for both clients: /fix-issues-ai, /implement-feature-ai
tests/                            the plugins' tests (pytest), with fakes in tests/<plugin>/
```

License: MIT ([LICENSE](LICENSE)). Anyone may read, fork and use the code; issues and pull requests are for invited collaborators.
