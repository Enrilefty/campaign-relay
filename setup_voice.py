"""Optional one-time installation for the live campaign generator."""

import hashlib
import os
import subprocess
import venv
from pathlib import Path
from urllib.request import urlopen

from campaign_generator import VOICE_PY
from settings import DATA

WEIGHTS = {
    "kokoro.onnx": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
        "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    ),
    "voices.bin": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
}


def install():
    if not VOICE_PY.is_file():
        venv.create(DATA / "voice", with_pip=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPENAI_", "DAPR_"))}
    ready = subprocess.run(
        [
            str(VOICE_PY),
            "-c",
            "from importlib.metadata import version; assert version('kokoro-onnx')=='0.6.1' and version('espeakng-loader')=='0.2.4'",
        ],
        env=env,
        check=False,
        capture_output=True,
    )
    if ready.returncode:
        subprocess.run([str(VOICE_PY), "-m", "ensurepip"], check=True, env=env)
        subprocess.run(
            [str(VOICE_PY), "-m", "pip", "install", "kokoro-onnx==0.6.1", "espeakng-loader==0.2.4"],
            check=True,
            env=env,
        )
    for name, (url, sha) in WEIGHTS.items():
        target = DATA / name
        if target.is_file() and checksum(target) == sha:
            continue
        tmp = target.with_suffix(".download")
        with urlopen(url, timeout=120) as response, tmp.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                out.write(chunk)
        if checksum(tmp) != sha:
            raise RuntimeError("Unexpected checksum for " + name)
        tmp.replace(target)


def checksum(target: Path):
    with target.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


if __name__ == "__main__":
    install()
