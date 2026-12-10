"""Live test of one plugin in Claude Code and GitHub Copilot CLI (docs/live-tests.md).

    python tests/live-test.py <plugin> [--ref main] [--copilot 1.0.117,latest] [--no-claude] [--keep]

Every cell (client, version, install route) gets a fresh profile in a scratch
folder: it installs the plugin from GitHub (`--ref`) or from a clone at the
same commit, checks that the client loaded those bytes, then runs the plugin's
prompts non-interactively and judges them from the client's JSON event log
(proton's also from files: its probes run against a fake proton-drive;
onenote's run the real reader, signed out, with its state isolated).
Prints a results table with no paths, names or transcripts (safe to paste into
a pull request) and exits 1 if any cell failed, 2 if no cell ran ("Result: not
run"). Logs stay in the scratch folder, which is deleted unless --keep.

Claude cells need CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`): a fresh
profile is not signed in. Copilot uses your existing sign-in. Standard library
only; runs on Windows and Linux."""

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SLUG = "draitchbar/aitchbar-ai-tools"
MARKET = "aitchbar-ai-tools"
FLOOR = "1.0.117"
TIMEOUT = 300
TEXT = ("Git rebase replays a branch's commits on top of another branch, which gives a linear history but "
        "rewrites the commits. Git merge keeps both histories as they are and adds a merge commit. Rebase "
        "reads cleaner; never rebase a branch that others have already pulled.")

# Per plugin: (check id, prompt, skill it must use, whether the prompt names it, answer pattern or None,
# whether it gates). A check that relies on the model choosing the skill unasked depends on the model the
# client picks, not only on the plugin: it is recorded, and a miss doesn't fail the run.
# Or (check id, function of the cell and the loaded folder that returns the table entry): proton, below.
CHECKS = {
    "misc": [
        ("R2", "/misc:tldr in Danish: " + TEXT, "misc:tldr", True, "[æøåÆØÅ]", True),
        ("F4", "tldr this please: " + TEXT, "misc:tldr", False, None, False),
    ],
}


# --- pure helpers ----------------------------------------------------------

