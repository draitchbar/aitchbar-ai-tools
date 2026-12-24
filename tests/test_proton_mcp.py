"""The proton MCP server (plugins/proton/scripts/mcp_server.py): in process,
with drive.py's main called as the server calls it, against the fake CLI
(tests/proton/fake-proton-drive, first on PATH; never the real CLI or an
account), compared with drive.sh run as a caller runs it; plus end-to-end
runs of the script as a subprocess."""

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import BASH, IS_WIN, REPO, TESTS, A, W, _env, posix

PLUGIN = REPO / "plugins" / "proton"
SCRIPTS = PLUGIN / "scripts"
SERVER = SCRIPTS / "mcp_server.py"
GOLDEN = TESTS / "proton" / "mcp-tools.json"
NAMES = ["status", "list", "info", "size", "download", "changed"]
STATUS = "proton: ok: Proton Drive CLI cli-drive@0.9.0+fake; syntax as recorded; signed in\n"
ODD = "/my-files/a (b)/c's & d \"q\" Møde/x\\/y.pdf"   # spaces, ( ) ' & ", non-ASCII, a \/ name


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


srv = _load("proton_mcp_server", SERVER)


@pytest.fixture(autouse=True)
def drive(proton, monkeypatch):
    """drive.py (conftest's copy), registered as "drive" for the server's import."""
    d = proton.module()
    monkeypatch.setitem(sys.modules, "drive", d)
    return d


def server_env(proton, **extra):
    """The environment a client gives the server: home, PATH with the fake
    first, nothing from Git Bash. On Windows drive.py runs the extensionless
    fake with the bash.exe on PATH: MSYS's own (usr/bin), as conftest does."""
    env = _env(proton.env(**extra))
    if IS_WIN:
        u = Path(BASH).parent.parent / "usr" / "bin"
        env["PATH"] = str(u if (u / "bash.exe").is_file() else Path(BASH).parent) + os.pathsep + env["PATH"]
    return env


@contextlib.contextmanager
def environ(proton, **extra):
    saved_env, saved_cwd = dict(os.environ), os.getcwd()
    os.environ.clear()
    os.environ.update(server_env(proton, **extra))
    os.chdir(str(proton.tmp))
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        os.chdir(saved_cwd)


def call(proton, name, args, **env):
    """A tools/call through handle: (the content's texts, isError)."""
    with environ(proton, **env):
        r = srv.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": name, "arguments": args}})
    assert r["id"] == 7 and set(r) == {"jsonrpc", "id", "result"}, r
    res = r["result"]
    assert set(res) == {"content", "isError"} and all(c["type"] == "text" for c in res["content"])
    return [c["text"] for c in res["content"]], res["isError"]


def ping_answered():
    return srv.handle({"jsonrpc": "2.0", "id": "p", "method": "ping"}) == {"jsonrpc": "2.0", "id": "p", "result": {}}


