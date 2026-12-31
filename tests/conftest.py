"""Shared pytest setup for the repo's tests: python -m pytest tests (pinned tools: docs/tests.md)

Everything under test runs as it does for a user, as a subprocess: the proton
reader (drive.sh, its launcher and drive.py) against a fake proton-drive CLI
(tests/proton/fake-proton-drive, first on PATH; never the real CLI or an
account), the proton guard hook and the repo's push guards against hook
inputs, all through a real bash (Git Bash on Windows, never WSL's bash).

The exception is drive.py itself: most reader tests call its main in the
pytest process (Proton.drive), with the environment drive.sh gives it and
the fake CLI still a subprocess, because every bash and Python start is slow
under Git Bash on Windows. The launcher, path conversion, the wiki contract
transcript and one test per kind of call still run through drive.sh
(Proton.drive(..., sh=True), test_launcher.py).

Each test carries the name of the check it replaced in the old bash runner
(tests/run-tests.sh), in a `checks` marker.

Paths: tests work in pytest's temp folder and hand paths to scripts in
Python's form with forward slashes (C:/... on Windows), which is how
drive.py prints them back.
"""

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
PLUGIN = REPO / "plugins" / "proton"
IS_WIN = os.name == "nt"


def posix(p):
    """A path with forward slashes, as tests hand it to scripts."""
    return str(p).replace("\\", "/")


PLUGIN_P = posix(PLUGIN)
DRIVE = PLUGIN_P + "/scripts/drive.sh"
GUARD = PLUGIN_P + "/scripts/guard.sh"


# --- options and markers ---------------------------------------------------

def pytest_configure(config):
    config.addinivalue_line("markers", "checks(*names): the bash runner's check names this test replaces")


