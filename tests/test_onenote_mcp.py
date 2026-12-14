"""The onenote MCP server (plugins/onenote/scripts/mcp_server.py): in-process
against the fake Graph (tests/onenote/fake_graph.py), plus end-to-end runs of
the script as a subprocess, offline. Never a real account or the network."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys

import pytest
from conftest import IS_WIN, REPO, posix

sys.path.insert(0, str(REPO / "tests" / "onenote"))
from fake_graph import FakeGraph  # noqa: E402

PLUGIN = REPO / "plugins" / "onenote"
SCRIPTS = PLUGIN / "scripts"
SERVER = SCRIPTS / "mcp_server.py"
FIX = REPO / "tests" / "onenote"
RICH = "0-rich!1-page"
NAMES = ["status", "notebooks", "sections", "pages", "recent", "search", "page", "section-export", "files"]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# The reader first, registered as "onenote", so the server's `import onenote` gets this copy and the fake's patches.
on = _load("onenote", SCRIPTS / "onenote.py")
sys.modules["onenote"] = on
srv = _load("mcp_server", SERVER)


class Out:
    def __init__(self):
        self.buffer = io.BytesIO()

    def write(self, s):
        self.buffer.write(s.encode("utf-8"))

    def flush(self):
        pass


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A state folder and a home in tmp, no ONENOTE_ACCESS_TOKEN; ~/.cache exists."""
    st = tmp_path / "config"
    home = tmp_path / "home"
    (home / ".cache").mkdir(parents=True)
    monkeypatch.setitem(sys.modules, "onenote", on)
    monkeypatch.setenv("LOCALAPPDATA", str(st))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(st))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("ONENOTE_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("ONENOTE_REFRESH_TOKEN", raising=False)
    monkeypatch.setattr(on, "sleep", lambda s: None)
    monkeypatch.chdir(tmp_path)
    return st / "onenote-graph"


@pytest.fixture
def cache(state):
    return os.path.realpath(os.path.expanduser("~/.cache"))


@pytest.fixture
def fake(state, monkeypatch):
    f = FakeGraph(on)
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


def call(name, **args):
    """A tools/call through handle: (text, isError)."""
    r = srv.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": name, "arguments": args}})
    assert r["id"] == 7 and set(r) == {"jsonrpc", "id", "result"}, r
    res = r["result"]
    assert [c["type"] for c in res["content"]] == ["text"]
    return res["content"][0]["text"], res["isError"]


def ping_answered():
    return srv.handle({"jsonrpc": "2.0", "id": "p", "method": "ping"}) == {"jsonrpc": "2.0", "id": "p", "result": {}}


def tree(d):
    out = {}
    for base, _, files in os.walk(d):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, d)] = fh.read()
    return out


# --- 1. the tool list ---------------------------------------------------------------

def test_tools_list_pinned():
    r = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = r["result"]["tools"]
    assert tools == json.loads((FIX / "mcp-tools.json").read_text(encoding="utf-8"))
    assert [t["name"] for t in tools] == NAMES
    assert not {"signin", "signout", "refresh", "export-refresh"} & {t["name"] for t in tools}
    assert all(t["annotations"]["readOnlyHint"] is True for t in tools)
    assert [t["name"] for t in tools if "_meta" in t] == ["sections", "pages", "recent", "search", "section-export"]
    for t in tools:   # a page id goes in id: Copilot first sent it as page (wiki-tools #238)
        if t["name"] in ("page", "files"):
            assert "(pass its id as id)" in t["description"]
            assert "named id, not page" in t["inputSchema"]["properties"]["id"]["description"]
    for t in tools:
        assert t["inputSchema"]["additionalProperties"] is False
        for k in ("out_dir", "walk"):
            if k in t["inputSchema"]["properties"]:
                assert "below out_root (the config's, else ~/.cache)" in t["inputSchema"]["properties"][k]["description"]


# --- 2. the same output as the CLI ------------------------------------------------------

