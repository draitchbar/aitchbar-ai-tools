"""The onenote reader's refresh mode (ONENOTE_REFRESH_TOKEN) and export-refresh
(plugins/onenote/scripts/onenote.py), in-process against the fake Graph and
identity platform (tests/onenote/fake_graph.py), plus one MCP tool call. Never
a real account, token or the network: every token here is made up."""

import base64
import importlib.util
import io
import json
import os
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest
from conftest import REPO

sys.path.insert(0, str(REPO / "tests" / "onenote"))
from fake_graph import FakeGraph  # noqa: E402

SCRIPTS = REPO / "plugins" / "onenote" / "scripts"
RICH = "0-rich!1-page"
VAR = "ONENOTE_REFRESH_TOKEN"
LEAK = "FAKE-LEAK-rt.0123456789_abcdef"   # a distinctive made-up refresh token
TENANT = "11111111-2222-3333-4444-555555555555"
APP = "00000000-1111-2222-3333-444444444444"
PERSONAL_FORM = {"client_id": "14d82eec-204b-4c2f-b7e8-296a70dab67e", "grant_type": "refresh_token",
                 "scope": "https://graph.microsoft.com/Notes.Read offline_access"}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


on = _load("onenote", SCRIPTS / "onenote.py")


class Out:
    def __init__(self):
        self.buffer = io.BytesIO()

    def write(self, s):
        self.buffer.write(s.encode("utf-8"))

    def flush(self):
        pass


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A state folder in tmp (not created), no ONENOTE_ACCESS_TOKEN."""
    st = tmp_path / "config"
    monkeypatch.setenv("LOCALAPPDATA", str(st))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(st))
    monkeypatch.delenv("ONENOTE_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(on, "sleep", lambda s: None)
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
        with monkeypatch.context() as m:
            m.setattr(sys, "stdout", o)
            m.setattr(sys, "stderr", e)
            rc = on.main([str(a) for a in argv])
        return rc, o.buffer.getvalue().decode("utf-8"), e.buffer.getvalue().decode("utf-8")
    return _run


@pytest.fixture
def signed_in(fake, cli):
    rc, out, err = cli("signin", "--device")
    assert rc == 0, err
    fake.log.clear()
    fake.token_forms.clear()
    return fake


@pytest.fixture
def secret(fake, monkeypatch):
    """network-secret mode, with the fake's proxy filling in LEAK."""
    fake.proxy_secret = LEAK
    fake.issued.add(LEAK)
    monkeypatch.setenv(VAR, "network-secret")
    return fake


@pytest.fixture
def literal(fake, monkeypatch):
    """The variable holds the refresh token LEAK, which the fake accepts."""
    fake.issued.add(LEAK)
    monkeypatch.setenv(VAR, LEAK)
    return fake


def work_config(state):
    state.mkdir(parents=True, exist_ok=True)
    (state / "config.json").write_text(json.dumps({"tenant": TENANT, "client_id": APP}), encoding="utf-8")


def posts(fake):
    return [r for r in fake.log if r["method"] == "POST"]


def files_under(d):
    out = {}
    for root, _, names in os.walk(str(d)):
        for n in names:
            with open(os.path.join(root, n), "rb") as fh:
                out[os.path.join(root, n)] = fh.read()
    return out


# --- the token request ----------------------------------------------------------------

def test_network_secret_omits_the_field(secret, cli, state):
    rc, out, err = cli("notebooks")
    assert rc == 0, err
    assert [n["id"] for n in json.loads(out)] == ["nb-home", "nb-work"]
    assert secret.token_forms == [PERSONAL_FORM]
    assert posts(secret)[0]["url"] == "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
    assert secret.log[1]["headers"]["Authorization"] == "Bearer fake-access-1"


def test_network_secret_placeholder(secret, cli, monkeypatch):
    monkeypatch.setattr(on, "NETWORK_SECRET_FIELD", "proxy-fills-this")
    secret.proxy_placeholder = "proxy-fills-this"
    rc, out, err = cli("notebooks")
    assert rc == 0, err
    assert secret.token_forms == [dict(PERSONAL_FORM, refresh_token="proxy-fills-this")]


