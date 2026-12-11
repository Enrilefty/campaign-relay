"""Install the small, local model outside the repository, with pinned SHA-256 checks."""

import hashlib
from urllib.request import urlopen

from settings import DATA

BASE = "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/"
FILES = {
    "minilm.onnx": (
        "onnx/model_quantized.onnx",
        "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    ),
    "tokenizer.json": ("tokenizer.json", "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"),
}


def install():
    for name, (url, checksum) in FILES.items():
        dest = DATA / name
        if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == checksum:
            print(name, "verified")
            continue
        with urlopen(BASE + url, timeout=100) as response:
            content = response.read()
        if hashlib.sha256(content).hexdigest() != checksum:
            raise RuntimeError(name + " checksum mismatch.")
        temp = dest.with_suffix(".download")
        temp.write_bytes(content)
        temp.replace(dest)
        print(name, "installed")


if __name__ == "__main__":
    install()
