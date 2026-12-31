"""The documentation's relative links: every file and #anchor they name exists."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PAGES = sorted([*REPO.glob("*.md"), *(REPO / "docs").rglob("*.md"), *REPO.glob("plugins/*/README.md"),
                *REPO.glob("plugins/*/docs/*.md")])
LINK = re.compile(r"\]\(([^)\s]+)\)")


def prose(text):
    """The lines outside fenced code blocks."""
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            yield line


def slug(heading):
    """GitHub's anchor for a heading (a link in it counts by its text)."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(text):
    found = set()
    for line in prose(text):
        m = re.match(r"#{1,6} (.+)", line)
        if m:
            base = name = slug(m.group(1))
            n = 0
            while name in found:
                n += 1
                name = "%s-%d" % (base, n)
            found.add(name)
    return found


def broken(page, text):
    bad = []
    for line in prose(text):
        for link in LINK.findall(re.sub(r"`[^`]*`", "", line)):
            if re.match(r"[a-z]+:", link):
                continue
            name, _, anchor = link.partition("#")
            target = (page.parent / name) if name else page
            if name and not target.exists():
                bad.append(link)
            elif anchor and anchor not in anchors(text if target == page else target.read_text(encoding="utf-8")):
                bad.append(link)
    return bad


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.relative_to(REPO).as_posix())
def test_links_resolve(page):
    assert broken(page, page.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("text, bad", [
    ("# A b\n[x](#a-b)", []),
    ("# A b\n[x](#nope)", ["#nope"]),
    ("## 3. Sign in\n[x](#3-sign-in)", []),
    ("## Same\n## Same\n[x](#same-1)", []),
    ("## `x`, y (z)\n[x](#x-y-z)", []),
    ("```\n# not a heading\n```\n[x](#not-a-heading)", ["#not-a-heading"]),
    ("[x](nope.md) [y](README.md) [z](https://example.com/#q)", ["nope.md"]),
])
def test_broken_finds_bad_links(text, bad):
    assert broken(REPO / "page.md", text) == bad


# wiki-tools links to these from its own docs.
@pytest.mark.parametrize("page, anchor", [
    ("plugins/onenote/docs/setup.md", "work-or-school-account"),
    ("plugins/onenote/docs/setup.md", "3-sign-in"),
])
def test_anchors_linked_from_outside(page, anchor):
    assert anchor in anchors((REPO / page).read_text(encoding="utf-8"))
