"""The misc plugin: no scripts or hooks, so only its structure is checked —
the marketplace entry, plugin.json, equal descriptions and LF endings. The
SKILL.md format is checked by test_skill_format.py."""

import json

import pytest
from conftest import TESTS

ROOT = TESTS.parent
PLUGIN = ROOT / "plugins" / "misc"


def test_marketplace_entry():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entries = [p for p in market["plugins"] if p["name"] == "misc"]
    assert len(entries) == 1
    assert entries[0]["source"] == "./plugins/misc"
    assert entries[0]["description"]


def test_plugin_manifest():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "misc"
    assert manifest["description"]


def test_descriptions_equal():
    """plugin.json and the marketplace entry describe the plugin in the same words."""
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    entry = next(p for p in market["plugins"] if p["name"] == "misc")
    assert entry["description"] == manifest["description"]


@pytest.mark.parametrize("path", sorted(p for p in PLUGIN.rglob("*") if p.is_file()), ids=lambda p: p.name)
def test_lf_endings(path):
    assert b"\r\n" not in path.read_bytes()
