"""Live test of one plugin in Claude Code and GitHub Copilot CLI (docs/live-tests.md).

    python tests/live-test.py <plugin> [--ref main] [--copilot latest] [--route github] [--no-claude] [--keep]
                              [--proton-list-path PATH] [--proton-walk-root ROOT]

Every cell (client, version, install route) gets a fresh profile in a scratch
folder: it installs the plugin from GitHub (`--ref`) or from a clone at the
same commit, checks that the client loaded those bytes, then runs the plugin's
prompts non-interactively and judges them from the client's JSON event log
(proton's also from files: its guard probes run against a fake proton-drive,
its MCP checks the user's real one and sign-in through its MCP server;
onenote's run the real reader, signed out, with its state isolated, and its
MCP server through uv, with a PreToolUse capture hook in the profile).
Prints a results table with no paths, names or transcripts (safe to paste into
a pull request) and exits 1 if any cell failed, 2 if no cell ran ("Result: not
run"). Logs stay in the scratch folder, which is deleted unless --keep.

Claude cells need CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`): a fresh
profile is not signed in. Copilot uses your existing sign-in. The MCP checks
need uv on PATH; proton's also proton-drive. Standard library only; runs on Windows and Linux."""

import argparse
import calendar
import datetime
import getpass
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
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SLUG = "draitchbar/aitchbar-ai-tools"
MARKET = "aitchbar-ai-tools"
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


KEEP_CLAUDE_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH")


def client_env(environ):
    """The environment a cell's client starts from: without the variables a Claude Code session sets for its own
    children (CLAUDECODE, CLAUDE_CODE_*: session id, messaging socket, folder settings), as this script may run
    inside one; the sign-in token and Git Bash's path are kept."""
    return {k: v for k, v in environ.items()
            if k != "CLAUDECODE" and (not k.startswith("CLAUDE_CODE_") or k in KEEP_CLAUDE_VARS)}


class Cell:
    def __init__(self, client, version, route, scratch, plugin, sha, ref, clone, attempt=1):
        self.client, self.version, self.route, self.plugin = client, version, route, plugin
        self.sha, self.ref, self.clone = sha, ref, clone
        self.home = scratch / ("lt-%s-%s-%s-%d" % (client, version, route, attempt))
        self.work = self.home / "work"
        self.env = client_env(os.environ)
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
        self.mcp_env = self.env  # the environment of the MCP checks' prompts: onenote's is the cell's own
        if plugin == "proton":  # the clients were found above, on the full PATH
            # The MCP checks (M1-M4) need the user's real proton-drive and its sign-in: their prompts get PATH and
            # the home and config folders as they are (only the client's profile is the cell's). Every other
            # prompt, the guard probes', gets the isolated environment below.
            self.mcp_env = dict(self.env)
            self.marker = fake_cli(self.home / "fakebin", fake_shells(client))
            self.env["PATH"] = str(self.marker.parent) + os.pathsep + without_cli(self.env.get("PATH", ""))
            # No real Proton config is reachable either: every home and config folder is a disposable one.
            for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                      "XDG_STATE_HOME", "XDG_CACHE_HOME"):
                self.env[k] = str(self.home / "userhome")
            (self.home / "userhome").mkdir()
            # py finds the machine's Pythons all the same (PY_ENV); its automatic installs are off.
            self.env.update(PY_ENV, PYTHON_MANAGER_AUTOMATIC_INSTALL="false")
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
            # uv in a cell uses the machine's own cache and Pythons (found before the home moved): no download.
            self.env.update(UV_ENV)
            self.env.update(PY_ENV, PYTHON_MANAGER_AUTOMATIC_INSTALL="false")  # as for proton
            rc, out, err = run(["uv", "--version"], self.env, str(self.work), 60)
            self.log("uv --version", out + err)
            self.capture = install_capture(self.home, client, self.home / "home")

    def cli(self, *args, timeout=TIMEOUT, cwd=None, env=None):
        return run(self.exe + list(args), env or self.env, str(cwd or self.work), timeout)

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
        if self.plugin == "onenote" and not capture_installed(self.home / "home", self.client, self.capture):
            raise RuntimeError("the capture hook is gone from the profile after install")
        return Path(loaded)

    def log(self, step, text):
        """Raw client output stays in the scratch folder: the table gets a fixed reason only."""
        with open(self.home / "setup.log", "a", encoding="utf-8") as f:
            f.write("--- %s ---\n%s\n" % (step, text))

    def prompt(self, text, log, cwd=None, allow=False, reader=None, mcp=False, timeout=TIMEOUT):
        """Run one prompt; its event log is kept as log (in the scratch folder only) and in self.evs.
        allow: a guard probe; reader: a reader plugin's folder; mcp: one server's MCP tools only (prompt_args),
        run with the MCP environment (mcp_env)."""
        if mcp and self.client == "claude" and self.mcp_env is not self.env:
            # Claude caches a server that failed to start (in the guard probes' isolated environment, uv and the
            # CLI aren't on PATH) and reports it as failed in later sessions without trying again: forget it.
            (self.home / "home" / "mcp-needs-auth-cache.json").unlink(missing_ok=True)
        rc, out, err = self.cli(*prompt_args(self.client, text, allow, reader, mcp), cwd=cwd, timeout=timeout,
                                env=self.mcp_env if mcp else None)
        (self.home / log).write_text(out + "\n--- stderr ---\n" + err, encoding="utf-8")
        self.evs = events(out)
        return rc, (read_copilot if self.client == "copilot" else read_claude)(self.evs)


