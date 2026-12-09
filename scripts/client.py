"""PROSPERO HTTP session and the helpers that build the JSON the site stores.

Standard library only. See docs/API_NOTES.md for the endpoints.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import http.cookiejar
import json
import os
import random
import string
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://www.crd.york.ac.uk/PROSPERO/api/"
SITE = "https://www.crd.york.ac.uk/PROSPERO"
PURPOSE_SECTION = "6d05037c-58a5-4be1-bf6a-44c790bae137"
COCHRANE = "https://data.cochrane.org/search-n/concepts"
ONT = "http://data.cochrane.org/ontologies/core/"
PICO_FILTERS = {
    "condition": ["Condition", "Drug", "Event", "DrugCategory", "Procedure", "Investigation"],
    "intervention": ["AppliedIntervention", "Investigation"],
}
UA = "Mozilla/5.0 (compatible; prospero-registration-skill/1.0)"

CODES = {
    "comparator": {"none": "comparatorn", "comparator": "comparator", "both": "comparators"},
    "protocol": {"none": "noprotocolwritten", "doi": "protocolpublished", "upload": "protocolupload",
                 "unavailable": "protocolnotavailable"},
    "search_strategy": {"none": "nosearchstrategyavailable", "upload": "searchstrategyavailableupload",
                        "in_protocol": "searchstrategyavailable"},
    "screening": {"one": "screeningmethod1", "two_independent": "screeningmethod2",
                  "one_checked": "screeningmethod1m", "other": "screeningmethodother"},
    "extraction": {"none": "extractionmethodno", "one": "extractionmethod1", "two_independent": "extractionmethod2",
                   "one_checked": "extractionmethod1m", "other": "extractionmethodother"},
    "rob_method": {"two_independent": "robmethod2", "one_checked": "robmethod1m", "one": "robmethod1"},
    "funding": {"institution_supported": "fundingtypesup", "unfunded_own_time": "fundingtypeno",
                "funded": "fundingtypenoncom"},
    "reason": {"population": "continue-population", "intervention": "continue-pico", "outcomes": "continue-outcomes",
               "uptodate": "continue-uptodate", "methods": "continue-methods", "coi": "continue-conflict"},
}
METHODS = {
    "contacting authors": "contacting authors or experts",
    "reference list checking": "reference list checking (backward citation searching)",
    "searching conference proceedings": "searching conference proceedings",
    "searching dissertation and thesis databases": "searching dissertation and thesis databases",
    "searching trial or study registers": "searching trial or study registers",
    "snowballing": 'looking through all the articles that cite the papers included in the review '
                   '("snowballing" or forward citation searching)',
}


class ProsperoError(RuntimeError):
    pass


def load_env(*dirs: Path) -> None:
    """Read KEY=VALUE lines from .env files without overriding the real environment."""
    for d in dirs:
        f = d / ".env"
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Session:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.token: str | None = None
        self.user: dict = {}

    def _headers(self, extra: dict | None = None) -> dict:
        h = {
            "accept": "application/json, text/plain, */*",
            "user-agent": UA,
            "origin": "https://www.crd.york.ac.uk",
            "referer": SITE + "/register",
            "prospero-auth-token": base64.b64encode(str(int(time.time() * 1000)).encode()).decode(),
        }
        if self.token:
            h["prospero-access-token"] = self.token
        h.update(extra or {})
        return h

    def request(self, path: str, body=None, *, raw: bytes | None = None, headers: dict | None = None, timeout: int = 60):
        data = raw
        extra = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode()
            extra["content-type"] = "application/json"
        req = urllib.request.Request(API + path, data=data, headers=self._headers(extra))
        name = path.split("?")[0]
        try:
            with self.opener.open(req, timeout=timeout) as r:
                payload = r.read()
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            raise ProsperoError(f"{name}: HTTP {e.code} {detail}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise ProsperoError(f"{name}: {e}") from None
        if not payload:
            return None
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            raise ProsperoError(f"{name}: unexpected non-JSON reply") from None

    def login(self) -> dict:
        """Password login -> JWT. PROSPERO_TOKEN (a JWT copied from a browser session) skips it."""
        tok = os.environ.get("PROSPERO_TOKEN")
        if tok:
            self.token = tok
            self.user = {"email": os.environ.get("PROSPERO_EMAIL", "")}
            return self.user
        email, pw = os.environ.get("PROSPERO_EMAIL"), os.environ.get("PROSPERO_PASSWORD")
        if not email or not pw:
            raise ProsperoError("Set PROSPERO_EMAIL and PROSPERO_PASSWORD (in .env, or as Codespaces secrets).")
        resp = self.request("authenticate/basic", {"email": email, "password": pw})
        if not isinstance(resp, dict) or resp.get("status") == 500 or not resp.get("token"):
            msg = resp.get("errormessage", "no token returned") if isinstance(resp, dict) else "no token returned"
            raise ProsperoError(f"Login failed: {msg}")
        self.token = resp["token"]
        self.user = {k: v for k, v in resp.items() if k != "token"}
        return self.user

    def get_section(self, rv: str, section: str) -> dict:
        q = urllib.parse.urlencode({"recordversion": rv, "section": section, "purpose": PURPOSE_SECTION})
        g = self.request("record/section?" + q)
        if not g:
            raise ProsperoError(f"{section}: the server returned no section (wrong recordversion?)")
        return g

    def post_section(self, rv: str, data: dict) -> None:
        r = self.request("record/section", {"recordversion": rv, "data": data})
        if not r or r.get("status") != "success":
            raise ProsperoError(f"{data.get('section')}: save refused: {json.dumps((r or {}).get('errormessage', r))[:300]}")

    def dashboard(self, rv: str) -> dict:
        return self.request("record/recorddashboard?recordversionid=" + rv)["results"][0]

    def upload(self, pdf: Path) -> str:
        if pdf.stat().st_size > 2 * 1024 * 1024:
            raise ProsperoError(f"{pdf.name} is larger than PROSPERO's 2 MB upload limit")
        boundary = "----prospero" + uuid.uuid4().hex
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="uploaded_file"; filename="{pdf.name}"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode() + pdf.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        r = self.request("record/upload", raw=body, timeout=120,
                         headers={"content-type": f"multipart/form-data; boundary={boundary}", "enctype": "multipart/form-data"})
        if not r or r.get("status") != "ok":
            raise ProsperoError(f"upload of {pdf.name} failed: {r}")
        return r["filename"]

    def lookup(self, endpoint: str, q: str, count: int) -> list[dict]:
        r = self.request(f"record/{endpoint}?count={count}&q={urllib.parse.quote(q)}")
        return (r or {}).get("results", [])

    @staticmethod
    def pico(kind: str, q: str) -> list[dict]:
        """Cochrane PICO vocabulary: a public endpoint, called without any PROSPERO credentials."""
        filters = ",".join(ONT + f for f in PICO_FILTERS[kind])
        url = f"{COCHRANE}?fields=search&pageSize=100&filters={filters}&filtersOp=should&q={urllib.parse.quote(q)}"
        req = urllib.request.Request(url, headers={"accept": "application/json", "user-agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read()).get("results", [])
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return []


# --------------------------------------------------------------------------- #
# builders for the stored JSON
# --------------------------------------------------------------------------- #
def _key() -> str:
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(5))


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in (text or "").strip().splitlines() if p.strip()]


def editor(text: str, *, plain: bool = False) -> dict:
    """Draft.js editor object as the site stores it ({} = untouched)."""
    paras = paragraphs(text)
    if not paras:
        return {}
    if plain:  # the title editor stores tag-stripped text
        paras = [" ".join(paras)]
        datahtml = html.escape(paras[0], quote=False)
    else:
        datahtml = "".join(f"<p>{html.escape(p, quote=False)}</p>" for p in paras)
    blocks = [{"key": _key(), "text": p, "type": "unstyled", "depth": 0, "inlineStyleRanges": [],
               "entityRanges": [], "data": {}} for p in paras]
    return {"dataraw": {"blocks": blocks, "entityMap": {}}, "datahtml": datahtml, "datatext": ""}


def tag_item(r: dict) -> dict:
    item = {"id": r["@id"], "label": r["label"], "display": r["label"], "type": r["@type"]}
    if r.get("count") is not None:
        item["display"] = f"{r['label']} ({r['count']})"
        item["count"] = r["count"]
    return item


def best(results: list[dict], want: str) -> dict | None:
    """Exact label match first (highest count), then a label that starts with the query."""
    def count(r):
        try:
            return float(r.get("count") or 0)
        except (TypeError, ValueError):
            return 0.0
    w = want.strip().lower()
    exact = [r for r in results if r.get("label", "").strip().lower() == w]
    if exact:
        return max(exact, key=count)
    starts = [r for r in results if r.get("label", "").strip().lower().startswith(w)]
    return max(starts, key=count) if starts else None


def midnight_iso(day: dt.date, tz: ZoneInfo) -> str:
    """The date picker stores local midnight as a UTC ISO string."""
    local = dt.datetime(day.year, day.month, day.day, tzinfo=tz)
    return local.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def now_iso() -> str:
    n = dt.datetime.now(dt.timezone.utc)
    return n.strftime("%Y-%m-%dT%H:%M:%S.") + f"{n.microsecond // 1000:03d}Z"
