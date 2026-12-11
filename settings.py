"""Local-only credentials and storage for the editor and its worker."""

import json
import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("OTR_DATA") or Path(os.getenv("LOCALAPPDATA", Path.home())) / "OffTheRecord")
DATA.mkdir(parents=True, exist_ok=True)
load_dotenv(ROOT / ".env.local")
load_dotenv(ROOT / ".env")
CONFIG = DATA / "diagrid.config"
DAPR_FIELDS = ["DAPR_APP_ID", "DAPR_HTTP_ENDPOINT", "DAPR_GRPC_ENDPOINT", "DAPR_API_TOKEN"]


def read_credentials():
    if all(os.getenv(k) for k in DAPR_FIELDS):
        return {k: os.environ[k] for k in DAPR_FIELDS}
    if not CONFIG.exists():
        return {}
    content = CONFIG.read_bytes()
    if os.name == "nt":
        import win32crypt

        content = win32crypt.CryptUnprotectData(content, None, None, None, 0)[1]
    return json.loads(content)


def save_credentials(data):
    raw = json.dumps(data).encode()
    if os.name == "nt":
        import win32crypt

        raw = win32crypt.CryptProtectData(raw, "Campaign Relay", None, None, None, 0)
    tmp = CONFIG.with_suffix(".new")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_TRUNC | os.O_CREAT, 0o600), "wb") as handle:
        handle.write(raw)
    tmp.replace(CONFIG)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method != "GET" and (
        request.headers.get("X-OTR") != "1"
        or (origin and origin != f"{request.url.scheme}://{request.headers.get('host')}")
    ):
        return JSONResponse({"detail": "Open the editor on this machine."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/connect", response_class=HTMLResponse)
def connect():
    return (ROOT / "web/connect.html").read_text(encoding="utf8")


@app.post("/api/diagrid")
async def diagrid(request: Request):
    values = await request.json()
    data = {k: str(values.get(k, "")).strip() for k in DAPR_FIELDS}
    if not all(data.values()) or any("\n" in v or "\r" in v for v in data.values()):
        raise HTTPException(422, "Complete all four Diagrid fields.")
    for field in DAPR_FIELDS[1:3]:
        url = urlparse(data[field])
        if url.scheme not in {"https", "grpcs"} or not (url.hostname or "").endswith(".diagrid.io"):
            raise HTTPException(422, "Use the HTTPS project URLs from Diagrid.")
    save_credentials(data)
    return {"saved": True}