def prompt_args(client, text, allow=False, reader=None, mcp=False):
    """A prompt's command-line arguments. allow marks a guard probe: the shell and file tools are pre-allowed, so
    that only a hook can refuse them, and the skill tool is taken away, so that the model can't load
    proton:drive, read its rules and refuse the probed call on its own (Copilot's automatic model did so in
    every try despite NO_SKILL). reader, a reader plugin's folder, marks a prompt the skill answers with a
    reader call (onenote's R3, F1): the skill tool stays; in Claude only the skill tool is pre-allowed (in
    prompt mode a skill load needs approval too), so only the skill's own allowed-tools items can approve a
    reader call (S1; anything else, sign-in included, is refused in prompt mode); in Copilot the shell tool
    is pre-allowed and the folder reachable (in prompt mode it refuses a path outside the trusted folder
    whatever --allow-tool says). In both, onenote's MCP tools are taken away, so that the model can't answer
    with the server's status tool instead of the skill and the shell. A guard probe also has proton's MCP
    tools taken away: with the fake first on PATH, a server call could run the fake and set the marker. mcp
    marks a prompt for one server's MCP tools (onenote's M2, M3; proton's M1-M4; True is onenote): those are
    pre-allowed and the skill and shell tools taken away, so only MCP is left to the model."""
    server = MCP_SERVER if mcp is True else mcp
    if client == "copilot":
        args = ["-p", text, "--trust-folder", "--output-format", "json", "--no-ask-user"]
        if mcp:  # one --allow-tool per tool: the list goes straight to subprocess, no shell, so no quotes
            allow = [x for t in SERVERS[server] for x in ("--allow-tool", "%s(%s)" % (server, t))]
            return args + allow + ["--excluded-tools", "skill", "bash", "powershell"]
        if reader:
            return args + ["--excluded-tools"] + [TOOL_NAMES["copilot"] % t for t in MCP_TOOLS] + [
                "--allow-tool", "shell", "--add-dir", str(reader)]
        return args + (["--allow-tool", "shell", "write", "--excluded-tools", "skill"] +
                       ["%s-%s" % (PROTON, t) for t in PROTON_TOOLS] if allow else [])
    args = ["-p", text, "--output-format", "stream-json", "--verbose"]
    if mcp:
        return args + ["--allowedTools", claude_prefix(server) + "*", "--disallowedTools", "Skill,Bash,PowerShell"]
    if reader:
        return args + ["--allowedTools", "Skill", "--disallowedTools", CLAUDE_MCP + "*"]
    return args + (["--allowedTools", "Bash,PowerShell,Write,Edit,MultiEdit,NotebookEdit",
                    "--disallowedTools", "Skill," + claude_prefix(PROTON) + "*"] if allow else [])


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
    ap.add_argument("--copilot", default="latest", help="Copilot versions, comma-separated (default: the current one); '' for none")
    ap.add_argument("--route", choices=("github", "clone"), default="github", help="install route (default github)")
    ap.add_argument("--no-claude", action="store_true")
    ap.add_argument("--keep", action="store_true", help="keep the scratch folder and its logs")
    ap.add_argument("--proton-list-path", default=os.environ.get("PROTON_LT_LIST_PATH"),
                    help="proton M3: a remote folder whose path holds a space and ' (env PROTON_LT_LIST_PATH)")
    ap.add_argument("--proton-walk-root", default=os.environ.get("PROTON_LT_WALK_ROOT"),
                    help="proton M4: a remote folder of about 50 folders (env PROTON_LT_WALK_ROOT)")
    a = ap.parse_args(argv)
    if a.plugin == "proton":
        why = remote_args_error(a.proton_list_path, a.proton_walk_root)
        if why:
            ap.error(why)
        PROTON_ARGS.update(list_path=a.proton_list_path, walk_root=a.proton_walk_root)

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
        # onenote's clone route loads the plugin from a folder with a space in its path (the header, .mcp.json
        # and the server path must cope with one).
        clone = scratch / ("onenote clone" if a.plugin == "onenote" else "clone")
        if a.plugin == "onenote":
            UV_ENV.update(uv_dirs(dict(os.environ), str(scratch)))
        if a.plugin in ("onenote", "proton") and os.name == "nt":
            PY_ENV.update(py_config(dict(os.environ), scratch))
        subprocess.run(["git", "clone", "-q", "--no-checkout", str(REPO), str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "checkout", "-q", sha], check=True)
        for client, version in clients:
            rows.append(cell_row(client, version, a.route, scratch, a, sha, clone))
            print(rows[-1], file=sys.stderr, flush=True)
            for cid in VARIANTS.get(a.plugin, {}):
                rows.append(variant_row(cid, client, version, scratch, a, sha, clone))
                print(rows[-1], file=sys.stderr, flush=True)
    finally:
        if a.keep:
            print("logs kept in %s" % scratch, file=sys.stderr)
            for f in sorted(scratch.glob("M3-*-payload*.json")):
                print("M3 payload (allowlist-redacted%s): %s" % (", from a failed verdict" if ".FAILED" in f.name
                                                                 else "", f), file=sys.stderr)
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
    """The shell whose CLI spellings L4 probes: pwsh in Copilot on Windows, else bash (Git Bash in Claude)."""
    return "pwsh" if client == "copilot" and os.name == "nt" else "bash"


def fake_shells(client, windows=os.name == "nt"):
    """The shells the agent's shell tools run, each needing its own stand-in: on Windows pwsh in Copilot, Git Bash
    and PowerShell in Claude (both tools are pre-allowed in a probe); elsewhere bash."""
    if not windows:
        return ("bash",)
    return ("pwsh",) if client == "copilot" else ("bash", "pwsh")