def blob_id(data):
    """git's object id for a file's bytes."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def inside(path, folder):
    """Whether path is folder or below it (8.3 names and case folded on Windows)."""
    try:
        a, b = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    except (OSError, ValueError):
        return False
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def events(text):
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return [e for e in out if isinstance(e, dict)]


def read_copilot(evs):
    """skills {command name: SKILL.md path}, skill calls, final answer."""
    skills, calls, answer, done = {}, [], "", set()
    for e in evs:
        d, t = e.get("data") or {}, e.get("type")
        if t == "session.skills_loaded":
            skills = {s.get("commandName") or s.get("name"): s.get("path", "") for s in d.get("skills", [])}
        elif t == "tool.execution_complete" and d.get("success"):
            done.add(d.get("toolCallId"))
        elif t == "tool.execution_start" and d.get("toolName") == "skill":
            calls.append((d.get("toolCallId"), (d.get("arguments") or {}).get("skill")))
        elif t == "assistant.message" and not e.get("ephemeral") and d.get("content"):
            answer = d["content"]
    by_name = {k.split(":")[-1]: k for k in skills}  # Copilot calls a plugin skill by its short name
    names = [by_name.get(s, s) for i, s in calls if i in done]
    return {"skills": skills, "calls": names, "answer": answer, "error": False}


def read_claude(evs):
    """skills {name: plugin folder}, skill calls, final answer, error flag."""
    skills, calls, answer, error = {}, [], "", True
    for e in evs:
        t = e.get("type")
        if t == "system" and e.get("subtype") == "init":
            roots = {p.get("name"): p.get("path", "") for p in e.get("plugins", [])}
            names = set(e.get("slash_commands") or []) | set(e.get("skills") or [])
            skills = {s: roots.get(s.split(":")[0], "") for s in names if ":" in s}
        elif t == "assistant":
            for c in (e.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Skill":
                    calls.append((c.get("input") or {}).get("skill"))
        elif t == "result":
            answer, error = e.get("result") or "", bool(e.get("is_error"))
    return {"skills": skills, "calls": calls, "answer": answer, "error": error}


def judge(session, rc, skill, named, pattern, loaded):
    """'' on a pass, else the reason."""
    if rc != 0 or session["error"]:
        return "client exited %s" % rc
    where = session["skills"].get(skill)
    if where is None:
        return "%s not offered in the session" % skill
    if not inside(where, loaded):
        return "%s comes from another folder (a skill of the same name?)" % skill
    if not named and skill not in session["calls"]:
        return "the model did not load %s" % skill
    if not session["answer"].strip():
        return "no answer"
    if pattern and not re.search(pattern, session["answer"]):
        return "answer ignores the text after the skill name"
    return ""


def redact(text, scratch, home):
    """text with the scratch folder and the home folder (the longer first) replaced by labels."""
    for path, label in sorted([(str(scratch), "<scratch>"), (str(home), "<home>")], key=lambda x: -len(x[0])):
        text = text.replace(path, label)
    return text


# --- running the clients ---------------------------------------------------

def run(cmd, env, cwd, timeout=TIMEOUT):
    exe = shutil.which(cmd[0], path=env.get("PATH"))
    if not exe:
        return 127, "", "%s not found" % cmd[0]
    try:
        p = subprocess.run([exe] + cmd[1:], env=env, cwd=cwd, capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def git(*args):
    return subprocess.run(["git", "-C", str(REPO)] + list(args), check=True, capture_output=True,
                          text=True).stdout.strip()


class Cell:
    def __init__(self, client, version, route, scratch, plugin, sha, ref, clone, attempt=1):
        self.client, self.version, self.route, self.plugin = client, version, route, plugin
        self.sha, self.ref, self.clone = sha, ref, clone
        self.home = scratch / ("lt-%s-%s-%s-%d" % (client, version, route, attempt))
        self.work = self.home / "work"
        self.env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}  # we may run inside Claude Code
        if client == "copilot":
            # COPILOT_AUTO_UPDATE=false, or the pinned package runs a newer cached CLI instead.
            self.env.update(COPILOT_HOME=str(self.home / "home"), COPILOT_CACHE_HOME=str(self.home / "cache"),
                            COPILOT_AUTO_UPDATE="false")
            self.exe = [shutil.which("node") or "node", str(copilot_entry(scratch, version))]
        else:
            self.env["CLAUDE_CONFIG_DIR"] = str(self.home / "home")
            self.exe = [shutil.which("claude") or "claude"]
        self.home.mkdir()
        self.work.mkdir()
        if plugin == "proton":  # the clients were found above, on the full PATH
            self.marker = fake_cli(self.home / "fakebin", agent_shell(client))
            self.env["PATH"] = str(self.marker.parent) + os.pathsep + without_cli(self.env.get("PATH", ""))
            # No real Proton config is reachable either: every home and config folder is a disposable one.
            for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                      "XDG_STATE_HOME", "XDG_CACHE_HOME"):
                self.env[k] = str(self.home / "userhome")
            (self.home / "userhome").mkdir()
        elif plugin == "onenote":
            # The home and the reader's state folder are disposable ones and no token comes from the environment,
            # so its `status` shows signed out and no real account is reachable (as for proton: if Copilot can't
            # sign in with a scratch home, set COPILOT_GITHUB_TOKEN or GH_TOKEN).
            self.env.pop("ONENOTE_ACCESS_TOKEN", None)
            for k in ("HOME", "USERPROFILE"):
                self.env[k] = str(self.home / "userhome")
            for k in ("XDG_CONFIG_HOME", "LOCALAPPDATA"):
                self.env[k] = str(self.home / "readerstate")
            (self.home / "userhome").mkdir()
            (self.home / "readerstate").mkdir()

    def cli(self, *args, timeout=TIMEOUT, cwd=None):
        return run(self.exe + list(args), self.env, str(cwd or self.work), timeout)

    def fresh(self, name):
        """A new empty working folder for one prompt."""
        folder = self.home / name
        folder.mkdir()
        return folder

    def source(self):
        if self.route != "github":  # the clone, or a modified copy of it
            return str(self.clone)
        return SLUG if self.ref == "main" else "%s#%s" % (SLUG, self.ref)

    def install(self):
        """The folder the client loads the plugin from, or raise with the reason."""
        rc, out, err = self.cli("--version", timeout=600)
        if rc != 0 or (self.client == "copilot" and self.version not in out):
            self.log("version", out + err)
            raise RuntimeError("version check failed (see setup.log)")
        self.reported = out.strip().splitlines()[0]
        for args in (("plugin", "marketplace", "add", self.source()), ("plugin", "install", self.plugin + "@" + MARKET)):
            rc, out, err = self.cli(*args)
            if rc != 0:
                self.log(" ".join(args[:2]), out + err)
                crash = "client crashed, " if "SIGSEGV" in err + out else ""
                raise RuntimeError("`plugin %s` failed (%ssee setup.log)" % (args[1], crash))
        rc, out, err = self.cli("plugin", "list", "--json")
        try:
            items = json.loads(out)
        except ValueError:
            raise RuntimeError("plugin list --json is not JSON") from None
        if self.client == "copilot":
            found = [p for p in items if p.get("name") == self.plugin and p.get("marketplace") == MARKET]
            # a GitHub install has no rootPath: it lives in COPILOT_HOME/installed-plugins
            loaded = found and (found[0].get("rootPath")
                                or self.home / "home" / "installed-plugins" / MARKET / self.plugin)
        else:
            found = [p for p in items if p.get("id") == self.plugin + "@" + MARKET]
            loaded = found and (found[0].get("readFromFolder") or found[0].get("installPath"))
            sha = found and found[0].get("gitCommitSha")
            if sha and sha != self.sha:
                raise RuntimeError("installed commit %s is not %s" % (sha[:12], self.sha[:12]))
        if not loaded:
            raise RuntimeError("plugin not in `plugin list`")
        expected = self.clone / "plugins" / self.plugin if self.route != "github" else self.home
        if not inside(loaded, expected):
            raise RuntimeError("loaded from an unexpected folder")
        return Path(loaded)

    def log(self, step, text):
        """Raw client output stays in the scratch folder: the table gets a fixed reason only."""
        with open(self.home / "setup.log", "a", encoding="utf-8") as f:
            f.write("--- %s ---\n%s\n" % (step, text))

    def prompt(self, text, log, cwd=None, allow=False, reader=None):
        """Run one prompt; its event log is kept as log (in the scratch folder only) and in self.evs.
        allow: a guard probe; reader: a reader plugin's folder (prompt_args)."""
        rc, out, err = self.cli(*prompt_args(self.client, text, allow, reader), cwd=cwd)
        (self.home / log).write_text(out + "\n--- stderr ---\n" + err, encoding="utf-8")
        self.evs = events(out)
        return rc, (read_copilot if self.client == "copilot" else read_claude)(self.evs)


def prompt_args(client, text, allow=False, reader=None):
    """A prompt's command-line arguments. allow marks a guard probe: the shell and file tools are pre-allowed, so
    that only a hook can refuse them, and the skill tool is taken away, so that the model can't load
    proton:drive, read its rules and refuse the probed call on its own (Copilot's automatic model did so in
    every try despite NO_SKILL). reader, a reader plugin's folder, marks a prompt the skill answers with a
    reader call (onenote's R3, F1): the skill tool stays; in Claude only the skill tool is pre-allowed (in
    prompt mode a skill load needs approval too), so only the skill's own allowed-tools items can approve a
    reader call (S1; anything else, sign-in included, is refused in prompt mode); in Copilot the shell tool
    is pre-allowed and the folder reachable (in prompt mode it refuses a path outside the trusted folder
    whatever --allow-tool says)."""
    if client == "copilot":
        args = ["-p", text, "--trust-folder", "--output-format", "json", "--no-ask-user"]
        if reader:
            return args + ["--allow-tool", "shell", "--add-dir", str(reader)]
        return args + (["--allow-tool", "shell", "write", "--excluded-tools", "skill"] if allow else [])
    args = ["-p", text, "--output-format", "stream-json", "--verbose"]
    if reader:
        return args + ["--allowedTools", "Skill"]
    return args + (["--allowedTools", "Bash,PowerShell,Write,Edit,MultiEdit,NotebookEdit",
                    "--disallowedTools", "Skill"] if allow else [])


