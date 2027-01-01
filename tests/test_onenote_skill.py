"""The onenote skill (plugins/onenote/skills/reader/SKILL.md) and the session
header (scripts/session_start.py) agree (plan 3.4, A1.4, A1.5).

The header's bash call line, for a sample root, equals the text of every
`allowed-tools` item up to ` <command> *)` with `${CLAUDE_PLUGIN_ROOT}`
replaced by that root. This proves the text only: whether Claude Code
expands the variable and matches a `C:/...` call on Windows is live check S1.
The skill quotes the header's label, "no command offered", its placeholder
and the README section name verbatim, and carries the PowerShell check and
the launcher-name mapping."""

import importlib.util
import json
import re

import pytest
from conftest import REPO

PLUGIN = REPO / "plugins" / "onenote"
SKILL = PLUGIN / "skills" / "reader" / "SKILL.md"

_spec = importlib.util.spec_from_file_location("onenote_session_start", str(PLUGIN / "scripts" / "session_start.py"))
ss = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ss)

ROOT = "${CLAUDE_PLUGIN_ROOT}"
RUN = "Run the reader from bash as: "
COMMANDS = ["status", "notebooks", "sections", "pages", "recent", "search", "page", "section-export", "files"]

CASES = [
    ("/home/u/.claude/plugins/cache/m/onenote/1.0.0", False),
    ("/home/u/src/aitchbar-ai-tools/plugins/onenote", False),
    ("/home/u/dir with space/plugins/onenote", False),
    ("C:/Users/u/.claude/plugins/cache/m/onenote/1.0.0", True),
    ("C:/Users/u/src/aitchbar-ai-tools/plugins/onenote", True),
    ("D:/dir with space/plugins/onenote", True),
]

PS_CHECK = '`"$($PSVersionTable.PSVersion) $PSNativeCommandArgumentPassing"`'
MAPPING = ("any reader message, hint, usage or error that names `onenote.sh` or `\"<plugin>/scripts/onenote.sh\"` "
           "(the `status` `hint`, sign-in errors, usage) means the header's call line for the shell in use, "
           "with the same arguments.")


def text():
    return SKILL.read_bytes().decode("utf-8")


def body():
    return text().split("\n---\n", 1)[1]


def items():
    front = text().split("\n---\n", 1)[0].split("\n")
    at = front.index("allowed-tools:")
    out = []
    for line in front[at + 1:]:
        if not line.startswith("  - "):
            break
        out.append(line[4:])
    return out


def test_nine_read_items_in_order():
    assert items() == ["Bash(bash '%s/scripts/onenote.sh' %s *)" % (ROOT, c) for c in COMMANDS]


@pytest.mark.parametrize("root, windows", CASES)
def test_bash_line_matches_every_item(root, windows):
    header = ss.header_text(windows, root, (3, 12))
    lines = [line[len(RUN):] for line in header.split("\n") if line.startswith(RUN)]
    assert len(lines) == 1
    assert re.fullmatch(r"bash '[^']*/scripts/onenote\.sh'", lines[0])
    for item, command in zip(items(), COMMANDS):
        tail = " %s *)" % command
        assert item.startswith("Bash(") and item.endswith(tail)
        assert item[len("Bash("):-len(tail)].replace(ROOT, root) == lines[0]


def test_header_names_this_skill():
    """The header says which skill to load: <plugin name>:<skill name>."""
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_bytes().decode("utf-8"))
    front = text().split("\n---\n", 1)[0]
    (skill,) = re.findall(r"^name: (\S+)$", front, re.M)
    header = ss.header_text(False, "/home/u/plugin", (3, 12))
    assert re.findall(r"Load the (\S+) skill", header) == ["%s:%s" % (manifest["name"], skill)]


def test_skill_quotes_the_header():
    b = body()
    assert "`%s`" % ss.LABEL in b
    assert '"no command offered"' in b
    assert "`{onenote}`" in b
    assert "{onenote}" in ss.header_text(False, "/x/onenote", (3, 12))
    assert 'section "%s"' % ss.README_SECTION in b
    assert ROOT not in b
    assert "Never guess a path." in b
    assert "Never run the bash line from PowerShell or the other way round." in b
    assert "or from this skill's own folder (no `../../scripts/…`)" in b


def test_skill_has_the_powershell_check_and_its_stop():
    b = body()
    assert PS_CHECK in b
    assert "7.3 or later" in b and "`Windows` or `Standard`" in b
    assert "run no reader command" in b and "setup guide" in b
    assert "followed by `signin --device` (or the command the user asked for, with its arguments)" in b
    assert "check the shell as the skill says" in ss.header_text(True, "C:/x/onenote", (3, 12))


