"""The onenote plugin's session header (plugins/onenote/scripts/session_start.py)
and its hook lines (plugins/onenote/hooks/hooks.json), plus the reader's
direct launch and the quoting matrix (plan 3.6).

session_start.py is unit tested in process. The real hooks.json strings run
under sh, bash and pwsh with stand-in interpreters (tests/onenote/shim.py)
in a Claude-like and a Copilot-like
environment: one both-keys header, or, on any failure, nothing and exit 0
(the header is fail-open)."""

import argparse
import ast
import hashlib
import importlib.util
import itertools
import json
import os
import re
import shutil
import subprocess
import sys

import pytest
from pathlib import Path

from conftest import BASH, IS_WIN, REPO, SH, Result, _env, posix
from conftest import pwsh as need_pwsh

PLUGIN = REPO / "plugins" / "onenote"
PLUGIN_P = posix(PLUGIN)
SCRIPTS = PLUGIN / "scripts"
START = SCRIPTS / "session_start.py"
HOOKS_FILE = PLUGIN / "hooks" / "hooks.json"
HOOKS_RAW = HOOKS_FILE.read_bytes()
HOOKS = json.loads(HOOKS_RAW.decode("utf-8"))
HOOK = HOOKS["hooks"]["SessionStart"][0]["hooks"][0]
ECHO = REPO / "tests" / "onenote" / "argv_echo.py"
SHIM = REPO / "tests" / "onenote" / "shim.py"
PWSH = shutil.which("pwsh")

_spec = importlib.util.spec_from_file_location("onenote_session_start", str(START))
ss = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ss)

SHELLS = ["sh", "bash", "pwsh"]
ALL = ("python", "python3", "py")
OK = (3, 12)

LINUX_ROOT = "/home/u/.claude/plugins/cache/m/onenote/1.0.0"
WIN_ROOT = "C:/Users/u/.claude/plugins/cache/m/onenote/1.0.0"
REFUSED = "OneNote reader (onenote plugin): no command offered: %s. Don't run the reader in this session; " \
          "see the onenote README \"Session header\"."


def need(shell):
    if shell == "pwsh":
        need_pwsh()


def win_py():
    """The py launcher on Windows. Missing: a failure in CI (plan 3.6: the
    PowerShell line's py -3 is tested there, never dropped), else None."""
    p = shutil.which("py")
    if not p and "CI" in os.environ:
        pytest.fail("py not found on PATH in CI on Windows")
    return p


# --- header_text, header_line, main --------------------------------------------------

def test_header_linux():
    assert ss.header_text(False, LINUX_ROOT, OK) == "\n".join([
        "OneNote reader (onenote plugin):",
        "Load the onenote:reader skill before the first reader call; it says how to use the lines below.",
        "Run the reader from bash as: bash '%s/scripts/onenote.sh'" % LINUX_ROOT,
        "The skill writes this call as {onenote}.",
        "Quoting: bash; write the command word and --option names bare, put every value in single quotes, and write a ' "
        "inside one as '\\''.",
        "Sign-in in the user's own terminal: the bash line above, in bash.",
    ])


def test_header_windows():
    assert ss.header_text(True, WIN_ROOT, OK) == "\n".join([
        "OneNote reader (onenote plugin):",
        "Load the onenote:reader skill before the first reader call; it says how to use the lines below.",
        "Run the reader from bash as: bash '%s/scripts/onenote.sh'" % WIN_ROOT,
        "That line is for a bash tool (Claude Code's Bash tool, Git Bash); never run it from PowerShell.",
        "The skill writes this call as {onenote}.",
        "Quoting: bash; write the command word and --option names bare, put every value in single quotes, and write a ' "
        "inside one as '\\''.",
        "Run the reader from PowerShell as: py -3 -I -S -X utf8 '%s/scripts/onenote.py'" % WIN_ROOT,
        "That line is for PowerShell 7.3 or later (Copilot CLI's shell, Claude Code's PowerShell tool); never run it "
        "from bash or cmd.exe. Before the first call in a session, check the shell as the skill says.",
        "Quoting: PowerShell; write the command word and --option names bare, put every value in single quotes, double "
        "every ' inside one (also "
        "\u2018 \u2019 \u201a \u201b), and write an empty argument as ''.",
        "Sign-in in the user's own terminal: the PowerShell line above, in PowerShell 7 (never cmd.exe).",
    ])


