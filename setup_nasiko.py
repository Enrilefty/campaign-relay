"""Build the official Nasiko server plus observability stack locally. No cloud deployment."""

import base64
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

from settings import DATA

REV = "380e7a8296410cf4e31a5a77a2c72fac9573da7f"
DEST = DATA / "nasiko"
COMPOSE = ["docker", "compose", "-p", "otr-nasiko", "-f", "otr.yml"]
if sys.argv[1:] == ["stop"]:
    subprocess.run([*COMPOSE, "stop"], cwd=DEST, check=True)
    sys.exit()
if not DEST.exists():
    DEST.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=DEST, check=True)
    subprocess.run(
        ["git", "fetch", "--depth", "1", "https://github.com/Nasiko-Labs/nasiko.git", REV],
        cwd=DEST,
        check=True,
    )
    subprocess.run(["git", "checkout", "--detach", REV], cwd=DEST, check=True)
os.chdir(DEST)
if subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != REV:
    raise RuntimeError("Use a fresh OTR_DATA directory for this pinned version of Nasiko.")


def change(data, key, value):
    return re.sub("^" + key + "=.*", key + "=" + value, data, flags=re.MULTILINE)


if not Path(".env").exists():
    env = Path(".env.example").read_text(encoding="utf8")
    for key in ["JWT_SECRET", "AGENT_JWT_SECRET", "ADMIN_PASSWORD"]:
        env = change(env, key, secrets.token_hex(26))
    env = change(env, "SECRETS_ENCRYPTION_KEY", base64.b64encode(secrets.token_bytes(32)).decode())
    Path(".env").write_text(change(env, "OPENAI_API_KEY", ""), encoding="utf8")
base = Path("docker-compose.yml").read_text(encoding="utf8")
base = re.sub(
    '    ports:\n      - "[0-9:]+?"\n(      - "[0-9:]+?"\n)?',
    lambda m: "".join(
        '    ports:\n      - "127.0.0.1:' + p + '"\n'
        for t, p in [("8080:8080", "8181:8080"), ("4318:4318", "14318:4318"), ("3200:3200", "13200:3200")]
        if t in m[0]
    ),
    base,
)
base = (
    base.replace("    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock\n", "")
    .replace("name: nasiko", "name: otr-nasiko")
    .replace("DOCKER_AGENT_NETWORK: nasiko", "DOCKER_AGENT_NETWORK: otr-nasiko")
    .replace("server/Dockerfile", "server/OTR.Dockerfile")
    # The app runs on Diagrid. Use only Nasiko observability and disable deployment via Docker socket.
    .replace("      TEMPO_URL:", "      AGENT_RUNTIME: simulated\n      TEMPO_URL:")
)
Path("otr.yml").write_text(base, encoding="utf8")
recipe = (
    Path("server/Dockerfile")
    .read_text(encoding="utf8")
    .replace("cargo build --release", "CARGO_PROFILE_DEV_DEBUG=0 CARGO_INCREMENTAL=0 cargo build -j 8")
    .replace("target/release/nasiko-server", "target/debug/nasiko-server")
)
Path("server/OTR.Dockerfile").write_text(recipe, encoding="utf8")
if "docker.sock" in base or any(
    "127.0.0.1" not in line for line in base.splitlines() if re.match(r'\s+- "\d.*:\d+"', line)
):
    raise RuntimeError("Unexpected port or volume in the local compose file.")
subprocess.run([*COMPOSE, "up", "-d"], check=True)
