# Contributing

aitchbar-ai-tools is shared for people to install and use. Issues and pull requests are open to invited collaborators only; anyone may read, fork and use the code under the MIT license (`LICENSE`).

## For collaborators

- **Workflow:** a branch pushed to `draitchbar/aitchbar-ai-tools` (not a fork: fork PRs get no secrets, so the Claude review is skipped), a pull request, squash merge; `main` changes no other way. CI (`.github/workflows/ci.yml`) runs lint, the email check and the tests on Linux and Windows; Claude reviews each pull request (`claude-review.yml`). How to change the code (bash and Python rules, tests for every script or hook change, lint, LF line endings) is in `CLAUDE.md`.
- **Before your first push,** switch on the hooks in your clone: `git config core.hooksPath .githooks`. They refuse pushes to `main` and commits with non-noreply emails. Never push with `--no-verify`.
- **Anonymous commit emails:** turn on "Keep my email addresses private" in your GitHub email settings, and commit as your noreply address (`git config user.email <id>+<user>@users.noreply.github.com`). The squash commit on `main` uses your GitHub email. `Co-Authored-By` trailers likewise use noreply addresses only (an agent's own trailer is fine); no `Claude-Session:` trailers, which point into private sessions.
- **Nothing private in public places:** files, commits, branch names, PR text, issues and comments are public, and a push to a public repo can't be taken back, even by deleting the branch. Tests use made-up names and reserved domains (`example.com`, `.invalid`).
- **Trust:** the checks run your branch's own copy of the workflows and scripts, with the repo's secrets. Changes to `.github/workflows/`, `.githooks/` and `scripts/` are reviewed by the owner before merging.
