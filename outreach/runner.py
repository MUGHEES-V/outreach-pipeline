"""Runs the ten services once, in order. Meant to be called on a schedule."""
from .core import Context
from .services import (
    follow_up,
    intake,
    outreach_sender,
    pitch_writer,
    podcast_finder,
    podcast_scorer,
    portal,
    reply_classifier,
    reply_monitor,
    wrap_up,
)

SERVICES = [
    intake,
    pitch_writer,
    portal,
    podcast_finder,
    podcast_scorer,
    outreach_sender,
    reply_monitor,
    reply_classifier,
    follow_up,
    wrap_up,
]


def run_all(ctx: Context) -> dict:
    report = {}
    for service in SERVICES:
        try:
            report[service.NAME] = service.run(ctx)
        except Exception as exc:  # one service failing does not stop the ones after it
            error = f"{type(exc).__name__}: {exc}"
            ctx.audit(service.NAME, "service_failed", error=error)
            report[service.NAME] = {"error": error}
    return report
