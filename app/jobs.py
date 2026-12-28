"""What each timed job last did, in a small file per job, so that one the store shut out can still say so.
The admin page shows it."""
import contextlib
import json
import sys
import traceback
from datetime import timedelta

from app.bets import feed
from app.config import settings

NAMES = ("closing", "watch", "results")
KEEP = 20

_failures = []


def failed(why):
    """Say that part of the running job failed; the rest of it goes on."""
    print(why, file=sys.stderr, flush=True)
    _failures.append(str(why))


def _path(name):
    return settings.data_dir / "jobs" / f"{name}.json"


def state(name):
    """{"started" if running now, "last" and "ok": when it last finished, and without a failure, "failed": the newest}."""
    try:
        return json.loads(_path(name).read_text())
    except (OSError, ValueError):
        return {"started": None, "last": None, "ok": None, "failed": []}


def running(name, longest=timedelta(minutes=2)):
    """Whether the job is at work now. One killed midway never says it finished, so after `longest` it isn't."""
    started = state(name)["started"]
    return bool(started) and started > feed.stamp(feed.now() - longest)


def _write(name, now):
    with contextlib.suppress(OSError):  # the job matters more than its record
        _path(name).parent.mkdir(exist_ok=True)
        part = _path(name).with_suffix(".part")
        part.write_text(json.dumps({**now, "failed": now["failed"][-KEEP:]}))
        part.replace(_path(name))


def run(name, work):
    """Do the job. Returns the exit code: 1 if it raised or said that something failed."""
    now = state(name)
    if now["started"]:
        now["failed"].append({"at": now["started"], "why": "stopped before it finished"})
    now["started"] = feed.stamp(feed.now())
    _write(name, now)
    _failures.clear()
    try:
        work()
    except (Exception, SystemExit) as error:
        if not isinstance(error, feed.FeedError):
            traceback.print_exc()
        failed(error)
    at = feed.stamp(feed.now())
    now.update(started=None, last=at)
    if _failures:
        now["failed"].append({"at": at, "why": "; ".join(_failures)})
    else:
        now["ok"] = at
    _write(name, now)
    return int(bool(_failures))
