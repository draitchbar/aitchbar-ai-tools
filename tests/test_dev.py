"""The dev plugin: no scripts or hooks, so its structure is checked — the
marketplace entry, plugin.json, the skills' frontmatter and guard line, the
shared flow they cite, LF endings — and that this repo's own profile
matches what the skills read."""

import json
import re

import pytest
from conftest import TESTS

ROOT = TESTS.parent
PLUGIN = ROOT / "plugins" / "dev"
SKILLS = sorted(PLUGIN.glob("skills/*/SKILL.md"))
FLOW = PLUGIN / "flow.md"
TEMPLATE = PLUGIN / "profile-template.md"


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    head, body = text[4:].split("\n---\n", 1)
    fields = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return fields, body


def headings(path, level="## "):
    return [line[len(level):] for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(level)]


def test_marketplace_entry():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entries = [p for p in market["plugins"] if p["name"] == "dev"]
    assert len(entries) == 1
    assert entries[0]["source"] == "./plugins/dev"
    assert entries[0]["description"]


def test_plugin_manifest():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "dev"
    assert manifest["description"]


def test_skills():
    assert [p.parent.name for p in SKILLS] == ["design-feature-ai", "fix-issues-ai", "implement-feature-ai"]


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skill_is_manual_only(path):
    """Manual-only, and the body's first line stops a model that loaded the
    skill itself (Copilot CLI can read a skill file it won't start)."""
    fields, body = frontmatter(path)
    name = path.parent.name
    assert fields["name"] == name
    assert fields["description"]
    assert fields["disable-model-invocation"] == "true"
    first = [line for line in body.splitlines() if line.strip() and not line.startswith("#")][0]
    assert first.startswith(f"Run only when the user typed `/{name}`"), first


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skill_cites_flow_and_profile(path):
    """Every section of flow.md a skill cites exists, and so does every
    profile heading it cites."""
    text = path.read_text(encoding="utf-8")
    assert "<base>/../../flow.md" in text
    assert "docs/agent-pr-profile.md" in text
    flow = set(headings(FLOW))
    for cited in re.findall(r"`flow\.md`, \"([^\"]+)\"", text):
        assert cited in flow, cited
    profile = set(headings(TEMPLATE))
    for cited in re.findall(r"[Tt]he profile's \"([^\"]+)\"", text):
        assert cited in profile, cited


def test_flow_names_instructions_and_template_headings():
    """The repo's checks come from AGENTS.md or CLAUDE.md (no fixed
    heading) and the CI workflows."""
    text = FLOW.read_text(encoding="utf-8")
    for source in ("`AGENTS.md`", "`CLAUDE.md`", "`.github/workflows/*.yml`", "**the repo's checks**"):
        assert source in text, source
    for heading in headings(TEMPLATE):
        assert heading.lower() in text.lower(), heading


def test_repo_profile_matches_template():
    assert headings(ROOT / "docs" / "agent-pr-profile.md") == headings(TEMPLATE)


@pytest.mark.parametrize("path", sorted(p for p in PLUGIN.rglob("*") if p.is_file()), ids=lambda p: p.name)
def test_lf_endings(path):
    assert b"\r\n" not in path.read_bytes()
