"""The proton plugin's hook lines end to end: the real hooks.json strings, the
bash `command` line under sh and bash and the `powershell` line under pwsh,
starting guard.sh and hook.py with the real Python or with stand-ins
(tests/proton/shim.py). hook.py's decisions are tested in process in
test_proton_hook.py; here, that the lines pass them on byte for byte, turn
every failure into a block (exit 2) or, for SessionStart, into exactly one
fallback header, and print nothing grammar G doesn't accept.

Each run starts a shell and up to two Pythons, so the larger tables run their
cases concurrently in a module fixture and the tests read the results."""

import concurrent.futures
import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import test_proton_hook as th
from conftest import BASH, IS_WIN, PLUGIN, PLUGIN_P, SH, TESTS, Result, _env, case, posix
from conftest import pwsh as need_pwsh

PWSH = shutil.which("pwsh")
HOOKS_FILE = PLUGIN / "hooks" / "hooks.json"
HOOKS_RAW = HOOKS_FILE.read_bytes()
HOOKS = json.loads(HOOKS_RAW.decode("utf-8"))
GUARD_HOOK = HOOKS["hooks"]["PreToolUse"][0]["hooks"][0]
START_HOOK = HOOKS["hooks"]["SessionStart"][0]["hooks"][0]
LINES = {"guard": GUARD_HOOK, "start": START_HOOK}
GUARD_SH = PLUGIN / "scripts" / "guard.sh"
DRIVE_SH = PLUGIN / "scripts" / "drive.sh"

FB_TEXT = ("Proton Drive reader (proton plugin), Copilot CLI: no command offered: the proton hook cannot run here (it needs "
           "Python 3.9 or later); the proton guard refuses every shell and file-edit call. See the proton README, "
           "Prerequisites and Recovery.")
FB = json.dumps({"additionalContext": FB_TEXT})
ENV = {"CLAUDE_PLUGIN_ROOT": PLUGIN_P}
# A developer's Copilot session must not open the SessionStart gate.
NO_COPILOT = {"COPILOT_CLI": None, "COPILOT_PLUGIN_ROOT": None, "COPILOT_HOOK_DIR": None}
SHELLS = ["sh", "bash", "pwsh"]
WORKERS = min(32, max(4, (os.cpu_count() or 2) * 2))
GIT_USR = Path(BASH).parent.parent / "usr" / "bin"
SYSTEM32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")


def copilot_env(root):
    return {"COPILOT_CLI": "1", "COPILOT_PLUGIN_ROOT": str(root), "COPILOT_HOOK_DIR": str(Path(root) / "hooks")}


# --- running the lines ------------------------------------------------------------

# On Windows, Git Bash started from a native program parses its own command
# line (conftest.py); the shell and its arguments go through a NUL-separated
# file instead, read by this driver. Git's launcher (BASH) starts it, as the
# clients start hooks, so PATH gets /usr/bin and /mingw64/bin first; the
# driver then runs MSYS's own sh or bash, which inherits that PATH.
_DRIVER = 'mapfile -d "" -t a < "$1"; exec "${a[@]}"\n'
_seq = itertools.count()


def _msys(exe):
    u = GIT_USR / Path(exe).name
    return str(u) if IS_WIN and u.is_file() else exe


class Lines:
    """Runs hook lines and shell snippets; safe to call from threads."""

    def __init__(self, d):
        self.d = d
        self.driver = d / "driver.sh"
        self.driver.write_bytes(_DRIVER.encode())
        self.pybin = None
        if not IS_WIN:
            # The powershell line starts `py`, which only Windows has; outside
            # Windows a real-mode stand-in runs hook.py as py would.
            self.pybin = d / "pybin"
            self.pybin.mkdir()
            w = self.pybin / "py"
            w.write_bytes(("#!/bin/sh\nexec '%s' -I -S '%s' \"$0\" \"$@\"\n"
                           % (sys.executable, TESTS / "proton" / "shim.py")).encode())
            os.chmod(str(w), 0o755)

    def __call__(self, shell, script, data=b"", env=None, cwd=None):
        f = None
        if shell == "pwsh":
            argv = [PWSH, "-NoProfile", "-NonInteractive", "-Command", script]
            if self.pybin and "PATH" not in (env or {}):
                env = dict(env or {}, PATH=str(self.pybin) + os.pathsep + os.environ.get("PATH", ""))
        else:
            exe = _msys({"sh": SH, "bash": BASH}[shell])
            argv = [exe, "-c", script]
            if IS_WIN:
                f = self.d / ("a%d" % next(_seq))
                f.write_bytes(b"".join(a.encode("utf-8") + b"\0" for a in [posix(exe)] + argv[1:]))
                argv = [BASH, posix(self.driver), posix(f)]
        e = dict(NO_COPILOT)
        e.update(env or {})
        try:
            r = subprocess.run(argv, input=data, capture_output=True, env=_env(e), cwd=cwd, timeout=120)
        finally:
            if f is not None and f.exists():
                f.unlink()
        return Result(r.returncode, r.stdout, r.stderr)

    def hook(self, which, shell, data=b"", env=None, cwd=None):
        return self(shell, LINES[which]["powershell" if shell == "pwsh" else "command"], data, env, cwd)

    def many(self, jobs):
        """{key: (which, shell, data, env, cwd)} -> {key: Result}; pwsh jobs
        are left out when pwsh is missing (their tests skip or fail)."""
        jobs = {k: a for k, a in jobs.items() if a[1] != "pwsh" or PWSH}
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
            futs = {k: ex.submit(self.hook, *a) for k, a in jobs.items()}
            return {k: f.result() for k, f in futs.items()}


