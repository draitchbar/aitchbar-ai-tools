"""The proton skill's `allowed-tools` item and the session header's bash call
line agree as text (plan A1.5): Claude pre-approves a reader call only if the
call, written as hook.py writes it for the loaded plugin folder, matches the
item with `${CLAUDE_PLUGIN_ROOT}` replaced by that folder."""

import importlib.util
import json
import re

import pytest
from conftest import PLUGIN_P, REPO

_spec = importlib.util.spec_from_file_location("proton_hook", PLUGIN_P + "/scripts/hook.py")
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

SKILL = REPO / "plugins" / "proton" / "skills" / "drive" / "SKILL.md"
ROOT = "${CLAUDE_PLUGIN_ROOT}"
RUN = "Run the reader from bash as: "

CASES = [
    ("/home/u/.claude/plugins/cache/m/proton/1.0.0", False),
    ("/home/u/src/aitchbar-ai-tools/plugins/proton", False),
    ("/home/u/dir with space/plugins/proton", False),
    ("C:/Users/u/.claude/plugins/cache/m/proton/1.0.0", True),
    ("C:/Users/u/src/aitchbar-ai-tools/plugins/proton", True),
    ("D:/dir with space/plugins/proton", True),
]


def items():
    text = SKILL.read_bytes().decode("utf-8")
    front = text.split("\n---\n", 1)[0].split("\n")
    at = front.index("allowed-tools:")
    out = []
    for line in front[at + 1:]:
        if not line.startswith("  - "):
            break
        out.append(line[4:])
    return out


def test_one_allowed_tools_item():
    assert len(items()) == 1


@pytest.mark.parametrize("root, windows", CASES)
def test_bash_line_matches_item(root, windows):
    (item,) = items()
    assert item.startswith("Bash(") and item.endswith(" *)")
    expected = item[len("Bash("):-len(" *)")].replace(ROOT, root)
    header = hook.header_text(windows, root, (3, 12))
    lines = [line[len(RUN):] for line in header.split("\n") if line.startswith(RUN)]
    assert lines == [expected]
    assert re.fullmatch(r"bash '[^']*/scripts/drive\.sh'", lines[0])


def test_readme_has_the_section_the_header_points_to():
    readme = (REPO / "plugins" / "proton" / "README.md").read_bytes().decode("utf-8")
    assert "## " + hook.README_SECTION in readme.split("\n")
    assert 'section "%s"' % hook.README_SECTION in SKILL.read_bytes().decode("utf-8")


def test_skill_falls_back_to_mcp_without_a_call_line():
    """Without a call line for its shell (Copilot CLI on Windows: "PowerShell: no command offered"), the skill
    uses the proton MCP tools when the session has them, and stops only without them; the header says so too."""
    body = SKILL.read_bytes().decode("utf-8")
    rule = next(ln for ln in body.split("\n") if ln.startswith("- **No call line:**"))
    assert "no command offered" in rule and rule.index("MCP tools") < rule.index("stop")
    assert "proton MCP tools" in hook.header_text(True, "C:/x/proton", (3, 12)).split("\n")[-1]


def test_skill_looks_up_deferred_tools_before_stopping():
    """A client may defer MCP tools behind its tool search, so the skill has the reader look them up there
    before the rule that stops without them."""
    body = SKILL.read_bytes().decode("utf-8")
    para = next(ln for ln in body.split("\n") if ln.startswith("**MCP tools:**"))
    assert "Deferred tools count as in the list" in para and "tool search" in para
    rule = next(ln for ln in body.split("\n") if ln.startswith("- **No call line:**"))
    assert body.index(para) < body.index(rule) and "If that lookup finds none, stop" in rule


def test_readme_claims_match_the_live_runs():
    """The README's status rows (ADR 15): Claude Code on both OSes and Copilot CLI on Windows, through the MCP
    tools, are claimed from their live runs; Copilot CLI on Linux is not."""
    text = (REPO / "plugins" / "proton" / "README.md").read_bytes().decode("utf-8")
    rows = {ln.split("|")[1].strip(): ln.split("|")[2].strip() for ln in text.splitlines()
            if ln.startswith(("| Claude Code,", "| Copilot CLI,"))}
    assert set(rows) == {"Claude Code, Linux", "Claude Code, Windows (Git Bash)", "Copilot CLI, Windows", "Copilot CLI, Linux"}
    assert all(rows[k].startswith("Live run passed") for k in rows if k != "Copilot CLI, Linux")
    assert "MCP tools" in rows["Copilot CLI, Windows"] and rows["Copilot CLI, Linux"] == "Not claimed yet"


def test_header_names_this_skill():
    """The header says which skill to load: <plugin name>:<skill name>."""
    manifest = json.loads((REPO / "plugins" / "proton" / ".claude-plugin" / "plugin.json").read_bytes().decode("utf-8"))
    front = SKILL.read_bytes().decode("utf-8").split("\n---\n", 1)[0]
    (skill,) = re.findall(r"^name: (\S+)$", front, re.M)
    header = hook.header_text(False, "/home/u/plugin", (3, 12))
    assert re.findall(r"Load the (\S+) skill", header) == ["%s:%s" % (manifest["name"], skill)]