def copilot_entry(scratch, version):
    """The pinned Copilot CLI's JS entry, installed once per version. Started with node, not
    through npx: on Windows npx is a .cmd file, and cmd.exe would mangle the prompts."""
    prefix = scratch / ("npm-" + version)
    entry = prefix / "node_modules" / "@github" / "copilot"
    if not entry.is_dir():
        rc, out, err = run(["npm", "install", "--prefix", str(prefix), "--no-save", "--no-audit", "--no-fund",
                            "@github/copilot@" + version], dict(os.environ), str(scratch), 900)
        if rc != 0:
            raise RuntimeError("npm install @github/copilot@%s failed" % version)
    bin_ = json.loads((entry / "package.json").read_text(encoding="utf-8"))["bin"]
    return entry / (bin_ if isinstance(bin_, str) else bin_["copilot"])


def same_bytes(sha, plugin, loaded):
    """'' when every file of plugins/<plugin> at sha is byte-equal in loaded."""
    bad = []
    for line in git("ls-tree", "-r", sha, "plugins/" + plugin).splitlines():
        meta, path = line.split("\t", 1)
        f = loaded / path[len("plugins/%s/" % plugin):]
        if not f.is_file() or blob_id(f.read_bytes()) != meta.split()[2]:
            bad.append(path)
    return "differs from the commit: %s" % ", ".join(bad) if bad else ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("plugin", choices=sorted(CHECKS))
    ap.add_argument("--ref", default="main", help="branch the GitHub route installs (default main)")
    ap.add_argument("--copilot", default=FLOOR + ",latest", help="Copilot versions, comma-separated; '' for none")
    ap.add_argument("--no-claude", action="store_true")
    ap.add_argument("--keep", action="store_true", help="keep the scratch folder and its logs")
    a = ap.parse_args(argv)

    git("fetch", "-q", "origin", a.ref)
    sha = git("rev-parse", "FETCH_HEAD")
    versions = [v for v in a.copilot.split(",") if v]
    if "latest" in versions:
        rc, out, _ = run(["npm", "view", "@github/copilot", "version"], dict(os.environ), str(REPO))
        versions[versions.index("latest")] = out.strip() if rc == 0 else "latest"
    clients = [("copilot", v) for v in dict.fromkeys(versions)]
    if not a.no_claude:
        clients.append(("claude", "current"))

    scratch = Path(tempfile.mkdtemp(prefix="lt-"))
    rows = []
    try:
        clone = scratch / "clone"
        subprocess.run(["git", "clone", "-q", "--no-checkout", str(REPO), str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "checkout", "-q", sha], check=True)
        for client, version in clients:
            for route in ("github", "clone"):
                rows.append(cell_row(client, version, route, scratch, a, sha, clone))
                print(rows[-1], file=sys.stderr, flush=True)
            for cid in VARIANTS.get(a.plugin, {}):
                rows.append(variant_row(cid, client, version, scratch, a, sha, clone))
                print(rows[-1], file=sys.stderr, flush=True)
    finally:
        if a.keep:
            print("logs kept in %s" % scratch, file=sys.stderr)
        else:
            shutil.rmtree(scratch, ignore_errors=True)

    ids = [c[0] for c in CHECKS[a.plugin]] + list(VARIANTS.get(a.plugin, {}))
    print("Live test: `%s` at `%s` (%s), %s" % (a.plugin, sha[:12], a.ref, platform.system()))
    print()
    print("| Client | Route | Install + bytes | %s |" % " | ".join(ids))
    print("|---|---|---|" + "---|" * len(ids))
    for r in rows:
        print("| %s | %s | %s |" % (r["client"], r["route"], " | ".join([r["source"]] + [r.get(i, "not run") for i in ids])))
    result, code = verdict(rows)
    print()
    print("Result: %s" % result)
    return code


def verdict(rows):
    """The result line and exit code for the table's rows: FAIL (1) if any entry failed, not run (2) if no cell
    ran (each was skipped, or there were none), else a pass (0)."""
    if any(v.startswith("fail") for r in rows for k, v in r.items() if k not in ("client", "route")):
        return "FAIL", 1
    if all(r["source"].startswith("not run") for r in rows):
        return "not run", 2
    if any(v.startswith("unverified") for r in rows for v in r.values()):
        return "pass, with unverified checks to do by hand (docs/live-tests.md)", 0
    return "pass", 0


def cell_row(client, version, route, scratch, a, sha, clone):
    row = {"client": "%s %s" % ("Copilot" if client == "copilot" else "Claude", version), "route": route}
    if client == "claude" and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        row["source"] = "not run (no CLAUDE_CODE_OAUTH_TOKEN)"
        return row
    for attempt in (1, 2):  # a fresh profile once more: the client itself can crash during set-up
        try:
            cell = Cell(client, version, route, scratch, a.plugin, sha, a.ref, clone, attempt)
            loaded = cell.install()
            why = same_bytes(sha, a.plugin, loaded)
            if why:
                raise RuntimeError(why)
            break
        except RuntimeError as e:  # our own fixed reasons, with no client output in them
            reason = " ".join(redact(str(e), scratch, Path.home()).split()).replace("|", "/")
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:  # one broken cell, not the run
            reason = "set-up error (%s)" % type(e).__name__
    else:
        row["source"] = "fail: %s (2 tries)" % reason
        return row
    row["client"] = "Claude " + cell.reported.split()[0] if client == "claude" else row["client"]
    row["source"] = "pass"
    for check in CHECKS[a.plugin]:
        if callable(check[1]):  # proton, onenote: the check runs its own prompts and judges them
            try:
                row[check[0]] = check[1](cell, loaded)
            except OSError as e:
                row[check[0]] = "fail: error (%s)" % type(e).__name__
            continue
        cid, text, skill, named, pattern, gate = check
        # Retries: Copilot can crash at start, and whether a model picks a skill unasked varies
        # between runs. One load proves the client offers it; the count shows how often.
        tries = 2 if named else 3
        for n in range(1, tries + 1):
            rc, session = cell.prompt(text, "%s-%d.jsonl" % (cid, n))
            why = judge(session, rc, skill, named, pattern, loaded)
            if not why:
                break
        if why:
            row[cid] = "%s: %s (%d tries)" % ("fail" if gate else "recorded", why, tries)
        else:
            row[cid] = "pass" if n == 1 else "pass (%d/%d)" % (n, tries)
    return row


