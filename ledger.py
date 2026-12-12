"""Durable local receipts. The UI and worker never share in-memory progress."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from settings import DATA

RUNS = DATA / "runs"
RUNS.mkdir(exist_ok=True)
DB = DATA / "reviews.sqlite3"


def init():
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, state TEXT NOT NULL)")


def get(run_id):
    with closing(sqlite3.connect(DB, timeout=10)) as db:
        row = db.execute("SELECT state FROM jobs WHERE id=?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(run_id)
    return json.loads(row[0])


def history():
    with closing(sqlite3.connect(DB)) as db:
        rows = db.execute("SELECT state FROM jobs ORDER BY rowid DESC LIMIT 30").fetchall()
    return [
        {
            **{k: run[k] for k in ("id", "created", "status", "brief", "engine")},
            "brand": (run.get("edition") or {}).get("brand")
            or (run.get("production") or {}).get("product")
            or "Glide",
        }
        for run in (json.loads(row[0]) for row in rows)
    ]


def review_events(job):
    # Older workflows recorded only the number of brief changes.
    if "review_events" in job:
        return job["review_events"]
    return [{"rescan": n + 1} for n in range(job.get("review_version", 0))]


def review_key(job):
    events = review_events(job)
    if events and "asset" in events[-1]:
        return "review_asset/" + events[-1]["asset"]
    version = job.get("review_version", 0)
    return f"rescan/{version}" if version else "review_campaign"


@contextmanager
def edit(run_id, initial=None):
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if initial is None:
            row = db.execute("SELECT state FROM jobs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(run_id)
            job = json.loads(row[0])
        else:
            job = initial
        yield job
        job["revision"] = job.get("revision", 0) + 1
        db.execute(
            "INSERT INTO jobs VALUES (?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state",
            (run_id, json.dumps(job)),
        )


def event(job, message, kind="info", **fields):
    job["log"].append(
        dict(time=time.time(), message=message, kind=kind, generation=job["generation"], **fields)
    )


def path_for(run_id, name):
    return RUNS / run_id / Path(name).name
