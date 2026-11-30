"""Settings from the environment. Nothing secret has a default that works in production: the
app refuses to start in production without ``PAWATCH_SECRET``."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    secret: str
    base_url: str
    production: bool
    email_from: str
    resend_key: str
    stripe_webhook_secret: str
    payment_links: dict[str, str] = field(default_factory=dict)  # plan -> Stripe Payment Link
    portal_url: str = ""  # Stripe customer portal, to cancel or change a plan
    contact: str = "faizanreza01@gmail.com"


# plan -> (codes per watchlist, watchlists, API keys, price shown)
PLANS = {
    "free": (5, 1, 0, "$0"),
    "practice": (500, 1, 1, "$99 a month"),
    "agency": (2000, 10, 5, "$299 a month"),
}


@lru_cache(maxsize=1)
def get() -> Settings:
    production = _env("PAWATCH_ENV") == "production"
    secret = _env("PAWATCH_SECRET")
    if not secret:
        if production:
            raise RuntimeError("PAWATCH_SECRET must be set in production")
        secret = secrets.token_hex(32)  # a dev run: sessions end when the app restarts
    return Settings(
        secret=secret,
        base_url=_env("PAWATCH_BASE_URL", "http://localhost:8000").rstrip("/"),
        production=production,
        email_from=_env("PAWATCH_EMAIL_FROM", "PAwatch <alerts@example.org>"),
        resend_key=_env("RESEND_API_KEY"),
        stripe_webhook_secret=_env("STRIPE_WEBHOOK_SECRET"),
        payment_links={p: _env(f"STRIPE_LINK_{p.upper()}") for p in ("practice", "agency")},
        portal_url=_env("STRIPE_PORTAL_URL"),
    )
