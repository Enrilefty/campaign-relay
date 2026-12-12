"""Loopback-only companion for completed Campaign Relay runs. No campaign writes."""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

import buffer_client as buffer
import ledger
import media
from settings import DATA, ROOT

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
WEB = ROOT / "web"
STORE = DATA / "publisher"
TOKEN = STORE / "buffer.dpapi"
OUTBOX = STORE / "delivery.sqlite3"
SIGNING = secrets.token_bytes(32)
LOCK = threading.RLock()
CHANNELS = None
# Buffer receives only a verified, single-format social export. Exclude external partner ads.
MEDIA = {
    "poster": "image",
    "film": "video",
    "story": "story",
    "square": "image",
    "display": "image",
    "post": "text",
}
NAMES = {
    "poster": "Feed image",
    "film": "Launch film",
    "story": "Story",
    "square": "Social tile",
    "display": "Display image",
    "post": "Text post",
}
LIMIT = {"instagram": 2200, "linkedin": 3000}


@app.exception_handler(RequestValidationError)
async def bad_input(req: Request, exc: RequestValidationError):
    # Do not echo form fields, especially the connection key.
    return JSONResponse({"detail": "Check your selection and try again."}, status_code=422)


@app.middleware("http")
async def browser_boundary(req: Request, call_next):
    origin = req.headers.get("origin")
    if (origin and origin != f"{req.url.scheme}://{req.headers['host']}") or (
        req.url.path.startswith("/api/") and req.headers.get("x-publisher") != "1"
    ):
        return JSONResponse({"detail": "Open the local publisher directly."}, status_code=403)
    response = await call_next(req)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Cross-Origin-Resource-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    return response


@app.get("/")
def index():
    return FileResponse(WEB / "publisher.html")


@app.get("/static/{name}")
def static(name: str):
    if name not in {"publisher.js", "publisher.css", "inter.woff2", "icons.js", "mark.svg"}:
        raise HTTPException(404)
    return FileResponse(WEB / name)


def campaigns(run_id=None):
    if not ledger.DB.is_file():
        return []
    with closing(sqlite3.connect(ledger.DB.as_uri() + "?mode=ro", uri=True)) as db:
        sql = "SELECT state FROM jobs WHERE json_extract(state,'$.status')='done'"
        rows = (
            db.execute(sql + " AND id=?", (run_id,)) if run_id else db.execute(sql + " ORDER BY rowid DESC")
        )
        return [
            j
            for (raw,) in rows
            if (j := json.loads(raw)).get("verified_files") and re.fullmatch(r"otr-[0-9a-f]{12}", j["id"])
        ]


def campaign(run_id):
    jobs = campaigns(run_id)
    if not jobs:
        raise HTTPException(404, "Choose a finished campaign with verified files.")
    return jobs[0]


def eligible(job, key):
    return (
        key in MEDIA
        and key in job["assets"]
        and key in job["verified_files"]
        and (key not in job["plan"] or key in job["receipts"])
    )


def verified(job, key):
    if not eligible(job, key):
        raise HTTPException(409, "This file was skipped during review or is unavailable.")
    p = media.original_path(key, job.get("edition"))
    if key in job["receipts"]:
        p = ledger.path_for(job["id"], p.name)
    try:
        limit = (100 if key == "film" else 10) * 1024 * 1024
        if p.stat().st_size > limit:
            raise HTTPException(413, "This export exceeds the publisher's single-upload size limit.")
        content = p.read_bytes()
    except OSError as exc:
        raise HTTPException(409, "This export is missing. Choose a different campaign.") from exc
    if hashlib.sha256(content).hexdigest() != job["verified_files"][key]:
        raise HTTPException(409, "The export changed after review. Run a new review before publishing.")
    return content


def name(job):
    return (job.get("edition") or {}).get("brand") or "Glide"


@app.get("/api/campaigns")
def catalog():
    return [
        {"id": j["id"], "brand": name(j), "created": j["created"]}
        for j in campaigns()
        if any(eligible(j, k) for k in MEDIA)
    ]


@app.get("/api/campaigns/{run}")
def details(run: str):
    j = campaign(run)
    assets = []
    for key, kind in MEDIA.items():
        if eligible(j, key):
            assets.append(
                {
                    "key": key,
                    "name": NAMES[key],
                    "kind": kind,
                    "revised": key in j["receipts"],
                    "sha": j["verified_files"][key],
                }
            )
    caption = verified(j, "post").decode("utf8").replace("\r\n", "\n").strip() if eligible(j, "post") else ""
    return {"id": run, "brand": name(j), "assets": assets, "caption": caption, "brief": j["brief"]}


