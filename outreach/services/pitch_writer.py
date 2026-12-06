"""2. Pitch writer: one base pitch per campaign."""
import json

from ..core import DONE, Context, once

NAME = "pitch_writer"


def run(ctx: Context) -> dict:
    written = 0
    for c in ctx.store.q("SELECT * FROM campaigns WHERE status = 'active' AND pitch IS NULL"):
        def work(c=c):
            pitch = ctx.writer.pitch(c["client_name"], json.loads(c["topics"]), c["bio"])
            ctx.store.x("UPDATE campaigns SET pitch = ? WHERE id = ? AND pitch IS NULL", pitch, c["id"])

        if once(ctx, NAME, f"pitch:{c['id']}", work) == DONE:
            written += 1
    return {"written": written}
