"""9. Follow-up: one reminder on the same thread when a podcast has not answered."""
from ..core import DONE, PERMANENT, SKIPPED, Context, once, send_once, sends_left_today

NAME = "follow_up"


def run(ctx: Context) -> dict:
    sent, capped = 0, False
    rows = ctx.store.q(
        "SELECT p.*, c.client_name, o.thread_id, o.subject FROM podcasts p "
        "JOIN campaigns c ON c.id = p.campaign_id "
        "JOIN outbox o ON o.key = p.campaign_id || ':' || p.podcast_id || ':pitch' "
        "WHERE c.status = 'active' AND p.state = 'contacted' AND o.status = 'sent' AND o.sent_at <= ? "
        # Never chase someone who has answered, even if the answer has not been labelled yet.
        "AND NOT EXISTS (SELECT 1 FROM replies r WHERE r.campaign_id = p.campaign_id AND r.podcast_id = p.podcast_id "
        "                AND (r.label IS NULL OR r.label != 'auto_reply')) "
        "ORDER BY p.campaign_id, p.podcast_id",
        ctx.days_ago(ctx.config.follow_up_after_days),
    )
    for r in rows:
        key = f"{r['campaign_id']}:{r['podcast_id']}:follow_up"
        started = ctx.store.one("SELECT 1 FROM outbox WHERE key = ?", key) is not None
        if not started and sends_left_today(ctx) <= 0:
            if not capped:
                ctx.audit(NAME, "daily_cap_reached")
                capped = True
            continue

        def work(r=r, key=key):
            subject, body = ctx.writer.follow_up(r["client_name"], r["title"], r["subject"])
            send_once(
                ctx, NAME, key, r["campaign_id"], r["podcast_id"], "follow_up",
                r["contact_email"], subject, body, thread_id=r["thread_id"],
            )

        result = once(ctx, NAME, f"send:{key}", work)
        if result in (DONE, SKIPPED):
            ctx.store.x(
                "UPDATE podcasts SET state = 'followed_up' WHERE campaign_id = ? AND podcast_id = ? AND state = 'contacted'",
                r["campaign_id"], r["podcast_id"],
            )
        elif result == PERMANENT:
            ctx.store.x(
                "UPDATE podcasts SET state = 'failed' WHERE campaign_id = ? AND podcast_id = ? AND state = 'contacted'",
                r["campaign_id"], r["podcast_id"],
            )
        if result == DONE:
            sent += 1
            ctx.sleep(ctx.config.seconds_between_sends)
    return {"sent": sent, "capped": capped}
