"""Build the GitHub profile README and its artwork from the yousofselim.com design.

GitHub strips CSS and scripts, so the parts that carry the portfolio's look (the
hero card, the depth buttons and the work rows) are drawn as SVG: Parkinsans,
soft cards on a darker lip, dark primary buttons. Text is outlined glyph by glyph
so it renders the same everywhere. Three widths cover the README column:

  phone  320  up to 591px, and 768-879px where a sidebar squeezes the column
  mid    600  592-767px, and 880-1153px
  wide   846  1154px and up (846px is the README column from 1280px)

Everything else is plain Markdown, kept to one screen: research on how reviewers
read profiles (Nov 2026) says they skim for seconds, then open one or two repos.
The script writes README.md too, so copy, alt text and image names cannot drift.
"""
import base64
import hashlib
import io
import re
from functools import lru_cache
from html import escape
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
MEDIA = ROOT / "tools/profile-media"
FONT = ROOT / "tools/profile-fonts/Parkinsans-Variable.ttf"  # the portfolio's typeface

# Tokens from design/site.css. Cards use the page colour (--bg) on GitHub's
# white, with the site's lip underneath; dark mode uses --surface.
THEMES = {
    "light": dict(card="#F4F5F8", lip="#D3D7DE", ink="#0B0C0F", ink2="#464B54", ink3="#5F6570",
                  accent="#0B0C0F", on_accent="#FFFFFF", accent_lip="#5A5F69"),
    "dark": dict(card="#1C1F26", lip="#060709", ink="#F2F3F5", ink2="#B6BBC4", ink3="#848A94",
                 accent="#F2F3F5", on_accent="#0B0C0F", accent_lip="#9EA3AB"),
}
LIP = 4
TIERS = {"phone": 320, "mid": 600, "wide": 846}
# Where each width is NOT shown. These sources must not mention the colour
# scheme: GitHub's <themed-picture> rewrites every source that does when a
# signed-in visitor has picked a theme, which would erase the width condition.
HIDE = {
    "phone": "(min-width: 592px) and (max-width: 767px), (min-width: 880px)",
    "mid": "(max-width: 591px), (min-width: 768px) and (max-width: 879px), (min-width: 1154px)",
    "wide": "(max-width: 1153px)",
}

SITE = "https://yousofselim.com"
RESUME = f"{SITE}/Yousof-Selim-Resume.pdf"
EMAIL = "mailto:yousofselim2@gmail.com?subject=Software%20Engineering%20role"
LINKEDIN = "https://www.linkedin.com/in/ysf-slm/"

# Stroke icons from the portfolio: 24px grid, 1.6 stroke.
ICONS = {
    "doc": '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z"/><path d="M14 3v6h6M8 13h8m-8 4h5"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
    "linkedin": '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 10v7m0-10v.1M11 17v-7m0 3a3 3 0 0 1 6 0v4"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m3 7 9 6 9-6"/>',
    "arrow": '<path d="M5 12h14m-6-6 6 6-6 6"/>',
}

# Pill buttons: key -> (label, icon, primary, href, alt).
BUTTONS = {
    "resume": ("Résumé", "doc", True, RESUME, "Read my résumé (PDF)"),
    "portfolio": ("Portfolio", "globe", False, f"{SITE}/", "Visit my portfolio at yousofselim.com"),
    "linkedin": ("LinkedIn", "linkedin", False, LINKEDIN, "Connect on LinkedIn"),
    "email": ("Email", "mail", False, EMAIL, "Email me"),
}

