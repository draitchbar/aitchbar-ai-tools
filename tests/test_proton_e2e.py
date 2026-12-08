"""The proton plugin's hook lines end to end: the real hooks.json strings, the
bash `command` line under sh and bash and the `powershell` line under pwsh,
starting guard.sh and hook.py with the real Python or with stand-ins
(tests/proton/shim.py).

The test pyramid: hook.py's decisions are unit tested in process in
test_proton_hook.py, every case. Each line's own spelling of grammar G is
unit tested here in one shell start per line (test_g_bash, test_g_pwsh).
Through the real lines, which start a shell and up to two Pythons each (slow
under Git Bash on Windows), run only what the lines themselves do: the
framing around a G line, every failure turned into a block (exit 2) or, for
SessionStart, into exactly one fallback header, stdin passed on byte for
byte, the one header in a Claude-like and a Copilot-like environment (no
client gate), and one decision of each kind as a smoke test.
Those runs share one pool in a module fixture, and the tests read the
results."""

import base64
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

FB_TEXT = ("Proton Drive reader (proton plugin): no command offered: the proton hook cannot run here (it needs "
           "Python 3.9 or later); the proton guard refuses every shell and file-edit call. See the proton README, "
           "Prerequisites and Recovery.")
# The SessionStart line's output: one object, the same text under Copilot's
# top-level key and Claude's hookSpecificOutput (plan A1.3).
BOTH = '{"additionalContext": "%s", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "%s"}}'
BOTH_RE = re.compile(re.escape(BOTH).replace("%s", "(.*)"))
FB = json.dumps({"additionalContext": FB_TEXT, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": FB_TEXT}})
ENV = {"CLAUDE_PLUGIN_ROOT": PLUGIN_P}
# A developer's Copilot session must not leak into the runs: the Claude-like
# runs have only CLAUDE_PLUGIN_ROOT.
NO_COPILOT = {"COPILOT_CLI": None, "COPILOT_PLUGIN_ROOT": None, "COPILOT_HOOK_DIR": None}
SHELLS = ["sh", "bash", "pwsh"]
WORKERS = min(32, max(4, (os.cpu_count() or 2) * 2))
GIT_USR = Path(BASH).parent.parent / "usr" / "bin"
SYSTEM32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")


def copilot_env(root):
    """A Copilot-like environment: Copilot sets CLAUDE_PLUGIN_ROOT too, which
    the lines read."""
    return {"CLAUDE_PLUGIN_ROOT": str(root), "COPILOT_CLI": "1", "COPILOT_PLUGIN_ROOT": str(root),
            "COPILOT_HOOK_DIR": str(Path(root) / "hooks")}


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

    def __call__(self, shell, script, data=b"", env=None, cwd=None, args=()):
        f = None
        if shell == "pwsh":
            argv = [PWSH, "-NoProfile", "-NonInteractive", "-Command", script]
            if self.pybin and "PATH" not in (env or {}):
                env = dict(env or {}, PATH=str(self.pybin) + os.pathsep + os.environ.get("PATH", ""))
        else:
            exe = _msys({"sh": SH, "bash": BASH}[shell])
            argv = [exe, "-c", script] + list(args)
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


def both_body(out):
    """out is exactly one both-keys line (LF, or CRLF from pwsh's fallback)
    whose two string bodies are equal and form a G header line; the body."""
    out = out.decode("ascii")
    assert out.endswith("\n") and "\n" not in out[:-1], out
    m = BOTH_RE.fullmatch(out[:-2] if out.endswith("\r\n") else out[:-1])
    assert m and m.group(1) == m.group(2), out
    assert th.G_HEADER.fullmatch('{"additionalContext": "%s"}' % m.group(1)), out
    return m.group(1)


def one_header(r):
    """SessionStart: exit 0 and exactly one both-keys line, both values equal
    and each a G header; its text."""
    assert r.rc == 0, r
    body = both_body(r.out)
    got = json.loads(r.out)
    assert got == {"additionalContext": got["additionalContext"],
                   "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": got["additionalContext"]}}, r
    assert got["additionalContext"] == json.loads('"%s"' % body)
    return got["additionalContext"]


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


# The two implementations of the lines: guard.sh behind the bash `command`
# line, and the `powershell` line. sh runs the same `command` line as bash,
# so it gets the smoke cases only (decisions, both environments, the header).
LINE_SHELLS = ["bash", "pwsh"]


# --- grammar G as each line spells it: unit tests, one shell start each ----------

# Lines (no line end) and whether G accepts them. The framing around the
# line (line ends, NUL, exit codes, a second line) is tested through the
# real lines below.
G_DENY_CASES = ([(DENY_PREFIX + s + '"}}', True) for s in G_OK] + [(DENY_PREFIX + s + '"}}', False) for s in G_NO] + [
    (DENY_PREFIX + 'x"}}', True),
    (VALID.decode().rstrip("\n").replace('"deny"', '"allow"'), False),
    (VALID.decode()[:-2] + ', "continue": true}', False),
    (DENY_PREFIX + 'x", "updatedInput": {"command": "ls"}, "y": "' + '"}}', False),
    (json.dumps(json.loads(VALID), separators=(",", ":")), False),
    (VALID_HEADER.decode().rstrip("\n"), False),
    (DENY_PREFIX + 'a\rb"}}', False),
    ("x" + DENY_PREFIX + 'x"}}', False),
    (DENY_PREFIX + 'x"}} ', False),
])
G_HEADER_CASES = ([(HEADER_PREFIX + " " + s + '"}', True) for s in G_OK] + [(HEADER_PREFIX + " " + s + '"}', False) for s in G_NO] + [
    (HEADER_PREFIX + ' a "b" c"}', False),
    (HEADER_PREFIX + r' \u12\"34"}', False),
    (VALID.decode().rstrip("\n"), False),
    (json.dumps({"additionalContext": FB_TEXT}), True),
    (FB, False),
])


def test_g_cases_agree_with_g():
    """The cases' answers are G's (test_proton_hook's regexes)."""
    for g, cases in ((th.G_DENY, G_DENY_CASES), (th.G_HEADER, G_HEADER_CASES)):
        for line, ok in cases:
            assert bool(g.fullmatch(line)) == ok, line


def _sh_line(text, pattern):
    m = re.search(pattern, text, re.M)
    assert m, pattern
    return m.group(0)


def test_g_bash(run, tmp_path):
    """guard.sh's own G regexes and printable check (copied from its text),
    in one bash: they accept exactly the lines G accepts."""
    text = GUARD_SH.read_text(encoding="utf-8")
    cond = re.search(r"^\[\[ (.*) \]\] \|\| _g_fail \"the proton hook's output is not one valid line\"$", text, re.M).group(1)
    script = "\n".join([
        _sh_line(text, r"^_g_s='.*'$"),
        _sh_line(text, r"^  _g_re='\^\\\{\"hookSpecificOutput\".*$").strip(), "g_deny=$_g_re",
        _sh_line(text, r"^  _g_re='\^\\\{\"additionalContext\".*$").strip(), "g_head=$_g_re",
        "LC_ALL=C",
        'if [ "$1" = guard ]; then _g_re=$g_deny; else _g_re=$g_head; fi',
        'while IFS= read -r -d "" _g_line; do if [[ %s ]]; then printf 1; else printf 0; fi; done < "$2"' % cond,
    ])
    for which, cases in (("guard", G_DENY_CASES), ("start", G_HEADER_CASES)):
        f = tmp_path / which
        f.write_bytes(b"".join(line.encode("utf-8") + b"\0" for line, _ in cases))
        r = run(["bash", "-c", script, "_", which, posix(f)])
        assert r.rc == 0 and r.err == b"", r
        assert r.out.decode() == "".join("1" if ok else "0" for _, ok in cases), (which, r)


def test_g_pwsh(tmp_path):
    """Each pwsh line's own $g (copied from hooks.json), matched as the line
    matches it (Latin-1 text, -cmatch), in one pwsh: the same answers."""
    need_pwsh()
    script = []
    for which, cases in (("guard", G_DENY_CASES), ("start", G_HEADER_CASES)):
        g = re.search(r"\$g = '((?:[^']|'')*)';", LINES[which]["powershell"]).group(0)
        f = tmp_path / which
        f.write_text("\n".join(base64.b64encode(line.encode("utf-8")).decode() for line, _ in cases) + "\n", encoding="ascii")
        script.append("%s $r = foreach ($b in Get-Content -LiteralPath '%s') { $l = [System.Text.Encoding]::GetEncoding(28591)."
                      "GetString([Convert]::FromBase64String($b)); if ($l -cmatch $g) { '1' } else { '0' } }; "
                      "[Console]::Out.WriteLine($r -join '')" % (g, str(f).replace("'", "''")))
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", "; ".join(script)], capture_output=True, timeout=120)
    assert r.returncode == 0 and r.stderr == b"", r
    want = ["".join("1" if ok else "0" for _, ok in c) for c in (G_DENY_CASES, G_HEADER_CASES)]
    assert r.stdout.decode().split() == want


# --- the real lines, with stand-ins: one pool of runs for the module ---------------

def shim_env(shims, shell, mode, out=b"", rc=0, **extra):
    e = dict(ENV, PATH=shims.path(shell, ALL), PROTON_SHIM=mode, PROTON_SHIM_OUT=out.hex(), PROTON_SHIM_RC=str(rc))
    e.update(extra)
    return e


# Exit 0 (or not) with stdout the guard lines must refuse (exit 2, nothing
# printed): the framing around one G line, and one line G rejects.
BAD_OUT = [
    ("garbage", b"garbage\n", 0),
    ("two-denies", VALID * 2, 0),
    ("allow", VALID.replace(b'"deny"', b'"allow"'), 0),
    ("header-form", VALID_HEADER, 0),
    ("g-no-quote", deny_bytes('"'), 0),
    ("nul-after", VALID + b"\0", 0),
    ("blank-lines", b"\n\n", 0),
    ("extra-blank-line", VALID + b"\n", 0),
    ("no-terminator", VALID[:-1], 0),
    ("cr-terminator", VALID[:-1] + b"\r", 0),
    ("cr-cr-lf", VALID[:-1] + b"\r\r\n", 0),
    ("valid-exit-1", VALID, 1),
]
# Every escape json.dumps writes, ending in LF or CRLF: passed on byte for byte.
G_ALL = "".join(G_OK)
GOOD_OUT = [("lf", deny_bytes(G_ALL)), ("crlf", deny_bytes(G_ALL, "\r\n"))]

START_BAD = [
    ("nothing", b"", 0),
    ("garbage", b"garbage\n", 0),
    ("crash-after-header", VALID_HEADER, 1),
    ("two-headers", VALID_HEADER * 2, 0),
    ("deny-form", VALID, 0),
    ("no-terminator", VALID_HEADER[:-1], 0),
    ("nul", VALID_HEADER[:-1] + b"\0\n", 0),
]
START_GOOD = [("lf", header_bytes(" " + G_ALL)), ("crlf", header_bytes(" " + G_ALL, "\r\n"))]

# Failures of the interpreter or hook.py: (id, stand-in names, mode, plugin
# copy, shells). The bash line's probe skipping a Store alias, Python 2 or
# 3.8 is test_launcher_picks; the pwsh line has no probe, so they are here.
# No bash: Linux only, as Git's launcher, which starts the line on Windows,
# puts /usr/bin on PATH.
FAIL = [
    ("no-bash", ALL, "real", "copy", () if IS_WIN else ("sh",)),
    ("no-guard-sh", ALL, "real", "noguard", ("bash",)),
    ("no-python", (), "real", "copy", LINE_SHELLS),
    ("py-no-runtime", ("py",), "noruntime", "copy", ("pwsh",)),
    ("python-3.8", ALL, "py38", "copy", LINE_SHELLS),
    ("store-alias", ALL, "store", "copy", ("pwsh",)),
    ("python-2", ALL, "py2", "copy", ("pwsh",)),
    ("hook-missing", ALL, "real", "nohook", LINE_SHELLS),
    ("hook-syntax-error", ALL, "real", "syntax", LINE_SHELLS),
    ("hook-crash", ALL, "real", "crash", ("bash",)),
    ("hook-exception", ALL, "real", "exception", ("pwsh",)),
]


def _fail_env(shims, plugins, shell, row, which):
    i, names, mode, variant, _ = row
    root = plugins(variant)
    e = {"PATH": shims.path(shell, names, bash=i != "no-bash"), "PROTON_SHIM": mode}
    e.update(copilot_env(root) if which == "start" else {"CLAUDE_PLUGIN_ROOT": posix(root)})
    return e


# hook.py's decisions are test_proton_hook's, in process; through the real
# lines, one of each kind, in every shell: passed on byte for byte.
def _fixture(name):
    return (th.CLIENTS / name).read_bytes()


SMOKE = [
    ("pass-fixture", _fixture("claude-bash.json")),
    ("pass-patch-fixture", _fixture("copilot-apply_patch.json")),
    ("deny-cli", json.dumps(th.claude("Bash", {"command": "proton-drive fs list /"})).encode()),
    ("deny-spelling-non-ascii", json.dumps(th.copilot("powershell", {"command": "proton–drive fs list /"}),
                                           ensure_ascii=False).encode()),
    ("deny-write", json.dumps(th.copilot("create", {"path": "/home/u/x.ps1", "file_text": "proton-drive fs trash /x"})).encode()),
    ("deny-shell-input", json.dumps(th.copilot("write_bash", {"shellId": "s1", "input": "proton-drive fs list /\n"})).encode()),
    ("deny-unknown-name", json.dumps(th.claude("Read", {"file_path": "/home/u/a.txt"})).encode()),
    ("deny-malformed", th.RAW[0][1]),
]

# stdin reaches hook.py byte for byte.
STDIN = [
    ("large", b'{"tool_name":"Bash","tool_input":{"command":"' + b"x" * 1000000 + b'"}}'),
    ("non-ascii", "{\"c\": \"Ærø ✓ ‘x’\"}".encode()),
    ("crlf", b"a\r\nb\r\n\r\n"),
    ("nul", b"a\0b\0"),
]

# Run from a folder named Proton Drive or proton-drive-notes: ordinary calls
# pass; a non-Markdown write is denied only under proton-drive-notes.
CWDS = ["Proton Drive", "proton-drive-notes"]
CWD_FIXTURES = ["claude-bash.json", "copilot-create.json"]

# No client gate: the same header in a Claude-like environment (only
# CLAUDE_PLUGIN_ROOT) and a Copilot-like one.
CLIENT_ENVS = [("claude", ENV), ("copilot", copilot_env(PLUGIN_P))]
# A Copilot that sets only its own variables: the lines read CLAUDE_PLUGIN_ROOT
# alone, so this gets the fallback, never an error.
COPILOT_ONLY = dict(copilot_env(PLUGIN_P), CLAUDE_PLUGIN_ROOT=None)

ROOTS = [("native", str(PLUGIN)), ("forward", PLUGIN_P)]

LAUNCHER = [
    case("launcher/store-then-old-then-py", {"PYTHON": "store", "PYTHON3": "py38", "PY": "real"}, "py"),
    case("launcher/python2-then-python3", {"PYTHON": "py2", "PYTHON3": "real", "PY": "store"}, "python3"),
    case("launcher/python-first", {"PYTHON": "real", "PYTHON3": "real", "PY": "real"}, "python"),
]


def _jobs(shims, plugins, d):
    """Every run of the lines in this module: {key: (which, shell, data, env, cwd)}."""
    jobs = {}
    ls = th.bashj("ls").encode()
    for shell in LINE_SHELLS:
        for i, out, rc in BAD_OUT:
            jobs[("bad", i, shell)] = ("guard", shell, ls, shim_env(shims, shell, "out", out, rc), None)
        for i, out in GOOD_OUT:
            jobs[("good", i, shell)] = ("guard", shell, ls, shim_env(shims, shell, "out", out), None)
        for i, out, rc in START_BAD:
            jobs[("start-bad", i, shell)] = ("start", shell, b"{}", dict(shim_env(shims, shell, "out", out, rc), **copilot_env(PLUGIN)), None)
        for i, out in START_GOOD:
            jobs[("start-good", i, shell)] = ("start", shell, b"{}", dict(shim_env(shims, shell, "out", out), **copilot_env(PLUGIN)), None)
        for i, data in STDIN:
            f = d / ("stdin-%s-%s" % (i, shell))
            jobs[("stdin", i, shell)] = ("guard", shell, data, shim_env(shims, shell, "stdin", PROTON_SHIM_STDIN=str(f)), None)
        for cwd in CWDS:
            c = d / shell / cwd
            c.mkdir(parents=True)
            for n in CWD_FIXTURES:
                obj = json.loads(_fixture(n))
                obj["cwd"] = posix(c)
                jobs[("cwd", cwd, n, shell)] = ("guard", shell, json.dumps(obj).encode(), ENV, str(c))
        jobs[("refused-root", shell)] = ("start", shell, b"{}", copilot_env(plugins("quote")), None)
    for row in FAIL:
        for shell in row[4]:
            for which, data in (("guard", ls), ("start", b"{}")):
                jobs[("fail", row[0], shell, which)] = (which, shell, data, _fail_env(shims, plugins, shell, row, which), None)
    for shell in SHELLS:
        for i, data in SMOKE:
            jobs[("smoke", i, shell)] = ("guard", shell, data, ENV, None)
        for i, env in CLIENT_ENVS:
            e = dict(env, PATH=shims.path(shell, ALL), PROTON_SHIM="real", PROTON_SHIM_LOG=str(d / ("client-%s-%s" % (i, shell))))
            jobs[("client", i, shell)] = ("start", shell, b"{}", e, None)
        jobs[("copilot-only", shell)] = ("start", shell, b"{}", dict(COPILOT_ONLY, PATH=shims.path(shell, ALL), PROTON_SHIM="real"), None)
        for i, root in ROOTS:
            if shell in LINE_SHELLS or i == "forward":
                jobs[("header", i, shell)] = ("start", shell, b"\xff not json", copilot_env(root), None)
    for p in LAUNCHER:
        modes, used = p.values
        e = dict(ENV, PATH=shims.path("bash", ALL), PROTON_SHIM_LOG=str(d / ("launcher-" + used)),
                 **{"PROTON_SHIM_" + k: v for k, v in modes.items()})
        jobs[("launcher", used)] = ("guard", "bash", th.bashj("proton-drive fs list /").encode(), e, None)
    return jobs


@pytest.fixture(scope="module")
def runs(lines, shims, plugins, tmp_path_factory):
    """Every run in one pool, as each starts a shell and up to two Pythons;
    the tests read the results (and the files the runs left in runs.dir)."""
    d = tmp_path_factory.mktemp("runs")
    out = lines.many(_jobs(shims, plugins, d))
    out["dir"] = d
    return out


@pytest.mark.parametrize("shell", LINE_SHELLS)
@pytest.mark.parametrize("i", [i for i, _, _ in BAD_OUT])
def test_bad_stdout_blocks(runs, shell, i):
    """A hook.py that exits 0 (or not) with anything but nothing or one G
    line: the line blocks and prints nothing (test_hook_e2e)."""
    need(shell)
    r = runs[("bad", i, shell)]
    assert r.rc == 2 and r.out == b"", r
    assert b"proton guard: " in r.err


@pytest.mark.parametrize("shell", LINE_SHELLS)
@pytest.mark.parametrize("i", [i for i, _ in GOOD_OUT])
def test_good_stdout_passes_unchanged(runs, shell, i):
    need(shell)
    r = runs[("good", i, shell)]
    assert r.rc == 0 and r.out == dict(GOOD_OUT)[i], r


@pytest.mark.parametrize("row,shell", [pytest.param(r, s, id="%s-%s" % (r[0], s)) for r in FAIL for s in r[4]])
def test_failure_blocks(runs, row, shell):
    """No bash, no guard.sh, no usable Python, a broken hook.py: exit 2 and
    nothing on stdout (test_hook_e2e). The one deny: the pwsh line has no
    probe, so a 3.8 py -3 runs hook.py, which refuses everything itself."""
    need(shell)
    r = runs[("fail", row[0], shell, "guard")]
    if row[0] == "python-3.8" and shell == "pwsh":
        assert verdict(r) == "deny" and b"needs Python 3.9 or later and runs on 3.8" in r.out, r
        return
    assert verdict(r) == "block", r
    if row[0] not in ("no-bash", "no-guard-sh"):
        assert b"proton guard: " in r.err, r


@pytest.mark.parametrize("row,shell", [pytest.param(r, s, id="%s-%s" % (r[0], s)) for r in FAIL for s in r[4]])
def test_failure_session_start_fallback(runs, row, shell):
    """The same failures at session start: exactly one fallback header
    (test_session_start); old Python on the pwsh line: hook.py's own."""
    need(shell)
    text = one_header(runs[("fail", row[0], shell, "start")])
    if row[0] == "python-3.8" and shell == "pwsh":
        assert "no command offered: the proton hook's Python is 3.8" in text
    else:
        assert text == FB_TEXT


@pytest.mark.parametrize("args", [(), ("session-start", "x")])
def test_guard_sh_usage(run, args):
    r = run(["bash", posix(GUARD_SH)] + list(args), env=ENV, input=th.bashj("ls"))
    assert r.rc == 2 and r.out == b"" and b"usage: guard.sh guard|session-start" in r.err, r


@pytest.mark.parametrize("shell", LINE_SHELLS)
@pytest.mark.parametrize("i,data", [pytest.param(i, d, id=i) for i, d in STDIN])
def test_stdin_passes_through(runs, shell, i, data):
    need(shell)
    f = runs["dir"] / ("stdin-%s-%s" % (i, shell))
    assert verdict(runs[("stdin", i, shell)]) == "pass" and f.read_bytes() == data


def expected(data):
    reason = th.hook.decide(data)
    return b"" if reason is None else th.hook.deny_line(reason).encode("ascii")


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("i,data", [pytest.param(i, d, id=i) for i, d in SMOKE])
def test_decision_passed_on(runs, shell, i, data):
    """One decision of each kind through the real lines: the same answer as
    hook.py in process, byte for byte."""
    need(shell)
    r = runs[("smoke", i, shell)]
    assert verdict(r) == i.split("-")[0] and r.rc == 0 and r.out == expected(data), r


@pytest.mark.parametrize("shell", LINE_SHELLS)
@pytest.mark.parametrize("cwd", CWDS)
def test_proton_cwd(runs, shell, cwd):
    need(shell)
    for n in CWD_FIXTURES:
        want = "deny" if cwd == "proton-drive-notes" and "create" in n else "pass"
        assert verdict(runs[("cwd", cwd, n, shell)]) == want, n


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


# Each spelling in its own (sub)shell of one shell process, its marker named
# in PROTON_MARK.
_SPELL_BASH = ('mapfile -d "" -t a < "$1"; for i in "${!a[@]}"; do export PROTON_MARK="$2/mark$i"; '
               '( eval "${a[$i]}" ) </dev/null >/dev/null 2>&1; done; exit 0')
_SPELL_PWSH = ("$ErrorActionPreference = 'Continue'; $i = 0; foreach ($c in [IO.File]::ReadAllText($env:PROTON_SPELLINGS).Split([char]0)) "
               "{ if ($c) { $env:PROTON_MARK = Join-Path $env:PROTON_MARKS ('mark' + $i); "
               "try { $null = Invoke-Expression $c 2>&1 } catch { } }; $i++ }; exit 0")


@pytest.mark.parametrize("shell", ["bash", "pwsh"])
def test_spellings(lines, shims, fake_cli, tmp_path, shell):
    """Each spelling of the CLI, run in the real shell against an isolated
    fake that leaves a marker: enough of them run it, and every one that does
    is denied for both clients' payloads (in process: the lines pass hook.py's
    decisions on, test_decision_passed_on) (test_spellings)."""
    need(shell)
    path = os.pathsep.join([fake_cli, SYSTEM32] if IS_WIN and shell == "pwsh" else [fake_cli, shims.path("bash")])
    f = tmp_path / "spellings"
    f.write_bytes(b"".join(c.encode("utf-8") + b"\0" for c in th.SPELLINGS))
    marks = tmp_path / "marks"
    marks.mkdir()
    if shell == "bash":
        r = lines("bash", _SPELL_BASH, env={"PATH": path}, args=("_", posix(f), posix(marks)))
    else:
        r = lines("pwsh", _SPELL_PWSH, env={"PATH": path, "PROTON_SPELLINGS": str(f), "PROTON_MARKS": str(marks)})
    assert r.rc == 0, r
    ran = [c for n, c in enumerate(th.SPELLINGS) if (marks / ("mark%d" % n)).exists()]
    assert len(ran) >= 5, ran
    tools = ("Bash", "bash") if shell == "bash" else ("PowerShell", "powershell")
    for c in ran:
        for t in tools:
            p = th.claude(t, {"command": c}) if t[0].isupper() else th.copilot(t, {"command": c})
            assert th.guard(p) == "deny", (c, t)


# --- SessionStart -------------------------------------------------------------------

@pytest.mark.parametrize("i,shell", [pytest.param(i, s, id="%s-%s" % (i, s)) for i, _ in CLIENT_ENVS for s in SHELLS])
def test_session_start_both_clients(runs, i, shell):
    """No client gate: in a Claude-like and a Copilot-like environment, one
    both-keys header, hook.py's text for this root, from a started
    interpreter."""
    need(shell)
    r = runs[("client", i, shell)]
    assert one_header(r) == th.hook.header_text(IS_WIN, PLUGIN_P, sys.version_info)
    assert (runs["dir"] / ("client-%s-%s" % (i, shell))).exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_session_start_copilot_without_claude_root(runs, shell):
    """Only the COPILOT_* variables, CLAUDE_PLUGIN_ROOT unset (what the gate
    used to shield): exactly one header, the both-keys fallback, exit 0."""
    need(shell)
    r = runs[("copilot-only", shell)]
    assert one_header(r) == FB_TEXT
    assert r.out.replace(b"\r\n", b"\n") == (FB + "\n").encode(), r


@pytest.mark.parametrize("root,shell", [pytest.param(i, s, id="%s-%s" % (i, s))
                                        for i, _ in ROOTS for s in SHELLS if s in LINE_SHELLS or i == "forward"])
def test_session_start_header(runs, root, shell):
    """hook.py's header for this OS, unchanged, whatever stdin."""
    need(shell)
    want = th.hook.header_text(IS_WIN, PLUGIN_P, sys.version_info)
    assert one_header(runs[("header", root, shell)]) == want
    assert "Run the reader from bash as: bash '%s/scripts/drive.sh'" % PLUGIN_P in want
    assert ("PowerShell: no command offered" in want) == IS_WIN


@pytest.mark.parametrize("shell", LINE_SHELLS)
def test_session_start_refused_root(runs, shell):
    need(shell)
    assert "no command offered: the plugin's folder path holds a quote" in one_header(runs[("refused-root", shell)])


@pytest.mark.parametrize("shell", LINE_SHELLS)
@pytest.mark.parametrize("i", [i for i, _, _ in START_BAD])
def test_session_start_bad_output(runs, shell, i):
    """hook.py exits non-zero, prints nothing, or prints anything but one G
    header line: exactly one fallback header instead."""
    need(shell)
    assert one_header(runs[("start-bad", i, shell)]) == FB_TEXT


@pytest.mark.parametrize("shell", LINE_SHELLS)
@pytest.mark.parametrize("i", [i for i, _ in START_GOOD])
def test_session_start_good_output(runs, shell, i):
    need(shell)
    r = runs[("start-good", i, shell)]
    body = th.LABEL + " " + G_ALL
    assert r.rc == 0 and r.out == (BOTH % (body, body) + "\n").encode(), r


# --- hooks.json and the launcher ------------------------------------------------------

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
    # No client gate; the root from CLAUDE_PLUGIN_ROOT, which both clients set.
    assert s["command"] == "bash \"${CLAUDE_PLUGIN_ROOT}/scripts/guard.sh\" session-start || printf '%s\\n' '" + FB + "'"
    assert s["powershell"].startswith("$fb = '" + FB + "'; trap { $fb; exit 0 }; ")
    assert PY_ARGS % ("CLAUDE_PLUGIN_ROOT", "session-start") in s["powershell"]
    assert "COPILOT" not in s["command"] + s["powershell"]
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




@pytest.mark.parametrize("modes,used", LAUNCHER)
def test_launcher_picks(runs, modes, used):
    """The bash line skips a Store alias, an old and a Python 2 interpreter
    and runs hook.py with the first 3.9 or later."""
    assert verdict(runs[("launcher", used)]) == "deny"
    log = runs["dir"] / ("launcher-" + used)
    starts = [ln.split(" ") for ln in log.read_text(encoding="utf-8").splitlines() if "hook.py" in ln]
    assert [w[0] for w in starts] == [used], starts
