"""Email through Resend's HTTP API. Without a key (a dev run, the tests) messages are kept in
``OUTBOX`` and printed, so the sign-in flow works locally."""

from __future__ import annotations

import httpx

from pawatch.web.settings import get

OUTBOX: list[dict[str, str]] = []


def send(to: str, subject: str, text: str, html: str | None = None,
         client: httpx.Client | None = None) -> bool:  # fmt: skip
    s = get()
    msg = {"from": s.email_from, "to": to, "subject": subject, "text": text}
    if html:
        msg["html"] = html
    if not s.resend_key:
        OUTBOX.append(msg)
        print(f"[mail to {to}] {subject}\n{text}\n")
        return True
    c = client or httpx.Client(timeout=20)
    try:
        r = c.post("https://api.resend.com/emails", json=msg,
                   headers={"Authorization": f"Bearer {s.resend_key}"})  # fmt: skip
        return r.status_code < 300
    except httpx.HTTPError:
        return False
    finally:
        if client is None:
            c.close()
