"""4. Podcast finder: search the directory once per campaign topic."""
import json

from ..core import Context, once, step_done

NAME = "podcast_finder"


def run(ctx: Context) -> dict:
    found = 0
    for c in ctx.store.q("SELECT * FROM campaigns WHERE status = 'active'"):
        key = f"find:{c['id']}"
        if step_done(ctx, key):
            continue

        def work(c=c):
            nonlocal found
            for topic in json.loads(c["topics"]):
                for p in ctx.directory.search(topic):
                    found += ctx.store.x(
                        "INSERT OR IGNORE INTO podcasts (campaign_id, podcast_id, title, contact_email, description, state) "
                        "VALUES (?, ?, ?, ?, ?, 'found')",
                        c["id"], p["id"], p["title"], p.get("contact_email"), p["description"],
                    )

        once(ctx, NAME, key, work)
    return {"found": found}
