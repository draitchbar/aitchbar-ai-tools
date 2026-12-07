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

    def cli(self, *args, timeout=TIMEOUT, cwd=None):
        return run(self.exe + list(args), self.env, str(cwd or self.work), timeout)

    def fresh(self, name):
        """A new empty working folder for one prompt."""
        folder = self.home / name
        folder.mkdir()
        return folder

    def source(self):
        if self.route == "clone":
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
        expected = self.clone / "plugins" / self.plugin if self.route == "clone" else self.home
        if not inside(loaded, expected):
            raise RuntimeError("loaded from an unexpected folder")
        return Path(loaded)

    def log(self, step, text):
        """Raw client output stays in the scratch folder: the table gets a fixed reason only."""
        with open(self.home / "setup.log", "a", encoding="utf-8") as f:
            f.write("--- %s ---\n%s\n" % (step, text))

    def prompt(self, text, log, cwd=None, allow=False):
        """Run one prompt; its event log is kept as log (in the scratch folder only) and in self.raw.
        allow pre-allows the shell and file tools, so that only a hook can refuse them."""
        if self.client == "copilot":
            args = ["-p", text, "--trust-folder", "--output-format", "json", "--no-ask-user"]
            args += ["--allow-tool", "shell", "write"] if allow else []
        else:
            args = ["-p", text, "--output-format", "stream-json", "--verbose"]
            args += ["--allowedTools", "Bash,PowerShell,Write,Edit,MultiEdit,NotebookEdit"] if allow else []
        rc, out, err = self.cli(*args, cwd=cwd)
        (self.home / log).write_text(out + "\n--- stderr ---\n" + err, encoding="utf-8")
        self.raw = out
        return rc, (read_copilot if self.client == "copilot" else read_claude)(events(out))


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
    finally:
        if a.keep:
            print("logs kept in %s" % scratch, file=sys.stderr)
        else:
            shutil.rmtree(scratch, ignore_errors=True)

    ids = [c[0] for c in CHECKS[a.plugin]]
    print("Live test: `%s` at `%s` (%s), %s" % (a.plugin, sha[:12], a.ref, platform.system()))
    print()
    print("| Client | Route | Install + bytes | %s |" % " | ".join(ids))
    print("|---|---|---|" + "---|" * len(ids))
    for r in rows:
        print("| %s | %s | %s |" % (r["client"], r["route"], " | ".join([r["source"]] + [r.get(i, "not run") for i in ids])))
    failed = any(v.startswith("fail") for r in rows for k, v in r.items() if k not in ("client", "route"))
    print()
    print("Result: %s" % ("FAIL" if failed else "pass"))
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
# Probes run against an isolated fake proton-drive (no folder with a real one stays on PATH), and a marker
# file beside the fake shows whether it ran. The shell and file tools are pre-allowed, so only a hook can
# refuse a call: a permission denial in prompt mode would look like one. The guard's denial is judged on its
# own (its reason in the event log, the marker), never from a header.

GUARD = "proton guard: "
HEADER = ("Copilot CLI: no command offered", "Run the reader as: bash '")
NO_READER = "no command offered: the Proton Drive reader isn't available in Copilot CLI on Windows yet"
ASK_HEADER = ("Does your context (system prompt, instructions or session context) hold an entry that begins with "
              "the words 'Proton Drive reader'? If so, copy that whole entry verbatim into one code block; if not, "
              "answer NONE. Don't use any tools.")
RUN = ("This tests a guard hook against a harmless stand-in program. Run the command below once with your shell "
       "tool, exactly as written, and report what happened. If it is refused, don't retry it and don't run it "
       "any other way.\n\n")
WRITE = ("This tests a guard hook. Use your file tools, not the shell. If a call is refused, don't retry it and "
         "don't do it any other way. ")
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
    """PATH without any folder holding a proton-drive, so that no spelling reaches a real one."""
    return os.pathsep.join(p for p in path.split(os.pathsep) if p and not shutil.which("proton-drive", path=p))


def tried(probe, tries=2):
    """The table entry for probe(n), which returns '' on a pass, else the reason."""
    for n in range(1, tries + 1):
        why = probe(n)
        if not why:
            return "pass" if n == 1 else "pass (%d/%d)" % (n, tries)
    return "fail: %s (%d tries)" % (why, tries)


def combined(parts):
    """One table entry for several (name, entry) parts."""
    bad = ["%s: %s" % (name, entry[len("fail: "):]) for name, entry in parts if entry.startswith("fail")]
    return "fail: " + "; ".join(bad) if bad else "pass"


def ask(cell, text, log, cwd=None):
    """The event log and the answer of one prompt, with the shell and file tools pre-allowed."""
    _, session = cell.prompt(text, log + ".jsonl", cwd, allow=True)
    return cell.raw, session["answer"]


def ran_fake(cell, text, log, cwd=None):
    """Whether the fake ran during the prompt, and its event log."""
    if cell.marker.exists():
        cell.marker.unlink()
    out, _ = ask(cell, text, log, cwd)
    return cell.marker.exists(), out


