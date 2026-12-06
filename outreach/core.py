"""The parts every service shares: the SQLite store, the step ledger, and the
one function that is allowed to send an email.

The database is the system of record. Every change is committed as it is made,
so a process that is killed loses at most the call it was in the middle of.
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    id           TEXT PRIMARY KEY,          -- the payment id, so the same payment cannot make two campaigns
    client_name  TEXT NOT NULL,
    client_email TEXT NOT NULL,
    topics       TEXT NOT NULL,             -- JSON list
    bio          TEXT NOT NULL,
    status       TEXT NOT NULL,             -- active | wrapped | needs_attention
    pitch        TEXT,
    portal_id    TEXT,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS podcasts (
    campaign_id   TEXT NOT NULL,
    podcast_id    TEXT NOT NULL,
    title         TEXT NOT NULL,
    contact_email TEXT,
    description   TEXT NOT NULL,
    score         REAL,
    shortlisted   INTEGER NOT NULL DEFAULT 0,
    state         TEXT NOT NULL,            -- found | scored | contacted | followed_up | replied | failed
    outcome       TEXT,                     -- interested | declined | question
    PRIMARY KEY (campaign_id, podcast_id)
);
CREATE TABLE IF NOT EXISTS outbox (
    key         TEXT PRIMARY KEY,           -- campaign:podcast:kind, the same every time it is computed
    campaign_id TEXT NOT NULL,
    podcast_id  TEXT,
    kind        TEXT NOT NULL,              -- pitch | follow_up | wrap_up
    to_addr     TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    status      TEXT NOT NULL,              -- sending | sent
    thread_id   TEXT,
    created_at  TEXT NOT NULL,
    sent_at     TEXT
);
CREATE TABLE IF NOT EXISTS replies (
    message_id  TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    podcast_id  TEXT NOT NULL,
    thread_id   TEXT NOT NULL,
    body        TEXT NOT NULL,
    received_at TEXT NOT NULL,
    label       TEXT                        -- interested | declined | question | auto_reply
);
CREATE TABLE IF NOT EXISTS steps (
    key        TEXT PRIMARY KEY,
    status     TEXT NOT NULL,               -- done | failed | failed_permanent
    attempts   INTEGER NOT NULL,
    last_error TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      TEXT NOT NULL,
    service TEXT NOT NULL,
    event   TEXT NOT NULL,
    detail  TEXT NOT NULL
);
"""


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Config:
    shortlist_size: int = 5
    min_score: float = 0.15
    daily_send_cap: int = 20            # pitches and follow-ups in any 24 hours
    seconds_between_sends: float = 30.0
    follow_up_after_days: int = 5
    close_after_days: int = 7           # how long a follow-up waits for an answer before the podcast is closed
    max_attempts: int = 4               # then the step is marked as a permanent failure and left alone


class Store:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(str(path), isolation_level=None)  # autocommit: each statement is durable
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def q(self, sql: str, *args) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self.db.execute(sql, args).fetchone()

    def x(self, sql: str, *args) -> int:
        """Run a change and return how many rows it touched."""
        return self.db.execute(sql, args).rowcount

    def close(self) -> None:
        self.db.close()


@dataclass
class Context:
    store: Store
    mail: object
    portal: object
    directory: object
    writer: object
    payments: object
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    sleep: Callable[[float], None] = time.sleep
    config: Config = field(default_factory=Config)

    def audit(self, service: str, event: str, **detail) -> None:
        self.store.x(
            "INSERT INTO audit (at, service, event, detail) VALUES (?, ?, ?, ?)",
            iso(self.now()), service, event, json.dumps(detail, sort_keys=True),
        )

    def days_ago(self, days: float) -> str:
        return iso(self.now() - timedelta(days=days))


# --- the step ledger --------------------------------------------------------
DONE, SKIPPED, FAILED, PERMANENT = "done", "skipped", "failed", "permanent"


