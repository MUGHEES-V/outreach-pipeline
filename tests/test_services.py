import json

from outreach.__main__ import build
from outreach.core import Config
from outreach.fakes import FileMail
from outreach.services.podcast_scorer import score

from .conftest import fingerprint, reply, run


def podcasts(folder) -> dict:
    ctx = build(folder)
    try:
        return {r["podcast_id"]: dict(r) for r in ctx.store.q("SELECT * FROM podcasts")}
    finally:
        ctx.store.close()


def sent_kinds(folder) -> list[str]:
    return sorted(m["key"].split(":", 1)[1] for m in FileMail(folder).sent())


def test_score_is_the_share_of_topic_words_present():
    assert score(["composting", "urban gardening"], "Show", "about composting and urban gardening") == 1.0
    assert score(["composting", "urban gardening"], "Show", "about urban life") == 0.25
    assert score([], "Show", "anything") == 0.0


def test_shortlist_is_the_top_five_with_an_address(folder):
    run(folder, 0)
    rows = podcasts(folder)
    shortlisted = {k for k, r in rows.items() if r["shortlisted"]}
    assert shortlisted == {"pod-soil", "pod-balcony", "pod-waste", "pod-city", "pod-green"}
    assert rows["pod-noemail"]["shortlisted"] == 0, "no contact address, so it cannot be shortlisted"
    assert "pod-crypto" not in rows, "an unrelated podcast is never found"
    assert all(r["state"] == "contacted" for k, r in rows.items() if k in shortlisted)


def test_daily_cap_spreads_the_sends_over_days(folder):
    config = Config(daily_send_cap=2)
    first = run(folder, 0, config=config)
    assert first["outreach_sender"] == {"sent": 2, "capped": True}
    assert run(folder, 0.5, config=config)["outreach_sender"]["sent"] == 0, "still inside the same 24 hours"
    assert run(folder, 1.01, config=config)["outreach_sender"]["sent"] == 2
    assert run(folder, 2.02, config=config)["outreach_sender"] == {"sent": 1, "capped": False}
    assert len(FileMail(folder).sent()) == 5


def test_follow_up_waits_five_days_and_is_sent_once(folder):
    run(folder, 0)
    assert run(folder, 4.9)["follow_up"]["sent"] == 0
    assert run(folder, 5)["follow_up"]["sent"] == 5
    assert run(folder, 6)["follow_up"]["sent"] == 0
    assert run(folder, 11)["follow_up"]["sent"] == 0
    mail = FileMail(folder).sent()
    pitch = next(m for m in mail if m["key"] == "pay-1001:pod-soil:pitch")
    again = next(m for m in mail if m["key"] == "pay-1001:pod-soil:follow_up")
    assert again["thread_id"] == pitch["thread_id"] and again["subject"].startswith("Re: ")


def test_a_real_reply_stops_the_follow_up_but_an_out_of_office_does_not(folder):
    run(folder, 0)
    reply(folder, "pod-soil", "Sounds great, I am interested.", 1)
    reply(folder, "pod-waste", "Automatic reply: I am out of office.", 1)
    reply(folder, "pod-city", "What would she talk about exactly?", 1)
    run(folder, 6)
    kinds = sent_kinds(folder)
    assert "pod-soil:follow_up" not in kinds and "pod-city:follow_up" not in kinds
    assert "pod-waste:follow_up" in kinds
    rows = podcasts(folder)
    assert (rows["pod-soil"]["state"], rows["pod-soil"]["outcome"]) == ("replied", "interested")
    assert (rows["pod-city"]["state"], rows["pod-city"]["outcome"]) == ("replied", "question")


def test_reply_on_an_unknown_thread_is_ignored(folder):
    run(folder, 0)
    FileMail(folder).add_reply("t-someone-else", "Hello?", "2027-01-05T09:00:00Z")
    assert run(folder, 1)["reply_monitor"]["stored"] == 0


def test_same_mailbox_read_twice_stores_each_reply_once(folder):
    run(folder, 0)
    reply(folder, "pod-soil", "Interested!", 1)
    assert run(folder, 1)["reply_monitor"]["stored"] == 1
    assert run(folder, 1)["reply_monitor"]["stored"] == 0


class BouncingMail(FileMail):
    """Refuses one address every time."""

    attempts = 0

    def send(self, key, to, subject, body, thread_id=None):
        if "soilhour" in to:
            BouncingMail.attempts += 1
            raise ConnectionError("550 mailbox unavailable")
        return super().send(key, to, subject, body, thread_id)


def test_four_failed_attempts_then_a_permanent_failure_and_the_rest_carry_on(folder):
    BouncingMail.attempts = 0
    for attempt in range(6):
        run(folder, attempt * 0.01, mail=BouncingMail(folder))
    assert BouncingMail.attempts == 4, "the fifth and sixth runs must not try again"
    rows = podcasts(folder)
    assert rows["pod-soil"]["state"] == "failed"
    assert sum(r["state"] == "contacted" for r in rows.values()) == 4
    ctx = build(folder)
    step = ctx.store.one("SELECT * FROM steps WHERE key = 'send:pay-1001:pod-soil:pitch'")
    events = [r["event"] for r in ctx.store.q("SELECT event FROM audit WHERE service = 'outreach_sender'")]
    ctx.store.close()
    assert (step["status"], step["attempts"]) == ("failed_permanent", 4) and "550" in step["last_error"]
    assert events.count("step_failed") == 3 and events.count("step_failed_permanent") == 1


def test_wrap_up_waits_for_the_follow_up_window(folder):
    run(folder, 0)
    run(folder, 5)                       # follow-ups go out on day 5
    assert run(folder, 11.9)["wrap_up"]["wrapped"] == 0
    assert run(folder, 12)["wrap_up"]["wrapped"] == 1
    state = fingerprint(folder)
    assert state["campaigns"] == [("pay-1001", "wrapped", 1)]
    summary = next(body for key, _, _, body, _ in state["sent"] if key == "pay-1001:client:wrap_up")
    assert "No reply after one follow-up: 5" in summary
    assert run(folder, 13)["wrap_up"]["wrapped"] == 0, "a wrapped campaign is not wrapped again"


def test_one_failing_service_does_not_stop_the_others(folder):
    (folder / "directory.json").write_text("this is not json", encoding="utf-8")
    report = run(folder, 0)
    assert "error" in report["podcast_finder"] or report["podcast_finder"] == {"found": 0}
    assert report["intake"] == {"created": 1} and report["portal"] == {"created": 1}
    ctx = build(folder)
    step = ctx.store.one("SELECT status, attempts FROM steps WHERE key = 'find:pay-1001'")
    ctx.store.close()
    assert (step["status"], step["attempts"]) == ("failed", 1)


def test_same_payment_seen_twice_makes_one_campaign(folder):
    payments = json.loads((folder / "payments.json").read_text(encoding="utf-8"))
    (folder / "payments.json").write_text(json.dumps(payments + payments), encoding="utf-8")
    assert run(folder, 0)["intake"] == {"created": 1}
    assert len(fingerprint(folder)["campaigns"]) == 1