# Selected work: one line each, the way the portfolio's work list reads.
PROJECTS = [
    dict(key="kalima", name="Kalima", status="Open source · v0.3.0",
         line="Offline dictation and meeting notes for Mac, Windows and Linux.",
         stack="Rust · Tauri · React · TypeScript", href=f"{SITE}/work/kalima/"),
    dict(key="bupples", name="Bupples", status="App Store · Google Play",
         line="Scan a receipt, tap who had what, settle up to the cent.",
         stack="Flutter · Firebase · Vertex AI", href=f"{SITE}/work/bupples/"),
    dict(key="tajweed", name="Tajweed", status="Web · 5,900+ users",
         line="Learn to recite the Quran, one short lesson at a time.",
         stack="Next.js · React · TypeScript", href=f"{SITE}/work/tajweed/"),
    dict(key="pulse", name="Pulse", status="Team project · live",
         line="A simulated city that runs on its own. Change it in plain English.",
         stack="TypeScript · React · three.js · Gemini", href=f"{SITE}/work/pulse/"),
    dict(key="planket", name="Planket", status="App Store · web",
         line="A shared calendar where friends see each other’s day.",
         stack="Next.js · Capacitor · Supabase", href=f"{SITE}/work/planket/"),
]

# --- Type -----------------------------------------------------------------

@lru_cache
def hb_face():
    font = TTFont(FONT)
    font.flavor = None  # HarfBuzz reads TrueType, not WOFF2
    data = io.BytesIO()
    font.save(data)
    return hb.Face(hb.Blob(data.getvalue()))


@lru_cache
def hb_font(weight):
    font = hb.Font(hb_face())
    font.set_variations({"wght": weight})
    return font


UPEM = TTFont(FONT)["head"].unitsPerEm
CAP = TTFont(FONT)["OS/2"].sCapHeight / UPEM  # cap height / em, from OS/2


def shape(value, weight):
    font = hb_font(weight)
    buf = hb.Buffer()
    buf.add_str(value)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"kern": True, "liga": True})
    for info in buf.glyph_infos:
        if info.codepoint == 0:
            raise ValueError(f"Missing glyph in {value!r}")
    return font, buf.glyph_infos, buf.glyph_positions


def measure(value, size, weight=400, track=0.0):
    _, infos, pos = shape(value, weight)
    return sum(p.x_advance for p in pos) * size / UPEM + track * size * len(infos)


def num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


GLYPHS = {}  # (weight, glyph id) -> path id, for the SVG being built
RIGHT = [0.0]  # rightmost text edge in the SVG being built


@lru_cache(maxsize=None)
def outline(weight, gid):
    pen = SVGPathPen(None, ntos=lambda v: num(round(v, 1)))
    hb_font(weight).draw_glyph_with_pen(gid, pen)
    return pen.getCommands()


def text(value, x, y, size, color, weight=400, track=0.0):
    """Shaped, kerned and outlined. Each glyph is defined once per SVG in font
    units and placed with <use>, which keeps files small. `track` is in em."""
    _, infos, pos = shape(value, weight)
    uses, ux = [], 0
    for info, p in zip(infos, pos):
        if outline(weight, info.codepoint):
            ref = GLYPHS.setdefault((weight, info.codepoint), f"g{len(GLYPHS):x}")
            dy = f' y="{p.y_offset}"' if p.y_offset else ""  # font units, y-up inside the flip
            uses.append(f'<use href="#{ref}" x="{num(ux + p.x_offset)}"{dy}/>')
        ux += p.x_advance + track * UPEM
    s = f"{size / UPEM:.5f}".rstrip("0")
    RIGHT[0] = max(RIGHT[0], x + ux * size / UPEM)
    return f'<g fill="{color}" transform="translate({num(x)} {num(y)}) scale({s} -{s})">{"".join(uses)}</g>'


def lines_for(tokens, joiner, size, weight, width, track):
    lines, current = [], []
    for token in tokens:
        if current and measure(joiner.join(current + [token]), size, weight, track) > width:
            lines.append(current)
            current = [token]
        else:
            current.append(token)
    return [joiner.join(line) for line in lines + [current]]


