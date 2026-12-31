"""drive.py: read-only access to Proton Drive through the official CLI.

Run only through drive.sh (the launcher), which finds Python 3.9 or later
and turns Git Bash's path conversion off. Commands: USAGE below.

Rules:
- Only list, info, size and single-file download reach the CLI; nothing
  from the caller is passed through except the checked remote path.
- --root (repeatable, required except for status and download) limits the
  remote paths; --root / allows the whole drive. download's --base is its
  root: the path must be below it, and the file lands at
  <dir>/<path below base> (without --base: <dir>/<file name>). A Proton Doc
  or Sheet is refused: the CLI skips it.
- --to must be below ${XDG_CACHE_HOME:-~/.cache} (default ~/.cache/proton),
  without "..", "." or symlinks below that cache folder: the reader replaces
  an existing file there with the download.
- No version pin: any CLI version works as long as its help output still
  shows the syntax this reader relies on (check_syntax). If Proton changes
  it, the reader refuses until it is reviewed (README, "Recorded syntax").
- The CLI is found on PATH. On Windows only proton-drive.exe (or .com) is
  run directly; an extensionless script there (the tests' fake) is run with
  bash, as Git Bash would; .bat and .cmd are refused (cmd would interpret
  characters in file names).

changed walks every root (one list call per folder, about 1-3 s each, up
to 6 at a time; info only for the roots) and prints one line per file
modified on or after the date (UTC), oldest first:
  <f|p> <YYYY-MM-DD HH:MM> <bytes> <remote path>
p marks a Proton Doc or Sheet (the CLI can't download those). A \\/ in a
path is a / inside a name. If the JSON's shape changes, the reader refuses.

A CLI call that fails with "database is locked" (CLI processes starting at
once collide in its cache) is retried after 1, 2 and 4 s (Cli.run).

The syntax was recorded from cli-drive@0.9.0 (2026-10-16). Standard library
only, 3.9+.
"""

import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor

CLI = "proton-drive"
WALK_WORKERS = 6        # changed: CLI calls at once (measured fine with 6, 2026-11-09)
LOCK_WAITS = (1, 2, 4)  # seconds (plus up to 1 at random) before each retry of a locked CLI database
POLL = 0.2              # seconds between looks at STOP while a CLI call runs
LOCKED = re.compile(r"database is locked|SQLITE_BUSY")
USAGE = ('usage: drive.sh status | drive.sh <list|info|size> "<remote path>" --root "<root>"... '
         '| drive.sh download "<remote file>" [--to "<dir>"] [--base "<root>"] '
         '| drive.sh changed "<YYYY-MM-DD|never>" --root "<root>"...')
OPS = ("status", "list", "info", "size", "download", "changed")
WINDOWS = os.name == "nt"

OUT = sys.stdout.buffer
ERR = sys.stderr.buffer
STOP = threading.Event()   # set: the running command ends with Stopped (mcp_server.py swaps in one per call)
PROGRESS = None            # changed calls it as PROGRESS(folders walked, folders waiting), when set


def say(stream, text):
    stream.write((text + "\n").encode("utf-8", "replace"))
    stream.flush()


class Refused(Exception):
    pass


class Stopped(Exception):
    """STOP was set: the CLI calls were killed."""


def die(msg):
    raise Refused(msg)


# --- Paths -----------------------------------------------------------------

def norm_remote(p):
    """Squeeze //, drop a trailing /, refuse relative paths and dots. A \\/
    is part of a name and stays. The root "/" becomes ""."""
    if not p.startswith("/"):
        die("remote path must be absolute, e.g. /my-files/..., not '%s'" % p)
    n = re.sub(r"(\\/)|/+", lambda m: m.group(1) or "/", p)
    if n.endswith("/") and not n.endswith("\\/"):
        n = n[:-1]
    if "/./" in "/%s/" % n or "/../" in "/%s/" % n:
        die("'.' and '..' are not allowed in remote paths ('%s')." % p)
    return n


def match_root(path, roots):
    """The first root (normalized) PATH lies in (equal or below), or None."""
    for r in roots:
        if r == "" or path == r or path.startswith(r + "/"):
            return r
    return None


def split_last(p):
    """(dirname, basename) of a remote path, at the last / that isn't a \\/
    inside a name."""
    cuts = [m.start() for m in re.finditer(r"(?<!\\)/", p)]
    if not cuts:
        return ".", p
    i = cuts[-1]
    return (p[:i] or "/"), p[i + 1:]


