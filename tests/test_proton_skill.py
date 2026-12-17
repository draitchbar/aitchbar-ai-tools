"""The proton skill's `allowed-tools` item and the session header's bash call
line agree as text (plan A1.5): Claude pre-approves a reader call only if the
call, written as hook.py writes it for the loaded plugin folder, matches the
item with `${CLAUDE_PLUGIN_ROOT}` replaced by that folder."""

import importlib.util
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