def wrap(value, size, weight, width, track=0.0, joiner=" "):
    """Greedy wrap, then balanced like CSS text-wrap: balance: the narrowest
    width that keeps the same number of lines. A list wraps between items."""
    tokens = value if isinstance(value, list) else value.split(" ")
    lines = lines_for(tokens, joiner, size, weight, width, track)
    if len(lines) > 1:
        lo, hi = width / 2, width
        for _ in range(14):
            mid = (lo + hi) / 2
            if len(lines_for(tokens, joiner, size, weight, mid, track)) > len(lines):
                lo = mid
            else:
                hi = mid
        lines = lines_for(tokens, joiner, size, weight, hi, track)
    return lines


# --- Drawing ----------------------------------------------------------------

def attrs(**kw):
    return "".join(f' {k.replace("_", "-")}="{num(v) if isinstance(v, float) else v}"' for k, v in kw.items() if v is not None)


def rect(x, y, w, h, r, **kw):
    return f"<rect{attrs(x=float(x), y=float(y), width=float(w), height=float(h), rx=float(r))}{attrs(**kw)}/>"


def icon(name, x, y, size, color):
    return (f'<g transform="translate({num(x)} {num(y)}) scale({num(size / 24)})" fill="none" stroke="{color}" '
            f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</g>')


@lru_cache
def media(name, width):
    """Embed a source image at 2x its drawn width (never larger than the source)."""
    img = Image.open(MEDIA / name)
    if img.width > width * 2:
        img = img.resize((round(width * 2), round(img.height * width * 2 / img.width)), Image.LANCZOS)
    data = io.BytesIO()
    img.save(data, "WEBP", quality=82, method=6)
    return "data:image/webp;base64," + base64.b64encode(data.getvalue()).decode()


CLIPS = [0]


def clip_id():
    CLIPS[0] += 1
    return f"c{CLIPS[0]}"


def image(name, x, y, w, h, r, align="xMidYMid slice"):
    cid = clip_id()
    return (f'<clipPath id="{cid}">{rect(x, y, w, h, r)}</clipPath>'
            f'<image{attrs(x=float(x), y=float(y), width=float(w), height=float(h))} preserveAspectRatio="{align}" '
            f'clip-path="url(#{cid})" href="{media(name, round(w))}"/>')


def svg(name, w, h, title, body):
    defs = "".join(f'<path id="{ref}" d="{outline(*key)}"/>' for key, ref in GLYPHS.items())
    if RIGHT[0] > w + .5:
        raise ValueError(f"{name}: text runs to {RIGHT[0]:.1f}px, past the {w}px edge")
    CLIPS[0], RIGHT[0] = 0, 0.0
    GLYPHS.clear()
    h = round(h)
    out = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
           f'role="img" aria-label="{escape(title)}"><title>{escape(title)}</title>'
           f'<defs>{defs}</defs>{"".join(body)}</svg>\n')
    (ASSETS / name).write_text(out)



# --- Components -------------------------------------------------------------

def card(x, y, w, h, r, t):
    """The site's soft card: a darker lip peeking out underneath."""
    return [rect(x, y + LIP, w, h, r, fill=t["lip"]), rect(x, y, w, h, r, fill=t["card"])]