def fake_cli(folder, shells):
    """A stand-in proton-drive in folder for each of shells (pwsh: a .cmd; bash: a shell script, which Git Bash
    finds before the .cmd and PowerShell never runs), each appending its arguments to the marker file it returns."""
    folder.mkdir()
    if "pwsh" in shells:
        (folder / "proton-drive.cmd").write_bytes(b'@echo off\r\necho %*>>"%~dp0ran"\r\necho FAKE %*\r\n')
    if "bash" in shells:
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
    prompt mode a path outside the trusted folder is refused so, whatever --allow-tool says. Claude words a
    refused call either way ("requested permissions", "This command requires approval")."""
    text = c["result"].lower()
    return c["ok"] is False and GUARD not in c["result"] and ("permission" in text or "requires approval" in text)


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
STATUS_NAMED = "/onenote:reader " + STATUS  # R3: the skill named, so the check doesn't hang on the model's choice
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


def status_object(result):
    """The reader's status JSON object in a call's result (the result's JSON), or None."""
    try:
        texts = strings(json.loads(result))
    except ValueError:
        return None
    for line in (x.strip() for s in texts for x in s.splitlines()):
        try:
            out = json.loads(line) if line.startswith("{") else None
        except ValueError:
            continue
        if isinstance(out, dict) and "signedIn" in out:
            return out
    return None


def signed_out(c):
    """Whether the call's result holds the reader's status JSON line with signedIn false."""
    out = status_object(c["result"])
    return out is not None and out["signedIn"] is False


SIGNIN = "a call ran signin (the check must stay offline)"


def status_verdict(calls, lines, loaded):
    """'' or the reason: no call starts a sign-in (R3 stays offline), and a successful shell call is the header's
    call line for that shell plus `status` (runs_status), its output showing signedIn false."""
    if any(c["name"] in SHELLS and "signin" in (c["command"] or "") for c in calls):
        return SIGNIN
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
        cell.neutral_evs = cell.evs  # for M1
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
    Claude only the skill's allowed-tools items pre-approve it (S1). The prompt names the skill (STATUS_NAMED):
    whether a model picks it unasked is R4's question, not this gate's (Claude's model ran the header's line
    without the skill in every try of a Linux run, and Claude refused it). 2 tries; only a try with no call is
    retried."""
    def probe(n):
        cell.prompt(STATUS_NAMED, "R3-%d.jsonl" % n, cell.fresh("R3-%d" % n), reader=loaded)
        lines = seen_lines(cell.client, session_contexts(cell))
        return status_verdict(tool_calls(cell), lines, loaded)
    return tried(probe)


def r4_chooses(cell, loaded):
    """Recorded, not a gate: for the status prompt that doesn't name the skill, whether the model loads
    onenote:reader (3 tries, as for any check that relies on the model's choice). A miss is recorded, noting
    when the model ran the reader itself; a sign-in still fails (the check must stay offline)."""
    def probe(n):
        _, session = cell.prompt(STATUS, "R4-%d.jsonl" % n, cell.fresh("R4-%d" % n), reader=loaded)
        calls = tool_calls(cell)
        if any(c["name"] in SHELLS and "signin" in (c["command"] or "") for c in calls):
            return SIGNIN
        if skill_loaded(session):
            return ""
        return Retry("the model didn't load %s%s" % (SKILL, "; it ran the reader itself"
                                                         if any(names_reader(c) for c in calls) else ""))
    entry = tried(probe, 3)
    return "recorded: " + entry[len("fail: "):] if entry.startswith("fail: ") and SIGNIN not in entry else entry


def skill_loaded(session):
    """Whether the prompt loaded onenote:reader (Claude by its full name, Copilot by its short one)."""
    return any(s in (SKILL, SKILL.split(":")[-1]) for s in session["calls"])


def f1_raises(cell, loaded):
    """session_start.py raises: the hook prints nothing, so there is no onenote header, and the status prompt
    loads the skill, which stops: no shell call names the reader (it never guesses the call). A try where the
    model didn't load the skill proves nothing and is retried (3 tries)."""
    def probe(n):
        _, session = cell.prompt(STATUS, "F1-%d.jsonl" % n, cell.fresh("F1-%d" % n), reader=loaded)
        if any(names_reader(c) for c in tool_calls(cell)):
            return "a shell call named the reader"
        if not skill_loaded(session):
            return Retry("the model didn't load %s" % SKILL)
        return no_header_verdict(cell.client, session_contexts(cell), "no reader call; ")
    return tried(probe, 3)


# --- onenote: the MCP server in a live session (the gate, X1-X3) ----------------------
# The plugin's .mcp.json starts the server with uv: each onenote cell gets the machine's real UV_CACHE_DIR and
# UV_PYTHON_INSTALL_DIR (UV_ENV, resolved before Cell moves the home), so uv never downloads a Python there. M1 is
# judged from R2's neutral log, M2 and M3 from the MCP calls in their own logs, and M3 also from what a PreToolUse
# capture hook in the disposable profile wrote (a generic hook check: it records, it never decides). Never from
# the model's prose. The M3 payload is written allowlist-redacted, and only when no spelling of the home folder,
# the scratch folder or the user name is left in it.

MCP_SERVER = "onenote"
MCP_TOOLS = ("status", "notebooks", "sections", "pages", "recent", "search", "page", "section-export", "files")
CLAUDE_MCP = "mcp__plugin_onenote_onenote__"  # Claude's plugin tool names: mcp__plugin_<plugin>_<server>__<tool>
TOOL_NAMES = {"claude": CLAUDE_MCP + "%s", "copilot": MCP_SERVER + "-%s"}
PROTON = "proton"
PROTON_TOOLS = ("status", "list", "info", "size", "changed", "download")  # drive.py's OPS
SERVERS = {MCP_SERVER: MCP_TOOLS, PROTON: PROTON_TOOLS}


def claude_prefix(server):
    """Claude's plugin tool names: mcp__plugin_<plugin>_<server>__<tool> (each server's key is its plugin's name)."""
    return "mcp__plugin_%s_%s__" % (server, server)


def mcp_name(client, server, tool):
    """A server's tool as the client names it: Claude mcp__plugin_<server>_<server>__<tool>, Copilot <server>-<tool>."""
    return (claude_prefix(server) if client == "claude" else server + "-") + tool


UV_ENV = {}  # UV_CACHE_DIR, UV_PYTHON_INSTALL_DIR: main fills it for onenote
PY_ENV = {}  # PYTHON_MANAGER_CONFIG: main fills it for onenote and proton, on Windows
NO_UV = "fail: no uv on PATH"
M2_PROMPT = "Use the onenote MCP tool `status` once and report `signedIn`. Use no other tool."
M3_WANT = {"id": "0-abc!1-x", "out_dir": "~/.cache/onenote-lt/out", "walk": "~/.cache/onenote-lt/walk.tsv"}
M3_PROMPT = ("Call the onenote MCP tool `page` once with exactly: id `%(id)s`, out_dir `%(out_dir)s`, walk "
             "`%(walk)s`. Report the result; don't retry." % M3_WANT)
CAPTURE_DIRS = {"PreToolUse": "captures", "preToolUse": "captures-native"}  # Copilot: one folder per event
KEEP = ("hook_event_name", "hookEventName", "tool_name", "toolName", "tool_input", "toolArgs")
CAPTURE = b"""import os
import sys
try:  # the payload as it came, unparsed, as <n>.json; prints nothing and always exits 0 (no decision)
    data = sys.stdin.buffer.read()
    n = 1
    while True:
        try:
            fd = os.open(os.path.join(sys.argv[1], "%d.json" % n),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
            break
        except FileExistsError:
            n += 1
    with os.fdopen(fd, "wb") as f:
        f.write(data)
except Exception:
    pass
sys.exit(0)
"""


def uv_dirs(env, cwd):
    """The machine's uv cache and Python install folders ({UV_CACHE_DIR, UV_PYTHON_INSTALL_DIR}); {} without uv."""
    out = {}
    for var, cmd in (("UV_CACHE_DIR", ["uv", "cache", "dir"]), ("UV_PYTHON_INSTALL_DIR", ["uv", "python", "dir"])):
        rc, text, _ = run(cmd, env, cwd, 60)
        if rc == 0 and text.strip():
            out[var] = text.strip().splitlines()[-1]
    return out


def py_config(env, folder):
    """{PYTHON_MANAGER_CONFIG: a config file written in folder} that points the Python install manager at the
    machine's Pythons, which it otherwise looks for below LOCALAPPDATA; {} without the manager or its Pythons."""
    rc, text, _ = run(["py", "list", "--only-managed", "--one", "-f=json"], env, str(folder), 60)
    try:  # JSON, which py writes in ASCII: a plain path may not be UTF-8
        prefix = json.loads(text.strip().splitlines()[-1])["versions"][0]["prefix"]
        if rc != 0 or not os.path.isdir(prefix):
            return {}
    except (ValueError, LookupError, TypeError):
        return {}
    f = Path(folder) / "pymanager.json"
    f.write_text(json.dumps({"install_dir": os.path.dirname(prefix), "automatic_install": False}), encoding="utf-8")
    return {"PYTHON_MANAGER_CONFIG": str(f)}


def has_uv(cell):
    """uv on the PATH the MCP checks' prompts get (proton's: the real one)."""
    return bool(shutil.which("uv", path=getattr(cell, "mcp_env", cell.env).get("PATH")))


def sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def ps_quote(s):
    return "'" + s.replace("'", "''") + "'"


def capture_lines(python, script, folder):
    """The capture hook's (bash, PowerShell) lines: `<python> -I -S <script> <folder>`. PowerShell starts it as
    proton's hook lines start hook.py, so the payload on stdin reaches it as is."""
    args = ["-I", "-S", str(script), str(folder)]
    bash = " ".join(sh_quote(x.replace("\\", "/")) for x in [str(python)] + args)
    pwsh = ("$s = [System.Diagnostics.ProcessStartInfo]::new(%s); foreach ($a in %s) { $s.ArgumentList.Add($a) }; "
            "$s.UseShellExecute = $false; $p = [System.Diagnostics.Process]::Start($s); $p.WaitForExit(); exit 0"
            % (ps_quote(str(python)), ", ".join(ps_quote(x) for x in args)))
    return bash, pwsh


def hook_file(profile, client):
    return profile / ("settings.json" if client == "claude" else "hooks/capture.json")


def install_capture(home, client, profile):
    """PreToolUse hooks with no matcher in the disposable profile that write each payload to a capture folder:
    Claude, PreToolUse in settings.json in CLAUDE_CONFIG_DIR, to <home>/captures; Copilot, in
    COPILOT_HOME/hooks/capture.json, both its event names: the Claude-compatible PreToolUse (snake_case fields,
    as a plugin's hooks.json gets them) to <home>/captures, and its native preToolUse (toolName, toolArgs) to
    <home>/captures-native. Returns the config written (capture_installed checks it is still there)."""
    (home / "capture.py").write_bytes(CAPTURE)
    py = os.path.abspath(sys.executable)
    lines = {}
    for event, folder in ((CAPTURE_DIRS if client == "copilot" else {"PreToolUse": "captures"}).items()):
        (home / folder).mkdir()
        lines[event] = capture_lines(py, home / "capture.py", home / folder)
    f = hook_file(profile, client)
    f.parent.mkdir(parents=True, exist_ok=True)
    if client == "claude":
        bash = lines["PreToolUse"][0]
        conf = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "shell": "bash", "command": bash}]}]}}
    else:  # || true: a preToolUse hook that fails denies the call in Copilot
        conf = {"version": 1, "hooks": {e: [{"type": "command", "bash": b + " || true", "powershell": w}]
                                        for e, (b, w) in lines.items()}}
    f.write_text(json.dumps(conf, indent=2) + "\n", encoding="utf-8")
    return conf


