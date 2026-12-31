"""onenote.py: read-only OneNote access through Microsoft Graph.

Run through onenote.sh (the launcher), which finds Python 3.9 or later
and turns Git Bash's path conversion off, or directly as
`<py> -I -S -X utf8 onenote.py` (PowerShell on Windows: `py -3`; no version
check). Commands: USAGE below. Output is
compact JSON on stdout (sign-in prints plain text); errors go to stderr as
"onenote: <message>" with exit code 1.

Read-only rules, enforced here:
- Only Notes.Read (+ offline_access) is requested. A token is used only if
  its scopes are Notes.Read plus offline_access/openid/profile/email and
  nothing else (User.Read included): checked when a token is saved, when it
  is read back, and on ONENOTE_ACCESS_TOKEN.
- Graph is sent GET requests only, to https://graph.microsoft.com/ only;
  redirects are not followed off that host. Only the sign-in POSTs, to
  https://login.microsoftonline.com/. All network calls go through
  http_request.
- From the caller, only page, section and notebook ids (checked against
  ID_RE, and not "." or "..") go into a URL. Attachments and images are fetched only from OneNote resource
  links on graph.microsoft.com (RESOURCE_RE).
- Tokens are never printed, except by export-refresh.

One account per machine. Without config.json: a personal Microsoft account,
signed in as the public "Microsoft Graph Command Line Tools" app at
/consumers. With config.json in the state folder:
  {"tenant": "<tenant id or domain>", "client_id": "<app id>", "out_root": "<folder>"}
(tenant and client_id together, for a work account; out_root optional: every
--out-dir must then lie below it). Nothing account-related comes from the
command line.

State folder: Windows %LOCALAPPDATA%\\onenote-graph (ACL: the current user
only; token.json encrypted with DPAPI for the user); Linux/macOS
$XDG_CONFIG_HOME/onenote-graph or ~/.config/onenote-graph (folder 700, files
600, not encrypted).

ONENOTE_ACCESS_TOKEN, when set, is the bearer token: no sign-in, token file
or refresh. It must be a JWT whose scp passes the scope check, issued to the
configured work app (appid/azp) in its tenant (tid) for Graph (aud): work
accounts only (a personal account's token is opaque, and refused).

Refresh mode, for an environment with no sign-in of its own (a cloud
environment): with no ONENOTE_ACCESS_TOKEN and no token file (one that exists
is used, or refused, as always), ONENOTE_REFRESH_TOKEN selects it. The value
"network-secret" sends the refresh grant without a refresh_token field
(NETWORK_SECRET_FIELD), for the environment's secret proxy to fill in; any
other value is the refresh token itself (printable ASCII, no spaces). A run
redeems it at the configured tenant and client_id once (again on expiry or a
401), keeps only the access token and its expiry in memory, drops the
response's new refresh token and writes nothing. The scope check applies to the answer. export-refresh, which
refuses to run inside Claude Code or Copilot CLI (CLAUDECODE, COPILOT_CLI,
CLAUDE_PLUGIN_ROOT: a guardrail), refreshes this machine's sign-in and prints
the new refresh token on stdout, the one command that prints a token.

Page text is the earlier reader's format, ported byte for byte (html_to_text
and page_text; .NET's regex, whitespace and HtmlDecode rules are reproduced
here), pinned by tests/onenote/page-rich.golden: callers diff fresh text
against snapshots of it. Every read is fresh; nothing is skipped as
unchanged (Graph keeps a personal account's modified time at the created
time after edits).

Walk rows: page and section-export take --walk <file> and append one line
per page to it (UTF-8, LF), the reader's own format:
  <page id> TAB <section path>/<page id> TAB sha256:<hex>
The section path is the section list's spelling (Notebook > [Group > ...] >
Section, as sections prints it, never the caller's input), with "%" written
"%25" and then "/" written "%2F", and then every C0, DEL or C1 control character
and U+2028/U+2029 written as its UTF-8 bytes in %XX form, so a row stays one
line however a consumer splits lines. The hash is SHA-256 of the page's page.txt
text, UTF-8, with every whitespace character removed: the fixed set
NET_WS_CHARS (Unicode's White_Space, the set the page text format trims), so
an edit that only moves whitespace keeps the hash, and the hash doesn't
depend on the Python version. A page that section-export lists as failed gets
"unreadable" in place of the hash, and so, in section-export, does a page
whose page.txt can't be read back although the JSON counts it as done (in
page that is an error, with no row); a failed page whose id isn't one this
reader prints gets no row. If section-export stops part way (an error or an
interrupt), the rows of the pages read so far are still written. page looks
its section up in the section list (one more listing), so a listing error
stops the call, and checks it before the export: a page whose section isn't
listed is refused with nothing fetched or written for it. That listing is
made once per page call, so reading a large section page by page with
--walk lists the sections once per page; section-export lists them once.
The walk file must not lie in the reader's state folder, must not exist as
anything but a regular file and, with out_root set, must lie below
out_root, as --out-dir must; its folder is created and the file opened for
appending before anything is fetched, so an unwritable walk file is
refused first.

Standard library only, 3.9+.
"""

import argparse
import base64
import hashlib
import html.entities
import http.client
import http.server
import json
import os
import re
import secrets
import select
import shutil
import socket
import socketserver
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone

WINDOWS = os.name == "nt"
PERSONAL_CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"  # Microsoft Graph Command Line Tools (public client)
PERSONAL_TENANT = "consumers"
REQUEST_SCOPE = "https://graph.microsoft.com/Notes.Read offline_access"
ALLOWED_SCOPES = ("Notes.Read", "offline_access", "openid", "profile", "email")
GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_HOST = "graph.microsoft.com"
LOGIN = "https://login.microsoftonline.com"
ID_RE = re.compile(r"^[A-Za-z0-9!._-]{1,400}$")
RESOURCE_RE = re.compile(r"^https://graph\.microsoft\.com/v1\.0/[^?#]*/onenote/resources/[A-Za-z0-9!._-]+/(\$value|content)$")
GUID_RE = re.compile(r"^[0-9A-Fa-f]{8}-([0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}$")
TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
REFRESH_VAR = "ONENOTE_REFRESH_TOKEN"
NETWORK_SECRET = "network-secret"
# The refresh_token field sent in network-secret mode: None omits it (the proxy adds it), a string is a placeholder it replaces.
NETWORK_SECRET_FIELD = None
CLIENT_VARS = ("CLAUDECODE", "COPILOT_CLI", "CLAUDE_PLUGIN_ROOT")
WRITE_SCOPE_RE = re.compile(r"(ReadWrite|Write|Create|Manage|Send|Delete)")
MAX_RETRY_WAIT = 30   # seconds; longer Retry-After waits fail instead
DPAPI_PREFIX = "dpapi:v1:"
DPAPI_ENTROPY = b"onenote-graph/token/v1"
PAGE_SELECT = "id,title,createdDateTime,lastModifiedDateTime"
PAGE_EXPAND = "parentSection($select=id,displayName),parentNotebook($select=id,displayName)"
MIME_EXT = {
    "image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/gif": "gif", "image/bmp": "bmp",
    "image/tiff": "tiff", "image/svg+xml": "svg", "image/webp": "webp", "image/emf": "emf",
    "image/x-emf": "emf", "application/pdf": "pdf",
}
USAGE = """usage: onenote.sh <command> [options]
  status
  notebooks
  sections [--notebook <notebookId>]
  pages (--section "<path>" | --id <sectionId>) [--top <n>]
  recent [--top <n>]
  search --query "<text>" [--top <n>]
  page --id <pageId> --out-dir <dir> [--no-attachments] [--no-images] [--walk <file>]
  section-export (--section "<path>" | --id <sectionId>) --out-dir <dir> [--no-attachments] [--no-images] [--walk <file>]
  files --id <pageId> --out-dir <dir>
  signin --browser [--timeout <seconds>]
  signin --device [--start | --wait]
  signout
  export-refresh   (in your own terminal: prints this sign-in's new refresh token)
A section path is "Notebook > [Group > ...] > Section", matched case-insensitively."""


