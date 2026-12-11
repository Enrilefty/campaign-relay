"""Launch or reopen the editor on the same machine."""

import threading
import time
import webbrowser

import httpx
import uvicorn

from setup_model import install

URL = "http://127.0.0.1:8140"


def ready():
    try:
        response = httpx.get(URL + "/api/campaign", timeout=1, trust_env=False)
        return "film" in response.json().get("assets", {})
    except (httpx.HTTPError, ValueError):
        return False


def open_when_ready():
    for _ in range(60):
        if ready():
            webbrowser.open(URL)
            return
        time.sleep(0.5)


if __name__ == "__main__":
    if ready():
        webbrowser.open(URL)
    else:
        install()
        threading.Thread(target=open_when_ready, daemon=True).start()
        uvicorn.run("server:app", host="127.0.0.1", port=8140, access_log=False)