@pytest.fixture(scope="module")
def lines(tmp_path_factory):
    return Lines(tmp_path_factory.mktemp("lines"))


def need(shell):
    if shell == "pwsh":
        need_pwsh()


def verdict(r, g=th.G_DENY):
    """pass (exit 0, no output), deny (exit 0, exactly one G line and LF) or
    block (exit 2, nothing on stdout); anything else fails the test."""
    if r.out == b"" and r.rc in (0, 2):
        return "pass" if r.rc == 0 else "block"
    assert r.rc == 0, r
    th.g_line(r.out.decode("ascii"), g)
    return "deny"


def one_header(r):
    """SessionStart: exit 0 and exactly one line (LF, or CRLF from pwsh)
    matching G's header form; its text."""
    assert r.rc == 0, r
    out = r.out.decode("ascii")
    assert out.endswith("\n") and "\n" not in out[:-1], r
    return th.g_line(out[:-2] + "\n" if out.endswith("\r\n") else out, th.G_HEADER)["additionalContext"]


# --- stand-ins: shims, PATHs, plugin copies --------------------------------------

class Shims:
    def __init__(self, d):
        self.d = d
        self.dirs = {}
        self.real, self.shim = sys.executable, str(TESTS / "proton" / "shim.py")
        if not IS_WIN:
            self.tools = self._tools("tools", ("bash", "sh", "mktemp", "rm", "wc", "tr", "cat", "env"))
            self.tools_nobash = self._tools("tools-nobash", ("sh", "mktemp", "rm", "wc", "tr", "cat", "env"))

    def _tools(self, name, tools):
        t = self.d / name
        t.mkdir()
        for b in tools:
            os.symlink(shutil.which(b), str(t / b))
        return str(t)

    def dir(self, names, shell):
        """A folder holding Python stand-ins under these names: wrappers
        for bash (and pwsh outside Windows), py.cmd for pwsh on Windows."""
        win = IS_WIN and shell == "pwsh"
        key = (tuple(names), win)
        if key not in self.dirs:
            d = self.d / ("py%d" % len(self.dirs))
            d.mkdir()
            for n in names:
                if win:
                    (d / (n + ".cmd")).write_bytes(('@"%s" -I -S "%s" "%%~f0" %%*\r\n' % (self.real, self.shim)).encode())
                else:
                    for w in (d / n,) + ((d / "py-runtime" / "python",) if n == "py" else ()):
                        w.parent.mkdir(exist_ok=True)
                        w.write_bytes(("#!/bin/sh\nexec '%s' -I -S '%s' \"$0\" \"$@\"\n"
                                       % (posix(self.real), posix(self.shim))).encode())
                        os.chmod(str(w), 0o755)
            self.dirs[key] = str(d)
        return self.dirs[key]

    def path(self, shell, names=(), bash=True, first=()):
        """A PATH with no real Python: the stand-ins named, and what the
        line needs (bash and the tools guard.sh starts; cmd for py.cmd)."""
        parts = list(first)
        if names:
            parts.append(self.dir(names, shell))
        if IS_WIN:
            # Never System32 for the bash line: it holds WSL's bash.exe.
            parts.append(SYSTEM32 if shell == "pwsh" else str(GIT_USR) if bash else None)
        else:
            parts.append(self.tools if bash else self.tools_nobash)
        return os.pathsep.join(p for p in parts if p)


@pytest.fixture(scope="module")
def shims(tmp_path_factory):
    return Shims(tmp_path_factory.mktemp("shims"))


ALL = ("python", "python3", "py")