def hero(theme, tier):
    """Centred, no portrait: GitHub shows the avatar right beside the README."""
    t, W = THEMES[theme], TIERS[tier]
    title = ("Yousof Selim, software engineer and product builder. I design, build and ship whole products. "
             "Expected August 2027. Subang Jaya, Malaysia.")
    pad, r = {"phone": (22, 22), "mid": (30, 24), "wide": (38, 28)}[tier]
    size, lh = {"phone": (29, 33), "mid": (38, 42), "wide": (46, 50)}[tier]
    kick = 14 if tier == "phone" else 16
    meta = 13.5 if tier == "phone" else 15
    tw = W - pad * 2
    mid = lambda v, sz, wt, tr=0.0: (W - measure(v, sz, wt, tr)) / 2
    body = []
    y = pad + kick * CAP + 2
    if tier == "phone":
        body.append(text("Yousof Selim", mid("Yousof Selim", kick, 700), y, kick, t["ink"], 700))
        y += kick + 8
        role = "Software engineer & product builder"
        body.append(text(role, mid(role, kick, 550), y, kick, t["ink2"], 550))
    else:
        name, role = "Yousof Selim", " · Software engineer & product builder"
        x = (W - measure(name, kick, 700) - measure(role, kick, 550)) / 2
        body += [text(name, x, y, kick, t["ink"], 700),
                 text(role, x + measure(name, kick, 700), y, kick, t["ink2"], 550)]
    y += 20 + size * CAP + 4
    for line in wrap("I design, build and ship whole products.", size, 750, tw, -.02):
        cut = line.find("whole")
        lead, tail = (line, "") if cut < 0 else (line[:cut], line[cut:])
        x = mid(line, size, 750, -.02)
        if lead.strip():
            body.append(text(lead.rstrip(), x, y, size, t["ink"], 750, -.02))
        if tail:
            body.append(text(tail, x + (measure(lead, size, 750, -.02) if lead.strip() else 0), y, size, t["ink3"], 750, -.02))
        y += lh
    y += 8
    for line in wrap(["Expected August 2027", "Subang Jaya, Malaysia"], meta, 600, tw, joiner=" · "):
        body.append(text(line, mid(line, meta, 600), y, meta, t["ink3"], 600))
        y += meta + 8
    h = y - meta - 8 + pad + 4
    svg(f"hero-{theme}-{tier}.svg", W, h + LIP, title, card(0, 0, W, h, r, t) + body)
    return title


def button(key, theme):
    label, ico, primary, _, alt = BUTTONS[key]
    t = THEMES[theme]
    h, size, ic = 44, 15, 18
    fill, ink, lip = (t["accent"], t["on_accent"], t["accent_lip"]) if primary else (t["card"], t["ink"], t["lip"])
    w = 18 + ic + 8 + measure(label, size, 700) + 20
    body = [rect(0, LIP, w, h, 14, fill=lip), rect(0, 0, w, h, 14, fill=fill),
            icon(ico, 18, (h - ic) / 2, ic, ink),
            text(label, 18 + ic + 8, h / 2 + size * CAP / 2, size, ink, 700)]
    svg(f"btn-{key}-{theme}.svg", round(w + 1), h + LIP, alt, body)


def heading(key, title, more, theme, tier):
    t, W = THEMES[theme], TIERS[tier]
    size = 20 if tier == "phone" else 22
    body = [text(title, 0, 4 + size * CAP, size, t["ink"], 750, -.01)]
    if tier != "phone":
        mw = measure(more, 14.5, 650)
        body += [text(more, W - mw - 24, 4 + size * CAP - 1, 14.5, t["ink2"], 650),
                 icon("arrow", W - 18, 4 + size * CAP / 2 - 8, 16, t["ink2"])]
    svg(f"head-{key}-{theme}-{tier}.svg", W, size + 14, f"{title}. {more}.", body)


def row(p, theme, tier):
    t, W = THEMES[theme], TIERS[tier]
    pad, tile = (16, 48) if tier == "phone" else (18, 56)
    name, status, line, stack = 18, 13.5, 15, 13.5
    x = pad + tile + 16
    tw = W - x - pad
    body = []
    y = pad + 2 + name * CAP
    body.append(text(p["name"], x, y, name, t["ink"], 750))
    if tier == "phone":
        y += status + 8
        body.append(text(p["status"], x, y, status, t["ink3"], 650))
    else:
        sw = measure(p["status"], status, 650)
        body.append(text(p["status"], W - pad - sw, y, status, t["ink3"], 650))
    y += 10
    for ln in wrap(p["line"], line, 550, tw):
        y += line + 6
        body.append(text(ln, x, y, line, t["ink2"], 550))
    y += stack + 9
    for ln in wrap(p["stack"].split(" · "), stack, 600, tw, joiner=" · "):
        body.append(text(ln, x, y, stack, t["ink3"], 600))
        y += stack + 6
    h = max(y - stack - 6 + pad + 4, tile + pad * 2)
    dark = MEDIA / f"icon-{p['key']}-dark.webp"
    src = dark.name if theme == "dark" and dark.exists() else f"icon-{p['key']}.webp"
    body.insert(0, image(src, pad, pad, tile, tile, tile * .26))
    alt = f"{p['name']}. {p['status']}. {p['line']} Built with {p['stack'].replace(' · ', ', ')}."
    svg(f"work-{p['key']}-{theme}-{tier}.svg", W, h + LIP, alt, card(0, 0, W, h, 20, t) + body)
    return alt


