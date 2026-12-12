"""Campaign Relay. The UI runs independently from the interruptible worker."""

import hashlib
import io
import os
import subprocess
import sys
import threading
import time
import uuid
import wave
from contextlib import asynccontextmanager
from zipfile import ZIP_STORED, ZipFile

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import campaign_generator as generator
import ledger
import production
import studio
import traces
from media import (
    BRIEF,
    CATALOG,
    COPY,
    DURATIONS,
    EXTRA,
    ORIGINAL,
    load_edition,
    original_path,
    originals,
    prepare,
)
from settings import ROOT, app, read_credentials

lock = threading.RLock()
procs = {}
terminal = {"done", "cancelled", "error"}
generating = threading.Lock()


def terminate_worker(proc):
    # On Windows the virtualenv Python executable can be a launcher. Kill its
    # process tree too so a worker or FFmpeg cannot keep writing after a stop.
    if proc.poll() is not None:
        return
    if os.name == "nt":
        result = subprocess.run(
            ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            check=False,
            timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode and proc.poll() is None:
            raise RuntimeError("Could not stop worker tree")
    else:
        proc.kill()
    proc.wait(timeout=5)


def job_for(run_id):
    try:
        return ledger.get(run_id)
    except KeyError:
        raise HTTPException(404, "Unknown run.")


def sync(run_id):
    job = job_for(run_id)
    proc = procs.get(run_id)
    exit_code = None
    if proc is not None and proc.poll() is not None:
        exit_code = proc.returncode
        procs.pop(run_id, None)
        proc = None
    if proc is None and job["status"] not in terminal | {"interrupted"}:
        with ledger.edit(run_id) as job:
            job["status"] = "interrupted"
            job["armed"] = False
            job["build_crash"] = False
            job["edit_crash"] = False
            if job["log"][-1]["kind"] == "crash":
                job["stop_cause"] = "lost_ack"
            else:
                job["stop_cause"] = "disconnect"
                ledger.event(job, "Worker disconnected", "crash")
            job["exit_code"] = exit_code
    return job


def launch(run_id):
    with ledger.edit(run_id) as job:
        job["generation"] += 1
        if job["generation"] > 1:
            job["status"] = (
                ("paused" if job.get("hold") else "review")
                if job["decision"] == "pending"
                and ledger.review_key(job) in job["checkpoints"]
                and set(job["assets"]) == set(job["checked"])
                else "recovering"
            )
            additions = len(job.get("budget_additions", []))
            published = f"publish_draft/{additions}" if additions else "publish_draft"
            if job.get("production") and job.get("submitted") is None and published in job["checkpoints"]:
                job["status"] = "draft"
            ledger.event(
                job,
                f"Resuming {run_id} with {len(job['checkpoints'])} completed steps",
                "resume",
            )
    with open(ledger.path_for(run_id, "worker.log"), "ab") as logfile:
        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", str(ROOT / "worker.py"), run_id],
            cwd=ROOT,
            stdout=logfile,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    procs[run_id] = proc
    with ledger.edit(run_id) as job:
        job["pid"] = proc.pid
        ledger.event(job, f"Started worker PID {proc.pid}", "worker")
    traces.stream(run_id, proc)
    return job


@asynccontextmanager
async def lifespan(application):
    ledger.init()
    prepare()
    try:
        yield
    finally:
        for proc in list(procs.values()):
            terminate_worker(proc)
        procs.clear()


app.router.lifespan_context = lifespan
app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")


@app.get("/")
def home():
    return FileResponse(ROOT / "web/index.html")


@app.get("/api/campaign")
def campaign():
    with lock:
        runs = ledger.history()
        if runs:
            runs[0]["status"] = sync(runs[0]["id"])["status"]
    return {
        "assets": {
            key: {
                "name": a[0],
                "kind": a[1],
                "ext": a[2],
                "parts": COPY.get(key, []),
                "times": DURATIONS.get(key, []),
            }
            for key, a in (CATALOG | EXTRA).items()
        },
        "standard": [k for k in CATALOG if k != "late"],
        "outputs": studio.OUTPUTS,
        "rate": studio.RATE,
        "brief": BRIEF,
        "diagrid": bool(read_credentials()),
        "astra": bool(os.getenv("OPENAI_API_KEY")),
        "nasiko": traces.enabled(),
        "generator": generator.available(),
        "runs": runs,
    }


@app.get("/api/editions/{key}")
def edition_for(key: str):
    try:
        return load_edition(key)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Unknown campaign.")


@app.post("/api/editions")
def generate_edition(body: generator.Generate):
    if not generator.available():
        raise HTTPException(409, "Run python setup_voice.py to enable campaign generation.")
    if body.claim.strip() and not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(409, "Custom copy requires Astra. Choose a number to generate locally.")
    if not generating.acquire(blocking=False):
        raise HTTPException(409, "A campaign is already rendering.")
    try:
        return generator.generate(body)
    except Exception as exc:
        raise HTTPException(
            503,
            "The campaign could not be generated. Try the number option or use the original.",
        ) from exc
    finally:
        generating.release()


@app.post("/api/dictate")
async def record(request: Request):
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(409, "Voice entry requires Astra.")
    clip = bytearray()
    async for chunk in request.stream():
        if len(clip) + len(chunk) > 2_500_000:
            raise HTTPException(413, "Record a shorter request, or type it.")
        clip.extend(chunk)
    try:
        return {"text": await run_in_threadpool(generator.dictate, bytes(clip))}
    except Exception as exc:
        raise HTTPException(422, "Couldn’t transcribe. Type the request or try again.") from exc


class NewRun(BaseModel):
    brief: str = Field(default="", max_length=640)
    product: studio.Product | None = None
    edition_id: str | None = None
    cloud: bool = True
    astra: bool = False


@app.post("/api/runs")
def create(body: NewRun):
    with lock:
        for old in list(procs):
            sync(old)
        if procs:
            raise HTTPException(409, "A worker is already reviewing this campaign.")
        if body.cloud and any(
            r["engine"] == "Diagrid" and r["status"] not in terminal for r in ledger.history()
        ):
            raise HTTPException(409, "Restart the interrupted Diagrid run in Run history first.")
        if body.product and (
            not body.product.product.strip() or not body.astra or not generator.available() or body.edition_id
        ):
            raise HTTPException(422, "Enter a product and enable Astra and local narration.")
        if not body.product and len(body.brief.strip()) < 2:
            raise HTTPException(422, "Describe the claim to withdraw.")
        if body.cloud and not read_credentials():
            raise HTTPException(409, "Connect Diagrid in settings.")
        if body.astra and not os.getenv("OPENAI_API_KEY"):
            raise HTTPException(409, "Astra needs a server key.")
        edition = edition_for(body.edition_id) if body.edition_id else None
        run_id = "otr-" + uuid.uuid4().hex[:12]
        (ledger.RUNS / run_id).mkdir()
        spec = production.plan(body.product) if body.product else None
        state = {
            "document_version": 2,
            "production": spec,
            "extension": production.existing_budget(edition),
            "purchases": {},
            "budget_additions": [],
            "build_crash": bool(spec and spec["crash"]),
            "edit_crash": False,
            "submitted": None,
            "id": run_id,
            "edition": edition,
            "created": time.time(),
            "status": "building" if spec else "scanning",
            "step": "Starting worker",
            "generation": 0,
            "engine": "Diagrid" if body.cloud else "Local",
            "astra": body.astra,
            "assets": (spec or edition or {}).get("keys") or [k for k in CATALOG if k != "late"],
            "brief": body.brief.strip(),
            "checked": [],
            "plan": {},
            "checkpoints": {},
            "attempts": {},
            "log": [],
            "receipts": {},
            "approved": [],
            "selected": [],
            "decision": "pending",
            "review_version": 0,
            "review_events": [],
            "hold": False,
            "armed": False,
            "scheduled": False,
            "sealed": False,
        }
        with ledger.edit(run_id, state) as job:
            ledger.event(
                job,
                "Production budget set" if spec else "Withdrawal request recorded",
                "info",
            )
        return launch(run_id)


@app.get("/api/runs/{run_id}")
def view(run_id: str):
    with lock:
        return sync(run_id)


@app.post("/api/runs/{run_id}/trace")
def send_trace(run_id: str):
    job = job_for(run_id)
    if not traces.enabled():
        raise HTTPException(409, "Nasiko needs a local collector.")
    try:
        return traces.compare(job, traces.collect(job))
    except Exception as exc:
        raise HTTPException(503, "Nasiko is unavailable. The local trace is saved.") from exc


@app.get("/api/runs/{run_id}/trace")
def read_trace(run_id: str):
    job_for(run_id)
    path = ledger.path_for(run_id, "trace.json")
    if not path.exists():
        raise HTTPException(404, "No verified trace yet.")
    return FileResponse(path, media_type="application/json")


class Command(BaseModel):
    action: str
    brief: str = Field(default="", max_length=640)
    auto: bool = False
    phase: str = ""
    asset: str = ""
    selected: list[str] = Field(default_factory=list)
    review_version: int = Field(default=0, ge=0)
    asset_count: int | None = Field(default=None, ge=0)


def stage_failure(run_id, body):
    with ledger.edit(run_id) as job:
        status = job["status"]
        enabled = body.auto
        if (
            body.phase == "production"
            and job.get("production")
            and job["submitted"] is None
            and status in ("building", "recovering")
        ):
            target = max(1, len(job["production"]["keys"]) - 1)
            if enabled and len(job["purchases"]) >= target:
                raise HTTPException(409, "Production already passed that save point.")
            job["build_crash"] = enabled
        elif (
            body.phase == "edits"
            and status in ("scanning", "review", "repairing")
            and not job["sealed"]
            and job["decision"] != "cancel"
            and body.review_version == job.get("review_version", 0)
        ):
            if job["decision"] == "approve":
                left = len(job["approved"]) - len(job["receipts"])
                if enabled and left < 1:
                    raise HTTPException(409, "All approved edits are already saved.")
                job["armed"] = enabled
                job["stop_remaining"] = int(left > 1) if enabled else None
            job["edit_crash"] = enabled
        else:
            raise HTTPException(409, "That stage has finished. Refresh to see the current step.")
        label = "Failure scheduled" if enabled else "Scheduled failure cancelled"
        ledger.event(job, f"{label} · {body.phase}", "info")
    return job


def queue_review_asset(job, key):
    # A separate event cursor preserves the brief version and reviewer choices.
    job["review_events"] = ledger.review_events(job) + [{"asset": key}]
    job.update(status="scanning", step="Checking the new asset")
    ledger.event(job, "Queued only the new asset for review", "change", asset=key)


def increase_budget(run_id, asset):
    with ledger.edit(run_id) as job:
        before_scan = (
            job.get("production")
            and job.get("submitted") is None
            and job["status"] in ("building", "draft", "interrupted", "recovering")
        )
        reviewing = (
            job["status"] == "review"
            and job["decision"] == "pending"
            and (job.get("production") or job.get("extension"))
        )
        if not (before_scan or reviewing):
            raise HTTPException(409, "Add assets during production or while awaiting review approval.")
        try:
            production.increase_budget(job, asset)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if reviewing:
            queue_review_asset(job, asset)
    return job


def edit_request(run_id, body):
    with ledger.edit(run_id) as job:
        if (
            job["decision"] != "pending"
            or job.get("review_version", 0) != body.review_version
            or (job.get("production") and not job.get("submitted"))
        ):
            raise HTTPException(409, "This review has changed. Reopen the campaign.")
        if body.action == "pause":
            if job["status"] not in ("review", "scanning") or job.get("hold"):
                raise HTTPException(409, "The review cannot be paused at this stage.")
            # Let any in-flight scan commit once. No export is allowed at this gate.
            job["hold"] = True
            if job["status"] == "review":
                job["status"] = "paused"
                job["step"] = "Waiting for the revised brief"
            ledger.event(job, "Reviewer paused the campaign to edit the brief", "pause")
        else:
            if job["status"] != "paused" or not job.get("hold"):
                raise HTTPException(409, "Wait for the current scan to finish.")
            brief = body.brief.strip()
            if len(brief) < 2:
                raise HTTPException(422, "Enter a withdrawal request.")
            job["hold"] = False
            if brief == job["brief"]:
                job.update(status="review", step="Waiting for approval")
                ledger.event(job, "Brief unchanged · resumed with saved review results", "resume")
            else:
                job["review_events"] = ledger.review_events(job) + [{"rescan": body.review_version + 1}]
                job["review_version"] = body.review_version + 1
                job.update(
                    brief=brief,
                    status="scanning",
                    step="Checking the revised brief",
                    checked=[],
                    plan={},
                    topic="",
                    selected=[],
                    approved=[],
                )
                ledger.event(job, "Brief changed · reviewing the same originals again", "change")
    return job


@app.post("/api/runs/{run_id}")
def control(run_id: str, body: Command):
    with lock:
        job = sync(run_id)
        action = body.action
        if action == "stage_failure":
            return stage_failure(run_id, body)
        if action == "increase_budget":
            return increase_budget(run_id, body.asset)
        if action in ("pause", "resume"):
            return edit_request(run_id, body)
        if job["status"] == "draft" and action in ("scan", "cancel"):
            if action == "scan" and len(body.brief.strip()) < 2:
                raise HTTPException(422, "Enter a withdrawal request.")
            with ledger.edit(run_id) as job:
                job["submitted"] = action == "scan"
                job["status"] = "scanning"
                job["step"] = "Starting review" if job["submitted"] else "Closing campaign"
                if job["submitted"]:
                    job["brief"] = body.brief.strip()
                ledger.event(
                    job,
                    "Withdrawal request recorded" if job["submitted"] else "Draft saved without review",
                    "info",
                )
            return job
        if action == "interrupt" and run_id in procs and job["status"] not in terminal:
            proc = procs[run_id]
            with ledger.edit(run_id) as job:
                ledger.event(job, "Presenter requested a simulated worker outage", "info")
            terminate_worker(proc)
            return sync(run_id)
        if action == "restart" and job["status"] == "interrupted":
            if any(p.poll() is None for p in procs.values()):
                raise HTTPException(409, "Another run is active.")
            return launch(run_id)
        if (
            action == "add"
            and job["status"] in ("interrupted", "review")
            and not job["sealed"]
            and "late" not in job["assets"]
            and (not job.get("production") or job.get("submitted"))
        ):
            production.partner(job["edition"])
            with ledger.edit(run_id) as job:
                job["assets"].append("late")
                if job["status"] == "review":
                    queue_review_asset(job, "late")
                else:
                    ledger.event(
                        job,
                        "Partner ad added while offline · apply the same withdrawal if it matches",
                        "change",
                    )
            return job
        if action in ("approve", "cancel") and job["status"] == "review":
            with ledger.edit(run_id) as job:
                if action == "approve" and set(job["assets"]) != set(job["checked"]):
                    raise HTTPException(409, "Waiting for the new assets to finish review.")
                if (
                    job["decision"] != "pending"
                    or job.get("hold")
                    or body.review_version != job.get("review_version", 0)
                    or (body.asset_count is not None and body.asset_count != len(job["assets"]))
                    or not set(body.selected) <= set(job["plan"])
                ):
                    raise HTTPException(409, "This decision is out of date.")
                selected = list(dict.fromkeys(body.selected)) if action == "approve" else []
                job["approved"] = selected
                job["selected"] = selected.copy()
                job["decision"] = action
                staged = bool(job.get("edit_crash") and selected)
                job["armed"] = bool((body.auto or staged) and selected)
                job["stop_remaining"] = int(len(selected) > 1) if staged else None
                job["crash_at"] = "film" if "film" in selected else next(iter(selected), None)
                job["status"] = "repairing"
                job["step"] = "Applying decision"
                ledger.event(
                    job,
                    f"Approved {len(selected)} edits" if action == "approve" else "Cancelled by reviewer",
                    "decision",
                )
            return job
        raise HTTPException(409, "This action is unavailable at the current checkpoint.")


@app.get("/files/{version}/{key}")
def media(version: str, key: str, download: bool = False, duplicate: bool = False):
    if version == "legacy" and key in CATALOG:
        path = ORIGINAL.with_name("source-v1") / original_path(key).name
        if path.is_file():
            return FileResponse(path, filename=path.name if download else None)
        raise HTTPException(404, "Original unavailable.")
    edition = edition_for(version) if version.startswith("gen-") else None
    if key == "hero" and edition and edition.get("brand"):
        return FileResponse(originals(edition) / "hero.jpg")
    if key in {"cover0", "cover1"} and (version == "original" or edition):
        return FileResponse((originals(edition) if edition else ORIGINAL) / f"{key}.jpg")
    if key not in CATALOG and (key not in EXTRA or version == "original"):
        raise HTTPException(404, "Unknown asset.")
    path = original_path(key, edition)
    if version != "original" and not edition:
        job = job_for(version)
        if key not in job["receipts"]:
            raise HTTPException(404, "No export for this asset.")
        path = ledger.path_for(version, path.name)
        if key == "spot" and duplicate:
            # Counterexample only. Repeat the first cut on a disposable copy, never the saved export.
            cut = min(job["plan"][key]["omit"])
            with wave.open(str(path), "rb") as src:
                params = src.getparams()
                times = job["edition"]["times"] if job.get("edition") else DURATIONS
                start = round(sum(times[key][:cut]) * params.framerate)
                length = round(times[key][cut] * params.framerate)
                head = src.readframes(start)
                src.readframes(length)
                tail = src.readframes(params.nframes)
            out = io.BytesIO()
            with wave.open(out, "wb") as dst:
                dst.setparams(params)
                dst.writeframes(head + tail)
            return Response(out.getvalue(), media_type="audio/wav")
    if not path.is_file():
        raise HTTPException(404, "No asset for this edition.")
    return FileResponse(
        path,
        filename=path.name if download else None,
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/api/runs/{run_id}/export")
def download(run_id: str):
    job = job_for(run_id)
    if job["status"] not in ("draft", "done") and not (
        job["status"] == "cancelled" and job.get("production")
    ):
        raise HTTPException(409, "Finish this run first.")
    stream = io.BytesIO()
    with ZipFile(stream, "w", ZIP_STORED) as bundle:
        for k in job["assets"]:
            path = original_path(k, job.get("edition"))
            if not job.get("edition") and not job.get("document_version"):
                path = ORIGINAL.with_name("source-v1") / path.name
            if k in job["receipts"]:
                path = ledger.path_for(run_id, path.name)
            data = path.read_bytes()
            expected = job.get("verified_files", {}).get(k)
            if expected and hashlib.sha256(data).hexdigest() != expected:
                raise HTTPException(409, "A file changed after verification. Review the campaign again.")
            bundle.writestr(path.name, data)
    filename = "campaign" if (job.get("edition") or {}).get("brand") else "glide"
    return Response(
        stream.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}-{run_id}.zip"'},
    )
