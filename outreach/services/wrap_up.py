"""10. Wrap-up: when every shortlisted podcast has an outcome, tell the client and close the campaign."""
from ..core import DONE, PERMANENT, SKIPPED, Context, once, send_once, step_done

NAME = "wrap_up"


def run(ctx: Context) -> dict:
    wrapped = 0
    for c in ctx.store.q("SELECT * FROM campaigns WHERE status = 'active'"):
        if not step_done(ctx, f"score:{c['id']}"):
            continue
        still_open = ctx.store.one(
            "SELECT COUNT(*) AS n FROM podcasts p "
            "LEFT JOIN outbox f ON f.key = p.campaign_id || ':' || p.podcast_id || ':follow_up' "
            "WHERE p.campaign_id = ? AND p.shortlisted = 1 AND ("
            "  p.state IN ('scored', 'contacted') "
            "  OR (p.state = 'followed_up' AND (f.sent_at IS NULL OR f.sent_at > ?)))",
            c["id"], ctx.days_ago(ctx.config.close_after_days),
        )["n"]
        if still_open:
            continue

        counts = {"interested": 0, "declined": 0, "question": 0, "no_reply": 0, "failed": 0}
        for p in ctx.store.q(
            "SELECT state, outcome FROM podcasts WHERE campaign_id = ? AND shortlisted = 1", c["id"]
        ):
            if p["state"] == "replied":
                counts[p["outcome"]] += 1
            elif p["state"] == "failed":
                counts["failed"] += 1
            else:
                counts["no_reply"] += 1
        subject, body = ctx.writer.summary(c["client_name"], counts)

        def update_portal(c=c, body=body):
            if not c["portal_id"]:
                raise RuntimeError("the campaign has no portal page")
            ctx.portal.update_page(c["portal_id"], body)  # setting the same summary twice is harmless

        def tell_client(c=c, subject=subject, body=body):
            send_once(ctx, NAME, f"{c['id']}:client:wrap_up", c["id"], None, "wrap_up", c["client_email"], subject, body)

        results = (
            once(ctx, NAME, f"wrapup-portal:{c['id']}", update_portal),
            once(ctx, NAME, f"send:{c['id']}:client:wrap_up", tell_client),
        )
        if all(r in (DONE, SKIPPED) for r in results):
            if ctx.store.x("UPDATE campaigns SET status = 'wrapped' WHERE id = ? AND status = 'active'", c["id"]):
                wrapped += 1
                ctx.audit(NAME, "campaign_wrapped", campaign=c["id"], **counts)
        elif PERMANENT in results:
            ctx.store.x("UPDATE campaigns SET status = 'needs_attention' WHERE id = ? AND status = 'active'", c["id"])
            ctx.audit(NAME, "campaign_needs_attention", campaign=c["id"])
    return {"wrapped": wrapped}