CASES = [
    ("notebooks", {}, []),
    ("sections", {}, []),
    ("sections", {"notebook": "nb-work"}, ["--notebook", "nb-work"]),
    ("pages", {"section": "Home > Projects"}, ["--section", "Home > Projects"]),
    ("pages", {"id": "s-projects", "top": 105}, ["--id", "s-projects", "--top", "105"]),
    ("recent", {"top": 3}, ["--top", "3"]),
    ("search", {"query": "MØDE"}, ["--query", "MØDE"]),
]


@pytest.mark.parametrize("name,args,argv", CASES)
def test_same_output_as_cli(signed_in, cli, name, args, argv):
    rc, out, err = cli(name, *argv)
    assert rc == 0, err
    text, is_err = call(name, **args)
    assert not is_err and text == out
    if name == "pages" and "section" in args:
        assert len(json.loads(text)) == 130


@pytest.mark.parametrize("name,args", [
    ("page", {"id": RICH}),
    ("page", {"id": RICH, "no_attachments": True, "no_images": True}),
    ("section-export", {"section": "Home > Archive > 2025 > Trips"}),
    ("section-export", {"id": "s-trips", "no_images": True}),
    ("files", {"id": RICH}),
])
def test_same_files_as_cli(signed_in, cli, cache, name, args):
    out_dir = os.path.join(cache, "out")
    argv = [name]
    for k, v in args.items():
        argv += ["--" + k.replace("_", "-")] + ([] if v is True else [v])
    rc, out, err = cli(*argv, "--out-dir", out_dir)
    assert rc == 0, err
    written = tree(out_dir)
    shutil.rmtree(out_dir)
    text, is_err = call(name, out_dir="~/.cache/out", **args)
    assert not is_err and text == out
    assert tree(out_dir) == written and written


def test_status_same_plus_signin_command(signed_in, cli):
    for _ in range(2):
        rc, out, err = cli("status")
        text, is_err = call("status")
        assert rc == 0 and not is_err
        st = json.loads(text)
        assert list(st)[-1] == "signinCommand" and "signinCommand" not in json.loads(out)
        assert st["signinCommand"] == srv.signin_command(srv.ROOT, srv.WINDOWS)
        assert text.startswith(out[:-2] + ",") and text.endswith("}\n")
        cli("signout")


# --- 3. errors ------------------------------------------------------------------------------

@pytest.mark.parametrize("name,args,argv", [
    ("pages", {"section": "Home > Nope"}, ["--section", "Home > Nope"]),
    ("page", {"id": "../x", "out_dir": "~/.cache/o"}, ["--id", "../x", "--out-dir", "~/.cache/o"]),
])
def test_cli_refusal_is_error(signed_in, cli, name, args, argv):
    rc, out, err = cli(name, *argv)
    assert rc == 1 and err.startswith("onenote: ")
    assert call(name, **args) == (err, True)
    assert ping_answered()


def test_signed_out_is_error(fake, cli):
    rc, out, err = cli("notebooks")
    assert rc == 1 and "Not signed in" in err
    assert call("notebooks") == (err, True)
    assert ping_answered()


@pytest.mark.parametrize("exc", [RuntimeError("boom"), SystemExit(3)])
def test_exception_is_internal_error(fake, monkeypatch, exc):
    def boom(argv):
        print("half a line")
        raise exc
    monkeypatch.setattr(on, "main", boom)
    saved = sys.stdout
    assert call("notebooks") == ("onenote: internal error (%s)\n" % type(exc).__name__, True)
    assert sys.stdout is saved and ping_answered()


def test_other_exit_code_is_error(signed_in, monkeypatch):
    def interrupt(*a, **kw):
        raise KeyboardInterrupt
    monkeypatch.setattr(on, "http_request", interrupt)   # main returns 130
    assert call("notebooks") == ("onenote: interrupted\n", True)
    assert ping_answered()


# --- 4. a clean protocol stream ----------------------------------------------------------