@app.get("/thumbnail/{run}")
def thumbnail(run: str):
    # Extract a frame from the verified cut, never the original campaign artwork.
    movie = verified(campaign(run), "film")
    result = subprocess.run(
        [
            media.FFMPEG,
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-ss",
            "0.55",
            "-frames:v",
            "1",
            "-vf",
            "scale=760:-2",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "pipe:1",
        ],
        input=movie,
        check=False,
        capture_output=True,
        timeout=12,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if not result.stdout:
        raise HTTPException(409, "Could not decode a preview for this film.")
    return Response(result.stdout, media_type="image/jpeg")


@app.get("/media/{run}/{key}")
def preview(run: str, key: str):
    content = verified(campaign(run), key)
    mime = {"film": "video/mp4", "post": "text/plain"}.get(key, "image/png")
    return Response(content, media_type=mime)


def get_key():
    if os.getenv("BUFFER_API_KEY"):
        return os.environ["BUFFER_API_KEY"].strip()
    if TOKEN.exists() and os.name == "nt":
        import win32crypt

        try:
            return win32crypt.CryptUnprotectData(TOKEN.read_bytes(), None, None, None, 0)[1].decode()
        except Exception as exc:
            raise HTTPException(409, "Reconnect Buffer on this Windows account.") from exc
    raise HTTPException(409, "Connect Buffer before sending a post.")


def store_key(key):
    if os.name != "nt":
        raise HTTPException(409, "Set BUFFER_API_KEY in the publisher environment and restart.")
    import win32crypt

    STORE.mkdir(exist_ok=True, parents=True)
    raw = win32crypt.CryptProtectData(key.encode(), "Campaign Relay Publisher", None, None, None, 0)
    tmp = TOKEN.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(TOKEN)


def discover(key):
    try:
        with buffer.connect(key) as client:
            return buffer.destinations(client)
    except buffer.BufferError as exc:
        raise HTTPException(502, str(exc)) from exc
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(502, "Unexpected channel information from Buffer.") from exc


def connection():
    env = bool(os.getenv("BUFFER_API_KEY"))
    return {"configured": env or TOKEN.exists(), "env": env, "channels": CHANNELS or []}


@app.get("/api/connection")
def current():
    with LOCK:
        return connection()


class Access(BaseModel):
    key: SecretStr | None = None


@app.post("/api/connection")
def setup(access: Access):
    global CHANNELS
    with LOCK:
        if access.key is not None:
            if os.getenv("BUFFER_API_KEY"):
                raise HTTPException(409, "This publisher uses an environment key.")
            key = access.key.get_secret_value().strip()
            if not key or not key.isascii() or not key.isprintable() or " " in key or len(key) > 4096:
                raise HTTPException(422, "Enter a valid Buffer API key.")
        else:
            key = get_key()
        channels = discover(key)
        if access.key is not None:
            store_key(key)
        CHANNELS = channels
        return connection()


@app.delete("/api/connection")
def forget():
    global CHANNELS
    with LOCK:
        if os.getenv("BUFFER_API_KEY"):
            raise HTTPException(409, "Remove BUFFER_API_KEY from the publisher environment and restart.")
        TOKEN.unlink(missing_ok=True)
        CHANNELS = None
        return connection()


def database():
    STORE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(OUTBOX, timeout=8)
    db.execute("CREATE TABLE IF NOT EXISTS deliveries (fingerprint TEXT PRIMARY KEY, details TEXT)")
    return db


def reserve(row):
    # An OS-level SQLite lock also protects against two server processes.
    with closing(database()) as db, db:
        result = db.execute(
            """INSERT INTO deliveries VALUES (?,?)
               ON CONFLICT(fingerprint) DO UPDATE SET details = excluded.details
               WHERE json_extract(deliveries.details, '$.status') = 'rejected'""",
            (row["fingerprint"], json.dumps(row)),
        )
        if not result.rowcount:
            raise HTTPException(409, "Delivery already recorded. Check History.")


def save(row):
    with closing(database()) as db, db:
        db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?)", (row["fingerprint"], json.dumps(row)))


def find(fingerprint):
    with closing(database()) as db:
        row = db.execute("SELECT details FROM deliveries WHERE fingerprint=?", (fingerprint,)).fetchone()
    return json.loads(row[0]) if row else None


@app.get("/api/deliveries")
def history():
    with closing(database()) as db:
        return [
            json.loads(data)
            for (data,) in db.execute("SELECT details FROM deliveries ORDER BY rowid DESC LIMIT 40")
        ]


