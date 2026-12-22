# outreach-pipeline

A podcast-outreach pipeline written as ten small Python services over one SQLite database. It can be killed at any moment and restarted without sending an email twice.

![A short teaser in big type over quotes from a run of the demo: kill it mid-send, it carries on, reads the replies, chases the quiet ones, hears a no and wraps itself up, with no email sent more than once](media/clip.gif)

Drawn by `tools/clip.py` from a run of `python -m outreach demo`. The headlines are the clip's own words. Every line of output under them is quoted from the run, and the script stops if a quote is not there. It never reads the demo's last line, which names its temporary folder.

That claim is tested directly. The test suite kills the run at each of the 12 calls that touch the outside world, once just before the call takes effect and once just after, restarts it, and checks that all 24 histories end exactly like a run that was never killed. A second test does the same with a real process death (`os._exit`).

Written in December 2026. Python standard library only. It is a public rebuild of a pattern I use for automation work, with stand-in adapters. **No real email, portal or directory adapter is included, and nothing in this repo can send an email.** See [Limits](#limits).

## Try it

```bash
python -m outreach demo
```

This runs a whole campaign in a temporary folder, over fourteen simulated days. The first run is killed just after the third email leaves:

```
day 0: run killed just after the third email left the building (exit code 137)

== after the kill
   emails sent: 3 {'pitch': 3}   sent more than once: none
   pod-city=contacted, pod-soil=contacted, pod-waste=scored, pod-green=scored, pod-balcony=scored

== day 0, after restarting the same run
   emails sent: 5 {'pitch': 5}   sent more than once: none
   ...
== day 14, the follow-up window has closed
   emails sent: 10 {'pitch': 5, 'follow_up': 4, 'wrap_up': 1}   sent more than once: none
   campaign: wrapped   portal pages: 1
```

After the kill, three emails had left but only two podcasts were marked as contacted. The third email went out and the process died before it could record that. The restart finds that email at the provider and sends the remaining two.

To redraw the clip at the top, run `python tools/clip.py --out media/clip.gif`. It needs Pillow and ffmpeg.

## The ten services

One scheduled run calls them in this order. Each reads the database, does what is due, and returns.

| # | Service | What it does |
|---|---|---|
| 1 | `intake` | A new payment becomes a campaign. The payment id is the campaign id. |
| 2 | `pitch_writer` | Writes one base pitch for the client. |
| 3 | `portal` | Creates the client's page, after checking it does not exist. |
| 4 | `podcast_finder` | Searches the directory for each of the client's topics. |
| 5 | `podcast_scorer` | Scores every podcast against the topics and shortlists the best five that have a contact address. |
| 6 | `outreach_sender` | Sends the first email to each shortlisted podcast, under a daily cap. |
| 7 | `reply_monitor` | Copies replies on its own threads from the mailbox into the database. |
| 8 | `reply_classifier` | Labels each reply: interested, declined, question or automatic reply. |
| 9 | `follow_up` | Sends one reminder on the same thread after five days without an answer. |
| 10 | `wrap_up` | When every podcast has an outcome, updates the page, emails the client a summary and closes the campaign. |

## How it avoids sending twice

There are two separate mechanisms, and the second one is what makes it safe.

**A ledger of finished steps.** Every unit of work has a key, such as `send:pay-1001:pod-soil:pitch`. A step marked done is skipped. A step that raises is counted, and after four failed attempts it is marked as a permanent failure and left alone, so one bad address cannot loop forever.

**Every step is safe to repeat on its own.** The ledger cannot be the whole answer, because a process can die after a step did its work and before the ledger was written. So:

- Emails go through one function, `send_once` in [`outreach/core.py`](outreach/core.py). It writes the email to an outbox table with status `sending` before calling the provider, and marks it `sent` afterwards. A row found at `sending` on the next run means the process died somewhere in between. The pipeline then asks the provider whether a message with that key exists. If it does, the row is marked sent. If it does not, the email is sent now.
- The portal page is looked up by key before it is created.
- Database rows are written with `INSERT OR IGNORE` on natural keys: the payment id, the podcast id, the reply's message id.
- A reply is marked as handled only after the change it causes has been written.

The daily cap is counted from the outbox, so it also survives a restart.

## Tests

```bash
pip install pytest
pytest -q
```

16 tests, about 20 seconds.

- `tests/test_crash_safety.py`: the kill-at-every-call sweep, the real process kill, and "running the same day twice changes nothing".
- `tests/test_services.py`: scoring and the shortlist, the daily cap across days, the follow-up timing, a real reply stops the follow-up while an out-of-office reply does not, the four-attempt limit, the wrap-up waiting for the follow-up window, and one failing service not stopping the rest.

I checked that the sweep can fail. With the provider lookup removed from `send_once`, it reports a duplicate email. With the portal's look-before-create removed, it reports a duplicate page.

## Limits

- **The adapters are stand-ins.** Mail is a pair of JSON-lines files, the portal is a JSON file, the directory and the payments are JSON files. The interfaces are small (`send`, `find_sent`, `fetch_replies`; `find_page`, `create_page`, `update_page`; `search`; `new_payments`), but I have not written or run real ones here.
- **The no-duplicate result depends on `find_sent`.** A real mail adapter has to be able to find a sent message by the key, for example by a custom header. With a provider that cannot do that, a kill between sending and recording would send a second copy. That is the one place this design leans on the provider.
- **The pitch and the reply labels come from templates and keyword rules.** A real deployment would call a language model there. Its failures would go through the same four-attempt limit, but I have not tested model output.
- **One process at a time.** Nothing stops two copies of the runner from working on the same database at once. Run it from one scheduler.
- **The scoring is word overlap.** It is enough to rank the demo directory and no more.
- **Tested on a made-up campaign** of one client and nine podcasts, on Windows with Python 3.12.

## Layout

```
outreach/core.py        the store, the step ledger, send_once, the daily cap
outreach/services/      the ten services, one file each
outreach/runner.py      runs them in order
outreach/fakes.py       the stand-in adapters and the kill switch used by the tests
outreach/__main__.py    init, run, reply, status, demo
demo/                   one made-up client and a made-up podcast directory
tests/
tools/clip.py           draws the clip at the top of this file
```

## Licence

MIT. See `LICENSE`.