def session(lines):
    inp = io.BytesIO(b"".join((x if isinstance(x, bytes) else json.dumps(x).encode("utf-8")) + b"\n" for x in lines))
    out = io.BytesIO()
    assert srv.serve(inp, out) == 0
    raw = out.getvalue()
    assert raw.decode("ascii") and b"\r" not in raw and raw.endswith(b"\n")
    return [json.loads(x) for x in raw.decode("ascii").splitlines()]


def test_session_stdout_is_protocol_only(signed_in, monkeypatch):
    original = on.COMMANDS["notebooks"]

    def chatty(g, args):
        print("stray print")
        original(g, args)
    monkeypatch.setitem(on.COMMANDS, "notebooks", chatty)
    req = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                           "clientInfo": {"name": "t", "version": "0"}}},
           {"jsonrpc": "2.0", "method": "notifications/initialized"},
           {"jsonrpc": "2.0", "id": 2, "method": "ping"},
           {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}]
    calls = {"pages": {"section": "Home > Projects"}, "search": {"query": "note 001"}, "page": {"id": RICH, "out_dir": "~/.cache/a"},
             "section-export": {"id": "s-trips", "out_dir": "~/.cache/b"}, "files": {"id": RICH, "out_dir": "~/.cache/c"}}
    for i, name in enumerate(NAMES):
        req.append({"jsonrpc": "2.0", "id": 10 + i, "method": "tools/call", "params": {"name": name, "arguments": calls.get(name, {})}})
    req += [{"jsonrpc": "2.0", "id": 30, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 31, "method": "server/discover"},
            b"{not json",
            b"",
            [{"jsonrpc": "2.0", "id": 32, "method": "ping"}],
            {"jsonrpc": "2.0", "id": 33, "method": "tools/call", "params": {"name": "signin", "arguments": {}}}]
    resp = session(req)
    assert [r.get("id") for r in resp] == [1, 2, 3] + list(range(10, 19)) + [30, 31, None, None, 33]
    assert all(r["jsonrpc"] == "2.0" for r in resp)
    by_id = {r["id"]: r for r in resp if r["id"] is not None}
    assert by_id[1]["result"]["protocolVersion"] == "2025-06-18"
    assert by_id[1]["result"]["serverInfo"] == {"name": "onenote", "version": "1"}
    assert by_id[1]["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert by_id[2]["result"] == {}
    assert [r["result"]["isError"] for r in resp[3:12]] == [False] * 9
    assert "stray print" in resp[4]["result"]["content"][0]["text"]   # notebooks: in its result, not on the stream
    assert by_id[30]["error"]["code"] == -32601 and by_id[31]["error"]["code"] == -32601
    assert [r["error"]["code"] for r in resp[14:16]] == [-32700, -32600]
    assert by_id[33]["error"]["code"] == -32602


def test_session_survives_deep_nesting_and_bad_params(fake):
    resp = session([b"[" * 200000,
                    {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": []},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "notebooks", "arguments": ""}}])
    assert resp[0] == {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
    assert resp[1] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert resp[2]["error"]["code"] == -32602
    assert resp[3]["result"]["isError"] and "arguments must be an object" in resp[3]["result"]["content"][0]["text"]
    assert not fake.log


def test_broken_pipe_ends_serving():
    class Gone(io.BytesIO):
        def write(self, b):
            raise BrokenPipeError(32, "Broken pipe")
    assert srv.serve(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'), Gone()) == 0


def test_import_has_no_side_effects():
    out, path = sys.stdout, list(sys.path)
    _load("mcp_server_again", SERVER)
    assert sys.stdout is out and sys.path == path


# --- 5. schema refusals --------------------------------------------------------------------

@pytest.mark.parametrize("name,args,msg", [
    ("page", {"id": RICH, "out_dir": "~/.cache/o", "bogus": 1}, "unknown argument 'bogus'"),
    ("page", {"page": RICH, "out_dir": "~/.cache/o"},
     "unknown argument 'page' for page; its inputs are id, out_dir, walk, no_attachments, no_images."),
    ("recent", {"top": "5"}, "top must be of type integer"),
    ("recent", {"top": True}, "top must be of type integer"),
    ("recent", {"top": 0}, "top must be at least 1"),
    ("recent", {"top": 5.5}, "top must be of type integer"),
    ("page", {"id": RICH, "out_dir": ""}, "out_dir is required."),
    ("page", {"id": RICH, "out_dir": "~/.cache/o", "walk": ""}, "walk is required."),
    ("page", {"id": RICH, "no_images": "yes", "out_dir": "~/.cache/o"}, "no_images must be of type boolean"),
    ("page", {"id": RICH}, "out_dir is required"),
    ("search", {}, "query is required"),
])
def test_schema_refusals(signed_in, name, args, msg):
    text, is_err = call(name, **args)
    assert is_err and text.startswith("onenote: ") and msg in text, text
    assert not signed_in.log


def test_integer_valued_float_is_an_integer(signed_in, cli, monkeypatch):
    seen = []
    real = on.main
    monkeypatch.setattr(on, "main", lambda argv: seen.append(argv) or real(argv))
    text, is_err = call("recent", top=5.0)
    assert seen == [["recent", "--top=5"]] and not is_err and len(json.loads(text)) == 5


def test_non_json_status_is_error(fake, monkeypatch):
    monkeypatch.setitem(on.COMMANDS, "status", lambda g, args: on.say("not json"))
    text, is_err = call("status")
    assert is_err and text.startswith("onenote: internal error (")


def test_os_tools_get_no_stdin(state, monkeypatch):
    # In server mode stdin is the protocol stream: icacls and whoami must never read it.
    seen = []

    class Done:
        returncode, stdout = 0, b'"host\\sam","S-1-5-21-1-2-3-1001"'

    def fake_run(argv, **kw):
        seen.append((os.path.basename(argv[0]), kw.get("stdin")))
        return Done()
    monkeypatch.setattr(on, "WINDOWS", True)
    monkeypatch.setattr(on.subprocess, "run", fake_run)
    on.protect_state_dir()
    assert seen == [("whoami.exe", on.subprocess.DEVNULL), ("icacls.exe", on.subprocess.DEVNULL)]


def test_arguments_not_an_object(signed_in):
    r = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "notebooks", "arguments": [1]}})
    assert r["result"]["isError"] and "must be an object" in r["result"]["content"][0]["text"]


# --- 6. out_root confinement -----------------------------------------------------------------

def test_default_root_is_home_cache(signed_in, cache):
    text, is_err = call("page", id=RICH, out_dir="~/.cache/notes x/o", no_attachments=True, no_images=True)
    assert not is_err, text
    assert json.loads(text)["dir"].startswith(os.path.join(cache, "notes x", "o") + os.sep)


@pytest.mark.parametrize("bad", ["~/.cache", "~/.cache/", "~/.cache/../x", "~/elsewhere", "{tmp}/other", "relative/x"])
def test_out_dir_outside_root_refused(signed_in, tmp_path, cache, bad):
    bad = bad.replace("{tmp}", str(tmp_path))
    text, is_err = call("page", id=RICH, out_dir=bad)
    assert is_err and text == "onenote: out_dir '%s' must be below %s (out_root; in server mode the default is ~/.cache).\n" % (bad, cache)
    assert not signed_in.log


@pytest.mark.skipif(IS_WIN, reason="symlinks need privileges on Windows")
def test_symlink_out_refused(signed_in, tmp_path, cache):
    os.symlink(str(tmp_path), os.path.join(cache, "link"))
    text, is_err = call("files", id=RICH, out_dir="~/.cache/link/x")
    assert is_err and "must be below" in text
    assert not signed_in.log


def test_walk_outside_refused(signed_in, tmp_path):
    text, is_err = call("section-export", id="s-trips", out_dir="~/.cache/o", walk=str(tmp_path / "walk.tsv"))
    assert is_err and text.startswith("onenote: walk '") and "must be below" in text
    assert not signed_in.log


@pytest.mark.parametrize("field", ["out_dir", "walk"])
def test_nul_refused(signed_in, field):
    args = {"id": RICH, "out_dir": "~/.cache/o"}
    args[field] = "~/.cache/a\0b"
    assert call("page", **args) == ("onenote: %s holds a NUL character.\n" % field, True)
    assert not signed_in.log


def test_state_folder_refused(signed_in, state, tmp_path):
    write_config(state, out_root=str(tmp_path))
    for field in ("out_dir", "walk"):
        args = {"id": RICH, "out_dir": str(tmp_path / "o")}
        args[field] = str(state / "x")
        text, is_err = call("page", **args)
        assert is_err and "inside the reader's state folder" in text and text.startswith("onenote: %s '" % field), text
    assert not signed_in.log


def test_walk_folder_refused(signed_in, cache):
    os.mkdir(os.path.join(cache, "wdir"))
    text, is_err = call("page", id=RICH, out_dir="~/.cache/o", walk="~/.cache/wdir")
    assert (text, is_err) == ("onenote: walk '~/.cache/wdir' exists and isn't a regular file.\n", True)
    assert not signed_in.log


def test_main_gets_full_paths(signed_in, cache, monkeypatch):
    seen = []
    real = on.main
    monkeypatch.setattr(on, "main", lambda argv: seen.append(argv) or real(argv))
    text, is_err = call("page", id=RICH, out_dir="~/.cache/./o", walk="~/.cache/w.tsv", no_images=True)
    assert seen == [["page", "--id=" + RICH, "--out-dir=" + os.path.join(cache, "o"), "--walk=" + os.path.join(cache, "w.tsv"),
                     "--no-images"]]
    assert not is_err, text
    with open(os.path.join(cache, "w.tsv"), "rb") as f:
        assert f.read().decode("utf-8").startswith(RICH + "\tHome > Archive > 2025 > Trips/" + RICH + "\tsha256:")


def test_walk_through_mcp(signed_in, cli, cache):
    """A walk under the root gets the CLI's rows, and the result is the CLI's stdout."""
    text, is_err = call("section-export", id="s-trips", out_dir="~/.cache/o", walk="~/.cache/w/walk.tsv")
    rc, out, err = cli("section-export", "--id", "s-trips", "--out-dir", os.path.join(cache, "o"),
                       "--walk", os.path.join(cache, "w", "cli.tsv"))
    assert (text, is_err) == (out, False) and rc == 0, err
    with open(os.path.join(cache, "w", "walk.tsv"), "rb") as a, open(os.path.join(cache, "w", "cli.tsv"), "rb") as b:
        rows = a.read()
        assert rows == b.read()
    assert rows.decode("utf-8") == "%s\tHome > Archive > 2025 > Trips/%s\t%s\n" % (
        RICH, RICH, on.walk_hash((FIX / "page-rich.golden").read_bytes().decode("utf-8")))


def test_config_out_root_replaces_default(signed_in, state, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    write_config(state, out_root=str(root))
    text, is_err = call("files", id=RICH, out_dir="~/.cache/o")
    assert is_err and "must be below %s " % os.path.realpath(str(root)) in text
    text, is_err = call("files", id=RICH, out_dir=str(root / "o"))
    assert not is_err, text


def test_config_error_is_error(fake, state):
    write_config(state, out_root="relative/dir")
    text, is_err = call("page", id=RICH, out_dir="~/.cache/o")
    assert is_err and "out_root must be an absolute path" in text and text.startswith("onenote: ")


@pytest.mark.skipif(not IS_WIN, reason="Git Bash paths")
def test_git_bash_out_dir(signed_in, cache):
    p = posix(os.path.join(cache, "gb"))
    text, is_err = call("page", id=RICH, out_dir="/" + p[0].lower() + p[2:], no_attachments=True, no_images=True)
    assert not is_err and os.path.isdir(os.path.join(cache, "gb")), text


# --- 7. awkward values -----------------------------------------------------------------------

def test_awkward_values_pass_unchanged(signed_in, cli, monkeypatch):
    signed_in.data["sections"].append({"id": "s-odd", "displayName": "Trips (A) & B's", "parentNotebook": "nb-home",
                                       "parentSectionGroup": None, "lastModifiedDateTime": "2026-04-01T08:00:00Z"})
    signed_in.data["pages"].append({"id": "0-odd!1-p", "title": "Odd", "section": "s-odd", "createdDateTime": "2026-01-01T00:00:00Z",
                                    "lastModifiedDateTime": "2026-01-01T00:00:00Z", "content": "<p>x</p>"})
    for name, args, argv in [("pages", {"section": "Home > Trips (A) & B's"}, ["--section", "Home > Trips (A) & B's"]),
                             ("page", {"id": RICH, "out_dir": "~/.cache/o", "no_images": True},
                              ["--id", RICH, "--out-dir", os.path.expanduser("~/.cache/o"), "--no-images"])]:
        rc, out, err = cli(name, *argv)
        cli_urls = signed_in.urls()
        signed_in.log.clear()
        text, is_err = call(name, **args)
        assert rc == 0 and not is_err and text == out, err
        assert signed_in.urls() == cli_urls
        signed_in.log.clear()
    assert [p["id"] for p in json.loads(call("pages", section="Home > Trips (A) & B's")[0])] == ["0-odd!1-p"]
    assert any("/pages/0-rich!1-page/content" in u for u in cli_urls)
    seen = []
    real = on.main
    monkeypatch.setattr(on, "main", lambda argv: seen.append(argv) or real(argv))
    signed_in.log.clear()
    text, is_err = call("page", id="-x", out_dir="~/.cache/o")
    assert seen[0][1] == "--id=-x"   # a value, never read as an option: the reader asks Graph for page -x
    assert is_err and "HTTP 404" in text and signed_in.urls()[0].startswith("https://graph.microsoft.com/v1.0/me/onenote/pages/-x?")


# --- 8. signinCommand -----------------------------------------------------------------------

def test_signin_command_forms():
    assert srv.signin_command("C:/Users/Sam Doe/p", True) == "py -3 -I -S -X utf8 'C:/Users/Sam Doe/p/scripts/onenote.py' signin --device"
    assert srv.signin_command("/home/sam/p x", False) == "bash '/home/sam/p x/scripts/onenote.sh' signin --device"
    for root in ("/home/o'k/p", 'C:/a"b', "C:/a\u2019b", "C:/a\nb"):
        assert srv.signin_command(root, False) is None and srv.signin_command(root, True) is None
    for root in ("/c/Users/p", "//server/share/p", "p"):
        assert srv.signin_command(root, True) is None
    assert srv.ROOT == os.path.dirname(os.path.dirname(os.path.abspath(srv.__file__))).replace("\\", "/")


def test_signin_command_work_forms():
    assert (srv.signin_command("C:/Users/Sam Doe/p", True, work=True)
            == "py -3 -I -S -X utf8 'C:/Users/Sam Doe/p/scripts/onenote.py' signin --browser")
    assert srv.signin_command("/home/sam/p x", False, work=True) == "bash '/home/sam/p x/scripts/onenote.sh' signin --browser"
    assert srv.signin_command("/home/o'k/p", False, work=True) is None


@pytest.mark.parametrize("windows", [True, False])
def test_status_signin_command_follows_config(fake, state, monkeypatch, windows):
    root = "C:/Users/Sam Doe/p" if windows else "/home/sam/p x"
    monkeypatch.setattr(srv, "ROOT", root)
    monkeypatch.setattr(srv, "WINDOWS", windows)
    personal = json.loads(call("status")[0])["signinCommand"]
    assert personal == srv.signin_command(root, windows) and personal.endswith(" signin --device")
    write_config(state, tenant="contoso.example.com", client_id="00000000-0000-4000-8000-000000000001")
    text, is_err = call("status")
    assert not is_err, text
    work = json.loads(text)["signinCommand"]
    assert work == srv.signin_command(root, windows, work=True) and work.endswith(" signin --browser")
    assert work.startswith("py -3 " if windows else "bash ")
    write_config(state, tenant="contoso.example.com")   # read per call: a broken config is the call's error
    text, is_err = call("status")
    assert is_err and text.startswith("onenote: ") and "tenant and client_id together" in text


def test_status_signin_command_only_in_server_mode(fake, cli):
    rc, out, err = cli("status")
    assert rc == 0 and "signinCommand" not in out
    st = json.loads(call("status")[0])
    assert st["signedIn"] is False and st["signinCommand"] == srv.signin_command(srv.ROOT, srv.WINDOWS)
    assert "signinCommand" in srv.INSTRUCTIONS and "out_root" in srv.INSTRUCTIONS and "~/.cache" in srv.INSTRUCTIONS


# --- 9. ONENOTE_REFRESH_TOKEN (refresh mode: tests/test_onenote_refresh.py) ----------------------

def test_refresh_token_variable_refused_value(fake, cli, monkeypatch, state):
    monkeypatch.setenv("ONENOTE_REFRESH_TOKEN", "fake-refresh-from-env")   # not a token the fake issued
    rc, out, err = cli("status")
    assert rc == 0 and json.loads(out)["signedIn"] is True and json.loads(out)["working"] is False
    st = json.loads(call("status")[0])
    assert st["signedIn"] is True and st["working"] is False
    text, is_err = call("notebooks")
    assert is_err is True and "token refresh failed" in text
    assert "fake-refresh-from-env" not in out + text + json.dumps(st)
    assert set(fake.urls()) == {"https://login.microsoftonline.com/consumers/oauth2/v2.0/token"}
    assert not state.exists()


# --- 10. protocol versions --------------------------------------------------------------------

@pytest.mark.parametrize("asked,got", [("2025-11-25", "2025-11-25"), ("2025-03-26", "2025-03-26"), ("2024-11-05", "2024-11-05"),
                                       ("2026-07-28", "2025-11-25"), (None, "2025-11-25")])
def test_versions(asked, got):
    r = srv.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": asked}})
    assert r["result"]["protocolVersion"] == got and r["result"]["instructions"] == srv.INSTRUCTIONS


# --- 11. the config file -------------------------------------------------------------------------

def test_mcp_config():
    cfg = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))
    assert list(cfg) == ["mcpServers"] and list(cfg["mcpServers"]) == ["onenote"]
    s = cfg["mcpServers"]["onenote"]
    assert s["command"] == "uv"
    assert s["args"] == ["run", "--no-config", "--script", "${CLAUDE_PLUGIN_ROOT}/scripts/mcp_server.py"]
    assert s["tools"] == ["*"] and "cwd" not in s
    assert "mcpServers" not in json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))