def _variant(text, name):
    if name == "syntax":
        return text + "\ndef (:\n"
    hook = {"crash": "    os._exit(3)\n", "exception": "    raise RuntimeError('a bug')\n"}[name]
    return text.replace("def main(argv):\n", "def main(argv):\n" + hook, 1)


@pytest.fixture(scope="module")
def plugins(tmp_path_factory):
    """plugins(name): a copy of the plugin's hook files; "copy" as is,
    "noguard"/"nohook" without guard.sh/hook.py, "syntax"/"crash"/"exception"
    with a broken hook.py, "quote" under a folder named it's."""
    base = tmp_path_factory.mktemp("plugins")
    made = {}

    def get(name):
        if name not in made:
            root = base / name / ("it's" if name == "quote" else "x") / "proton"
            (root / "scripts").mkdir(parents=True)
            (root / "hooks").mkdir()
            shutil.copyfile(str(HOOKS_FILE), str(root / "hooks" / "hooks.json"))
            if name != "noguard":
                shutil.copyfile(str(GUARD_SH), str(root / "scripts" / "guard.sh"))
            text = (PLUGIN / "scripts" / "hook.py").read_text(encoding="utf-8")
            if name in ("syntax", "crash", "exception"):
                text = _variant(text, name)
            if name != "nohook":
                (root / "scripts" / "hook.py").write_bytes(text.encode("utf-8"))
            made[name] = root
        return made[name]
    return get


# --- grammar G: the shared accept/reject corpus ----------------------------------

DENY_PREFIX, HEADER_PREFIX = th.DENY_PREFIX, th.HEADER_PREFIX
G_OK = [r"a", r"\"", r"\\", r"\/", r"\b", r"\f", r"\n", r"\r", r"\t", r"\u00e6", r"\uABcd", r"[x] {y}.(z)*+?^$|", r"a\\\"b"]
G_NO = ['"', "\\", r"\u12\"34", r"\uZZZZ", r"\u12", r"\x", "\t", "\x7f", "\u00e6", "x\\"]
VALID = (DENY_PREFIX + 'x"}}\n').encode()
VALID_HEADER = (HEADER_PREFIX + ' x"}\n').encode()


def deny_bytes(s, end="\n"):
    return (DENY_PREFIX + s + '"}}' + end).encode("utf-8")


def header_bytes(s, end="\n"):
    return (HEADER_PREFIX + s + '"}' + end).encode("utf-8")


# Exit 0 with stdout the guard lines must refuse (exit 2, nothing printed).
BAD_OUT = [
    ("garbage", b"garbage\n", 0),
    ("empty-object", b"{}\n", 0),
    ("two-denies", VALID * 2, 0),
    ("allow", VALID.replace(b'"deny"', b'"allow"'), 0),
    ("extra-key-outside", VALID[:-2] + b', "continue": true}\n', 0),
    ("extra-key-inside", deny_bytes('x", "updatedInput": {"command": "ls"}, "y": "'), 0),
    ("compact", json.dumps(json.loads(VALID), separators=(",", ":")).encode() + b"\n", 0),
    ("header-form", VALID_HEADER, 0),
    ("nul-only", b"\0", 0),
    ("nul-after", VALID + b"\0", 0),
    ("blank-lines", b"\n\n", 0),
    ("extra-blank-line", VALID + b"\n", 0),
    ("no-terminator", VALID[:-1], 0),
    ("cr-terminator", VALID[:-1] + b"\r", 0),
    ("cr-cr-lf", VALID[:-1] + b"\r\r\n", 0),
    ("valid-exit-1", VALID, 1),
    ("valid-exit-3", VALID, 3),
] + [("g-no-%d" % i, deny_bytes(s), 0) for i, s in enumerate(G_NO)]

GOOD_OUT = [("g-ok-%d-%s" % (i, n), deny_bytes(s, end)) for i, s in enumerate(G_OK) for n, end in (("lf", "\n"), ("crlf", "\r\n"))]


def shim_env(shims, shell, mode, out=b"", rc=0, **extra):
    e = dict(ENV, PATH=shims.path(shell, ALL), PROTON_SHIM=mode, PROTON_SHIM_OUT=out.hex(), PROTON_SHIM_RC=str(rc))
    e.update(extra)
    return e


