"""Command line.

    python -m outreach init   STATE_DIR            copy the demo inputs into a new folder
    python -m outreach run    STATE_DIR [--now T]  run the ten services once
    python -m outreach reply  STATE_DIR PODCAST "text" [--now T]
    python -m outreach status STATE_DIR
    python -m outreach demo                        a whole campaign, with the process killed mid-send

Everything "outside" (mail, portal, directory, payments) is a file in STATE_DIR. No email is sent.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .core import Config, Context, Store, iso
from .fakes import CrashPlan, FileMail, FilePortal, JsonDirectory, JsonPayments, TemplateWriter
from .runner import run_all

DEMO_INPUTS = Path(__file__).resolve().parent.parent / "demo"


def build(folder: Path, now: datetime | None = None, plan: CrashPlan | None = None, config: Config | None = None) -> Context:
    plan = plan or CrashPlan()
    return Context(
        store=Store(folder / "outreach.db"),
        mail=FileMail(folder, plan),
        portal=FilePortal(folder, plan),
        directory=JsonDirectory(folder / "directory.json"),
        writer=TemplateWriter(),
        payments=JsonPayments(folder / "payments.json"),
        now=(lambda: now) if now else (lambda: datetime.now(timezone.utc)),
        sleep=lambda seconds: None,  # the stand-in mailbox needs no pause between sends
        config=config or Config(),
    )


def parse_time(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def status(folder: Path) -> dict:
    ctx = build(folder)
    sent = ctx.mail.sent()
    per_key = Counter(m["key"] for m in sent)
    out = {
        "campaigns": [dict(r) for r in ctx.store.q("SELECT id, client_name, status, portal_id FROM campaigns")],
        "podcasts": [
            dict(r)
            for r in ctx.store.q(
                "SELECT podcast_id, score, shortlisted, state, outcome FROM podcasts ORDER BY shortlisted DESC, score DESC, podcast_id"
            )
        ],
        "emails_sent": len(sent),
        "emails_by_kind": dict(Counter(m["key"].rsplit(":", 1)[1] for m in sent)),
        "keys_sent_more_than_once": sorted(k for k, n in per_key.items() if n > 1),
        "portal_pages": len(ctx.portal.pages()),
        "permanent_failures": [r["key"] for r in ctx.store.q("SELECT key FROM steps WHERE status = 'failed_permanent'")],
    }
    ctx.store.close()
    return out


def demo() -> None:
    folder = Path(tempfile.mkdtemp(prefix="outreach-demo-"))
    for name in ("payments.json", "directory.json"):
        shutil.copy(DEMO_INPUTS / name, folder / name)
    day0 = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)

    def run(day: int, crash_at: int | None = None) -> int:
        env = dict(os.environ)
        env.pop("OUTREACH_CRASH_AT", None)
        if crash_at:
            env.update(OUTREACH_CRASH_AT=str(crash_at), OUTREACH_CRASH_WHEN="after")
        cmd = [sys.executable, "-m", "outreach", "run", str(folder), "--now", iso(day0 + timedelta(days=day))]
        return subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=DEMO_INPUTS.parent).returncode

    def show(title: str) -> None:
        s = status(folder)
        print(f"\n== {title}")
        print(f"   emails sent: {s['emails_sent']} {s['emails_by_kind']}   sent more than once: {s['keys_sent_more_than_once'] or 'none'}")
        print("   " + ", ".join(f"{p['podcast_id']}={p['state']}" + (f"({p['outcome']})" if p["outcome"] else "") for p in s["podcasts"] if p["shortlisted"]))
        print(f"   campaign: {s['campaigns'][0]['status']}   portal pages: {s['portal_pages']}")

    code = run(0, crash_at=4)  # outside call 1 creates the portal page; call 4 is the third email
    print(f"day 0: run killed just after the third email left the building (exit code {code})")
    show("after the kill")
    run(0)
    show("day 0, after restarting the same run")

    mail = FileMail(folder)
    threads = {m["key"].split(":")[1]: m["thread_id"] for m in mail.sent()}
    first, second, third = sorted(threads)[:3]
    mail.add_reply(threads[first], "This sounds great, we would love to have her on. Can you book a time?", iso(day0 + timedelta(days=1)))
    mail.add_reply(threads[second], "Automatic reply: I am out of office until Monday.", iso(day0 + timedelta(days=1)))
    run(2)
    show("day 2, one real reply and one out-of-office reply")
    run(6)
    show("day 6, follow-ups to everyone who has not answered")
    mail.add_reply(threads[third], "Thanks, but this is not a fit for our show.", iso(day0 + timedelta(days=7)))
    run(8)
    show("day 8, one podcast declined")
    run(14)
    show("day 14, the follow-up window has closed")
    print(f"\nstate folder: {folder}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="outreach")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "run", "status"):
        p = sub.add_parser(name)
        p.add_argument("folder", type=Path)
        if name == "run":
            p.add_argument("--now", help="pretend it is this time, e.g. 2027-01-04T09:00:00Z")
    p = sub.add_parser("reply")
    p.add_argument("folder", type=Path)
    p.add_argument("podcast")
    p.add_argument("text")
    p.add_argument("--now")
    sub.add_parser("demo")
    args = parser.parse_args(argv)

    if args.command == "demo":
        demo()
    elif args.command == "init":
        args.folder.mkdir(parents=True, exist_ok=True)
        for name in ("payments.json", "directory.json"):
            if not (args.folder / name).exists():
                shutil.copy(DEMO_INPUTS / name, args.folder / name)
        print(f"demo inputs are in {args.folder}")
    elif args.command == "run":
        ctx = build(args.folder, parse_time(args.now), CrashPlan.from_env())
        print(json.dumps(run_all(ctx), indent=2))
    elif args.command == "status":
        print(json.dumps(status(args.folder), indent=2))
    elif args.command == "reply":
        mail = FileMail(args.folder)
        thread = next((m["thread_id"] for m in mail.sent() if m["key"].split(":")[1] == args.podcast), None)
        if thread is None:
            sys.exit(f"nothing has been sent to {args.podcast}")
        mail.add_reply(thread, args.text, iso(parse_time(args.now) or datetime.now(timezone.utc)))
        print("reply added")


if __name__ == "__main__":
    main()
