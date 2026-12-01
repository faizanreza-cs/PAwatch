"""The database the web app, the API and the digests read: lists, their versions, requirement
rows, changes, and the service's own accounts.

SQLite for a local run and the tests; Postgres in production (``PAWATCH_DATABASE_URL``). Plain
SQLAlchemy Core tables, created on first use. Customer data lives only here, never in git.
"""

from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Engine

metadata = MetaData()

lists = Table(
    "lists", metadata,
    Column("list_id", String(80), primary_key=True),
    Column("payer", String(120), nullable=False),
    Column("product", String(120), nullable=False),
    Column("name", String(120), nullable=False, default=""),  # short: "Medicare Advantage drugs"
    Column("title", Text, nullable=False),
    Column("source", Text, nullable=False),  # the page or file address
)  # fmt: skip

documents = Table(
    "documents", metadata,
    Column("doc_id", String(120), primary_key=True),
    Column("list_id", String(80), ForeignKey("lists.list_id"), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("file", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("label", Text, nullable=False, default=""),
    Column("title", Text, nullable=False, default=""),
    Column("effective", String(10)),
    Column("effective_source", String(12)),
    Column("updated", String(10)),
    Column("pages", Integer),
    Column("rows", Integer),
    Column("distinct_codes", Integer),
    Column("accepted", Integer),
    Column("review", Integer),
    Column("first_seen", String(25)),
    Column("extractor", String(16), nullable=False),
    Column("current", Boolean, nullable=False, default=False),  # the version in effect today
    Column("version", Boolean, nullable=False, default=False),  # its date's chosen file
    Column("tokens", Text, nullable=False, default=""),  # code-shaped tokens in the text
)  # fmt: skip

requirements = Table(
    "requirements", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("doc_id", String(120), ForeignKey("documents.doc_id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("list_id", String(80), nullable=False, index=True),
    Column("code", String(8), index=True),
    Column("code_end", String(8)),
    Column("kind", String(12)),
    Column("category", Text, nullable=False, default=""),
    Column("detail", Text, nullable=False, default=""),
    Column("requirement", String(16), nullable=False),
    Column("vendor", String(40), nullable=False, default=""),
    Column("note", Text, nullable=False, default=""),
    Column("row_effective", String(40)),
    Column("marker", String(8), nullable=False, default=""),
    Column("page", Integer),
    Column("y", Float),
    Column("evidence", Text, nullable=False, default=""),
    Column("confidence", Float, nullable=False),
    Column("accepted", Boolean, nullable=False),
    Column("reasons", Text, nullable=False, default=""),
    Column("starts", String(10)),  # the row's own dates, where the list gives them
    Column("ends", String(10)),
)  # fmt: skip

changes = Table(
    "changes", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("list_id", String(80), nullable=False, index=True),
    Column("code", String(17), nullable=False, index=True),
    Column("change", String(12), nullable=False),
    Column("before", String(40)),
    Column("after", String(40)),
    Column("category", Text, nullable=False, default=""),
    Column("from_doc", String(120), nullable=False),
    Column("to_doc", String(120), nullable=False),
    Column("effective", String(10)),
    Column("confirmed", Boolean, nullable=False),
    Column("page", Integer),
    Column("reasons", Text, nullable=False, default=""),
)  # fmt: skip

accounts = Table(
    "accounts", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String(254), nullable=False, unique=True),
    Column("org", String(200), nullable=False, default=""),
    Column("plan", String(20), nullable=False, default="free"),  # free | practice | agency
    Column("stripe_customer", String(64)),
    Column("digest", Boolean, nullable=False, default=True),
    Column("created", String(25), nullable=False),
)  # fmt: skip

watchlists = Table(
    "watchlists", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("account_id", Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False,
           index=True),
    Column("name", String(120), nullable=False, default="My codes"),
    Column("codes", Text, nullable=False, default=""),  # codes and ranges, one per line
    Column("lists", Text, nullable=False, default=""),  # list_ids, one per line; empty: all
)  # fmt: skip

api_keys = Table(
    "api_keys", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("account_id", Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(80), nullable=False),
    Column("hash", String(64), nullable=False, unique=True),  # the key's sha256; not the key
    Column("prefix", String(12), nullable=False),  # shown so a customer can tell keys apart
    Column("created", String(25), nullable=False),
    Column("revoked", Boolean, nullable=False, default=False),
)  # fmt: skip

used_tokens = Table(
    "used_tokens", metadata,  # sign-in links already used: each works once
    Column("token_hash", String(64), primary_key=True),
    Column("used", String(25), nullable=False),
)  # fmt: skip

alert_log = Table(
    "alert_log", metadata,  # what was sent to whom, so nothing is sent twice
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("account_id", Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
    Column("change_key", String(200), nullable=False),
    Column("sent", String(25), nullable=False),
    UniqueConstraint("account_id", "change_key"),
)  # fmt: skip

checks = Table(
    "checks", metadata,  # each file's first check: one that looks broken is held from customers
    Column("doc_id", String(120), primary_key=True),
    Column("list_id", String(80), nullable=False, index=True),
    Column("checked", String(25), nullable=False),
    Column("held", Boolean, nullable=False),
    Column("reason", Text, nullable=False, default=""),  # why it's held ("baseline": first run)
    Column("released", String(25)),  # when the owner released it, after checking it by eye
    Column("note", Text, nullable=False, default=""),
)  # fmt: skip

runs = Table(
    "runs", metadata,  # each daily run, per list: what the status page shows
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run", String(25), nullable=False, index=True),  # when the run started (UTC)
    Column("list_id", String(80), nullable=False),
    Column("status", String(12), nullable=False),  # ok | new | held | failed
    Column("detail", Text, nullable=False, default=""),
    Column("codes", Integer),  # codes in the version in effect
    Column("changes", Integer),
)  # fmt: skip

stripe_events = Table(
    "stripe_events", metadata,  # webhook events handled, so a replay changes nothing
    Column("event_id", String(80), primary_key=True),
    Column("received", String(25), nullable=False),
)  # fmt: skip


def database_url() -> str:
    return os.environ.get("PAWATCH_DATABASE_URL", "sqlite:///data/pawatch.sqlite")


@lru_cache(maxsize=4)
def engine(url: str | None = None) -> Engine:
    url = url or database_url()
    if url.startswith("postgres://"):  # the scheme some hosts give
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("sqlite:///"):
        path = url[len("sqlite:///") :]
        if path and path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    eng = create_engine(url, pool_pre_ping=True)
    metadata.create_all(eng)
    return eng