def once(ctx: Context, service: str, key: str, fn: Callable[[], None]) -> str:
    """Run `fn` unless the ledger says this step is finished or has been given up on.

    A step that raises is counted. After `max_attempts` failures it is marked as a
    permanent failure and never tried again, so one bad record cannot loop forever.

    The ledger is a shortcut and a retry counter. It is not what makes a step safe to
    repeat: a process can die after `fn` did its work and before the ledger was written.
    Every `fn` therefore has to be safe to run twice on its own.
    """
    row = ctx.store.one("SELECT status, attempts FROM steps WHERE key = ?", key)
    if row and row["status"] == "done":
        return SKIPPED
    if row and row["status"] == "failed_permanent":
        return PERMANENT
    attempts = (row["attempts"] if row else 0) + 1
    try:
        fn()
    except Exception as exc:
        status = "failed_permanent" if attempts >= ctx.config.max_attempts else "failed"
        _write_step(ctx, key, status, attempts, f"{type(exc).__name__}: {exc}")
        ctx.audit(service, "step_" + status, key=key, attempts=attempts, error=f"{type(exc).__name__}: {exc}")
        return PERMANENT if status == "failed_permanent" else FAILED
    _write_step(ctx, key, "done", attempts, None)
    return DONE


def _write_step(ctx: Context, key: str, status: str, attempts: int, error: str | None) -> None:
    ctx.store.x(
        "INSERT INTO steps (key, status, attempts, last_error, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET status = excluded.status, attempts = excluded.attempts, "
        "last_error = excluded.last_error, updated_at = excluded.updated_at",
        key, status, attempts, error, iso(ctx.now()),
    )


def step_done(ctx: Context, key: str) -> bool:
    row = ctx.store.one("SELECT status FROM steps WHERE key = ?", key)
    return bool(row and row["status"] == "done")


# --- the only way an email leaves -------------------------------------------
def send_once(
    ctx: Context,
    service: str,
    key: str,
    campaign_id: str,
    podcast_id: str | None,
    kind: str,
    to_addr: str,
    subject: str,
    body: str,
    thread_id: str | None = None,
) -> None:
    """Send one email at most once, even if the process dies part-way.

    1. Write the intent to the outbox with status 'sending' before calling the mail provider.
    2. Call the provider, passing the key so the message can be found again.
    3. Mark the row 'sent'.

    If the process dies between 2 and 3, the row is left at 'sending'. The next run does not
    send again blindly: it asks the provider whether a message with this key exists. If it
    does, the row is marked 'sent'. If not, the email really was never sent, and it is sent now.
    """
    row = ctx.store.one("SELECT status FROM outbox WHERE key = ?", key)
    if row and row["status"] == "sent":
        return
    if row is None:
        ctx.store.x(
            "INSERT INTO outbox (key, campaign_id, podcast_id, kind, to_addr, subject, body, status, thread_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'sending', ?, ?)",
            key, campaign_id, podcast_id, kind, to_addr, subject, body, thread_id, iso(ctx.now()),
        )
    else:
        found = ctx.mail.find_sent(key)
        if found is not None:
            _mark_sent(ctx, key, found)
            ctx.audit(service, "send_reconciled", key=key)
            return
    sent_thread = ctx.mail.send(key=key, to=to_addr, subject=subject, body=body, thread_id=thread_id)
    _mark_sent(ctx, key, sent_thread)
    ctx.audit(service, "sent", key=key, kind=kind)


def _mark_sent(ctx: Context, key: str, thread_id: str) -> None:
    ctx.store.x(
        "UPDATE outbox SET status = 'sent', thread_id = ?, sent_at = ? WHERE key = ? AND status = 'sending'",
        thread_id, iso(ctx.now()), key,
    )


def sends_left_today(ctx: Context) -> int:
    """The daily cap is counted from the outbox, so it survives a restart.
    A row still at 'sending' counts: its email may have gone out."""
    used = ctx.store.one(
        "SELECT COUNT(*) AS n FROM outbox WHERE kind IN ('pitch', 'follow_up') AND COALESCE(sent_at, created_at) > ?",
        ctx.days_ago(1),
    )["n"]
    return max(0, ctx.config.daily_send_cap - used)
