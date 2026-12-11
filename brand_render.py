"""Compositions for product launches. Keep all claims in independently removable layers."""

import base64
import html
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from media import originals, typeface

SHAPES = {
    "poster": (1080, 1080),
    "late": (1080, 1080),
    "story": (900, 1600),
    "wide": (1440, 640),
    "print": (1000, 1300),
    "square": (1080, 1080),
    "cover": (1600, 600),
    "display": (1200, 1000),
}
LAYOUTS = ("editorial", "marquee", "gallery")


def textblock(draw, box, text, color, maxsize, weight=745, center=False):
    x, y, w, h = box
    for size in range(int(maxsize), 8, -3):
        font = typeface(size, weight)
        lines = []
        for word in text.split():
            if lines and draw.textlength(lines[-1] + " " + word, font=font) <= w:
                lines[-1] += " " + word
            else:
                lines.append(word)
        if len(lines) * size * 1.07 <= h and all(
            draw.textlength(s, font=font) <= w for s in lines
        ):
            break
    top = y + (h - len(lines) * size * 1.07) / 2 + size * 0.07
    for i, line in enumerate(lines):
        draw.text(
            (x + w / 2 if center else x, top + i * size * 1.07),
            line,
            anchor="mt" if center else "lt",
            fill=color,
            font=font,
        )


def wordmark(d, brand, x, y, scale, ink, maxw):
    r = scale * 0.42
    for dx, dy in [(0, 0), (r * 1.09, 0), (0, r * 1.09)]:
        d.ellipse((x + dx, y + dy, x + dx + r, y + dy + r), fill=ink)
    textblock(
        d,
        (x + scale * 1.22, y - scale * 0.18, maxw - scale * 1.25, scale * 1.52),
        brand,
        ink,
        scale,
        760,
    )


def creative(path, key, title, ed):
    w, h = SHAPES[key]
    m = round(min(w, h) * 0.057)
    bg, dark, paper = ed["colors"]
    layout = (LAYOUTS.index(ed["layout"]) + list(SHAPES).index(key)) % 3
    image = Image.new("RGB", (w, h), [paper, dark, bg][layout])
    d = ImageDraw.Draw(image)
    ink = paper if layout == 1 else dark
    reverse = layout == 1
    wide = w > h * 1.15
    if wide:
        photo = (w - h, 0, w, h) if not reverse else (0, 0, h, h)
        region = (m + (h if reverse else 0), m, w - h - 2 * m, h - 2 * m)
    elif layout == 0:
        photo = (0, int(h * 0.385), w, h)
        region = (m, m, w - 2 * m, photo[1] - m * 1.4)
    elif layout == 1:
        photo = (m, m, w - m, int(h * 0.65))
        region = (m, photo[3] + m * 0.7, w - 2 * m, h - photo[3] - m * 1.55)
    else:
        photo = (m, int(h * 0.125), w - m, int(h * 0.706))
        region = (m, photo[3] + m * 0.5, w - 2 * m, h - photo[3] - m * 1.06)
    x, y, rw, rh = region
    with Image.open(originals(ed) / "hero.jpg") as im:
        shot = ImageOps.fit(
            im,
            (photo[2] - photo[0], photo[3] - photo[1]),
            method=Image.Resampling.LANCZOS,
        )
    image.paste(shot, (photo[0], photo[1]))
    if not wide and layout == 2:
        wordmark(d, ed["brand"], m, h * 0.045, m * 0.7, ink, w * 0.7)
        d.line((w - m * 2.4, h * 0.063, w - m, h * 0.063), fill=dark, width=5)
        textblock(d, region, title, ink, min(w, h) * 0.098, 760, True)
    else:
        wordmark(d, ed["brand"], x, y, m * 0.64, ink, rw)
        textblock(
            d, (x, y + m * 0.97, rw, rh - m * 0.94), title, ink, min(w, h) * 0.102
        )
    image.save(path)


def scene_layers(overlay, scene, ed):
    """An opaque type panel over a moving, full-frame photo."""
    accent, dark, paper = ed["colors"]
    mode = scene["scene"]
    flip = (mode in ("detail", "end")) != (ed["layout"] == "marquee")
    bg, ink = {
        "intro": (dark, paper),
        "claim": (accent, dark),
        "detail": (paper, dark),
        "end": (dark, accent),
    }[mode]
    split = {"editorial": 604, "marquee": 520, "gallery": 570}[ed["layout"]]
    photo_left = flip
    left = 1280 - split if photo_left else 0
    # Widen the outside edge so the panel can slide in while covering the frame.
    img = Image.new("RGBA", (1280, 720))
    d = ImageDraw.Draw(img)
    d.rectangle((left, 0, left + split, 720), fill=bg)
    x = left + 48
    if mode == "intro":
        textblock(d, (x, 45, split - 96, 42), ed["product"].upper(), ink, 23, 560)
    else:
        wordmark(d, ed["brand"], x, 49, 28, ink, split - 96)
    d.line((x, 115, left + split - 48, 115), fill=ink, width=2)
    textblock(d, (x, 150, split - 96, 405), scene["headline"], ink, 108, 755)
    for i in range(7):
        r = 12 + 4 * i
        d.ellipse(
            (x + i * 36, 641 - r / 2, x + i * 36 + r, 641 + r / 2), outline=ink, width=3
        )
    img.save(overlay)
    return photo_left, split


