"""6. Outreach sender: the first email to each shortlisted podcast, under a daily cap."""
from ..core import DONE, PERMANENT, SKIPPED, Context, once, send_once, sends_left_today, step_done

NAME = "outreach_sender"


def run(ctx: Context) -> dict:
    sent, capped = 0, False
    rows = ctx.store.q(
        "SELECT p.*, c.client_name, c.pitch FROM podcasts p JOIN campaigns c ON c.id = p.campaign_id "
        "WHERE c.status = 'active' AND p.shortlisted = 1 AND p.state = 'scored' "
        "ORDER BY p.campaign_id, p.score DESC, p.podcast_id"
    )
    for r in rows:
        if not step_done(ctx, f"score:{r['campaign_id']}"):
            continue
        key = f"{r['campaign_id']}:{r['podcast_id']}:pitch"
        started = ctx.store.one("SELECT 1 FROM outbox WHERE key = ?", key) is not None
        # An email already in the outbox holds its place under the cap and must be finished.
        if not started and sends_left_today(ctx) <= 0:
            if not capped:
                ctx.audit(NAME, "daily_cap_reached")
                capped = True
            continue

        def work(r=r, key=key):
            subject, body = ctx.writer.personalise(r["pitch"], r["client_name"], r["title"])
            send_once(ctx, NAME, key, r["campaign_id"], r["podcast_id"], "pitch", r["contact_email"], subject, body)

        result = once(ctx, NAME, f"send:{key}", work)
        if result in (DONE, SKIPPED):
            ctx.store.x(
                "UPDATE podcasts SET state = 'contacted' WHERE campaign_id = ? AND podcast_id = ? AND state = 'scored'",
                r["campaign_id"], r["podcast_id"],
            )
        elif result == PERMANENT:
            ctx.store.x(
                "UPDATE podcasts SET state = 'failed' WHERE campaign_id = ? AND podcast_id = ? AND state = 'scored'",
                r["campaign_id"], r["podcast_id"],
            )
        if result == DONE:
            sent += 1
            ctx.sleep(ctx.config.seconds_between_sends)
    return {"sent": sent, "capped": capped}
