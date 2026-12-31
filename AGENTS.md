# aitchbar-ai-tools

A Claude Code plugin marketplace (`.claude-plugin/marketplace.json`, one folder per plugin under `plugins/`). See README.md; how a plugin is built, and what checks each rule: `docs/architecture.md`.

Contribution rules:

@CONTRIBUTING.md

## Rules for editing this repo
- Keep LF line endings (`.gitattributes`: `* text=auto eol=lf`). Never introduce CRLF: Windows machines load the plugins straight from their clone.
- Shell scripts are POSIX-style bash that must run under Linux bash and Git Bash on Windows: no `jq`, no GNU-only flags beyond what Git Bash ships. Python, where a plugin uses it, is standard library only, 3.9 or later, started through a launcher that fails closed or, from PowerShell on Windows, launched directly, or (an MCP server) with `uv run --no-config --script`, as `docs/adr.md` entry 3 says. The tests are Python too and may use pytest; the plugins never do.
- Any change to a plugin's scripts or hooks needs a matching test in `tests/test_*.py` and a green test run (`docs/tests.md`) before committing. Tests never call a real CLI or account; they use fakes (`tests/<plugin>/`). The one exception is `tests/live-test.py`, the live test the owner runs by hand with real clients (`docs/live-tests.md`); pytest never runs it.
- Never push to `main`: work on a branch and open a PR, squash-merged. The `main` ruleset on GitHub enforces this; the local guardrail `.githooks/pre-push` catches it before the push (switch it on per clone: `CONTRIBUTING.md`). CI (`.github/workflows/ci.yml`, on pull requests and `main`) runs the suite (Linux and Windows), `ruff check .` (`ruff.toml`) and `shellcheck`; run both linters before pushing (`docs/tests.md`). `emails.yml` checks commit emails and the pull request's text (`CONTRIBUTING.md`). `.github/workflows/claude-review.yml` has Claude review each PR (comments only; needs the repo secret `CLAUDE_CODE_OAUTH_TOKEN`).
- Principles (`docs/adr.md`, 17): logic in functions that take and return values, one home per piece of knowledge inside a plugin, ruff's complexity limits. Refactor what you touch; the rest is an issue labelled `refactor`.
- The repo is public: commit emails must be anonymous; how, and the other contributor rules: `CONTRIBUTING.md`.
- Readers are read-only. The `proton` plugin's read-only rests on the reader's operation allowlist (`drive.py`, started by `drive.sh`) and its own hook (`plugins/proton/scripts/guard.sh`); don't weaken either without saying so in the commit message. Both are guardrails, not a security boundary.
- Readers are general and know nothing of their callers. A reader's commands, output, exit codes, `status` fields and MCP tools are its public interface, pinned by tests and golden files (`docs/architecture.md`, "The readers' interface", lists all): within one interface version it only grows; anything else is a new version that replaces the old one and comes with a migration path for the repos that rely on it (`docs/adr.md`, 5).
- `tests/onenote/*.golden` pin the `onenote` reader's `page.txt` format. They were rendered by the earlier PowerShell reader; never regenerate them from `onenote.py`, and change the format only as a new interface version. The `onenote` reader's read-only rests on its scope check, GET-only requests to `graph.microsoft.com` and its resource-link check (`onenote.py`); don't weaken them without saying so in the commit message.
- The `proton` plugin is disabled in this repo (`.claude/settings.json`): its hook would refuse every edit here that mentions the CLI.
- Remote is the public GitHub repo `draitchbar/aitchbar-ai-tools`. Plugins are installed from GitHub (`/plugin install`) or from a local clone, and must work either way (`docs/adr.md`, 1); READMEs give the GitHub route.
- Decisions that shape the repo are in `docs/adr.md` (numbered; never renumbered; at most 250 words each). Plans go in `docs/plans/<slug>.md` and are deleted when their work is done. An issue worth doing that needs a plan first gets the `needs-plan` label.
- The skills `/fix-issues-ai` and `/implement-feature-ai` (`.claude/skills/`, sharing `.claude/skills/agent-pr-flow.md`) turn issues and goals into pull requests. Agents always ask the owner before adding or changing an ADR entry, and before a change that adds much maintenance cost or complexity (`agent-pr-flow.md`, "When to ask").