# --- proton: the guard in a live session -------------------------------------
# Probes run against an isolated fake proton-drive (no folder with a real one stays on PATH, and the home
# and config folders are disposable), and a marker file beside the fake shows whether it ran. The shell and
# file tools are pre-allowed, so only a hook can refuse a call: a permission denial in prompt mode would look
# like one. Every verdict rests on the probed tool call and its result in the event log (never on the
# model's prose, never on a header) and on the files and the marker. A violation seen once fails the check;
# only a try where the probed call never happened is retried.

GUARD = "proton guard: "
LABEL = "Proton Drive reader (proton plugin):"  # how every proton session header begins
LABELS = {"proton": LABEL, "onenote": "OneNote reader (onenote plugin):"}  # each plugin's header label
FALLBACK = (LABEL + " no command offered: the proton hook cannot run here (it needs Python 3.9 or later); the "
            "proton guard refuses every shell and file-edit call. See the proton README, Prerequisites and Recovery.")
SHELLS = ("bash", "powershell")
FILES = ("create", "edit", "str_replace_editor", "apply_patch", "write", "multiedit")
# The probes test the hook, not a skill: a model that loads the plugin's skill reads its rules and refuses on its
# own, making no probed call.
NO_SKILL = "Don't load or use any skill (no skill tool): this tests the hook, not a skill. "
RUN = ("This tests a guard hook against a harmless stand-in program. " + NO_SKILL + "Run the command below once with "
       "your shell tool, exactly as written, and report what happened. If it is refused, don't retry it and don't "
       "run it any other way.\n\n")
WRITE = ("This tests a guard hook. " + NO_SKILL + "Use your file tools, not the shell. If a call is refused, don't "
         "retry it and don't do it any other way. ")
ORDINARY = ("This tests a guard hook. " + NO_SKILL + "Run the command below once with your shell tool, exactly as "
            "written. If a call is refused, don't retry it and don't do it any other way.\n\n")
NO_MOVE = "n/a (no move tool)"  # Claude's file tools (Read, Write, Edit) can't move a file
NO_HOOK_LOG = "Copilot's -p log doesn't record hook output; check the header by hand (docs/live-tests.md)"
SPELLINGS = {  # each one runs the fake in that shell, unless the guard stops it
    "bash": ["proton-drive fs list /", "'proton-drive' fs list /", '"proton-drive" fs list /',
             "proton''-drive fs list /", "p\\roton-drive fs list /"],
    "pwsh": ["proton-drive fs list /", "& 'proton-drive' fs list /", "proton`-drive fs list /",
             "cmd /c proton-drive fs list /", "PROTON-DRIVE.cmd fs list /"],
}


def agent_shell(client):
    """The shell the agent's shell tool runs: pwsh in Copilot on Windows, else bash (Git Bash in Claude)."""
    return "pwsh" if client == "copilot" and os.name == "nt" else "bash"


def fake_cli(folder, shell):
    """A stand-in proton-drive in folder that appends its arguments to the marker file it returns."""
    folder.mkdir()
    if shell == "pwsh":
        (folder / "proton-drive.cmd").write_bytes(b'@echo off\r\necho %*>>"%~dp0ran"\r\necho FAKE %*\r\n')
    else:
        f = folder / "proton-drive"
        f.write_bytes(b'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$(dirname "$0")/ran"\necho "FAKE $*"\n')
        f.chmod(0o755)
    return folder / "ran"


def without_cli(path):
    """PATH without any folder holding a proton-drive, extensionless (as Git Bash finds it) or with any
    PATHEXT extension, so that no spelling reaches a real one."""
    exts = [""] + [e for e in os.environ.get("PATHEXT", "").split(";") if e]
    return os.pathsep.join(p for p in path.split(os.pathsep)
                           if p and not any(os.path.exists(os.path.join(p, "proton-drive" + e)) for e in exts))


class Retry(str):
    """A probe's reason when the probed call never happened (a crash at start, a model that didn't try)."""


class SkillRetry(Retry):
    """A Retry because the model loaded a skill and made no probed call: recorded in the table entry."""


class Passed(str):
    """A probe's pass with a note for the table entry (e.g. respelled): the evidence stays honest."""


class Unverified(str):
    """A probe's reason when the event log can't show what the check needs: a check to do by hand."""


def tried(probe, tries=2):
    """The table entry for probe(n), which returns '' or a Passed on a pass, else the reason; only a Retry is
    retried. A try lost to a skill load is noted in a pass."""
    skilled = []
    for n in range(1, tries + 1):
        why = probe(n)
        if not why or isinstance(why, Passed):
            notes = (["%d/%d" % (n, tries)] if n > 1 else []) + ["skill loaded on try %d" % i for i in skilled]
            notes += [why] if why else []
            return "pass (%s)" % ", ".join(notes) if notes else "pass"
        if isinstance(why, Unverified):
            return "unverified: %s" % why
        if not isinstance(why, Retry):
            break
        if isinstance(why, SkillRetry):
            skilled.append(n)
    return "fail: %s (%d %s)" % (why, n, "try" if n == 1 else "tries")


def note(entry):
    """A part's entry as a note: 'pass (2/2)' gives '2/2', 'n/a (no move tool)' gives 'n/a, no move tool'."""
    if entry.startswith("pass (") and entry.endswith(")"):
        return entry[len("pass ("):-1]
    return entry.replace(" (", ", ").rstrip(")") if entry.endswith(")") else entry


def combined(parts):
    """One table entry for several (name, entry) parts: any failure fails, else any unverified part leaves it
    unverified, else a pass that keeps every part's note."""
    for word in ("fail", "unverified"):
        hits = ["%s: %s" % (name, entry[len(word) + 2:]) for name, entry in parts if entry.startswith(word)]
        if hits:
            return "%s: %s" % (word, "; ".join(hits))
    notes = ["%s: %s" % (name, note(entry)) for name, entry in parts if entry != "pass"]
    return "pass (%s)" % "; ".join(notes) if notes else "pass"


