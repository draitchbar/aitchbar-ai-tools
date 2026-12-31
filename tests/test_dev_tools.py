"""The dev tools' pins stand in ci.yml and again in docs/tests.md: the two agree."""

import re

import pytest
from conftest import REPO

FILES = [".github/workflows/ci.yml", "docs/tests.md"]


@pytest.mark.parametrize("tool", ["pytest", "pytest-xdist", "ruff", "shellcheck-py"])
def test_the_pins_agree(tool):
    pins = {}
    for f in FILES:
        text = (REPO / f).read_text(encoding="utf-8")
        pins[f] = set(re.findall(r"(?<![\w-])%s(?:==|@)(\d[\w.]*)" % re.escape(tool), text))
        assert len(pins[f]) == 1, "%s: one pinned version of %s, not %s" % (f, tool, sorted(pins[f]))
    assert pins[FILES[0]] == pins[FILES[1]], pins