def test_header_constants():
    assert ss.LABEL == "OneNote reader (onenote plugin):" and ss.README_SECTION == "Session header"


QUOTE = "the plugin's folder path holds a quote or a control character"
DRIVE = "the plugin's folder isn't on a drive-letter path"
REFUSALS = [
    ("/home/u/it's/onenote", False, QUOTE),
    ('/home/u/a"b/onenote', False, QUOTE),
    ("/home/u/it\u2019s/onenote", False, QUOTE),
    ("/home/u/\u201cx\u201d/onenote", False, QUOTE),
    ("/home/u/a\tb/onenote", False, QUOTE),
    ("/home/u/a\nb/onenote", False, QUOTE),
    ("C:/Users/it's/onenote", True, QUOTE),
    ("C:/Users/\u2018x/onenote", True, QUOTE),
    ("//server/share/onenote", True, DRIVE),
    ("/c/Users/u/onenote", True, DRIVE),
]


@pytest.mark.parametrize("root,windows,reason", REFUSALS)
def test_header_refused_root(root, windows, reason):
    assert ss.header_text(windows, root, OK) == REFUSED % reason


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("version", [(3, 8), (3, 4, 10, "final", 0)])
def test_header_old_python(windows, version):
    root = WIN_ROOT if windows else LINUX_ROOT
    assert ss.header_text(windows, root, version) == REFUSED % (
        "the onenote hook's Python is %d.%d and it needs 3.9 or later" % tuple(version[:2]))


def test_header_version_boundary():
    assert "no command offered" not in ss.header_text(False, LINUX_ROOT, (3, 9))