def local_form(p):
    """A local path as this platform's Python can use it. On Windows:
    forward slashes, and Git Bash's /c/... as C:/..."""
    if not WINDOWS:
        return p
    p = p.replace("\\", "/")
    m = re.match(r"^/([A-Za-z])(/|$)", p)
    if m:
        p = m.group(1).upper() + ":/" + p[3:]
    return p


def is_abs_local(p):
    if WINDOWS:
        return re.match(r"^[A-Za-z]:/", p) is not None
    return p.startswith("/")


def same_or_below(p, base):
    if WINDOWS:
        p, base = p.casefold(), base.casefold()
    return p == base or p.startswith(base + "/")


def cache_dir():
    home = os.environ.get("HOME", "")
    if WINDOWS and not home:
        home = os.environ.get("USERPROFILE", "")
    if not home:
        die("HOME is not set.")
    home = local_form(home).rstrip("/") or "/"
    cache = os.environ.get("XDG_CACHE_HOME", "")
    cache = local_form(cache) if cache else home + "/.cache"
    if cache.endswith("/"):
        cache = cache[:-1]
    return home, cache


def check_to(to, home, cache):
    if to == "":
        to = cache + "/proton"
    if to.startswith("~/"):
        to = home + "/" + to[2:]
    if not WINDOWS and re.match(r"^[A-Za-z]:[/\\]", to):
        die("--to '%s' is a Windows path; give it as ~/.cache/..." % to)
    to = local_form(to)
    if not is_abs_local(to):
        if WINDOWS and to.startswith("/"):
            # /c/... became C:/... above; anything else is a Git Bash mount
            # path (/tmp, /home, /usr), absolute to the user but not here.
            die("--to '%s' is a Git Bash path, which Python on Windows can't use; give it as ~/.cache/... or C:/..." % to)
        die("--to must be an absolute path or start with ~/, not '%s'." % to)
    to = re.sub(r"/+", "/", to)
    if to.endswith("/") and not re.match(r"^([A-Za-z]:)?/$", to):
        to = to[:-1]
    if "/./" in "/%s/" % to or "/../" in "/%s/" % to:
        die("'.' and '..' are not allowed in --to ('%s')." % to)
    if not same_or_below(to, cache):
        die("--to must be below %s (the CLI replaces existing files there), not '%s'." % (cache, to))
    return to


def is_link(p):
    if os.path.islink(p):
        return True
    isj = getattr(os.path, "isjunction", None)
    return bool(isj and isj(p))


# --- The CLI ---------------------------------------------------------------

def find_cli():  # noqa: C901 (docs/adr.md, 17)
    """The CLI's command line prefix: [path] or [bash, path], or None."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        base = os.path.join(d, CLI)
        if WINDOWS:
            for ext in (".exe", ".com"):
                if os.path.isfile(base + ext):
                    return [base + ext]
            for ext in (".bat", ".cmd"):
                if os.path.isfile(base + ext):
                    die("'%s' is a %s file; only proton-drive.exe or .com is run (cmd would interpret characters in file names)." % (base + ext, ext))
            if os.path.isfile(base):
                with open(base, "rb") as f:
                    if f.read(2) == b"#!":
                        bash = which_exe("bash")
                        if bash:
                            return [bash, base]
        elif os.path.isfile(base) and os.access(base, os.X_OK):
            return [base]
    return None


def which_exe(name):
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d and os.path.isfile(os.path.join(d, name + ".exe")):
            return os.path.join(d, name + ".exe")
    return None


class Cli:
    def __init__(self, argv0):
        self.argv0 = argv0
        self.env = dict(os.environ)
        self.stop = STOP

    def _once(self, args, merge):
        """One CLI process: (exit code, stdout, stderr), as bytes. Killed, with Stopped raised, once STOP is set."""
        if self.stop.is_set():
            raise Stopped()
        with subprocess.Popen(self.argv0 + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT if merge else subprocess.PIPE, env=self.env) as p:
            try:
                while True:
                    try:
                        out, err = p.communicate(timeout=POLL)
                        return p.returncode, out, err
                    except subprocess.TimeoutExpired:
                        if self.stop.is_set():
                            raise Stopped() from None
            except BaseException:
                p.kill()
                raise

    def run(self, args, merge=False):
        """(exit code, stdout text, stderr text); with merge, stderr goes
        into stdout, as 2>&1 does.

        CLI processes starting at once can collide in the CLI's local cache
        database: it fails with "database is locked" (SQLITE_BUSY_RECOVERY)
        while opening it, before it reaches Proton (recorded 2026-11-12,
        cli-drive@0.9.0). Such a call is retried after each of LOCK_WAITS."""
        for wait in LOCK_WAITS + (None,):
            rc, out, err = self._once(args, merge)
            out = out.decode("utf-8", "replace")
            err = "" if merge else err.decode("utf-8", "replace")
            if rc == 0 or not LOCKED.search(out + err):
                return rc, out, err
            if wait is not None:
                self.stop.wait(wait + random.random())
        msg = ("the CLI's local database was still locked after %d retries "
               "(other proton-drive processes running?): %s\n"
               % (len(LOCK_WAITS), LOCKED.search(out + err).group(0)))
        if merge:
            return rc, msg + out, err
        return rc, out, msg + err

    def passthrough(self, args):
        """Run (with run's retries), copy the CLI's stdout and stderr to
        this process's; return the exit code."""
        rc, out, err = self.run(args)
        OUT.write(out.encode("utf-8", "replace"))
        OUT.flush()
        ERR.write(err.encode("utf-8", "replace"))
        ERR.flush()
        return rc


def check_syntax(text, *wants):
    for want in wants:
        if want not in text:
            die("the CLI's syntax changed (missing '%s'). Re-record its help output in the plugin README "
                "and review drive.py before using it." % want)


# --- The CLI's JSON --------------------------------------------------------

DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")


class Shape(Exception):
    pass


def load_json(text):
    """The JSON document in TEXT; tolerates lines before it."""
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for m in re.finditer(r"^[\[{]", text, re.M):
        try:
            return json.JSONDecoder().raw_decode(text[m.start():])[0]
        except ValueError:
            continue
    raise Shape()


def escape_name(name):
    """A node name as one path segment on one line: / as \\/ (the CLI's
    rule), control characters JSON-escaped so a name can't start a line."""
    name = name.replace("/", "\\/")
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: json.dumps(m.group(0))[1:-1], name)