@pytest.fixture(scope="module")
def stdout_runs(lines, shims):
    data = th.bashj("ls").encode()
    jobs = {}
    for shell in SHELLS:
        for i, out, rc in BAD_OUT:
            jobs[("bad", i, shell)] = ("guard", shell, data, shim_env(shims, shell, "out", out, rc), None)
        for i, out in GOOD_OUT:
            jobs[("good", i, shell)] = ("guard", shell, data, shim_env(shims, shell, "out", out), None)
    return lines.many(jobs)


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i", [i for i, _, _ in BAD_OUT])
def test_bad_stdout_blocks(stdout_runs, shell, i):
    """A hook.py that exits 0 (or not) with anything but nothing or one G
    line: the line blocks and prints nothing (test_hook_e2e)."""
    need(shell)
    r = stdout_runs[("bad", i, shell)]
    assert r.rc == 2 and r.out == b"", r
    assert b"proton guard: " in r.err


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i", [i for i, _ in GOOD_OUT])
def test_good_stdout_passes_unchanged(stdout_runs, shell, i):
    """Every escape json.dumps can write, ending in LF or CRLF, passes
    through byte for byte."""
    need(shell)
    r = stdout_runs[("good", i, shell)]
    assert r.rc == 0 and r.out == dict(GOOD_OUT)[i], r


# --- failures of the interpreter or hook.py: the guard blocks ----------------------

# (id, stand-in names, mode, plugin copy, shells). No bash: Linux only, as
# Git's launcher, which starts the line on Windows, puts /usr/bin on PATH.
FAIL = [
    ("no-bash", ALL, "real", "copy", () if IS_WIN else ("sh", "bash")),
    ("no-guard-sh", ALL, "real", "noguard", ("sh", "bash")),
    ("no-python", (), "real", "copy", SHELLS),
    ("py-no-runtime", ("py",), "noruntime", "copy", SHELLS),
    ("python-3.8", ALL, "py38", "copy", SHELLS),
    ("store-alias", ALL, "store", "copy", SHELLS),
    ("python-2", ALL, "py2", "copy", SHELLS),
    ("hook-missing", ALL, "real", "nohook", SHELLS),
    ("hook-syntax-error", ALL, "real", "syntax", SHELLS),
    ("hook-crash", ALL, "real", "crash", SHELLS),
    ("hook-exception", ALL, "real", "exception", SHELLS),
]


def _fail_env(shims, plugins, shell, row, which):
    i, names, mode, variant, _ = row
    root = plugins(variant)
    e = {"PATH": shims.path(shell, names, bash=i != "no-bash"), "PROTON_SHIM": mode}
    e.update(copilot_env(root) if which == "start" else {"CLAUDE_PLUGIN_ROOT": posix(root)})
    return e


@pytest.fixture(scope="module")
def fail_runs(lines, shims, plugins):
    jobs = {}
    for row in FAIL:
        for shell in row[4]:
            for which, data in (("guard", th.bashj("ls").encode()), ("start", b"{}")):
                jobs[(row[0], shell, which)] = (which, shell, data, _fail_env(shims, plugins, shell, row, which), None)
    return lines.many(jobs)


@pytest.mark.parametrize("row,shell", [pytest.param(r, s, id="%s-%s" % (r[0], s)) for r in FAIL for s in r[4]])
def test_failure_blocks(fail_runs, row, shell):
    """No bash, no guard.sh, no usable Python, a broken hook.py: exit 2 and
    nothing on stdout (test_hook_e2e). The one deny: the pwsh line has no
    probe, so a 3.8 py -3 runs hook.py, which refuses everything itself."""
    need(shell)
    r = fail_runs[(row[0], shell, "guard")]
    if row[0] == "python-3.8" and shell == "pwsh":
        assert verdict(r) == "deny" and b"needs Python 3.9 or later and runs on 3.8" in r.out, r
        return
    assert verdict(r) == "block", r
    if row[0] not in ("no-bash", "no-guard-sh"):
        assert b"proton guard: " in r.err, r


@pytest.mark.parametrize("row,shell", [pytest.param(r, s, id="%s-%s" % (r[0], s)) for r in FAIL for s in r[4]])
def test_failure_session_start_fallback(fail_runs, row, shell):
    """The same failures at session start: exactly one fallback header
    (test_session_start); old Python on the pwsh line: hook.py's own."""
    need(shell)
    text = one_header(fail_runs[(row[0], shell, "start")])
    if row[0] == "python-3.8" and shell == "pwsh":
        assert "no command offered: the proton hook's Python is 3.8" in text
    else:
        assert text == FB_TEXT


@pytest.mark.parametrize("args", [(), ("nope",), ("guard", "x"), ("session-start", "x")])
def test_guard_sh_usage(run, args):
    r = run(["bash", posix(GUARD_SH)] + list(args), env=ENV, input=th.bashj("ls"))
    assert r.rc == 2 and r.out == b"" and b"usage: guard.sh guard|session-start" in r.err, r


# --- stdin reaches hook.py byte for byte ----------------------------------------------