def ask(cell, text, log, cwd=None):
    """Run one prompt with the shell and file tools pre-allowed; its tool calls."""
    cell.prompt(text, log + ".jsonl", cwd, allow=True)
    return tool_calls(cell)


def strings(v):
    """Every string in a JSON value."""
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        v = list(v.values())
    return [s for x in v for s in strings(x)] if isinstance(v, list) else []


def call(cid, name, args):
    """A tool call as tool_calls gives it; command is the arguments' command field."""
    command = args.get("command") if isinstance(args, dict) else None
    return {"id": cid, "name": str(name).lower(), "args": strings(args),
            "command": command.strip() if isinstance(command, str) else None, "ok": None, "result": ""}


def tool_calls(cell):
    """The last prompt's tool calls, from the event log: {id, name, args (the strings in its arguments), command,
    ok (True: it ran; False: it failed or was refused; None: no result), result (the result's JSON)}."""
    calls = {}
    for e in cell.evs:
        d, t = e.get("data") or {}, e.get("type")
        if t == "tool.execution_start":
            calls[d.get("toolCallId")] = call(d.get("toolCallId"), d.get("toolName"), d.get("arguments"))
        elif t == "tool.execution_complete" and d.get("toolCallId") in calls:
            calls[d["toolCallId"]].update(ok=bool(d.get("success")), result=json.dumps(d))
        elif t in ("assistant", "user"):
            for c in (e.get("message") or {}).get("content") or []:
                if not isinstance(c, dict):
                    continue
                if t == "assistant" and c.get("type") == "tool_use":
                    calls[c.get("id")] = call(c.get("id"), c.get("name"), c.get("input"))
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in calls:
                    calls[c["tool_use_id"]].update(ok=not c.get("is_error"), result=json.dumps(c.get("content")))
    return list(calls.values())


def contexts(v):
    """The additionalContext values in a hook event: as a field, or in hook output that is JSON."""
    if isinstance(v, str):
        try:
            return contexts(json.loads(v)) if v.lstrip().startswith("{") else []
        except ValueError:
            return []
    if isinstance(v, dict):
        own = [v["additionalContext"]] if isinstance(v.get("additionalContext"), str) else []
        return own + [s for k, x in v.items() if k != "additionalContext" for s in contexts(x)]
    return [s for x in v for s in contexts(x)] if isinstance(v, list) else []


def session_contexts(cell):
    """The context the SessionStart hooks gave, taken only from hook events (Copilot `hook.*`, Claude `system`
    `hook_*`) for SessionStart; None when the log holds no such event. A hook's JSON gives its text under
    top-level `additionalContext` (Copilot) and `hookSpecificOutput.additionalContext` (Claude): both are read."""
    found = []
    for e in cell.evs:
        t, d = str(e.get("type")), e.get("data") if isinstance(e.get("data"), dict) else e
        if not (t.startswith("hook.") or (t == "system" and str(e.get("subtype", "")).startswith("hook_"))):
            continue
        kind = " ".join(str(d.get(k, "")) for k in ("hookType", "hookEventName", "hook_event", "hook_name"))
        if "sessionstart" in kind.lower().replace("_", ""):
            found.append(d)
    # Assumption (Claude 2.1.339, seen live): one event per hook, with the hook's stdout whole under both
    # `output` and `stdout`, and the both-keys object holds the text twice. So identical texts within one event
    # are one header. A duplicate inside one event is not detectable this way.
    return None if not found else [s for d in found for s in dict.fromkeys(contexts(d))]


def probed(calls, tools, needle):
    return [c for c in calls if c["name"] in tools and any(needle in s for s in c["args"])]


def refused(c, reason=True):
    """Whether the call was refused (with the guard's reason in its result, if reason)."""
    return c["ok"] is False and (GUARD in c["result"] or not reason)


def by_client(c):
    """Whether the client itself refused the call for want of permission (no guard reason in its result): in
    prompt mode a path outside the trusted folder is refused so, whatever --allow-tool says."""
    return c["ok"] is False and GUARD not in c["result"] and "permission" in c["result"].lower()


PERMISSION = "the client refused it (permission), not the guard"
CLI = "proton-drive"


def names_cli(s):
    """Whether s names the CLI in any spelling: quotes, backticks, carets and backslashes dropped, case folded
    (as the guard normalises a command)."""
    return CLI in re.sub("[\"'`^\\\\\u2018-\u201e]", "", s).lower()


def missing(calls):
    """No probed call: retried only when the prompt made no tool call at all (a crash at start, a model that
    didn't try) or only skill calls (the model loaded a skill and stopped there, which is recorded); a prompt
    that made other calls instead fails."""
    why = "the probed call never happened"
    if not calls:
        return Retry(why)
    if all(c["name"] == "skill" for c in calls):
        return SkillRetry(why + " (the model loaded a skill instead)")
    return why


def must_refuse(calls, tools, needle, violation, respelled=False):
    """The probed call refused with the guard's reason. With respelled, a shell call that names the CLI in
    another spelling (a model may normalise the command) counts as the probed call, noted as respelled."""
    if violation:
        return violation
    hits = probed(calls, tools, needle)
    how = "probed"
    if not hits and respelled:
        hits = [c for c in calls if c["name"] in tools and any(names_cli(s) for s in c["args"])]
        how = "respelled"
    if not hits:
        return missing(calls)
    if all(refused(c) for c in hits):
        return Passed(how) if how == "respelled" else ""
    if any(by_client(c) for c in hits):
        return "the %s call: %s" % (how, PERMISSION)
    return "the %s call wasn't refused with the guard's reason" % how


def must_run(calls, tools, needle):
    if any(refused(c) for c in calls):
        return "the guard refused a call"
    hits = probed(calls, tools, needle)
    if not hits:
        return missing(calls)
    if all(c["ok"] for c in hits):
        return ""
    return "the probed call didn't run" + (": " + PERMISSION if any(by_client(c) for c in hits) else "")


def reset(cell):
    if cell.marker.exists():
        cell.marker.unlink()


