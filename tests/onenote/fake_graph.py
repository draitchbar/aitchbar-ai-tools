"""A fake Microsoft Graph and identity platform for the onenote reader's tests.

FakeGraph.request replaces onenote.http_request (the reader's only network
call), so nothing reaches the network or a real account. It serves a small
invented OneNote account (build_data) as Graph does, including its quirk:
a section's pages come without @odata.nextLink when $top is set. Every
request is logged (method, url, headers, form), and each token request's form
as the reader sent it in token_forms. It accepts every refresh token it has
issued; rotate=True issues a new one with each answer. proxy_secret (off by
default) stands in for a cloud environment's secret proxy: it fills a token
request's refresh_token when the field is absent or equals proxy_placeholder.
"""

import base64
import hashlib
import json
import threading
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRAPH = "https://graph.microsoft.com/v1.0/"
RES = "https://graph.microsoft.com/v1.0/users('me')/onenote/resources/"


def build_data():
    """An invented account: two notebooks, nested section groups, a 130-page
    section, two sections with the same path, and the golden page."""
    nbs = [
        {"id": "nb-home", "displayName": "Home", "lastModifiedDateTime": "2026-05-01T10:00:00.123Z", "isShared": False},
        {"id": "nb-work", "displayName": "Work Notes", "lastModifiedDateTime": "2026-05-02T10:00:00Z", "isShared": True},
    ]
    groups = [
        {"id": "g-archive", "displayName": "Archive", "parentNotebook": "nb-home", "parentSectionGroup": None},
        {"id": "g-2025", "displayName": "2025", "parentNotebook": "nb-home", "parentSectionGroup": "g-archive"},
        {"id": "g-old", "displayName": "Old", "parentNotebook": "nb-work", "parentSectionGroup": None},
    ]
    secs = [
        {"id": "s-projects", "displayName": "Projects", "parentNotebook": "nb-home", "parentSectionGroup": None},
        {"id": "s-trips", "displayName": "Trips", "parentNotebook": "nb-home", "parentSectionGroup": "g-2025"},
        {"id": "s-mode", "displayName": "Møde", "parentNotebook": "nb-work", "parentSectionGroup": None},
        {"id": "s-dup1", "displayName": "Dup", "parentNotebook": "nb-work", "parentSectionGroup": "g-old"},
        {"id": "s-dup2", "displayName": "dup", "parentNotebook": "nb-work", "parentSectionGroup": "g-old"},
    ]
    for s in secs:
        s["lastModifiedDateTime"] = "2026-04-0%dT08:00:00.5Z" % (1 + len(s["id"]) % 9)
    pages = []
    for i in range(130):
        # Created oldest first, modified newest first: a $top without $skip would get the wrong 100.
        pages.append({"id": "0-proj%03d!1-x" % i, "title": "Note %03d" % i, "section": "s-projects",
                      "createdDateTime": "2025-01-01T00:%02d:%02dZ" % (i // 60, i % 60),
                      "lastModifiedDateTime": "2026-01-01T00:%02d:%02dZ" % ((129 - i) // 60, (129 - i) % 60),
                      "content": "<html><body><p>Body of note %03d</p></body></html>" % i})
    pages.append({"id": "0-rich!1-page", "title": "Kitchen & Møde plan", "section": "s-trips",
                  "createdDateTime": "2026-03-04T09:15:00.4567Z", "lastModifiedDateTime": "2026-03-04T09:15:00Z",
                  "contentFile": "page-rich.html"})
    pages.append({"id": "0-mode!1-page", "title": "Weekly", "section": "s-mode",
                  "createdDateTime": "2026-02-01T09:00:00Z", "lastModifiedDateTime": "2026-02-02T09:00:00Z",
                  "content": "<html><body><p>Agenda</p></body></html>"})
    return {
        "notebooks": nbs, "sectionGroups": groups, "sections": secs, "pages": pages,
        "resources": {"0-img1full": b"JPEGDATA-full", "0-img2": b"PNGDATA", "0-att1": b"%PDF-1.7 fake",
                      "0-att2": b"plain text"},
        "token": {"scope": "https://graph.microsoft.com/Notes.Read offline_access",
                  "refresh_token": "fake-refresh-token", "access_token": "fake-access", "expires_in": 3600},
    }


class FakeGraph:
    def __init__(self, onenote, data=None):
        self.on = onenote
        self.data = data or build_data()
        self.log = []
        self.fail = []          # [{"match": str, "status": int, "times": n, "headers": {...}}]
        self.challenge = None
        self.browser = "ok"     # what the fake browser answers: ok, bad-state, error, none
        self.browser_host = "127.0.0.1"   # where it sends the answer (localhost may mean ::1 here)
        self.n_tokens = 0
        self.token_forms = []
        self.issued = set()
        self.rotate = False
        self.proxy_secret = None
        self.proxy_placeholder = None
        self.omit = ()          # fields left out of token answers
        self._browser_thread = None

    # -- the reader's http_request ------------------------------------------------

    def request(self, method, url, headers=None, data=None, timeout=60):
        form = dict(urllib.parse.parse_qsl(data.decode("ascii"))) if data else None
        self.log.append({"method": method, "url": url, "headers": dict(headers or {}), "form": form})
        for f in self.fail:
            if f["match"] in url and f.get("times", 1) > 0:
                f["times"] = f.get("times", 1) - 1
                self.error(f["status"], f.get("body"), f.get("headers"))
        if url.startswith("https://login.microsoftonline.com/"):
            if method != "POST":
                self.error(405)
            form = dict(form or {})
            if url.endswith("/token"):
                self.token_forms.append(dict(form))
                if self.proxy_secret is not None and form.get("refresh_token") in (None, self.proxy_placeholder):
                    form["refresh_token"] = self.proxy_secret
            return self.login(url, form)
        if method != "GET":
            self.error(405)
        body = self.graph(url)
        if isinstance(body, (bytes, bytearray)):
            return 200, {}, bytes(body)
        return 200, {"content-type": "application/json"}, json.dumps(body).encode("utf-8")

    def error(self, status, body=None, headers=None):
        if body is None:
            body = {"error": {"code": "fake", "message": "fake error %d" % status}}
        raise self.on.HttpError(status, {k.lower(): v for k, v in (headers or {}).items()}, json.dumps(body).encode("utf-8"))

    # -- the identity platform ---------------------------------------------------------

    def login(self, url, form):
        path = urllib.parse.urlsplit(url).path
        if path.endswith("/devicecode"):
            return 200, {}, json.dumps({"device_code": "fake-device-code", "user_code": "FAKE-CODE", "interval": 0,
                                        "expires_in": 900,
                                        "message": "To sign in, open https://www.microsoft.com/link and enter the code FAKE-CODE."}).encode()
        if not path.endswith("/token"):
            self.error(404)
        t = self.data["token"]
        grant = form.get("grant_type")
        if grant == "authorization_code":
            h = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
            if form.get("code") != "fake-auth-code" or h != self.challenge:
                self.error(400, {"error": "invalid_grant", "error_description": "fake: bad code or verifier"})
        elif grant == "refresh_token":
            if form.get("refresh_token") not in self.issued | {t["refresh_token"]}:
                self.error(400, {"error": "invalid_grant", "error_description": "fake: bad refresh token"})
        elif grant != "urn:ietf:params:oauth:grant-type:device_code":
            self.error(400, {"error": "unsupported_grant_type"})
        self.n_tokens += 1
        rt = "%s-%d" % (t["refresh_token"], self.n_tokens) if self.rotate else t["refresh_token"]
        self.issued.add(rt)
        answer = {"token_type": "Bearer", "scope": t["scope"], "expires_in": t["expires_in"],
                  "access_token": "%s-%d" % (t["access_token"], self.n_tokens), "refresh_token": rt}
        return 200, {}, json.dumps({k: v for k, v in answer.items() if k not in self.omit}).encode()

    # -- Graph ---------------------------------------------------------------------------

    def by_id(self, kind, id_):
        return next((x for x in self.data[kind] if x["id"] == id_), None)

    def ref(self, kind, id_):
        x = self.by_id(kind, id_) if id_ else None
        return {"id": x["id"], "displayName": x["displayName"]} if x else None

    def page_json(self, p):
        s = self.by_id("sections", p["section"])
        return {"id": p["id"], "title": p["title"], "createdDateTime": p["createdDateTime"],
                "lastModifiedDateTime": p["lastModifiedDateTime"],
                "links": {"oneNoteWebUrl": {"href": "https://onenote.example/%s" % p["id"]}},
                "parentSection": self.ref("sections", p["section"]),
                "parentNotebook": self.ref("notebooks", s["parentNotebook"])}

    def listing(self, items, q, url, next_with_top=True):
        skip = int(q.get("$skip") or q.get("$skiptoken") or 0)
        if "$top" in q:
            top = int(q["$top"])
            r = {"value": items[skip:skip + top]}
            if next_with_top and skip + top < len(items):
                r["@odata.nextLink"] = url.split("&$skip=")[0] + "&$skip=%d" % (skip + top)
            return r
        r = {"value": items[skip:skip + 20]}
        if skip + 20 < len(items):
            base = url.split("$skiptoken=")[0].rstrip("?&")
            r["@odata.nextLink"] = base + ("&" if "?" in base else "?") + "$skiptoken=%d" % (skip + 20)
        return r

    def graph(self, url):
        if not url.startswith(GRAPH):
            self.error(404)
        path, _, qs = url[len(GRAPH):].partition("?")
        q = dict(urllib.parse.parse_qsl(qs))
        d = self.data
        parts = path.split("/")
        if path == "me/onenote/notebooks":
            return self.listing(sorted(d["notebooks"], key=lambda x: x["displayName"]), q, url)
        if path == "me/onenote/sectionGroups":
            return self.listing([{"id": g["id"], "displayName": g["displayName"],
                                  "parentSectionGroup": self.ref("sectionGroups", g["parentSectionGroup"])}
                                 for g in d["sectionGroups"]], q, url)
        if path == "me/onenote/sections":
            return self.listing([{"id": s["id"], "displayName": s["displayName"], "lastModifiedDateTime": s["lastModifiedDateTime"],
                                  "parentNotebook": self.ref("notebooks", s["parentNotebook"]),
                                  "parentSectionGroup": self.ref("sectionGroups", s["parentSectionGroup"])}
                                 for s in d["sections"]], q, url)
        if len(parts) == 5 and parts[:3] == ["me", "onenote", "sections"] and parts[4] == "pages":
            if not self.by_id("sections", parts[3]):
                self.error(404)
            ps = [p for p in d["pages"] if p["section"] == parts[3]]
            if q.get("$orderby") == "createdDateTime":
                ps.sort(key=lambda p: (p["createdDateTime"], p["id"]))
            else:
                ps.sort(key=lambda p: p["lastModifiedDateTime"], reverse=True)
            # Graph's quirk: with $top, a section's pages come without @odata.nextLink.
            return self.listing([self.page_json(p) for p in ps], q, url, next_with_top=False)
        if path == "me/onenote/pages":
            ps = list(d["pages"])
            f = q.get("$filter", "")
            if f.startswith("contains(tolower(title),'"):
                needle = f[len("contains(tolower(title),'"):-2].replace("''", "'")
                ps = [p for p in ps if needle in p["title"].lower()]
            ps.sort(key=lambda p: p["lastModifiedDateTime"], reverse=True)
            return self.listing([self.page_json(p) for p in ps], q, url)
        if len(parts) in (4, 5) and parts[:3] == ["me", "onenote", "pages"]:
            p = self.by_id("pages", parts[3])
            if not p:
                self.error(404)
            if len(parts) == 4:
                return self.page_json(p)
            if parts[4] == "content":
                if "contentFile" in p:
                    return (HERE / p["contentFile"]).read_bytes()
                return p["content"].encode("utf-8")
        if "/onenote/resources/" in path and path.endswith("/$value"):
            rid = path.split("/onenote/resources/")[1].split("/")[0]
            if rid in d["resources"]:
                return d["resources"][rid]
        self.error(404)

    # -- the browser --------------------------------------------------------------------

    def open_browser(self, url):
        """Answers the authorize URL by calling its redirect_uri, as Entra would."""
        self.log.append({"method": "BROWSER", "url": url, "headers": {}, "form": None})
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        self.challenge = q.get("code_challenge")
        if self.browser == "none":
            return
        state = "not-the-state" if self.browser == "bad-state" else q["state"]
        reply = ({"error": "access_denied", "error_description": "fake denied", "state": state} if self.browser == "error"
                 else {"code": "fake-auth-code", "state": state})
        target = q["redirect_uri"] + "?" + urllib.parse.urlencode(reply)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def go():
            opener.open(target.replace("//localhost:", "//%s:" % self.browser_host), timeout=10).read()
        self._browser_thread = threading.Thread(target=go, daemon=True)
        self._browser_thread.start()

    # -- helpers for assertions ----------------------------------------------------------

    def urls(self, method=None):
        return [r["url"] for r in self.log if method is None or r["method"] == method]