# The browser preview and the download both use these self-contained documents.
# Fixed slots keep omissions from moving, e.g. a deleted FAQ into the hero.
BASE_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 "Segoe UI",system-ui,sans-serif;overflow-wrap:anywhere}
h1,h2,h3,p{margin:0}h1,h2,h3,.logo{font-weight:700;line-height:1.04;letter-spacing:-.053em;text-wrap:balance}
p{max-width:54ch;text-wrap:pretty}
a{color:inherit;text-decoration:none}
a:hover{text-decoration:underline;text-underline-offset:4px}
img{display:block;width:100%;object-fit:cover}
.sr{position:absolute;height:1px;width:1px;overflow:hidden;clip-path:inset(100%)}
.logo{display:inline-flex;align-items:center;gap:9px;font-size:24px}
.logo:before{content:"";width:8px;height:8px;background:currentColor;border-radius:100%;
box-shadow:9px 0,0 9px;margin:0 9px 9px 0;flex-shrink:0}
.kicker{font-size:11px;font-weight:700;letter-spacing:.13em;text-transform:uppercase;line-height:1.4}
.cta{display:inline-flex;gap:16px;align-items:center;padding:13px 20px;font-size:14px;font-weight:650;
border-radius:40px;background:var(--ink);color:var(--paper)}
.cta:hover{color:var(--accent);text-decoration:none}
a:focus-visible,summary:focus-visible{outline:3px solid currentColor;outline-offset:4px}
"""
SITE_STYLE = """
.shell{max-width:1520px;margin:auto;background:var(--paper)}
header,footer,nav{display:flex;align-items:center;justify-content:space-between;gap:18px}
header,footer{padding:22px 5%}
nav{font-size:14px;font-weight:600;gap:clamp(16px,3vw,44px)}
header .logo{font-size:clamp(21px,3vw,32px)}
.hero,.spread,.answers{display:grid;grid-template-columns:1fr 1fr;align-items:center}
.hero{background:var(--accent)}
.hero>div{padding:12% 10%}
h1{font-size:clamp(40px,6vw,92px);line-height:.98}
.hero p{font-size:clamp(16px,1.8vw,22px);line-height:1.42;margin-top:22px}
.hero .cta{margin-top:30px}
.hero img{height:100%;aspect-ratio:1;min-height:0}
.marquee .hero figure{order:-1}
.gallery .hero img{padding:6%;border-radius:50% 50% 0 0}
.spread,.answers{gap:7%;padding:8% 6%;align-items:start}
.spread article{border-top:1px solid;padding-top:18px}
.spread .kicker{display:flex;align-items:center;justify-content:space-between}
.spread .kicker span{background:var(--ink);color:var(--paper);border-radius:50%;width:34px;line-height:34px;text-align:center;letter-spacing:0}
h2{font-size:clamp(30px,4vw,60px)}
article h2{margin:30px 0 16px}
article p,.answers p{font-size:clamp(16px,1.6vw,20px)}
.solo{grid-template-columns:1fr}
.answers{background:var(--ink);color:var(--paper);grid-template-columns:3fr 4fr}
.answers h2{color:var(--accent)}
details{border-top:1px solid #ffffff50}
details:last-child{border-bottom:1px solid #ffffff50}
summary{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:18px 0;cursor:pointer;
font-size:clamp(17px,2vw,24px);font-weight:600;line-height:1.3;letter-spacing:-.02em}
summary::after{content:"+";font-size:1.2em;color:var(--accent)}
details[open] summary::after{content:"−"}
details p{padding:0 0 22px}
footer{padding-block:32px}footer a{font-size:14px;font-weight:600}
@media(max-width:700px){
 header{padding:17px 6%}nav{gap:14px;font-size:13px}.hero,.spread,.answers{grid-template-columns:1fr}
 .hero>div{padding:10% 6%}.hero .cta{margin-top:20px}.hero p{margin-top:16px}
 .hero img{aspect-ratio:1.25;height:auto}.marquee .hero figure{order:0}
 .spread,.answers{gap:36px;padding:12% 6%}article h2{margin:20px 0 10px}
}
@media(max-width:360px){nav a:first-child:not(:only-child){display:none}}
"""
MAIL_STYLE = """
body{padding:4% 0}
.letter{max-width:608px;margin:auto;background:white}
.envelope{padding:20px 7%;font-size:14px;border-bottom:1px solid #15152324}
.envelope div{display:grid;grid-template-columns:68px 1fr;gap:8px;line-height:1.5}
.envelope span{opacity:.72}.envelope b{font-weight:600}
header{padding:28px 7% 22px;display:flex;justify-content:space-between;gap:16px;align-items:center}
header .kicker{font-size:10px;text-align:right}
.lead{padding:4% 7% 7%}h1{font-size:clamp(36px,8vw,54px);line-height:1}
.lead p{margin-top:14px;font-size:18px;line-height:1.45}
img{aspect-ratio:1.75;object-position:center 53%}
.copy{padding:7%;font-size:17px;line-height:1.62}
.copy p+p,.copy .cta{margin-top:18px}
aside{background:var(--accent);padding:7%;margin:0 7%;border-radius:12px}
aside h2{font-size:26px;margin-bottom:12px}
aside p+p{margin-top:14px}
footer{padding:32px 7%}footer p{font-size:15px}
footer a{font-size:13px;text-decoration:underline;text-underline-offset:3px}
.sign{font-weight:650;margin:4px 0 24px}
@media(max-width:500px){body{padding:0}header{padding-top:22px}.envelope{padding-block:16px}}
"""


def paragraph(line):
    return f"<p>{line}</p>" if line else ""


def landing_page(brand, photo, lines):
    title, intro, feature, detail, use, story, q1, a1, q2, a2 = (lines + [""] * 10)[:10]
    sections = []
    for label, heading, body in (("Design", feature, detail), ("In use", use, story)):
        if body:
            sections.append(
                f'<article><div class="kicker">{label}<span>0{len(sections) + 1}</span></div>'
                f"<h2>{heading or label}</h2>{paragraph(body)}</article>"
            )
    faqs = [
        f"<details{' open' if not i else ''}><summary>{q}</summary>{paragraph(a)}</details>"
        for i, (q, a) in enumerate(((q1, a1), (q2, a2)))
        if q and a
    ]
    details = '<a href="#details">Details</a>' if sections else ""
    questions = '<a href="#questions">FAQ</a>' if faqs else ""
    dest = "details" if sections else "questions" if faqs else "photo"
    cta = (
        "Explore the details"
        if sections
        else "Quick answers"
        if faqs
        else "See the design"
    )
    blocks = ""
    if sections:
        blocks += f'<section id="details" class="spread{" solo" if len(sections) == 1 else ""}">{"".join(sections)}</section>'
    if faqs:
        blocks += f'<section id="questions" class="answers"><h2>Quick answers</h2><div>{"".join(faqs)}</div></section>'
    return f"""
<div class="shell" id="top">
<header><a class="logo" href="#top">{brand}</a><nav>{details}{questions}</nav></header>
<main><section class="hero"><div><h1>{title}</h1>{paragraph(intro)}
<a class="cta" href="#{dest}">{cta} <span aria-hidden="true">↓</span></a></div>
<figure id="photo" style="margin:0;align-self:stretch">{photo}</figure></section>
{blocks}</main>
<footer><span class="logo">{brand}</span><a href="#top">Back to top ↑</a></footer></div>"""


def feature_email(brand, photo, lines):
    subject, preview, story, tip, example = (lines + [""] * 5)[:5]
    action = ""
    feature = ""
    if tip or example:
        action = '<a class="cta" href="#ideas">See it in practice <span aria-hidden="true">↓</span></a>'
        feature = f'<aside id="ideas"><h2>Try this</h2>{paragraph(tip)}{paragraph(example)}</aside>'
    return f"""
<div class="letter" id="top">
<div class="envelope"><div><span>From</span><b>{brand}</b></div>
<div><span>Subject</span><b>{subject}</b></div></div>
<header><span class="logo">{brand}</span><span class="kicker">Feature spotlight</span></header>
<main><div class="lead"><h1>{subject}</h1>{paragraph(preview)}</div>
{photo}<div class="copy"><p>Hi there,</p>{paragraph(story)}{action}</div>{feature}</main>
<footer><p>Thanks for reading,</p><p class="sign">The {brand} team</p>
<a href="#top">Back to the email ↑</a></footer></div>"""


def document(path, asset, lines, ed):
    custom = bool(ed and ed.get("brand"))
    accent, ink, paper = ed["colors"] if custom else ("#bbbaff", "#19173e", "#f6f6ff")
    brand = html.escape(ed["brand"]) if custom else "Glide"
    layout = ed["layout"] if custom else "editorial"
    source = (
        originals(ed) / "hero.jpg"
        if custom
        else Path(__file__).parent / "campaign" / "canopy.png"
    )
    with Image.open(source) as src, io.BytesIO() as buf:
        src.thumbnail((1024, 1024))
        src.convert("RGB").save(buf, format="JPEG", quality=90)
        jpg = base64.b64encode(buf.getvalue()).decode()
    photo = f'<img src="data:image/jpeg;base64,{jpg}" alt="{brand}">'
    values = [html.escape(line) for line in lines]
    ismail = asset == "email"
    markup = (feature_email if ismail else landing_page)(brand, photo, values)
    path.write_text(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{brand} — {values[0]}</title><meta name="description" content="{values[1] if len(values) > 1 else ""}">
<style>:root{{--accent:{accent};--ink:{ink};--paper:{paper}}}
{BASE_STYLE}{MAIL_STYLE if ismail else SITE_STYLE}</style></head>
<body class="{layout}">{markup}</body></html>""",
        encoding="utf8",
    )