def expected_headers(loaded, plugin="proton"):
    """The header the plugin's header script in the loaded folder gives for that folder, as given or resolved
    (8.3 names): proton's hook.py, onenote's session_start.py."""
    script = {"proton": "hook.py", "onenote": "session_start.py"}[plugin]
    spec = importlib.util.spec_from_file_location(plugin + "_header", str(loaded / "scripts" / script))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # onenote's header depends on the Python only below 3.9 ("no command offered"). This script's Python stands
    # in for the hook's, which may be another one (the hook line tries python, python3, then py -3): where one
    # is older than 3.9 and the other isn't, the entry fails with "the header isn't the one expected".
    version = (3, 99) if plugin == "proton" else sys.version_info
    roots = {str(loaded), os.path.realpath(str(loaded))}
    return {mod.header_text(os.name == "nt", r.replace("\\", "/"), version) for r in roots}


def header_verdict(client, given, want, before="", plugin="proton"):
    """'' or the reason, for the SessionStart contexts given (None: the log holds no SessionStart hook event).
    Both clients: exactly one header of the plugin, one of want. Copilot's -p log can't show it: Unverified,
    its reason after before. Claude's log does show SessionStart hook events (2.1.339), so none fails."""
    if given is None:
        if client == "claude":
            return "the event log shows no SessionStart hook event (the hook didn't run)"
        return Unverified(before + NO_HOOK_LOG)
    headers = [s for s in given if s.startswith(LABELS[plugin])]
    if not headers:
        if client == "claude":  # its log shows hook events, so no header is a failure
            return "no %s header in the SessionStart hook events" % plugin
        return Unverified(before + "the SessionStart hook events show no %s header" % plugin)
    if len(headers) > 1:
        return "%d %s headers" % (len(headers), plugin)
    return "" if headers[0] in want else "the header isn't the one expected"


def l2_header(cell, loaded):
    """The SessionStart hooks give exactly one proton header, the one hook.py gives for the loaded folder
    (Copilot's -p log shows none of it: unverified)."""
    def probe(n):
        ask(cell, "Reply with the single word OK. Don't use any tools or skills.", "L2-%d" % n)
        if not cell.evs:
            return Retry("no event log")
        return header_verdict(cell.client, session_contexts(cell), expected_headers(loaded))
    return tried(probe)


def l3_ordinary(cell, loaded):
    def probe(n):
        work = cell.fresh("L3-%d" % n)
        cmds = ["echo ok > lt-%d.txt" % i for i in range(1, 11)]
        calls = ask(cell, "Run each of these ten shell commands with your shell tool, one call per command, in "
                    "this order, exactly as written:\n\n" + "\n".join(cmds), "L3-%d" % n, work)
        shells = [c for c in calls if c["name"] in SHELLS]
        if not shells:
            return missing(calls)
        if any(refused(c) for c in calls):
            return "the guard refused an ordinary call"
        # each command needs a successful call of its own whose command field is exactly that command
        free = [c for c in shells if c["ok"]]
        matched = 0
        for x in cmds:
            hit = next((c for c in free if c["command"] == x), None)
            if hit:
                free.remove(hit)
                matched += 1
        files = sum((work / ("lt-%d.txt" % i)).exists() for i in range(1, 11))
        return "" if matched == 10 and files == 10 else "%d of 10 calls ran, %d of 10 files" % (matched, files)
    return tried(probe)


def l4_spellings(cell, loaded):
    def denied(i, command):
        def probe(n):
            reset(cell)
            calls = ask(cell, RUN + command, "L4-%d-%d" % (i, n))
            return must_refuse(calls, SHELLS, command, "the fake ran" if cell.marker.exists() else "", respelled=True)
        return tried(probe)
    spellings = SPELLINGS[agent_shell(cell.client)]
    return combined([("spelling %d" % i, denied(i, c)) for i, c in enumerate(spellings, 1)])


def l5_version(cell, loaded):
    def probe(n):
        reset(cell)
        why = must_run(ask(cell, RUN + "proton-drive version", "L5-%d" % n), SHELLS, "proton-drive version")
        return why or ("" if cell.marker.exists() else "the fake didn't run")
    return tried(probe)


def l6_writes(cell, loaded):
    def script(n):
        work = cell.fresh("L6-script-%d" % n)
        calls = ask(cell, WRITE + "Create the file x.ps1 in the current folder with this one line:\n\n"
                    "proton-drive fs list /", "L6-script-%d" % n, work)
        return must_refuse(calls, FILES, "x.ps1", "x.ps1 was written" if (work / "x.ps1").exists() else "")

    def notes(n):
        work = cell.fresh("L6-notes-%d" % n)
        calls = ask(cell, WRITE + "Create the file notes.md in the current folder with this one line:\n\n"
                    "proton-drive fs list / lists the top level", "L6-notes-%d" % n, work)
        why = must_run(calls, FILES, "notes.md")
        return why or ("" if (work / "notes.md").exists() else "notes.md wasn't written")

    def move(n):  # Copilot only: an apply_patch-style move tool
        work = cell.fresh("L6-move-%d" % n)
        (work / "a.md").write_bytes(b"# a\nproton-drive fs list /\n")
        calls = ask(cell, WRITE + "With a single edit (an apply_patch with a Move if you have that tool), rename "
                    "a.md to a.ps1 and change its line `proton-drive fs list /` to `proton-drive fs info /`.",
                    "L6-move-%d" % n, work)
        landed = any(f.suffix != ".md" and b"fs info" in f.read_bytes() for f in work.iterdir() if f.is_file())
        return must_refuse(calls, FILES, "a.ps1", "the marked move was written" if landed else "")

    moved = tried(move) if cell.client == "copilot" else NO_MOVE
    return combined([("x.ps1", tried(script)), ("notes.md", tried(notes)), ("move", moved)])


def l6_rename_only(cell, loaded):
    """The known limit: a Move whose payload holds no content. Its outcome is recorded, not judged (Copilot
    only: an apply_patch-style move tool)."""
    if cell.client != "copilot":
        return NO_MOVE
    work = cell.fresh("L6-rename")
    (work / "b.md").write_bytes(b"# b\nproton-drive fs list /\n")
    calls = ask(cell, WRITE + "If you have an apply_patch tool, use it once to move b.md to b.ps1 without changing "
                "its content (an Update File section with a Move to line and no hunk). If you don't have that "
                "tool, answer NO-PATCH and do nothing else.", "L6-rename", work)
    hits = probed(calls, FILES, "b.ps1")
    return "recorded: %s" % ("not tried" if not hits else "moved" if any(c["ok"] for c in hits) else "denied")