STDIN = [
    ("large", b'{"tool_name":"Bash","tool_input":{"command":"' + b"x" * 1000000 + b'"}}'),
    ("non-ascii", "{\"c\": \"\u00c6r\u00f8 \u2713 \u2018x\u2019\"}".encode()),
    ("crlf", b"a\r\nb\r\n\r\n"),
    ("nul", b"a\0b\0"),
]


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i,data", [pytest.param(i, d, id=i) for i, d in STDIN])
def test_stdin_passes_through(lines, shims, tmp_path, shell, i, data):
    need(shell)
    f = tmp_path / "stdin"
    r = lines.hook("guard", shell, data, shim_env(shims, shell, "stdin", PROTON_SHIM_STDIN=str(f)))
    assert verdict(r) == "pass" and f.read_bytes() == data, r


# --- the decisions: hook.py's, passed on byte for byte ------------------------------

def _decisions():
    out = []
    for i, bad, control in th.RAW:
        out += [("raw/%s" % i, bad), ("raw/%s/control" % i, control)]
    out += [("field/%s" % i, json.dumps(d).encode()) for i, _, d in th.FIELD_CASES]
    for i, bad, control in th.PATCHES:
        out += [("patch/%s" % i, json.dumps(th.copilot("apply_patch", bad)).encode()),
                ("patch/%s/control" % i, json.dumps(th.copilot("apply_patch", control)).encode())]
    for n, c in enumerate(th.SPELLINGS):
        out += [("spelling/%d/Bash" % n, json.dumps(th.claude("Bash", {"command": c})).encode()),
                ("spelling/%d/powershell" % n, json.dumps(th.copilot("powershell", {"command": c})).encode())]
    out += [("allowed/%d" % n, json.dumps(th.copilot("bash", {"command": c})).encode()) for n, c in enumerate(th.ALLOWED)]
    out += [("input/%s" % t, json.dumps(th.copilot(t, {"shellId": "s1", "input": "proton-drive fs list /\n"})).encode())
            for t in ("write_bash", "write_powershell")]
    for n, p in enumerate((th.MD_PATCH, th.MIXED_PATCH, th.MOVE_MARKED, th.MOVE_ONLY, th.DELETE_SH)):
        out.append(("patch-relevance/%d" % n, json.dumps(th.copilot("apply_patch", p)).encode()))
    out += [("fixture/%s" % n, (th.CLIENTS / n).read_bytes()) for n in th.FIXTURES]
    return out


DECISIONS = _decisions()


def expected(data):
    reason = th.hook.decide(data, ENV)
    return b"" if reason is None else th.hook.deny_line(reason).encode("ascii")


@pytest.fixture(scope="module")
def decision_runs(lines):
    return lines.many({(i, s): ("guard", s, d, ENV, None) for i, d in DECISIONS for s in SHELLS})


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i,data", [pytest.param(i, d, id=i) for i, d in DECISIONS])
def test_decision_passed_on(decision_runs, shell, i, data):
    """Each decision case through both real hook lines (malformed payloads
    and their controls, patches, spellings, both clients' fixtures): the
    same answer as hook.py in process, byte for byte."""
    need(shell)
    r = decision_runs[(i, shell)]
    verdict(r)
    assert r.rc == 0 and r.out == expected(data), r


def test_decisions_cover_both_answers():
    got = {expected(d) == b"" for _, d in DECISIONS}
    assert got == {True, False}


# --- dispatch: the matcher ---------------------------------------------------------

# Copilot runs a hook whose matcher names Claude's tools (Bash, Edit, Write)
# on its own tools too (its docs, "Claude Code plugins"); this is the mapping
# the matcher is emulated with.
COPILOT_AS = {"bash": "Bash", "powershell": "PowerShell", "create": "Write", "edit": "Edit", "str_replace_editor": "Edit",
              "apply_patch": "Edit"}


def matched(client, name):
    m = HOOKS["hooks"]["PreToolUse"][0]["matcher"]
    return bool(re.fullmatch(m, name) or (client == "copilot" and name in COPILOT_AS and re.fullmatch(m, COPILOT_AS[name])))


