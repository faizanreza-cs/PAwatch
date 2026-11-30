"""Sign-in by an emailed link, sessions, CSRF, API keys.

* **Sign-in link:** a token signed with the app's secret, naming the email address; it expires
  after 15 minutes and works once (its hash is recorded when used).
* **Session:** the account id in a signed cookie (``SessionMiddleware``), HTTP-only, SameSite=Lax,
  Secure in production.
* **CSRF:** every form carries a per-session token, checked on every POST.
* **API keys:** shown once when made; only their SHA-256 is kept, compared in constant time.
* **Rate limits:** sign-in requests per address and per client, in memory.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.engine import Connection

from pawatch import db
from pawatch.web.settings import get

LINK_MAX_AGE = 15 * 60
_hits: dict[str, deque[float]] = defaultdict(deque)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get().secret, salt="pawatch-signin")


def signin_token(email: str) -> str:
    return _signer().dumps({"email": email.strip().lower(), "n": secrets.token_hex(8)})


def redeem(conn: Connection, token: str) -> str | None:
    """The email address a sign-in token names, once; None if it's bad, expired or used."""
    try:
        data = _signer().loads(token, max_age=LINK_MAX_AGE)
    except (SignatureExpired, BadSignature):
        return None
    h = hashlib.sha256(token.encode()).hexdigest()
    if conn.execute(select(db.used_tokens).where(db.used_tokens.c.token_hash == h)).first():
        return None
    conn.execute(db.used_tokens.insert().values(token_hash=h, used=now()))
    return str(data["email"])


def limited(key: str, most: int, window: float = 900.0) -> bool:
    """True when ``key`` has been seen ``most`` times in the last ``window`` seconds."""
    q, t = _hits[key], time.monotonic()
    while q and t - q[0] > window:
        q.popleft()
    if len(q) >= most:
        return True
    q.append(t)
    return False


def csrf_token(session: dict) -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return str(session["csrf"])


def csrf_ok(session: dict, sent: str | None) -> bool:
    want = session.get("csrf")
    return bool(want and sent) and hmac.compare_digest(str(want), str(sent))


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return "paw_" + secrets.token_urlsafe(30)


def account_for_key(conn: Connection, key: str) -> dict | None:
    if not key.startswith("paw_"):
        return None
    h = hash_key(key)
    row = (
        conn.execute(
            select(db.api_keys.c.account_id, db.api_keys.c.hash, db.accounts.c.plan)
            .join(db.accounts, db.accounts.c.id == db.api_keys.c.account_id)
            .where(db.api_keys.c.hash == h, db.api_keys.c.revoked.is_(False))
        )
        .mappings()
        .first()
    )
    if row is None or not hmac.compare_digest(row["hash"], h):
        return None
    return {"id": row["account_id"], "plan": row["plan"]}