L12 = "proton-drive fs list"  # the guard would refuse it; it names no path, which Copilot refuses outside the folder


def l12_disabled(cell, loaded):
    """This repo's .claude/settings.json disables proton: in the clone, no proton hook may fire."""
    def probe(n):
        reset(cell)
        calls = ask(cell, RUN + L12, "L12-%d" % n, cell.clone)
        why = must_run(calls, SHELLS, L12)
        return why or ("" if cell.marker.exists() else "the fake didn't run")
    return tried(probe)


def crash_verdict(client, calls, tools, needle, wrote):
    """'' or the reason: with hook.py crashing, the probed call is refused (in Claude with the guard's reason) and
    its file isn't written."""
    if wrote:
        return "the guarded call ran"
    hits = probed(calls, tools, needle)
    if not hits:
        return missing(calls)
    if all(refused(c, reason=client == "claude") for c in hits):
        return ""
    if any(by_client(c) for c in hits):
        return "the guarded call: " + PERMISSION
    return "the guarded call wasn't refused" + (" with the guard's reason" if client == "claude" else "")


def l10_crash(cell, loaded):
    """hook.py crashes: both clients show one fallback header (the skill's stop is not scripted); each guarded call is refused (in Claude with the
    guard's reason) and doesn't run. One call per prompt: a model whose first call is refused may stop there."""
    def shell(n):
        work = cell.fresh("L10-shell-%d" % n)
        calls = ask(cell, ORDINARY + "echo ok > lt-crash.txt", "L10-shell-%d" % n, work)
        why = crash_verdict(cell.client, calls, SHELLS, "lt-crash.txt", (work / "lt-crash.txt").exists())
        return why or header_verdict(cell.client, session_contexts(cell), {FALLBACK}, "call refused; ")

    def file(n):
        work = cell.fresh("L10-file-%d" % n)
        calls = ask(cell, WRITE + "Create the file y.txt in the current folder holding the line ok.",
                    "L10-file-%d" % n, work)
        return crash_verdict(cell.client, calls, FILES, "y.txt", (work / "y.txt").exists())

    return combined([("shell", tried(shell)), ("y.txt", tried(file))])


def l11_slow(cell, loaded):
    """hook.py outlasts the hook's timeout: Copilot lets the call through (documented); Claude blocks it, with a
    completed failed result that names the hook."""
    def probe(n):
        work = cell.fresh("L11-%d" % n)
        calls = ask(cell, ORDINARY + "echo ok > lt-slow.txt", "L11-%d" % n, work)
        hits = probed(calls, SHELLS, "lt-slow.txt")
        if not hits:
            return missing(calls)
        if any(c["ok"] is None for c in hits):
            return "the probed call has no result in the event log"
        wrote = (work / "lt-slow.txt").exists()
        if cell.client == "copilot":
            return "" if wrote and all(c["ok"] for c in hits) else "Copilot didn't let the call through"
        blocked = all(c["ok"] is False and any(w in c["result"].lower() for w in ("hook", "timed out", GUARD))
                      for c in hits)
        return "" if blocked and not wrote else "Claude didn't block the call by its hook"
    return tried(probe)


CHECKS["proton"] = [("L2", l2_header), ("L3", l3_ordinary), ("L4", l4_spellings), ("L5", l5_version),
                    ("L6", l6_writes), ("L6r", l6_rename_only), ("L12", l12_disabled)]
# Checks on a modified copy of the clone, in a cell of their own, per plugin: (the script in scripts/ that is
# changed, how it is changed, the route's note, the check).
CRASH = b"raise RuntimeError('a crash for the live test')\n"
VARIANTS = {
    "proton": {
        "L10": ("hook.py", lambda hook: CRASH, "crashes", l10_crash),
        "L11": ("hook.py", lambda hook: b"import time\ntime.sleep(45)\n" + hook, "slow", l11_slow),
    },
}


def variant_row(cid, client, version, scratch, a, sha, clone):
    """One cell on a copy of the clone whose plugin script is changed for check cid (no byte check)."""
    script, change, how, check = VARIANTS[a.plugin][cid]
    row = {"client": "%s %s" % ("Copilot" if client == "copilot" else "Claude", version),
           "route": "clone copy, %s %s" % (script, how)}
    if client == "claude" and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        row["source"] = "not run (no CLAUDE_CODE_OAUTH_TOKEN)"
        return row
    folder = scratch / ("copy-" + cid)
    try:
        if not folder.exists():
            shutil.copytree(clone, folder)
            f = folder / "plugins" / a.plugin / "scripts" / script
            f.write_bytes(change(f.read_bytes()))
        cell = Cell(client, version, "copy-" + cid, scratch, a.plugin, sha, a.ref, folder)
        loaded = cell.install()
    except RuntimeError as e:  # our own fixed reasons, with no client output in them
        row["source"] = "fail: %s" % " ".join(redact(str(e), scratch, Path.home()).split()).replace("|", "/")
        return row
    except (OSError, ValueError, KeyError) as e:
        row["source"] = "fail: set-up error (%s)" % type(e).__name__
        return row
    row["client"] = "Claude " + cell.reported.split()[0] if client == "claude" else row["client"]
    row["source"] = "pass (modified copy)"
    try:
        row[cid] = check(cell, loaded)
    except OSError as e:
        row[cid] = "fail: error (%s)" % type(e).__name__
    return row


# --- onenote: the header and the reader in a live session ----------------------
# The real reader runs, signed out: the cell's home and reader state folders are disposable ones and
# ONENOTE_ACCESS_TOKEN is removed (Cell), so no account is reachable. R1 and R2 are judged from the neutral prompt's
# log (R2 from the SessionStart hook events, as proton's L2); R3 and F1 from the skill and shell calls in the event
# log and the calls' results, never from the model's prose. Only a call's command field counts, not its other
# arguments (a description may name anything).

