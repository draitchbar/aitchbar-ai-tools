# misc — small everyday helpers

Small skills that don't need a plugin of their own. No scripts, hooks or prerequisites.

## What you get

| Skill | What it does |
|---|---|
| `misc:tldr` | An extremely concise, scannable TL;DR of a response, pasted text or a file |

## Quick start

In a terminal:

```bash
# Claude Code
claude plugin marketplace add draitchbar/aitchbar-ai-tools
claude plugin install misc@aitchbar-ai-tools
```
```bash
# Copilot CLI
copilot plugin marketplace add draitchbar/aitchbar-ai-tools
copilot plugin install misc@aitchbar-ai-tools
```

Restart the client, then type `/misc:tldr` after a long answer. Updating: [root README](../../README.md#update).

## Use it

### `misc:tldr`

In the spirit of Matt Pocock's "Be extremely concise. Sacrifice grammar for the sake of concision and readability."

| Type | To sum up |
|---|---|
| `/misc:tldr` | the latest substantial response in this session |
| `/misc:tldr your plan above` | a response you point at |
| `/misc:tldr path/to/report.md` | a file |
| `/misc:tldr <pasted text>` | any text |
| `/misc:tldr in Danish` | in another language (default: the source's) |

- **On its own:** the agent also uses it when you ask for a "tldr" or say a response is too long.
- **One-shot:** later answers keep their normal style.
- **In Copilot CLI,** a personal or project skill named `tldr` hides this one.

## What was tested

Claude Code and GitHub Copilot CLI, on Windows and Linux, installed from GitHub or from a clone (Copilot CLI 1.0.117 and 1.0.121: [docs/live-tests.md](../../docs/live-tests.md)).