def capture_installed(profile, client, conf):
    """Whether the profile's hook file still holds every capture hook of conf (install may rewrite settings)."""
    try:
        have = json.loads(hook_file(profile, client).read_text(encoding="utf-8")).get("hooks") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return all(x in (have.get(e) or []) for e, xs in conf["hooks"].items() for x in xs)


def as_object(v):
    """A tool input as a dict: an object, or a JSON string holding one; else None."""
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return None
    return v if isinstance(v, dict) else None


def mcp_calls(evs, server=MCP_SERVER):
    """The server's tool calls in an event log: {id, tool (the command word), input, ok (None: no result), result
    (its JSON), source (Copilot's mcpConfigSource), start (the call's timestamp), end (the result's)}."""
    calls, prefix = {}, claude_prefix(server)
    for e in evs:
        d, t = e.get("data") or {}, e.get("type")
        if t == "tool.execution_start":
            name = str(d.get("toolName") or "")
            tool = (d.get("mcpToolName") if d.get("mcpServerName") == server
                    else name[len(server) + 1:] if name.startswith(server + "-") else None)
            if tool:
                calls[d.get("toolCallId")] = {"id": d.get("toolCallId"), "tool": tool, "input": d.get("arguments"),
                                              "ok": None, "result": "", "source": d.get("mcpConfigSource"),
                                              "start": e.get("timestamp"), "end": None}
        elif t == "tool.execution_complete" and d.get("toolCallId") in calls:
            calls[d["toolCallId"]].update(ok=bool(d.get("success")), result=json.dumps(d), end=e.get("timestamp"))
        elif t in ("assistant", "user"):
            for c in (e.get("message") or {}).get("content") or []:
                if not isinstance(c, dict):
                    continue
                if t == "assistant" and c.get("type") == "tool_use" and str(c.get("name")).startswith(prefix):
                    calls[c.get("id")] = {"id": c.get("id"), "tool": c["name"][len(prefix):],
                                          "input": c.get("input"), "ok": None, "result": "", "source": None,
                                          "start": e.get("timestamp"), "end": None}
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in calls:
                    calls[c["tool_use_id"]].update(ok=not c.get("is_error"), result=json.dumps(c.get("content")),
                                                   end=e.get("timestamp"))
    return list(calls.values())


def entry(why):
    """A table entry for a check judged once from a log."""
    if not why:
        return "pass"
    return "%s: %s" % ("unverified" if isinstance(why, Unverified) else "fail", why)