# --- 12. end to end, as a subprocess --------------------------------------------------------------

E2E_DROP = ("ONENOTE_ACCESS_TOKEN", "ONENOTE_REFRESH_TOKEN", "PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_PLUGIN_ROOT")


def e2e_env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in E2E_DROP}
    st, home = str(tmp_path / "st"), str(tmp_path / "home")
    env.update(LOCALAPPDATA=st, XDG_CONFIG_HOME=st, HOME=home, USERPROFILE=home)
    env.update(extra)
    return env


def e2e_input(tmp_path):
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "status", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "page", "arguments": {"id": "0-abc!1-x", "out_dir": str(tmp_path / "Møde" / "out")}}}]
    return b"".join(json.dumps(m, ensure_ascii=False).encode("utf-8") + b"\n" for m in msgs)


def check_e2e(r):
    assert r.returncode == 0, r.stderr
    raw = r.stdout
    assert raw.decode("ascii") and b"\r" not in raw and raw.endswith(b"\n")
    resp = [json.loads(x) for x in raw.decode("ascii").splitlines()]
    assert [x["id"] for x in resp] == [1, 2, 3, 4]
    assert [t["name"] for t in resp[1]["result"]["tools"]] == NAMES
    st = json.loads(resp[2]["result"]["content"][0]["text"])
    assert st["signedIn"] is False and "error" not in st and "signinCommand" in st
    page = resp[3]["result"]
    assert page["isError"] and "Møde" in page["content"][0]["text"] and "must be below" in page["content"][0]["text"]