def test_network_secret_without_a_proxy_fails(fake, cli, monkeypatch):
    monkeypatch.setenv(VAR, "network-secret")
    rc, out, err = cli("notebooks")
    assert rc == 1 and out == "" and err.startswith("onenote: token refresh failed (invalid_grant"), err
    assert "export-refresh" in err and VAR in err and "config.json" in err and "tenant and client_id" in err
    assert fake.token_forms == [PERSONAL_FORM] and fake.urls("GET") == []


def test_literal_value_is_sent(literal, cli, state, monkeypatch):
    work_config(state)
    monkeypatch.setenv(VAR, "  %s\n" % LEAK)   # stripped
    rc, out, err = cli("notebooks")
    assert rc == 0, err
    assert literal.token_forms == [{"client_id": APP, "grant_type": "refresh_token", "refresh_token": LEAK,
                                    "scope": PERSONAL_FORM["scope"]}]
    assert posts(literal)[0]["url"] == "https://login.microsoftonline.com/%s/oauth2/v2.0/token" % TENANT


@pytest.mark.parametrize("value", ["FAKE rt", "FAKE-rtø", "FAKE\x01rt"])
def test_bad_value_refused_unseen(fake, cli, monkeypatch, value):
    monkeypatch.setenv(VAR, value)
    rc, out, err = cli("notebooks")
    assert (rc, out) == (1, "")
    assert err == "onenote: ONENOTE_REFRESH_TOKEN must be printable ASCII without spaces (its value is not shown).\n"
    assert not fake.log


@pytest.mark.parametrize("scope", ["Notes.ReadWrite offline_access", "Notes.Read User.Read offline_access", None])
def test_write_scope_refused(literal, cli, scope):
    literal.data["token"]["scope"] = scope
    rc, out, err = cli("notebooks")
    assert rc == 1 and "refusing token" in err, err
    assert literal.urls("GET") == []


def test_no_access_token_refused(literal, cli):
    literal.omit = ("access_token",)
    rc, out, err = cli("notebooks")
    assert rc == 1 and "returned no access token" in err and "export-refresh" in err, err


# --- memory only ----------------------------------------------------------------------------

def test_nothing_written(secret, cli, state, tmp_path):
    before = sorted(os.listdir(str(tmp_path)))
    out_dir, walk = tmp_path / "out", tmp_path / "w" / "rows.tsv"
    for argv in (["status"], ["notebooks"], ["sections"], ["page", "--id", RICH, "--out-dir", out_dir, "--walk", walk]):
        rc, out, err = cli(*argv)
        assert rc == 0, err
    assert not state.parent.exists()
    assert sorted(os.listdir(str(tmp_path))) == sorted(before + ["out", "w"])


def test_rotated_refresh_token_not_kept(literal, cli):
    literal.rotate = True
    literal.fail.append({"match": "me/onenote/sections?", "status": 401})
    rc, out, err = cli("sections")
    assert rc == 0, err
    assert [f.get("refresh_token") for f in literal.token_forms] == [LEAK, LEAK]


def test_one_refresh_per_command(literal, cli):
    rc, out, err = cli("pages", "--section", "Home > Projects")
    assert rc == 0 and len(json.loads(out)) == 130, err
    assert len(posts(literal)) == 1 and len(literal.urls("GET")) == 4


def test_expiry_refreshes_again(literal, cli, monkeypatch):
    clock = [1.0e9]
    monkeypatch.setattr(on, "time", type("Clock", (), {"time": staticmethod(lambda: clock[0])}))
    real = literal.request

    def request(method, url, *a, **k):
        r = real(method, url, *a, **k)
        if "sectionGroups" in url:
            clock[0] += 3600   # the access token (expires_in 3600, less 120 s) runs out here
        return r
    monkeypatch.setattr(on, "http_request", request)
    rc, out, err = cli("sections")
    assert rc == 0, err
    assert [r["method"] for r in literal.log] == ["POST", "GET", "POST", "GET"]
    assert literal.log[3]["headers"]["Authorization"] == "Bearer fake-access-2"


