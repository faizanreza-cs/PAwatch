"""Routes: public lookups, sign-in, the customer's watchlist and change feed, API keys, the
Stripe webhook, and the JSON API (``/v1``).

Run: ``uvicorn pawatch.web.app:app``. Server-rendered pages, plain forms, no JavaScript needed.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select, update
from starlette.middleware.sessions import SessionMiddleware

from pawatch import codes as codes_mod
from pawatch import db
from pawatch.web import auth, billing, mail, queries
from pawatch.web.settings import PLANS, get

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))


def create_app() -> FastAPI:
    s = get()
    app = FastAPI(
        title="PAwatch", docs_url="/v1/docs", redoc_url=None, openapi_url="/v1/openapi.json"
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=s.secret,
        same_site="lax",
        https_only=s.production,
        max_age=30 * 24 * 3600,
    )
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Response:
        resp: Response = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if not request.url.path.startswith("/v1/docs"):  # the API reference loads its own UI
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
                "form-action 'self'; frame-ancestors 'none'"
            )
        return resp

    _routes(app)
    return app


def page(request: Request, name: str, **ctx: Any) -> HTMLResponse:
    acct = current(request)
    return templates.TemplateResponse(
        request,
        name,
        {
            "account": acct,
            "csrf": auth.csrf_token(request.session),
            "plans": PLANS,
            "contact": get().contact,
            **ctx,
        },
    )


def current(request: Request) -> dict[str, Any] | None:
    aid = request.session.get("account")
    if not aid:
        return None
    with db.engine().connect() as conn:
        row = conn.execute(select(db.accounts).where(db.accounts.c.id == aid)).mappings().first()
    return dict(row) if row else None


def need_account(request: Request) -> dict[str, Any]:
    acct = current(request)
    if acct is None:
        raise HTTPException(303, headers={"Location": "/signin"})
    return acct


def check_csrf(request: Request, csrf: str) -> None:
    if not auth.csrf_ok(request.session, csrf):
        raise HTTPException(403, "The form expired. Go back, reload the page and try again.")


def api_account(x_api_key: str = Header(default="")) -> dict[str, Any]:
    with db.engine().connect() as conn:
        acct = auth.account_for_key(conn, x_api_key)
    if acct is None:
        raise HTTPException(401, "Send a valid key in the X-API-Key header.")
    return acct


def _routes(app: FastAPI) -> None:
    @app.get("/healthz")
    def health() -> dict[str, Any]:
        with db.engine().connect() as conn:
            n = conn.execute(select(func.count()).select_from(db.lists)).scalar()
        return {"ok": True, "lists": n}

    # ------------------------------------------------------------------ public pages
    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        with db.engine().connect() as conn:
            lst = queries.lists(conn)
            up = [c for c in queries.changes(conn, limit=200) if c["upcoming"]]
        return page(request, "home.html", lists=lst, upcoming=up[:12], upcoming_total=len(up))

    @app.get("/code", response_class=HTMLResponse)
    def code(request: Request, q: str = "") -> HTMLResponse:
        found = queries.parse_codes(q)
        if not found:
            return page(request, "code.html", q=q, code=None, results=[], changes=[])
        if auth.limited(f"lookup:{request.client.host if request.client else ''}", 60, 3600):
            raise HTTPException(429, "Too many lookups from here. Sign in for more.")
        c = found[0]
        with db.engine().connect() as conn:
            results = queries.lookup(conn, c.text)
            chg = queries.changes(conn, [c], limit=50)
        return page(request, "code.html", q=q, code=c.text, results=results, changes=chg)

    @app.get("/lists", response_class=HTMLResponse)
    def all_lists(request: Request) -> HTMLResponse:
        with db.engine().connect() as conn:
            return page(request, "lists.html", lists=queries.lists(conn))

    @app.get("/lists/{list_id}", response_class=HTMLResponse)
    def one_list(request: Request, list_id: str) -> HTMLResponse:
        with db.engine().connect() as conn:
            lst = next((x for x in queries.lists(conn) if x["list_id"] == list_id), None)
            if lst is None:
                raise HTTPException(404, "No such list.")
            held = select(db.checks.c.doc_id).where(
                db.checks.c.held, db.checks.c.released.is_(None))  # fmt: skip
            docs = (
                conn.execute(
                    select(db.documents)
                    .where(db.documents.c.list_id == list_id, db.documents.c.doc_id.not_in(held))
                    .order_by(db.documents.c.effective.desc())
                )
                .mappings()
                .all()
            )
            chg = queries.changes(conn, list_ids=[list_id], limit=300)
        return page(request, "list.html", lst=lst, docs=docs, changes=chg)

    @app.get("/pricing", response_class=HTMLResponse)
    def pricing(request: Request) -> HTMLResponse:
        return page(request, "pricing.html")

    @app.get("/status", response_class=HTMLResponse)
    def status(request: Request) -> HTMLResponse:
        """Every daily run, per list: the record that the service runs and what it found."""
        with db.engine().connect() as conn:
            last = select(db.runs.c.run).distinct().order_by(db.runs.c.run.desc()).limit(14)
            runs = [r for (r,) in conn.execute(last)]
            cells: dict[tuple[str, str], dict[str, Any]] = {}
            if runs:
                q = select(db.runs).where(db.runs.c.run.in_(runs))
                for r in conn.execute(q).mappings():
                    cells[(r["list_id"], r["run"])] = dict(r)
            lst = conn.execute(select(db.lists).order_by(db.lists.c.payer)).mappings().all()
            held = conn.execute(select(db.checks.c.list_id, func.count()).where(
                db.checks.c.held, db.checks.c.released.is_(None)).group_by(
                db.checks.c.list_id)).all()  # fmt: skip
        return page(request, "status.html", runs=runs, lists=lst, cells=cells,
                    held=dict(held), last=runs[0] if runs else None)  # fmt: skip

    # ------------------------------------------------------------------ sign-in
    @app.get("/signin", response_class=HTMLResponse)
    def signin_form(request: Request) -> HTMLResponse:
        return page(request, "signin.html", sent=False)

    @app.post("/signin", response_class=HTMLResponse)
    def signin(request: Request, email: str = Form(...), csrf: str = Form("")) -> HTMLResponse:
        check_csrf(request, csrf)
        email = email.strip().lower()
        if "@" not in email or len(email) > 254 or " " in email:
            return page(request, "signin.html", sent=False, error="That isn't an email address.")
        host = request.client.host if request.client else ""
        if auth.limited(f"signin:{email}", 3) or auth.limited(f"signin-ip:{host}", 10):
            return page(
                request,
                "signin.html",
                sent=False,
                error="Too many sign-in emails. Try again in 15 minutes.",
            )
        link = f"{get().base_url}/auth?token={auth.signin_token(email)}"
        mail.send(
            email,
            "Your PAwatch sign-in link",
            f"Sign in to PAwatch: {link}\n\nThe link works once, for 15 minutes. If you "
            "didn't ask for it, ignore this email.",
        )
        return page(request, "signin.html", sent=True, email=email)

    @app.get("/auth")
    def redeem(request: Request, token: str = "") -> Response:
        with db.engine().begin() as conn:
            email = auth.redeem(conn, token)
            if email is None:
                return page(
                    request,
                    "signin.html",
                    sent=False,
                    error="That link has expired or was used. Ask for a new one.",
                )
            row = conn.execute(select(db.accounts.c.id).where(db.accounts.c.email == email)).first()
            if row is None:
                conn.execute(db.accounts.insert().values(email=email, created=auth.now()))
                aid = int(
                    conn.execute(
                        select(db.accounts.c.id).where(db.accounts.c.email == email)
                    ).scalar_one()
                )
                conn.execute(db.watchlists.insert().values(account_id=aid))
            else:
                aid = int(row[0])
        request.session.clear()
        request.session["account"] = aid
        return RedirectResponse("/app", 303)

    @app.post("/signout")
    def signout(request: Request, csrf: str = Form("")) -> Response:
        check_csrf(request, csrf)
        request.session.clear()
        return RedirectResponse("/", 303)

    # ------------------------------------------------------------------ the customer's app
    @app.get("/app", response_class=HTMLResponse)
    def dashboard(request: Request, acct: dict = Depends(need_account)) -> HTMLResponse:
        with db.engine().connect() as conn:
            wl = (
                conn.execute(select(db.watchlists).where(db.watchlists.c.account_id == acct["id"]))
                .mappings()
                .first()
            )
            codes = queries.parse_codes(wl["codes"]) if wl else []
            list_ids = [x for x in (wl["lists"] if wl else "").split() if x] or None
            rows = queries.watch_rows(conn, codes, list_ids) if codes else []
            chg = queries.changes(conn, codes, list_ids) if codes else []
            lst = queries.lists(conn)
        limit = PLANS[acct["plan"]][0]
        return page(
            request,
            "app.html",
            wl=wl,
            codes=codes,
            rows=rows,
            changes=chg,
            lists=lst,
            limit=limit,
            chosen=set(list_ids or []),
        )

    @app.post("/app/watchlist")
    def save_watchlist(
        request: Request,
        codes: str = Form(""),
        lists: list[str] = Form([]),
        csrf: str = Form(""),
        acct: dict = Depends(need_account),
    ) -> Response:
        check_csrf(request, csrf)
        parsed = queries.parse_codes(codes[:200_000])
        limit = PLANS[acct["plan"]][0]
        if len(parsed) > limit:
            raise HTTPException(
                400,
                f"Your plan watches up to {limit} codes or ranges; "
                f"this list has {len(parsed)}. See /pricing.",
            )
        with db.engine().begin() as conn:
            valid = {r[0] for r in conn.execute(select(db.lists.c.list_id))}
            conn.execute(
                update(db.watchlists)
                .where(db.watchlists.c.account_id == acct["id"])
                .values(
                    codes="\n".join(c.text for c in parsed),
                    lists="\n".join(x for x in lists if x in valid),
                )
            )
        return RedirectResponse("/app", 303)

    @app.get("/app/changes.csv")
    def changes_csv(acct: dict = Depends(need_account)) -> Response:
        with db.engine().connect() as conn:
            wl = (
                conn.execute(select(db.watchlists).where(db.watchlists.c.account_id == acct["id"]))
                .mappings()
                .first()
            )
            codes = queries.parse_codes(wl["codes"]) if wl else []
            list_ids = [x for x in (wl["lists"] if wl else "").split() if x] or None
            chg = queries.changes(conn, codes, list_ids, limit=10_000) if codes else []
        buf = io.StringIO()
        cols = [
            "payer",
            "product",
            "code",
            "change",
            "before",
            "after",
            "effective",
            "upcoming",
            "confirmed",
            "category",
            "url",
            "page",
        ]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(chg)
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=pawatch-changes.csv"},
        )

    @app.get("/app/account", response_class=HTMLResponse)
    def account(request: Request, acct: dict = Depends(need_account)) -> HTMLResponse:
        with db.engine().connect() as conn:
            keys = (
                conn.execute(
                    select(db.api_keys)
                    .where(db.api_keys.c.account_id == acct["id"])
                    .order_by(db.api_keys.c.id)
                )
                .mappings()
                .all()
            )
        s = get()
        links = {
            p: (
                f"{u}?client_reference_id={acct['id']}&prefilled_email={acct['email']}" if u else ""
            )
            for p, u in s.payment_links.items()
        }
        new_key = request.session.pop("new_key", None)
        return page(
            request, "account.html", keys=keys, links=links, portal=s.portal_url, new_key=new_key
        )

    @app.post("/app/keys")
    def make_key(
        request: Request,
        name: str = Form("API key"),
        csrf: str = Form(""),
        acct: dict = Depends(need_account),
    ) -> Response:
        check_csrf(request, csrf)
        most = PLANS[acct["plan"]][2]
        with db.engine().begin() as conn:
            live = conn.execute(
                select(func.count())
                .select_from(db.api_keys)
                .where(db.api_keys.c.account_id == acct["id"], db.api_keys.c.revoked.is_(False))
            ).scalar()
            if (live or 0) >= most:
                raise HTTPException(400, "Your plan's API keys are all in use. See /pricing.")
            key = auth.new_key()
            conn.execute(
                db.api_keys.insert().values(
                    account_id=acct["id"],
                    name=name.strip()[:80] or "API key",
                    hash=auth.hash_key(key),
                    prefix=key[:10],
                    created=auth.now(),
                )
            )
        request.session["new_key"] = key  # shown once, on the next page
        return RedirectResponse("/app/account", 303)

    @app.post("/app/keys/{key_id}/revoke")
    def revoke_key(
        request: Request, key_id: int, csrf: str = Form(""), acct: dict = Depends(need_account)
    ) -> Response:
        check_csrf(request, csrf)
        with db.engine().begin() as conn:
            conn.execute(
                update(db.api_keys)
                .where(db.api_keys.c.id == key_id, db.api_keys.c.account_id == acct["id"])
                .values(revoked=True)
            )
        return RedirectResponse("/app/account", 303)

    @app.post("/app/digest")
    def digest_setting(
        request: Request,
        on: str = Form(""),
        csrf: str = Form(""),
        acct: dict = Depends(need_account),
    ) -> Response:
        check_csrf(request, csrf)
        with db.engine().begin() as conn:
            conn.execute(
                update(db.accounts).where(db.accounts.c.id == acct["id"]).values(digest=on == "1")
            )
        return RedirectResponse("/app/account", 303)

    # ------------------------------------------------------------------ Stripe
    @app.post("/stripe/webhook")
    async def stripe_webhook(request: Request) -> JSONResponse:
        payload = await request.body()
        sig = request.headers.get("stripe-signature", "")
        if not billing.verify(payload, sig, get().stripe_webhook_secret):
            raise HTTPException(400, "Bad signature.")
        with db.engine().begin() as conn:
            result = billing.handle(conn, payload)
        return JSONResponse({"result": result})

    # ------------------------------------------------------------------ JSON API
    @app.get("/v1/lists")
    def api_lists(acct: dict = Depends(api_account)) -> dict[str, Any]:
        with db.engine().connect() as conn:
            out = []
            for x in queries.lists(conn):
                cur, up = x["current"], x["upcoming"]
                out.append(
                    {
                        "list_id": x["list_id"],
                        "payer": x["payer"],
                        "product": x["product"],
                        "title": x["title"],
                        "versions": x["versions"],
                        "current": cur and {"effective": cur["effective"], "url": cur["url"]},
                        "upcoming": up and {"effective": up["effective"], "url": up["url"]},
                    }
                )
        return {"lists": out}

    @app.get("/v1/codes/{code}")
    def api_code(code: str, acct: dict = Depends(api_account)) -> dict[str, Any]:
        if not codes_mod.find(code):
            raise HTTPException(400, "Not a CPT or HCPCS code.")
        with db.engine().connect() as conn:
            res = queries.lookup(conn, code)
        out = []
        for r in res:
            for slot in ("now", "next"):
                v = r[slot]
                if v is None:
                    continue
                out.append(
                    {
                        "list_id": r["list"]["list_id"],
                        "payer": r["list"]["payer"],
                        "product": r["list"]["product"],
                        "version": slot,
                        "effective": v["doc"]["effective"],
                        "listed": bool(v["rows"]),
                        "requirements": [
                            {
                                k: x[k]
                                for k in (
                                    "code",
                                    "code_end",
                                    "requirement",
                                    "vendor",
                                    "category",
                                    "detail",
                                    "page",
                                    "accepted",
                                )
                            }
                            for x in v["rows"]
                        ],
                        "source": v["doc"]["url"],
                    }
                )
        return {"code": code, "results": out}

    @app.get("/v1/changes")
    def api_changes(
        code: str = "", list_id: str = "", since: str = "", acct: dict = Depends(api_account)
    ) -> dict[str, Any]:
        with db.engine().connect() as conn:
            res = queries.changes(
                conn,
                queries.parse_codes(code) or None,
                [list_id] if list_id else None,
                since or None,
                limit=5000,
            )
        keep = (
            "list_id",
            "payer",
            "product",
            "code",
            "change",
            "before",
            "after",
            "category",
            "effective",
            "upcoming",
            "confirmed",
            "url",
            "page",
            "reasons",
        )
        return {"changes": [{k: c[k] for k in keep} for c in res]}


app = create_app()