# Set by the MCP server for a call, never by the CLI: an Event that ends the call (Stopped) at
# its next Graph request or retry wait, and what section-export tells (pages done, pages).
STOP = None
PROGRESS = None


class Refused(Exception):
    pass


class Stopped(Exception):
    """STOP was set. Not a Refused or OSError: an export would go on with the next file or page."""


def die(msg):
    raise Refused(msg)


def say(text, stream=None):
    stream = stream or sys.stdout
    buf = getattr(stream, "buffer", None)
    if buf is not None:
        buf.write((text + "\n").encode("utf-8", "replace"))
        buf.flush()
    else:
        stream.write(text + "\n")
        stream.flush()


def emit(value):
    say(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def check_stop():
    if STOP is not None and STOP.is_set():
        raise Stopped()


def sleep(seconds):
    if STOP is None:
        time.sleep(seconds)
    elif STOP.wait(seconds):
        raise Stopped()


# --- .NET text rules (for the page text format) ---------------------------------

# .NET's \s and String.Trim(): \t\n\v\f\r, U+0085 and Unicode's Z categories.
# (Python's \s and str.strip() also take U+001C-U+001F, and differ elsewhere.)
NET_WS_CHARS = ("\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
                "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000")
WS = "[" + re.escape(NET_WS_CHARS) + "]"
NET_ENTITIES = dict(html.entities.name2codepoint)   # HTML 4, as WebUtility's table
NET_ENTITIES["apos"] = 39


def net_trim(s):
    return s.strip(NET_WS_CHARS)


def _net_uint(s, hexa):
    if hexa:
        return int(s, 16) if re.fullmatch(r"[0-9A-Fa-f]+", s) and int(s, 16) <= 0xFFFFFFFF else None
    m = re.fullmatch(r"[\t\n\x0b\x0c\r ]*([+-]?)([0-9]+)[\t\n\x0b\x0c\r ]*", s)
    if not m:
        return None
    v = int(m.group(2))
    if m.group(1) == "-":
        return 0 if v == 0 else None
    return v if v <= 0xFFFFFFFF else None


def net_html_decode(s):
    """System.Net.WebUtility.HtmlDecode: HTML 4 named entities and numeric
    references, each only with its ';' (Python's html.unescape does more)."""
    if "&" not in s:
        return s
    out = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "&":
            j = i + 1
            while j < n and s[j] not in ";&":
                j += 1
            if j < n and s[j] == ";":
                ent = s[i + 1:j]
                if len(ent) > 1 and ent[0] == "#":
                    hexa = ent[1] in "xX"
                    v = _net_uint(ent[2:] if hexa else ent[1:], hexa)
                    if v is not None and (v < 0xD800 or 0xDFFF < v <= 0x10FFFF):
                        out.append(chr(v))
                        i = j + 1
                        continue
                else:
                    cp = NET_ENTITIES.get(ent)
                    out.append(chr(cp) if cp else "&" + ent + ";")
                    i = j + 1
                    continue
        out.append(ch)
        i += 1
    return "".join(out)


def _sub(pattern, repl, text, flags=0):
    # PowerShell's -replace ignores case. (Python also folds a few non-ASCII letters,
    # e.g. the Kelvin sign, that .NET doesn't; they'd matter only inside tag names.)
    return re.sub(pattern, repl, text, flags=re.IGNORECASE | flags)


def html_to_text(h):
    """A OneNote page's HTML as text, exactly as the earlier reader rendered it."""
    t = _sub(r"<head\b.*?</head>", "", h, re.S)
    t = _sub(r"<(script|style)\b.*?</\1>", "", t, re.S)
    t = _sub(WS + "+", " ", t)
    t = _sub(r'<\w+[^>]*' + WS + r'data-tag="[^"]*to-do:completed[^"]*"[^>]*>', "\n[x] ", t)
    t = _sub(r'<\w+[^>]*' + WS + r'data-tag="[^"]*to-do[^"]*"[^>]*>', "\n[ ] ", t)
    t = _sub(r'<object[^>]*' + WS + r'data-attachment="([^"]*)"[^>]*>', r"[file: \1]", t)
    t = _sub(r"<img\b[^>]*>", "[image]", t)

    def link(m):
        # Links keep their target: "[text](url)", or the bare url when the text is the url.
        url = m.group(1)
        text = net_trim(re.sub(r"<[^>]+>", "", m.group(2)))
        if not text or text.lower() == url.lower():
            return url
        return "[%s](%s)" % (text, url)
    t = _sub(r'<a\b[^>]*' + WS + r'href="([^"]*)"[^>]*>(.*?)</a>', link, t, re.S)
    t = _sub(r"<br" + WS + r"*/?>", "\n", t)
    t = _sub(r"<li\b[^>]*>", "\n- ", t)
    t = _sub(r"</t[dh]>", "\t", t)
    t = _sub(r"</(p|div|tr|table|ul|ol|h[1-6])>", "\n", t)
    t = _sub(r"<[^>]+>", "", t)
    t = net_html_decode(t)
    t = "\n".join(net_trim(x) for x in t.split("\n"))
    return net_trim(re.sub("\n{3,}", "\n\n", t))


def one_line(s):
    return net_trim(re.sub(r"[\t\r\n]+", " ", s or ""))


def page_text(title, created, body):
    """page.txt: the header and the text."""
    return "# %s\nCreated: %s\n\n%s\n" % (one_line(title), created, html_to_text(body))


def iso(v):
    """A Graph time as UTC YYYY-MM-DDTHH:MM:SSZ (fractions dropped), or None."""
    if not v:
        return None
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)?$", str(v))
    if not m:
        return str(v)
    d = datetime(*(int(x) for x in m.groups()[:6]), tzinfo=timezone.utc)
    off = m.group(7)
    if off and off != "Z":
        sign = 1 if off[0] == "+" else -1
        d -= sign * timedelta(hours=int(off[1:3]), minutes=int(off[4:6]))
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- state folder, config and secrets ------------------------------------------------

def state_dir():
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or die("LOCALAPPDATA is not set.")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "onenote-graph")


def token_path():
    return os.path.join(state_dir(), "token.json")


def pending_path():
    return os.path.join(state_dir(), "pending.json")


def config_path():
    return os.path.join(state_dir(), "config.json")


def sign_in_hint():
    return ('Not signed in. Sign in with: bash "<plugin>/scripts/onenote.sh" signin --device --start (then --wait), '
            "or run signin --browser in a terminal.")


class Config:
    def __init__(self, account, tenant, client_id, out_root):
        self.account, self.tenant, self.client_id, self.out_root = account, tenant, client_id, out_root

    @property
    def auth_base(self):
        return "%s/%s/oauth2/v2.0" % (LOGIN, self.tenant)


def read_config():  # noqa: C901 (docs/adr.md, 17)
    p = config_path()
    cfg = {}
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            die("can't read %s: it isn't valid JSON." % p)
        if not isinstance(cfg, dict):
            die("%s must hold a JSON object." % p)
        unknown = sorted(k for k in cfg if k not in ("tenant", "client_id", "out_root"))
        if unknown:
            die("%s: unknown key(s) %s. Allowed: tenant, client_id, out_root." % (p, ", ".join(unknown)))
    tenant, client, out_root = (cfg.get(k) or "" for k in ("tenant", "client_id", "out_root"))
    if not all(isinstance(x, str) for x in (tenant, client, out_root)):
        die("%s: values must be strings." % p)
    if bool(tenant) != bool(client):
        die("%s: set tenant and client_id together, or neither (personal account)." % p)
    if tenant and not TENANT_RE.match(tenant):
        die("%s: tenant must be a tenant id or domain." % p)
    if client and not GUID_RE.match(client):
        die("%s: client_id must be an application (client) id, a GUID." % p)
    if out_root and not os.path.isabs(local_form(out_root)):
        die("%s: out_root must be an absolute path." % p)
    if tenant:
        return Config("work", tenant, client.lower(), local_form(out_root) or None)
    return Config("personal", PERSONAL_TENANT, PERSONAL_CLIENT_ID, local_form(out_root) or None)


