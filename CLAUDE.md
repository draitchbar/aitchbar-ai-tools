# aitchbar-ai-tools

A Claude Code plugin marketplace (`.claude-plugin/marketplace.json`, one folder per plugin under `plugins/`). See README.md.

## Rules for editing this repo
- Keep LF line endings (`.gitattributes`: `* text=auto eol=lf`). Never introduce CRLF: Windows machines load the plugins straight from their clone.
- Shell scripts are POSIX-style bash that must run under Linux bash and Git Bash on Windows: no `jq`, no GNU-only flags beyond what Git Bash ships. Python, where a plugin uses it, is standard library only, 3.9 or later, started through a launcher that fails closed. The tests are Python too and may use pytest (pinned in CI, 8.4.2: the last for 3.9); the plugins never do.
- Any change to a plugin's scripts or hooks needs a matching test in `tests/test_*.py`, and everything under "Validation" green before committing. Tests never call a real CLI or account; they use fakes (`tests/<plugin>/`).
- Never push to `main`: work on a branch and open a PR, squash-merged. The `main` ruleset on GitHub enforces this; two local guardrails catch it before the push: `.githooks/pre-push` (per clone: `git config core.hooksPath .githooks`) and the Claude hook `.claude/hooks/no-push-main.sh` (`.claude/settings.json`). What CI checks: "Validation".
- The repo is public: commit emails must be anonymous. Author, committer and every email in a commit message (`Co-Authored-By:` trailers) are GitHub noreply addresses (`<id>+<user>@users.noreply.github.com`), or `noreply@anthropic.com` / `noreply@github.com`. No `Claude-Session:` trailers or Claude session links. `scripts/check-commit-emails.sh` checks this in the pre-push hook and in CI; never push with `--no-verify`. Contributor rules: `CONTRIBUTING.md`.
- Readers are read-only. The `proton` plugin's read-only rests on the reader's operation allowlist (`drive.py`, started by `drive.sh`) and its own hook (`plugins/proton/scripts/guard.sh`); don't weaken either without saying so in the commit message. Both are guardrails, not a security boundary.
- `tests/proton/wiki-contract.golden` is what wiki-tools' `proton-files` contract (`plugins/wiki/sources/proton-files/SOURCE.md` there) relies on. Change it only together with that contract.
- `tests/onenote/*.golden` pin the `onenote` reader's `page.txt` format, which wikis diff against their snapshots (wiki-tools' `onenote` contract). They were rendered by the earlier PowerShell reader; never regenerate them from `onenote.py`, and change the format only together with that contract. The `onenote` reader's read-only rests on its scope check, GET-only requests to `graph.microsoft.com` and its resource-link check (`onenote.py`); don't weaken them without saying so in the commit message.
- The `proton` plugin is disabled in this repo (`.claude/settings.json`): its hook would refuse every edit here that mentions the CLI.
- Remote is the public GitHub repo `draitchbar/aitchbar-ai-tools`. Machines load the plugins from a local clone (README), not from `/plugin install`.
- Agent pull request flows (the `dev` plugin's `/dev:fix-issues-ai`, `/dev:design-feature-ai`, `/dev:implement-feature-ai`, optional per user): this repo's profile is `docs/agent-pr-profile.md`.

## Validation
- Setup: Python 3.9 or later, and the tools CI pins: `python -m pip install pytest==8.4.2 ruff==0.16.9 shellcheck-py==0.11.0.1`.
- Green before a commit: `python -m pytest tests`, `ruff check .` (`ruff.toml`), and `shellcheck $(git ls-files '*.sh') tests/proton/fake-proton-drive .githooks/pre-push`.
- CI on every pull request (`.github/workflows/ci.yml`): `lint` (ruff, shellcheck), `emails` (`scripts/check-commit-emails.sh` over the pull request's commits) and `test` (the suite on Linux and on Windows with Git Bash, Python 3.13). `.github/workflows/claude-review.yml` has Claude review each pull request (comments only; needs the repo secret `CLAUDE_CODE_OAUTH_TOKEN`).