def argv_records(path):
    """The fake's FAKE_PD_ARGV file: one list of arguments per call."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        parts = f.read().split(b"\0")
    assert parts[-1] == b""
    calls, cur = [], []
    for p in parts[:-1]:
        if p == b"--END--":
            calls.append(cur)
            cur = []
        else:
            cur.append(p.decode("utf-8"))
    assert cur == []
    return calls


# --- 1. the tool list ---------------------------------------------------------------

def test_tools_list_pinned(drive):
    tools = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    with open(str(GOLDEN), "rb") as f:
        want = f.read()
    assert (json.dumps(tools, indent=2, ensure_ascii=False) + "\n").encode("utf-8") == want
    assert tools == json.loads(want.decode("utf-8"))
    assert [t["name"] for t in tools] == NAMES == list(drive.OPS)
    assert [t["name"] for t in tools if "_meta" in t] == ["list", "changed"]
    for t in tools:
        assert t["annotations"] == {"readOnlyHint": True, "openWorldHint": True}
        assert t["inputSchema"]["additionalProperties"] is False
        root = t["inputSchema"]["properties"].get("root")
        assert (root is not None) == (t["name"] not in ("status", "download"))
        if root:
            assert root["items"] == {"type": "string"} and root["minItems"] == 1 and "root" in t["inputSchema"]["required"]


def test_versions_and_instructions():
    r = srv.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2026-07-28"}})["result"]
    assert r["protocolVersion"] == "2025-11-25" and r["serverInfo"] == {"name": "proton", "version": "1"}
    assert r["instructions"] == srv.INSTRUCTIONS and "proton-drive auth login" in r["instructions"]


def test_mcp_config():
    cfg = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))
    assert list(cfg) == ["mcpServers"] and list(cfg["mcpServers"]) == ["proton"]
    s = cfg["mcpServers"]["proton"]
    assert s == {"type": "stdio", "command": "uv", "tools": ["*"], "deferTools": "never",
                 "args": ["run", "--no-config", "--script", "${CLAUDE_PLUGIN_ROOT}/scripts/mcp_server.py"]}


# --- 2. the same output as drive.sh (interface.golden's cases) ---------------------------

DL_TO = "~/.cache/proton-mcp/drive"
TMP = re.compile(r"/\.proton-[a-z0-9_]+(?=\n)")
PARITY = [
    ("status", {}, ["status"], {}),
    ("list", {"path": A, "root": [A]}, ["list", A, "--root", A], {}),
    ("info", {"path": A + "/old.pdf", "root": [A]}, ["info", A + "/old.pdf", "--root", A], {}),
    ("size", {"path": A, "root": ["/"]}, ["size", A, "--root", "/"], {}),
    ("changed", {"since": "2026-10-20", "root": [A, "/my-files/Projects/manual.pdf"]},
     ["changed", "2026-10-20", "--root", A, "--root", "/my-files/Projects/manual.pdf"], {"FAKE_PD_TREE": "1"}),
    ("download", {"path": A + "/2026/sub\\/slash/deep.pdf", "to": DL_TO, "base": A},
     ["download", A + "/2026/sub\\/slash/deep.pdf", "--to", DL_TO, "--base", A], {}),
    ("list", {"path": "/my-files/Projects", "root": [A]}, ["list", "/my-files/Projects", "--root", A], {}),
    ("download", {"path": A + "/a.pdf", "to": "/tmp"}, ["download", A + "/a.pdf", "--to", "/tmp"], {}),
]


@pytest.mark.parametrize("name,args,argv,env", PARITY, ids=["%s-%d" % (c[0], i) for i, c in enumerate(PARITY)])
def test_same_output_as_drive_sh(proton, name, args, argv, env):
    r = proton.drive(*argv, sh=True, merged=False, **env)
    out, err = r.out.decode("utf-8"), r.err.decode("utf-8")
    texts, is_err = call(proton, name, args, **env)
    # A download's CLI call names an empty folder with a random name (issue 43).
    out, texts = TMP.sub("/.proton-*", out), [TMP.sub("/.proton-*", t) for t in texts]
    if r.rc == 0:
        assert not is_err and texts == [out] + ([err] if err else [])
    else:
        assert is_err and texts == [err or out] and err.startswith("proton: ")


def test_stderr_notes_second_item(proton):
    texts, is_err = call(proton, "changed", {"since": "never", "root": [A]}, FAKE_PD_TREE="1")
    assert not is_err and len(texts) == 2
    assert texts[1] == ("proton: skipped a node whose name cannot be decrypted, in /my-files/Archive/2026\n"
                        "proton: walked 3 folders\n")
    assert "proton:" not in texts[0] and texts[0].endswith("deep.pdf\n")
    texts, is_err = call(proton, "list", {"path": A, "root": [A]})
    assert texts == ["FAKE filesystem list --json %s\n" % A] and not is_err


# --- 3. refusals ------------------------------------------------------------------------

@pytest.mark.parametrize("name,args,msg", [
    ("list", {"path": A, "root": [A], "bogus": 1}, "proton: unknown argument 'bogus' for list; its inputs are path, root.\n"),
    ("status", {"root": [A]}, "proton: unknown argument 'root' for status; its inputs are none.\n"),
    ("download", {"path": A + "/a.pdf", "root": [A]}, "proton: unknown argument 'root' for download; its inputs are path, to, base.\n"),
    ("list", {"path": 5, "root": [A]}, "proton: path must be of type string.\n"),
    ("list", {"path": A, "root": A}, "proton: root must be an array of strings.\n"),
    ("list", {"path": A, "root": [A, 1]}, "proton: root must be an array of strings.\n"),
    ("list", {"path": A, "root": []}, "proton: root must not be empty.\n"),
    ("download", {"path": A + "/a.pdf", "to": None}, "proton: to must be of type string.\n"),
    ("list", {"root": [A]}, "proton: path is required.\n"),
    ("list", {"path": A}, "proton: root is required.\n"),
    ("changed", {"root": [A]}, "proton: since is required.\n"),
    ("download", {}, "proton: path is required.\n"),
    ("info", {"path": A + "/x\0y", "root": [A]}, "proton: path holds a NUL character.\n"),
    ("list", {"path": A, "root": [A, "/x\0"]}, "proton: root holds a NUL character.\n"),
])
def test_schema_refusals(proton, tmp_path, drive, monkeypatch, name, args, msg):
    ran = []
    monkeypatch.setattr(drive, "main", lambda argv: ran.append(argv))
    log = str(tmp_path / "argv")
    assert call(proton, name, args, FAKE_PD_ARGV=log) == ([msg], True)
    assert ran == [] and argv_records(log) == []


@pytest.mark.parametrize("name,args,msg", [
    ("list", {"path": "/my-files/Projects", "root": [A]}, "proton: '/my-files/Projects' is outside the given roots.\n"),
    ("info", {"path": A + "/../Projects", "root": [A]}, "proton: '.' and '..' are not allowed in remote paths"),
    ("list", {"path": A, "root": [A + "/.."]}, "proton: '.' and '..' are not allowed in remote paths"),
    ("list", {"path": A, "root": [""]}, "proton: list needs --root"),
    ("download", {"path": A + "/a.pdf", "to": "~/.cache/../x"}, "proton: '.' and '..' are not allowed in --to"),
    ("download", {"path": A + "/a.pdf", "to": "~/outside"}, "proton: --to must be below "),
    ("download", {"path": A + "/a.pdf", "base": "/my-files/Projects"}, "proton: '/my-files/Archive/a.pdf' is outside --base"),
    ("changed", {"since": "yesterday", "root": [A]}, "proton: changed takes a date YYYY-MM-DD or never"),
])
def test_reader_refusals(proton, tmp_path, name, args, msg):
    log = str(tmp_path / "argv")
    texts, is_err = call(proton, name, args, FAKE_PD_ARGV=log)
    assert is_err and len(texts) == 1 and texts[0].startswith(msg) and texts[0].endswith("\n"), texts
    assert argv_records(log) == []   # refused before the CLI runs
    assert ping_answered()


@pytest.mark.parametrize("name", ["upload", "auth", "login", "delete", "", None, 3])
def test_unknown_tool_is_protocol_error(name):
    r = srv.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": name, "arguments": {}}})
    assert r["error"]["code"] == -32602 and "result" not in r


def test_arguments_not_an_object(proton):
    assert call(proton, "status", [1]) == (["proton: arguments must be an object.\n"], True)
    assert call(proton, "status", None)[0] == [STATUS]   # absent arguments: none


# --- 4. strings arrive intact ---------------------------------------------------------------

def test_strings_reach_main_intact(proton, drive, monkeypatch):
    seen = []
    real = drive.main
    monkeypatch.setattr(drive, "main", lambda argv: seen.append(argv) or real(argv))
    root = "/my-files/a (b)"
    texts, is_err = call(proton, "list", {"path": ODD, "root": [root, "/x y"]})
    assert not is_err and texts == ["FAKE filesystem list --json %s\n" % ODD]
    texts, is_err = call(proton, "download", {"path": ODD, "to": "~/.cache/Møde & co", "base": root}, FAKE_PD_WRITE="y.pdf")
    assert IS_WIN or not is_err, texts   # Windows can't create a folder named with " (the argv is what counts here)
    assert seen == [["list", ODD, "--root", root, "--root", "/x y"],
                    ["download", ODD, "--to", "~/.cache/Møde & co", "--base", root]]


@pytest.mark.skipif(IS_WIN, reason="on Windows the extensionless fake runs under bash.exe, whose own command-line "
                                   "parsing is the fake's, not the reader's (the real CLI is an .exe)")
def test_strings_reach_cli_intact(proton, tmp_path):
    log = str(tmp_path / "argv")
    root = "/my-files/a (b)"
    for name, args in (("list", {"path": ODD, "root": [root]}), ("info", {"path": ODD, "root": [root]}),
                       ("download", {"path": ODD, "to": "~/.cache/Møde & co", "base": root})):
        texts, is_err = call(proton, name, args, FAKE_PD_ARGV=log, FAKE_PD_WRITE="y.pdf")
        assert not is_err, texts
    calls = [c for c in argv_records(log) if "--help" not in c and c != ["version"]]
    tmp = calls[-1].pop()      # a name with \/ is downloaded into an empty folder, then moved
    assert tmp.startswith(proton.Cl + "/Møde & co/c's & d \"q\" Møde/x\\/.proton-") and not os.path.exists(tmp)
    assert calls == [["filesystem", "list", "--json", ODD], ["filesystem", "info", "--json", ODD],
                     ["filesystem", "info", "--json", ODD],
                     ["filesystem", "download", "--json", "-f", "remove", "-d", "merge", ODD]]


# --- 5. the protocol channel -----------------------------------------------------------------

def wait_for(cond):
    end = time.monotonic() + 30
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


class Client:
    """serve's stdin: the steps in order (a message, or a function to call),
    then the end of the input once `answers` lines are on out."""

    def __init__(self, out, steps, answers):
        self.out, self.steps, self.answers = out, list(steps), answers

    def readline(self):
        while self.steps:
            x = self.steps.pop(0)
            if not callable(x):
                return (x if isinstance(x, bytes) else json.dumps(x).encode("utf-8")) + b"\n"
            x()
        wait_for(lambda: self.out.getvalue().count(b"\n") >= self.answers)
        return b""


def session(proton, lines, **env):
    out = io.BytesIO()
    inp = Client(out, lines, sum(1 for x in lines if not isinstance(x, dict) or "id" in x))
    with environ(proton, **env):
        assert srv.serve(inp, out) == 0
    raw = out.getvalue()
    assert raw.decode("ascii") and b"\r" not in raw and raw.endswith(b"\n")
    return [json.loads(x) for x in raw.decode("ascii").splitlines()]


def test_session_stdout_is_protocol_only(proton, drive, monkeypatch, capfd):
    real = drive.main

    def main(argv):
        if argv[1:2] == ["/boom"]:
            raise RuntimeError("boom")
        return real(argv)
    monkeypatch.setattr(drive, "main", main)
    saved = drive.OUT, drive.ERR
    resp = session(proton, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list", "arguments": {"path": A, "root": [A]}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "info", "arguments": {"path": "/boom", "root": ["/"]}}},
        {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        b"{not json",
        [{"jsonrpc": "2.0", "id": 5, "method": "ping"}],
        {"jsonrpc": "2.0", "id": 6, "method": "ping", "params": []},
        {"jsonrpc": "2.0", "id": 7, "method": "resources/list"},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/list"},
    ], FAKE_PD_ENV="1")   # the fake writes to stderr as well
    calls = [r for r in resp if r["id"] in (2, 3)]      # answered in order, while the rest needn't wait for them
    rest = [r for r in resp if r not in calls]
    assert [r["id"] for r in calls] == [2, 3] and [r["id"] for r in rest] == [1, 4, None, None, 6, 7, 8]
    resp = rest[:1] + calls + rest[1:]
    assert resp[0]["result"]["protocolVersion"] == "2025-06-18"
    lst = resp[1]["result"]
    assert not lst["isError"] and lst["content"][0]["text"] == "FAKE filesystem list --json %s\n" % A
    assert lst["content"][1]["text"].startswith("FAKE env MSYS_NO_PATHCONV=")   # the CLI's stderr, copied by passthrough
    # (main() sets the MSYS variables, not serve(): test_e2e_msys_conversion_off pins them)
    assert resp[2]["result"] == {"content": [{"type": "text", "text": "proton: internal error (RuntimeError)\n"}], "isError": True}
    assert resp[3]["result"] == {}
    assert [r["error"]["code"] for r in resp[4:8]] == [-32700, -32600, -32602, -32601]
    assert [t["name"] for t in resp[8]["result"]["tools"]] == NAMES
    assert (drive.OUT, drive.ERR) == saved
    o, e = capfd.readouterr()
    assert "FAKE" not in o + e


@pytest.mark.parametrize("exc,text", [(RuntimeError("x"), "proton: internal error (RuntimeError)\n"),
                                      (SystemExit(2), "proton: internal error (SystemExit)\n"),
                                      (KeyboardInterrupt(), "proton: interrupted\n")])
def test_exceptions_keep_serving(proton, drive, monkeypatch, exc, text):
    saved = drive.OUT, drive.ERR

    def boom(argv):
        drive.say(drive.OUT, "half")
        raise exc
    monkeypatch.setattr(drive, "main", boom)
    assert call(proton, "status", {}) == ([text], True)
    assert (drive.OUT, drive.ERR) == saved and ping_answered()


def req(mid, name, args):
    return {"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": {"name": name, "arguments": args}}


def walk_env(tmp_path):
    """A walk of W whose first CLI call is slow (a killed Git Bash fake leaves
    its sleep behind, which Windows waits for: shorter there)."""
    log = tmp_path / "log"
    return log, {"FAKE_PD_TREE": "1", "FAKE_PD_LOG": posix(log), "FAKE_PD_SLOW": W, "FAKE_PD_SLOW_S": "3" if IS_WIN else "25"}


def walking(log):
    return log.exists() and W in log.read_text()


def test_cancelled_calls(proton, tmp_path):
    """notifications/cancelled stops the running call and drops a waiting one,
    without responses, and the next call is answered (issue 41)."""
    log, env = walk_env(tmp_path)
    p = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         cwd=str(tmp_path), env=e2e_env(proton, **env))

    def send(m):
        p.stdin.write(json.dumps(m).encode() + b"\n")
        p.stdin.flush()

    def cancel(params):
        send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": params})
    try:
        t = time.monotonic()
        send(req(1, "changed", {"since": "never", "root": [W]}))
        wait_for(lambda: walking(log))
        send(req(2, "list", {"path": A, "root": [A]}))
        send(req(3, "info", {"path": A, "root": [A]}))
        for params in ({"requestId": 2}, {"requestId": 99}, {}, None, {"requestId": 1, "reason": "timeout"}):
            cancel(params)
        first = json.loads(p.stdout.readline())     # (no progress: the call had no token)
        assert first["id"] == 3 and not first["result"]["isError"]
        assert IS_WIN or time.monotonic() - t < 20     # not the slow call's 25 s
        out, _ = p.communicate(timeout=60)
        assert out == b"" and p.returncode == 0
    finally:
        p.kill()
    calls = log.read_text()
    assert "filesystem list" not in calls     # neither the walk's next call nor the waiting one


def test_ctrl_c_ends_the_running_call(proton, tmp_path):
    log, env = walk_env(tmp_path)

    def ctrl_c():
        wait_for(lambda: walking(log))
        raise KeyboardInterrupt
    out = io.BytesIO()
    inp = Client(out, [req(1, "changed", {"since": "never", "root": [W]}), ctrl_c,
                       lambda: wait_for(out.getvalue), {"jsonrpc": "2.0", "id": 2, "method": "ping"}], 2)
    with environ(proton, **env):
        assert srv.serve(inp, out) == 0
    a, b = [json.loads(x) for x in out.getvalue().splitlines()]
    assert a["result"] == {"content": [{"type": "text", "text": "proton: interrupted\n"}], "isError": True}
    assert b == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_ping_during_a_call(proton, tmp_path):
    log, env = walk_env(tmp_path)
    out = io.BytesIO()
    inp = Client(out, [req(1, "changed", {"since": "never", "root": [W]}), lambda: wait_for(lambda: walking(log)),
                       {"jsonrpc": "2.0", "id": 2, "method": "ping"}], 1)
    t = time.monotonic()
    with environ(proton, **env):
        assert srv.serve(inp, out) == 0     # the end of the input then ends the walk, unanswered
    assert out.getvalue() == b'{"jsonrpc":"2.0","id":2,"result":{}}\n'
    assert IS_WIN or time.monotonic() - t < 20


@pytest.mark.parametrize("how", ["eof", pytest.param("sigterm", marks=pytest.mark.skipif(IS_WIN, reason="no SIGTERM handler runs"))])
def test_closing_stops_every_call(proton, tmp_path, how):
    log, env = walk_env(tmp_path)
    p = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         cwd=str(tmp_path), env=e2e_env(proton, **env))
    try:
        for m in (req(1, "changed", {"since": "never", "root": [W]}), req(2, "list", {"path": A, "root": [A]})):
            p.stdin.write(json.dumps(m).encode() + b"\n")
        p.stdin.flush()
        wait_for(lambda: walking(log))
        t = time.monotonic()
        if how == "sigterm":
            p.terminate()
            p.wait(timeout=60)
        out, _ = p.communicate(timeout=60)
        assert out == b"" and p.returncode == (143 if how == "sigterm" else 0)
        assert IS_WIN or time.monotonic() - t < 10
    finally:
        p.kill()
    assert "filesystem list" not in log.read_text()


@pytest.mark.parametrize("token", ["t1", 0])
def test_progress(proton, monkeypatch, token):
    """changed reports its walk to a client that gave a token; the result is the same as without one."""
    monkeypatch.setattr(srv, "PROGRESS_EVERY", 0)
    call1 = req(1, "changed", {"since": "never", "root": [W]})
    plain = session(proton, [call1], FAKE_PD_TREE="1")
    out = io.BytesIO()
    call1["params"]["_meta"] = {"progressToken": token}
    with environ(proton, FAKE_PD_TREE="1"):
        srv.serve(Client(out, [call1], 11), out)
    *notes, last = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [last] == plain
    assert all(n["method"] == "notifications/progress" and "id" not in n and n["params"]["progressToken"] == token for n in notes)
    assert [n["params"]["progress"] for n in notes] == list(range(1, 11))     # W, w1 to w8, w1/deep
    assert notes[0]["params"]["message"] == "walked 1 folders, 8 waiting" and notes[-1]["params"]["message"].endswith(" 0 waiting")


def test_progress_is_throttled_and_only_when_asked(proton):
    call1 = req(1, "changed", {"since": "never", "root": [W]})
    for meta, most in (({"progressToken": "t"}, 9), ({"progressToken": True}, 0), ({}, 0), (None, 0), ([], 0)):
        call1["params"]["_meta"] = meta
        out = io.BytesIO()
        with environ(proton, FAKE_PD_TREE="1"):
            srv.serve(Client(out, [call1, lambda out=out: wait_for(lambda: b'"result"' in out.getvalue())], 0), out)
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        assert "result" in got[-1] and (1 if most else 0) <= len(got) - 1 <= most, got


def test_ctrl_c_when_idle_stops_the_server():
    class Inp:
        def readline(self):
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        srv.serve(Inp(), io.BytesIO())


def test_broken_pipe_ends_serving():
    class Gone(io.BytesIO):
        def write(self, b):
            raise BrokenPipeError(32, "Broken pipe")
    assert srv.serve(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'), Gone()) == 0


def test_import_has_no_side_effects():
    out, path, mods = sys.stdout, list(sys.path), set(sys.modules)
    _load("proton_mcp_server_again", SERVER)
    assert sys.stdout is out and sys.path == path and "drive" not in set(sys.modules) - mods


# --- 6. error text fallback --------------------------------------------------------------------

WRAP = """#!/usr/bin/env bash
case "$*" in
  "filesystem info --json /my-files/silent") exit 3 ;;
  "filesystem info --json /my-files/both") echo "warn: a CLI warning" >&2; echo "Error: no such node (on stdout)"; exit 2 ;;
  "filesystem info --json "*) echo "Error: no such node (on stdout)"; exit 2 ;;
