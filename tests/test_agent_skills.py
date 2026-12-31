"""The agent pull request skills and the docs they rely on (ADR entries 11
and 12): no scripts, so their structure is checked. The skills are
manual-only with the guard line Copilot CLI needs; every section of
agent-pr-flow.md a skill cites exists; every `docs/adr.md`, N citation names
an entry that exists; the ADR's entries are numbered 1, 2, 3, ... with none
skipped or repeated, and each short; LF endings."""

import re

import pytest
from conftest import REPO

SKILLS_DIR = REPO / ".claude" / "skills"
FLOW = SKILLS_DIR / "agent-pr-flow.md"
ADR = REPO / "docs" / "adr.md"
SKILLS = sorted(SKILLS_DIR.glob("*/SKILL.md"))
CITING = SKILLS + [FLOW, REPO / "AGENTS.md"]


def frontmatter(path):
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "---", path
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep and not key.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields, "\n".join(lines[end + 1:])


def headings(path, level):
    prefix = "#" * level + " "
    return [line[len(prefix):] for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(prefix)]


def test_the_skills():
    assert [p.parent.name for p in SKILLS] == ["fix-issues-ai", "implement-feature-ai"]


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skill_is_manual_only(path):
    """Manual-only, a description quoted for Copilot's strict YAML, and a
    first body line that stops a model that loaded the skill itself."""
    fields, body = frontmatter(path)
    name = path.parent.name
    assert fields["name"] == name
    assert fields["description"].startswith('"') and fields["description"].endswith('"')
    assert fields["disable-model-invocation"] == "true"
    first = [line for line in body.splitlines() if line.strip() and not line.startswith("#")][0]
    assert first.startswith(f"Run only when the user typed `/{name}`"), first


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skill_reads_the_flow(path):
    """Each skill names the shared flow; test_flow_citations_exist checks
    the sections it cites."""
    assert "`.claude/skills/agent-pr-flow.md`" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", CITING, ids=lambda p: p.name if p.name != "SKILL.md" else p.parent.name)
def test_flow_citations_exist(path):
    """`agent-pr-flow.md`, "Section" citations name existing sections."""
    sections = set(headings(FLOW, 2))
    cited = set(re.findall(r"agent-pr-flow\.md`, \"([^\"]+)\"", path.read_text(encoding="utf-8")))
    assert cited <= sections, sorted(cited - sections)


def adr_numbers():
    return [int(m.group(1)) for h in headings(ADR, 2) if (m := re.match(r"(\d+)\. ", h))]


def test_adr_numbering():
    numbers = adr_numbers()
    assert numbers == list(range(1, len(numbers) + 1))


def test_adr_entries_are_short():
    """An entry has at most 250 words, its heading and date line (the italic line below it) not counted (entry 11)."""
    entries = re.split(r"^## (?=\d+\. )", ADR.read_text(encoding="utf-8"), flags=re.M)[1:]
    assert len(entries) == len(adr_numbers())
    counts = {e.split(".")[0]: len(re.sub(r"\A.*\n+(\*[^*\n].*\*\n)?", "", e).split()) for e in entries}
    long = ["entry %s has %d words" % (n, c) for n, c in counts.items() if c > 250]
    assert not long, "%s; at most 250 (docs/adr.md, 11)" % ", ".join(long)


@pytest.mark.parametrize("path", CITING, ids=lambda p: p.name if p.name != "SKILL.md" else p.parent.name)
def test_adr_citations_exist(path):
    """Citations written `docs/adr.md`, N name existing entries."""
    numbers = set(adr_numbers())
    cited = {int(n) for n in re.findall(r"`docs/adr\.md`, (\d+)", path.read_text(encoding="utf-8"))}
    assert cited <= numbers, sorted(cited - numbers)


def test_no_plan_in_a_plugin_folder():
    """Plans go in docs/plans/ (which may be empty, and so absent, when no
    work is open)."""
    assert not list((REPO / "plugins").glob("*/PLAN.md"))


@pytest.mark.parametrize("path", [REPO / "AGENTS.md", REPO / "CLAUDE.md", REPO / "CONTRIBUTING.md", REPO / "README.md", FLOW, *SKILLS,
                                  *sorted((REPO / "docs").rglob("*.md"))],
                         ids=lambda p: str(p.relative_to(REPO)))
def test_lf_endings(path):
    assert b"\r\n" not in path.read_bytes()
