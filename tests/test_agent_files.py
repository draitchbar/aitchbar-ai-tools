"""The files coding agents read (docs/adr.md, 14): the rules are written once
for Claude Code and Copilot CLI. CLAUDE.md only imports AGENTS.md, which
imports CONTRIBUTING.md; the policy lives in CONTRIBUTING.md alone; no
tracked instruction, skill or config file only one agent reads, no symlinks,
no repo agent hooks or committed permissions; the skills, their shared flow
and the review workflow name AGENTS.md as the rules."""

import json
import subprocess

import pytest
from conftest import REPO

ONE_AGENT_ONLY = [".github/copilot-instructions.md", ".github/instructions", ".github/skills",
                  ".github/agents", ".github/mcp.json", ".github/copilot/settings.json",
                  ".agents", "GEMINI.md", ".claude/CLAUDE.md", ".claude/hooks"]
NAMING_RULES = [*sorted((REPO / ".claude" / "skills").glob("*/SKILL.md")),
                REPO / ".claude" / "skills" / "agent-pr-flow.md",
                REPO / ".github" / "workflows" / "claude-review.yml"]


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=True).stdout.decode()


def test_claude_md_is_the_import():
    assert (REPO / "CLAUDE.md").read_bytes() == b"@AGENTS.md\n"


def test_agents_md_imports_contributing():
    agents = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    assert "@CONTRIBUTING.md" in agents.split("\n")
    size = len(agents.encode()) + (REPO / "CONTRIBUTING.md").stat().st_size
    assert size < 8192, "AGENTS.md with CONTRIBUTING.md is %d bytes; keep the rules short" % size


def test_policy_lives_in_contributing():
    contributing = (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8")
    agents = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    for phrase in ("core.hooksPath", "noreply", "--no-verify"):
        assert phrase in contributing and phrase not in agents, phrase


def test_no_one_agent_files():
    """Tracked files only: an untracked local file is the developer's own."""
    assert [p for p in ONE_AGENT_ONLY if git("ls-files", "--", p)] == []


def test_no_symlinks():
    assert [ln for ln in git("ls-files", "-s").split("\n") if ln.startswith("120000 ")] == []


def test_settings_only_enable_plugins():
    """No hooks and no permissions: Copilot runs the hooks and ignores the
    permissions."""
    with open(str(REPO / ".claude" / "settings.json"), encoding="utf-8") as f:
        assert set(json.load(f)) == {"enabledPlugins"}


@pytest.mark.parametrize("path", NAMING_RULES, ids=lambda p: str(p.relative_to(REPO)))
def test_rules_file_is_agents_md(path):
    text = path.read_text(encoding="utf-8")
    assert "AGENTS.md" in text
    assert "`CLAUDE.md`, `CONTRIBUTING.md`" not in text and "Read CLAUDE.md" not in text
