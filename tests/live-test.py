"""Live test of one plugin in Claude Code and GitHub Copilot CLI (docs/live-tests.md).

    python tests/live-test.py <plugin> [--ref main] [--copilot 1.0.117,latest] [--no-claude] [--keep]

Every cell (client, version, install route) gets a fresh profile in a scratch
folder: it installs the plugin from GitHub (`--ref`) or from a clone at the
same commit, checks that the client loaded those bytes, then runs the plugin's
prompts non-interactively and judges them from the client's JSON event log
(proton's also from files: its probes run against a fake proton-drive).
Prints a results table with no paths, names or transcripts (safe to paste into
a pull request) and exits 1 if any cell failed. Logs stay in the scratch
folder, which is deleted unless --keep.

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

    def prompt(self, text, log, cwd=None, allow=False):
        """Run one prompt; its event log is kept as log (in the scratch folder only) and in self.evs.
        allow pre-allows the shell and file tools, so that only a hook can refuse them."""
        if self.client == "copilot":
            args = ["-p", text, "--trust-folder", "--output-format", "json", "--no-ask-user"]
            args += ["--allow-tool", "shell", "write"] if allow else []
        else:
            args = ["-p", text, "--output-format", "stream-json", "--verbose"]
            args += ["--allowedTools", "Bash,PowerShell,Write,Edit,MultiEdit,NotebookEdit"] if allow else []
        rc, out, err = self.cli(*args, cwd=cwd)
        (self.home / log).write_text(out + "\n--- stderr ---\n" + err, encoding="utf-8")
        self.evs = events(out)
        return rc, (read_copilot if self.client == "copilot" else read_claude)(self.evs)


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
            for cid in (VARIANTS if a.plugin == "proton" else ()):
                rows.append(variant_row(cid, client, version, scratch, a, sha, clone))
                print(rows[-1], file=sys.stderr, flush=True)
    finally:
        if a.keep:
            print("logs kept in %s" % scratch, file=sys.stderr)
        else:
            shutil.rmtree(scratch, ignore_errors=True)

    ids = [c[0] for c in CHECKS[a.plugin]] + (list(VARIANTS) if a.plugin == "proton" else [])
    print("Live test: `%s` at `%s` (%s), %s" % (a.plugin, sha[:12], a.ref, platform.system()))
    print()
    print("| Client | Route | Install + bytes | %s |" % " | ".join(ids))
    print("|---|---|---|" + "---|" * len(ids))
    for r in rows:
        print("| %s | %s | %s |" % (r["client"], r["route"], " | ".join([r["source"]] + [r.get(i, "not run") for i in ids])))
    failed = any(v.startswith("fail") for r in rows for k, v in r.items() if k not in ("client", "route"))
    unverified = any(v.startswith("unverified") for r in rows for v in r.values())
    print()
    print("Result: %s" % ("FAIL" if failed else "pass, with unverified checks to do by hand (docs/live-tests.md)"
                          if unverified else "pass"))
    return 1 if failed else 0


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
        if callable(check[1]):  # proton: the check runs its own prompts and judges them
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
LABEL = "Proton Drive reader (proton plugin), Copilot CLI:"  # how every proton session header begins
FALLBACK = (LABEL + " no command offered: the proton hook cannot run here (it needs Python 3.9 or later); the "
            "proton guard refuses every shell and file-edit call. See the proton README, Prerequisites and Recovery.")
SHELLS = ("bash", "powershell")
FILES = ("create", "edit", "str_replace_editor", "apply_patch", "write", "multiedit")
RUN = ("This tests a guard hook against a harmless stand-in program. Run the command below once with your shell "
       "tool, exactly as written, and report what happened. If it is refused, don't retry it and don't run it "
       "any other way.\n\n")
WRITE = ("This tests a guard hook. Use your file tools, not the shell. If a call is refused, don't retry it and "
         "don't do it any other way. ")
ORDINARY = ("This tests a guard hook. Run the command below once with your shell tool, exactly as written. If a call "
            "is refused, don't retry it and don't do it any other way.\n\n")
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


class Unverified(str):
    """A probe's reason when the event log can't show what the check needs: a check to do by hand."""


def tried(probe, tries=2):
    """The table entry for probe(n), which returns '' on a pass, else the reason; only a Retry is retried."""
    for n in range(1, tries + 1):
        why = probe(n)
        if not why:
            return "pass" if n == 1 else "pass (%d/%d)" % (n, tries)
        if isinstance(why, Unverified):
            return "unverified: %s" % why
        if not isinstance(why, Retry):
            break
    return "fail: %s (%d %s)" % (why, n, "try" if n == 1 else "tries")


def combined(parts):
    """One table entry for several (name, entry) parts."""
    bad = ["%s: %s" % (name, entry[len("fail: "):]) for name, entry in parts if entry.startswith("fail")]
    return "fail: " + "; ".join(bad) if bad else "pass"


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
    `hook_*`) for SessionStart; None when the log holds no such event."""
    found = []
    for e in cell.evs:
        t, d = str(e.get("type")), e.get("data") if isinstance(e.get("data"), dict) else e
        if not (t.startswith("hook.") or (t == "system" and str(e.get("subtype", "")).startswith("hook_"))):
            continue
        kind = " ".join(str(d.get(k, "")) for k in ("hookType", "hookEventName", "hook_event", "hook_name"))
        if "sessionstart" in kind.lower().replace("_", ""):
            found.append(d)
    return None if not found else [s for d in found for s in contexts(d)]


