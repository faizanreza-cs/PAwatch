"""The web app end to end, on a database built from the synthetic corpus."""

import json
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from pawatch import db
from pawatch.web import billing, digest, mail
from pawatch.web.settings import get


@pytest.fixture(scope="module")
def client(tmp_path_factory, monkeypatch_module):
    tmp = tmp_path_factory.mktemp("web")
    from test_pipeline import build_archive

    url = build_archive(tmp)
    monkeypatch_module.setenv("PAWATCH_DATABASE_URL", url)
    monkeypatch_module.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch_module.setenv("STRIPE_LINK_PRACTICE", "https://buy.stripe.com/test_practice")
    get.cache_clear()
    from pawatch.web.app import create_app

    return TestClient(create_app())


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()
    get.cache_clear()


def csrf(c: TestClient, path: str = "/signin") -> str:
    m = re.search(r'name="csrf" value="([^"]+)"', c.get(path).text)
    assert m
    return m.group(1)


def sign_in(c: TestClient, email: str) -> None:
    mail.OUTBOX.clear()
    r = c.post("/signin", data={"email": email, "csrf": csrf(c)})
    assert "We sent a sign-in link" in r.text
    link = re.search(r"(/auth\?token=\S+)", mail.OUTBOX[-1]["text"]).group(1)
    r = c.get(link, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    again = c.get(link, follow_redirects=False)  # a link works once
    assert "expired or was used" in again.text


def test_public_pages_and_lookup(client):
    for path in ("/", "/lists", "/pricing", "/signin", "/healthz"):
        assert client.get(path).status_code == 200
    r = client.get("/code", params={"q": "27447"})
    assert r.status_code == 200 and "27447" in r.text
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_forms_need_their_token(client):
    r = client.post("/signin", data={"email": "a@b.org", "csrf": "nope"})
    assert r.status_code == 403


def test_watchlist_changes_and_plan_limit(client):
    sign_in(client, "biller@clinic.example")
    page = client.get("/app")
    assert page.status_code == 200
    token = csrf(client, "/app")
    r = client.post(
        "/app/watchlist",
        data={"codes": "27447, 22630\n70551-70553", "csrf": token},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert "27447" in client.get("/app").text
    over = client.post(
        "/app/watchlist", data={"codes": " ".join(f"9921{i}" for i in range(6)), "csrf": token}
    )
    assert over.status_code == 400  # the free plan watches 5
    assert client.get("/app/changes.csv").headers["content-type"].startswith("text/csv")


def test_api_keys_and_stripe_plan(client):
    with db.engine().begin() as conn:
        aid = (
            conn.execute(db.accounts.select().where(db.accounts.c.email == "biller@clinic.example"))
            .mappings()
            .one()["id"]
        )
    assert client.post("/app/keys", data={"csrf": csrf(client, "/app/account")}).status_code == 400
    event = {
        "id": "evt_1",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "client_reference_id": str(aid),
                "customer": "cus_1",
                "amount_total": 9900,
                "metadata": {"plan": "practice"},
            }
        },
    }
    body = json.dumps(event).encode()
    bad = client.post("/stripe/webhook", content=body, headers={"stripe-signature": "t=1,v1=x"})
    assert bad.status_code == 400
    sig = billing.sign(body, "whsec_test")
    ok = client.post("/stripe/webhook", content=body, headers={"stripe-signature": sig})
    assert ok.json()["result"] == "plan set"
    replay = client.post("/stripe/webhook", content=body, headers={"stripe-signature": sig})
    assert replay.json()["result"] == "already handled"
    r = client.post(
        "/app/keys",
        data={"name": "billing system", "csrf": csrf(client, "/app/account")},
        follow_redirects=True,
    )
    key = re.search(r"<code>(paw_[^<]+)</code>", r.text).group(1)
    assert "paw_" not in client.get("/app/account").text.replace(key[:10], "")  # shown once
    assert client.get("/v1/lists").status_code == 401
    lists = client.get("/v1/lists", headers={"X-API-Key": key}).json()["lists"]
    assert len(lists) == 5
    res = client.get("/v1/codes/27447", headers={"X-API-Key": key}).json()
    assert res["code"] == "27447" and res["results"]
    chg = client.get("/v1/changes", headers={"X-API-Key": key}).json()["changes"]
    assert chg and all(c["upcoming"] for c in chg)  # the second versions take effect in 2027


def test_digest_sends_each_change_once(client):
    mail.OUTBOX.clear()
    with db.engine().begin() as conn:
        changed = [
            r[0]
            for r in conn.execute(db.changes.select().with_only_columns(db.changes.c.code).limit(3))
        ]
        conn.execute(db.watchlists.update().values(codes="\n".join(changed)))
    with db.engine().begin() as conn:
        first = digest.run(conn, today=date(2026, 11, 30))
    assert first["accounts"] == 1 and first["changes"] >= 1
    assert "Coming up" in mail.OUTBOX[-1]["text"]
    with db.engine().begin() as conn:
        again = digest.run(conn, today=date(2026, 11, 30))
    assert again == {"accounts": 0, "changes": 0}


def test_status_page_shows_each_run(client):
    from pawatch import guard

    with db.engine().begin() as conn:
        guard.record_run(conn, {"northwind-health-plan": {"codes": 88, "changes": 4},
                                "bluefield-care": {"codes": 75, "changes": 0,
                                                   "held": [("x", "no codes read")]}},
                         run="2026-12-01T11:10:00+00:00")  # fmt: skip
    r = client.get("/status")
    assert r.status_code == 200
    assert "2026-12-01 11:10 UTC" in r.text
    assert 'class="run held"' in r.text and 'class="run ok"' in r.text