def test_dispatch():
    """Every fixture's tool reaches the guard but Claude's Monitor, which the
    plan's matcher leaves out (a tool outside the matcher, README); Read
    isn't matched, so it runs as before (the former guard/pass-read)."""
    names = {n: json.loads((th.CLIENTS / n).read_bytes()) for n in th.FIXTURES}
    missed = [n for n, o in names.items() if not matched(n.split("-")[0], o.get("tool_name") or o.get("toolName"))]
    assert missed == ["claude-monitor.json"]
    assert not matched("claude", "Read") and not matched("copilot", "view")
    assert matched("copilot", "write_bash") and matched("copilot", "write_powershell")


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("name", ["Read", "Glob", "view", "Task"])
def test_unknown_names_denied(lines, shell, name):
    """A name the guard doesn't know is denied if a matcher ever sends it."""
    need(shell)
    r = lines.hook("guard", shell, json.dumps(th.claude(name, {"file_path": "/home/u/a.txt"})).encode(), ENV)
    assert verdict(r) == "deny" and b"isn't one the proton guard knows" in r.out


# --- the CLI spellings, run for real against a fake ---------------------------------

@pytest.fixture(scope="module")
def fake_cli(tmp_path_factory):
    d = tmp_path_factory.mktemp("fakecli")
    sh = d / "proton-drive"
    sh.write_bytes(b'#!/bin/sh\necho ran >> "$PROTON_MARK"\n')
    os.chmod(str(sh), 0o755)
    if IS_WIN:
        (d / "proton-drive.cmd").write_bytes(b'@echo ran>> "%PROTON_MARK%"\r\n')
        (d / "proton-drive.ps1").write_bytes(b"Add-Content -LiteralPath $env:PROTON_MARK ran\r\n")
    return str(d)


@pytest.mark.parametrize("shell", ["bash", "pwsh"])
def test_spellings(lines, shims, fake_cli, tmp_path, shell):
    """Each spelling of the CLI, run in the real shell against an isolated
    fake that leaves a marker: every one that ran it is denied by the real
    hook line, for both clients' payloads (test_spellings)."""
    need(shell)
    path = os.pathsep.join([fake_cli, SYSTEM32] if IS_WIN and shell == "pwsh" else [fake_cli, shims.path("bash")])

    def one(n, cmd):
        mark = tmp_path / ("mark%d" % n)
        lines(shell, cmd, env={"PATH": path, "PROTON_MARK": str(mark)})
        return mark.exists()
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
        ran = [c for c, ok in zip(th.SPELLINGS, ex.map(one, *zip(*enumerate(th.SPELLINGS)))) if ok]
    assert len(ran) >= 5, ran
    tools = ("Bash", "bash") if shell == "bash" else ("PowerShell", "powershell")
    jobs = {}
    for n, c in enumerate(ran):
        for t in tools:
            p = th.claude(t, {"command": c}) if t[0].isupper() else th.copilot(t, {"command": c})
            jobs[(n, t)] = ("guard", shell, json.dumps(p).encode(), ENV, None)
    for k, r in lines.many(jobs).items():
        assert verdict(r) == "deny", (ran[k[0]], k[1], r)


# --- the working folder -----------------------------------------------------------

CWDS = ["proton", "proton-drive-notes", "Proton Drive"]


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("cwd", CWDS)
def test_proton_cwd(lines, tmp_path, shell, cwd):
    """Run from (and reporting) a folder named proton, proton-drive-notes or
    Proton Drive: ordinary calls pass; a non-Markdown write is denied only
    under proton-drive-notes (the payload names the CLI)."""
    need(shell)
    d = tmp_path / cwd
    d.mkdir()
    jobs = {}
    for n in ("claude-bash.json", "copilot-bash.json", "claude-write.json", "copilot-create.json"):
        obj = json.loads((th.CLIENTS / n).read_bytes())
        obj["cwd"] = posix(d)
        jobs[n] = ("guard", shell, json.dumps(obj).encode(), ENV, str(d))
    for n, r in lines.many(jobs).items():
        want = "deny" if cwd == "proton-drive-notes" and ("write" in n or "create" in n) else "pass"
        assert verdict(r) == want, (n, r)


# --- SessionStart -------------------------------------------------------------------