def test_401_refreshes_once(literal, cli):
    literal.fail += [{"match": "me/onenote/notebooks", "status": 401},
                     {"match": "me/onenote/notebooks", "status": 503, "times": 2}]
    rc, out, err = cli("notebooks")
    assert rc == 0, err
    assert [r["method"] for r in literal.log] == ["POST", "GET", "POST", "GET", "GET", "GET"]
    assert {r["headers"]["Authorization"] for r in literal.log[3:]} == {"Bearer fake-access-2"}


# --- precedence --------------------------------------------------------------------------------

def test_token_file_wins(signed_in, cli, monkeypatch):
    monkeypatch.setenv(VAR, LEAK)
    rc, out, err = cli("status")
    assert rc == 0 and json.loads(out)["source"] == "token file" and "refreshMode" not in out
    assert cli("notebooks")[0] == 0
    assert signed_in.token_forms == []


def test_wrong_account_file_blocks_refresh_mode(signed_in, cli, state, monkeypatch):
    work_config(state)   # the token file is the personal account's
    monkeypatch.setenv(VAR, LEAK)
    rc, out, err = cli("notebooks")
    assert rc == 1 and "the cached sign-in is for another account" in err, err
    assert not signed_in.log


def env_jwt():
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    claims = {"scp": "Notes.Read", "aud": "https://graph.microsoft.com", "tid": TENANT, "appid": APP}
    return "%s.%s.c2ln" % (enc({"alg": "RS256"}), enc(claims))


def test_access_token_wins(literal, cli, state, monkeypatch):
    work_config(state)
    monkeypatch.setenv("ONENOTE_ACCESS_TOKEN", env_jwt())
    rc, out, err = cli("status")
    assert rc == 0 and json.loads(out)["source"] == "ONENOTE_ACCESS_TOKEN", err
    rc, out, err = cli("notebooks")
    assert rc == 0, err
    assert {r["headers"]["Authorization"] for r in literal.log} == {"Bearer " + env_jwt()}
    assert literal.token_forms == [] and not posts(literal)


def test_access_token_wins_over_all(signed_in, cli, state, monkeypatch):
    os.remove(str(state / "token.json"))
    work_config(state)
    assert cli("signin", "--device")[0] == 0   # a work account's token file
    signed_in.log.clear()
    signed_in.issued.add(LEAK)
    monkeypatch.setenv(VAR, LEAK)
    monkeypatch.setenv("ONENOTE_ACCESS_TOKEN", env_jwt())
    assert json.loads(cli("status")[1])["source"] == "ONENOTE_ACCESS_TOKEN"
    assert cli("notebooks")[0] == 0
    assert {r["headers"]["Authorization"] for r in signed_in.log} == {"Bearer " + env_jwt()} and not posts(signed_in)


@pytest.mark.parametrize("value", ["", "  "])
def test_empty_variable_is_unset(fake, cli, monkeypatch, value):
    monkeypatch.setenv(VAR, value)
    st = json.loads(cli("status")[1])
    assert st["source"] == "token file" and st["signedIn"] is False and not fake.log


# --- status ----------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["network-secret", "value"])
def test_status(secret, cli, monkeypatch, mode):
    if mode == "value":
        monkeypatch.setenv(VAR, LEAK)
    rc, out, err = cli("status")
    assert rc == 0, err
    assert json.loads(out) == {"account": "personal", "source": VAR, "refreshMode": mode, "signedIn": True,
                               "grantedScope": "Notes.Read offline_access", "write": False, "notebookCount": 2,
                               "working": True}
    assert len(posts(secret)) == 1


def test_status_write_scope(literal, cli):
    literal.data["token"]["scope"] = "Notes.ReadWrite offline_access"
    st = json.loads(cli("status")[1])
    assert st["grantedScope"] == "Notes.ReadWrite offline_access" and st["write"] is True
    assert st["writeScopes"] == ["Notes.ReadWrite"] and st["working"] is False and "refusing token" in st["error"]
    assert len(posts(literal)) == 1 and literal.urls("GET") == []


