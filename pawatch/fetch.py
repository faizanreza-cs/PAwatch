"""Download payers' published PA lists, politely, keeping every version.

A source is a payer's page and a pattern its links match ("Med-Adv-Dual-Eff"), or one file's
address. Every matching link is a version of the list (payers post next quarter's list ahead of
its effective date, and keep the old ones), and the newest ``max`` are kept.

* **Polite:** robots.txt honoured, one request per second per host, a User-Agent that names the
  project, PDF and spreadsheet bodies only, a size cap.
* **By content:** each file is stored once under its SHA-256, and every outcome is appended to
  ``ledger.jsonl``, so a new version posted under an old address sits beside the old one. The
  next run asks the server whether a file changed (``If-None-Match`` / ``If-Modified-Since``).
* **Pages built by scripts:** links held in a page's JSON ("\\u003ca href=...") are read too,
  and a link needn't end in ".pdf": what comes back is checked.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx
import yaml

from pawatch.document import file_date, to_date

USER_AGENT = "pawatch/0.1 (+https://github.com/faizanreza-cs/PAwatch)"
MAX_BYTES = 40 * 1024 * 1024
_LINK = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_TAGS = re.compile(r"<[^>]+>")
_MONTH_YEAR = re.compile(r"(?<!\d)(?<!\d[-_.])(\d{1,2})[-_.](20\d\d)(?!\d)")
# "Effective Oct. 1, 2026", "Effective July, 1, 2026"
_LABEL_DATE = re.compile(r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,? "
                         r"\d{1,2},? \d{4})", re.I)  # fmt: skip
_FILE_MMDDYYYY = re.compile(r"(?<!\d)(\d\d)(\d\d)(20\d\d)(?!\d)")  # "...-code-list-07012026.pdf"


@dataclass
class Fetched:
    list_id: str
    url: str
    status: str  # ok | not_modified | not_found | blocked | not_document | too_large | error
    label: str = ""  # the link's text on the source page
    file: str | None = None
    sha256: str | None = None
    bytes: int = 0
    effective_hint: str | None = None  # a date in the link's text or address
    etag: str | None = None
    last_modified: str | None = None
    fetched_at: str = ""
    new: bool = False
    detail: str = ""


class Robots:
    """A site's robots.txt, read as RFC 9309 and Google read it: the group for our product name,
    else "*"; among the rules that match a path, the longest rule wins, and Allow wins a tie.
    (Python's own parser differs by version: 3.13 lets "Disallow: /sites*" beat a longer
    "Allow: /sites/default/files/", because it counts the characters the wildcard matched.)"""

    def __init__(self, text: str, agent: str = USER_AGENT) -> None:
        token = agent.split("/")[0].lower()
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            key, _, value = line.partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if rules:  # a new group starts
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.lower())
            elif key in ("allow", "disallow") and agents and value:
                rules.append((key == "allow", value))  # ("Disallow:" alone allows everything)
        if agents:
            groups.append((agents, rules))
        mine = [r for a, r in groups if any(x != "*" and x in token for x in a)]
        anyone = [r for a, r in groups if "*" in a]
        self.rules = [x for r in (mine or anyone) for x in r]

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        path = (p.path or "/") + (f"?{p.query}" if p.query else "")
        if path == "/robots.txt":
            return True
        best, allow = -1, True
        for allows, rule in self.rules:
            if _matches(rule, path) and (len(rule) > best or (len(rule) == best and allows)):
                best, allow = len(rule), allows
        return allow


def _matches(rule: str, path: str) -> bool:
    """A robots.txt path rule: a prefix, with "*" for any characters and "$" for the end."""
    anchored = rule.endswith("$")
    body = re.escape(rule.rstrip("$")).replace(r"\*", ".*")
    return re.match(body + ("$" if anchored else ""), unquote(path)) is not None


class Politeness:
    """robots.txt and one request per second per host."""

    def __init__(self, client: httpx.Client, delay: float = 1.0) -> None:
        self.client, self.delay = client, delay
        self._robots: dict[str, Robots | None] = {}
        self._last: dict[str, float] = {}

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        host = f"{p.scheme}://{p.netloc}"
        if host not in self._robots:
            try:
                r = self.get(host + "/robots.txt")
                # no robots.txt (or an error page): nothing is disallowed
                self._robots[host] = Robots(r.text) if r.status_code == 200 else None
            except httpx.HTTPError:
                self._robots[host] = None
        robots = self._robots[host]
        return robots is None or robots.allowed(url)

    def get(self, url: str, **kw: Any) -> httpx.Response:
        host = urlparse(url).netloc
        wait = self._last.get(host, 0) + self.delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return self.client.get(url, **kw)
        finally:
            self._last[host] = time.monotonic()


def kind(body: bytes, url: str, content_type: str) -> str | None:
    """ ".pdf", ".xlsx" or ".csv" for a document body, None for anything else (an HTML page
    served in place of a missing file)."""
    if body.startswith(b"%PDF"):
        return ".pdf"
    path = urlparse(url).path.lower()
    if body.startswith(b"PK\x03\x04") and (path.endswith((".xlsx", ".xlsm"))
                                            or "spreadsheet" in content_type):  # fmt: skip
        return ".xlsx"
    if path.endswith(".csv") and b"<html" not in body[:512].lower():
        return ".csv"
    return None


def _unescape(page: str) -> str:
    """Links a script-built page keeps in its JSON: ``\\u003ca href=\\"...\\"\\u003e``."""
    for a, b in (("\\u003c", "<"), ("\\u003e", ">"), ("\\u0026", "&"), ('\\"', '"'),
                 ("\\/", "/")):  # fmt: skip
        page = page.replace(a, b)
    return page


def links(page: str, base: str, pattern: str) -> list[tuple[str, str]]:
    """(address, link text) of the links whose address or text match ``pattern``."""
    out: dict[str, str] = {}
    for href, text in _LINK.findall(_unescape(page)):
        url = urljoin(base, html.unescape(href.strip()))
        label = " ".join(html.unescape(_TAGS.sub(" ", text)).split())
        if url.startswith("http") and re.search(pattern, f"{unquote(url)} {label}", re.I):
            out.setdefault(url, label)
    return list(out.items())


def hint(url: str, label: str) -> str | None:
    """The effective date a link's text or address gives ("January 1, 2027, Medicare
    Advantage...", "Med-Adv-Dual-Eff-10-1-26.pdf")."""
    if m := _LABEL_DATE.search(label):
        return to_date(m.group(1))
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    if found := file_date(name):
        return found
    # a month and year only ("UHC-Commercial-PA-Requirements-11-2026.pdf"): its first day
    if m := _MONTH_YEAR.search(name):
        mo, y = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return f"{y}-{mo:02d}-01"
    if m := _FILE_MMDDYYYY.search(name):
        return to_date(f"{m.group(1)}/{m.group(2)}/{m.group(3)}")
    return None