esac
exec bash '%s' "$@"
"""


@pytest.fixture
def wrapped(proton, tmp_path):
    """A proton-drive first on PATH that fails info on stdout only, or silently."""
    b = tmp_path / "wrapbin"
    b.mkdir()
    w = b / "proton-drive"
    w.write_bytes((WRAP % posix(proton.fakebin / "proton-drive")).encode("utf-8"))
    os.chmod(str(w), 0o755)
    return str(b) + os.pathsep + proton.path


@pytest.mark.parametrize("path,rc,text", [("/my-files/x.pdf", 2, "Error: no such node (on stdout)\n"),
                                          ("/my-files/silent", 3, "proton: exit code 3\n")])
def test_error_text_fallback(proton, wrapped, path, rc, text):
    r = proton.drive("info", path, "--root", "/", sh=True, merged=False, PATH=wrapped)
    assert r.rc == rc and r.err == b"" and r.out.decode("utf-8") == ("" if rc == 3 else text)
    assert call(proton, "info", {"path": path, "root": ["/"]}, PATH=wrapped) == ([text], True)


def test_error_text_keeps_both_streams(proton, wrapped):
    """A CLI warning on stderr doesn't hide the error the CLI put on stdout: both come back, stderr first."""
    r = proton.drive("info", "/my-files/both", "--root", "/", sh=True, merged=False, PATH=wrapped)
    assert r.rc == 2 and b"a CLI warning" in r.err and r.out == b"Error: no such node (on stdout)\n"
    texts, is_err = call(proton, "info", {"path": "/my-files/both", "root": ["/"]}, PATH=wrapped)
    assert is_err and texts == [r.err.decode("utf-8") + "Error: no such node (on stdout)\n"]


