"""The onenote reader (plugins/onenote/scripts/onenote.py), in-process against
a fake Graph and identity platform (tests/onenote/fake_graph.py): never a
real account. The launcher (onenote.sh) runs as a subprocess, offline."""

import base64
import importlib.util
import io
import json
import os
import stat
import sys
import threading
import time

import pytest
from conftest import IS_WIN, REPO, posix

sys.path.insert(0, str(REPO / "tests" / "onenote"))
from fake_graph import FakeGraph

PLUGIN = REPO / "plugins" / "onenote"
SCRIPTS = PLUGIN / "scripts"
FIX = REPO / "tests" / "onenote"
RICH = "0-rich!1-page"


def _load():
    spec = importlib.util.spec_from_file_location("onenote", str(SCRIPTS / "onenote.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


on = _load()


class Out:
    def __init__(self):
        self.buffer = io.BytesIO()

    def write(self, s):
        self.buffer.write(s.encode("utf-8"))

    def flush(self):
        pass


class Res:
    def __init__(self, rc, out, err):
        self.rc, self.out, self.err = rc, out, err

    @property
    def json(self):
        return json.loads(self.out)

    def __repr__(self):
        return "Res(rc=%r, out=%r, err=%r)" % (self.rc, self.out[:2000], self.err)


@pytest.fixture
def slept(monkeypatch):
    """The reader's waits, recorded instead of slept."""
    waits = []
    monkeypatch.setattr(on, "sleep", waits.append)
    return waits


@pytest.fixture
def state(tmp_path, monkeypatch, slept):
    """A private state folder in tmp and no ONENOTE_ACCESS_TOKEN."""
    st = tmp_path / "config"
    monkeypatch.setenv("LOCALAPPDATA", str(st))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(st))
    monkeypatch.delenv("ONENOTE_ACCESS_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)
    return st / "onenote-graph"


@pytest.fixture
def fake(state, monkeypatch):
    f = FakeGraph(on)
    monkeypatch.setattr(on, "http_request", f.request)
    monkeypatch.setattr(on, "open_browser", f.open_browser)
    return f


@pytest.fixture
def cli(monkeypatch):
    def _run(*argv):
        o, e = Out(), Out()
        monkeypatch.setattr(sys, "stdout", o)
        monkeypatch.setattr(sys, "stderr", e)
        rc = on.main([str(a) for a in argv])
        return Res(rc, o.buffer.getvalue().decode("utf-8"), e.buffer.getvalue().decode("utf-8"))
    return _run


@pytest.fixture
def signed_in(fake, cli):
    r = cli("signin", "--device")
    assert r.rc == 0, r
    fake.log.clear()
    return fake


def write_config(state, **cfg):
    state.mkdir(parents=True, exist_ok=True)
    (state / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


TENANT = "11111111-2222-3333-4444-555555555555"
APP = "00000000-1111-2222-3333-444444444444"


def work_config(state):
    write_config(state, tenant=TENANT, client_id=APP)


def work_claims(**kw):
    c = {"scp": "Notes.Read", "aud": "https://graph.microsoft.com", "tid": TENANT, "appid": APP}
    c.update(kw)
    return {k: v for k, v in c.items() if v is not None}


def jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return "%s.%s.%s" % (enc({"alg": "RS256", "typ": "JWT"}), enc(claims), "c2lnbmF0dXJl")


# --- the page text: byte for byte the earlier reader's ----------------------------

@pytest.mark.parametrize("name,title,created", [
    ("page-rich", "Kitchen & Møde plan", "2026-03-04T09:15:00Z"),
    ("page-corners", " Corners:\ta\r\nb ", "2026-01-02T03:04:05Z"),
])
def test_text_golden(name, title, created):
    # The goldens were rendered by the earlier reader's own HtmlToText (PowerShell/.NET).
    html = (FIX / (name + ".html")).read_bytes().decode("utf-8")
    assert on.page_text(title, created, html).encode("utf-8") == (FIX / (name + ".golden")).read_bytes()


def test_page_export_writes_golden_text(signed_in, cli, tmp_path):
    r = cli("page", "--id", RICH, "--out-dir", tmp_path / "out", "--no-attachments", "--no-images")
    assert r.rc == 0, r
    info = r.json
    assert info["title"] == "Kitchen & Møde plan" and info["created"] == "2026-03-04T09:15:00Z"
    assert info["section"] == "Trips" and info["notebook"] == "Home"
    with open(info["text"], "rb") as f:
        assert f.read() == (FIX / "page-rich.golden").read_bytes()
    assert os.path.basename(info["text"]) == "page.txt"
    assert not [u for u in signed_in.urls() if "/resources/" in u]
    assert not os.path.exists(os.path.join(info["dir"], "files"))


def test_net_html_decode_differs_from_python():
    assert on.net_html_decode("&amp &copy &#65 &apos; &#-0; &#xD800;") == "&amp &copy &#65 ' \x00 &#xD800;"


def test_iso():
    assert on.iso("2026-03-04T09:15:00.9999999Z") == "2026-03-04T09:15:00Z"
    assert on.iso("2026-03-04T11:15:00+02:00") == "2026-03-04T09:15:00Z"
    assert on.iso(None) is None


# --- listing, paths and paging -------------------------------------------------------

def test_sections_paths(signed_in, cli):
    r = cli("sections")
    assert r.rc == 0, r
    paths = [s["path"] for s in r.json]
    assert "Home > Archive > 2025 > Trips" in paths and "Work Notes > Møde" in paths
    trips = next(s for s in r.json if s["id"] == "s-trips")
    assert trips["group"] == "2025" and trips["notebook"] == "Home" and trips["modified"].endswith("Z")
    assert len(trips["modified"]) == 20
    r = cli("sections", "--notebook", "nb-work")
    assert {s["notebook"] for s in r.json} == {"Work Notes"}


@pytest.mark.parametrize("path", ["Home > Archive > 2025 > Trips", "home>archive >  2025>TRIPS", " Home > Archive > 2025 > Trips "])
def test_pages_by_path(signed_in, cli, path):
    r = cli("pages", "--section", path)
    assert r.rc == 0, r
    assert [p["id"] for p in r.json] == [RICH]


def test_pages_paging_beyond_100(signed_in, cli):
    r = cli("pages", "--section", "Home > Projects")
    assert r.rc == 0, r
    ids = [p["id"] for p in r.json]
    assert len(ids) == 130 and len(set(ids)) == 130
    assert ids[0] == "0-proj000!1-x" and ids[-1] == "0-proj129!1-x"   # oldest first
    page_calls = [u for u in signed_in.urls() if "/sections/s-projects/pages" in u]
    assert len(page_calls) == 2 and "%24skip=100" in page_calls[1].replace("$skip", "%24skip")
    assert cli("pages", "--id", "s-projects", "--top", "105").json[-1]["id"] == "0-proj104!1-x"


@pytest.mark.parametrize("args,msg", [
    (("--section", "Work Notes > Old > Dup"), "matches 2 sections"),
    (("--section", "Home > Nope"), "not found"),
    (("--id", "s-missing"), "not found"),
    (("--id", "../me"), "is not a section id"),
    (("--id", "s-trips", "--section", "Home > Projects"), "not both"),
    ((), "is required"),
])
def test_pages_refusals(signed_in, cli, args, msg):
    r = cli("pages", *args)
    assert r.rc == 1 and msg in r.err, r


def test_recent_and_search(signed_in, cli):
    r = cli("recent", "--top", "3")
    assert r.rc == 0 and len(r.json) == 3, r
    r = cli("search", "--query", "MØDE")
    assert [p["id"] for p in r.json] == [RICH]


def test_section_export_all_pages_text_only(signed_in, cli, tmp_path):
    r = cli("section-export", "--section", "Home > Projects", "--out-dir", tmp_path / "x", "--no-attachments", "--no-images")
    assert r.rc == 0, r
    j = r.json
    assert j["pageCount"] == 130 and j["failed"] == 0 and j["section"] == "Home > Projects"
    with open(j["pages"][129]["text"], "rb") as f:
        assert f.read() == b"# Note 129\nCreated: 2025-01-01T00:02:09Z\n\nBody of note 129\n"


def test_always_fresh(signed_in, cli, tmp_path):
    out = tmp_path / "out"
    page = next(p for p in signed_in.data["pages"] if p["id"] == "0-mode!1-page")
    first = cli("page", "--id", page["id"], "--out-dir", out, "--no-attachments", "--no-images").json
    page["content"] = "<html><body><p>Agenda, edited</p></body></html>"   # modified time unchanged
    second = cli("page", "--id", page["id"], "--out-dir", out, "--no-attachments", "--no-images").json
    assert first["text"] == second["text"]
    with open(second["text"], encoding="utf-8") as f:
        assert "Agenda, edited" in f.read()


# --- files: resources only from Graph ---------------------------------------------------

@pytest.mark.parametrize("path,ok", [
    ("me/onenote/resources/1-abc!2/$value", True),
    ("sites/x/onenote/resources/1-abc/content", True),
    ("me/messages/x/$value", False),
    ("me/drive/items/x/content", False),
    ("me/onenote/pages/x/content", False),
    ("me/onenote/resources/1-abc", False),
    ("me/onenote/resources/1-abc/$value?x=1", False),
])
def test_resource_links(path, ok):
    """On Graph too, only a OneNote resource link is downloaded: a page can hold any link."""
    assert bool(on.RESOURCE_RE.match("https://graph.microsoft.com/v1.0/" + path)) is ok


def test_files(signed_in, cli, tmp_path):
    out = tmp_path / "out"
    r = cli("files", "--id", RICH, "--out-dir", out)
    assert r.rc == 0, r
    files = r.json["files"]
    got = {f["name"]: f for f in files if "path" in f}
    assert set(got) == {"Quote & plan.pdf", "../../escape.txt", "image001.jpg", "image002.png"}
    fdir = os.path.join(r.json["dir"], "files")
    for f in got.values():
        assert os.path.dirname(f["path"]) == os.path.realpath(fdir)
    assert sorted(os.listdir(fdir)) == ["Quote & plan.pdf", "escape.txt", "image001.jpg", "image002.png"]
    with open(os.path.join(fdir, "image001.jpg"), "rb") as fh:
        assert fh.read() == b"JPEGDATA-full"   # the full-resolution image
    assert [f for f in files if f.get("skipped")] == [{"kind": "image", "name": "image003.png", "skipped": "not a OneNote resource link"}]
    assert any(f["kind"] == "embedded" for f in files)
    assert not os.path.exists(os.path.join(r.json["dir"], "page.txt"))
    assert all(u.startswith("https://graph.microsoft.com/") for u in signed_in.urls("GET"))
    assert not [u for u in signed_in.urls() if "evil" in u]
    # A later text-only read leaves the files alone.
    r2 = cli("page", "--id", RICH, "--out-dir", out, "--no-attachments", "--no-images")
    assert r2.rc == 0 and len(os.listdir(fdir)) == 4


def test_page_with_files_rewrites_html(signed_in, cli, tmp_path):
    r = cli("page", "--id", RICH, "--out-dir", tmp_path / "o")
    assert r.rc == 0, r
    with open(r.json["html"], encoding="utf-8") as f:
        h = f.read()
    assert 'src="files/image001.jpg"' in h and "0-att1" not in h
    with open(r.json["text"], "rb") as f:
        assert f.read() == (FIX / "page-rich.golden").read_bytes()   # text from the original HTML


def test_network_error_is_one_failed_file(signed_in, cli, tmp_path, monkeypatch):
    def flaky(method, url, headers=None, data=None, timeout=60):
        if "0-att1" in url:
            raise OSError("InvalidURL: bad url")
        return signed_in.request(method, url, headers, data, timeout)
    monkeypatch.setattr(on, "http_request", flaky)
    r = cli("files", "--id", RICH, "--out-dir", tmp_path / "o")
    assert r.rc == 0, r
    err = [f for f in r.json["files"] if "error" in f]
    assert [f["name"] for f in err] == ["Quote & plan.pdf"] and "InvalidURL" in err[0]["error"]
    assert len([f for f in r.json["files"] if "path" in f]) == 3


def test_network_errors_are_refusals(monkeypatch):
    # http_request turns urllib's non-OSError failures into OSError (status 0 for the retry loop).
    class Boom:
        def open(self, req, timeout=None):
            raise on.http.client.InvalidURL("bad url")
    monkeypatch.setattr(on, "_OPENER", Boom())
    with pytest.raises(OSError, match="InvalidURL"):
        on.http_request("GET", "https://graph.microsoft.com/v1.0/x")


def test_section_export_keeps_going(signed_in, cli, tmp_path):
    signed_in.fail.append({"match": "/pages/0-proj005!1-x/content", "status": 500, "times": 10})
    r = cli("section-export", "--id", "s-projects", "--out-dir", tmp_path / "o", "--no-attachments", "--no-images")
    assert r.rc == 0, r
    assert r.json["failed"] == 1 and r.json["pageCount"] == 130
    assert [p["id"] for p in r.json["pages"] if "error" in p] == ["0-proj005!1-x"]


def test_unwritable_output_is_refused(signed_in, cli, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    r = cli("page", "--id", RICH, "--out-dir", blocker / "sub", "--no-attachments", "--no-images")
    assert r.rc == 1 and r.err.startswith("onenote: "), r


def test_recent_beyond_100(signed_in, cli):
    r = cli("recent", "--top", "120")
    assert r.rc == 0 and len(r.json) == 120, r
    assert len({p["id"] for p in r.json}) == 120


def test_resource_error_is_reported(signed_in, cli, tmp_path):
    signed_in.fail.append({"match": "0-att1", "status": 404})
    r = cli("files", "--id", RICH, "--out-dir", tmp_path / "o")
    assert r.rc == 0, r
    err = [f for f in r.json["files"] if "error" in f]
    assert len(err) == 1 and err[0]["name"] == "Quote & plan.pdf"


# --- read-only: GET to Graph only --------------------------------------------------------

def test_only_get_to_graph_and_post_to_login(signed_in, cli, tmp_path):
    cli("signin", "--device")
    cli("section-export", "--section", "Home > Archive > 2025 > Trips", "--out-dir", tmp_path / "o")
    for r in signed_in.log:
        if r["method"] == "GET":
            assert r["url"].startswith("https://graph.microsoft.com/v1.0/")
        else:
            assert r["method"] == "POST" and r["url"].startswith("https://login.microsoftonline.com/consumers/oauth2/v2.0/")


def test_graph_refuses_other_hosts(signed_in):
    g = on.Graph(on.read_config())
    for url in ("https://evil.example/v1.0/me", "http://graph.microsoft.com/v1.0/me", "https://graph.microsoft.com.evil.example/x",
                "https://graph.microsoft.com:8443/v1.0/me"):
        with pytest.raises(on.Refused, match="refusing to send the token"):
            g.get(url)
    assert not signed_in.log


def test_redirect_off_graph_not_followed(signed_in, cli, tmp_path):
    signed_in.fail.append({"match": "/pages/0-mode!1-page/content", "status": 302,
                           "headers": {"Location": "https://cdn.example/x"}})
    r = cli("page", "--id", "0-mode!1-page", "--out-dir", tmp_path / "o", "--no-attachments", "--no-images")
    assert r.rc == 1 and "not followed" in r.err, r
    assert not [u for u in signed_in.urls() if "cdn.example" in u]


@pytest.mark.parametrize("pid", ["../x", "a/b", "a?b", "a b", "", "..", "."])
def test_page_id_checked(signed_in, cli, tmp_path, pid):
    r = cli("page", "--id", pid, "--out-dir", tmp_path / "o")
    assert r.rc == 1 and "is not a page id" in r.err, r
    assert not signed_in.log


# --- scopes ------------------------------------------------------------------------------

@pytest.mark.parametrize("scope", ["Notes.Read User.Read offline_access", "Notes.ReadWrite offline_access",
                                   "https://graph.microsoft.com/Notes.Read https://graph.microsoft.com/Files.Read", "offline_access"])
def test_signin_refuses_extra_scopes(fake, cli, state, scope):
    fake.data["token"]["scope"] = scope
    r = cli("signin", "--device")
    assert r.rc == 1 and "refusing token" in r.err, r
    assert not (state / "token.json").exists()


def test_stored_token_scope_checked_again(signed_in, cli, state):
    tok = json.loads(on.read_secret(str(state / "token.json")))
    tok["scope"] = "Notes.Read Notes.ReadWrite"
    on.write_secret(str(state / "token.json"), json.dumps(tok))
    r = cli("notebooks")
    assert r.rc == 1 and "refusing token" in r.err, r
    st = cli("status").json
    assert st["write"] is True and st["writeScopes"] == ["Notes.ReadWrite"] and st["working"] is False


def test_status(fake, cli):
    st = cli("status").json
    assert st["signedIn"] is False and st["account"] == "personal" and "signin" in st["hint"]
    cli("signin", "--device")
    st = cli("status").json
    assert st == {"account": "personal", "source": "token file", "signedIn": True,
                  "grantedScope": "Notes.Read offline_access", "write": False, "notebookCount": 2, "working": True}


# --- token storage -----------------------------------------------------------------------

def test_token_file_protection(signed_in, state):
    raw = (state / "token.json").read_bytes()
    assert b"fake-refresh-token" not in raw if IS_WIN else b"fake-refresh-token" in raw
    if IS_WIN:
        assert raw.startswith(b"dpapi:v1:")
        assert json.loads(on.read_secret(str(state / "token.json")))["refresh_token"] == "fake-refresh-token"
    else:
        assert stat.S_IMODE(os.stat(str(state)).st_mode) == 0o700
        assert stat.S_IMODE(os.stat(str(state / "token.json")).st_mode) == 0o600
    assert not [n for n in os.listdir(str(state)) if n.startswith(".tmp-")]


def test_plaintext_token_from_powershell_reader(fake, cli, state):
    # The PowerShell reader's token.json: plaintext, no account fields.
    state.mkdir(parents=True)
    (state / "token.json").write_text(json.dumps({
        "access_token": "old-access", "refresh_token": "fake-refresh-token",
        "scope": "https://graph.microsoft.com/Notes.Read offline_access", "expires_at": int(time.time()) + 3000}), encoding="utf-8")
    r = cli("notebooks")
    assert r.rc == 0, r
    assert fake.log[0]["headers"]["Authorization"] == "Bearer old-access"
    raw = (state / "token.json").read_bytes()
    assert raw.startswith(b"dpapi:v1:") if IS_WIN else raw.startswith(b"{")


@pytest.mark.skipif(not IS_WIN, reason="DPAPI is Windows only")
def test_dpapi_round_trip():
    secret = "søme secret \U0001f600".encode()
    enc = on._dpapi(secret, True)
    assert secret not in enc and on._dpapi(enc, False) == secret


def test_refresh_when_expired(signed_in, cli, state):
    tok = json.loads(on.read_secret(str(state / "token.json")))
    tok["expires_at"] = 0
    on.write_secret(str(state / "token.json"), json.dumps(tok))
    r = cli("notebooks")
    assert r.rc == 0, r
    assert signed_in.log[0]["form"]["grant_type"] == "refresh_token"
    assert signed_in.log[1]["headers"]["Authorization"] == "Bearer fake-access-2"
    assert json.loads(on.read_secret(str(state / "token.json")))["expires_at"] > time.time()


def test_refresh_on_401(signed_in, cli):
    signed_in.fail.append({"match": "me/onenote/notebooks", "status": 401})
    r = cli("notebooks")
    assert r.rc == 0, r
    assert [x["method"] for x in signed_in.log] == ["GET", "POST", "GET"]


def test_retry_after(signed_in, cli, slept):
    signed_in.fail.append({"match": "me/onenote/notebooks", "status": 429, "times": 2, "headers": {"Retry-After": "3"}})
    slept.clear()
    assert cli("notebooks").rc == 0
    assert slept == [3, 3]


def test_throttle_too_long(signed_in, cli):
    signed_in.fail.append({"match": "me/onenote/notebooks", "status": 429, "headers": {"Retry-After": "120"}})
    r = cli("notebooks")
    assert r.rc == 1 and "throttling" in r.err, r


def test_signout(signed_in, cli, state):
    r = cli("signout")
    assert r.rc == 0 and "account.live.com" in r.out
    assert not (state / "token.json").exists()
    assert cli("notebooks").rc == 1


# --- ONENOTE_ACCESS_TOKEN -----------------------------------------------------------------

@pytest.mark.parametrize("claims", [work_claims(), work_claims(appid=None, azp=APP, aud="00000003-0000-0000-c000-000000000000")])
def test_env_token(fake, cli, state, monkeypatch, claims):
    work_config(state)
    t = jwt(claims)
    monkeypatch.setenv("ONENOTE_ACCESS_TOKEN", t)
    r = cli("notebooks")
    assert r.rc == 0, r
    assert {x["headers"]["Authorization"] for x in fake.log} == {"Bearer " + t}
    assert not fake.urls("POST") and sorted(os.listdir(str(state))) == ["config.json"]
    st = cli("status")
    assert st.json["source"] == "ONENOTE_ACCESS_TOKEN" and st.json["write"] is False
    assert t not in r.out + r.err + st.out + st.err


@pytest.mark.parametrize("token,msg,config", [
    ("EwBwA8l6BAAUopaque-personal-token", "not a JWT", True),
    (jwt({"roles": ["Notes.Read.All"], "tid": TENANT, "appid": APP}), "not a JWT", True),
    (jwt(work_claims(scp="Notes.Read User.Read")), "refusing token", True),
    (jwt(work_claims(scp="Notes.ReadWrite")), "refusing token", True),
    (jwt(work_claims()), "names none", False),
    (jwt(work_claims(appid="99999999-1111-2222-3333-444444444444")), "another app", True),
    (jwt(work_claims(appid=None)), "another app", True),
    (jwt(work_claims(tid="99999999-2222-3333-4444-555555555555")), "another tenant", True),
    (jwt(work_claims(aud="api://other")), "isn't a Microsoft Graph token", True),
])
def test_env_token_refused(fake, cli, state, monkeypatch, token, msg, config):
    if config:
        work_config(state)
    monkeypatch.setenv("ONENOTE_ACCESS_TOKEN", token)
    r = cli("notebooks")
    assert r.rc == 1 and msg in r.err, r
    assert not fake.log and token not in r.err


def test_env_token_401(fake, cli, state, monkeypatch):
    work_config(state)
    monkeypatch.setenv("ONENOTE_ACCESS_TOKEN", jwt(work_claims()))
    fake.fail.append({"match": "notebooks", "status": 401, "times": 5})
    r = cli("notebooks")
    assert r.rc == 1 and "may have expired" in r.err, r
    assert not fake.urls("POST")


# --- config: one account per machine, out_root -----------------------------------------------

def test_work_account_config(fake, cli, state):
    write_config(state, tenant="contoso.example", client_id="00000000-1111-2222-3333-444444444444")
    r = cli("signin", "--device")
    assert r.rc == 0, r
    posts = [x for x in fake.log if x["method"] == "POST"]
    assert all(x["url"].startswith("https://login.microsoftonline.com/contoso.example/oauth2/v2.0/") for x in posts)
    assert {x["form"]["client_id"] for x in posts} == {"00000000-1111-2222-3333-444444444444"}
    assert cli("status").json["account"] == "work"
    out = cli("signout").out
    assert "mysignins" in out and "all sessions" in out


def test_token_bound_to_account(signed_in, cli, state):
    write_config(state, tenant="contoso.example", client_id="00000000-1111-2222-3333-444444444444")
    r = cli("notebooks")
    assert r.rc == 1 and "another account" in r.err, r


@pytest.mark.parametrize("cfg,msg", [
    ({"tenant": "contoso.example"}, "together"),
    ({"tenant": "x", "client_id": "not-a-guid"}, "GUID"),
    ({"tenant": "a/b", "client_id": "00000000-1111-2222-3333-444444444444"}, "tenant id or domain"),
    ({"out_root": "relative/dir"}, "absolute"),
    ({"account": "other"}, "unknown key"),
])
def test_bad_config(fake, cli, state, cfg, msg):
    write_config(state, **cfg)
    r = cli("status")
    assert r.rc == 1 and msg in r.err, r


def test_out_root(signed_in, cli, state, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "root2").mkdir()
    write_config(state, out_root=str(root))
    for bad in (tmp_path / "elsewhere", root, tmp_path / "root2" / "x", str(root / "a" / ".." / ".." / "x")):
        r = cli("page", "--id", RICH, "--out-dir", bad, "--no-attachments", "--no-images")
        assert r.rc == 1 and "must be below" in r.err, (bad, r)
        r = cli("section-export", "--id", "s-trips", "--out-dir", bad)
        assert r.rc == 1 and "must be below" in r.err, (bad, r)
    assert not signed_in.log
    r = cli("files", "--id", RICH, "--out-dir", root / "wiki" / "x")
    assert r.rc == 0, r
    assert cli("status").json["outRoot"] == str(root)


@pytest.mark.skipif(IS_WIN, reason="symlinks need privileges on Windows")
def test_out_root_symlink_escape(signed_in, cli, state, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    os.symlink(str(tmp_path), str(root / "link"))
    write_config(state, out_root=str(root))
    r = cli("page", "--id", RICH, "--out-dir", root / "link" / "x")
    assert r.rc == 1 and "must be below" in r.err, r


@pytest.mark.skipif(not IS_WIN, reason="Git Bash paths")
def test_git_bash_out_dir(signed_in, cli, tmp_path):
    p = posix(tmp_path / "gb")
    gb = "/" + p[0].lower() + p[2:]
    r = cli("page", "--id", RICH, "--out-dir", gb, "--no-attachments", "--no-images")
    assert r.rc == 0 and os.path.isdir(str(tmp_path / "gb")), r


# --- sign-in -----------------------------------------------------------------------------------

def test_device_start_then_wait(fake, cli, state):
    r = cli("signin", "--device", "--start")
    assert r.rc == 0 and "FAKE-CODE" in r.out, r
    raw = (state / "pending.json").read_bytes()
    assert (b"fake-device-code" not in raw) if IS_WIN else (b"fake-device-code" in raw)
    r = cli("signin", "--device", "--wait")
    assert r.rc == 0 and "Signed in. Granted scope: https://graph.microsoft.com/Notes.Read offline_access" in r.out, r
    assert "Test OK: 2 notebook(s)" in r.out
    assert not (state / "pending.json").exists()
    assert "fake-access" not in r.out + r.err and "fake-refresh" not in r.out + r.err


def test_device_wait_without_start(fake, cli):
    r = cli("signin", "--device", "--wait")
    assert r.rc == 1 and "no sign-in in progress" in r.err


def test_browser_signin(fake, cli, state):
    r = cli("signin", "--browser", "--timeout", "20")
    assert r.rc == 0, r
    auth = fake.urls("BROWSER")[0]
    assert auth.startswith("https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize?")
    q = dict(on.urllib.parse.parse_qsl(on.urllib.parse.urlsplit(auth).query))
    assert q["code_challenge_method"] == "S256" and q["response_type"] == "code" and len(q["state"]) >= 20
    assert q["redirect_uri"].startswith("http://localhost:") and "openid" not in q["scope"]
    post = [x for x in fake.log if x["method"] == "POST"][0]["form"]
    assert post["grant_type"] == "authorization_code" and post["redirect_uri"] == q["redirect_uri"]
    assert len(post["code_verifier"]) >= 43 and post["code_verifier"] not in auth
    assert (state / "token.json").exists() and not (state / "pending.json").exists()


@pytest.mark.parametrize("browser,msg", [("bad-state", "state"), ("error", "access_denied")])
def test_browser_signin_refused(fake, cli, state, browser, msg):
    fake.browser = browser
    r = cli("signin", "--browser", "--timeout", "20")
    assert r.rc == 1 and msg in r.err, r
    assert not (state / "token.json").exists() and not fake.urls("POST")


def test_browser_signin_ipv6(fake, cli, state):
    import socket
    try:
        s = socket.socket(socket.AF_INET6)
        s.bind(("::1", 0))
        s.close()
    except OSError:
        pytest.skip("no IPv6 loopback")
    fake.browser_host = "[::1]"
    r = cli("signin", "--browser", "--timeout", "20")
    assert r.rc == 0, r
    assert (state / "token.json").exists()


def test_browser_signin_timeout(fake, state):
    fake.browser = "none"
    t0 = time.time()
    with pytest.raises(on.Refused, match="timed out"):
        on.browser_signin(on.read_config(), 1)
    assert time.time() - t0 < 10 and not (state / "token.json").exists()


def test_browser_listener_takes_one_request(fake, state, monkeypatch):
    # A stray request (favicon) is answered 404 and doesn't end the wait.
    stray = []

    def favicon_first(url):
        q = dict(on.urllib.parse.parse_qsl(on.urllib.parse.urlsplit(url).query))
        base = q["redirect_uri"].replace("//localhost:", "//127.0.0.1:")
        opener = on.urllib.request.build_opener(on.urllib.request.ProxyHandler({}))
        try:
            opener.open(base + "favicon.ico", timeout=10)
        except on.urllib.error.HTTPError as e:
            stray.append(e.code)
        fake.open_browser(url)

    monkeypatch.setattr(on, "open_browser", lambda url: threading.Thread(target=favicon_first, args=(url,), daemon=True).start())
    on.browser_signin(on.read_config(), 20)
    assert stray == [404] and (state / "token.json").exists()


@pytest.mark.parametrize("args,msg", [
    (("signin",), "--browser or signin --device"),
    (("signin", "--browser", "--device"), "--browser or signin --device"),
    (("signin", "--browser", "--start"), "for signin --device"),
    (("signin", "--device", "--start", "--wait"), "not both"),
    (("signin", "--browser", "--timeout", "5"), "10 to 1800"),
    (("frobnicate",), "invalid choice"),
    (("page", "--id", RICH, "--bogus"), "unrecognized"),
    (("pages", "--sec", "x"), "unrecognized"),
    ((), "no command"),
])
def test_usage_errors(fake, cli, args, msg):
    r = cli(*args)
    assert r.rc == 1 and msg in r.err, r


# --- the launcher, the plugin's files ------------------------------------------------------------

def test_launcher_status_offline(run, tmp_path):
    st = tmp_path / "st"
    r = run(["bash", posix(SCRIPTS / "onenote.sh"), "status"],
                 env={"LOCALAPPDATA": str(st), "XDG_CONFIG_HOME": str(st), "ONENOTE_ACCESS_TOKEN": None})
    assert r.rc == 0, r
    assert json.loads(r.out.decode("utf-8"))["signedIn"] is False
    r = run(["bash", posix(SCRIPTS / "onenote.sh"), "nope"], env={"LOCALAPPDATA": str(st), "XDG_CONFIG_HOME": str(st)})
    assert r.rc == 1 and b"onenote: " in r.err


def test_marketplace_entry():
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entries = [p for p in market["plugins"] if p["name"] == "onenote"]
    assert len(entries) == 1 and entries[0]["source"] == "./plugins/onenote"
    assert "pwsh" not in entries[0]["description"] and "PowerShell" not in entries[0]["description"]
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "onenote" and manifest["description"] == entries[0]["description"]


def test_skill_allows_reads_not_signin():
    skill = (PLUGIN / "skills" / "reader" / "SKILL.md").read_text(encoding="utf-8")
    head = skill.split("---")[1]
    allowed = [line.strip()[2:] for line in head.splitlines() if line.strip().startswith("- Bash(")]
    assert allowed and all("onenote.sh' " in a for a in allowed)
    assert not [a for a in allowed if "signin" in a or "signout" in a or a.endswith("onenote.sh' *)")]


def test_no_powershell_left():
    assert not list(PLUGIN.rglob("*.ps1"))


@pytest.mark.parametrize("path", sorted(p for p in list(PLUGIN.rglob("*")) + list(FIX.rglob("*"))
                                        if p.is_file() and "__pycache__" not in p.parts), ids=lambda p: p.name)
def test_lf_endings(path):
    assert b"\r\n" not in path.read_bytes() or path.suffix == ".html"
