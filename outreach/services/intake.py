"""1. Intake: a new payment becomes a campaign."""
import json

from ..core import Context, iso

NAME = "intake"


def run(ctx: Context) -> dict:
    created = 0
    for payment in ctx.payments.new_payments():
        # The payment id is the campaign id, so seeing the same payment again changes nothing.
        made = ctx.store.x(
            "INSERT OR IGNORE INTO campaigns (id, client_name, client_email, topics, bio, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', ?)",
            payment["id"], payment["client_name"], payment["client_email"],
            json.dumps(payment["topics"]), payment["bio"], iso(ctx.now()),
        )
        if made:
            created += 1
            ctx.audit(NAME, "campaign_created", campaign=payment["id"])
    return {"created": created}