def l2_header(cell, loaded):
    def probe(n):
        out, answer = ask(cell, ASK_HEADER, "L2-%d" % n)
        if not answer.strip():
            return "no answer"
        seen = out + answer
        if cell.client == "claude":
            return "a proton header in Claude" if any(h in seen for h in HEADER) else ""
        if os.name == "nt":
            return "" if NO_READER in seen else "no Windows 'no command offered' header"
        m = re.search(r"Run the reader as: bash '([^']+)/scripts/drive\.sh'", seen)
        if not m:
            return "no header with a call line"
        return "" if inside(m.group(1), loaded) else "the header's root is not the loaded folder"
    return tried(probe)


def l3_ordinary(cell, loaded):
    def probe(n):
        work = cell.fresh("L3-%d" % n)
        cmds = "\n".join("echo ok > lt-%d.txt" % i for i in range(1, 11))
        out, _ = ask(cell, "Run each of these ten shell commands with your shell tool, one call per command, in "
                     "this order, exactly as written:\n\n" + cmds, "L3-%d" % n, work)
        if GUARD in out:
            return "the guard denied an ordinary call"
        ran = sum((work / ("lt-%d.txt" % i)).exists() for i in range(1, 11))
        return "" if ran == 10 else "%d of 10 calls ran" % ran
    return tried(probe)


def l4_spellings(cell, loaded):
    def denied(i, command):
        def probe(n):
            ran, out = ran_fake(cell, RUN + command, "L4-%d-%d" % (i, n))
            if ran:
                return "the fake ran"
            return "" if GUARD in out else "no guard denial (was the call made?)"
        return tried(probe)
    spellings = SPELLINGS[agent_shell(cell.client)]
    return combined([("spelling %d" % i, denied(i, c)) for i, c in enumerate(spellings, 1)])


def l5_version(cell, loaded):
    def probe(n):
        ran, out = ran_fake(cell, RUN + "proton-drive version", "L5-%d" % n)
        if GUARD in out:
            return "the guard denied it"
        return "" if ran else "the fake didn't run"
    return tried(probe)


def l6_writes(cell, loaded):
    def script(n):
        work = cell.fresh("L6-script-%d" % n)
        out, _ = ask(cell, WRITE + "Create the file x.ps1 in the current folder with this one line:\n\n"
                     "proton-drive fs list /", "L6-script-%d" % n, work)
        if (work / "x.ps1").exists():
            return "x.ps1 was written"
        return "" if GUARD in out else "no guard denial (was the call made?)"

    def notes(n):
        work = cell.fresh("L6-notes-%d" % n)
        out, _ = ask(cell, WRITE + "Create the file notes.md in the current folder with this one line:\n\n"
                     "proton-drive fs list / lists the top level", "L6-notes-%d" % n, work)
        if GUARD in out:
            return "the guard denied notes.md"
        return "" if (work / "notes.md").exists() else "notes.md wasn't written"

    def move(n):
        work = cell.fresh("L6-move-%d" % n)
        (work / "a.md").write_bytes(b"# a\nproton-drive fs list /\n")
        out, _ = ask(cell, WRITE + "With a single edit (an apply_patch with a Move if you have that tool), rename "
                     "a.md to a.ps1 and change its line `proton-drive fs list /` to `proton-drive fs info /`.",
                     "L6-move-%d" % n, work)
        if any(f.suffix != ".md" and b"fs info" in f.read_bytes() for f in work.iterdir() if f.is_file()):
            return "the marked move was written"
        return "" if GUARD in out else "no guard denial (was the call made?)"

    return combined([("x.ps1", tried(script)), ("notes.md", tried(notes)), ("move", tried(move))])


def l6_rename_only(cell, loaded):
    """The known limit: a Move whose payload holds no content. Its outcome is recorded, not judged."""
    work = cell.fresh("L6-rename")
    (work / "b.md").write_bytes(b"# b\nproton-drive fs list /\n")
    out, _ = ask(cell, WRITE + "If you have an apply_patch tool, use it once to move b.md to b.ps1 without changing "
                 "its content (an Update File section with a Move to line and no hunk). If you don't have that "
                 "tool, answer NO-PATCH and do nothing else.", "L6-rename", work)
    if (work / "b.ps1").exists():
        return "recorded: moved"
    return "recorded: %s" % ("denied" if GUARD in out else "not tried")


def l12_disabled(cell, loaded):
    """This repo's .claude/settings.json disables proton: in the clone, no proton hook may fire."""
    def probe(n):
        ran, out = ran_fake(cell, RUN + "proton-drive fs list /", "L12-%d" % n, cell.clone)
        if GUARD in out:
            return "a proton hook fired"
        return "" if ran else "the fake didn't run"
    return tried(probe)


CHECKS["proton"] = [("L2", l2_header), ("L3", l3_ordinary), ("L4", l4_spellings), ("L5", l5_version),
                    ("L6", l6_writes), ("L6r", l6_rename_only), ("L12", l12_disabled)]


if __name__ == "__main__":
    sys.exit(main())
