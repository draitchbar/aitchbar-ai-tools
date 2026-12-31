"""What `onenote` and `proton` copy from each other stays in step (docs/adr.md, 2).

The files are only read, never imported: the two launchers are compared as
text, the two MCP servers as syntax trees. A difference that is meant is
listed here, with its reason. Not compared: module constants, and what differs
inside a listed function."""

import ast
import difflib

from conftest import REPO

FIX = "Change the other copy too, or list the difference here with its reason (docs/adr.md, 2)."

# Each launcher's own names, and what both are read as. Nothing else is replaced.
LAUNCHERS = {
    "plugins/onenote/scripts/onenote.sh": [
        ("onenote.sh", "<launcher>"), ("onenote.py", "<reader>"), ("printf 'onenote: ", "printf '<plugin>: ")],
    "plugins/proton/scripts/drive.sh": [
        ("drive.sh", "<launcher>"), ("drive.py", "<reader>"), ("printf 'proton: ", "printf '<plugin>: ")],
}

SERVERS = ("plugins/onenote/scripts/mcp_server.py", "plugins/proton/scripts/mcp_server.py")

# Top-level functions and classes of both servers: the same, docstrings aside.
SAME = ("Bad", "_error", "_p", "_tool", "answer", "cancel")

# In both servers and different: by design, or an accident named as one.
DIFFERS = {
    "Job": "onenote sets a call's stop event only if unset, as a signal inside an earlier set() can leave its lock "
           "held; proton lacks that signal handling (issue #63)",
    "serve": "onenote ignores further signals while it stops and waits for the worker so that no signal cuts it "
             "short (a new refresh token gets saved), and lets Ctrl-C end it once the client is gone; proton does "
             "neither yet (issue #63)",
    "handle": "each server names itself in serverInfo",
    "main": "onenote handles SIGTERM with terminate(), proton doesn't yet (issue #63); proton exports the MSYS variables drive.sh does, for the CLI",
    "reporter": "onenote reports pages done of a known total; proton reports folders walked and waiting, no total",
    "reader": "each imports its own reader",
    "_result": "proton builds its text items with _text(), as a result can hold a second one",
    "call_tool": "onenote captures sys.stdout and sys.stderr, confines output paths and adds signinCommand to status; "
                 "proton swaps drive's OUT and ERR and returns stderr as well, on failure with stdout",
    "argv_for": "onenote checks integers and booleans and passes --name=value; proton checks arrays and NUL "
                "characters and passes positionals and --name value pairs. An accident: for a tool without inputs, proton's error says "
                "\"none\", onenote's nothing",
}


def read(path):
    return (REPO / path).read_text(encoding="utf-8")


def code_lines(path):
    """A launcher's shebang and code lines, its own names replaced."""
    lines = read(path).split("\n")
    text = "\n".join(lines[:1] + [s for s in lines[1:] if s.strip() and not s.lstrip().startswith("#")])
    for name, common in LAUNCHERS[path]:
        text = text.replace(name, common)
    return text.split("\n")


def definitions(path):
    """name -> ast.dump of each top-level function and class, docstrings removed."""
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    found = {}
    for top in ast.parse(read(path)).body:
        if not isinstance(top, kinds):
            continue
        for node in ast.walk(top):
            if isinstance(node, kinds) and ast.get_docstring(node, clean=False) is not None:
                del node.body[0]
        found[top.name] = ast.dump(top)
    return found


def test_launcher_copies_have_the_same_code():
    one, two = LAUNCHERS
    diff = "\n".join(difflib.unified_diff(code_lines(one), code_lines(two), one, two, lineterm="", n=1))
    assert not diff, "%s and %s differ, names and comments aside. %s\n%s" % (one, two, FIX, diff)


def test_server_copies_are_all_compared():
    found = sorted(p.relative_to(REPO).as_posix() for p in REPO.glob("plugins/*/scripts/mcp_server.py"))
    assert found == sorted(SERVERS), "the MCP servers are now %s: compare each with its copies here." % found


def test_server_copies_list_every_shared_definition():
    one, two = (definitions(p) for p in SERVERS)
    shared, listed = set(one) & set(two), set(SAME) | set(DIFFERS)
    both = "%s and %s" % SERVERS
    assert not set(SAME) & set(DIFFERS), "on both SAME and DIFFERS: %s" % sorted(set(SAME) & set(DIFFERS))
    assert not shared - listed, (
        "%s both define %s: add it to SAME, or to DIFFERS with its reason (docs/adr.md, 2)." % (
            both, sorted(shared - listed)))
    assert not listed - shared, (
        "%s no longer both define %s: restore the copy, or take it off SAME or DIFFERS." % (both, sorted(listed - shared)))


def test_server_copies_differ_only_where_listed():
    one, two = (definitions(p) for p in SERVERS)
    changed = [n for n in SAME if one.get(n) != two.get(n)]
    assert not changed, "%s differs between %s and %s. %s" % (", ".join(changed), *SERVERS, FIX)
    stale = [n for n in DIFFERS if n in one and one.get(n) == two.get(n)]
    assert not stale, "%s is now the same in %s and %s: move it from DIFFERS to SAME." % (", ".join(stale), *SERVERS)