def test_header_line():
    text = ss.header_text(True, WIN_ROOT, OK)
    line = ss.header_line(text)
    assert line.endswith("\n") and "\n" not in line[:-1] and line.isascii()
    assert line.startswith('{"additionalContext": "OneNote reader (onenote plugin):\\n')
    assert json.loads(line) == {"additionalContext": text,
                                "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}


def test_plugin_root():
    assert ss.plugin_root(str(START)) == PLUGIN_P


class _Stdout:
    def __init__(self):
        import io
        self.buffer = io.BytesIO()


class _Stdin:
    """stdin as a client may leave it; reading it fails the test."""
    def __init__(self, data):
        import io
        self.buffer = io.BytesIO(data)

    def read(self, *a):
        raise AssertionError("session_start.py read stdin")


@pytest.mark.parametrize("data", [b"", b"{not json", b"\xff\xfe\x00binary", b'{"source": "startup"}'])
def test_main_ignores_stdin(monkeypatch, data):
    """Empty, malformed or binary stdin: the header, and stdin isn't read."""
    out = _Stdout()
    stdin = _Stdin(data)
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stdin", stdin)
    assert ss.main(["session_start.py"]) == 0
    assert stdin.buffer.tell() == 0
    want = ss.header_line(ss.header_text(IS_WIN, PLUGIN_P, sys.version_info)).encode("ascii")
    assert out.buffer.getvalue() == want


def test_old_syntax():
    """Partial check that an old Python parses the file: no f-strings, walrus
    or positional-only parameters (ast at 3.7, the lowest it checks, plus a
    text check for f-strings)."""
    text = START.read_text(encoding="utf-8")
    ast.parse(text, feature_version=(3, 7))
    assert not re.search(r"""(?<![A-Za-z0-9_])[fF][rR]?["']|(?<![A-Za-z0-9_])[rR][fF]["']""", text)
    assert ":=" not in text and not re.search(r"def \w+\([^)]*/[,)]", text)
    assert "stdin" not in text.split('"""', 2)[2]


def test_lf():
    for f in (START, HOOKS_FILE, ECHO):
        assert b"\r" not in f.read_bytes(), f


# --- hooks.json -------------------------------------------------------------------------

def test_hooks_json():
    assert b"\r" not in HOOKS_RAW and HOOKS_RAW.endswith(b"\n")
    assert set(HOOKS) == {"hooks"} and set(HOOKS["hooks"]) == {"SessionStart"}
    start = HOOKS["hooks"]["SessionStart"]
    assert len(start) == 1 and len(start[0]["hooks"]) == 1
    assert start[0]["matcher"] == "startup|resume|clear|compact"
    assert set(HOOK) == {"type", "shell", "timeout", "command", "powershell"}
    assert (HOOK["type"], HOOK["shell"], HOOK["timeout"]) == ("command", "bash", 10)
    c, p = HOOK["command"], HOOK["powershell"]
    assert c == "[ -n \"${CLAUDE_PLUGIN_ROOT}\" ] || exit 0; for c in python python3 'py -3'; do " \
        "o=$($c -I -S -X utf8 \"${CLAUDE_PLUGIN_ROOT}/scripts/session_start.py\" 2>/dev/null) && " \
        "{ printf '%s\\n' \"$o\"; break; }; done; exit 0"
    assert "'-3', '-I', '-S', '-X', 'utf8', \"$env:CLAUDE_PLUGIN_ROOT/scripts/session_start.py\"" in p
    assert p.startswith("trap { exit 0 }; ") and p.endswith("; exit 0")
    assert "[Console]::Out.Write($o)" in p and "$p.ExitCode -eq 0" in p
    for line in (c, p):
        assert "COPILOT" not in line and "exit 2" not in line
        assert re.sub(r"(\$\{?|\$env:)CLAUDE_PLUGIN_ROOT\}?", "", line).find("ROOT") == -1
    assert b'"allow"' not in HOOKS_RAW and b"PreToolUse" not in HOOKS_RAW


# --- the real lines, with stand-ins ---------------------------------------------------------

# A developer's Copilot session must not leak into the runs: the Claude-like
# runs have only CLAUDE_PLUGIN_ROOT.
NO_COPILOT = {"COPILOT_CLI": None, "COPILOT_PLUGIN_ROOT": None, "COPILOT_HOOK_DIR": None}
GIT_USR = Path(BASH).parent.parent / "usr" / "bin"
SYSTEM32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
# On Windows, Git Bash started from a native program parses its own command
# line (conftest.py); sh or bash and their arguments go through a
# NUL-separated file instead, read by this driver, started by Git's launcher
# (BASH) as the clients start hooks.
_DRIVER = 'mapfile -d "" -t a < "$1"; exec "${a[@]}"\n'
_seq = itertools.count()


def copilot_env(root):
    """A Copilot-like environment: Copilot sets CLAUDE_PLUGIN_ROOT too."""
    return {"CLAUDE_PLUGIN_ROOT": str(root), "COPILOT_CLI": "1", "COPILOT_PLUGIN_ROOT": str(root),
            "COPILOT_HOOK_DIR": str(Path(root) / "hooks")}


class Lines:
    """Runs a hook line in sh, bash or pwsh."""

    def __init__(self, d):
        self.d = d
        self.driver = d / "driver.sh"
        self.driver.write_bytes(_DRIVER.encode())

    def __call__(self, shell, script, data=b"", env=None):
        f = None
        if shell == "pwsh":
            argv = [PWSH, "-NoProfile", "-NonInteractive", "-Command", script]
        else:
            exe = {"sh": SH, "bash": BASH}[shell]
            u = GIT_USR / Path(exe).name
            if IS_WIN and u.is_file():
                exe = str(u)
            argv = [exe, "-c", script]
            if IS_WIN:
                f = self.d / ("a%d" % next(_seq))
                f.write_bytes(b"".join(a.encode("utf-8") + b"\0" for a in [posix(exe)] + argv[1:]))
                argv = [BASH, posix(self.driver), posix(f)]
        e = dict(NO_COPILOT)
        e.update(env or {})
        try:
            r = subprocess.run(argv, input=data, capture_output=True, env=_env(e), timeout=120)
        finally:
            if f is not None and f.exists():
                f.unlink()
        return Result(r.returncode, r.stdout, r.stderr)


class Shims:
    """Folders of stand-in interpreters (tests/onenote/shim.py) and PATHs
    with no real Python."""

    def __init__(self, d):
        self.d = d
        self.dirs = {}
        if not IS_WIN:
            self.tools = d / "tools"
            self.tools.mkdir()
            for b in ("sh", "mkdir"):
                os.symlink(shutil.which(b), str(self.tools / b))

    def dir(self, names, shell):
        """Wrappers under these names: sh scripts, or py.cmd for pwsh on
        Windows."""
        win = IS_WIN and shell == "pwsh"
        key = (tuple(names), win)
        if key not in self.dirs:
            d = self.d / ("py%d" % len(self.dirs))
            d.mkdir()
            for n in names:
                if win:
                    (d / (n + ".cmd")).write_bytes(('@"%s" -I -S "%s" "%%~f0" %%*\r\n' % (sys.executable, SHIM)).encode())
                else:
                    (d / n).write_bytes(("#!/bin/sh\nexec '%s' -I -S '%s' \"$0\" \"$@\"\n"
                                         % (posix(sys.executable), posix(SHIM))).encode())
                    os.chmod(str(d / n), 0o755)
            self.dirs[key] = str(d)
        return self.dirs[key]

    def path(self, shell, names=()):
        parts = [self.dir(names, shell)] if names else []
        if IS_WIN:
            # Never System32 for sh or bash: it holds WSL's bash.exe.
            parts.append(SYSTEM32 if shell == "pwsh" else str(GIT_USR))
        else:
            parts.append(str(self.tools))
        return os.pathsep.join(parts)


@pytest.fixture(scope="module")
def lines(tmp_path_factory):
    return Lines(tmp_path_factory.mktemp("lines"))


@pytest.fixture(scope="module")
def shims(tmp_path_factory):
    return Shims(tmp_path_factory.mktemp("shims"))


@pytest.fixture(scope="module")
def plugins(tmp_path_factory):
    """plugins(name): a copy of the plugin's hook files; "copy" as is,
    "missing" without session_start.py, "raises" with a main that raises."""
    base = tmp_path_factory.mktemp("plugins")
    made = {}

    def get(name):
        if name not in made:
            root = base / name / "onenote"
            (root / "scripts").mkdir(parents=True)
            (root / "hooks").mkdir()
            shutil.copyfile(str(HOOKS_FILE), str(root / "hooks" / "hooks.json"))
            text = START.read_text(encoding="utf-8")
            if name == "raises":
                text = text.replace("def main(argv):\n", "def main(argv):\n    raise RuntimeError('a bug')\n", 1)
            if name != "missing":
                (root / "scripts" / "session_start.py").write_bytes(text.encode("utf-8"))
            made[name] = root
        return made[name]
    return get


def run_hook(lines, shell, env, data=b'{"source": "startup"}'):
    return lines(shell, HOOK["powershell" if shell == "pwsh" else "command"], data, env)


def header_of(r):
    """Exit 0 and exactly one both-keys line (LF, raw), both values equal;
    its text."""
    assert r.rc == 0, r
    out = r.out.decode("ascii")
    assert out.endswith("\n") and "\n" not in out[:-1] and "\r" not in out, r
    got = json.loads(out)
    t = got["additionalContext"]
    assert got == {"additionalContext": t, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": t}}
    assert out == ss.header_line(t)
    return t


def silent(r):
    assert r.rc == 0 and r.out == b"", r


def env_for(shims, shell, root, client="claude", names=ALL, shim="real", **modes):
    e = {"CLAUDE_PLUGIN_ROOT": posix(root)} if client == "claude" else copilot_env(posix(root))
    e["PATH"] = shims.path(shell, names)
    e["ONENOTE_SHIM"] = shim
    e.update({"ONENOTE_SHIM_" + k: v for k, v in modes.items()})
    return e


@pytest.mark.parametrize("client", ["claude", "copilot"])
@pytest.mark.parametrize("shell", SHELLS)
def test_header_both_clients(lines, shims, shell, client):
    """No client gate: one header, session_start.py's text for this OS and
    root, in a Claude-like and a Copilot-like environment."""
    need(shell)
    r = run_hook(lines, shell, env_for(shims, shell, PLUGIN, client))
    assert header_of(r) == ss.header_text(IS_WIN, PLUGIN_P, sys.version_info)


@pytest.mark.parametrize("data", [b"", b"\xff not json"])
@pytest.mark.parametrize("shell", SHELLS)
def test_header_whatever_stdin(lines, shims, shell, data):
    need(shell)
    r = run_hook(lines, shell, env_for(shims, shell, PLUGIN), data)
    assert header_of(r) == ss.header_text(IS_WIN, PLUGIN_P, sys.version_info)


@pytest.mark.parametrize("shell", SHELLS)
def test_old_python_says_no_command(lines, shims, shell):
    """The first interpreter that runs is 3.8: its refusal (C2: accepted even
    if a later candidate is newer)."""
    need(shell)
    r = run_hook(lines, shell, env_for(shims, shell, PLUGIN, shim="py38"))
    assert header_of(r) == REFUSED % "the onenote hook's Python is 3.8 and it needs 3.9 or later"


@pytest.mark.parametrize("shell", ["sh", "bash"])
@pytest.mark.parametrize("modes,used", [
    ({"PYTHON": "store"}, "python3"),
    ({"PYTHON": "store", "PYTHON3": "py2"}, "py"),
    ({"PYTHON": "noruntime", "PYTHON3": "store"}, "py"),
    ({}, "python"),
])
def test_bash_loop_skips_failing(lines, shims, tmp_path, shell, modes, used):
    """A Store-alias-like (or Python 2) candidate fails; the loop runs the
    next, in onenote.sh's order, and stops at the first that exits 0."""
    log = tmp_path / "log"
    e = env_for(shims, shell, PLUGIN, **modes)
    e["ONENOTE_SHIM_LOG"] = str(log)
    r = run_hook(lines, shell, e)
    assert header_of(r) == ss.header_text(IS_WIN, PLUGIN_P, sys.version_info)
    starts = [ln.split(" ")[0] for ln in log.read_text(encoding="utf-8").splitlines()]
    assert starts[-1] == used and starts.count(used) == 1, starts
    assert starts == list(ALL[:ALL.index(used) + 1]), starts


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("case", ["copilot-only", "no-python", "all-fail", "prints-then-fails", "raises", "missing"])
def test_silent_fail_open(lines, shims, plugins, shell, case):
    """CLAUDE_PLUGIN_ROOT unset (only Copilot's variables), no interpreter,
    every candidate failing, every candidate printing and then failing (the
    bash loop drops a failed run's output, the pwsh line checks the exit
    code), session_start.py raising or missing: nothing on stdout, exit 0."""
    need(shell)
    if case == "copilot-only":
        e = dict(env_for(shims, shell, PLUGIN, "copilot"), CLAUDE_PLUGIN_ROOT=None)
    elif case == "no-python":
        e = env_for(shims, shell, PLUGIN, names=())
    elif case == "all-fail":
        e = env_for(shims, shell, PLUGIN, shim="store")
    elif case == "prints-then-fails":
        e = env_for(shims, shell, PLUGIN, shim="out", OUT=b"partial\n".hex(), RC="1")
    else:
        e = env_for(shims, shell, plugins(case), "copilot")
    silent(run_hook(lines, shell, e))


# --- direct launch (T3), command words, onenote.sh frozen -----------------------------------

@pytest.mark.skipif(not IS_WIN, reason="the Python install manager is Windows only")
def test_python_manager_never_installs():
    """conftest.py's guard is on before a test starts py with LOCALAPPDATA moved."""
    with open(os.environ["PYTHON_MANAGER_CONFIG"], encoding="utf-8") as f:
        assert json.load(f)["automatic_install"] is False
    assert os.environ["PYTHON_MANAGER_AUTOMATIC_INSTALL"] == "false"


def _direct(argv, tmp_path):
    st = tmp_path / "state"
    cwd = tmp_path / "elsewhere"
    cwd.mkdir(exist_ok=True)
    env = dict(os.environ, LOCALAPPDATA=str(st), XDG_CONFIG_HOME=str(st))
    for k in ("ONENOTE_ACCESS_TOKEN", "CLAUDE_PLUGIN_ROOT", "PYTHONPATH"):
        env.pop(k, None)
    r = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, timeout=60)
    return Result(r.returncode, r.stdout, r.stderr), st


@pytest.mark.parametrize("name", ["current"] + (["py-3"] if IS_WIN else []))
def test_direct_launch(tmp_path, name):
    """onenote.py started as the PowerShell line starts it, from an unrelated
    folder with isolated state: status works offline and creates nothing;
    an unknown command is rc 1. py -3 on Windows (a failure in CI if
    missing)."""
    exe = [sys.executable]
    if name == "py-3":
        py = win_py()
        if not py:
            pytest.skip("py not on PATH")
        exe = [py, "-3"]
    script = PLUGIN_P + "/scripts/onenote.py"
    r, st = _direct(exe + ["-I", "-S", "-X", "utf8", script, "status"], tmp_path)
    assert r.rc == 0, r
    assert json.loads(r.out.decode("utf-8"))["signedIn"] is False
    assert not st.exists()
    r, st = _direct(exe + ["-I", "-S", "-X", "utf8", script, "nope"], tmp_path)
    assert r.rc == 1 and b"onenote: " in r.err, r
    assert not st.exists()


def test_command_words():
    """Every command word fits [a-z][a-z0-9-]* (plan A1.2), and they are
    today's."""
    spec = importlib.util.spec_from_file_location("onenote_reader", str(SCRIPTS / "onenote.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    got = []

    def grab(self, argv=None, namespace=None):
        got.append(self)
        raise SystemExit(0)
    orig = mod._Parser.parse_args
    mod._Parser.parse_args = grab
    try:
        with pytest.raises(SystemExit):
            mod.parse(["status"])
    finally:
        mod._Parser.parse_args = orig
    (sub,) = [a for a in got[0]._actions if isinstance(a, argparse._SubParsersAction)]
    words = set(sub.choices)
    assert words == {"status", "notebooks", "sections", "pages", "recent", "search", "page", "files",
                     "section-export", "signin", "signout", "export-refresh"}
    assert all(re.fullmatch(r"[a-z][a-z0-9-]*", w) for w in words)


def test_onenote_sh_frozen():
    assert hashlib.sha256((SCRIPTS / "onenote.sh").read_bytes()).hexdigest() == \
        "06cb28abcda933a884110a6dcec61bdd525d04713fd6a7076a635b2144e484a0"


# --- the quoting matrix (plan 3.6) ---------------------------------------------------------

VALUES = ["a b", "\u00c6r\u00f8 \u2713", "it's", "\u2018x\u2019", "\u201cy\u201d", '"z"', "", "`t", "$x", "@file", "~",
          "~/x", "a > b", "0-ab!1-cd", "-x.y", "sub\\/slash"]
PS_DOUBLED = "'\u2018\u2019\u201a\u201b"


def bash_q(s):
    """The header's bash rule: single quotes, a ' inside as '\\''."""
    return "'" + s.replace("'", "'\\''") + "'"


def ps_q(s):
    """The header's PowerShell rule: single quotes, every ' (and the
    typographic singles) doubled, an empty argument as ''."""
    return "'" + "".join(c * 2 if c in PS_DOUBLED else c for c in s) + "'"


def test_quoting_helpers_match_header():
    """The helpers spell the header's Quoting lines (text only; the runs
    below prove the rules)."""
    text = ss.header_text(True, WIN_ROOT, OK).split("\n")
    (b,) = [ln for ln in text if ln.startswith("Quoting: bash;")]
    (p,) = [ln for ln in text if ln.startswith("Quoting: PowerShell;")]
    esc = re.fullmatch(r"Quoting: bash; write the command word and --option names bare, put every value in single quotes, and "
                       r"write a ' inside one as (\S+)\.", b).group(1)
    assert bash_q("'") == "'" + esc + "'" and bash_q("a b") == "'a b'"
    m = re.fullmatch(r"Quoting: PowerShell; write the command word and --option names bare, put every value in single quotes, "
                     r"double every ' inside one "
                     r"\(also (.*)\), and write an empty argument as (\S+)\.", p)
    assert set(PS_DOUBLED) == {"'"} | set(m.group(1).split(" "))
    assert ps_q("") == m.group(2) and bash_q("") == "''"


@pytest.fixture(scope="module")
def echo_plugin(tmp_path_factory):
    """A plugin folder whose onenote.py is argv_echo.py, beside the real
    onenote.sh: the header's call lines, run for real."""
    root = tmp_path_factory.mktemp("echo") / "onenote"
    (root / "scripts").mkdir(parents=True)
    shutil.copyfile(str(SCRIPTS / "onenote.sh"), str(root / "scripts" / "onenote.sh"))
    shutil.copyfile(str(ECHO), str(root / "scripts" / "onenote.py"))
    return root


def test_quoting_bash(run, echo_plugin, tmp_path):
    """The header's bash line and rule, in bash (Git Bash on Windows): every
    value arrives byte-equal."""
    call = "bash '%s/scripts/onenote.sh'" % posix(echo_plugin)
    f = tmp_path / "call.sh"
    f.write_bytes((call + " " + " ".join(bash_q(v) for v in VALUES) + "\n").encode("utf-8"))
    r = run(["bash", posix(f)], cwd=str(tmp_path))
    assert r.rc == 0, r
    assert json.loads(r.out.decode("ascii")) == VALUES


def test_quoting_pwsh(shims, echo_plugin, tmp_path):
    """The header's PowerShell line and rule, in a UTF-8 .ps1 under pwsh 7:
    every value arrives byte-equal. py -3 on Windows (a failure in CI if
    missing, else the current interpreter), a stand-in py elsewhere."""
    need_pwsh()
    script = "'%s/scripts/onenote.py'" % posix(echo_plugin)
    env = dict(os.environ)
    if IS_WIN and win_py():
        call = "py -3 -I -S -X utf8 " + script
    elif IS_WIN:
        call = "& %s -I -S -X utf8 %s" % (ps_q(sys.executable), script)
    else:
        call = "py -3 -I -S -X utf8 " + script
        env["PATH"] = shims.path("pwsh", ("py",))
        env["ONENOTE_SHIM"] = "real"
    f = tmp_path / "call.ps1"
    f.write_bytes((call + " " + " ".join(ps_q(v) for v in VALUES) + "\n").encode("utf-8"))
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-File", str(f)], cwd=str(tmp_path), env=env,
                       capture_output=True, timeout=120)
    assert r.returncode == 0, r
    assert json.loads(r.stdout.decode("ascii")) == VALUES
