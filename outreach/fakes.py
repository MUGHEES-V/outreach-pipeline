"""Stand-ins for the outside world, kept as plain files in one folder.

Nothing here can reach a real inbox. The mail and portal stand-ins are deliberately
dumb: asked to send or create twice, they do it twice, the way a real provider would.
That is what lets the tests see a duplicate if the pipeline ever produced one.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


class Crash(BaseException):
    """A simulated kill. Not an Exception, so no `except Exception` in the pipeline can swallow it."""


class CrashPlan:
    """Counts every call that changes the outside world and stops the process at one of them.

    when="before": die just before the call takes effect.
    when="after":  die just after it took effect, before the pipeline can record that it did.
    hard=True:     os._exit, a real process death with no clean-up. Otherwise raise Crash.
    """

    def __init__(self, at: int | None = None, when: str = "after", hard: bool = False):
        self.at, self.when, self.hard, self.count = at, when, hard, 0

    @classmethod
    def from_env(cls) -> "CrashPlan":
        at = os.environ.get("OUTREACH_CRASH_AT")
        return cls(int(at) if at else None, os.environ.get("OUTREACH_CRASH_WHEN", "after"), hard=True)

    def before(self) -> None:
        self.count += 1
        self._maybe("before")

    def after(self) -> None:
        self._maybe("after")

    def _maybe(self, phase: str) -> None:
        if self.at is not None and self.count == self.at and self.when == phase:
            if self.hard:
                os._exit(137)
            raise Crash(f"killed {phase} outside call {self.count}")


def _append(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class FileMail:
    """sent.jsonl is everything that was sent. inbox.jsonl is the replies."""

    def __init__(self, folder: Path, plan: CrashPlan | None = None):
        self.sent_path, self.inbox_path = folder / "sent.jsonl", folder / "inbox.jsonl"
        self.plan = plan or CrashPlan()

    def send(self, key: str, to: str, subject: str, body: str, thread_id: str | None = None) -> str:
        self.plan.before()
        thread = thread_id or "t-" + hashlib.sha1(key.encode()).hexdigest()[:10]
        _append(self.sent_path, {"key": key, "to": to, "subject": subject, "body": body, "thread_id": thread})
        self.plan.after()
        return thread

    def find_sent(self, key: str) -> str | None:
        """What a real adapter does by searching the sent folder for the key it put in a header."""
        for record in _lines(self.sent_path):
            if record["key"] == key:
                return record["thread_id"]
        return None

    def fetch_replies(self) -> list[dict]:
        return _lines(self.inbox_path)

    # helpers for the demo and the tests
    def sent(self) -> list[dict]:
        return _lines(self.sent_path)

    def add_reply(self, thread_id: str, body: str, received_at: str, message_id: str | None = None) -> None:
        message_id = message_id or "m-" + hashlib.sha1(f"{thread_id}{body}{received_at}".encode()).hexdigest()[:10]
        _append(self.inbox_path, {"message_id": message_id, "thread_id": thread_id, "body": body, "received_at": received_at})


class FilePortal:
    """portal.json holds the client pages."""

    def __init__(self, folder: Path, plan: CrashPlan | None = None):
        self.path = folder / "portal.json"
        self.plan = plan or CrashPlan()

    def pages(self) -> list[dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def _save(self, pages: list[dict]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(pages, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def find_page(self, key: str) -> str | None:
        return next((p["id"] for p in self.pages() if p["key"] == key), None)

    def create_page(self, key: str, title: str, content: str) -> str:
        self.plan.before()
        pages = self.pages()
        page_id = f"page-{len(pages) + 1}"
        pages.append({"id": page_id, "key": key, "title": title, "content": content, "summary": None})
        self._save(pages)
        self.plan.after()
        return page_id

    def update_page(self, page_id: str, summary: str) -> None:
        self.plan.before()
        pages = self.pages()
        page = next((p for p in pages if p["id"] == page_id), None)
        if page is None:
            raise KeyError(f"no page {page_id}")
        page["summary"] = summary
        self._save(pages)
        self.plan.after()


class JsonDirectory:
    """A podcast directory read from a JSON file."""

    def __init__(self, path: Path):
        self.path = path

    def search(self, topic: str) -> list[dict]:
        words = [w for w in topic.lower().split() if len(w) > 3]
        found = []
        for podcast in json.loads(self.path.read_text(encoding="utf-8")):
            text = f"{podcast['title']} {podcast['description']}".lower()
            if any(w in text for w in words):
                found.append(podcast)
        return found


class JsonPayments:
    def __init__(self, path: Path):
        self.path = path

    def new_payments(self) -> list[dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []


class TemplateWriter:
    """Fixed templates and keyword rules where the real system would call a language model."""

    def pitch(self, client_name: str, topics: list[str], bio: str) -> str:
        return f"{client_name} can speak about {', '.join(topics)}. {bio}"

    def personalise(self, pitch: str, client_name: str, podcast_title: str) -> tuple[str, str]:
        subject = f"Guest idea for {podcast_title}: {client_name}"
        body = f"Hello,\n\nI think {client_name} would be a good guest for {podcast_title}.\n\n{pitch}\n\nWould you be open to a conversation?"
        return subject, body

    def follow_up(self, client_name: str, podcast_title: str, original_subject: str) -> tuple[str, str]:
        return (
            f"Re: {original_subject}",
            f"Hello,\n\nI wrote last week about {client_name} as a guest for {podcast_title}. "
            "Is this something you would consider? If not, no problem, and I will not write again.",
        )

    def classify(self, body: str) -> str:
        text = body.lower()
        if any(p in text for p in ("out of office", "automatic reply", "auto-reply", "autoreply")):
            return "auto_reply"
        if any(p in text for p in ("not a fit", "no thanks", "not interested", "unsubscribe", "decline", "pass on")):
            return "declined"
        if any(p in text for p in ("love to", "interested", "sounds great", "let's schedule", "happy to have", "book a time")):
            return "interested"
        return "question"

    def summary(self, client_name: str, counts: dict) -> tuple[str, str]:
        contacted = sum(counts.values()) - counts["failed"]
        lines = [
            f"Outreach for {client_name} is finished.",
            f"Podcasts contacted: {contacted}",
            f"Interested: {counts['interested']}",
            f"Asked a question: {counts['question']}",
            f"Declined: {counts['declined']}",
            f"No reply after one follow-up: {counts['no_reply']}",
        ]
        if counts["failed"]:
            lines.append(f"Could not be reached: {counts['failed']}")
        return f"Your podcast outreach summary, {client_name}", "\n".join(lines)