def read_ledger(folder: Path) -> list[dict[str, Any]]:
    path = folder / "ledger.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _download(p: Politeness, list_id: str, url: str, label: str, folder: Path,
              ledger: list[dict[str, Any]]) -> Fetched:  # fmt: skip
    now = datetime.now(UTC).isoformat(timespec="seconds")
    out = Fetched(list_id, url, "error", label, effective_hint=hint(url, label), fetched_at=now)
    if not p.allowed(url):
        out.status = "blocked"
        return out
    last = next((e for e in reversed(ledger) if e["url"] == url and e.get("sha256")), None)
    headers = {}
    if last and last.get("etag"):
        headers["If-None-Match"] = last["etag"]
    if last and last.get("last_modified"):
        headers["If-Modified-Since"] = last["last_modified"]
    try:
        r = p.get(url, headers=headers)
    except httpx.HTTPError as e:
        out.detail = type(e).__name__
        return out
    if r.status_code == 304 and last:
        out.status, out.file, out.sha256 = "not_modified", last["file"], last["sha256"]
        out.etag, out.last_modified = last.get("etag"), last.get("last_modified")
        return out
    if r.status_code != 200:
        out.status, out.detail = (
            ("not_found" if r.status_code == 404 else "error"),
            str(r.status_code),
        )
        return out
    body = r.content
    if len(body) > MAX_BYTES:
        out.status = "too_large"
        return out
    ext = kind(body, str(r.url), r.headers.get("content-type", ""))
    if ext is None:
        out.status = "not_document"
        return out
    sha = hashlib.sha256(body).hexdigest()
    name = f"{list_id}-{sha[:12]}{ext}"
    path = folder / "files" / name
    out.new = not path.exists()
    if out.new:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    out.status, out.file, out.sha256, out.bytes = "ok", name, sha, len(body)
    out.etag, out.last_modified = r.headers.get("etag"), r.headers.get("last-modified")
    return out


def fetch(sources: Path, folder: Path, only: list[str] | None = None,
          client: httpx.Client | None = None, delay: float = 1.0) -> list[Fetched]:  # fmt: skip
    """Download every source's versions into ``folder``; append each outcome to the ledger."""
    entries = yaml.safe_load(sources.read_text()) or []
    folder.mkdir(parents=True, exist_ok=True)
    ledger = read_ledger(folder)
    own = client is None
    client = client or httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60,
                                    follow_redirects=True)  # fmt: skip
    p = Politeness(client, delay)
    results: list[Fetched] = []
    try:
        for e in entries:
            if only and e["list_id"] not in only:
                continue
            targets: list[tuple[str, str]] = []
            if "url" in e:
                targets = [(e["url"], e.get("title", ""))]
            elif p.allowed(e["page"]):
                try:
                    r = p.get(e["page"])
                    found = links(r.text, str(r.url), e["match"])
                    # the newest ``max`` effective dates the links give, every link of each
                    # (a payer may post two files for one date: the build picks one)
                    dates = sorted({hint(*t) or "" for t in found}, reverse=True)
                    keep = set(dates[: int(e.get("max", 3))])
                    targets = [t for t in found if (hint(*t) or "") in keep]
                    if not targets:
                        results.append(Fetched(e["list_id"], e["page"], "not_found",
                                               detail="no link matches"))  # fmt: skip
                except httpx.HTTPError as err:
                    results.append(Fetched(e["list_id"], e["page"], "error",
                                           detail=type(err).__name__))  # fmt: skip
            else:
                results.append(Fetched(e["list_id"], e["page"], "blocked"))
            for url, label in targets:
                results.append(_download(p, e["list_id"], url, label, folder, ledger))
    finally:
        if own:
            client.close()
    with (folder / "ledger.jsonl").open("a") as f:
        for res in results:
            f.write(json.dumps(asdict(res)) + "\n")
    return results
