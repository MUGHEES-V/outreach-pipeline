import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from outreach.__main__ import build
from outreach.core import Config
from outreach.fakes import Crash, CrashPlan, FileMail, FilePortal
from outreach.runner import run_all

DEMO = Path(__file__).resolve().parent.parent / "demo"
T0 = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


def day(n: float) -> datetime:
    return T0 + timedelta(days=n)


@pytest.fixture
def folder(tmp_path):
    for name in ("payments.json", "directory.json"):
        shutil.copy(DEMO / name, tmp_path / name)
    return tmp_path


def run(folder, when=0, plan=None, config=None, mail=None, restart=True):
    """One scheduled run. If the plan kills it, start again the way a supervisor would:
    a new process, the same folder. Returns the report of the run that finished."""
    plan = plan or CrashPlan()
    while True:
        ctx = build(folder, day(when), plan, config)
        if mail is not None:
            ctx.mail = mail
        try:
            return run_all(ctx)
        except Crash:
            if not restart:
                raise
            plan.at = None  # the restarted process is not killed again
        finally:
            ctx.store.close()


def reply(folder, podcast, text, when):
    mail = FileMail(folder)
    thread = next(m["thread_id"] for m in mail.sent() if m["key"].split(":")[1] == podcast)
    mail.add_reply(thread, text, (T0 + timedelta(days=when)).strftime("%Y-%m-%dT%H:%M:%SZ"))


def whole_campaign(folder, plan=None):
    """A campaign from payment to wrap-up: five pitches, one yes, one out-of-office,
    one no, follow-ups, then the summary."""
    plan = plan or CrashPlan()
    run(folder, 0, plan)
    reply(folder, "pod-balcony", "We would love to have her on. Can you book a time?", 1)
    reply(folder, "pod-city", "Automatic reply: out of office until Monday.", 1)
    run(folder, 2, plan)
    run(folder, 6, plan)
    reply(folder, "pod-green", "Thanks, but this is not a fit for us.", 7)
    run(folder, 8, plan)
    run(folder, 14, plan)
    return plan


def fingerprint(folder) -> dict:
    """Everything an outsider could observe, and the final state of the database."""
    ctx = build(folder)
    try:
        return {
            "sent": sorted((m["key"], m["to"], m["subject"], m["body"], m["thread_id"]) for m in ctx.mail.sent()),
            "pages": sorted((p["key"], p["content"], p["summary"]) for p in FilePortal(folder).pages()),
            "campaigns": [tuple(r) for r in ctx.store.q("SELECT id, status, portal_id IS NOT NULL FROM campaigns ORDER BY id")],
            "podcasts": [tuple(r) for r in ctx.store.q("SELECT podcast_id, shortlisted, state, outcome FROM podcasts ORDER BY podcast_id")],
            "replies": [tuple(r) for r in ctx.store.q("SELECT message_id, label FROM replies ORDER BY message_id")],
            "outbox": [tuple(r) for r in ctx.store.q("SELECT key, status FROM outbox ORDER BY key")],
        }
    finally:
        ctx.store.close()
