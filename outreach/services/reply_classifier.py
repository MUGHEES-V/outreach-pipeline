"""8. Reply classifier: label each reply and record what it means for the podcast."""
from ..core import DONE, Context, once

NAME = "reply_classifier"
LABELS = {"interested", "declined", "question", "auto_reply"}


def run(ctx: Context) -> dict:
    labelled = 0
    for r in ctx.store.q("SELECT * FROM replies WHERE label IS NULL ORDER BY received_at, message_id"):
        def work(r=r):
            label = ctx.writer.classify(r["body"])
            if label not in LABELS:
                raise ValueError(f"unknown label {label!r}")
            # The podcast first, the label last: the label is what marks this reply as handled,
            # so it must not be written before the work it stands for.
            if label != "auto_reply":
                ctx.store.x(
                    "UPDATE podcasts SET state = 'replied', outcome = ? "
                    "WHERE campaign_id = ? AND podcast_id = ? AND state IN ('contacted', 'followed_up')",
                    label, r["campaign_id"], r["podcast_id"],
                )
            ctx.store.x("UPDATE replies SET label = ? WHERE message_id = ?", label, r["message_id"])

        if once(ctx, NAME, f"classify:{r['message_id']}", work) == DONE:
            labelled += 1
    return {"labelled": labelled}