@pytest.fixture(autouse=True, scope="session")
def _python_manager(tmp_path_factory):
    """Windows: the Python install manager (py, the python alias) looks for its
    Pythons below LOCALAPPDATA. Started by a test that moves it, it finds none
    and may install one, changing the user's registry and shortcuts. This
    config file points it at the real ones and switches automatic installs
    off; the variable alone loses to a user's own config."""
    if not IS_WIN:
        yield
        return
    config = {"automatic_install": False}
    try:
        r = subprocess.run(["py", "list", "--only-managed", "--one", "-f=json"], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=60)
        prefix = json.loads(r.stdout.splitlines()[-1])["versions"][0]["prefix"]
        if r.returncode == 0 and os.path.isdir(prefix):
            config["install_dir"] = os.path.dirname(prefix)
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError):
        pass  # no install manager, or none of its Pythons
    f = tmp_path_factory.mktemp("pymanager") / "pymanager.json"
    f.write_text(json.dumps(config), encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PYTHON_MANAGER_CONFIG", str(f))
        mp.setenv("PYTHON_MANAGER_AUTOMATIC_INSTALL", "false")
        yield


@pytest.fixture(autouse=True)
def _no_session_vars(monkeypatch):
    """No test inherits these from the session running pytest: the onenote
    reader's refresh mode and export-refresh's refusal depend on them. A test
    that needs one sets it."""
    for k in ("ONENOTE_REFRESH_TOKEN", "CLAUDECODE", "COPILOT_CLI", "CLAUDE_PLUGIN_ROOT"):
        monkeypatch.delenv(k, raising=False)


def case(name, *values):
    """One parametrized case named after its bash check. The name goes in a
    marker, unescaped (pytest escapes backslashes in ids)."""
    return pytest.param(*values, id=name, marks=pytest.mark.checks(name))


# --- bash --------------------------------------------------------------------

def _find_bash():
    if not IS_WIN:
        b = shutil.which("bash")
        if not b:
            pytest.exit("no bash on PATH", 3)
        return b
    for b in (os.environ.get("CLAUDE_CODE_GIT_BASH_PATH"), os.environ.get("AITCHBAR_TEST_BASH")):
        if b and os.path.isfile(b):
            return b
    # Git Bash beside git: <git>/mingw64/libexec/git-core -> <git>/bin/bash.exe
    # (bin/, which sets up PATH; never WSL's System32\bash.exe).
    try:
        ex = subprocess.run(["git", "--exec-path"], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, check=True).stdout.decode().strip()
        b = Path(ex).parents[2] / "bin" / "bash.exe"
        if b.is_file():
            return str(b)
    except (OSError, subprocess.CalledProcessError, IndexError):
        pass
    pytest.exit("Git Bash not found: set CLAUDE_CODE_GIT_BASH_PATH or AITCHBAR_TEST_BASH", 3)


def pwsh():
    """The PowerShell 7 path. Missing: a failure on Windows in CI (the runner
    ships it), a skip anywhere else."""
    p = shutil.which("pwsh")
    if p:
        return p
    if IS_WIN and "CI" in os.environ:
        pytest.fail("pwsh not found on PATH in CI on Windows")
    pytest.skip("pwsh not on PATH")


BASH = _find_bash()
# sh as hooks run it: dash or bash on Linux, Git's sh.exe (bash) on Windows.
SH = str(Path(BASH).parent / "sh.exe") if IS_WIN else (shutil.which("sh") or BASH)

# Variables a developer's or a Claude session's environment may carry that
# would change what the scripts do.
DROP = ("CLAUDECODE", "CLAUDE_PLUGIN_DATA", "CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR",
         "CLAUDE_CONFIG_DIR", "XDG_CACHE_HOME", "MSYS_NO_PATHCONV", "MSYS2_ARG_CONV_EXCL",
         "MSYS2_ENV_CONV_EXCL", "GIT_DIR", "GIT_WORK_TREE")


def _base_env():
    return {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("FAKE_PD_")}


def _env(extra):
    env = _base_env()
    for k, v in (extra or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return env


class Result:
    def __init__(self, rc, out=b"", err=b"", merged=None):
        self.rc, self.out, self.err = rc, out, err
        self.merged = out + err if merged is None else merged

    @staticmethod
    def text(b):
        """Bytes as a $(...) in bash gives them: trailing newlines dropped."""
        return b.decode("utf-8", errors="surrogateescape").rstrip("\n")

    def __repr__(self):
        return "Result(rc=%r, out=%r, err=%r)" % (self.rc, self.out, self.err)


# Git Bash started from a native program parses its own command line:
# unquoted wildcards are globbed, @file is read as a response file, and \"
# outside quotes throws the quoting out of step (found in wiki-tools on
# Windows, 2026-11-14). So on Windows the arguments of an MSYS program (bash,
# sh) go through a NUL-separated file that this fixed driver reads; it then
# starts the program from bash, where arguments pass unchanged.
_DRIVER = 'mapfile -d "" -t a < "$1"; rm -f "$1"; exec "${a[@]}"\n'
_MSYS = ("bash.exe", "sh.exe", "dash.exe")
# Arguments Git Bash's command-line parsing leaves alone (no wildcards, @,
# quotes, backslashes or spaces): these skip the driver.
_PLAIN = re.compile(r"^[A-Za-z0-9_./:=,+-]+$")


@pytest.fixture(scope="session")
def run(tmp_path_factory):
    """run(argv, cwd=None, env=None, input=b"", merged=False) -> Result.
    argv[0] "bash" or "sh" means the test bash or sh. env: changes to the
    test environment (None unsets). merged=True: one stream, in order."""
    d = tmp_path_factory.mktemp("argv")
    driver = d / "driver.sh"
    driver.write_bytes(_DRIVER.encode())
    n = [0]

    def _wrap(argv):
        if not IS_WIN or Path(argv[0]).name.lower() not in _MSYS:
            return argv
        if all(_PLAIN.match(a) for a in argv[1:]):
            return argv  # nothing for Git Bash to reparse: one bash start saved
        n[0] += 1
        f = d / ("a%d" % n[0])
        # <git>/bin/bash.exe (and sh.exe) are Git's native launchers, which
        # parse the command line again; the driver starts the MSYS program
        # itself, <git>/usr/bin/<name>, which inherits the launcher's PATH.
        p = Path(argv[0])
        if p.parent == Path(BASH).parent:
            u = p.parent.parent / "usr" / "bin" / p.name
            if u.is_file():
                p = u
        argv = [posix(p)] + argv[1:]
        f.write_bytes(b"".join(a.encode("utf-8", errors="surrogateescape") + b"\0" for a in argv))
        return [BASH, posix(driver), posix(f)]

    def _run(argv, cwd=None, env=None, input=b"", merged=False):
        a0 = {"bash": BASH, "sh": SH}.get(argv[0], str(argv[0]))
        argv = _wrap([a0] + [str(a) for a in argv[1:]])
        if isinstance(input, str):
            input = input.encode("utf-8")
        e = _env(env)
        if merged:
            r = subprocess.run(argv, cwd=cwd, env=e, input=input,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return Result(r.returncode, merged=r.stdout)
        r = subprocess.run(argv, cwd=cwd, env=e, input=input, capture_output=True)
        return Result(r.returncode, r.stdout, r.stderr)
    return _run


def bash_out(run, script, *args, env=None, cwd=None):
    """The text a bash snippet prints (stdout and stderr), as $(...) gives it."""
    return Result.text(run(["bash", "-c", script, "_"] + list(args), cwd=cwd, env=env, merged=True).merged)


# --- the proton reader against the fake CLI -----------------------------------

A = "/my-files/Archive"
PLAN = "/my-files/Projects/alpha/plan 2026"
W = "/my-files/Wide"
DL = "FAKE filesystem download --json -f remove -d merge"


class Proton:
    """One temp folder for the session, as the bash runner had: a home whose
    cache the reader downloads into, and the fake CLI first on PATH."""

    def __init__(self, run, tmp):
        self.run = run
        self._mod = None
        # Long names on Windows (not RUNNER~1), as Python prints them back.
        self.tmp = Path(os.path.realpath(str(tmp)))
        self.fakebin = self.tmp / "bin"
        self.H = self.tmp / "home"
        self.C = self.H / ".cache"
        self.fakebin.mkdir(parents=True)
        self.H.mkdir()
        fake = self.fakebin / "proton-drive"
        shutil.copyfile(str(TESTS / "proton" / "fake-proton-drive"), str(fake))
        os.chmod(str(fake), 0o755)
        self.path = str(self.fakebin) + os.pathsep + os.environ.get("PATH", "")
        r = run(["bash", "-c", 'p=$(command -v proton-drive) && [ "$p" -ef "$1" ]', "_", posix(fake)],
                env={"PATH": self.path})
        if r.rc != 0:
            pytest.exit("ABORT: the fake proton-drive is not first on PATH; refusing to run Proton tests against a real CLI.", 1)
        # Local paths as drive.py sees and prints them.
        self.tmpl, self.Hl, self.Cl = posix(self.tmp), posix(self.H), posix(self.C)

    def env(self, **extra):
        e = {"HOME": self.Hl, "XDG_CACHE_HOME": "", "PATH": self.path}
        e.update(extra)
        return e

    def drive(self, *args, merged=True, sh=False, **env):
        """The reader's result: drive.py's main in this process, started as
        drive.sh would start it; with sh=True, drive.sh itself."""
        if sh:
            return self.run(["bash", DRIVE] + list(args), cwd=str(self.tmp), env=self.env(**env), merged=merged)
        return self.inproc(list(args), self.env(**env), merged)

    def module(self):
        """drive.py, loaded once."""
        if self._mod is None:
            spec = importlib.util.spec_from_file_location("proton_drive", PLUGIN_P + "/scripts/drive.py")
            self._mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self._mod)
        return self._mod

    def inproc(self, argv, env, merged):
        """drive.py's main with drive.sh's environment (path conversion off),
        in the given cwd and env, its output caught; as drive.py's __main__
        does, a refusal is printed and exits 1. merged: stdout and stderr in
        one buffer, in order (drive.py flushes after every write)."""
        d = self.module()
        env = _env(env)
        env.update(MSYS_NO_PATHCONV="1", MSYS2_ARG_CONV_EXCL="*")
        if IS_WIN:
            # drive.py runs the extensionless fake with the bash.exe on PATH,
            # as under Git Bash: MSYS's own (usr/bin), not Git's launcher.
            u = Path(BASH).parent.parent / "usr" / "bin"
            env["PATH"] = str(u if (u / "bash.exe").is_file() else Path(BASH).parent) + os.pathsep + env["PATH"]
        out = io.BytesIO()
        err = out if merged else io.BytesIO()
        saved_env, saved_cwd, saved_io = dict(os.environ), os.getcwd(), (d.OUT, d.ERR)
        os.environ.clear()
        os.environ.update(env)
        os.chdir(str(self.tmp))
        d.OUT, d.ERR = out, err
        try:
            rc = d.main(argv)
        except d.Refused as e:
            d.say(err, "proton: %s" % e)
            rc = 1
        finally:
            os.environ.clear()
            os.environ.update(saved_env)
            os.chdir(saved_cwd)
            d.OUT, d.ERR = saved_io
        if merged:
            return Result(rc, merged=out.getvalue())
        return Result(rc, out.getvalue(), err.getvalue())

    def pd(self, *args, **env):
        """drive.sh's output, stdout and stderr (pd in the bash runner)."""
        return Result.text(self.drive(*args, **env).merged)

    def pdx(self, *args, **env):
        """drive.sh's exit code (pdx)."""
        return str(self.drive(*args, **env).rc)

    def pdtree(self, *args, **env):
        """drive.sh against the fake's canned tree (pdtree)."""
        return self.pd(*args, FAKE_PD_TREE="1", **env)

    def pdmsg(self, *args):
        """The last line drive.sh prints (pdmsg)."""
        return last(self.pd(*args))


def last(text):
    return text.split("\n")[-1]


def first(text):
    return text.split("\n")[0]


@pytest.fixture(scope="session")
def proton(run, tmp_path_factory):
    return Proton(run, tmp_path_factory.mktemp("proton"))
