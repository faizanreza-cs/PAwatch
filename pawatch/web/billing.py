"""Stripe: Payment Links to subscribe, a webhook to set the plan.

A Payment Link carries the account id (``client_reference_id``), so the
``checkout.session.completed`` event says whose plan to set. The webhook checks Stripe's
signature (HMAC-SHA256 of ``timestamp.payload`` with the endpoint's secret, within 5 minutes)
and records each event id, so a replayed event changes nothing. Ending a subscription
(``customer.subscription.deleted``) moves the account back to the free plan.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Connection

from pawatch import db
from pawatch.web.auth import now

TOLERANCE = 300


def verify(payload: bytes, header: str, secret: str, at: float | None = None) -> bool:
    """Stripe's ``Stripe-Signature`` header: ``t=<time>,v1=<hex>[,v1=...]``."""
    if not secret or not header:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    try:
        t = int(parts.get("t", ""))
    except ValueError:
        return False
    if abs((at or time.time()) - t) > TOLERANCE:
        return False
    want = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    sigs = [v for k, v in (p.split("=", 1) for p in header.split(",") if "=" in p) if k == "v1"]
    return any(hmac.compare_digest(want, s) for s in sigs)


def sign(payload: bytes, secret: str, at: int | None = None) -> str:
    """A ``Stripe-Signature`` header for ``payload`` (tests, and checking a setup by hand)."""
    t = at or int(time.time())
    v = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={t},v1={v}"


def _plan(obj: dict[str, Any]) -> str:
    """The plan a checkout bought: the link's metadata, else the amount."""
    plan = (obj.get("metadata") or {}).get("plan")
    if plan in ("practice", "agency"):
        return str(plan)
    return "agency" if (obj.get("amount_total") or 0) >= 20000 else "practice"


def handle(conn: Connection, payload: bytes) -> str:
    """Apply one verified event. Returns what was done."""
    event = json.loads(payload)
    if conn.execute(select(db.stripe_events).where(
            db.stripe_events.c.event_id == event["id"])).first():  # fmt: skip
        return "already handled"
    conn.execute(db.stripe_events.insert().values(event_id=event["id"], received=now()))
    obj = event.get("data", {}).get("object", {})
    if event["type"] == "checkout.session.completed":
        ref = obj.get("client_reference_id")
        if not ref or not str(ref).isdigit():
            return "no account on the checkout"
        conn.execute(update(db.accounts).where(db.accounts.c.id == int(ref)).values(
            plan=_plan(obj), stripe_customer=obj.get("customer")))  # fmt: skip
        return "plan set"
    if event["type"] == "customer.subscription.deleted":
        conn.execute(update(db.accounts).where(
            db.accounts.c.stripe_customer == obj.get("customer")).values(plan="free"))  # fmt: skip
        return "back to free"
    return "ignored"