TOOLS = [("sendproof", "Sendproof", "Rust"), ("datapassport", "DataPassport", "Python"),
         ("repropack", "ReproPack", "Go"), ("synclab", "SyncLab", "Kotlin"), ("readyroom", "ReadyRoom", "C#")]

# Upstream fixes, from GitHub pull request states and review decisions (9 Dec 2026).
UPSTREAM_SUMMARY = ("64 pull requests across 48 projects", "29 Dec 2026 · 31 landed · 33 open")
UPSTREAM = [("LLVM (Clang)", "Prevent a generic selection crash", "merged"),
            ("AWS CDK", "Clear error if stacks own it all", "merged"),
            ("Firebase CLI", "CI deploys and Crashlytics 403 fixes", "merged"),
            ("Flutter", "Agent-readable CLI, go_router paths", "merged"),
            ("Dart", "Formatter and MCP SDK fixes", "merged"),
            ("Uber NilAway", "Three fixes: closures, errors, contracts", "merged"),
            ("Azure SDK for Go", "Two table SAS fixes", "merged"),
            ("gRPC", "Node error logs, Dart keepalive pings", "merged"),
            ("Serverpod", "Release savepoints after a rollback", "merged"),
            ("Sentry Dart", "Linux cache-directory fallback", "merged"),
            ("Cloud Custodian", "Cache-limit and value_from fixes", "merged"),
            ("Dart Frog", "Allow header on 405 responses", "merged"),
            ("Drift", "Prefetch and SQL parser crash fixes", "merged"),
            ("llama.cpp", "Keep user text marked in chat templates", "merged"),
            ("PostgreSQL for Dart", "Keep the connection on multi-result queries", "merged"),
            ("Datadog", "Close order in the Go tracer’s Sarama hooks", "merged"),
            ("PowerSync", "Keep web sync running after a tab closes", "merged"),
            ("pnpm", "Separate peers in dependency cycles", "merged"),
            ("Maven Surefire", "Timeout stops hung test processes", "merged")]
STATUS = {"light": {"merged": "#0A7A4E", "approved": "#1767C2", "open": "#5F636B"},
          "dark": {"merged": "#5FD3A0", "approved": "#7DB8FF", "open": "#A7ABB4"}}


def tool(key, name, lang, theme):
    """A small tile; five sit on one line at full width, two per line on phones."""
    t = THEMES[theme]
    w, h, pad, ic = 164, 60, 12, 34
    body = card(0, 0, w, h, 16, t) + [
        image(f"icon-{key}.webp", pad, (h - ic) / 2, ic, ic, ic * .26),
        text(name, pad + ic + 10, h / 2 - 2, 14.5, t["ink"], 750),
        text(lang, pad + ic + 10, h / 2 + 15, 13, t["ink3"], 600)]
    svg(f"tool-{key}-{theme}.svg", w, h + LIP, f"{name}, open source, written in {lang}.", body)