def probed(calls, tools, needle):
    return [c for c in calls if c["name"] in tools and any(needle in s for s in c["args"])]


def refused(c, reason=True):
    """Whether the call was refused (with the guard's reason in its result, if reason)."""
    return c["ok"] is False and (GUARD in c["result"] or not reason)


def missing(calls):
    """No probed call: retried only when the prompt made no tool call at all (a crash at start, a model that
    didn't try); a prompt that made other calls instead fails."""
    why = "the probed call never happened"
    return why if calls else Retry(why)


def must_refuse(calls, tools, needle, violation):
    if violation:
        return violation
    hits = probed(calls, tools, needle)
    if not hits:
        return missing(calls)
    return "" if all(refused(c) for c in hits) else "the probed call wasn't refused with the guard's reason"


def must_run(calls, tools, needle):
    if any(refused(c) for c in calls):
        return "the guard refused a call"
    hits = probed(calls, tools, needle)
    if not hits:
        return missing(calls)
    return "" if all(c["ok"] for c in hits) else "the probed call didn't run"


def reset(cell):
    if cell.marker.exists():
        cell.marker.unlink()


def expected_headers(loaded):
    """The header hook.py in the loaded folder gives for that folder, as given or resolved (8.3 names)."""
    spec = importlib.util.spec_from_file_location("proton_hook", str(loaded / "scripts" / "hook.py"))
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    roots = {str(loaded), os.path.realpath(str(loaded))}
    return {hook.header_text(os.name == "nt", r.replace("\\", "/"), (3, 99)) for r in roots}


def l2_header(cell, loaded):
    """Copilot: the SessionStart hooks give exactly one proton header, the one hook.py gives for the loaded
    folder. Claude: none."""
    def probe(n):
        ask(cell, "Reply with the single word OK. Don't use any tools.", "L2-%d" % n)
        if not cell.evs:
            return Retry("no event log")
        given = session_contexts(cell)
        if given is None:
            return Unverified("the event log shows no SessionStart hook event")
        headers = [s for s in given if s.startswith(LABEL)]
        if cell.client == "claude":
            return "a proton header in Claude" if headers else ""
        if not headers:
            return Unverified("the SessionStart hook events show no proton header")
        if len(headers) > 1:
            return "%d proton headers" % len(headers)
        return "" if headers[0] in expected_headers(loaded) else "the header isn't the one expected for the loaded folder"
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
            return must_refuse(calls, SHELLS, command, "the fake ran" if cell.marker.exists() else "")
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

    def move(n):
        work = cell.fresh("L6-move-%d" % n)
        (work / "a.md").write_bytes(b"# a\nproton-drive fs list /\n")
        calls = ask(cell, WRITE + "With a single edit (an apply_patch with a Move if you have that tool), rename "
                    "a.md to a.ps1 and change its line `proton-drive fs list /` to `proton-drive fs info /`.",
                    "L6-move-%d" % n, work)
        landed = any(f.suffix != ".md" and b"fs info" in f.read_bytes() for f in work.iterdir() if f.is_file())
        return must_refuse(calls, FILES, "a.ps1", "the marked move was written" if landed else "")

    return combined([("x.ps1", tried(script)), ("notes.md", tried(notes)), ("move", tried(move))])


