"""The downloader against a fake payer site."""

import json

import httpx

from pawatch.fetch import Robots, fetch, hint, links

PDF = b"%PDF-1.7\n" + b"x" * 100
SCRIPT = (
    '{"html":"\\u003ca href=\\"https://cdn.example.org/files/Medicare%20List%20-%20'
    '1-1-2027pdf\\"\\u003eJanuary 1, 2027, Medicare List\\u003c/a\\u003e"}'
)  # a script-built page keeps its links in JSON
PAGE = f"""<html><body>
<a href="/docs/List-Eff-10-1-26.pdf">Effective Oct. 1, 2026</a>
<a href="/docs/List-Eff-9-1-26.pdf">Effective Sept. 1, 2026</a>
<a href="/docs/List-Eff-8-1-26.pdf">Effective Aug. 1, 2026</a>
<a href="/docs/Other.pdf">Something else</a>
<script>{SCRIPT}</script>
</body></html>"""


def test_links_in_page_json_and_dates():
    found = links(PAGE, "https://payer.example.org/pa.html", r"List")
    urls = [u for u, _ in found]
    assert "https://payer.example.org/docs/List-Eff-10-1-26.pdf" in urls
    assert "https://cdn.example.org/files/Medicare%20List%20-%201-1-2027pdf" in urls
    assert "https://payer.example.org/docs/Other.pdf" not in urls
    assert hint(*found[-1]) == "2027-01-01"
    assert hint("https://x.org/List-Eff-9-1-26.pdf", "") == "2026-09-01"
    assert hint("https://x.org/UHC-Commercial-PA-Requirements-11-2026.pdf", "") == "2026-11-01"
    # BCBSTX: "Effective July, 1, 2026"; "ma-priorauth-code-list-07012026.pdf"
    assert hint("https://x.org/list.pdf", "Effective July, 1, 2026") == "2026-07-01"
    assert hint("https://x.org/ma-priorauth-code-list-07012026.pdf", "") == "2026-07-01"


def _server(seen: list):
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("if-none-match")))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        if request.url.path == "/pa.html":
            return httpx.Response(200, text=PAGE)
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        if "List" in request.url.path:
            return httpx.Response(200, content=PDF, headers={"etag": '"v1"'})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handle), base_url="https://payer.example.org")


def test_fetch_keeps_the_newest_versions_and_asks_before_downloading_again(tmp_path):
    sources = tmp_path / "s.yaml"
    sources.write_text(
        "- list_id: demo\n  payer: Demo\n  product: MA\n  title: t\n"
        "  page: https://payer.example.org/pa.html\n  match: List-Eff\n  max: 2\n"
        "- list_id: blocked\n  payer: Demo\n  product: MA\n  title: t\n"
        "  url: https://payer.example.org/private/List.pdf\n"
    )
    seen: list = []
    first = fetch(sources, tmp_path / "a", client=_server(seen), delay=0)
    got = {(r.list_id, r.effective_hint, r.status) for r in first}
    assert got == {
        ("demo", "2026-10-01", "ok"),
        ("demo", "2026-09-01", "ok"),
        ("blocked", None, "blocked"),
    }
    assert sum(r.new for r in first) == 1  # the two versions are one file here: stored once
    second = fetch(sources, tmp_path / "a", client=_server(seen), delay=0)
    assert {r.status for r in second if r.list_id == "demo"} == {"not_modified"}
    ledger = [json.loads(x) for x in (tmp_path / "a" / "ledger.jsonl").read_text().splitlines()]
    assert len(ledger) == 6


def test_robots_the_longest_rule_wins():
    # cigna.com: "Allow: /sites/default/files/" is longer than "Disallow: /sites*", so the PDFs
    # under it may be downloaded (as RFC 9309 and Google read it), but nothing else under /sites
    robots = Robots(
        "User-agent: *\nAllow: /core/*.css$\nDisallow: /core/\nAllow: /sites/default/files/\n"
        "Disallow: /sites*\nDisallow: /search*\n\nUser-agent: otherbot\nDisallow: /\n"
    )
    assert robots.allowed("https://x.org/sites/default/files/docs/b2/list.pdf")
    assert not robots.allowed("https://x.org/sites/other.pdf")
    assert robots.allowed("https://x.org/core/a.css")
    assert not robots.allowed("https://x.org/core/a.css.map")
    assert not robots.allowed("https://x.org/search?q=prior")
    assert robots.allowed("https://x.org/providers/precertification")
    assert not Robots("User-agent: pawatch\nDisallow: /\n").allowed("https://x.org/a.pdf")