def test_status_no_access_token(literal, cli):
    literal.omit = ("access_token",)
    st = json.loads(cli("status")[1])
    assert st["grantedScope"] == "Notes.Read offline_access" and st["write"] is False and st["working"] is False
    assert "returned no access token" in st["error"] and "notebookCount" not in st
    assert len(posts(literal)) == 1 and literal.urls("GET") == []


@pytest.mark.parametrize("life", [None, 0, "soon"])
def test_no_token_lifetime_refused(literal, cli, life):
    literal.data["token"]["expires_in"] = life
    rc, out, err = cli("notebooks")
    assert rc == 1 and "returned no token lifetime (expires_in)" in err and "export-refresh" in err, err
    assert len(posts(literal)) == 1 and literal.urls("GET") == []


def test_status_failed_refresh(fake, cli, monkeypatch):
    monkeypatch.setenv(VAR, LEAK)   # not a token the fake issued
    st = json.loads(cli("status")[1])
    assert st["signedIn"] is True and st["working"] is False and "token refresh failed" in st["error"]
    assert "grantedScope" not in st and LEAK not in json.dumps(st)


# --- the token is never shown --------------------------------------------------------------------

def test_token_never_shown(literal, cli, state, tmp_path, monkeypatch):
    srv = _mcp(monkeypatch)
    outs = []
    out_dir = tmp_path / "out"
    walk = tmp_path / "rows.tsv"
    before = sorted(os.listdir(str(state.parent.parent)))
    for argv in (["status"], ["notebooks"], ["sections"], ["recent", "--top", "2"], ["search", "--query", "weekly"],
                 ["pages", "--section", "Work Notes > Møde"], ["page", "--id", RICH, "--out-dir", out_dir, "--walk", walk],
                 ["section-export", "--id", "s-mode", "--out-dir", out_dir, "--walk", walk],
                 ["files", "--id", RICH, "--out-dir", out_dir], ["signout"]):
        outs.append(cli(*argv))
    outs.append(srv.call_tool("notebooks", {})["content"][0]["text"])
    # Failure paths: a refused token, a write scope, no access token, an error that echoes it, a network error.
    literal.fail.append({"match": "/token", "status": 400, "times": 3,
                         "body": {"error": "invalid_grant", "error_description": "fake: %s was revoked" % LEAK}})
    outs += [cli("status"), cli("notebooks"), srv.call_tool("status", {})["content"][0]["text"]]
    literal.data["token"]["scope"] = "Notes.ReadWrite"
    outs += [cli("status"), cli("notebooks")]
    literal.data["token"]["scope"], literal.omit = "Notes.Read", ("access_token",)
    outs += [cli("notebooks")]

    def unreachable(*a, **k):
        raise OSError("proxy refused body %s" % LEAK)
    monkeypatch.setattr(on, "http_request", unreachable)
    outs += [cli("status"), cli("notebooks")]
    issued = ["fake-access-%d" % i for i in range(1, literal.n_tokens + 1)]
    assert issued and len(outs) == 19
    texts = [t for o in outs for t in (o[1:] if isinstance(o, tuple) else (o,))]
    assert sum("token refresh failed" in t for t in texts) >= 4
    files = files_under(out_dir)
    with open(str(walk), "rb") as fh:
        files["walk"] = fh.read()
    for secret_text in [LEAK] + issued:
        assert not [t for t in texts if secret_text in t], secret_text
        assert not [p for p, b in files.items() if secret_text.encode() in b], secret_text
    assert sorted(os.listdir(str(state.parent.parent))) == sorted(before + ["out", "rows.tsv"])
    assert not state.parent.exists()
    for r in literal.log:
        form = {k: v for k, v in (r["form"] or {}).items() if not (r["method"] == "POST" and k == "refresh_token")}
        assert LEAK not in json.dumps([r["url"], r["headers"], form]), r


# --- export-refresh -------------------------------------------------------------------------------

