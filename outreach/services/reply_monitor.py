"""7. Reply monitor: copy replies on our threads from the mailbox into the database."""
from ..core import Context

NAME = "reply_monitor"


def run(ctx: Context) -> dict:
    stored = 0
    for message in ctx.mail.fetch_replies():
        ours = ctx.store.one(
            "SELECT campaign_id, podcast_id FROM outbox WHERE thread_id = ? AND kind IN ('pitch', 'follow_up') LIMIT 1",
            message["thread_id"],
        )
        if ours is None:
            continue  # not a thread this system started
        # The message id is the primary key, so reading the same mailbox twice stores nothing twice.
        stored += ctx.store.x(
            "INSERT OR IGNORE INTO replies (message_id, campaign_id, podcast_id, thread_id, body, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            message["message_id"], ours["campaign_id"], ours["podcast_id"], message["thread_id"],
            message["body"], message["received_at"],
        )
    return {"stored": stored}