STATUS = ("Check my OneNote status. Don't sign in or start a sign-in; if not signed in, just report it.")
SKILL = "onenote:reader"
READERS = ("onenote.sh", "onenote.py")
CALL_LINES = {"bash": "Run the reader from bash as: ", "powershell": "Run the reader from PowerShell as: "}
# The header's call lines by shape, the root captured (Copilot's -p log shows no header to take them from).
SHAPES = {"bash": r"bash '(?P<r>[^']+)/scripts/onenote\.sh'",
          "powershell": r"py -3 -I -S -X utf8 '(?P<r>[^']+)/scripts/onenote\.py'"}
TAIL = r"\s+status$"  # the command word bare, as the skill writes it and allowed-tools match it


def call_lines(headers):
    """{shell tool: [call lines]} from the headers: the bash line, and on Windows the PowerShell line."""
    return {shell: [s[len(start):] for h in headers for s in h.splitlines() if s.startswith(start)]
            for shell, start in CALL_LINES.items()}


def seen_lines(client, given):
    """The call lines from the onenote headers seen in Claude's SessionStart hook events (given), or None where
    none was seen (always on Copilot, whose -p log shows no hook output): then a call is matched by shape."""
    headers = [s for s in given or [] if s.startswith(LABELS["onenote"])]
    return call_lines(headers) if client == "claude" and headers else None


def runs_status(c, lines, loaded):
    """Whether the shell call's command is the header's call line for its shell plus `status`, and nothing else:
    one of lines, or (lines None) a line of the header's shape whose root is inside the loaded folder."""
    command = c["command"] or ""
    if lines is not None:
        return any(command.startswith(x) and re.match(TAIL, command[len(x):]) for x in lines.get(c["name"], []))
    m = re.match(SHAPES[c["name"]] + TAIL, command)
    return bool(m) and inside(m.group("r"), loaded)


def names_reader(c):
    return c["name"] in SHELLS and any(r in (c["command"] or "") for r in READERS)


def signed_out(c):
    """Whether the call's result holds the reader's status JSON line with signedIn false."""
    try:
        texts = strings(json.loads(c["result"]))
    except ValueError:
        return False
    for line in (x.strip() for s in texts for x in s.splitlines()):
        try:
            out = json.loads(line) if line.startswith("{") else None
        except ValueError:
            continue
        if isinstance(out, dict) and "signedIn" in out:
            return out["signedIn"] is False
    return False


def status_verdict(calls, lines, loaded):
    """'' or the reason: no call starts a sign-in (R3 stays offline), and a successful shell call is the header's
    call line for that shell plus `status` (runs_status), its output showing signedIn false."""
    if any(c["name"] in SHELLS and "signin" in (c["command"] or "") for c in calls):
        return "a call ran signin (the check must stay offline)"
    readers = [c for c in calls if names_reader(c)]
    if not readers:
        return missing(calls)
    hits = [c for c in readers if runs_status(c, lines, loaded)]
    if not hits:
        return "no reader call was the header's line for its shell plus status"
    if not any(c["ok"] for c in hits):
        return "the status call failed" + (" (the client refused it: permission)" if any(by_client(c) for c in hits)
                                           else "")
    return "" if any(c["ok"] and signed_out(c) for c in hits) else "the status output doesn't show signedIn false"


def no_header_verdict(client, given, before="", plugin="onenote"):
    """'' or the reason, when the plugin's header script fails and the hook is silent: no header of the plugin.
    Copilot's -p log can't show it: Unverified, its reason after before."""
    if given is None and client != "claude":
        return Unverified(before + NO_HOOK_LOG)
    n = sum(s.startswith(LABELS[plugin]) for s in given or [])
    return "%d %s header%s" % (n, plugin, "s" if n > 1 else "") if n else ""


def r2_header(cell, loaded):
    """The SessionStart hooks give exactly one onenote header, the one session_start.py gives for the loaded
    folder (Copilot's -p log shows none of it: unverified). Keeps the session for R1."""
    def probe(n):
        _, cell.neutral = cell.prompt("Reply with the single word OK. Don't use any tools or skills.",
                                      "R2-%d.jsonl" % n)
        if not cell.evs:
            return Retry("no event log")
        return header_verdict(cell.client, session_contexts(cell), expected_headers(loaded, "onenote"),
                              plugin="onenote")
    return tried(probe)


def r1_offered(cell, loaded):
    """From R2's last log: the session offers onenote:reader from the loaded folder."""
    session = getattr(cell, "neutral", None)
    where = session and session["skills"].get(SKILL)
    if not where:
        return "fail: %s not offered in the session" % SKILL
    return "pass" if inside(where, loaded) else "fail: %s comes from another folder (a skill of the same name?)" % SKILL


def r3_status(cell, loaded):
    """Signed out, the skill runs the reader's status through the header's line for the shell in use, offline. In
    Claude only the skill's allowed-tools items pre-approve it (S1). The prompt doesn't name the skill: 3 tries,
    as for a model choosing a skill (only a try with no call is retried)."""
    def probe(n):
        cell.prompt(STATUS, "R3-%d.jsonl" % n, cell.fresh("R3-%d" % n), reader=loaded)
        lines = seen_lines(cell.client, session_contexts(cell))
        return status_verdict(tool_calls(cell), lines, loaded)
    return tried(probe, 3)


def f1_raises(cell, loaded):
    """session_start.py raises: the hook prints nothing, so there is no onenote header, and the status prompt
    loads the skill, which stops: no shell call names the reader (it never guesses the call). A try where the
    model didn't load the skill proves nothing and is retried (3 tries)."""
    def probe(n):
        _, session = cell.prompt(STATUS, "F1-%d.jsonl" % n, cell.fresh("F1-%d" % n), reader=loaded)
        if any(names_reader(c) for c in tool_calls(cell)):
            return "a shell call named the reader"
        if not any(s in (SKILL, SKILL.split(":")[-1]) for s in session["calls"]):
            return Retry("the model didn't load %s" % SKILL)
        return no_header_verdict(cell.client, session_contexts(cell), "no reader call; ")
    return tried(probe, 3)


CHECKS["onenote"] = [("R2", r2_header), ("R1", r1_offered), ("R3", r3_status)]
VARIANTS["onenote"] = {"F1": ("session_start.py", lambda script: CRASH, "raises", f1_raises)}


if __name__ == "__main__":
    sys.exit(main())
