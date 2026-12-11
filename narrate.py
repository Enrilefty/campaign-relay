"""Voice rendering runs in its own lightweight environment, without API credentials."""

import json
import sys
import wave
from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro


def synthesize(root, folder):
    model = Kokoro(str(root / "kokoro.onnx"), str(root / "voices.bin"))
    scripts = json.loads((folder / "script.json").read_text(encoding="utf8"))
    for key, voice in (("film", "af_heart"), ("spot", "am_michael")):
        for i, part in enumerate(scripts[key]):
            dest = folder / f"{key}{i}.wav"
            if dest.exists():
                continue
            samples, rate = model.create(part["say"], voice=voice, speed=1.03)
            tmp = dest.with_suffix(".part")
            with wave.open(str(tmp), "wb") as audio:
                audio.setparams((1, 2, rate, 0, "NONE", ""))
                audio.writeframes(
                    np.clip(np.pad(samples, (300, 1400)) * 32767, -32768, 32767).astype("<i2").tobytes()
                )
            tmp.replace(dest)


if __name__ == "__main__":
    synthesize(Path(sys.argv[1]), Path(sys.argv[2]))