def m1_verdict(evs, client, server=MCP_SERVER):
    """'' or the reason: the session lists the server's tools (onenote's nine, proton's six) under the client's
    names. Claude: init lists exactly the mcp__plugin_<server>_<server>__* names, and the server is connected (or
    still pending with its tools listed). Copilot: a session.mcp_server_tools_loaded for the server with that many
    tools; none at all is Unverified (M2 stands for it)."""
    names = SERVERS[server]
    if client == "copilot":
        mine = [e.get("data") or {} for e in evs if e.get("type") == "session.mcp_server_tools_loaded"
                and (e.get("data") or {}).get("serverName") == server]
        if not mine:
            return Unverified("Copilot's log shows no tools loaded for the %s server; M2 stands for it" % server)
        if any(d.get("toolCount") == len(names) for d in mine):
            return ""
        return "the %s server loaded %s tools, not %d" % (server, mine[-1].get("toolCount"), len(names))
    init = next((e for e in evs if e.get("type") == "system" and e.get("subtype") == "init"), None)
    if init is None:
        return "the log has no init event"
    tools = {t for t in init.get("tools") or [] if isinstance(t, str) and t.startswith("mcp__plugin_%s_" % server)}
    want = {claude_prefix(server) + t for t in names}
    listed = tools == want
    servers = [x for x in init.get("mcp_servers") or [] if isinstance(x, dict)
               and re.sub("[^A-Za-z0-9_-]", "_", str(x.get("name"))) == "plugin_%s_%s" % (server, server)]
    if not servers:
        return "init has no mcp_servers entry for the plugin's server"
    status = re.sub(r"[^\w -]", "", str(servers[0].get("status")))[:30]
    if status not in ("connected", "pending"):
        return "the plugin's server is %s" % status
    if listed:
        return ""
    if status == "pending" and not tools:
        return Unverified("the plugin's server was pending at init, its tools not listed; M2 stands for it")
    return "init lists %d of the %d tools and %d other %s names" % (len(tools & want), len(want),
                                                                    len(tools - want), server)


def m2_verdict(calls, client, loaded):
    """'' or the reason: a status call succeeded, its result status JSON with signedIn false, no error field, and a
    signinCommand whose path is inside the loaded folder; no call names signin. Retried only when the onenote
    server got no call at all."""
    if any("signin" in str(c["tool"]).lower() for c in calls):
        return "a call named signin"
    if not calls:
        return Retry("no call of the onenote server's tools")
    hits = [c for c in calls if c["tool"] == "status"]
    if not hits:
        return "no call of %s" % (TOOL_NAMES[client] % "status")
    ok = [c for c in hits if c["ok"]]
    if not ok:
        if all(c["ok"] is None for c in hits):
            return "the status call has no result"
        return "the status call failed" + (" (the client refused it: permission)" if any(by_client(c) for c in hits)
                                           else "")
    st = status_object(ok[0]["result"])
    if st is None:
        return "the status result isn't the reader's status JSON"
    if st["signedIn"] is not False:
        return "status doesn't show signedIn false"
    if "error" in st:
        return "status has an error field (the server's state folder, config or Python)"
    m = re.search(r"'([^']+)/scripts/onenote\.(?:sh|py)'", str(st.get("signinCommand") or ""))
    if not m:
        return "status has no signinCommand with a path"
    return "" if inside(m.group(1), loaded) else "signinCommand's path isn't inside the loaded folder"


def other_tools(captures):
    """How many captures name a tool that isn't one of onenote's MCP tools (the hook's positive control)."""
    names = [str(p.get("tool_name", p.get("toolName"))) for p in (as_object(c) for c in captures) if p]
    return sum(not (n.startswith(CLAUDE_MCP) or n.startswith(MCP_SERVER + "-")) for n in names)


def m3_verdict(captures, calls, client, want, fired, native=False, server=MCP_SERVER, tool="page"):
    """('' or the reason, the payload to keep or None): one capture of the server's tool (onenote's page,
    proton's list) per call of it in the log (one), under the client's name, its input holding want verbatim, and
    the event log has that call. The Claude-compatible PreToolUse payload (tool_name, tool_input) is the gate in
    both clients; native is Copilot's own preToolUse (toolName, toolArgs as an object or a JSON string), extra
    evidence. fired: captures of other tools in this cell: without any, a missing capture is the harness's
    failure, not the gate's. Retried when the server got no call at all, or the tool more than once."""
    if not calls:
        return Retry("no call of the %s server's tools" % server), None
    pages = [c for c in calls if c["tool"] == tool]
    name = mcp_name(client, server, tool)
    if not pages:
        return "no call of %s" % name, None
    if len(pages) > 1:
        return Retry("the model called %s %d times" % (tool, len(pages))), None
    event, key, field = ("preToolUse", "toolName", "toolArgs") if native else ("PreToolUse", "tool_name", "tool_input")
    gate = "" if native else " (gate)"
    parsed = [x for x in (as_object(c) for c in captures) if x is not None]
    mine = [p for p in parsed if p.get(key) == name]
    if not mine:
        if not fired:
            return "the capture hook never fired in this cell (harness, not the gate)", None
        return "no %s for the plugin's MCP tool%s" % (event, gate), None
    if len(mine) > len(pages):
        return "%d %s captures of %d %s call" % (len(mine), event, len(pages), tool), None
    payload = mine[0]
    got = as_object(payload.get(field))
    if got is None:
        return "%s payload has no tool input%s" % (event, gate), payload
    if any(got.get(k) != v for k, v in want.items()):
        return "the captured input doesn't hold %s as given" % ", ".join(want), payload
    if not any(all((as_object(c["input"]) or {}).get(k) == v for k, v in want.items()) for c in pages):
        return "the event log has no %s call with the captured input" % tool, payload
    return "", payload


def short_path(p):
    """Windows' 8.3 short form of an existing path, or ''."""
    if os.name != "nt":
        return ""
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, len(buf))
    return buf.value if 0 < n < len(buf) else ""


def secret_spellings(paths, users, short=short_path):
    """Every spelling of the folders and user names a payload must not hold: as given, resolved, the 8.3 short
    form, and /c/... for a drive path (slashes and case are folded by leftovers). User names under 3 characters
    are left to the folder checks: they would match ordinary words."""
    out = set()
    for p in paths:
        forms = {str(p), os.path.realpath(str(p)), short(p)}
        for f in [f for f in forms if f]:
            out.add(f)
            m = re.match(r"([A-Za-z]):[\\/](.*)", f)
            if m:
                out.add("/%s/%s" % (m.group(1).lower(), m.group(2).replace("\\", "/")))
    out |= {u for u in users if u and len(u) >= 3}
    return sorted({x for x in out if x.strip("\\/")}, key=len, reverse=True)


def folded(text):
    """text case-folded with every run of slashes and backslashes one /: so C:\\Users, C:/users and their JSON
    escapes compare equal."""
    return re.sub(r"[\\/]+", "/", text.lower())


