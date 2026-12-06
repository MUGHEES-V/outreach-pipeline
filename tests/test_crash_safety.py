"""The claim under test: a run that is killed and restarted sends nothing twice
and ends in the same state as a run that was never killed."""
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from outreach.fakes import Crash, CrashPlan, FileMail, FilePortal

from .conftest import T0, fingerprint, run, whole_campaign

REPO = Path(__file__).resolve().parent.parent


def test_whole_campaign_without_a_crash(folder):
    whole_campaign(folder)
    state = fingerprint(folder)
    kinds = Counter(key.rsplit(":", 1)[1] for key, *_ in state["sent"])
    assert kinds == {"pitch": 5, "follow_up": 4, "wrap_up": 1}
    assert state["campaigns"] == [("pay-1001", "wrapped", 1)]
    outcomes = {p[0]: (p[2], p[3]) for p in state["podcasts"] if p[1]}
    assert outcomes["pod-balcony"] == ("replied", "interested")
    assert outcomes["pod-green"] == ("replied", "declined")
    assert outcomes["pod-city"][0] == "followed_up", "an out-of-office reply does not count as an answer"
    assert "Interested: 1" in state["pages"][0][2] and "Declined: 1" in state["pages"][0][2]


def test_running_the_same_day_again_changes_nothing(folder):
    run(folder, 0)
    before = fingerprint(folder)
    report = run(folder, 0)
    assert fingerprint(folder) == before
    assert report["outreach_sender"]["sent"] == 0 and report["intake"]["created"] == 0


def test_killed_at_every_outside_call_and_restarted(folder, tmp_path_factory):
    """Kill the process at each call that touches the outside world, once just before the
    call takes effect and once just after, restart, and finish the campaign. Every one of
    those histories must end exactly like the history with no kill at all."""
    baseline_plan = whole_campaign(folder)
    baseline = fingerprint(folder)
    total_calls = baseline_plan.count
    assert total_calls == 12  # 1 page created, 5 pitches, 4 follow-ups, 1 page updated, 1 summary email

    for when in ("before", "after"):
        for at in range(1, total_calls + 1):
            fresh = tmp_path_factory.mktemp(f"kill-{when}-{at}")
            for name in ("payments.json", "directory.json"):
                (fresh / name).write_bytes((folder / name).read_bytes())
            plan = CrashPlan(at=at, when=when)
            whole_campaign(fresh, plan)
            assert plan.at is None, f"the kill at call {at} ({when}) never happened"
            state = fingerprint(fresh)
            per_key = Counter(key for key, *_ in state["sent"])
            assert all(n == 1 for n in per_key.values()), f"duplicate email after a kill {when} call {at}: {per_key}"
            assert len({key for key, *_ in state["pages"]}) == len(state["pages"]), f"duplicate page, kill {when} call {at}"
            assert state == baseline, f"different end state after a kill {when} call {at}"


def test_a_kill_really_does_interrupt_the_run(folder):
    with pytest.raises(Crash):
        run(folder, 0, CrashPlan(at=3, when="after"), restart=False)
    mail = FileMail(folder)
    assert len(mail.sent()) == 2, "two pitches left before the kill"
    from outreach.__main__ import build

    ctx = build(folder)
    rows = {r["key"]: r["status"] for r in ctx.store.q("SELECT key, status FROM outbox")}
    ctx.store.close()
    assert sorted(rows.values()) == ["sending", "sent"], "the second email went out but was never recorded as sent"


def test_real_process_kill_with_os_exit(folder):
    """The same thing with a real process that dies without any clean-up."""
    now = T0.strftime("%Y-%m-%dT%H:%M:%SZ")
    cmd = [sys.executable, "-m", "outreach", "run", str(folder), "--now", now]
    killed = subprocess.run(
        cmd, cwd=REPO, capture_output=True, text=True,
        env={**os.environ, "OUTREACH_CRASH_AT": "4", "OUTREACH_CRASH_WHEN": "after"},
    )
    assert killed.returncode == 137
    assert len(FileMail(folder).sent()) == 3
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("OUTREACH_")}
    restarted = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, env=clean_env)
    assert restarted.returncode == 0, restarted.stderr
    keys = [m["key"] for m in FileMail(folder).sent()]
    assert len(keys) == 5 and len(set(keys)) == 5
    assert len(FilePortal(folder).pages()) == 1