def upstream(theme, tier):
    t, W = THEMES[theme], TIERS[tier]
    pad = 16 if tier == "phone" else 20
    width = W - 2 * pad
    body, y = [], pad + 15 * CAP
    for line, size, ink, weight in [(UPSTREAM_SUMMARY[0], 15, "ink", 750),
                                    (UPSTREAM_SUMMARY[1], 13.5, "ink2", 600)]:
        for wrapped in wrap(line, size, weight, width):
            body.append(text(wrapped, pad, y, size, t[ink], weight))
            y += size + 5
    y += 2
    col = max(150 if tier == "wide" else 120, max(measure(p, 15, 750) for p, _, _ in UPSTREAM) + 20)
    for proj, what, st in UPSTREAM:
        label = st.capitalize()
        lw = measure(label, 13.5, 700)
        body.append(f'<path d="M{pad} {num(y)}H{W - pad}" stroke="{t["ink"]}" stroke-opacity=".08"/>')
        if tier == "phone":
            base = y + 14 + 15 * CAP
            body += [text(proj, pad, base, 15, t["ink"], 750),
                     text(label, W - pad - lw, base, 13.5, STATUS[theme][st], 700),
                     text(what, pad, base + 21, 13.5, t["ink2"], 550)]
            y = base + 21 + 16
        else:
            base = y + 17 + 15 * CAP
            body += [text(proj, pad, base, 15, t["ink"], 750),
                     text(what, pad + col, base, 14.5, t["ink2"], 550),
                     text(label, W - pad - lw, base, 13.5, STATUS[theme][st], 700)]
            y = base + 17
    h = y + pad - 12
    alt = ("Upstream fixes. " + ". ".join(UPSTREAM_SUMMARY).replace(" · ", ", ") + ". "
           + " ".join(f"{p}: {w}, {s}." for p, w, s in UPSTREAM))
    svg(f"upstream-{theme}-{tier}.svg", W, h + LIP, alt, card(0, 0, W, h, 20, t) + body)
    return alt


# --- README -----------------------------------------------------------------

def responsive(stem, label, href):
    """One <picture> per width. Outside its range each resolves to a 0x0 image, so
    exactly one is visible; inside it, the theme sources pick light or dark. No
    width attribute: art is shown at its drawn size and only ever shrinks.
    The link carries the description once, instead of three identical alts."""
    pictures = "".join(
        f'<picture><source media="{HIDE[tier]}" srcset="assets/blank.svg">'
        f'<source media="(prefers-color-scheme: dark)" srcset="assets/{stem}-dark-{tier}.svg">'
        f'<img src="assets/{stem}-light-{tier}.svg" alt=""></picture>'
        for tier in TIERS)
    return f'<a href="{href}" aria-label="{escape(label)}">{pictures}</a>'


def themed(key):
    _, _, _, href, alt = BUTTONS[key]
    return (f'<a href="{href}"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/btn-{key}-dark.svg">'
            f'<img src="assets/btn-{key}-light.svg" height="48" alt="{escape(alt)}"></picture></a>')


def block(inner):
    return f"<p>\n{inner}\n</p>"


UPSTREAM_LEAD = """**Software engineer, graduating August 2027.** I build whole products, from the screens to the backend and the release. 31 of my fixes have also landed in 25 open-source projects, as a volunteer: [LLVM](https://github.com/llvm/llvm-project/pull/248784) and projects from [AWS](https://github.com/aws/aws-cdk-cli/pull/2188), [Google](https://github.com/firebase/firebase-tools/pull/11546), [Microsoft](https://github.com/Azure/azure-sdk-for-go/pull/28145), [Uber](https://github.com/uber-go/nilaway/pull/566), [Datadog](https://github.com/DataDog/dd-trace-go/pull/6038) and [Apache](https://github.com/apache/maven-surefire/pull/3665), among others. [Every fix, with its tests and review](https://yousofselim.com/open-source/)."""

PROJECT_LEAD = """I make [Kalima](https://yousofselim.com/work/kalima/), an open-source dictation app built on Handy by CJ Pais, and [Bupples](https://yousofselim.com/work/bupples/), a bill-splitting app I built alone, live on the App Store and Google Play in 16 languages. [Tajweed](https://yousofselim.com/work/tajweed/) teaches Quran recitation and has **5,900+ users**: with Hatem Samad, I design it and built most of its onboarding, practice and reward system, the review scheduler and the word matching for recitations. In December I was one of four mentors at the [Conf Muslim ’26 Hackathon](https://luma.com/5khh0pn7). Four of the teams I helped reached the top ten, and one won. [Recruiter brief and résumé](https://yousofselim.com/simple/)."""