def nodes(doc, parent):
    """[(kind, date, time, bytes, path)] for a list (array) or info (object)
    document; kind f, p or d. Raises Shape if a node lacks name, type or
    modificationTime."""
    items = doc if isinstance(doc, list) else [doc]
    result = []
    for n in items:
        if not isinstance(n, dict):
            raise Shape()
        name = n.get("name")
        if not isinstance(name, dict):
            raise Shape()
        if name.get("ok") is False:
            say(ERR, "proton: skipped a node whose name cannot be decrypted, in %s" % parent)
            continue
        value = name.get("value")
        typ = n.get("type")
        mod = n.get("modificationTime")
        if name.get("ok") is not True or not isinstance(value, str) or not isinstance(typ, str) or not typ \
                or not isinstance(mod, str) or not DATE_RE.match(mod):
            raise Shape()
        size = 0
        rev = n.get("activeRevision")
        if isinstance(rev, dict) and isinstance(rev.get("claimedSize"), int):
            size = rev["claimedSize"]
        elif isinstance(n.get("totalStorageSize"), int):
            size = n["totalStorageSize"]
        kind = "d" if typ == "folder" else "f"
        if is_proton_doc(n):
            kind = "p"
        result.append((kind, mod[:10], mod[11:16], size, parent + "/" + escape_name(value)))
    return result


def is_proton_doc(node):
    """A Proton Doc or Sheet, which the CLI's download skips."""
    media = node.get("mediaType")
    return isinstance(media, str) and media.startswith("application/vnd.proton.")


# --- Operations ------------------------------------------------------------

def op_status(cli):
    _, out, _ = cli.run(["version"], merge=True)
    v = out.split("\n", 1)[0].rstrip("\r")
    rc, out, _ = cli.run(["filesystem", "list", "--json", "/"], merge=True)
    if rc != 0:
        die("the CLI is installed (%s) but can't list the drive; sign in by hand in a terminal: "
            "proton-drive auth login. CLI said: %s" % (v, out[:200]))
    say(OUT, "proton: ok: %s; syntax as recorded; signed in" % v)
    return 0


def info_is_folder(info):
    return isinstance(info, dict) and info.get("type") == "folder"


def fetch(cli, d, need_info):
    """Worker thread: the CLI calls for one queue entry, nothing parsed for
    output. A root (need_info) gets info first, and list only if info says
    folder; a subfolder (known from its parent's list) gets list only.
    Returns (info result or None, list result or None), each (rc, out, err)."""
    info = None
    if need_info:
        info = cli.run(["filesystem", "info", "--json", d])
        if info[0] != 0:
            return info, None
        try:
            if not info_is_folder(load_json(info[1])):
                return info, None
        except Shape:
            return info, None
    return info, cli.run(["filesystem", "list", "--json", d])


