"""3. Portal: one page per client where they can follow the campaign."""
from ..core import DONE, Context, once

NAME = "portal"


def run(ctx: Context) -> dict:
    created = 0
    for c in ctx.store.q(
        "SELECT * FROM campaigns WHERE status = 'active' AND pitch IS NOT NULL AND portal_id IS NULL"
    ):
        def work(c=c):
            # Look before creating: a page made just before a crash is found, not made a second time.
            page = ctx.portal.find_page(c["id"])
            if page is None:
                page = ctx.portal.create_page(key=c["id"], title=f"Outreach for {c['client_name']}", content=c["pitch"])
            ctx.store.x("UPDATE campaigns SET portal_id = ? WHERE id = ?", page, c["id"])

        if once(ctx, NAME, f"portal:{c['id']}", work) == DONE:
            created += 1
    return {"created": created}