SKILL_GROUPS = """- **Product and full-stack** · TypeScript, React, Next.js, Flutter, Firebase, Rust and Tauri. [Kalima](https://yousofselim.com/work/kalima/) · [Bupples](https://yousofselim.com/work/bupples/) · [Tajweed](https://yousofselim.com/work/tajweed/) · [Planket](https://yousofselim.com/work/planket/)
- **Backend and systems** · Java, Spring Boot, PostgreSQL, C++20, Linux and SQLite. [Keepwell’s synthetic concurrency tests](https://yousofselim.com/work/keepwell/) · [Pulse’s simulation server](https://yousofselim.com/work/pulse/)
- **Applied AI and testing** · Retrieval, grounding, re-ranking and regression tests. [Unloop’s held-out synthetic evaluation](https://yousofselim.com/work/unloop/)"""


MORE = """**Writing:** [eleven engineering reports](https://yousofselim.com/research/) with their data and scripts. The latest: [Sure and Wrong](https://yousofselim.com/research/sure-and-wrong/), on a spelling corrector that passed 616 tests and broke 35 correct sentences.

<sub>Bachelor of Software Engineering (Hons), Sunway University. Dual award with Lancaster University. Expected August 2027.</sub>"""


def main():
    ASSETS.mkdir(exist_ok=True)
    for f in ASSETS.glob("*.svg"):
        f.unlink()
    alts = {}
    for theme in THEMES:
        for key in BUTTONS:
            button(key, theme)
        for key, name, lang in TOOLS:
            tool(key, name, lang, theme)
        for tier in TIERS:
            alts["hero"] = hero(theme, tier)
            heading("work", "Selected work", "All projects on the site", theme, tier)
            heading("os", "Open source", "More on the site", theme, tier)
            alts["upstream"] = upstream(theme, tier)
            for p in PROJECTS:
                alts[p["key"]] = row(p, theme, tier)
    (ASSETS / "blank.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"/>\n')

    rows = "<br>\n".join(responsive("work-" + p["key"], alts[p["key"]], p["href"]) for p in PROJECTS)
    readme = "\n\n".join([
        block(responsive("hero", alts["hero"], f"{SITE}/")),
        UPSTREAM_LEAD,
        PROJECT_LEAD,
        '<p align="center">\n' + "\n".join(themed(k) for k in BUTTONS) + "\n</p>",
        block(responsive("head-work", "Selected work. All projects on the site.", f"{SITE}/#work")),
        block(rows),
        SKILL_GROUPS,
        block(responsive("head-os", "Open source. More on the site.", f"{SITE}/#open-source")),
        block("\n".join(
            f'<a href="https://github.com/yeegz/{k}"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/tool-{k}-dark.svg">'
            f'<img src="assets/tool-{k}-light.svg" height="64" alt="{n}, open source, written in {l}"></picture></a>' for k, n, l in TOOLS)),
        block(responsive("upstream", alts["upstream"], f"{SITE}/#open-source")),
        MORE,
    ]) + "\n"
    # GitHub's image proxy caches by URL, so each asset carries a hash of its bytes.
    def bust(m):
        f = ROOT / m.group(1)
        return f"{m.group(1)}?v={hashlib.sha1(f.read_bytes()).hexdigest()[:8]}" if f.exists() else m.group(0)
    readme = re.sub(r"(assets/[\w.-]+\.svg)(?!\?v=)", bust, readme)
    (ROOT / "README.md").write_text(readme)
    print(f"Wrote README.md and {len(list(ASSETS.glob('*.svg')))} SVGs in assets/.")


if __name__ == "__main__":
    main()