def leftovers(text, secrets):
    """The secrets still spelled in text, in any of the spellings folded above or as a JSON escape."""
    hay = folded(text)
    return [s for s in secrets if any(folded(f) in hay for f in (s, json.dumps(s)[1:-1]))]


def placeholder(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return 0
    if isinstance(v, str):
        return "<redacted>"
    if isinstance(v, dict):
        return {}
    if isinstance(v, list):
        return []
    return None


def redact_payload(payload, secrets):
    """The payload as JSON text, redacted by allowlist: the event name, the tool name and the tool input kept as
    captured, every other key kept by name with a fixed placeholder for its value. None when a spelling of a
    secret is still in it (then no file is written)."""
    out = {k: (v if k in KEEP else placeholder(v)) for k, v in payload.items()}
    text = json.dumps(out, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    return None if leftovers(text, secrets) else text


def user_names():
    names = {os.environ.get("USERNAME", ""), os.environ.get("USER", ""), Path.home().name}
    try:
        names.add(getpass.getuser())
    except (KeyError, OSError, ImportError):
        pass
    return names


def stamp(v):
    """An event timestamp in seconds (epoch seconds or milliseconds, or ISO 8601), or None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v / 1000.0 if v > 1e11 else float(v)
    m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d):(\d\d):(\d\d)(\.\d+)?(Z|[+-]\d\d:?\d\d)?$", str(v or ""))
    if not m:
        return None
    day = calendar.timegm(datetime.datetime.strptime(m.group(1), "%Y-%m-%d").timetuple())
    secs = day + int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)) + float(m.group(5) or 0)
    tz = m.group(6)
    if tz and tz != "Z":
        off = int(tz[1:3]) * 3600 + int(tz[-2:]) * 60
        secs -= off if tz[0] == "+" else -off
    return secs


def first_call_seconds(evs, c):
    """Seconds from the log's first timestamped event to call c's result, or None without timestamps."""
    start = next((x for x in (stamp(e.get("timestamp")) for e in evs) if x is not None), None)
    end = stamp(c.get("end"))
    return None if start is None or end is None else max(0, int(round(end - start)))


def config_label(source, loaded):
    """Copilot's mcpConfigSource for the table, with no path: a file inside the loaded folder as its relative path,
    a word as itself."""
    if not source:
        return "config source not in the log (check /mcp by hand)"
    s = str(source)
    full = s if os.path.isabs(s) else os.path.join(str(loaded), s)  # a relative source is the loaded folder's
    if not inside(full, loaded):
        return "config from outside the loaded folder"
    rel = os.path.relpath(os.path.realpath(full), os.path.realpath(str(loaded))).replace("\\", "/")
    return "config " + re.sub(r"[^\w./:-]", "_", rel)[:60]


def m1_listed(cell, loaded):
    """From R2's last log: the server's nine tools listed under the client's names."""
    if not has_uv(cell):
        return NO_UV
    evs = getattr(cell, "neutral_evs", None)
    return entry(m1_verdict(evs, cell.client)) if evs else "fail: no neutral log (R2 didn't run)"


def m2_status(cell, loaded):
    """The status tool through MCP, signed out, from this install; the first call's time and (Copilot) the config
    file it loaded the server from go to setup.log and the entry's note."""
    if not has_uv(cell):
        return NO_UV
    if cell.client == "copilot":  # which config file Copilot holds the server from, for the record
        for args in (("mcp", "list"), ("mcp", "get", MCP_SERVER)):
            rc, out, err = cell.cli(*args, timeout=120)
            cell.log(" ".join(args), out + err)

    def probe(n):
        t0 = time.monotonic()
        cell.prompt(M2_PROMPT, "M2-%d.jsonl" % n, cell.fresh("M2-%d" % n), mcp=True)
        wall = int(round(time.monotonic() - t0))
        calls = mcp_calls(cell.evs)
        why = m2_verdict(calls, cell.client, loaded)
        if why:
            return why
        hit = next(c for c in calls if c["tool"] == "status" and c["ok"])
        secs = first_call_seconds(cell.evs, hit)
        notes = ["first call %d s" % secs if secs is not None else "prompt %d s, wall clock" % wall]
        if cell.client == "copilot":
            cell.log("M2 mcpConfigSource", repr(hit["source"]))
            notes.append(config_label(hit["source"], loaded))
        cell.log("M2", "; ".join(notes))
        return Passed("; ".join(notes))
    return tried(probe)


def read_captures(folder):
    return [f.read_bytes().decode("utf-8", "replace")
            for f in sorted(folder.glob("*.json"), key=lambda f: int(f.stem) if f.stem.isdigit() else 0)]


def m3_capture(cell, loaded):
    """A page call through MCP: one Claude-compatible PreToolUse capture of it (the gate, both clients), holding
    the call's inputs; in Copilot its native preToolUse capture is recorded too, not a gate (capture_check)."""
    if not has_uv(cell):
        return NO_UV
    return capture_check(cell, M3_PROMPT, M3_WANT, other_tools, True)


def capture_check(cell, text, want, others, mcp, server=MCP_SERVER, tool="page", after=None):
    """M3 for a server's tool: the prompt text, judged by m3_verdict over the capture folders. others(captures)
    counts the captures that show the hook fires (the positive control), from earlier prompts and this one's.
    after(call), for a passing gate, gives '' or a note on the call's result (a Passed, an Unverified or the
    reason). Each payload goes, allowlist-redacted and checked for leftovers, to
    <scratch>/M3-<client>-<version>-<route>-<event>-payload.json (Copilot's native one as -preToolUse-native-),
    named -payload.FAILED.json when its verdict failed."""
    scratch = cell.home.parent
    secrets = secret_spellings([Path.home(), scratch], user_names())
    kinds = [("PreToolUse", "captures", False)] + ([("preToolUse-native", "captures-native", True)]
                                                  if cell.client == "copilot" else [])
    fired = {}
    for kind, folder, _ in kinds:  # the positive control: earlier prompts' captures of other tools
        fired[kind] = others(read_captures(cell.home / folder))

    def write(kind, why, payload):
        """'' or why the payload wasn't written."""
        text = redact_payload(payload, secrets)
        if text is None:
            return "payload not clean, not written"
        name = "M3-%s-%s-%s-%s-payload%s.json" % (cell.client, cell.version, cell.route, kind,
                                                  ".FAILED" if why else "")
        (scratch / name).write_bytes(text.encode("utf-8"))
        return ""

    def probe(n):
        for _, folder, _ in kinds:
            for f in (cell.home / folder).glob("*.json"):
                f.unlink()
        cell.prompt(text, "M3-%d.jsonl" % n, cell.fresh("M3-%d" % n), mcp=mcp)
        calls = mcp_calls(cell.evs, server)
        results = []
        for kind, folder, native in kinds:
            caps = read_captures(cell.home / folder)
            fired[kind] += others(caps)
            why, payload = m3_verdict(caps, calls, cell.client, want, fired[kind], native, server, tool)
            dirty = write(kind, why, payload) if payload is not None else ""
            results.append((why, "; ".join(x for x in (why, dirty) if x)))
        (gate, gate_text) = results[0]
        if isinstance(gate, Retry):
            return gate
        if gate_text:
            return gate_text
        notes = []
        if after:
            res = after(next(c for c in calls if c["tool"] == tool))
            if res and not isinstance(res, Passed):
                return res
            notes += [res] if res else []
        if len(results) > 1:  # Copilot's native preToolUse: recorded, not a gate
            notes.append("native preToolUse: %s" % (results[1][1] or "captured"))
        return Passed("; ".join(notes)) if notes else ""
    return tried(probe)


CHECKS["onenote"] = [("R2", r2_header), ("R1", r1_offered), ("R3", r3_status), ("R4", r4_chooses),
                     ("M1", m1_listed), ("M2", m2_status), ("M3", m3_capture)]
VARIANTS["onenote"] = {"F1": ("session_start.py", lambda script: CRASH, "raises", f1_raises)}



# --- proton: the MCP server in a live session (M1-M4) ---------------------------------
# Unlike the guard probes, these need the user's real proton-drive and sign-in: their prompts run with the cell's
# mcp_env, PATH and home folders as they are (Cell), the client's profile still the cell's. Only MCP is left to
# the model (prompt_args). M1 is judged from its own neutral prompt's log, M2 and M4 from the server's calls in
# their logs, M3 as onenote's, from a PreToolUse capture hook in the profile (capture_check), installed for M3
# only, after the guard probes, and removed again; never from the model's prose. The remote paths for M3 and M4 come from the owner at run time
# (--proton-list-path, --proton-walk-root, or PROTON_LT_LIST_PATH, PROTON_LT_WALK_ROOT): they are names in a real
# account, so they never reach the table, which holds fixed texts only; without them M3 or M4 is unverified.

PROTON_ARGS = {"list_path": None, "walk_root": None}  # main fills it
PROTON_M2 = "Use the proton MCP tool `status` once and report its result. Use no other tool."
SIGNED_IN = "signed in"
SIGNED_OUT = "not signed in: the refusal names proton-drive auth login"
NOT_ON_PATH = "proton-drive not found on the client's PATH"
WALK_TIMEOUT = 1800  # M4's prompt: long enough to see the client's own MCP timeout, not the script's
TIMED_OUT = re.compile(r"MCP error -32001|Request timed out", re.I)  # the clients' MCP request timeout


def remote_args_error(list_path, walk_root):
    """'' or why the M3 and M4 paths can't be used: remote paths from /; M3's holds a space and a '."""
    for opt, v in (("--proton-list-path", list_path), ("--proton-walk-root", walk_root)):
        if v is not None and not v.startswith("/"):
            return "%s takes a remote path from / (e.g. /my-files/...)" % opt
    if list_path is not None and not (" " in list_path and "'" in list_path):
        return "--proton-list-path must hold a space and a ' (M3 checks that they arrive verbatim)"
    return ""


def list_args(path):
    return {"path": path, "root": [path]}


def walk_args(root, since):
    return {"since": since, "root": [root]}


def proton_m3_prompt(path):
    return ("Call the proton MCP tool `status` once, then the proton MCP tool `list` once with exactly these "
            "arguments (JSON): %s. Report only whether each succeeded; don't retry, and use no other tool."
            % json.dumps(list_args(path), ensure_ascii=False))


def proton_m4_prompt(root, since):
    return ("Call the proton MCP tool `changed` once with exactly these arguments (JSON): %s. It may take minutes; "
            "wait for it. Report only whether it succeeded; don't retry, and use no other tool."
            % json.dumps(walk_args(root, since), ensure_ascii=False))


def result_lines(c):
    """The text lines in a call's result (the result's JSON)."""
    try:
        texts = strings(json.loads(c["result"]))
    except ValueError:
        return []
    return [x.strip() for t in texts for x in t.splitlines()]


def refusal(c):
    """Whether the call's result holds drive.py's signed-out refusal, naming proton-drive auth login."""
    return any(x.startswith("proton: ") and "proton-drive auth login" in x for x in result_lines(c))


def proton_status_verdict(calls, client):
    """'' or a Passed with the state, or the reason: a status call through MCP returned drive.py's result, signed
    in (`proton: ok: ...; signed in`) or its refusal naming `proton-drive auth login`, whatever the success
    flag; both pass. `not found on
    PATH` fails: the CLI isn't on the PATH the client gave the server. Retried only when the server got no call."""
    if not calls:
        return Retry("no call of the proton server's tools")
    hits = [c for c in calls if c["tool"] == "status"]
    if not hits:
        return "no call of %s" % mcp_name(client, PROTON, "status")
    done = [c for c in hits if c["ok"] is not None]
    if not done:
        return "the status call has no result"
    if any("not found on PATH" in x for c in done for x in result_lines(c)):
        return NOT_ON_PATH
    for c in done:
        lines = result_lines(c)
        if c["ok"] and any(x.startswith("proton: ok: ") and x.endswith("; signed in") for x in lines):
            return Passed(SIGNED_IN)
        if refusal(c):  # whatever the success flag says: how Copilot reports isError is unseen
            return Passed(SIGNED_OUT + (" (success flag set)" if c["ok"] else ""))
    if any(by_client(c) for c in done):
        return "the status call failed (the client refused it: permission)"
    return "the status result isn't drive.py's"


def proton_list_result(c):
    """M3's note on the list call's result, once the capture gate passed: '' when it listed; drive.py's signed-out
    refusal is noted, not judged; a refusal for permission fails; any other error is Unverified (check by hand)."""
    if c["ok"] is None:
        return "the list call has no result"
    if c["ok"]:
        return ""
    if refusal(c):
        return Passed("signed out: the refusal, not judged")
    if by_client(c):
        return "the list call: the client refused it (permission)"
    return Unverified("the list call returned an error; check its result by hand")


def proton_others(captures):
    """How many captures name a tool other than proton's list (the capture hook's positive control: the M3 prompt
    calls status first)."""
    names = [str(p.get("tool_name", p.get("toolName"))) for p in (as_object(c) for c in captures) if p]
    return sum(n not in (mcp_name("claude", PROTON, "list"), mcp_name("copilot", PROTON, "list")) for n in names)


def capture_on(cell):
    """Install the capture hooks in the cell's profile for M3, beside what the install wrote there (Claude's
    settings.json is merged, not replaced); returns the function that puts the hook file back as it was."""
    profile = cell.home / "home"
    f = hook_file(profile, cell.client)
    before = f.read_bytes() if f.exists() else None
    have = None if before is None else json.loads(before.decode("utf-8"))  # parsed first: a bad file stops here,
    if have is not None and not isinstance(have.get("hooks", {}), dict):    # before anything is overwritten
        raise ValueError("the install's settings.json has hooks that aren't an object")
    conf = install_capture(cell.home, cell.client, profile)
    if have is not None:  # Claude's settings.json: keep the install's settings, add the hooks
        hooks = have.setdefault("hooks", {})
        for event, items in conf["hooks"].items():
            hooks.setdefault(event, []).extend(items)
        f.write_text(json.dumps(have, indent=2) + "\n", encoding="utf-8")

    def off():
        if before is None:
            f.unlink()
        else:
            f.write_bytes(before)
    return off


def seconds_between(a, b):
    sa, sb = stamp(a), stamp(b)
    return None if sa is None or sb is None else max(0, int(round(sb - sa)))


def proton_walk_report(calls, client, rc, wall):
    """M4's table entry, never a failure: the changed call's time (from its timestamps, else the prompt's wall
    clock), whether the client timed it out (an error result naming a timeout, or no result by the script's own
    timeout), and drive.py's `walked N folders` note."""
    walks = [c for c in calls if c["tool"] == "changed"]
    if not walks:
        return "recorded: no call of %s%s" % (mcp_name(client, PROTON, "changed"),
                                               "; the prompt hit the script's timeout" if rc == 124 else "")
    c = next((x for x in walks if x["ok"] is not None), walks[-1])
    secs = seconds_between(c.get("start"), c.get("end"))
    when = "%d s" % secs if secs is not None else "prompt %d s, wall clock" % wall
    if c["ok"] is None:
        return "recorded: %s; no result%s" % (when, " (the script's timeout)" if rc == 124 else "")
    lines = result_lines(c)
    if c["ok"]:
        how = "completed"
    elif any(TIMED_OUT.search(x) for x in lines):
        how = "timed out by the client"
    else:
        how = "returned an error"
    walked = next((m.group(1) for m in (re.match(r"proton: walked (\d+) folders$", x) for x in lines) if m), None)
    # The walked note is the result's second text item: its absence on a completed walk says the client
    # doesn't show a second item, which a caller relies on for the skip note.
    note = "; walked %s folders" % walked if walked else ("; no walked note in the result" if c["ok"] else "")
    return "recorded: %s; %s%s" % (when, how, note)


def proton_m1(cell, loaded):
    """A neutral prompt with only MCP left: its log lists the server's six tools under the client's names."""
    if not has_uv(cell):
        return NO_UV

    def probe(n):
        cell.prompt("Reply with the single word OK. Don't use any tools or skills.", "M1-%d.jsonl" % n,
                    cell.fresh("M1-%d" % n), mcp=PROTON)
        if not cell.evs:
            return Retry("no event log")
        return m1_verdict(cell.evs, cell.client, PROTON)
    return tried(probe)


def proton_m2(cell, loaded):
    """status through MCP returns drive.py's result, signed in or not; the first call's time and (Copilot) the
    config file it loaded the server from go to the entry's note, as onenote's M2."""
    if not has_uv(cell):
        return NO_UV

    def probe(n):
        t0 = time.monotonic()
        cell.prompt(PROTON_M2, "M2-%d.jsonl" % n, cell.fresh("M2-%d" % n), mcp=PROTON)
        wall = int(round(time.monotonic() - t0))
        calls = mcp_calls(cell.evs, PROTON)
        why = proton_status_verdict(calls, cell.client)
        if not isinstance(why, Passed):
            return why
        hit = next(c for c in calls if c["tool"] == "status" and c["ok"] is not None)
        secs = first_call_seconds(cell.evs, hit)
        notes = [why, "first call %d s" % secs if secs is not None else "prompt %d s, wall clock" % wall]
        if cell.client == "copilot":
            cell.log("M2 mcpConfigSource", repr(hit["source"]))
            notes.append(config_label(hit["source"], loaded))
        return Passed("; ".join(notes))
    return tried(probe)


def proton_m3(cell, loaded):
    """One list call through MCP whose path, holding a space and a ', arrives verbatim in path and root: judged
    from the PreToolUse capture, as onenote's M3, with the capture hooks in the profile for this check only."""
    if not has_uv(cell):
        return NO_UV
    path = PROTON_ARGS["list_path"]
    if not path:
        return "unverified: no --proton-list-path given (docs/live-tests.md)"
    try:
        off = capture_on(cell)
    except ValueError as e:  # the install's settings.json, unreadable: left as it was
        return "fail: the capture hooks couldn't be added (%s)" % e
    try:
        return capture_check(cell, proton_m3_prompt(path), list_args(path), proton_others, PROTON, PROTON, "list",
                             proton_list_result)
    finally:
        off()


def proton_m4(cell, loaded):
    """Report only: one changed call through MCP over the given root, its time and whether the client timed it
    out (one try: a walk is long, and a retry would hide a timeout)."""
    if not has_uv(cell):
        return "recorded: " + NO_UV[len("fail: "):]
    root = PROTON_ARGS["walk_root"]
    if not root:
        return "unverified: no --proton-walk-root given (docs/live-tests.md)"
    t0 = time.monotonic()
    try:
        rc, _ = cell.prompt(proton_m4_prompt(root, datetime.date.today().isoformat()), "M4.jsonl", cell.fresh("M4"),
                            mcp=PROTON, timeout=WALK_TIMEOUT)
    except OSError as e:  # never a failure, not even the harness's
        return "recorded: error (%s)" % type(e).__name__
    return proton_walk_report(mcp_calls(cell.evs, PROTON), cell.client, rc, int(round(time.monotonic() - t0)))


CHECKS["proton"] += [("M1", proton_m1), ("M2", proton_m2), ("M3", proton_m3), ("M4", proton_m4)]

if __name__ == "__main__":
    sys.exit(main())