# --- 7. Windows: USERPROFILE without HOME --------------------------------------------------------

def test_userprofile_without_home(proton):
    texts, is_err = call(proton, "download", {"path": A + "/old.pdf", "to": "~/.cache/up"}, HOME=None, USERPROFILE=proton.Hl)
    if IS_WIN:
        assert not is_err and texts[0].endswith("proton: downloaded to %s/up/old.pdf\n" % proton.Cl), texts
    else:   # USERPROFILE is drive.py's fallback on Windows only
        assert (texts, is_err) == (["proton: HOME is not set.\n"], True)


# --- 8. end to end, as a subprocess --------------------------------------------------------------

E2E_DROP = ("PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_PLUGIN_ROOT")
NONASCII = "/my-files/Møde x"


def e2e_env(proton, **extra):
    env = {k: v for k, v in server_env(proton).items() if k not in E2E_DROP}
    env.update(extra)
    return env


def e2e_input():
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "status", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "list", "arguments": {"path": NONASCII, "root": [NONASCII]}}}]
    return b"".join(json.dumps(m, ensure_ascii=False).encode("utf-8") + b"\n" for m in msgs)


def run_server(argv, data, answers, **kw):
    """Run the server as a client does: close its stdin only once the answers are in."""
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    t = threading.Timer(120, p.kill)
    t.start()
    try:
        p.stdin.write(data)
        p.stdin.flush()
        lines = [p.stdout.readline() for _ in range(answers)]
        out, err = p.communicate()
    finally:
        t.cancel()
        p.kill()
    return subprocess.CompletedProcess(argv, p.returncode, b"".join(lines) + out, err)


