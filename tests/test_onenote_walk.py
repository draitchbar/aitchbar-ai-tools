"""Walk rows (--walk on page and section-export) of the onenote reader
(plugins/onenote/scripts/onenote.py), in-process against the fake Graph
(tests/onenote/fake_graph.py). Never a real account or the network.

tests/onenote/walk-rows.tsv pins the format: the hash of fixed texts (the
golden page's page.txt and variants of it) and the rows the fake account
gives. Written once and reviewed; never regenerated to make a test pass."""

import hashlib
import importlib.util
import io
import json
import os
import sys

import pytest
from conftest import REPO

sys.path.insert(0, str(REPO / "tests" / "onenote"))
from fake_graph import FakeGraph, build_data  # noqa: E402

SCRIPTS = REPO / "plugins" / "onenote" / "scripts"
FIX = REPO / "tests" / "onenote"
RICH = "0-rich!1-page"
TRIPS = "Home > Archive > 2025 > Trips"


def _load():
    spec = importlib.util.spec_from_file_location("onenote", str(SCRIPTS / "onenote.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


on = _load()


class Out:
    def __init__(self):
        self.buffer = io.BytesIO()

    def write(self, s):
        self.buffer.write(s.encode("utf-8"))

    def flush(self):
        pass


@pytest.fixture
def state(tmp_path, monkeypatch):
    st = tmp_path / "config"
    monkeypatch.setenv("LOCALAPPDATA", str(st))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(st))
    monkeypatch.delenv("ONENOTE_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(on, "sleep", lambda s: None)
    monkeypatch.chdir(tmp_path)
    return st / "onenote-graph"


def extra_data():
    """The fake account plus a section "A/B 50%" (Home) with two pages, and a second page in Møde."""
    d = build_data()
    d["sections"].append({"id": "s-slash", "displayName": "A/B 50%", "parentNotebook": "nb-home",
                          "parentSectionGroup": None, "lastModifiedDateTime": "2026-04-05T08:00:00Z"})
    for i in (1, 2):
        d["pages"].append({"id": "0-slash%d!1-x" % i, "title": "Slash %d" % i, "section": "s-slash",
                           "createdDateTime": "2026-02-0%dT09:00:00Z" % i, "lastModifiedDateTime": "2026-02-0%dT09:00:00Z" % i,
                           "content": "<html><body><p>Slash body %d</p></body></html>" % i})
    d["pages"].append({"id": "0-mode2!1-page", "title": "Monthly", "section": "s-mode",
                       "createdDateTime": "2026-02-03T09:00:00Z", "lastModifiedDateTime": "2026-02-03T09:00:00Z",
                       "content": "<html><body><p>Minutes</p></body></html>"})
    return d


@pytest.fixture
def fake(state, monkeypatch):
    f = FakeGraph(on, extra_data())
    monkeypatch.setattr(on, "http_request", f.request)
    monkeypatch.setattr(on, "open_browser", f.open_browser)
    return f


@pytest.fixture
def cli(monkeypatch):
    def _run(*argv):
        o, e = Out(), Out()
        with monkeypatch.context() as m:
            m.setattr(sys, "stdout", o)
            m.setattr(sys, "stderr", e)
            rc = on.main([str(a) for a in argv])
        return rc, o.buffer.getvalue().decode("utf-8"), e.buffer.getvalue().decode("utf-8")
    return _run


@pytest.fixture
def signed_in(fake, cli):
    rc, out, err = cli("signin", "--device")
    assert rc == 0, err
    fake.log.clear()
    return fake


def write_config(state, **cfg):
    state.mkdir(parents=True, exist_ok=True)
    (state / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


def pinned():
    """walk-rows.tsv: {case: hash} from its two-field lines, and its three-field lines (rows) in order."""
    cases, rows = {}, []
    raw = (FIX / "walk-rows.tsv").read_bytes()
    assert b"\r" not in raw
    for line in raw.decode("utf-8").split("\n"):
        if not line or line.startswith("#"):
            continue
        f = line.split("\t")
        if len(f) == 2:
            cases[f[0]] = f[1]
        else:
            assert len(f) == 3, line
            rows.append(line + "\n")
    return cases, rows


def rows_of(path):
    raw = path.read_bytes()
    assert b"\r" not in raw
    return raw.decode("utf-8").splitlines(keepends=True)


# --- the hash: page.txt with every whitespace character removed --------------------

GOLDEN = (FIX / "page-rich.golden").read_bytes().decode("utf-8")
UNICODE_WS = "  　 \x85 \x0b\x0c"
CASES = {
    "page-rich.golden": GOLDEN,
    "spaces": GOLDEN.replace(" ", "   "),
    "tabs": GOLDEN.replace(" ", "\t"),
    "crlf": GOLDEN.replace("\n", "\r\n"),
    "blank-lines": "\n" + GOLDEN.replace("\n\n", "\n\n\n\n") + "\n\n",
    "nbsp": GOLDEN.replace(" ", " ").replace("the kitchen", "the kitchen"),
    "unicode-spaces": "".join(UNICODE_WS[i % len(UNICODE_WS)] if c == " " else c for i, c in enumerate(GOLDEN)),
    "word": GOLDEN.replace("Order the tiles", "Order the tile"),
}
SAME = ["spaces", "tabs", "crlf", "blank-lines", "nbsp", "unicode-spaces"]


def test_normalisation_pinned():
    cases, _ = pinned()
    assert set(cases) == set(CASES)
    for name, text in CASES.items():
        assert on.walk_hash(text) == cases[name], name
    for name in SAME:
        assert cases[name] == cases["page-rich.golden"], name
    assert cases["word"] != cases["page-rich.golden"]


def test_hash_definition():
    # sha256 over the UTF-8 bytes of the text with the whitespace removed, as "sha256:<hex>".
    assert on.walk_hash("A b ø\r\n") == "sha256:" + hashlib.sha256("Abø".encode()).hexdigest()
    assert on.walk_hash(" \t\n") == "sha256:" + hashlib.sha256(b"").hexdigest()


def test_whitespace_set():
    """Whitespace is NET_WS_CHARS (Unicode's White_Space, the page text format's
    set), not str.isspace(): U+001C-U+001F count as text, and so do zero-width
    characters."""
    base = on.walk_hash("ab")
    assert len(on.NET_WS_CHARS) == 25
    for c in on.NET_WS_CHARS:
        assert on.walk_hash("a" + c + "b") == base, hex(ord(c))
    for c in "\x1c\x1d\x1e\x1f​⁠﻿\x00":
        assert on.walk_hash("a" + c + "b") != base, hex(ord(c))


# --- rows -----------------------------------------------------------------------------

def test_rows_pinned(signed_in, cli, tmp_path):
    walk = tmp_path / "w" / "walk.tsv"
    for argv in (["page", "--id", RICH], ["section-export", "--id", "s-mode"], ["section-export", "--id", "s-slash"]):
        rc, out, err = cli(*argv, "--out-dir", tmp_path / "o", "--walk", walk, "--no-attachments", "--no-images")
        assert rc == 0, err
    assert rows_of(walk) == pinned()[1]


def test_same_row_both_ways(signed_in, cli, tmp_path):
    a, b = tmp_path / "a.tsv", tmp_path / "b.tsv"
    for sid, pid in (("s-trips", RICH), ("s-slash", "0-slash2!1-x"), ("s-mode", "0-mode!1-page")):
        assert cli("page", "--id", pid, "--out-dir", tmp_path / "o", "--walk", a)[0] == 0
        assert cli("section-export", "--id", sid, "--out-dir", tmp_path / "o", "--walk", b)[0] == 0
        row = rows_of(a)[-1]
        assert row in rows_of(b), (row, rows_of(b))
    assert rows_of(a)[0] == "%s\t%s/%s\t%s\n" % (RICH, TRIPS, RICH, on.walk_hash(GOLDEN))


def test_section_path_escaped(signed_in, cli, tmp_path):
    walk = tmp_path / "walk.tsv"
    # The caller's spelling differs in case and spacing; the row has the section list's.
    rc, out, err = cli("section-export", "--section", "home>a/b 50%", "--out-dir", tmp_path / "o", "--walk", walk)
    assert rc == 0, err
    assert [r.split("\t")[1] for r in rows_of(walk)] == ["Home > A%2FB 50%25/0-slash1!1-x", "Home > A%2FB 50%25/0-slash2!1-x"]
    assert on.walk_path({"path": "N > 100%2F/x"}) == "N > 100%252F%2Fx"


def test_rows_appended(signed_in, cli, tmp_path):
    walk = tmp_path / "walk.tsv"
    walk.write_bytes("earlier line ø\n".encode())
    for _ in range(2):
        assert cli("section-export", "--id", "s-mode", "--out-dir", tmp_path / "o", "--walk", walk)[0] == 0
    rows = rows_of(walk)
    assert rows[0] == "earlier line ø\n" and len(rows) == 5
    assert rows[1:3] == rows[3:5]
    assert [r.split("\t")[0] for r in rows[1:3]] == ["0-mode!1-page", "0-mode2!1-page"]
    assert rows[1].split("\t")[1] == "Work Notes > Møde/0-mode!1-page"


def test_failed_page_unreadable(signed_in, cli, tmp_path):
    walk = tmp_path / "walk.tsv"
    signed_in.fail.append({"match": "/pages/0-mode!1-page/content", "status": 500, "times": 10})
    rc, out, err = cli("section-export", "--id", "s-mode", "--out-dir", tmp_path / "o", "--walk", walk)
    assert rc == 0, err
    j = json.loads(out)
    assert j["failed"] == 1 and "error" in j["pages"][0]
    rows = rows_of(walk)
    assert rows[0] == "0-mode!1-page\tWork Notes > Møde/0-mode!1-page\tunreadable\n"
    assert rows[1].startswith("0-mode2!1-page\tWork Notes > Møde/0-mode2!1-page\tsha256:")


def test_output_unchanged(signed_in, cli, tmp_path):
    """page and section-export print the same JSON and write the same page.txt with and without --walk."""
    for argv in (["page", "--id", RICH], ["section-export", "--id", "s-trips"]):
        plain = cli(*argv, "--out-dir", tmp_path / "o")
        text = (tmp_path / "o" / "Kitchen & Møde plan_0rich1page" / "page.txt").read_bytes()
        walked = cli(*argv, "--out-dir", tmp_path / "o", "--walk", tmp_path / "w.tsv")
        assert plain == walked and plain[0] == 0
        assert (tmp_path / "o" / "Kitchen & Møde plan_0rich1page" / "page.txt").read_bytes() == text
        assert text == (FIX / "page-rich.golden").read_bytes()


def test_requests(signed_in, cli, tmp_path):
    """Without --walk page's requests are as before; with it, the page metadata
    is still fetched once and the section list is added."""
    cli("page", "--id", RICH, "--out-dir", tmp_path / "o", "--no-attachments", "--no-images")
    plain = signed_in.urls()
    signed_in.log.clear()
    cli("page", "--id", RICH, "--out-dir", tmp_path / "o", "--no-attachments", "--no-images", "--walk", tmp_path / "w.tsv")
    walked = signed_in.urls()
    assert [u for u in walked if "/onenote/section" not in u] == plain
    assert len([u for u in walked if "me/onenote/sectionGroups" in u]) == 1
    assert len([u for u in walked if "me/onenote/sections?" in u]) == 1


def test_page_section_not_listed(signed_in, cli, tmp_path, monkeypatch):
    monkeypatch.setattr(on, "section_table", lambda g: [])
    walk = tmp_path / "walk.tsv"
    rc, out, err = cli("page", "--id", RICH, "--out-dir", tmp_path / "o", "--walk", walk)
    assert (rc, out) == (1, "")
    assert err == "onenote: page '%s': its section isn't in the section list, so no walk row was written.\n" % RICH
    assert not walk.exists()


def test_walk_out_root(signed_in, cli, state, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    write_config(state, out_root=str(root))
    for bad in (tmp_path / "w.tsv", root, root / ".." / "w.tsv"):
        for argv in (["page", "--id", RICH], ["section-export", "--id", "s-trips"]):
            rc, out, err = cli(*argv, "--out-dir", root / "o", "--walk", bad)
            assert rc == 1 and err == "onenote: --walk '%s' must be below %s (out_root in %s).\n" % (
                bad, os.path.realpath(str(root)), on.config_path()), err
    assert not signed_in.log
    assert not (root / "o").exists()
    rc, out, err = cli("page", "--id", RICH, "--out-dir", root / "o", "--walk", root / "state" / "w.tsv")
    assert rc == 0, err
    assert len(rows_of(root / "state" / "w.tsv")) == 1


def test_walk_refusals(signed_in, cli, tmp_path):
    (tmp_path / "dir").mkdir()
    for argv in (["page", "--id", RICH], ["section-export", "--id", "s-trips"]):
        rc, out, err = cli(*argv, "--out-dir", tmp_path / "o", "--walk", tmp_path / "dir")
        assert (rc, err) == (1, "onenote: --walk '%s' exists and isn't a regular file.\n" % (tmp_path / "dir"))
        rc, out, err = cli(*argv, "--out-dir", tmp_path / "o", "--walk=")
        assert (rc, err) == (1, "onenote: --walk needs a file.\n")
    assert not signed_in.log
    rc, out, err = cli("files", "--id", RICH, "--out-dir", tmp_path / "o", "--walk", tmp_path / "w.tsv")
    assert rc == 1 and "unrecognized arguments: --walk" in err


def test_usage_shows_walk():
    lines = [x.strip() for x in on.USAGE.splitlines()]
    assert [x for x in lines if "[--walk <file>]" in x] == [
        "page --id <pageId> --out-dir <dir> [--no-attachments] [--no-images] [--walk <file>]",
        'section-export (--section "<path>" | --id <sectionId>) --out-dir <dir> [--no-attachments] [--no-images] [--walk <file>]',
    ]
    assert "Walk rows:" in on.__doc__ and "%25" in on.__doc__ and "unreadable" in on.__doc__

