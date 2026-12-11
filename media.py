"""Rebuild exports from immutable campaign sources. No cut is applied in place."""

import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from settings import DATA, ROOT

SOURCE = ROOT / "campaign"
SCRIPTS = json.loads((SOURCE / "source.json").read_text(encoding="utf8"))
ORIGINAL = DATA / "source-v2"
FPS = 30
RATE = 24000
EXTRA = {
    "story": ("Story ad", "Image", "png"),
    "wide": ("Web banner", "Image", "png"),
    "print": ("Print poster", "Image", "png"),
    "square": ("Social tile", "Image", "png"),
    "cover": ("Profile cover", "Image", "png"),
    "display": ("Display ad", "Image", "png"),
}
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
CATALOG = {
    "film": ("Launch film", "Video", "mp4"),
    "spot": ("In Orbit · Sponsor read", "Audio", "wav"),
    "poster": ("Instagram creative", "Image", "png"),
    "site": ("Landing page", "Web", "html"),
    "email": ("Integrations email", "Email", "html"),
    "post": ("LinkedIn announcement", "Post", "txt"),
    "late": ("Partner ad", "Image", "png"),
}
BRIEF = "Remove every claim that Glide makes teams 10× more productive."
COPY = {
    "poster": ["900% more productive."],
    "site": [
        "A week of work in half a day.",
        "Bring projects, conversations and decisions into one shared space.",
        "A home for the brief",
        "Keep the project conversation next to the decisions it shaped. A teammate joining the project can start with the brief.",
        "From draft to handoff",
        "Planning a launch? Put the creative brief, feedback and final decision together so the next person can pick up the thread.",
        "Where should I start?",
        "Choose a project you have in flight. Add its brief, then bring in the people making the next decision.",
        "What belongs in the brief?",
        "Describe the audience, what you’re making and how you’ll know it’s ready. Keep open questions close by.",
    ],
    "post": [
        "Imagine getting ten hours of work done in one.",
        "Introducing Glide, a shared workspace for teams that make things together.",
    ],
    "email": [
        "10 integrations. One workspace.",
        "Connect the tools you already use, from your calendar to your team chat.",
        "A design review starts with a calendar invite, continues in chat and ends with a decision. Bring those tools together in Glide.",
        "Start with the calendar you check every morning. Pick a review and gather the open questions before it starts.",
        "After the review, bring the answer from your team chat into the project. The next person can see why the design changed.",
    ],
    "late": ["Ten times the output."],
}
REPLACEMENTS = {
    "poster": "More room to create.",
    "late": "Make space for ideas.",
    "site": "Find your flow.",
    "email": "Bring your tools together.",
    "post": "Meet your new workspace.",
}
for key, script in SCRIPTS.items():
    COPY[key] = [
        " ".join([line.get("headline", ""), line["say"]]).strip() for line in script
    ]


def seconds(section, folder=SOURCE):
    with wave.open(str(folder / section), "rb") as source:
        return math.ceil(source.getnframes() * FPS / source.getframerate()) / FPS


DURATIONS = {
    key: [seconds(f"{key}{n}.wav") for n in range(len(rows))]
    for key, rows in SCRIPTS.items()
}


def originals(edition=None):
    if not edition:
        return ORIGINAL
    if not re.fullmatch(r"gen-[0-9a-f]{12}", edition["id"]):
        raise ValueError("Invalid campaign ID.")
    return DATA / "campaigns" / edition["id"]