def check_e2e(r):
    assert r.returncode == 0, r.stderr
    raw = r.stdout
    assert raw.decode("ascii") and b"\r" not in raw and raw.endswith(b"\n")
    resp = [json.loads(x) for x in raw.decode("ascii").splitlines()]
    assert [x["id"] for x in resp] == [1, 2, 3, 4]
    assert [t["name"] for t in resp[1]["result"]["tools"]] == NAMES
    assert resp[2]["result"] == {"content": [{"type": "text", "text": STATUS}], "isError": False}
    assert resp[3]["result"] == {"content": [{"type": "text", "text": "FAKE filesystem list --json %s\n" % NONASCII}],
                                 "isError": False}


def test_e2e_isolated_and_as_uv_starts_it(proton, tmp_path):
    a = run_server([sys.executable, "-I", "-S", "-X", "utf8", str(SERVER)], e2e_input(), 4, cwd=str(tmp_path), env=e2e_env(proton))
    check_e2e(a)
    b = run_server([sys.executable, str(SERVER)], e2e_input(), 4, cwd=str(tmp_path), env=e2e_env(proton, PYTHONUTF8="0", PYTHONIOENCODING="cp1252"))
    check_e2e(b)
    assert b.stdout == a.stdout


def test_e2e_msys_conversion_off(proton, tmp_path):
    """main() turns Git Bash's path conversion off as drive.sh does, for an
    extensionless proton-drive that drive.py runs with bash on Windows."""
    env = e2e_env(proton, FAKE_PD_ENV="1")
    assert "MSYS_NO_PATHCONV" not in env and "MSYS2_ARG_CONV_EXCL" not in env
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list", "arguments": {"path": A, "root": [A]}}}
    r = run_server([sys.executable, str(SERVER)], json.dumps(msg).encode() + b"\n", 1, cwd=str(tmp_path), env=env)
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout.decode("ascii"))["result"]
    assert res == {"content": [{"type": "text", "text": "FAKE filesystem list --json %s\n" % A},
                               {"type": "text", "text": "FAKE env MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=*\n"}],
                   "isError": False}