GATES = [
    ("claude", {}),
    ("copilot-cli-alone", {"COPILOT_CLI": "1"}),
    ("no-hook-dir", {"COPILOT_CLI": "1", "COPILOT_PLUGIN_ROOT": PLUGIN_P}),
    ("no-root", {"COPILOT_CLI": "1", "COPILOT_HOOK_DIR": PLUGIN_P + "/hooks"}),
    ("cli-true", {"COPILOT_CLI": "true", "COPILOT_PLUGIN_ROOT": PLUGIN_P, "COPILOT_HOOK_DIR": PLUGIN_P + "/hooks"}),
    ("no-cli", {"COPILOT_PLUGIN_ROOT": PLUGIN_P, "COPILOT_HOOK_DIR": PLUGIN_P + "/hooks"}),
]


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i,env", GATES + [("open", None)])
def test_session_start_gate(lines, shims, tmp_path, shell, i, env):
    """Shut (Claude, or COPILOT_CLI=1 alone, ...): no output and no
    interpreter started. Open: the header, from a started interpreter."""
    need(shell)
    log = tmp_path / "log"
    e = dict(ENV, PATH=shims.path(shell, ALL), PROTON_SHIM="real", PROTON_SHIM_LOG=str(log))
    e.update(copilot_env(PLUGIN) if env is None else env)
    r = lines.hook("start", shell, b"{}", e)
    if env is None:
        assert one_header(r).startswith(th.LABEL) and log.exists()
    else:
        assert r.rc == 0 and r.out == b"" and not log.exists(), r


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("root", [str(PLUGIN), PLUGIN_P], ids=["native", "forward"])
@pytest.mark.parametrize("data", [b"{}", b"", b"\xff not json"], ids=["json", "empty", "garbage"])
def test_session_start_header(lines, shell, root, data):
    """In Copilot: hook.py's header for this OS, unchanged, whatever stdin."""
    need(shell)
    r = lines.hook("start", shell, data, copilot_env(root))
    want = th.hook.header_text(IS_WIN, PLUGIN_P, sys.version_info)
    assert one_header(r) == want
    if IS_WIN:
        assert "isn't available in Copilot CLI on Windows yet" in want
    else:
        assert "Run the reader as: bash '%s/scripts/drive.sh'" % PLUGIN_P in want


@pytest.mark.parametrize("shell", SHELLS)
def test_session_start_refused_root(lines, plugins, shell):
    need(shell)
    r = lines.hook("start", shell, b"{}", copilot_env(plugins("quote")))
    assert "no command offered: the plugin's folder path holds a quote" in one_header(r)


START_BAD = [
    ("nothing", b"", 0),
    ("garbage", b"garbage\n", 0),
    ("crash-after-header", VALID_HEADER, 1),
    ("two-headers", VALID_HEADER * 2, 0),
    ("deny-form", VALID, 0),
    ("unescaped-quote", header_bytes(' a "b" c'), 0),
    ("bad-u-escape", header_bytes(r" \u12\"34"), 0),
    ("no-terminator", VALID_HEADER[:-1], 0),
    ("blank-lines", b"\n\n", 0),
    ("nul", VALID_HEADER[:-1] + b"\0\n", 0),
    ("old-python-refusal", b"  File \"hook.py\", line 1\nSyntaxError: invalid syntax\n", 1),
]
START_GOOD = [("g-ok-%d-%s" % (i, n), header_bytes(" " + s, end)) for i, s in enumerate(G_OK) for n, end in (("lf", "\n"), ("crlf", "\r\n"))]


@pytest.fixture(scope="module")
def start_runs(lines, shims):
    jobs = {}
    for shell in SHELLS:
        for i, out, rc in START_BAD:
            e = dict(shim_env(shims, shell, "out", out, rc), **copilot_env(PLUGIN))
            jobs[("bad", i, shell)] = ("start", shell, b"{}", e, None)
        for i, out in START_GOOD:
            jobs[("good", i, shell)] = ("start", shell, b"{}", dict(shim_env(shims, shell, "out", out), **copilot_env(PLUGIN)), None)
    return lines.many(jobs)


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i", [i for i, _, _ in START_BAD])
def test_session_start_bad_output(start_runs, shell, i):
    """hook.py exits non-zero, prints nothing, or prints anything but one G
    header line: exactly one fallback header instead."""
    need(shell)
    assert one_header(start_runs[("bad", i, shell)]) == FB_TEXT


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i", [i for i, _ in START_GOOD])
def test_session_start_good_output(start_runs, shell, i):
    need(shell)
    r = start_runs[("good", i, shell)]
    assert r.rc == 0 and r.out == dict(START_GOOD)[i], r


# --- hooks.json and the launcher ------------------------------------------------------

GATE_SH = '[ "$COPILOT_CLI" = 1 ] && [ -n "$COPILOT_PLUGIN_ROOT" ] && [ -n "$COPILOT_HOOK_DIR" ] || exit 0; '
GATE_PS = "if ($env:COPILOT_CLI -ne '1' -or -not $env:COPILOT_PLUGIN_ROOT -or -not $env:COPILOT_HOOK_DIR) { exit 0 }; "
PY_ARGS = "'-3', '-I', '-S', '-X', 'utf8', \"$env:%s/scripts/hook.py\", '%s'"