class Post(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    run: str = Field(pattern=r"^otr-[0-9a-f]{12}$")
    asset: str
    sha: str = Field(pattern="^[a-f0-9]{64}$")
    network: Literal["instagram", "linkedin"]
    channel: str = Field(min_length=1, max_length=200)
    caption: str = Field(max_length=3000)
    mode: Literal["draft", "live"]


class Send(Post):
    approval: str = Field(pattern="^[a-f0-9]{64}$")


def hash_fields(*items):
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def prepare(post, channels):
    ch = next((c for c in channels or [] if c["id"] == post.channel and c["service"] == post.network), None)
    if not ch or ch["reason"]:
        raise HTTPException(409, "Refresh your Buffer channels and choose an available destination.")
    j = campaign(post.run)
    content = verified(j, post.asset)
    if j["verified_files"][post.asset] != post.sha:
        raise HTTPException(409, "The preview is out of date. Reload this campaign.")
    kind = MEDIA[post.asset]
    if (kind == "text" and post.network == "instagram") or (kind == "story" and post.network == "linkedin"):
        raise HTTPException(422, "Choose a compatible format.")
    if kind == "story" and (post.caption or ch["type"] != "business"):
        raise HTTPException(422, "Choose an Instagram Business channel and leave the Story caption empty.")
    if (kind != "story" and not post.caption) or len(post.caption) > LIMIT[post.network]:
        raise HTTPException(422, "Add a caption within the channel's character limit.")
    # A duplicate payload is blocked even after restarts, across runs and across draft/live actions.
    fingerprint = hash_fields(post.network, ch["id"], kind, post.sha if kind != "text" else "", post.caption)
    prior = find(fingerprint)
    if prior and prior["status"] != "rejected":
        raise HTTPException(
            409,
            "This content already has a delivery record. Check its status in History or Buffer before taking further action.",
        )
    payload = hash_fields(fingerprint, post.model_dump(exclude={"approval"}), ch)
    approval = hmac.digest(SIGNING, payload.encode(), "sha256").hex()
    return (
        ch,
        content,
        {
            "approval": approval,
            "brand": name(j),
            "account": ch["name"],
            "workspace": ch["workspace"],
            "caption": post.caption,
            "asset": NAMES[post.asset],
            "mode": post.mode,
            "network": post.network,
            "fingerprint": fingerprint,
        },
    )


@app.post("/api/preview")
def review(post: Post):
    with LOCK:
        return prepare(post, CHANNELS)[2]


def update_receipt(row, post):
    if (
        not post.get("id")
        or post.get("channelId") != row["channel"]
        or (row.get("post_id") and post["id"] != row["post_id"])
    ):
        raise buffer.BufferError("The returned post did not match this request.")
    row["post_id"] = post["id"]
    row["status"] = post["status"] if post.get("schedulingType") == "automatic" else "check_buffer"
    link = post.get("externalLink") or ""
    host = urlsplit(link).hostname or ""
    domain = row["network"] + ".com"
    row["url"] = (
        link if urlsplit(link).scheme == "https" and (host == domain or host.endswith("." + domain)) else ""
    )
    save(row)
    return row


@app.post("/api/send")
def send(post: Send):
    # Serialize channel changes and sends. Commit a durable intent BEFORE a remote create.
    with LOCK:
        key = get_key()
        ch, content, row = prepare(post, discover(key))
        if not hmac.compare_digest(post.approval, row.pop("approval")):
            raise HTTPException(409, "The account or post changed. Review it again.")
        kind = MEDIA[post.asset]
        row.update(run=post.run, channel=ch["id"], created=time.time(), status="unconfirmed")
        try:
            with buffer.connect(key) as client:
                upload_id = None
                if kind != "text":
                    filename = post.asset + (".mp4" if kind == "video" else ".png")
                    upload_id = buffer.upload(client, ch["org"], filename, content)
                reserve(row)
                try:
                    result = buffer.create(client, ch, kind, post.caption, upload_id, post.mode == "draft")
                except buffer.Rejected as exc:
                    row["status"] = "rejected"
                    save(row)
                    raise HTTPException(422, str(exc)) from exc
                except (buffer.BufferError, KeyError, TypeError, ValueError, AttributeError):
                    return row
                try:
                    return update_receipt(row, result)
                except (buffer.BufferError, KeyError, TypeError, ValueError, AttributeError):
                    return row
        except buffer.BufferError as exc:
            raise HTTPException(502, "Upload failed. No post was created. " + str(exc)) from exc


@app.post("/api/deliveries/{fingerprint}/refresh")
def refresh(fingerprint: str):
    with LOCK:
        row = find(fingerprint)
        if not row or not row.get("post_id"):
            raise HTTPException(409, "Check this request directly in Buffer.")
        try:
            with buffer.connect(get_key()) as client:
                return update_receipt(row, buffer.status(client, row["post_id"]))
        except (buffer.BufferError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(
                502, "Unable to verify this delivery. Check Buffer before posting again."
            ) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8142, access_log=False)