def load_edition(key):
    if not key:
        return None
    return json.loads(
        (originals({"id": key}) / "campaign.json").read_text(encoding="utf8")
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ffmpeg(*args):
    result = subprocess.run(
        [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
        capture_output=True,
        check=False,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf8", "replace")[-480:])


def typeface(size, weight=650):
    font = ImageFont.truetype(str(SOURCE / "Inter.ttf"), size)
    axes = font.get_variation_axes()
    font.set_variation_by_axes(
        [weight if a["name"] == b"Weight" else a["maximum"] for a in axes]
    )
    return font


def layer(path, size, title, mode):
    """Draw a transparent brand template independent of the campaign photos."""
    w, h = size
    canvas = Image.new("RGBA", size)
    pen = ImageDraw.Draw(canvas)
    ink = "#121321" if mode == "poster" else "white"
    m = int(w * 0.059)
    top = int(h * 0.07)
    scale = w / 1200
    for i in range(3):
        x = m + int(12 * scale * i)
        pen.polygon(
            [
                (x, top + 29 * scale),
                (x + 13 * scale, top),
                (x + 22 * scale, top),
                (x + 9 * scale, top + 29 * scale),
            ],
            fill=ink,
        )
    pen.text(
        (m + 52 * scale, top - 3 * scale),
        "Glide",
        fill=ink,
        font=typeface(round(38 * scale), 760),
        anchor="lt",
    )
    if mode == "poster":
        width = w * 0.89
        lines = [title]
        if len(title) > 17:
            words = title.rstrip().split()
            split = (
                min(
                    range(1, len(words)),
                    key=lambda i: abs(
                        len(" ".join(words[:i])) - len(" ".join(words[i:]))
                    ),
                )
                if len(words) > 1
                else 0
            )
            if split:
                lines = [" ".join(words[:split]), " ".join(words[split:])]
        font_size = int(w * 0.112)
        while (
            font_size > 18
            and max(
                pen.textlength(line, font=typeface(font_size, 700)) for line in lines
            )
            > width
        ):
            font_size -= 3
        for i, line in enumerate(lines):
            pen.text(
                (m, h * 0.156 + i * font_size * 0.95),
                line,
                font=typeface(font_size, 700),
                fill=ink,
                anchor="lt",
            )
    elif mode == "speed":
        size = 155
        while size > 32 and pen.textlength(title, font=typeface(size, 720)) > w * 0.88:
            size -= 4
        pen.text(
            (w / 2, h * 0.52),
            title,
            anchor="mm",
            font=typeface(size, 720),
            fill="white",
        )
    else:
        y = h * 0.40
        words = title.split()
        cut = {"Room": 1, "One": 2, "Find": 2}.get(words[0], 1)
        for i, line in enumerate((" ".join(words[:cut]), " ".join(words[cut:]))):
            pen.text(
                (m, y + i * 90), line, anchor="lt", fill=ink, font=typeface(94, 670)
            )
    canvas.save(path)


def poster(path, headline):
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        design = Path(temp) / "type.png"
        layer(design, (1080, 1080), headline, "poster")
        ffmpeg(
            "-i",
            SOURCE / "canopy.png",
            "-i",
            design,
            "-filter_complex",
            "[0:v]scale=1080:1080[base];[base][1:v]overlay=format=rgb",
            "-frames:v",
            "1",
            path,
        )


def audio(key, indices, path, edition=None):
    folder = originals(edition) if edition else SOURCE
    durations = edition["times"] if edition else DURATIONS
    sections = []
    for i in indices:
        with wave.open(str(folder / f"{key}{i}.wav"), "rb") as track:
            assert track.getframerate() == RATE and track.getnchannels() == 1
            data = np.frombuffer(track.readframes(track.getnframes()), dtype="<i2")
            frames = round(durations[key][i] * RATE)
            sections.append(np.pad(data, (0, frames - len(data))))
    voice = np.concatenate(sections).astype(float)
    if key == "film":
        # A quiet, original synth bed runs continuously across speech edits.
        t = np.arange(len(voice)) / RATE
        beat = t % 0.5
        notes = np.array([220, 330, 440, 554.37, 493.88, 440, 329.63, 277.18])
        base = 110
        if edition and edition.get("brand"):
            seed = int(hashlib.sha256(edition["brand"].encode()).hexdigest()[:6], 16)
            base = 98 * 2 ** ((seed % 7) / 12)
            notes = base * 2 ** (
                np.roll(np.array([12, 19, 26, 21, 24, 19, 16, 26]), seed % 8) / 12
            )
        arp = np.sin(2 * np.pi * notes[(t * 2).astype(int) % 8] * beat)
        voice += 1500 * arp * np.exp(-6 * beat) * np.minimum(beat * 90, 1)
        voice += 610 * np.sin(2 * np.pi * base * t) + 440 * np.sin(
            2 * np.pi * base * 1.4983 * t
        )
        voice *= np.minimum(1, np.minimum(t * 5, (t[-1] - t) * 3))
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes(np.clip(voice, -32767, 32767).astype("<i2").tobytes())


def film(path, indices, edition=None):
    scripts = edition["scripts"] if edition else SCRIPTS
    durations = edition["times"] if edition else DURATIONS
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder)
        audio("film", indices, temp / "mix.wav", edition)
        args, filters = [], []
        for n, i in enumerate(indices):
            scene = scripts["film"][i]
            style = scene["scene"]
            source = SOURCE / ("canopy.png" if style == "canopy" else "dive.png")
            overlay = temp / f"text{i}.png"
            if edition and edition.get("brand"):
                from brand_render import scene_layers

                left, split = scene_layers(overlay, scene, edition)
                frames = round(durations["film"][i] * FPS)
                args.extend(["-i", originals(edition) / "hero.jpg", "-i", overlay])
                side = 1280 - split
                panel = 0 if left else split
                shift = 1 if left else -1
                zoom = "1.15-on*.00075" if i % 2 else "1+on*.001"
                filters.append(
                    f"[{2 * n}:v]scale=2048:2048,zoompan=z='{zoom}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s=720x720:fps=30,"
                    f"scale={side}:720:force_original_aspect_ratio=increase,crop={side}:720,setsar=1,pad=1280:720:{panel}:0[bg{n}];"
                    f"[bg{n}][{2 * n + 1}:v]overlay=x='{shift}*28*max(0,1-t*4)':y=0,format=yuv420p,"
                    f"fade=t=in:d=0.14,fade=t=out:st={max(0, frames / FPS - 0.14)}:d=0.14,setsar=1[v{n}]"
                )
                continue
            layer(overlay, (1280, 720), scene["headline"], style)
            frames = round(durations["film"][i] * FPS)
            args.extend(["-i", source, "-i", overlay])
            tint = ".56" if style in ["canopy", "speed"] else ".13"
            filters.append(
                f"[{2 * n}:v]scale=2560:1440:force_original_aspect_ratio=increase,crop=2560:1440,"
                f"zoompan=z='1+on*0.0009':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s=1280x720:fps=30,"
                f"drawbox=color=0x111039@{tint}:t=fill[bg{n}];"
                f"[bg{n}][{2 * n + 1}:v]overlay=0:0,format=yuv420p,setsar=1[v{n}]"
            )
        filters.append(
            "".join(f"[v{n}]" for n in range(len(indices)))
            + f"concat=n={len(indices)}:v=1:a=0[out]"
        )
        ffmpeg(
            *args,
            "-i",
            temp / "mix.wav",
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[out]",
            "-map",
            f"{2 * len(indices)}:a",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            path,
        )


def render(asset, original, omit, replacement, path, edition=None):
    keep = [i for i in range(len(original)) if i not in omit]
    parts = [original[i] for i in keep]
    if not keep and asset in SCRIPTS:
        raise ValueError(
            "The entire recording was flagged. Select at least one section to keep."
        )
    if asset == "film":
        film(path, keep, edition)
    elif asset == "spot":
        audio(asset, keep, path, edition)
    elif edition and edition.get("brand") and asset in {"poster", "late", *EXTRA}:
        from brand_render import creative

        parts = [replacement if omit else original[0]]
        creative(path, asset, parts[0], edition)
    elif asset in {"poster", "late"}:
        parts = [replacement if omit else original[0]]
        poster(path, parts[0])
    else:
        if 0 in omit:
            parts.insert(0, replacement)
        if asset == "post":
            path.write_text("\n\n".join(parts), encoding="utf8")
        else:
            from brand_render import document

            slots = [
                value if i in keep else replacement if i == 0 else ""
                for i, value in enumerate(original)
            ]
            document(path, asset, slots, edition)
    return parts


def original_path(key, edition=None):
    return originals(edition) / f"{key}.{(CATALOG | EXTRA)[key][2]}"


def asset_name(key, edition=None):
    if edition and edition.get("brand"):
        if key == "spot":
            return "Sponsor read"
        if key == "email":
            return "Feature email"
    return (CATALOG | EXTRA)[key][0]


def prepare(edition=None):
    folder = originals(edition)
    folder.mkdir(exist_ok=True)
    copy = edition["copy"] if edition else COPY
    for key in CATALOG:
        dest = original_path(key, edition)
        if dest.exists():
            continue
        tmp = dest.with_stem(uuid.uuid4().hex)
        render(key, copy[key], [], "", tmp, edition)
        os.replace(tmp, dest)
    film_previews(edition)


def film_previews(edition):
    folder = originals(edition)
    times = edition["times"] if edition else DURATIONS
    for idx in range(len(SCRIPTS["film"])):
        cover = folder / f"cover{idx}.jpg"
        if not cover.exists():
            ffmpeg(
                "-ss",
                str(sum(times["film"][:idx]) + 0.25),
                "-i",
                original_path("film", edition),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                cover,
            )
    if not (folder / "soundtrack.wav").exists():
        ffmpeg(
            "-i",
            original_path("film", edition),
            "-vn",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            folder / "soundtrack.wav",
        )


if __name__ == "__main__":
    prepare()
