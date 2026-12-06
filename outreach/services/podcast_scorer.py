"""5. Podcast scorer: score every podcast against the client's topics and shortlist the best."""
import json
import re

from ..core import Context, once, step_done

NAME = "podcast_scorer"


def score(topics: list[str], title: str, description: str) -> float:
    """The share of each topic's words that appear in the podcast's title or description,
    averaged over the topics. 1.0 means every word of every topic appears."""
    words = set(re.findall(r"[a-z]+", f"{title} {description}".lower()))
    topic_words = [set(re.findall(r"[a-z]+", t.lower())) for t in topics]
    topic_words = [t for t in topic_words if t]
    if not topic_words:
        return 0.0
    return round(sum(len(t & words) / len(t) for t in topic_words) / len(topic_words), 3)


def run(ctx: Context) -> dict:
    shortlisted = 0
    for c in ctx.store.q("SELECT * FROM campaigns WHERE status = 'active'"):
        key = f"score:{c['id']}"
        if not step_done(ctx, f"find:{c['id']}") or step_done(ctx, key):
            continue

        def work(c=c):
            nonlocal shortlisted
            topics = json.loads(c["topics"])
            rows = ctx.store.q("SELECT * FROM podcasts WHERE campaign_id = ?", c["id"])
            scored = [(score(topics, r["title"], r["description"]), r) for r in rows]
            for value, r in scored:
                ctx.store.x(
                    "UPDATE podcasts SET score = ?, state = 'scored' WHERE campaign_id = ? AND podcast_id = ? AND state = 'found'",
                    value, c["id"], r["podcast_id"],
                )
            eligible = [(v, r) for v, r in scored if r["contact_email"] and v >= ctx.config.min_score]
            eligible.sort(key=lambda pair: (-pair[0], pair[1]["podcast_id"]))
            ctx.store.x("UPDATE podcasts SET shortlisted = 0 WHERE campaign_id = ?", c["id"])
            for _, r in eligible[: ctx.config.shortlist_size]:
                ctx.store.x(
                    "UPDATE podcasts SET shortlisted = 1 WHERE campaign_id = ? AND podcast_id = ?", c["id"], r["podcast_id"]
                )
            shortlisted += len(eligible[: ctx.config.shortlist_size])

        once(ctx, NAME, key, work)
    return {"shortlisted": shortlisted}