@pytest.mark.parametrize("var", ["CLAUDECODE", "COPILOT_CLI", "CLAUDE_PLUGIN_ROOT"])
def test_export_refused_inside_a_client(signed_in, cli, monkeypatch, var):
    monkeypatch.setenv(var, "1")
    rc, out, err = cli("export-refresh")
    assert (rc, out) == (1, "")
    assert err == ("onenote: export-refresh prints a token; run it in your own terminal, not inside Claude Code "
                   "or Copilot CLI.\n")
    assert not signed_in.log


@pytest.mark.parametrize("var", ["ONENOTE_ACCESS_TOKEN", VAR])
def test_export_refused_with_a_token_variable(signed_in, cli, monkeypatch, var):
    monkeypatch.setenv(var, "fake-value")
    rc, out, err = cli("export-refresh")
    assert rc == 1 and out == "" and "exports this machine's own sign-in" in err, err
    assert not signed_in.log


def test_export_needs_the_token_file(fake, cli, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "")   # empty: unset
    rc, out, err = cli("export-refresh")
    assert rc == 1 and out == "" and "Not signed in" in err, err
    assert not fake.log


@pytest.mark.parametrize("work", [False, True])
def test_export_prints_only_the_new_token(signed_in, cli, state, work):
    if work:   # a work account's sign-in, made through the fake as signin would
        os.remove(str(state / "token.json"))
        work_config(state)
        assert cli("signin", "--device")[0] == 0
        signed_in.log.clear()
        signed_in.token_forms.clear()
    signed_in.rotate = True
    n = signed_in.n_tokens
    rc, out, err = cli("export-refresh")
    assert rc == 0, err
    assert out == "fake-refresh-token-%d\n" % (n + 1)
    assert signed_in.token_forms == [{"client_id": APP if work else PERSONAL_FORM["client_id"], "grant_type": "refresh_token",
                                      "refresh_token": "fake-refresh-token", "scope": PERSONAL_FORM["scope"]}]
    now = datetime.now(timezone.utc)
    for days in (90, 80):
        assert (now + timedelta(days=days)).strftime("%Y-%m-%d") in err or \
            (now + timedelta(days=days, seconds=-5)).strftime("%Y-%m-%d") in err
    assert "valid up to about" in err.lower() and "re-seed by" in err and VAR in err and "fake-refresh" not in err
    if work:
        assert "federated" in err and "sign out of all your sessions" in err and "ends this machine's sign-in" in err
    else:
        assert "doesn't document" in err and "account.live.com/consent/Manage" in err and "mysignins" not in err
    tok = json.loads(on.read_secret(str(state / "token.json")))
    assert tok["refresh_token"] == out.strip() and tok["access_token"] == "fake-access-%d" % (n + 1)
    assert cli("notebooks")[0] == 0   # the stored sign-in still works


def test_export_ignores_blank_variable(signed_in, cli, monkeypatch):
    monkeypatch.setenv(VAR, " \t ")
    rc, out, err = cli("export-refresh")
    assert rc == 0 and out == "fake-refresh-token\n", err


def test_export_store_fails(signed_in, cli, monkeypatch):
    def broken(path, text):
        raise OSError(28, "No space left on device", path)
    monkeypatch.setattr(on, "write_secret", broken)
    signed_in.rotate = True
    rc, out, err = cli("export-refresh")
    assert rc == 1 and out == "" and "No space left on device" in err, err
    assert "fake-refresh-token-" not in err


def test_export_needs_a_new_refresh_token(signed_in, cli):
    signed_in.omit = ("refresh_token",)
    rc, out, err = cli("export-refresh")
    assert rc == 1 and out == "" and "no new refresh token" in err, err


def test_export_write_scope_refused(signed_in, cli, state):
    before = (state / "token.json").read_bytes()
    signed_in.data["token"]["scope"] = "Notes.ReadWrite offline_access"
    rc, out, err = cli("export-refresh")
    assert rc == 1 and out == "" and "refusing token" in err, err
    assert (state / "token.json").read_bytes() == before


def test_export_refresh_failed(signed_in, cli):
    signed_in.fail.append({"match": "/token", "status": 400, "body": {"error": "invalid_grant"}})
    rc, out, err = cli("export-refresh")
    assert rc == 1 and out == "" and "token refresh failed (invalid_grant" in err and "signin" in err, err