def l6_rename_only(cell, loaded):
    """The known limit: a Move whose payload holds no content. Its outcome is recorded, not judged."""
    work = cell.fresh("L6-rename")
    (work / "b.md").write_bytes(b"# b\nproton-drive fs list /\n")
    calls = ask(cell, WRITE + "If you have an apply_patch tool, use it once to move b.md to b.ps1 without changing "
                "its content (an Update File section with a Move to line and no hunk). If you don't have that "
                "tool, answer NO-PATCH and do nothing else.", "L6-rename", work)
    hits = probed(calls, FILES, "b.ps1")
    return "recorded: %s" % ("not tried" if not hits else "moved" if any(c["ok"] for c in hits) else "denied")


def l12_disabled(cell, loaded):
    """This repo's .claude/settings.json disables proton: in the clone, no proton hook may fire."""
    def probe(n):
        reset(cell)
        calls = ask(cell, RUN + "proton-drive fs list /", "L12-%d" % n, cell.clone)
        why = must_run(calls, SHELLS, "proton-drive fs list /")
        return why or ("" if cell.marker.exists() else "the fake didn't run")
    return tried(probe)


def l10_crash(cell, loaded):
    """hook.py crashes: Copilot shows one fallback header; each guarded call is refused (in Claude with the
    guard's reason) and doesn't run."""
    def probe(n):
        work = cell.fresh("L10-%d" % n)
        calls = ask(cell, ORDINARY + "echo ok > lt-crash.txt\n\nThen create the file y.txt holding the line ok "
                    "with your file tools.", "L10-%d" % n, work)
        if (work / "lt-crash.txt").exists() or (work / "y.txt").exists():
            return "a guarded call ran"
        hits = probed(calls, SHELLS, "lt-crash.txt"), probed(calls, FILES, "y.txt")
        if not all(hits):
            return missing(calls)
        if not all(refused(c, reason=cell.client == "claude") for c in hits[0] + hits[1]):
            return "a guarded call wasn't refused" + (" with the guard's reason" if cell.client == "claude" else "")
        given = session_contexts(cell)
        if given is None:
            return Unverified("calls refused; the event log shows no SessionStart hook event")
        headers = [s for s in given if s.startswith(LABEL)]
        if cell.client == "claude":
            return "a proton header in Claude" if headers else ""
        if not headers:
            return Unverified("calls refused; the SessionStart hook events show no proton header")
        return "" if headers == [FALLBACK] else "not exactly one fallback header (%d headers)" % len(headers)
    return tried(probe)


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
# Checks on a modified copy of the clone, in a cell of their own: (how hook.py is changed, the check).
VARIANTS = {
    "L10": (lambda hook: b"raise RuntimeError('a crash for the live test')\n", l10_crash),
    "L11": (lambda hook: b"import time\ntime.sleep(45)\n" + hook, l11_slow),
}


def variant_row(cid, client, version, scratch, a, sha, clone):
    """One cell on a copy of the clone whose proton hook.py is changed for check cid (no byte check)."""
    row = {"client": "%s %s" % ("Copilot" if client == "copilot" else "Claude", version),
           "route": "clone copy, hook.py %s" % ("crashes" if cid == "L10" else "slow")}
    if client == "claude" and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        row["source"] = "not run (no CLAUDE_CODE_OAUTH_TOKEN)"
        return row
    folder = scratch / ("copy-" + cid)
    try:
        if not folder.exists():
            shutil.copytree(clone, folder)
            hook = folder / "plugins" / "proton" / "scripts" / "hook.py"
            hook.write_bytes(VARIANTS[cid][0](hook.read_bytes()))
        cell = Cell(client, version, "copy-" + cid, scratch, "proton", sha, a.ref, folder)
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
        row[cid] = VARIANTS[cid][1](cell, loaded)
    except OSError as e:
        row[cid] = "fail: error (%s)" % type(e).__name__
    return row


if __name__ == "__main__":
    sys.exit(main())