def op_changed(cli, since, roots):
    # Breadth-first over the roots; a root naming a single file is checked
    # with info. Folders are always walked (their times don't change when a
    # file inside does); files print when modified on or after the date.
    #
    # Up to WALK_WORKERS CLI calls run at once: the queue holds (path,
    # future), a subfolder is submitted as soon as its parent is parsed, and
    # results are parsed here, in queue order, so messages, errors and the
    # output are the same as one call at a time. On any error or interrupt,
    # calls not yet started are cancelled.
    ex = ThreadPoolExecutor(max_workers=WALK_WORKERS)
    queue = deque()

    def submit(d, need_info):
        queue.append((d, ex.submit(fetch, cli, d, need_info)))

    try:
        found, walked = walk(queue, submit, since, roots)
    except BaseException:
        ex.shutdown(wait=False, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    found.sort(key=lambda n: (n[1], n[2], n[0], n[4].encode("utf-8")))
    for node in found:
        say(OUT, "%s %s %s %d %s" % node)
    say(ERR, "proton: walked %d folders" % walked)
    return 0


def walk(queue, submit, since, roots):  # noqa: C901, PLR0912 (docs/adr.md, 17)
    for r in roots:
        submit(r or "/", bool(r))
    found = []
    walked = 0
    while queue:
        d, fut = queue.popleft()
        info_res, list_res = fut.result()
        is_folder = True        # "/" or a subfolder (from its parent's list): no info
        if info_res is not None:
            rc, out, err = info_res
            if rc != 0:
                die("cannot read info for '%s': %s" % (d, (err + out)[:200]))
            try:
                info = load_json(out)
            except Shape:
                die("the info JSON of '%s' no longer has the shape this reader parses." % d)
            is_folder = info_is_folder(info)
        if is_folder:
            rc, out, err = list_res
            if rc != 0:
                die("cannot list '%s': %s" % (d, (err + out)[:200]))
            walked += 1
            try:
                lines = nodes(load_json(out), d.rstrip("/"))
            except Shape:
                die("the list JSON of '%s' no longer has the shape this reader parses (name, type, "
                    "modificationTime). Re-record it in the README and review drive.py." % d)
        else:
            try:
                lines = nodes(info, split_last(d)[0])
            except Shape:
                die("the info JSON of '%s' no longer has the shape this reader parses." % d)
        for node in lines:
            if node[0] == "d":
                submit(node[4], False)
            elif node[1] >= since:
                found.append(node)
        if PROGRESS and is_folder:
            PROGRESS(walked, len(queue))
    return found, walked


def op_download(cli, remote, matched_root, to, cache):  # noqa: C901, PLR0912 (docs/adr.md, 17)
    # matched_root: the normalized --base, or None without one.
    # Single files only: info reports one top-level "type" ("file" or
    # "folder").
    rc, out, err = cli.run(["filesystem", "info", "--json", remote])
    if rc != 0:
        die("cannot read info for '%s': %s" % (remote, (err + out).strip()))
    try:
        info = load_json(out)
    except Shape:
        info = None
    typ = info.get("type") if isinstance(info, dict) else None
    if typ == "folder":
        die("'%s' is a folder; list it and download its files one by one." % remote)
    if typ != "file":
        die("'%s' is not a plain file (info: %s)" % (remote, out[:200]))
    if is_proton_doc(info):
        die("'%s' is a Proton Doc or Sheet, which the CLI can't download; export it by hand." % remote)
    if matched_root is not None and remote != matched_root:
        rel = remote[len(matched_root) + 1:]
    else:
        rel = split_last(remote)[1]          # no --base, or --base names the file
    # Locally every / separates, one inside a name (\/) too, and on Windows \ does as well.
    if any(part.rstrip(" ") in (".", "..") for part in re.split(r"[\\/]+", rel)):
        die("'%s' has a name with '.' or '..' in it, which can't be a local path." % remote)
    rel_dir, _, name = rel.rpartition("/")
    dest_dir = to + "/" + rel_dir if rel_dir else to
    # No symlink between the cache folder and the target: a link there could
    # send the download and its replace anywhere.
    p = cache
    for part in dest_dir[len(cache):].split("/"):
        if not part:
            continue
        p = p + "/" + part
        if is_link(p):
            die("'%s' is a symlink; refusing to download through it." % p)
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError:
        die("cannot create %s" % dest_dir)
    # Recorded syntax: download [-f STRATEGY] [-d STRATEGY] path... localFolder.
    # Conflict strategies are always set, because a prompt would hang a
    # non-interactive call: -f remove replaces a local copy (none: the folder
    # is empty), -d merge merges a folder into its local copy.
    def download(folder):
        return cli.passthrough(["filesystem", "download", "--json", "-f", "remove", "-d", "merge", remote, folder])

    dest = dest_dir + "/" + name
    rc = download_to(download, dest_dir, dest)
    if rc != 0:
        return rc
    say(OUT, "proton: downloaded to %s" % dest)
    return 0


def download_to(download, dest_dir, dest):
    """Every file goes into an empty folder next to dest, then is moved to
    dest: the CLI replaces characters invalid in local names, / included,
    with _ (its source, cli/v0.9.0), so the file is moved to the reported
    name. A stopped download leaves an older copy at dest as it was, and a
    success that wrote no file, or one that can't be moved to dest, is
    refused. The CLI's -f remove acts only inside that folder."""
    # Joined with / like dest: mkdtemp joins with os.sep, \ on Windows.
    tmp = dest_dir + "/" + os.path.basename(tempfile.mkdtemp(prefix=".proton-", dir=dest_dir))
    try:
        rc = download(tmp)
        if rc == 0:
            files = [os.path.join(d, f) for d, _, names in os.walk(tmp) for f in names]
            if len(files) != 1:
                die("the CLI reported a download but left %d files, not 1." % len(files))
            try:
                os.replace(files[0], dest)
            except OSError as e:
                die("cannot move the download to %s (%s)." % (dest, type(e).__name__))
        return rc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv):  # noqa: C901, PLR0912, PLR0915 (docs/adr.md, 17)
    if not argv:
        die(USAGE)
    op, args = argv[0], argv[1:]

    # 1. Operation allowlist (checked before anything touches the CLI).
    if op not in OPS:
        die("operation '%s' is not allowed; read-only ops are: %s" % (op, " ".join(OPS)))

    # 2. Arguments: one positional (none for status), then options.
    arg = ""
    roots = []
    to = ""
    base = None
    if op != "status":
        if not args:
            die(USAGE)
        arg, args = args[0], args[1:]
    while args:
        if len(args) < 2:
            die("option '%s' needs a value. %s" % (args[0], USAGE))
        opt, val = args[0], args[1]
        if opt == "--root" and op in ("list", "info", "size", "changed"):
            if val != "":
                roots.append(val)
        elif opt == "--to" and op == "download":
            to = val
        elif opt == "--base" and op == "download":
            base = val
        else:
            die("unknown option '%s' for %s. %s" % (opt, op, USAGE))
        args = args[2:]

    if op in ("list", "info", "size", "changed") and not roots:
        die("%s needs --root (the folders it may read; --root / for the whole drive)." % op)
    roots = [norm_remote(r) for r in roots]       # "/" becomes "": the whole drive

    remote = since = ""
    matched_root = None
    if op in ("list", "info", "size"):
        remote = norm_remote(arg)
        if match_root(remote, roots) is None:
            die("'%s' is outside the given roots." % remote)
    elif op == "download":
        remote = norm_remote(arg)
        if base is not None:
            matched_root = match_root(remote, [norm_remote(base)] if base else [])
            if matched_root is None:
                die("'%s' is outside --base '%s'." % (remote, base))
    elif op == "changed":
        since = arg
        if since == "never":
            since = "0000-00-00"
        elif not re.match(r"^[0-9]{4}-[0-1][0-9]-[0-3][0-9]$", since):
            die("changed takes a date YYYY-MM-DD or never, not '%s'." % since)

    # 3. The local download folder: below the user's cache folder only.
    cache = ""
    if op == "download":
        home, cache = cache_dir()
        to = check_to(to, home, cache)

    # 4. CLI present and still speaking the syntax this reader was written for.
    argv0 = find_cli()
    if argv0 is None:
        die("'%s' not found on PATH (README: install the CLI)." % CLI)
    cli = Cli(argv0)
    check_syntax(cli.run(["filesystem", "--help"], merge=True)[1],
                 "filesystem list [-t TYPE] path", "filesystem info path", "filesystem size path")
    if op in ("download", "status"):
        check_syntax(cli.run(["filesystem", "download", "--help"], merge=True)[1],
                     "filesystem download [-f STRATEGY] [-d STRATEGY] path... localFolder",
                     "--file-conflict-strategy", "remove:")
    cli.env["PROTON_DRIVE_LOG_LEVEL"] = "WARNING"

    # 5. Run.
    if op == "status":
        return op_status(cli)
    if op == "changed":
        return op_changed(cli, since, roots)
    if op == "download":
        return op_download(cli, remote, matched_root, to, cache)
    return cli.passthrough(["filesystem", op, "--json", remote])


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except Refused as e:
        say(ERR, "proton: %s" % e)
        code = 1
    except KeyboardInterrupt:
        code = 130
    sys.exit(code)