def test_e2e_isolated_and_as_uv_starts_it(tmp_path):
    (tmp_path / "home" / ".cache").mkdir(parents=True)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    a = subprocess.run([sys.executable, "-I", "-S", "-X", "utf8", str(SERVER)], input=e2e_input(tmp_path), cwd=str(cwd),
                       env=e2e_env(tmp_path), capture_output=True, timeout=60)
    check_e2e(a)
    assert not (tmp_path / "Møde").exists()
    b = subprocess.run([sys.executable, str(SERVER)], input=e2e_input(tmp_path), cwd=str(cwd),
                       env=e2e_env(tmp_path, PYTHONUTF8="0", PYTHONIOENCODING="cp1252"), capture_output=True, timeout=60)
    check_e2e(b)
    assert b.stdout == a.stdout


WRAPPER = """import sys
sys.path.insert(0, sys.argv[1])
import mcp_server
handle = mcp_server.handle


def chatty(msg):
    print("stray print between calls")
    return handle(msg)


mcp_server.handle = chatty
sys.exit(mcp_server.main())
"""


def test_e2e_stray_print_stays_off_protocol(tmp_path):
    (tmp_path / "home" / ".cache").mkdir(parents=True)
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    r = subprocess.run([sys.executable, "-B", str(wrapper), str(SCRIPTS)], input=e2e_input(tmp_path), cwd=str(tmp_path),
                       env=e2e_env(tmp_path), capture_output=True, timeout=60)
    check_e2e(r)
    assert b"stray print between calls" not in r.stdout and r.stderr.count(b"stray print between calls") == 5