def test_skill_maps_launcher_names():
    assert MAPPING in body()
    assert "give them the sign-in terminal line as in step 4 of the sign-in below, not the line for your shell" in body()


def test_skill_refresh_mode_never_signs_in():
    b = body()
    assert "if `source` is `ONENOTE_REFRESH_TOKEN`, never sign in" in b and "export-refresh" in b
    assert b.index("**Refresh mode:**") < b.index("**Through the MCP tools**") < b.index("**Through the shell call:**")


def test_skill_sign_in_steps():
    b = body()
    for step in ("{onenote} signin --device --start", "{onenote} signin --device --wait", "run_in_background: true",
                 'mode: "async"', "`shellId`", "Never run `--wait` in the foreground", "Terminal fallback",
                 "`signin --browser`", "start no second `--wait`", "never start `--wait`",
                 "the line that the header's \"Sign-in in the user's own terminal:\" line names",
                 "on Windows the PowerShell line in PowerShell 7 (never cmd.exe), even when you use the Bash tool"):
        assert step in b
    assert b.index("--device --start") < b.index("--device --wait") < b.index("Terminal fallback")
    # Through the MCP tools: no sign-in tool; the user runs status's signinCommand.
    assert "**Through the MCP tools** there is no sign-in tool, and `status` adds `signinCommand`." in b
    assert b.index("there is no sign-in tool") < b.index("**Through the shell call:**") < b.index("--device --start")


def test_skill_has_caller_section():
    b = body()
    assert "## For callers that bind the reader" in b
    assert "uses the plugin's MCP tools" in b and "never a script path" in b and "never the session header's lines" in b
    # Scoped before the header lookup and its Stop rule, so a session with the MCP tools reads it first.
    scope = "when the onenote MCP tools are in this session's tool list"
    assert b.index("## The reader's call") < b.index(scope) < b.index("**Stop**")


def test_skill_has_callers_look_up_deferred_tools():
    """A client may defer MCP tools behind its tool search, so a caller looks them up there before it concludes
    that the session has none. The skill's own route stays the header's call line, with its Stop rule."""
    para = next(ln for ln in body().split("\n") if ln.startswith("**MCP tools:**"))
    assert "Deferred tools count as in the list" in para and "tool search" in para
    assert para.index("tool search") < para.index("This skill's own route is the header's call line below.")


README = PLUGIN / "README.md"
SETUP = PLUGIN / "docs" / "setup.md"


def test_readme_has_the_session_header_section_the_header_names():
    text = README.read_text(encoding="utf-8")
    assert "\n## %s\n" % ss.README_SECTION in text
    assert 'see the onenote README "%s"' % ss.README_SECTION in ss.header_text(False, "/x/with'quote", (3, 12))
    assert "`%s`" % ss.LABEL in text


def test_setup_links_the_session_header():
    assert "../README.md#session-header" in SETUP.read_text(encoding="utf-8")


def test_readme_claims_copilot_for_personal_accounts_only():
    """Copilot CLI, personal account: claimed on Linux and Windows after their live runs (ADR 15); work accounts aren't."""
    text = README.read_text(encoding="utf-8")
    rows = {ln.split("|")[1].strip(): [c.strip() for c in ln.split("|")[2:-1]]
            for ln in text.splitlines() if ln.startswith("| Copilot CLI")}
    assert sorted(rows) == ["Copilot CLI, Linux", "Copilot CLI, Windows"]
    for personal, work in rows.values():
        assert personal.startswith("Live run passed") and work == "Not claimed yet"
    for ln in text.splitlines():
        if "Copilot" in ln and re.search(r"verified|works with", ln, re.I):
            assert "not claimed" in ln.lower(), ln


def test_readme_title_and_setup_intro_claims():
    """The title claims no client beyond Claude Code; the setup intro names both clients on both OSes (ADR 15)."""
    title = README.read_text(encoding="utf-8").splitlines()[0]
    assert title.startswith("# ") and "Copilot" not in title
    text = SETUP.read_text(encoding="utf-8")
    for ln in text.splitlines():
        if "Copilot" in ln and re.search(r"verified|works with", ln, re.I):
            assert "not claimed" in ln.lower(), ln
    assert "for Claude Code and GitHub Copilot CLI on Windows and Linux" in text.split("\n## ")[0]


def test_skill_writes_command_words_bare():
    """The allowed-tools items match `<line> status`, not `<line> 'status'`: the skill says to write the
    command word and option names bare and to quote only values."""
    body = SKILL.read_bytes().decode("utf-8").split("\n---\n", 1)[1]
    assert "Write the command word and the `--option` names bare" in body
    assert "put every value in single quotes" in body
