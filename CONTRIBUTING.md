# Contributing

aitchbar-ai-tools is shared for people to install and use. Issues and pull requests are open to invited collaborators only; anyone may read, fork and use the code under the MIT license (`LICENSE`).

## For collaborators

- **Workflow:** a branch pushed to `draitchbar/aitchbar-ai-tools` (not a fork: fork PRs get no secrets, so the Claude review is skipped), a pull request, squash merge; `main` changes no other way. CI (`.github/workflows/ci.yml`) runs lint, the email check and the tests on Linux and Windows; Claude reviews each pull request (`claude-review.yml`). How to change the code (bash and Python rules, tests for every script or hook change, lint, LF line endings) is in `AGENTS.md`.
- **Before your first push,** switch on the hooks in your clone: `git config core.hooksPath .githooks`. They refuse pushes to `main` and commits with non-noreply emails. Never push with `--no-verify`.
- **Anonymous commit emails:** turn on "Keep my email addresses private" in your GitHub email settings, and commit as your noreply address (`git config user.email <id>+<user>@users.noreply.github.com`). The squash commit on `main` uses your GitHub email. Author, committer and every email in a commit message (`Co-Authored-By` trailers too) are GitHub noreply addresses, or `noreply@anthropic.com` / `noreply@github.com` (an agent's own trailer is fine); no `Claude-Session:` trailers or Claude session links, which point into private sessions. `scripts/check-commit-emails.sh` checks this in the pre-push hook and in CI.
- **Nothing private in public places:** files, commits, branch names, PR text, issues and comments are public, and a push to a public repo can't be taken back, even by deleting the branch. Tests use made-up names and reserved domains (`example.com`, `.invalid`).
- **Trust:** the checks run your branch's own copy of the workflows and scripts, with the repo's secrets. Changes to `.github/workflows/`, `.githooks/` and `scripts/` are reviewed by the owner before merging.

## Loading plugins from a clone

Users install from GitHub (README). To try a change before it is merged, load the plugins from your clone instead; a restart picks up edits, and `git pull` updates it.

- **Claude Code:** in your user settings (`~/.claude/settings.json`; Windows `%USERPROFILE%\.claude\settings.json`), add the clone as a directory marketplace and enable the plugin, without `claude plugin install`, then restart (or `/reload-plugins`):
  ```json
  {
    "extraKnownMarketplaces": {
      "aitchbar-ai-tools": { "source": { "source": "directory", "path": "/home/<you>/src/aitchbar-ai-tools" } }
    },
    "enabledPlugins": { "proton@aitchbar-ai-tools": true }
  }
  ```
- **Copilot CLI:** `copilot plugin marketplace add <clone path>`, then `copilot plugin install <plugin>@aitchbar-ai-tools`, then restart.

The `proton` plugin is disabled in this repo's `.claude/settings.json`, which both clients read: its hook would refuse every edit here that mentions the CLI.

## Running the tests

Prerequisites:
- **uv** ([install](https://docs.astral.sh/uv/getting-started/installation/)). It fetches the Python version and the pinned tools for each run into a cached, throwaway environment; nothing goes into your own Python.
- **Windows:** Git for Windows (the tests find its bash) and PowerShell 7 (`pwsh`), for the hooks' PowerShell lines.

From the repo root, as CI runs them (CI uses the latest Python 3; put that version after `--python`):

```
uv run --no-project --python 3.15 --with pytest==8.4.2 python -m pytest tests -q
uvx ruff@0.16.9 check .
uvx --from shellcheck-py==0.11.0.1 shellcheck $(git ls-files '*.sh') tests/proton/fake-proton-drive .githooks/pre-push
```

The shellcheck line needs bash (Git Bash on Windows). To check that the plugins still run on the oldest Python they support, run the tests again with `--python 3.9`.

## Coding agents

The repo is developed from Claude Code and GitHub Copilot CLI alike, from the same files (`docs/adr.md`, 14): `AGENTS.md` (which `CLAUDE.md` imports), this file and the skills in `.claude/skills/`.

- **Copilot CLI:** 1.0.117 or later. Trust the folder: the repo's settings, skills and instructions load only in a trusted folder. `/instructions` and `/skills list` show what loaded.
- **Skills:** `/fix-issues-ai` and `/implement-feature-ai`, in either agent.
- **Not here:** `--allow-all` or `--yolo`; `/delegate` and GitHub MCP write tools, which commit on GitHub past the pre-push hook.