def test_no_bytecode_written(tmp_path):
    # Not even without -I or -B, as uv starts it: an installed plugin's folder stays as installed.
    scripts = tmp_path / "plugin x" / "scripts"
    scripts.mkdir(parents=True)
    for f in ("mcp_server.py", "onenote.py"):
        shutil.copyfile(str(SCRIPTS / f), str(scripts / f))
    (tmp_path / "home" / ".cache").mkdir(parents=True)
    r = subprocess.run([sys.executable, str(scripts / "mcp_server.py")], input=e2e_input(tmp_path), cwd=str(tmp_path),
                       env=e2e_env(tmp_path, PYTHONDONTWRITEBYTECODE=""), capture_output=True, timeout=60)
    check_e2e(r)
    assert sorted(os.listdir(str(scripts))) == ["mcp_server.py", "onenote.py"]


@pytest.mark.skipif(not shutil.which("uv"), reason="uv not on PATH (a developer prerequisite, not in CI)")
def test_e2e_through_uv(tmp_path):
    def uv_dir(*a):
        return subprocess.run(["uv"] + list(a), capture_output=True, check=True).stdout.decode("utf-8").strip()
    env = e2e_env(tmp_path, UV_OFFLINE="1", UV_CACHE_DIR=uv_dir("cache", "dir"), UV_PYTHON_INSTALL_DIR=uv_dir("python", "dir"))
    s = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["onenote"]
    argv = [s["command"]] + [x.replace("${CLAUDE_PLUGIN_ROOT}", posix(PLUGIN)) for x in s["args"]]
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "status", "arguments": {}}}]
    r = subprocess.run(argv, input=b"".join(json.dumps(m).encode() + b"\n" for m in msgs), cwd=str(tmp_path),
                       env=env, capture_output=True, timeout=300)
    assert r.returncode == 0, r.stderr
    resp = [json.loads(x) for x in r.stdout.decode("ascii").splitlines()]
    assert [x["id"] for x in resp] == [1, 2]
    assert json.loads(resp[1]["result"]["content"][0]["text"])["signedIn"] is False