def protect_state_dir():
    """The state folder, readable by the current user only."""
    d = state_dir()
    os.makedirs(d, exist_ok=True)
    if WINDOWS:
        sid = _current_sid()
        r = subprocess.run([_system32("icacls.exe"), d, "/inheritance:r", "/grant:r", "*%s:(OI)(CI)F" % sid],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            die("could not restrict permissions on %s: %s" % (d, r.stdout.decode("utf-8", "replace").strip()))
    else:
        os.chmod(d, 0o700)
    return d


def _system32(exe):
    # By full path: Windows searches the current folder before System32.
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or "C:\\Windows"
    return os.path.join(root, "System32", exe)


def _current_sid():
    r = subprocess.run([_system32("whoami.exe"), "/user", "/fo", "csv", "/nh"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL)
    m = re.search(r'"(S-1-[0-9-]+)"', r.stdout.decode("utf-8", "replace"))
    if r.returncode != 0 or not m:
        die("could not find the current user's SID (whoami /user).")
    return m.group(1)


def write_private(path, data):
    """Atomically replace PATH with DATA (bytes) in the private state folder."""
    d = protect_state_dir()
    tmp = os.path.join(d, ".tmp-%s" % secrets.token_hex(8))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if not WINDOWS:
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _dpapi(data, protect):
    """CryptProtectData / CryptUnprotectData for the current user (Windows)."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    b_in, keep1 = blob(data)
    b_ent, keep2 = blob(DPAPI_ENTROPY)
    b_out = Blob()
    if not fn(ctypes.byref(b_in), None, ctypes.byref(b_ent), None, None, 0x1, ctypes.byref(b_out)):  # UI_FORBIDDEN
        raise OSError(ctypes.get_last_error(), "DPAPI failed")
    try:
        return ctypes.string_at(b_out.pbData, b_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(b_out.pbData, ctypes.c_void_p))
        del keep1, keep2


def write_secret(path, text):
    """Windows: encrypted with DPAPI for the current user. Elsewhere: a 600 file, not encrypted."""
    data = text.encode("utf-8")
    if WINDOWS:
        data = (DPAPI_PREFIX + base64.b64encode(_dpapi(data, True)).decode("ascii")).encode("ascii")
    write_private(path, data)


def read_secret(path):
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8", "replace").strip()
    if raw.startswith(DPAPI_PREFIX):
        if not WINDOWS:
            die("%s is DPAPI-encrypted, which only Windows can read. Sign in again." % path)
        try:
            return _dpapi(base64.b64decode(raw[len(DPAPI_PREFIX):]), False).decode("utf-8")
        except (OSError, ValueError):
            die("can't decrypt %s (another user or machine?). Sign in again." % path)
    if WINDOWS:
        write_secret(path, raw)   # a plaintext file from the PowerShell reader: encrypt it now
    return raw


# --- scopes and tokens ------------------------------------------------------------

def scopes_of(scope_string):
    return [re.sub(r"^https://graph\.microsoft\.com/", "", s) for s in (scope_string or "").split()]


def assert_read_only(scope_string, cfg):
    scopes = scopes_of(scope_string)
    extra = [s for s in scopes if s not in ALLOWED_SCOPES]
    if "Notes.Read" not in scopes or extra:
        where = ("Review granted app permissions at https://account.live.com/consent/Manage."
                 if cfg.account == "personal" else "Grant the app registration only the delegated Notes.Read permission.")
        die("refusing token: expected only Notes.Read, got [%s]. %s" % (", ".join(scopes), where))


def save_token(resp, cfg, fallback_refresh=None):
    assert_read_only(resp.get("scope"), cfg)
    if not resp.get("access_token"):
        die("the sign-in service returned no access token. " + sign_in_hint())
    tok = {
        "tenant": cfg.tenant,
        "client_id": cfg.client_id,
        "access_token": resp.get("access_token"),
        "refresh_token": resp.get("refresh_token") or fallback_refresh,
        "scope": resp.get("scope"),
        "expires_at": int(time.time()) + int(resp.get("expires_in") or 0) - 120,
    }
    write_secret(token_path(), json.dumps(tok, indent=2))
    return tok["scope"]


def read_token(cfg):
    """The cached token, checked to belong to the configured account and to be read-only."""
    p = token_path()
    if not os.path.exists(p):
        die(sign_in_hint())
    try:
        tok = json.loads(read_secret(p))
    except ValueError:
        die("can't read the cached sign-in. " + sign_in_hint())
    if (tok.get("tenant") or PERSONAL_TENANT) != cfg.tenant or (tok.get("client_id") or PERSONAL_CLIENT_ID) != cfg.client_id:
        die("the cached sign-in is for another account than %s names. %s" % (config_path(), sign_in_hint()))
    assert_read_only(tok.get("scope"), cfg)
    return tok


GRAPH_AUDIENCES = ("https://graph.microsoft.com", "https://graph.microsoft.com/", "00000003-0000-0000-c000-000000000000")


def env_token_claims():
    """ONENOTE_ACCESS_TOKEN's claims. Its signature is Graph's to check."""
    parts = os.environ.get("ONENOTE_ACCESS_TOKEN", "").split(".")
    claims = None
    if len(parts) == 3:
        try:
            p = parts[1]
            claims = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            claims = None
    if not isinstance(claims, dict) or not isinstance(claims.get("scp"), str):
        die("refusing ONENOTE_ACCESS_TOKEN: it is not a JWT with delegated scopes (scp), so its scopes can't be "
            "checked. (A personal account's token is opaque: the variable is for work accounts only.)")
    return claims


def check_env_token(cfg):
    """The environment token's scopes, checked to be read-only and to belong to
    this machine's work account (its app, its tenant, Graph as audience)."""
    claims = env_token_claims()
    if cfg.account != "work":
        die("refusing ONENOTE_ACCESS_TOKEN: it is for a work account, and %s names none (tenant, client_id)." % config_path())
    app = str(claims.get("appid") or claims.get("azp") or "").lower()
    if app != cfg.client_id:
        die("refusing ONENOTE_ACCESS_TOKEN: it was issued to another app than client_id in %s." % config_path())
    if GUID_RE.match(cfg.tenant) and str(claims.get("tid") or "").lower() != cfg.tenant.lower():
        die("refusing ONENOTE_ACCESS_TOKEN: it is from another tenant than %s names." % config_path())
    if claims.get("aud") not in GRAPH_AUDIENCES:
        die("refusing ONENOTE_ACCESS_TOKEN: it isn't a Microsoft Graph token.")
    assert_read_only(claims["scp"], cfg)
    return claims["scp"]


# --- HTTP ------------------------------------------------------------------------

class HttpError(Exception):
    def __init__(self, status, headers, body):
        Exception.__init__(self, "HTTP %d" % status)
        self.status, self.headers, self.body = status, headers, body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # a 3xx comes back as an HTTPError; graph_get decides


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_request(method, url, headers=None, data=None, timeout=60):
    """The only network call: (status, headers, body). HttpError for 3xx-5xx,
    OSError when there is no answer."""
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b"") from None
    except (http.client.HTTPException, ValueError) as e:
        raise OSError("%s: %s" % (type(e).__name__, e)) from None


def _json_body(body):
    try:
        v = json.loads(body.decode("utf-8", "replace"))
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def post_login(url, fields):
    """POST a form to the Microsoft identity platform; its JSON answer.
    HttpError carries the error body."""
    if not url.startswith(LOGIN + "/"):
        die("refusing to POST outside %s: %s" % (LOGIN, url))
    data = urllib.parse.urlencode(fields).encode("ascii")
    _, _, body = http_request("POST", url, {"Content-Type": "application/x-www-form-urlencoded",
                                            "Accept": "application/json"}, data)
    return _json_body(body)


def login_error(e):
    if isinstance(e, HttpError):
        b = _json_body(e.body)
        return "%s: %s" % (b.get("error", "HTTP %d" % e.status), one_line(str(b.get("error_description", "")))[:300])
    return str(e)


def refresh_error(e):
    """Only the OAuth error code, the HTTP status or the exception's class: no text that could echo a token."""
    if isinstance(e, HttpError):
        err = _json_body(e.body).get("error")
        return err if isinstance(err, str) and re.fullmatch(r"[a-z_]{1,64}", err) else "HTTP %d" % e.status
    return type(e).__name__


def refresh_grant(cfg, refresh_token, hint, quiet=False):
    """The refresh grant's answer (refresh_token None: the field left out). A
    failure dies with HINT; quiet: with refresh_error's code only."""
    fields = {"client_id": cfg.client_id, "grant_type": "refresh_token", "scope": REQUEST_SCOPE}
    if refresh_token is not None:
        fields["refresh_token"] = refresh_token
    try:
        return post_login(cfg.auth_base + "/token", fields)
    except (HttpError, OSError, ValueError) as e:
        die("token refresh failed (%s). %s" % (refresh_error(e) if quiet else login_error(e), hint))


def refresh_mode():
    """"network-secret" or "value" when ONENOTE_REFRESH_TOKEN is used: no
    ONENOTE_ACCESS_TOKEN and no token file. Otherwise None."""
    v = os.environ.get(REFRESH_VAR, "").strip()
    if not v or os.environ.get("ONENOTE_ACCESS_TOKEN") or os.path.exists(token_path()):
        return None
    return "network-secret" if v == NETWORK_SECRET else "value"


class Graph:
    """GET-only access to graph.microsoft.com with the configured account."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._env_checked = False
        self._mem_token, self._mem_expires, self.scope = None, 0, None   # refresh mode: memory only

    def access_token(self, force_refresh=False):
        if os.environ.get("ONENOTE_ACCESS_TOKEN"):
            if not self._env_checked:
                check_env_token(self.cfg)
                self._env_checked = True
            return os.environ["ONENOTE_ACCESS_TOKEN"]
        mode = refresh_mode()
        if mode:
            if force_refresh or not self._mem_token or time.time() >= self._mem_expires:
                self._env_refresh(mode)
            return self._mem_token
        tok = read_token(self.cfg)
        if not force_refresh and time.time() < int(tok.get("expires_at") or 0):
            return tok["access_token"]
        resp = refresh_grant(self.cfg, tok.get("refresh_token") or "", sign_in_hint())
        save_token(resp, self.cfg, tok.get("refresh_token"))
        return resp.get("access_token")

    def _env_refresh(self, mode):
        """Redeems ONENOTE_REFRESH_TOKEN; keeps the access token in memory, nothing else."""
        self._mem_token = None
        v = os.environ[REFRESH_VAR].strip()
        if not re.fullmatch(r"[!-~]+", v):
            die("%s must be printable ASCII without spaces (its value is not shown)." % REFRESH_VAR)
        hint = ("%s may have expired or been revoked: run export-refresh in your own terminal, on a machine signed in "
                "to this account, and update it; and check that %s names the account's tenant and client_id (none "
                "for a personal account)." % (REFRESH_VAR, config_path()))
        resp = refresh_grant(self.cfg, NETWORK_SECRET_FIELD if mode == NETWORK_SECRET else v, hint, quiet=True)
        self.scope = resp.get("scope")
        assert_read_only(self.scope, self.cfg)
        if not resp.get("access_token"):
            die("the sign-in service returned no access token. " + hint)
        try:
            life = int(resp.get("expires_in") or 0)
        except (TypeError, ValueError):
            life = 0
        if life <= 0:
            die("the sign-in service returned no token lifetime (expires_in). " + hint)
        self._mem_token = resp["access_token"]
        self._mem_expires = time.time() + max(life - 120, life // 2)

    def get(self, url, out_file=None):  # noqa: C901, PLR0912, PLR0915 (docs/adr.md, 17)
        """GET a Graph URL (absolute, or relative to v1.0): its JSON, or with
        OUT_FILE the body saved there (returns the byte count)."""
        if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", url):
            url = GRAPH + "/" + url.lstrip("/")
        refreshed = force = False
        attempt = 0
        redirects = 0
        while True:
            attempt += 1
            u = urllib.parse.urlsplit(url)
            if u.scheme != "https" or u.hostname != GRAPH_HOST or u.port not in (None, 443):
                die("refusing to send the token outside https://%s/: %s" % (GRAPH_HOST, url))
            check_stop()   # never inside access_token: a redeemed refresh token must get saved
            headers = {"Authorization": "Bearer " + self.access_token(force), "Accept": "*/*" if out_file else "application/json"}
            check_stop()
            force = False   # one forced refresh per 401, not on every later retry
            try:
                _, _, body = http_request("GET", url, headers)
            except HttpError as e:
                status, err = e.status, e
            except OSError as e:
                status, err = 0, e
            else:
                if out_file:
                    try:
                        with open(out_file, "wb") as f:
                            f.write(body)
                    except OSError as e:
                        die("can't write %s: %s" % (out_file, e.strerror or e))
                    return len(body)
                try:
                    return json.loads(body.decode("utf-8"))
                except ValueError:
                    die("Graph GET %s returned no JSON." % url)
            if status in (301, 302, 303, 307, 308) and redirects < 5:
                loc = urllib.parse.urljoin(url, err.headers.get("location", ""))
                if urllib.parse.urlsplit(loc).hostname != GRAPH_HOST:
                    die("Graph redirected %s outside %s; not followed." % (url, GRAPH_HOST))
                url, redirects = loc, redirects + 1
                continue
            if status == 401 and os.environ.get("ONENOTE_ACCESS_TOKEN"):
                die("Graph rejected ONENOTE_ACCESS_TOKEN (HTTP 401); it may have expired.")
            if status == 401 and not refreshed:
                refreshed = force = True
                continue
            if status in (0, 429, 500, 502, 503, 504) and attempt < 4:
                wait = retry_wait(err, attempt)
                if wait > MAX_RETRY_WAIT:
                    die("Graph is throttling (HTTP %d, retry after %ds). Try again later." % (status, wait))
                sleep(wait)
                continue
            if isinstance(err, HttpError):
                b = _json_body(err.body)
                detail = (b.get("error") or {}).get("message") if isinstance(b.get("error"), dict) else b.get("error_description")
                die("Graph GET %s failed (HTTP %d): %s" % (url, status, one_line(str(detail or "no details"))[:500]))
            die("Graph GET %s failed: %s" % (url, err))

    def collection(self, url, limit=None):
        """Every item, following @odata.nextLink. Not for a section's pages: see section_pages."""
        items = []
        while url and (limit is None or len(items) < limit):
            r = self.get(url)
            for v in r.get("value") or []:
                if limit is not None and len(items) >= limit:
                    break
                items.append(v)
            url = r.get("@odata.nextLink")
        return items


def retry_wait(err, attempt):
    wait = 2 ** attempt
    ra = (err.headers.get("retry-after") if isinstance(err, HttpError) else None) or ""
    if ra.strip().isdigit():
        wait = int(ra.strip())
    elif ra:
        try:
            from email.utils import parsedate_to_datetime
            wait = (parsedate_to_datetime(ra) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):
            pass
    return max(1, int(-(-wait // 1)))


def query(params):
    return "?" + "&".join("%s=%s" % (k, urllib.parse.quote(str(v), safe="")) for k, v in params)


def check_id(value, what):
    if not ID_RE.match(value or "") or not value.strip("."):
        die("'%s' is not a %s id (as this reader prints them)." % (value, what))
    return value


# --- local paths ------------------------------------------------------------------

def local_form(p):
    """A local path as this platform's Python can use it: ~ expanded; on
    Windows, Git Bash's /c/... as C:/..."""
    if not p:
        return p
    if p == "~" or p.startswith("~/") or p.startswith("~\\"):
        p = os.path.expanduser("~") + p[1:]
    if WINDOWS:
        m = re.match(r"^/([A-Za-z])(/|$)", p)
        if m:
            p = m.group(1).upper() + ":/" + p[3:]
    return p


def below(full, root):
    """Whether the full path FULL lies strictly below the full path ROOT."""
    return os.path.normcase(full).startswith(os.path.normcase(root.rstrip("\\/")) + os.sep)


def resolve_out_dir(d, cfg):
    """The full path of an output folder; with out_root set, it must lie below out_root."""
    if not d:
        die("--out-dir is required.")
    full = os.path.realpath(os.path.abspath(local_form(d)))
    if cfg.out_root:
        root = os.path.realpath(os.path.abspath(cfg.out_root))
        if not below(full, root):
            die("--out-dir '%s' must be below %s (out_root in %s)." % (d, root, config_path()))
    return full


def resolve_walk(f, cfg):
    """The full path of a --walk file (None without --walk); with out_root
    set, it must lie below out_root, as --out-dir must."""
    if f is None:
        return None
    if not f:
        die("--walk needs a file.")
    full = os.path.realpath(os.path.abspath(local_form(f)))
    if cfg.out_root:
        root = os.path.realpath(os.path.abspath(cfg.out_root))
        if not below(full, root):
            die("--walk '%s' must be below %s (out_root in %s)." % (f, root, config_path()))
    state = os.path.realpath(os.path.abspath(state_dir()))
    if os.path.normcase(full) == os.path.normcase(state) or below(full, state):
        die("--walk '%s' is inside the reader's state folder." % f)
    if os.path.exists(full) and not os.path.isfile(full):
        die("--walk '%s' exists and isn't a regular file." % f)
    return full


def safe_name(name, max_len=80):
    """A file or folder name from note content: no directory part, separators,
    control characters or leading dots; not a Windows device name."""
    n = (name or "").replace("\\", "/").split("/")[-1]
    n = re.sub(r'[:*?"<>|\x00-\x1f]', "_", n).strip().lstrip(".").strip()
    if not n:
        n = "untitled"
    if len(n) > max_len:
        ext = os.path.splitext(n)[1]
        if len(ext) > 10:
            ext = ""
        n = n[:max_len - len(ext)].strip() + ext
    n = n.rstrip(". ")
    if not n:
        n = "untitled"
    if re.match(r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|$)", n, re.I):
        n = "_" + n
    return n


def write_text(path, text):
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


# --- walk rows (format: the module docstring) -----------------------------------------

WALK_DROP = {ord(c): None for c in NET_WS_CHARS}


def walk_hash(text):
    """sha256:<hex> of the text with every whitespace character (NET_WS_CHARS) removed, UTF-8."""
    return "sha256:" + hashlib.sha256(text.translate(WALK_DROP).encode("utf-8")).hexdigest()


def walk_file_hash(path):
    with open(path, "rb") as f:
        return walk_hash(f.read().decode("utf-8"))


def walk_path(sec):
    """The section's path from the section list: "%", "/", control characters and U+2028/U+2029 escaped."""
    s = sec["path"].replace("%", "%25").replace("/", "%2F")
    return re.sub("[\x00-\x1f\x7f-\x9f\u2028\u2029]", lambda m: "".join("%%%02X" % b for b in m.group().encode("utf-8")), s)


def walk_row(page_id, sec, digest):
    return "%s\t%s/%s\t%s\n" % (page_id, walk_path(sec), page_id, digest)


def open_walk(path):
    """The walk file opened for appending, its folder created (None without --walk)."""
    if path is None:
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return open(path, "ab")


# --- sections ------------------------------------------------------------------------

def norm_path(p):
    return " > ".join(x.strip() for x in re.split(r"\s*>\s*", p))


def section_table(g):
    """Every section the account sees, with its path: Notebook > [Group > ...] > Section."""
    groups = {x["id"]: x for x in g.collection("me/onenote/sectionGroups" + query([
        ("$select", "id,displayName"), ("$expand", "parentSectionGroup($select=id,displayName)")]))}
    out = []
    for s in g.collection("me/onenote/sections" + query([
            ("$select", "id,displayName,lastModifiedDateTime"),
            ("$expand", "parentNotebook($select=id,displayName),parentSectionGroup($select=id,displayName)")])):
        parts = []
        gid = (s.get("parentSectionGroup") or {}).get("id")
        depth = 0
        while gid and gid in groups and depth < 50:
            parts.insert(0, one_line(groups[gid].get("displayName")))
            gid = (groups[gid].get("parentSectionGroup") or {}).get("id")
            depth += 1
        nb = s.get("parentNotebook") or {}
        nb_name = one_line(nb.get("displayName")) if nb else "?"
        out.append({
            "id": s["id"], "name": one_line(s.get("displayName")), "notebook": nb_name, "notebookId": nb.get("id"),
            "group": (s.get("parentSectionGroup") or {}).get("displayName"),
            "path": " > ".join([nb_name] + parts + [one_line(s.get("displayName"))]),
            "modified": iso(s.get("lastModifiedDateTime")),
        })
    return out


def resolve_section(g, args):
    """The section named by --section (a path) or --id."""
    if args.section and args.id:
        die("give --section or --id, not both.")
    if not args.section and not args.id:
        die('--section "<path>" or --id <sectionId> is required.')
    if args.id:
        check_id(args.id, "section")
    table = section_table(g)
    if args.id:
        hits = [s for s in table if s["id"] == args.id]
        if not hits:
            die("section id '%s' not found; run sections to see what this account can see." % args.id)
        return hits[0]
    want = norm_path(args.section).lower()
    hits = [s for s in table if norm_path(s["path"]).lower() == want]
    if len(hits) > 1:
        die("'%s' matches %d sections; use --id (see sections)." % (args.section, len(hits)))
    if not hits:
        die("section '%s' not found; run sections to see what this account can see." % args.section)
    return check_id(hits[0]["id"], "section") and hits[0]


def skip_pages(g, path, params, limit=None):
    """Every item of a page listing. Graph sends no @odata.nextLink for pages
    when $top is set (it capped a 130-page section at 100), so this pages with
    $skip."""
    pages = []
    skip = 0
    while limit is None or len(pages) < limit:
        r = g.get(path + query(params + [("$top", 100), ("$skip", skip)]))
        batch = r.get("value") or []
        pages.extend(batch)
        skip += len(batch)
        if len(batch) < 100 or skip >= 100000:
            break
    return pages[:limit] if limit is not None else pages


def section_pages(g, section_id, select, limit=None):
    """Every page of a section, oldest first."""
    return skip_pages(g, "me/onenote/sections/%s/pages" % section_id,
                      [("$select", select), ("$orderby", "createdDateTime")], limit)


def format_page(p, sec=None):
    return {
        "id": p.get("id"),
        "title": one_line(p.get("title")),
        "created": iso(p.get("createdDateTime")),
        "modified": iso(p.get("lastModifiedDateTime")),
        "section": sec["name"] if sec else (p.get("parentSection") or {}).get("displayName"),
        "notebook": sec["notebook"] if sec else (p.get("parentNotebook") or {}).get("displayName"),
    }


# --- page export ---------------------------------------------------------------------

def get_attr(tag, name):
    """The raw (still HTML-encoded) attribute value, or None."""
    m = re.search(WS + re.escape(name) + r'="([^"]*)"', tag, re.I)
    return m.group(1) if m else None


def decode(s):
    return net_html_decode(s) if s else s


def save_page_files(g, html_text, files_dir, attachments, images):  # noqa: C901 (docs/adr.md, 17)
    """Downloads the page's attachments and/or images, fresh, into an emptied
    files folder (left alone when neither is wanted). Returns the file list and
    the links to rewrite to local files."""
    files, used, repl = [], set(), {}
    if attachments or images:
        if os.path.isdir(files_dir):
            shutil.rmtree(files_dir)
        os.makedirs(files_dir)
    real_dir = os.path.realpath(files_dir)

    def local_name(wanted):
        base = safe_name(wanted, 100)
        name, i = base, 2
        while name.lower() in used:
            stem, ext = os.path.splitext(base)
            name = "%s_%d%s" % (stem, i, ext)
            i += 1
        used.add(name.lower())
        return name

    def save(raw_url, wanted, kind, also=()):
        url = decode(raw_url) or ""
        if not RESOURCE_RE.match(url) or re.search(r"/\.\.?/", url):
            if url:
                files.append({"kind": kind, "name": wanted, "skipped": "not a OneNote resource link"})
            return
        name = local_name(wanted)
        target = os.path.join(real_dir, name)
        if not os.path.realpath(target).startswith(real_dir + os.sep):
            die("unsafe attachment path: %s" % name)
        try:
            size = g.get(url, out_file=target)
        except (Refused, OSError) as e:
            if os.path.exists(target):
                os.remove(target)
            files.append({"kind": kind, "name": wanted, "error": str(e)})
            return
        if size == 0:
            # Seen for images with an all-zero resource id: Graph answers 200 with an empty body.
            os.remove(target)
            files.append({"kind": kind, "name": wanted, "unavailable": "OneNote returned an empty file for this resource"})
            return
        files.append({"kind": kind, "name": wanted, "path": target, "bytes": size})
        for u in (raw_url,) + tuple(also):
            if u:
                repl[u] = "files/" + name

    if attachments:
        for m in re.finditer(r"<object\b[^>]*>", html_text, re.I):
            name = decode(get_attr(m.group(0), "data-attachment"))
            if not name:
                name = "attachment." + MIME_EXT.get(get_attr(m.group(0), "type") or "", "bin")
            save(get_attr(m.group(0), "data"), name, "attachment")
    if images:
        n = 0
        for m in re.finditer(r"<img\b[^>]*>", html_text, re.I):
            tag = m.group(0)
            src, full = get_attr(tag, "src"), get_attr(tag, "data-fullres-src")
            typ = get_attr(tag, "data-fullres-src-type") or get_attr(tag, "data-src-type") or ""
            n += 1
            save(full or src, "image%03d.%s" % (n, MIME_EXT.get(typ, "png")), "image", (src,))
    for m in re.finditer(r"<iframe\b[^>]*>", html_text, re.I):
        files.append({"kind": "embedded", "url": decode(get_attr(m.group(0), "data-original-src")), "note": "external, not downloaded"})
    return files, repl


def page_meta(g, page_id):
    return g.get("me/onenote/pages/%s" % page_id + query([("$select", PAGE_SELECT + ",links"), ("$expand", PAGE_EXPAND)]))


def export_page(g, page_id, base_dir, known=None, sec=None, attachments=True, images=True, files_only=False):  # noqa: PLR0913 (docs/adr.md, 17)
    """Fetches a page fresh into <base_dir>/<title>_<id>/: page.txt, page.html,
    files/, metadata.json. files_only: only (re)download files/."""
    check_id(page_id, "page")
    meta = known if known is not None else page_meta(g, page_id)
    title = one_line(meta.get("title"))
    id_part = re.sub(r"[^A-Za-z0-9]", "", page_id)[:12]
    d = os.path.join(base_dir, "%s_%s" % (safe_name(title, 60), id_part))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, ".content-%s.tmp" % secrets.token_hex(6))
    try:
        g.get("me/onenote/pages/%s/content" % page_id, out_file=tmp)
        with open(tmp, "rb") as f:
            body = f.read().decode("utf-8-sig", "replace")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    files, repl = save_page_files(g, body, os.path.join(d, "files"), attachments or files_only, images or files_only)
    info = format_page(meta, sec)
    info["webUrl"] = ((meta.get("links") or {}).get("oneNoteWebUrl") or {}).get("href")
    info["dir"] = d
    if files_only:
        info["files"] = files
        return info
    text_path, html_path = os.path.join(d, "page.txt"), os.path.join(d, "page.html")
    write_text(text_path, page_text(meta.get("title"), iso(meta.get("createdDateTime")), body))
    local = body
    for k, v in repl.items():
        local = local.replace(k, v)
    write_text(html_path, local)
    info["text"], info["html"], info["files"] = text_path, html_path, files
    write_text(os.path.join(d, "metadata.json"), json.dumps(info, ensure_ascii=False, indent=2))
    return info


# --- sign-in --------------------------------------------------------------------------

def b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def sign_in_test(g):
    nb = g.collection("me/onenote/notebooks?$select=id")
    say("Test OK: %d notebook(s) visible." % len(nb))


def device_start(cfg):
    try:
        dc = post_login(cfg.auth_base + "/devicecode", {"client_id": cfg.client_id, "scope": REQUEST_SCOPE})
    except (HttpError, OSError) as e:
        die("could not start sign-in (%s). If your organisation blocks device code, run signin --browser." % login_error(e))
    pending = {"tenant": cfg.tenant, "client_id": cfg.client_id, "device_code": dc.get("device_code"),
               "interval": int(dc.get("interval", 5)), "expires_at": int(time.time()) + int(dc.get("expires_in") or 900)}
    write_secret(pending_path(), json.dumps(pending))
    say(str(dc.get("message") or ""))
    say("Code expires at %s." % datetime.fromtimestamp(pending["expires_at"]).strftime("%H:%M"))


def device_wait(cfg):
    p = pending_path()
    if not os.path.exists(p):
        die("no sign-in in progress. Run signin --device --start first.")
    try:
        pending = json.loads(read_secret(p))
        if pending.get("client_id") != cfg.client_id or pending.get("tenant") != cfg.tenant:
            die("the sign-in in progress is for another account. Run signin --device --start again.")
        interval = int(pending.get("interval", 5))
        while True:
            if time.time() > int(pending.get("expires_at") or 0):
                die("sign-in code expired. Start again.")
            sleep(interval)
            try:
                resp = post_login(cfg.auth_base + "/token", {
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "client_id": cfg.client_id, "device_code": pending.get("device_code")})
                break
            except HttpError as e:
                err = _json_body(e.body).get("error")
                if err == "authorization_pending":
                    continue
                if err == "slow_down":
                    interval += 5
                    continue
                die("sign-in failed (%s)" % login_error(e))
            except OSError as e:
                die("sign-in failed (%s)" % e)
    finally:
        if os.path.exists(p):
            os.remove(p)
    say("Signed in. Granted scope: %s" % save_token(resp, cfg))
    sign_in_test(Graph(cfg))


def open_browser(url):
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 - the URL is printed anyway
        pass


def browser_signin(cfg, timeout):  # noqa: C901 (docs/adr.md, 17)
    """Authorization code with PKCE (S256) through a one-request listener on
    http://localhost:<free port>/. The verifier and state stay in memory."""
    verifier = b64url(secrets.token_bytes(32))
    challenge = b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state = b64url(secrets.token_bytes(16))
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self):  # http.server's name
            u = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
            if result or u.path != "/" or not any(k in q for k in ("code", "error", "state")):
                self.send_error(404)
                return
            result.update(q)
            ok = q.get("state") == state and q.get("code") and not q.get("error")
            msg = ("Signed in. You can close this tab and return to the terminal." if ok
                   else "Sign-in failed. See the terminal.")
            page = ('<!doctype html><meta charset="utf-8"><title>OneNote sign-in</title><p>%s</p>' % msg).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    servers = [srv]

    class Server6(socketserver.TCPServer):
        address_family = socket.AF_INET6
    try:
        # A browser may resolve localhost to ::1 first: listen there too, on the same port.
        servers.append(Server6(("::1", srv.server_address[1]), Handler))
    except OSError:
        pass
    try:
        # "localhost", not 127.0.0.1: Entra ignores the port only for localhost redirects.
        redirect = "http://localhost:%d/" % srv.server_address[1]
        url = cfg.auth_base + "/authorize" + query([
            ("client_id", cfg.client_id), ("response_type", "code"), ("redirect_uri", redirect),
            ("response_mode", "query"), ("scope", REQUEST_SCOPE), ("state", state),
            ("code_challenge", challenge), ("code_challenge_method", "S256"), ("prompt", "select_account")])
        say("Opening your browser to sign in. If it doesn't open, open this URL yourself:")
        say(url)
        open_browser(url)
        deadline = time.time() + timeout
        while not result:
            if time.time() > deadline:
                die("timed out after %ds waiting for the browser sign-in." % timeout)
            ready, _, _ = select.select(servers, [], [], 0.5)
            for server in ready:
                if not result:
                    server.handle_request()
    finally:
        for server in servers:
            server.server_close()
    if result.get("state") != state:
        die("sign-in refused: the browser's answer didn't match this sign-in (state).")
    if result.get("error") or not result.get("code"):
        die("sign-in failed (%s: %s)" % (one_line(result.get("error", "no code")), one_line(result.get("error_description", ""))[:300]))
    try:
        resp = post_login(cfg.auth_base + "/token", {
            "client_id": cfg.client_id, "grant_type": "authorization_code", "code": result["code"],
            "redirect_uri": redirect, "code_verifier": verifier, "scope": REQUEST_SCOPE})
    except (HttpError, OSError) as e:
        die("sign-in failed (%s)" % login_error(e))
    say("Signed in. Granted scope: %s" % save_token(resp, cfg))
    sign_in_test(Graph(cfg))


def revoke_hint(cfg):
    if cfg.account == "personal":
        return 'To also revoke access: https://account.live.com/consent/Manage ("Microsoft Graph Command Line Tools").'
    return (
        "To also revoke access: sign out of all sessions at https://mysignins.microsoft.com "
        "(takes minutes; ends every sign-in of the account, this one included), "
        "or have a tenant admin remove the app's consent."
    )


# --- commands ---------------------------------------------------------------------------

def cmd_status(g, args):
    cfg = g.cfg
    out = {"account": cfg.account}
    failed = None
    try:
        if os.environ.get("ONENOTE_ACCESS_TOKEN"):
            out["source"] = "ONENOTE_ACCESS_TOKEN"
            out["signedIn"] = True
            scope = env_token_claims()["scp"]
        elif refresh_mode():
            out.update(source=REFRESH_VAR, refreshMode=refresh_mode(), signedIn=True)
            try:
                g.access_token()
            except Refused as e:
                if g.scope is None:
                    raise
                failed = e   # refused after the scope was known: report the scope, no Graph call
            scope = g.scope
        else:
            out["source"] = "token file"
            out["signedIn"] = os.path.exists(token_path())
            scope = json.loads(read_secret(token_path())).get("scope") if out["signedIn"] else None
        if out["signedIn"]:
            scopes = scopes_of(scope)
            out["grantedScope"] = " ".join(scopes)
            w = [s for s in scopes if WRITE_SCOPE_RE.search(s)]
            out["write"] = bool(w)
            if w:
                out["writeScopes"] = w
            if failed:
                raise failed
            out["notebookCount"] = len(g.collection("me/onenote/notebooks?$select=id"))
            out["working"] = True
        else:
            out["hint"] = sign_in_hint()
    except (Refused, ValueError) as e:
        out["working"] = False
        out["error"] = str(e)
    if cfg.out_root:
        out["outRoot"] = cfg.out_root
    emit(out)


def cmd_notebooks(g, args):
    r = g.collection("me/onenote/notebooks" + query([
        ("$select", "id,displayName,lastModifiedDateTime,isShared"), ("$orderby", "displayName")]))
    emit([{"id": x.get("id"), "name": one_line(x.get("displayName")), "modified": iso(x.get("lastModifiedDateTime")),
           "isShared": x.get("isShared")} for x in r])


def cmd_sections(g, args):
    if args.notebook:
        check_id(args.notebook, "notebook")
    rows = [s for s in section_table(g) if not args.notebook or s["notebookId"] == args.notebook]
    rows.sort(key=lambda s: s["path"].lower())
    emit([{k: s[k] for k in ("id", "name", "path", "notebook", "group", "modified")} for s in rows])


def cmd_pages(g, args):
    sec = resolve_section(g, args)
    pages = [format_page(p, sec) for p in section_pages(g, sec["id"], PAGE_SELECT, args.top or None)]
    pages.sort(key=lambda p: (p["created"] or "", p["title"].lower()))
    emit(pages)


def cmd_recent(g, args):
    limit = args.top or 20
    r = skip_pages(g, "me/onenote/pages", [
        ("$select", PAGE_SELECT), ("$expand", PAGE_EXPAND), ("$orderby", "lastModifiedDateTime desc")], limit)
    emit([format_page(p) for p in r])


def cmd_search(g, args):
    if not args.query:
        die('--query "<text>" is required.')
    limit = args.top or 50
    r = skip_pages(g, "me/onenote/pages", [
        ("$filter", "contains(tolower(title),'%s')" % args.query.lower().replace("'", "''")),
        ("$select", PAGE_SELECT), ("$expand", PAGE_EXPAND)], limit)
    emit([format_page(p) for p in r])


def _out_dir(args, cfg):
    d = resolve_out_dir(args.out_dir, cfg)
    os.makedirs(d, exist_ok=True)
    return d


def cmd_page(g, args):
    check_id(args.id or "", "page")
    resolve_out_dir(args.out_dir, g.cfg)
    walk = resolve_walk(args.walk, g.cfg)   # refused before anything is fetched
    if walk is None:
        d = _out_dir(args, g.cfg)
        emit(export_page(g, args.id, d, attachments=not args.no_attachments, images=not args.no_images))
        return
    with open_walk(walk) as wf:
        meta = page_meta(g, args.id)
        sec_id = (meta.get("parentSection") or {}).get("id")
        hits = [s for s in section_table(g) if sec_id and s["id"] == sec_id]
        if not hits:   # checked before the export: nothing is fetched or written for the page
            die("page '%s': its section isn't in the section list, so no walk row was written." % args.id)
        d = _out_dir(args, g.cfg)
        info = export_page(g, args.id, d, known=meta, attachments=not args.no_attachments, images=not args.no_images)
        wf.write(walk_row(args.id, hits[0], walk_file_hash(info["text"])).encode("utf-8"))
    emit(info)


def cmd_files(g, args):
    check_id(args.id or "", "page")
    d = _out_dir(args, g.cfg)
    emit(export_page(g, args.id, d, files_only=True))


def cmd_section_export(g, args):
    resolve_out_dir(args.out_dir, g.cfg)   # refused before anything is fetched
    wf = open_walk(resolve_walk(args.walk, g.cfg))   # refused before anything is fetched
    try:
        _section_export(g, args, wf)
    finally:
        if wf is not None:
            wf.close()


def _section_export(g, args, wf):
    sec = resolve_section(g, args)
    d = _out_dir(args, g.cfg)
    pages = section_pages(g, sec["id"], PAGE_SELECT + ",links")
    results, failed, rows = [], 0, []
    try:
        if PROGRESS is not None:
            PROGRESS(0, len(pages))
        for n, p in enumerate(pages, 1):
            try:
                i = export_page(g, p["id"], d, known=p, sec=sec, attachments=not args.no_attachments, images=not args.no_images)
                if wf is not None:
                    try:
                        rows.append(walk_row(p["id"], sec, walk_file_hash(i["text"])))
                    except OSError:
                        rows.append(walk_row(p["id"], sec, "unreadable"))
                results.append({"id": p["id"], "title": i["title"], "created": i["created"], "dir": i["dir"], "text": i["text"],
                                "files": sum(1 for f in i["files"] if "path" in f),
                                "unavailable": sum(1 for f in i["files"] if "unavailable" in f),
                                "errors": sum(1 for f in i["files"] if "error" in f)})
            except (Refused, OSError) as e:
                failed += 1
                results.append({"id": p.get("id"), "title": one_line(p.get("title")), "error": str(e)})
                if wf is not None and ID_RE.match(p.get("id") or ""):
                    rows.append(walk_row(p["id"], sec, "unreadable"))
            if PROGRESS is not None:   # outside the try above: its OSError (the client is gone) ends the export
                PROGRESS(n, len(pages))
    finally:
        if wf is not None:
            wf.write("".join(rows).encode("utf-8"))   # also the rows read so far when the loop stops
    emit({"outDir": d, "section": sec["path"], "pageCount": len(pages), "failed": failed, "pages": results})


def cmd_signin(cfg, args):
    if os.environ.get("ONENOTE_ACCESS_TOKEN"):
        say("Note: ONENOTE_ACCESS_TOKEN is set, so the reader uses it and ignores this sign-in.", sys.stderr)
    elif os.environ.get(REFRESH_VAR, "").strip():
        say("Note: %s is set; this sign-in's token file takes precedence over it." % REFRESH_VAR, sys.stderr)
    if args.browser == args.device:
        die("give signin --browser or signin --device.")
    if args.browser:
        if args.start or args.wait:
            die("--start and --wait are for signin --device.")
        browser_signin(cfg, args.timeout)
    elif args.start and args.wait:
        die("give --start or --wait, not both.")
    elif args.start:
        device_start(cfg)
    elif args.wait:
        device_wait(cfg)
    else:
        device_start(cfg)
        device_wait(cfg)


def cmd_signout(cfg, args):
    for p in (token_path(), pending_path()):
        if os.path.exists(p):
            os.remove(p)
    say("Signed out (cached token deleted). " + revoke_hint(cfg))
    if refresh_mode():
        say("Note: %s is set, so the reader now uses it (refresh mode)." % REFRESH_VAR, sys.stderr)


def cmd_export_refresh(cfg, args):
    """Refreshes this machine's sign-in, stores it, and prints the new refresh token (stdout only)."""
    if any(os.environ.get(k) for k in CLIENT_VARS):
        die("export-refresh prints a token; run it in your own terminal, not inside Claude Code or Copilot CLI.")
    if os.environ.get("ONENOTE_ACCESS_TOKEN") or os.environ.get(REFRESH_VAR, "").strip():
        die("export-refresh exports this machine's own sign-in; unset ONENOTE_ACCESS_TOKEN and %s first." % REFRESH_VAR)
    tok = read_token(cfg)
    resp = refresh_grant(cfg, tok.get("refresh_token") or "", sign_in_hint())
    save_token(resp, cfg, tok.get("refresh_token"))
    if not resp.get("refresh_token"):
        die("the sign-in service returned no new refresh token, so there is nothing to export (this machine's "
            "sign-in was refreshed and still works).")
    now = datetime.now(timezone.utc)
    life = ("less with federated sign-in" if cfg.account == "work"
            else "Microsoft doesn't document a personal account's limit")
    revoke = ("To revoke it: sign out of all your sessions (takes minutes); that also ends this machine's sign-in."
              if cfg.account == "work" else "To revoke it: remove \"Microsoft Graph Command Line Tools\" at "
              "https://account.live.com/consent/Manage, or use Sign out everywhere (up to 24 hours).")
    say(resp["refresh_token"])
    say("That is a new OneNote refresh token for this sign-in (read-only, Notes.Read). Paste it into the cloud "
        "environment's secret, or %s there; anyone who has it can read your notes. Valid up to about %s (%s; a "
        "password change ends it); re-seed by %s. This machine's sign-in should keep working. %s" % (
            REFRESH_VAR, (now + timedelta(days=90)).strftime("%Y-%m-%d"), life,
            (now + timedelta(days=80)).strftime("%Y-%m-%d"), revoke), sys.stderr)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        die("%s\n%s" % (message, USAGE))


def parse(argv):
    p = _Parser(prog="onenote.sh", add_help=False, allow_abbrev=False, usage=USAGE)
    sub = p.add_subparsers(dest="command")

    def cmd(name):
        return sub.add_parser(name, add_help=False, allow_abbrev=False)

    cmd("status")
    cmd("notebooks")
    cmd("sections").add_argument("--notebook")
    for name in ("pages", "section-export"):
        c = cmd(name)
        c.add_argument("--section")
        c.add_argument("--id")
        if name == "pages":
            c.add_argument("--top", type=int, default=0)
    cmd("recent").add_argument("--top", type=int, default=0)
    c = cmd("search")
    c.add_argument("--query")
    c.add_argument("--top", type=int, default=0)
    for name in ("page", "section-export", "files"):
        c = sub.choices[name] if name in sub.choices else cmd(name)
        if name == "page":
            c.add_argument("--id")
        c.add_argument("--out-dir")
        if name != "files":
            c.add_argument("--no-attachments", action="store_true")
            c.add_argument("--no-images", action="store_true")
            c.add_argument("--walk")
    sub.choices["files"].add_argument("--id")
    c = cmd("signin")
    c.add_argument("--browser", action="store_true")
    c.add_argument("--device", action="store_true")
    c.add_argument("--start", action="store_true")
    c.add_argument("--wait", action="store_true")
    c.add_argument("--timeout", type=int, default=300)
    cmd("signout")
    cmd("export-refresh")
    a = p.parse_args(argv)
    if not a.command:
        die("no command.\n" + USAGE)
    if getattr(a, "top", 0) < 0:
        die("--top must be positive.")
    if a.command == "signin" and not 10 <= a.timeout <= 1800:
        die("--timeout must be 10 to 1800 seconds.")
    return a


COMMANDS = {
    "status": cmd_status, "notebooks": cmd_notebooks, "sections": cmd_sections, "pages": cmd_pages,
    "recent": cmd_recent, "search": cmd_search, "page": cmd_page, "files": cmd_files,
    "section-export": cmd_section_export,
}


def main(argv=None):
    try:
        args = parse(sys.argv[1:] if argv is None else argv)
        cfg = read_config()
        if args.command == "signin":
            cmd_signin(cfg, args)
        elif args.command == "signout":
            cmd_signout(cfg, args)
        elif args.command == "export-refresh":
            cmd_export_refresh(cfg, args)
        else:
            COMMANDS[args.command](Graph(cfg), args)
        return 0
    except Refused as e:
        say("onenote: %s" % e, sys.stderr)
        return 1
    except OSError as e:
        say("onenote: %s" % (e.strerror and "%s: %s" % (e.strerror, e.filename) or e), sys.stderr)
        return 1
    except KeyboardInterrupt:
        say("onenote: interrupted", sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