def test_no_bytecode_written(proton, tmp_path):
    scripts = tmp_path / "plugin x" / "scripts"
    scripts.mkdir(parents=True)
    for f in ("mcp_server.py", "drive.py"):
        shutil.copyfile(str(SCRIPTS / f), str(scripts / f))
    r = run_server([sys.executable, str(scripts / "mcp_server.py")], e2e_input(), 4, cwd=str(tmp_path),
                   env=e2e_env(proton, PYTHONDONTWRITEBYTECODE=""))
    check_e2e(r)
    assert sorted(os.listdir(str(scripts))) == ["drive.py", "mcp_server.py"]


@pytest.mark.skipif(not shutil.which("uv"), reason="uv not on PATH (a developer prerequisite, not in CI)")
def test_e2e_through_uv(proton, tmp_path):
    def uv_dir(*a):
        return subprocess.run(["uv"] + list(a), capture_output=True, check=True).stdout.decode("utf-8").strip()
    env = e2e_env(proton, UV_OFFLINE="1", UV_CACHE_DIR=uv_dir("cache", "dir"), UV_PYTHON_INSTALL_DIR=uv_dir("python", "dir"))
    s = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["proton"]
    argv = [s["command"]] + [x.replace("${CLAUDE_PLUGIN_ROOT}", posix(PLUGIN)) for x in s["args"]]
    r = run_server(argv, e2e_input(), 4, cwd=str(tmp_path), env=env)
    check_e2e(r)