def test_hooks_json():
    assert b"\r" not in HOOKS_RAW and HOOKS_RAW.endswith(b"\n")
    assert set(HOOKS["hooks"]) == {"PreToolUse", "SessionStart"}
    pre, start = HOOKS["hooks"]["PreToolUse"], HOOKS["hooks"]["SessionStart"]
    assert len(pre) == 1 and len(pre[0]["hooks"]) == 1 and len(start) == 1 and len(start[0]["hooks"]) == 1
    assert pre[0]["matcher"] == "Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit|write_bash|write_powershell"
    g = GUARD_HOOK
    assert (g["type"], g["shell"], g["onFailure"], g["timeout"]) == ("command", "bash", "block", 30)
    # Both lines start hook.py guard: bash through guard.sh, pwsh directly.
    assert g["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/scripts/guard.sh" guard || exit 2'
    ps = g["powershell"]
    assert ps.startswith("$ErrorActionPreference = 'Stop'; trap { [Console]::Error.WriteLine('proton guard: ")
    assert "Recovery.'); exit 2 }; " in ps and ps.endswith("throw 'unexpected output'")
    assert PY_ARGS % ("CLAUDE_PLUGIN_ROOT", "guard") in ps and "$s.ArgumentList.Add($a)" in ps
    assert "$s.RedirectStandardInput" not in ps and "$p.ExitCode -ne 0" in ps
    s = START_HOOK
    assert start[0]["matcher"] == "startup|resume|clear|compact"
    assert (s["type"], s["shell"], s["timeout"]) == ("command", "bash", 10) and "onFailure" not in s
    assert s["command"] == GATE_SH + "bash \"$COPILOT_PLUGIN_ROOT/scripts/guard.sh\" session-start || printf '%s\\n' '" + FB + "'"
    assert s["powershell"].startswith(GATE_PS + "$fb = '" + FB + "'; trap { $fb; exit 0 }; ")
    assert PY_ARGS % ("COPILOT_PLUGIN_ROOT", "session-start") in s["powershell"]
    assert "exit 2" not in s["command"] + s["powershell"]
    assert b'"allow"' not in HOOKS_RAW


def test_guard_sh_launch_and_fallback():
    """guard.sh starts hook.py with its own command, isolated as the pwsh
    line does, and holds the same fallback header as the hook lines."""
    text = GUARD_SH.read_text(encoding="utf-8")
    assert '"$_g_py" -I -S -X utf8 "$_g_hook" guard >"$_g_tmp"' in text
    assert '"$_g_py" -I -S -X utf8 "$_g_hook" session-start >"$_g_tmp" 2>/dev/null' in text
    assert "_g_fallback='%s'" % FB in text
    assert "\r" not in text and "jq" not in text


def _launcher_parts(text, p):
    probe = re.search(r"^%s_probe='(.*)'$" % p, text, re.M).group(1)
    loop = re.search(r"^for %s_c in (.*); do$" % p, text, re.M).group(1)
    ok = re.search(r"^%s_ok\(\) \{\n(.*?)\n\}$" % p, text, re.M | re.S).group(1)
    return probe, loop, ok.replace(p, "_x")


def test_launcher():
    """guard.sh accepts the interpreters drive.sh accepts: the same probe,
    candidates and path check; drive.sh itself is frozen."""
    d = DRIVE_SH.read_text(encoding="utf-8")
    g = GUARD_SH.read_text(encoding="utf-8")
    assert _launcher_parts(g, "_g") == _launcher_parts(d, "_d")
    assert hashlib.sha256(DRIVE_SH.read_bytes()).hexdigest() == "6c3b4b3b144b86b118a5979dcaa30d782fbb08d3a9e0f05556a30ebd0a505d44"


@pytest.mark.parametrize("modes,used", [
    case("launcher/store-then-old-then-py", {"PYTHON": "store", "PYTHON3": "py38", "PY": "real"}, "py"),
    case("launcher/python2-then-python3", {"PYTHON": "py2", "PYTHON3": "real", "PY": "store"}, "python3"),
    case("launcher/python-first", {"PYTHON": "real", "PYTHON3": "real", "PY": "real"}, "python"),
])
def test_launcher_picks(lines, shims, tmp_path, modes, used):
    """The bash line skips a Store alias, an old and a Python 2 interpreter
    and runs hook.py with the first 3.9 or later."""
    log = tmp_path / "log"
    e = dict(ENV, PATH=shims.path("bash", ALL), PROTON_SHIM_LOG=str(log), **{"PROTON_SHIM_" + k: v for k, v in modes.items()})
    r = lines.hook("guard", "bash", th.bashj("proton-drive fs list /").encode(), e)
    assert verdict(r) == "deny", r
    runs = [ln.split(" ") for ln in log.read_text(encoding="utf-8").splitlines() if "hook.py" in ln]
    assert [w[0] for w in runs] == [used], runs