def test_usage_lists_export_refresh():
    assert "  export-refresh   (in your own terminal" in on.USAGE and "Refresh mode" in on.__doc__


# --- signin and signout mention the variable ---------------------------------------------------------

def test_signin_and_signout_notes(fake, cli, monkeypatch):
    monkeypatch.setenv(VAR, "network-secret")
    rc, out, err = cli("signin", "--device")
    assert rc == 0 and "ONENOTE_REFRESH_TOKEN is set; this sign-in's token file takes precedence" in err, err
    rc, out, err = cli("signout")
    assert rc == 0 and "ONENOTE_REFRESH_TOKEN is set, so the reader now uses it" in err, err


def test_signout_note_only_when_refresh_mode_applies(fake, cli, state, monkeypatch):
    work_config(state)
    assert cli("signin", "--device")[0] == 0
    monkeypatch.setenv(VAR, "network-secret")
    monkeypatch.setenv("ONENOTE_ACCESS_TOKEN", env_jwt())
    rc, out, err = cli("signout")
    assert rc == 0 and "now uses it" not in err, err


# --- the MCP server -----------------------------------------------------------------------------------

def _mcp(monkeypatch):
    """mcp_server, importing this test's reader (with the fake's patches)."""
    monkeypatch.setitem(sys.modules, "onenote", on)
    return _load("mcp_server_refresh", SCRIPTS / "mcp_server.py")


def test_mcp_tool_call_in_refresh_mode(secret, state, monkeypatch):
    srv = _mcp(monkeypatch)
    res = srv.call_tool("notebooks", {})
    assert res["isError"] is False, res
    assert [n["id"] for n in json.loads(res["content"][0]["text"])] == ["nb-home", "nb-work"]
    st = json.loads(srv.call_tool("status", {})["content"][0]["text"])
    assert st["source"] == VAR and st["refreshMode"] == "network-secret" and st["working"] is True
    assert len(secret.token_forms) == 2 and not state.parent.exists()   # one refresh per call; no token file
    tools = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert "export-refresh" not in {t["name"] for t in tools}


# --- error text in the refresh mode: the code only ---------------------------------------------------

AWKWARD = "FAKE+leak/rt=0123456789abcdef+/="   # quote_plus changes every one of +, / and =


def runs_of(value, n=8):
    return {value[i:i + n] for i in range(len(value) - n + 1)}


@pytest.mark.parametrize("value", [LEAK, AWKWARD])
def test_error_text_never_holds_the_token(fake, cli, monkeypatch, value):
    monkeypatch.setenv(VAR, value)
    texts = []
    fake.fail.append({"match": "/token", "status": 400, "times": 2,
                      "body": {"error": "invalid_grant", "error_description": "d" * 290 + value}})
    texts += cli("notebooks")[1:] + cli("status")[1:]
    fake.fail.append({"match": "/token", "status": 400, "times": 1,
                      "body": {"error": "refresh_token=" + value, "error_description": "x"}})
    texts += cli("notebooks")[1:]

    def echo(*a, **k):
        raise OSError("proxy rejected body: refresh_token=%s&scope=x" % urllib.parse.quote_plus(value))
    monkeypatch.setattr(on, "http_request", echo)
    texts += cli("notebooks")[1:] + cli("status")[1:]
    joined = "\n".join(texts)
    assert "token refresh failed (invalid_grant)" in joined and "token refresh failed (HTTP 400)" in joined
    assert "token refresh failed (OSError)" in joined
    for needle in runs_of(value) | runs_of(urllib.parse.quote_plus(value)):
        assert needle not in joined, needle


def test_file_route_401_refreshes_once(signed_in, cli):
    signed_in.fail += [{"match": "me/onenote/notebooks", "status": 401},
                       {"match": "me/onenote/notebooks", "status": 503, "times": 2}]
    rc, out, err = cli("notebooks")
    assert rc == 0, err
    assert [r["method"] for r in signed_in.log] == ["GET", "POST", "GET", "GET", "GET"]
