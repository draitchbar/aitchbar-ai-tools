# Running the tests

Prerequisites:
- **uv** ([install](https://docs.astral.sh/uv/getting-started/installation/)). It fetches the Python version and the pinned tools for each run into a cached, throwaway environment; nothing goes into your own Python.
- **Windows:** Git for Windows (the tests find its bash) and PowerShell 7 (`pwsh`), for the hooks' PowerShell lines.

From the repo root, as CI runs them (CI uses the latest Python 3; put that version after `--python`):

```
uv run --no-project --python 3.15 --with pytest==8.4.2 --with pytest-xdist==3.8.0 python -m pytest tests -q -n auto --dist loadfile
uvx ruff@0.16.9 check .
uvx --from shellcheck-py==0.11.0.1 shellcheck $(git ls-files '*.sh') tests/proton/fake-proton-drive .githooks/pre-push
```

The shellcheck line needs bash (Git Bash on Windows). To check that the plugins still run on the oldest Python they support, run the tests again with `--python 3.9`.
