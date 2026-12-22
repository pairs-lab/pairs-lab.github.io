#!/usr/bin/env python3
"""Build the PAIRS Lab website from data/*.json with the Python standard library.

Run from anywhere:  python3 scripts/build.py
All links are relative, so the site works at https://pairs-lab.github.io/ or under a sub-path.
"""

import datetime
import hashlib
import html
import json
import re
import shutil
import unicodedata
from collections import Counter
from pathlib import Path

import make_direction_figures

ROOT = Path(__file__).resolve().parents[1]
LAB = json.loads((ROOT / "data/lab.json").read_text(encoding="utf-8"))
PAPERS = json.loads((ROOT / "data/publications.json").read_text(encoding="utf-8"))
LIFE = json.loads((ROOT / "data/life.json").read_text(encoding="utf-8"))
NEWS = sorted(json.loads((ROOT / "data/news.json").read_text(encoding="utf-8")), key=lambda n: n["date"], reverse=True)
PAGES = [("", "Home"), ("research", "Research"), ("publications", "Publications"), ("projects", "Projects"),
         ("datasets", "Resources"), ("news", "News"), ("life", "Lab Life"), ("people", "Members"), ("mascots", "Mascots"), ("join", "Join Us")]
PAGES = [p for p in PAGES if p[0] != "mascots" or LAB.get("mascots")]  # the Mascots page exists only with mascots in data/lab.json
NAV_LINKS = [("Paper Explorer", "https://thanhnguyencanh.github.io/explorer/")]  # external pages shown after the lab's own
TYPE_LABEL = {"journal": "Journal", "conference": "Conference", "preprint": "Preprint"}
TYPE_ORDER = {"journal": 0, "conference": 1, "preprint": 2}
HIDDEN_STATUS = {"", "accepted", "published"}
REV = hashlib.sha256(b"".join((ROOT / f).read_bytes() for f in ("assets/site.css", "assets/site.js", "assets/mascots.js"))).hexdigest()[:10]
ARROW = '<span aria-hidden="true">→</span>'
EXT = '<span aria-hidden="true">↗</span>'


def esc(value):
    return html.escape(str(value), quote=True)


def plain(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()


def slugify(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def name_key(name):
    """Order-free key so "Bao Nguyen Quoc", "Huy-Hoang Ngo" and "Kien HoangVan" match the member list."""
    return tuple(sorted(slugify(re.sub(r"([a-z])([A-Z])", r"\1 \2", name)).split("-")))


# "match_papers": false keeps a member with the same name as an outside author off that author's papers
MEMBERS = {name_key(n) for g in LAB["people"] for m in g["members"] if m.get("match_papers", True) for n in [m["name"], *m.get("aliases", [])]}


def route(slug, prefix):
    return prefix + (slug + "/" if slug else "") or "./"


def relink(fragment, prefix):
    """Prefix site-relative hrefs inside stored HTML (news items) for pages below the root."""
    return re.sub(r'href="(?!https?:|mailto:|#|/)([^"]*)"', lambda m: f'href="{prefix}{m.group(1)}"', fragment)


def month(date):
    return datetime.datetime.strptime(date, "%Y-%m").strftime("%b %Y")


def section_head(title, link="", label="", kicker=""):
    action = f'<a class="section-link" href="{esc(link)}">{esc(label)} {ARROW}</a>' if link else ""
    kick = f'<p class="kicker">{esc(kicker)}</p>' if kicker else ""
    return f'<div class="section-head"><div>{kick}<h2>{esc(title)}</h2></div>{action}</div>'


def page_head(title, intro, kicker):
    return (f'<header class="page-head"><div class="shell"><p class="kicker">{esc(kicker)}</p>'
            f'<h1>{esc(title)}</h1><p class="lead">{intro}</p></div></header>')


def by_type_then_order(papers):
    return sorted(papers, key=lambda p: TYPE_ORDER[p["type"]])


# ---------- publications ----------

def in_review(p):
    return p.get("status", "") not in HIDDEN_STATUS or p["type"] == "preprint"


def citation(p):
    head = f'title = {{{p["title"]}}},\n  author = {{{" and ".join(p["authors"])}}},\n'
    arxiv = p["links"].get("arxiv", "")
    if in_review(p):  # not published yet: cite the arXiv version, never claim the target venue
        note = f'  note = {{{"Preprint" if not p.get("status") or p["status"] == "preprint" else "Preprint, " + p["status"]}}},\n'
        eprint = f'  eprint = {{{arxiv.rsplit("/", 1)[-1]}}},\n  archivePrefix = {{arXiv}},\n' if arxiv else ""
        return f'@misc{{{p["id"]},\n  {head}{eprint}{note}  year = {{{p["year"]}}}\n}}'
    kind, field = {"journal": ("article", "journal"), "conference": ("inproceedings", "booktitle")}[p["type"]]
    doi = p["links"].get("paper", "")
    doi_line = f'  doi = {{{doi.split("doi.org/", 1)[1]}}},\n' if "doi.org/" in doi else ""
    return f'@{kind}{{{p["id"]},\n  {head}  {field} = {{{p["venue"]}}},\n{doi_line}  year = {{{p["year"]}}}\n}}'


LINK_SLOTS = [("paper", "Paper"), ("arxiv", "arXiv"), ("code", "Code"), ("website", "Project")]


def links(p):
    """Always four slots in the same order; a missing link shows as a greyed-out placeholder."""
    out = ""
    for key, label in LINK_SLOTS:
        url = p["links"].get(key, "")
        if url:
            out += f'<a class="chip-link" href="{esc(url)}">{label} {EXT}</a>'
        else:
            out += f'<span class="chip-link is-empty" aria-disabled="true" title="Not available yet">{label}</span>'
    return out


def fresh(path):
    """Append a content fingerprint so browsers refetch an image as soon as it changes."""
    f = ROOT / path
    return f"{path}?v={hashlib.sha256(f.read_bytes()).hexdigest()[:8]}" if f.is_file() else path


def webp_size(path):
    """(width, height) of a WebP file, read from its header (lossy, lossless or extended)."""
    b = (ROOT / path).read_bytes()[:32]
    kind = b[12:16]
    if kind == b"VP8X":
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    if kind == b"VP8 ":
        return int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF
    if kind == b"VP8L":
        bits = int.from_bytes(b[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    raise ValueError(f"{path}: not a WebP file")


# ---------- lab mascots (art: images/mascots/, made by scripts/make_mascots.py) ----------

MASCOTS = LAB.get("mascots", [])
MOVES = ["walk", "run", "sit", "wave"]  # the four rows of <id>-sprite.webp (a swimmer: swim, swim fast, rest, fin wave)


# ---------- contact links with icons (footer, Join page) ----------

ICONS = {
    "email": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m3.5 7 8.5 6 8.5-6"/></svg>',
    "github": '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>',
    "youtube": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="1.5" y="5" width="21" height="14" rx="4.2" fill="#ff0000"/><path d="M10 9.1v5.8l5.1-2.9z" fill="#fff"/></svg>',
    "facebook": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="#1877f2"/><path d="M13.3 19.6v-6.2h2.1l.32-2.45H13.3V9.4c0-.7.2-1.2 1.2-1.2h1.3V6c-.22-.03-.98-.1-1.86-.1-1.85 0-3.1 1.13-3.1 3.2v1.85H8.7v2.45h2.14v6.2z" fill="#fff"/></svg>',
}
SOCIAL = [("github", "GitHub"), ("youtube", "YouTube"), ("facebook", "Facebook")]


def contact_links():
    """Email and social links, each with its icon: the footer of every page and the Join page."""
    out = f'<li><a class="contact-link" href="mailto:{esc(LAB["email"])}">{ICONS["email"]}<span>{esc(LAB["email"])}</span></a></li>'
    out += "".join(f'<li><a class="contact-link" href="{esc(LAB[k])}">{ICONS[k]}<span>{label}</span> {EXT}</a></li>' for k, label in SOCIAL if LAB.get(k))
    return f'<ul class="contact-links">{out}</ul>'


def mascot_file(m, kind=""):
    return f'images/mascots/{m["id"]}{kind}.webp'


def mascot_yard(prefix):
    """The mascots that stroll along the bottom of the window (assets/mascots.js); hidden until the script shows them.
    Each walker is a button that opens its care card. Sprite (moves) and pose (moods) sheets are set inline:
    url() in a CSS variable would resolve against assets/site.css, not the page."""
    if not MASCOTS:
        return ""
    games = [{k: g[k] for k in ("id", "name", "vi", "players", "seconds", "meters") if k in g} for g in LAB.get("mascot_games", [])]
    walkers = ""
    for m in MASCOTS:
        data = {"mascot": m["id"], "name": m["name"], "vi": m["vi"], "food": m["food"], "food-icon": m["food_icon"],
                "ride": m["ride"], "ride-label": m["ride_label"], "hello": m["hello"], "move": m.get("move", "walk"),
                "steps": json.dumps(m["steps"], separators=(",", ":"))}
        attrs = " ".join(f'data-{k}="{esc(v)}"' for k, v in data.items())
        walkers += (f'<button class="mascot" type="button" {attrs} aria-label="{esc(m["name"])}, lab mascot: feed, pet and play">'
                    f'<span class="mascot-say" aria-hidden="true" hidden></span><span class="mascot-body">'
                    f'<span class="mascot-ride" aria-hidden="true"></span>'
                    f'<span class="mascot-sprite" style="background-image:url({prefix}{fresh(mascot_file(m, "-sprite"))})"></span>'
                    f'<span class="mascot-pose" style="background-image:url({prefix}{fresh(mascot_file(m, "-moods"))})"></span></span></button>')
    return f'\n<div class="mascot-yard" data-mascot-yard data-games="{esc(json.dumps(games, ensure_ascii=False, separators=(",", ":")))}" hidden>{walkers}</div>'


def mascot_button(prefix):
    """Top-bar switch that shows or hides the strolling mascots (the choice is saved per browser)."""
    if not MASCOTS:
        return ""
    return (f'<button class="mascot-toggle" type="button" data-mascot-toggle aria-pressed="false" aria-label="Show the lab mascots" hidden>'
            f'<img src="{prefix}{fresh("images/mascots/mascot-face.webp")}" alt="" width="30" height="30"></button>')


def tile_animation(m):
    """CSS for the four move tiles of one mascot, from the same frame timing as its walker ("steps" in data/lab.json)."""
    css = ""
    for k in MOVES:
        steps = m["steps"][k]
        total, t, frames = sum(ms for _, ms in steps), 0, []
        for f, ms in steps:
            frames.append(f"{100 * t / total:.2f}%{{background-position-x:{f * 100 / 3:.3f}%}}")
            t += ms
        frames.append(f"100%{{background-position-x:{steps[-1][0] * 100 / 3:.3f}%}}")
        css += (f'@keyframes mascot-{m["id"]}-{k}{{{"".join(frames)}}}'
                f'#mascot-{m["id"]} .move-{k}{{animation:mascot-{m["id"]}-{k} {total}ms step-end infinite}}')
    return css


def mascots_page():
    """Members page, Mascots tab: a picker with all mascots side by side, then one card per mascot (portrait and care on
    the left; story, moves and moods on the right), then the minigame. assets/mascots.js shows the picked card only (all
    cards show without JavaScript), fills the care blocks and makes the mood tiles and play buttons work."""
    cards, picks = "", ""
    for i, m in enumerate(MASCOTS):
        w, h = webp_size(mascot_file(m))
        name = esc(m["name"])
        sprite, mood_sheet = f'background-image:url(../{fresh(mascot_file(m, "-sprite"))})', f'background-image:url(../{fresh(mascot_file(m, "-moods"))})'
        moves = "".join(f'<figure class="mascot-tile"><span class="mascot-move move-{k}" style="{sprite}" role="img" aria-label="{name}: {esc(label.lower())}"></span>'
                        f'<figcaption>{esc(label)}</figcaption></figure>' for k, label in zip(MOVES, m["move_labels"]))
        moods = "".join(f'<button class="mascot-tile" type="button" data-mascot-mood="{esc(m["id"])}" data-pose="{j}" aria-label="{name}: show {esc(mood.lower())}">'
                        f'<span class="mascot-mood" style="{mood_sheet};--i:{j}"></span><span class="mascot-tile-label">{esc(mood)}</span></button>' for j, mood in enumerate(m["moods"]))
        tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in m["tags"])
        portrait = f'../{fresh(mascot_file(m))}'
        picks += (f'<button type="button" role="tab" aria-selected="{"true" if i == 0 else "false"}" aria-controls="mascot-{esc(m["id"])}" data-pick="{esc(m["id"])}">'
                  f'<img src="{portrait}" alt="" width="{w}" height="{h}" decoding="async"><span class="mascot-pick-name">{name} '
                  f'<span lang="vi">{esc(m["vi"])}</span></span><span class="mascot-pick-role">{esc(m["tags"][0])}</span></button>')
        cards += (f'<article class="mascot-card" id="mascot-{esc(m["id"])}" role="tabpanel" aria-label="{name}">'
                  f'<div class="mascot-side"><div class="mascot-stage"><img src="{portrait}" alt="{esc(m["alt"])}" width="{w}" height="{h}" loading="lazy" decoding="async"></div>'
                  f'<div class="mascot-care" data-mascot-care="{esc(m["id"])}" hidden><p class="mascot-label">Care</p></div></div>'
                  f'<div class="mascot-info"><p class="kicker">{esc(m["kicker"])}</p><h3>{name} <span class="mascot-vi" lang="vi">{esc(m["vi"])}</span></h3>'
                  f'<p>{esc(m["bio"])}</p><div class="tags">{tags}</div>'
                  f'<p class="mascot-label">Moves</p><div class="mascot-tiles is-moves">{moves}</div>'
                  f'<p class="mascot-label">Moods <small>click one to see it</small></p><div class="mascot-tiles is-moods">{moods}</div></div></article>')
    names = [m["name"].lower() for m in MASCOTS]
    names = ", the ".join(names[:-1]) + " and the " + names[-1] if len(names) > 1 else names[0]
    play = ""
    if LAB.get("mascot_games"):  # one card per minigame, then the team-up button
        by_id = {m["id"]: m for m in MASCOTS}
        cards_g = ""
        for g in LAB["mascot_games"]:
            faces = "".join(f'<img src="../{fresh(mascot_file(by_id[p]))}" alt="" width="{webp_size(mascot_file(by_id[p]))[0]}" '
                            f'height="{webp_size(mascot_file(by_id[p]))[1]}" loading="lazy">' for p in g["players"] if p in by_id)
            vi = f' <span lang="vi">{esc(g["vi"])}</span>' if g.get("vi") else ""
            cards_g += (f'<article class="mascot-play-card"><div class="mascot-play-faces" aria-hidden="true">{faces}</div>'
                        f'<p class="kicker">Minigame</p><h3>{esc(g["name"])}{vi}</h3><p>{esc(g["text"])}</p>'
                        f'<p class="mascot-play-best">Best score in this browser: <b data-mascot-best="{esc(g["id"])}">0</b></p>'
                        f'<button type="button" class="button" data-play="{esc(g["id"])}">Play {esc(g["name"])}</button></article>')
        play = (f'<section class="mascot-play" data-mascot-play hidden><div class="mascot-play-games">{cards_g}</div>'
                f'<p class="mascot-play-team"><span>Pages explored in this browser: <b data-mascot-explored>0</b></span>'
                f'<button type="button" class="button button-quiet" data-play="team">Team up: high five</button></p></section>')
    intro = (f"The {esc(names)} move along the bottom of every page. Their mood follows how full, rested and happy they are: "
             f"click one to feed, pet, nap or ride, or hide them with the crane button in the top bar.")
    body = (page_head("Lab Mascots", intro, "Meet our mascots")
            + f'<section class="section mascots-page"><div class="shell"><style>{"".join(tile_animation(m) for m in MASCOTS)}</style>'
            f'<div class="mascot-picker" role="tablist" aria-label="Choose a mascot" data-mascot-picker hidden>{picks}</div>{cards}{play}</div></section>')
    render("mascots", "Mascots", f"The lab mascots of {LAB['short_name']}: the {names}, with their moods, care and a minigame.", body)


def media(p, prefix):
    if p.get("image"):
        return f'<img src="{esc(prefix + fresh(p["image"]))}" alt="" loading="lazy" decoding="async">'
    if p.get("video"):
        src = p["video"] if p["video"].startswith("http") else prefix + p["video"]
        poster = f' poster="{esc(prefix + fresh(p["poster"]))}" preload="none"' if p.get("poster") else ' preload="metadata"'
        return (f'<video controls muted playsinline{poster} aria-label="Demo video: {esc(p["title"])}">'
                f'<source src="{esc(src)}" type="video/mp4"></video>')
    return ""


def authors(p):
    return ", ".join(f"<strong>{esc(a)}</strong>" if name_key(a) in MEMBERS else esc(a) for a in p["authors"])


def badge_and_venue(p):
    """Under review / preprint: 'Preprint' badge and year only; the target venue stays in the data for later."""
    if in_review(p):
        return f'<span class="badge badge-preprint">Preprint</span>{p["year"]}'
    return f'<span class="badge badge-{p["type"]}">{TYPE_LABEL[p["type"]]}</span>{esc(p["venue"])} · {p["year"]}'


def paper_card(p, prefix, compact=False):
    title = esc(p["title"])
    if p["links"].get("website"):
        title = f'<a href="{esc(p["links"]["website"])}">{title}</a>'
    status = f' <span class="status">{esc(p["status"])}</span>' if p.get("status", "") not in HIDDEN_STATUS | {"preprint"} else ""
    extra = ""
    if not compact:
        if p.get("abstract"):
            extra += f'<details><summary>Abstract</summary><p>{esc(p["abstract"])}</p></details>'
        extra += f'<details><summary>BibTeX</summary><pre><code>{esc(citation(p))}</code></pre></details>'
    pic = media(p, prefix)
    search = esc(" ".join([p["title"], *p["authors"], p["venue"], str(p["year"]), *p["topics"]]).lower())
    return (f'<article class="paper{"" if pic else " no-media"}" id="{esc(p["id"])}" data-type="{"preprint" if in_review(p) else p["type"]}" data-review="{1 if in_review(p) else 0}" '
            f'data-year="{p["year"]}" data-topics="{esc("|".join(p["topics"]))}" data-search="{search}">'
            + (f'<div class="paper-media">{pic}</div>' if pic else "")
            + f'<div class="paper-body"><p class="paper-meta">{badge_and_venue(p)}{status}</p><h3>{title}</h3><p class="authors">{authors(p)}</p>'
            f'<div class="chips">{links(p)}</div>{extra}</div></article>')


# ---------- page shell ----------

def org_jsonld():
    """schema.org data so search engines know which PAIRS Lab this is (name, university, city, profiles)."""
    aff = LAB["affiliation"]
    lead = next(m for g in LAB["people"] for m in g["members"] if m["name"] == "Thanh Nguyen Canh")
    data = {"@context": "https://schema.org", "@type": "ResearchOrganization", "name": LAB["short_name"], "alternateName": [LAB["name"], "PAIRS Lab VNU-UET", "pairs-lab"],
            "url": LAB["site_url"], "logo": LAB["site_url"] + "images/brand/pairs-lab-icon-180.png", "email": LAB["email"],
            "description": LAB["tagline"],
            "parentOrganization": {"@type": "CollegeOrUniversity", "name": aff["institution"], "alternateName": aff["institution_short"], "url": aff["institution_url"]},
            "address": {"@type": "PostalAddress", "streetAddress": f'Room {LAB["office"]["room"]}, {LAB["office"]["building"]}', "addressLocality": "Hanoi", "addressCountry": "VN"},
            "founder": {"@type": "Person", "name": lead["name"], "url": lead["url"]},
            "sameAs": [LAB[k] for k, _ in SOCIAL if LAB.get(k)]}
    return '\n<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False) + "</script>"


def seo_files():
    """sitemap.xml and robots.txt, rebuilt with the site."""
    pages = [s for s, _ in PAGES] + ["projects/strike-robot"] + list(dict.fromkeys(f'people/{slugify(m["name"])}' for g in LAB["people"] for m in g["members"]))
    today = datetime.date.today().isoformat()
    urls = "".join(f'<url><loc>{LAB["site_url"]}{p + "/" if p else ""}</loc><lastmod>{today}</lastmod></url>' for p in pages)
    (ROOT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n', encoding="utf-8")
    (ROOT / "robots.txt").write_text(f'User-agent: *\nAllow: /\nSitemap: {LAB["site_url"]}sitemap.xml\n', encoding="utf-8")


def render(slug, title, description, body):
    depth = slug.count("/") + 1 if slug else 0
    prefix = "../" * depth
    section = slug.split("/")[0]
    current = ' aria-current="page"'
    nav = "".join(f'<a href="{route(s, prefix)}"{current if s == section else ""}>{esc(label)}</a>' for s, label in PAGES)
    nav += "".join(f'<a href="{esc(url)}">{esc(label)} {EXT}</a>' for label, url in NAV_LINKS)
    aff = LAB["affiliation"]
    office = LAB["office"]
    aff_short = LAB["affiliation"]["institution_short"]
    full_title = f'{title} · {LAB["short_name"]}' if slug else f'{LAB["short_name"]} · {LAB["name"]} · {aff_short}, Hanoi'
    og_image = "images/brand/og-image.png"  # the lab logo in link previews (chat apps, social media)
    doc = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(plain(description))}">
<meta property="og:type" content="website"><meta property="og:site_name" content="{esc(LAB["short_name"])}">
<meta property="og:title" content="{esc(full_title)}"><meta property="og:description" content="{esc(plain(description))}">
<meta property="og:url" content="{esc(LAB["site_url"] + (slug + "/" if slug else ""))}"><link rel="canonical" href="{esc(LAB["site_url"] + (slug + "/" if slug else ""))}">
<meta property="og:image" content="{esc(LAB["site_url"] + og_image)}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="PAIRS Lab logo"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{esc(LAB["site_url"] + og_image)}">
<meta name="theme-color" content="#063a7a"><meta name="color-scheme" content="light">
<link rel="icon" href="{prefix}images/brand/pairs-lab-icon-32.png" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="{prefix}images/brand/pairs-lab-icon-180.png">
<link rel="stylesheet" href="{prefix}assets/site.css?v={REV}">
<script>document.documentElement.classList.add("js");try{{var t=localStorage.getItem("theme");document.documentElement.dataset.theme=t==="dark"?"dark":"light"}}catch(e){{}}</script>
<script src="{prefix}assets/site.js?v={REV}" defer></script>{f'<script src="{prefix}assets/mascots.js?v={REV}" defer></script>' if MASCOTS else ""}{org_jsonld() if not slug else ""}
</head>
<body class="page-{section or "home"}">
<a class="skip-link" href="#main">Skip to content</a>
<header class="site-header"><div class="shell header-row">
<a class="brand" href="{route("", prefix)}"><img class="logo-light" src="{prefix}images/brand/pairs-lab-horizontal.png" width="164" height="48" alt="{esc(LAB["short_name"])} — {esc(LAB["name"])}"><img class="logo-dark" src="{prefix}images/brand/pairs-lab-horizontal-dark.png" width="164" height="48" alt="{esc(LAB["short_name"])} — {esc(LAB["name"])}"></a>
<nav class="site-nav" id="site-nav" aria-label="Main navigation">{nav}</nav>
<div class="header-tools">{mascot_button(prefix)}<button class="theme-toggle" type="button" data-theme-toggle aria-label="Switch to dark theme"><svg class="moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M20.5 14A8.5 8.5 0 0 1 10 3.5 8.5 8.5 0 1 0 20.5 14Z"/></svg><svg class="sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg></button>
<button class="nav-toggle" type="button" aria-expanded="false" aria-controls="site-nav" aria-label="Open navigation"><span></span><span></span><span></span></button></div>
</div></header>
<main id="main" tabindex="-1">
{body}
</main>
<footer class="site-footer"><div class="shell footer-grid">
<div><a class="footer-logo" href="{route("", prefix)}"><img class="logo-light" src="{prefix}images/brand/pairs-lab-horizontal.png" width="164" height="48" alt="{esc(LAB["short_name"])}"><img class="logo-dark" src="{prefix}images/brand/pairs-lab-horizontal-dark.png" width="164" height="48" alt="{esc(LAB["short_name"])}"></a>
<p>{esc(LAB["name"])}<br><a href="{esc(aff["department_url"])}">{esc(aff["department"])}</a>, <a href="{esc(aff["institution_url"])}">{esc(aff["institution"])}</a></p></div>
<div><p class="footer-label">Visit</p><p>Room {esc(office["room"])}, {esc(office["building"])}<br>{esc(office["city"])}</p><a href="{esc(office["maps_url"])}">Google Maps {EXT}</a></div>
<div><p class="footer-label">Connect</p>{contact_links()}<p><a href="{route("join", prefix)}">Join us {ARROW}</a></p></div>
</div><div class="shell footer-bottom">© {datetime.date.today().year} {esc(LAB["short_name"])}</div></footer>{mascot_yard(prefix)}
</body>
</html>
'''
    target = ROOT / slug / "index.html" if slug else ROOT / "index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(doc, encoding="utf-8")


# ---------- pages ----------

def news_items(items, prefix):
    return "".join(f'<li class="news-item"><time datetime="{n["date"]}">{month(n["date"])}</time>'
                   f'<p>{relink(n["html"], prefix)}</p></li>' for n in items)


def hero_slider():
    """Home hero like a lab landing page: campus slide, then one video slide per research direction."""
    aff = LAB["affiliation"]
    total = 1 + len(LAB["directions"])
    campus = (f'<img class="hero-media" src="{esc(LAB["hero_image"])}" alt="" fetchpriority="high">'
              if (ROOT / LAB["hero_image"]).is_file() else "")
    slides = [f'<article class="hero-slide is-active" data-slide aria-roledescription="slide" aria-label="1 of {total}">{campus}'
              f'<div class="hero-content"><p class="kicker kicker-light">{esc(LAB["short_name"])} · {esc(aff["institution_short"])}</p>'
              f'<h1>{esc(LAB["name"])}</h1><p class="hero-lead">{esc(LAB["tagline"])}</p>'
              f'<div class="hero-actions"><a class="button" href="research/">Research</a><a class="button button-ghost" href="join/">Join the Lab</a></div></div></article>']
    for i, d in enumerate(LAB["directions"], 1):
        media = ""
        if d.get("video"):
            media = (f'<video class="hero-media" muted loop playsinline preload="none" poster="{esc(d.get("poster", ""))}" aria-hidden="true">'
                     f'<source src="{esc(d["video"])}" type="video/mp4"></video>')
        slides.append(f'<article class="hero-slide" data-slide aria-roledescription="slide" aria-label="{i + 1} of {total}">{media}'
                      f'<div class="hero-content"><p class="kicker kicker-light">Research direction 0{i}</p><h2>{esc(d["title"])}</h2>'
                      f'<p class="hero-lead">{esc(d.get("hero_text", d["summary"]))}</p>'
                      f'<div class="hero-actions"><a class="button" href="research/#{d["id"]}">Explore direction</a>'
                      f'<a class="button button-ghost" href="research/">Research overview</a></div></div></article>')
    dots = "".join(f'<button type="button" data-hero-dot aria-label="Show slide {i + 1}"></button>' for i in range(total))
    return (f'<section class="hero-slider" data-hero aria-roledescription="carousel" aria-label="{esc(LAB["short_name"])} highlights">'
            f'<div class="hero-slides">{"".join(slides)}</div>'
            f'<button class="hero-arrow hero-prev" type="button" data-hero-prev aria-label="Previous slide">‹</button>'
            f'<button class="hero-arrow hero-next" type="button" data-hero-next aria-label="Next slide">›</button>'
            f'<div class="hero-dots">{dots}</div></section>')


def card_media(d):
    """Home card picture: the compact research map when one exists, else the direction's result image."""
    card = f'images/directions/{d["id"]}-card.svg'
    if d.get("map") and (ROOT / card).is_file():
        alt = d["title"] + ": " + ", ".join(n["name"] for n in d["map"]["nodes"])
        dark = card.replace(".svg", "-dark.svg")
        return (f'<div class="direction-media is-map"><img class="logo-light" src="{fresh(card)}" alt="{esc(alt)}" width="720" height="450" loading="lazy" decoding="async">'
                f'<img class="logo-dark" src="{fresh(dark)}" alt="{esc(alt)}" width="720" height="450" loading="lazy" decoding="async"></div>')
    return f'<div class="direction-media"><img src="{esc(d["image"])}" alt="" decoding="async"></div>'


def home():
    aff = LAB["affiliation"]
    by_id = {p["id"]: p for p in PAPERS}
    directions = "".join(
        f'<a class="direction-card" href="research/#{d["id"]}">{card_media(d)}'
        f'<div class="direction-body"><span class="direction-num">0{i}</span><h3>{esc(d["title"])}</h3><p>{esc(d["summary"])}</p>'
        f'<span class="text-link">Explore direction {ARROW}</span></div></a>'
        for i, d in enumerate(LAB["directions"], 1))
    body = hero_slider() + f'''
<section class="section intro"><div class="shell">
<p class="intro-text">{esc(LAB["short_name"])} is based in the <a href="{esc(aff["department_url"])}">{esc(aff["department"])}</a> at the <a href="{esc(aff["institution_url"])}">{esc(aff["institution"])}</a>, Hanoi. We study how robots perceive, map and act in the real world: active and semantic SLAM, robust perception and autonomous navigation, robot learning and human–robot interaction, and agentic robotics and industrial vision.</p>
{overview_figure("")}</div></section>
<section class="section section-alt"><div class="shell">{section_head("Research directions", "research/", "Research overview")}<div class="direction-grid">{directions}</div></div></section>
<section class="section"><div class="shell two-col">
<div>{section_head("News", "news/", "All news")}<ul class="news-list">{news_items(NEWS[:5], "")}</ul></div>
<div>{section_head("Selected publications", "publications/", "All publications")}<div class="paper-list compact">{"".join(paper_card(by_id[i], "", compact=True) for i in LAB["selected_publications"])}</div></div>
</div></section>
<section class="cta"><div class="shell cta-inner"><div><h2>Join {esc(LAB["short_name"])}</h2><p>We welcome students and collaborators who want to build robots that work reliably in the real world.</p></div><a class="button button-light" href="join/">Open positions {ARROW}</a></div></section>'''
    aff = LAB["affiliation"]
    render("", "Home", f'PAIRS Lab (Perception, Autonomy, and Intelligent Robotics Systems Lab) at the {aff["department"]}, {aff["institution"]} ({aff["institution_short"]}), Hanoi: '
           f'semantic SLAM, robust perception and navigation, robot learning and human-robot interaction, agentic robotics.', body)


def map_alt(d):
    m = d["map"]
    return (f'{d["title"]} research overview. Core goal: {m["core"]}. Sub-areas: '
            + "; ".join(f'{n["name"]}: {n["desc"]}' for n in m["nodes"]) + ". Open questions: " + "; ".join(m["open"]) + ".")


def overview_alt():
    ov = LAB["overview"]
    steps = "; ".join(f'{i}. {d["title"]}: {ov["guides"][d["id"]]}' for i, d in enumerate(LAB["directions"], 1))
    return (f'Research overview of {LAB["short_name"]}: four directions around robot autonomy. {steps}. Each direction feeds the next: '
            + ", ".join(ov["flows"]) + ". Platforms: " + ", ".join(p["name"] for p in ov["platforms"])
            + ". Applications: " + ", ".join(ov["applications"]) + ".")


def svg_height(name):
    head = (ROOT / f"images/directions/{name}.svg").read_text(encoding="utf-8")[:300]
    return re.search(r'viewBox="0 0 \d+ (\d+)"', head).group(1)


def overview_figure(prefix):
    if not (ROOT / "images/directions/overview.svg").is_file():
        return ""
    img = lambda name, cls: (f'<img class="{cls}" src="{prefix}{fresh("images/directions/" + name + ".svg")}" alt="{esc(overview_alt())}" '
                             f'width="1200" height="{svg_height("overview")}" loading="lazy" decoding="async">')
    return (f'<figure class="overview-map">{img("overview", "logo-light")}{img("overview-dark", "logo-dark")}'
            f'<figcaption>How our four research directions fit together around robot autonomy: each one feeds the next, on our own robot platforms.</figcaption></figure>')


def topic_card(f, prefix):
    """One 'selected research' card: looping demo or figure, venue, title, two sentences, link."""
    p = next(x for x in PAPERS if x["id"] == f["paper"])
    video = f.get("video") or (p.get("video") if p.get("poster") else "")
    poster = f.get("poster") or p.get("poster", "")
    if video:
        src = video if video.startswith("http") else prefix + video
        poster_attr = ' poster="' + esc(prefix + poster) + '"' if poster else ""
        pic = (f'<video data-loop muted loop playsinline preload="none"{poster_attr} aria-hidden="true">'
               f'<source src="{esc(src)}" type="video/mp4"></video>')
    elif p.get("video"):
        pic = (f'<video data-loop muted loop playsinline preload="metadata" aria-hidden="true">'
               f'<source src="{esc(p["video"])}" type="video/mp4"></video>')
    elif p.get("image"):
        pic = f'<img src="{esc(prefix + fresh(p["image"]))}" alt="" loading="lazy" decoding="async">'
    else:
        pic = '<span class="topic-placeholder" aria-hidden="true"></span>'
    url = p["links"].get("website") or p["links"].get("paper") or p["links"].get("arxiv") or p["links"].get("code") or f'{prefix}publications/#{p["id"]}'
    return (f'<article class="topic-card"><div class="topic-media{" is-figure" if not video and not p.get("video") else ""}">{pic}'
            f'<span class="topic-label">{esc(f["label"])}</span></div><div class="topic-copy"><p class="topic-attribution">{esc(f["attribution"])}</p>'
            f'<h3>{esc(f["title"])}</h3><p>{esc(f["text"])}</p><a class="topic-link" href="{esc(url)}">Explore {esc(f["cta"])} {EXT}</a></div></article>')


def research():
    focus = LAB["focus"]
    choices = "".join(
        f'<a class="research-choice" href="#{d["id"]}"><video data-loop muted loop playsinline preload="none" poster="../{esc(d["poster"])}" aria-hidden="true">'
        f'<source src="../{esc(d["video"])}" type="video/mp4"></video><span class="choice-num">0{i}</span>'
        f'<span class="choice-title">{esc(d["title"])}</span><span class="choice-arrow" aria-hidden="true">↘</span></a>'
        for i, d in enumerate(LAB["directions"], 1))
    programs = ""
    for i, d in enumerate(LAB["directions"], 1):
        cards = "".join(topic_card(f, "../") for f in d.get("featured", []))
        programs += (f'<article class="research-program" id="{d["id"]}"><a class="back-to-grid" href="#research-directions">↑ All directions</a>'
                     f'<p class="program-kicker"><span>0{i}</span>{esc(d["kicker"])}</p><h2>{esc(d["title"])}</h2>'
                     f'<p class="program-copy">{esc(d["description"])}</p>'
                     + (f'<figure class="direction-map"><img class="logo-light" src="../{fresh("images/directions/" + d["id"] + ".svg")}" alt="{esc(map_alt(d))}" width="1200" height="{svg_height(d["id"])}" loading="lazy" decoding="async"><img class="logo-dark" src="../{fresh("images/directions/" + d["id"] + "-dark.svg")}" alt="{esc(map_alt(d))}" width="1200" height="{svg_height(d["id"])}" loading="lazy" decoding="async">'
                        f'<figcaption>The core sub-areas of this direction, illustrated with results from our papers.</figcaption></figure>' if d.get("map") else "")
                     + f'<div class="work-heading"><h3>Featured projects and demos</h3>'
                     f'<p>Published work and papers under review are marked; each card links its project, paper or code.</p></div>'
                     f'<div class="topic-grid">{cards}</div>'
                     f'<a class="text-link" href="../publications/?topic={esc(d["topics"][0])}">All related publications {ARROW}</a></article>')
    paragraphs = "".join(f"<p>{esc(t)}</p>" for t in focus["paragraphs"])
    body = (f'<header class="research-hero"><div class="shell"><p class="kicker">{esc(LAB["short_name"])}</p><h1>Research</h1></div></header>'
            f'<section class="research-focus"><div class="shell focus-grid"><div><p class="kicker">What drives us</p><h2>{esc(focus["title"])}</h2></div>'
            f'<div class="focus-copy">{paragraphs}</div></div><div class="shell">{overview_figure("../")}</div></section>'
            f'<nav class="research-choices" id="research-directions" aria-label="Research directions"><div class="shell">'
            f'<div class="choices-head"><p class="kicker">Research</p><button class="preview-toggle" type="button" data-preview-toggle hidden>Pause previews</button></div>'
            f'<div class="choice-grid">{choices}</div></div></nav>'
            f'<div class="shell">{programs}<section class="section notice"><h2>Connected research interests</h2><p>{esc(LAB["research_interests"])}</p>'
            f'<div class="chips"><a class="chip-link" href="../projects/">Projects {ARROW}</a><a class="chip-link" href="../publications/">Publications {ARROW}</a></div></section></div>')
    render("research", "Research", "Research directions of PAIRS Lab: active and semantic SLAM, robust perception and navigation, robot learning and human–robot interaction, agentic robotics and industrial vision.", body)


def publications():
    years = sorted({p["year"] for p in PAPERS}, reverse=True)
    topics = ["SLAM", "Survey", "Robot learning", "Human–robot interaction", "Navigation", "Computer vision"]
    buttons = "".join(f'<button type="button" class="topic" data-topic="{esc(t)}" aria-pressed="false">{esc(t)}</button>' for t in topics)
    toolbar = (f'<form class="filters" id="paper-filters" role="search" hidden>'
               f'<label class="sr-only" for="paper-q">Search publications</label><input id="paper-q" type="search" placeholder="Search title, author, venue or topic…" autocomplete="off">'
               f'<label class="sr-only" for="paper-type">Type</label><select id="paper-type"><option value="all">All types</option><option value="journal">Journal articles</option><option value="conference">Conference papers</option><option value="review">Under review &amp; preprints</option></select>'
               f'<label class="sr-only" for="paper-year">Year</label><select id="paper-year"><option value="all">All years</option>{"".join(f"<option>{y}</option>" for y in years)}</select>'
               f'<div class="topic-row">{buttons}</div></form>'
               f'<p class="results" id="paper-count" role="status">{len(PAPERS)} publications</p>')
    groups = "".join(f'<section class="year-group" data-year-group="{y}"><h2 class="year">{y}</h2><div class="paper-list">'
                     + "".join(paper_card(p, "../") for p in by_type_then_order(p for p in PAPERS if p["year"] == y)) + "</div></section>" for y in years)
    body = (page_head("Publications", "Journal articles, conference papers and preprints by lab members. Lab members are shown in bold; each entry links its paper, project page and code.", "Research output")
            + f'<div class="shell section">{toolbar}{groups}<p class="empty" id="paper-empty" hidden>No matching publications. Try another keyword.</p></div>')
    render("publications", "Publications", "Publications of PAIRS Lab in SLAM, robot learning, navigation and robot vision.", body)


def project_ring(items, label):
    """Projects in the same 3D ring as Members, with 4:3 cards (as on Lab Life) and the details below."""
    n = len(items)
    cards = "".join(f'<button class="carousel-card" type="button" data-card aria-label="Show {esc(p["title"])}">'
                    + (f'<span class="carousel-photo"><video autoplay muted loop playsinline preload="metadata" poster="../{esc(fresh(p["image"]))}" aria-label="{esc(p["title"])}"><source src="../{esc(p["video"])}" type="video/mp4"></video></span>' if p.get("video") else
                       f'<span class="carousel-photo"><img src="../{esc(fresh(p["image"]))}" alt="{esc(p["title"])}" loading="eager" decoding="async"></span>')
                    + f'<span class="carousel-name">{esc(p["title"])}</span></button>' for p in items)
    dots = "".join(f'<button type="button" data-dot aria-label="Show {esc(p["title"])}"></button>' for p in items)
    details = ""
    for p in items:
        kicker = " · ".join(x for x in [p.get("program"), p.get("period"), p.get("status")] if x)
        meta = "".join(f"<dt>{lab}</dt><dd>{esc(p[k])}</dd>" for k, lab in (("grant", "Call"), ("role", "Participation")) if p.get(k))
        details += (f'<article class="carousel-detail project-detail" id="{esc(p["id"])}" data-detail><p class="carousel-role">{esc(kicker)}</p><h2>{esc(p["title"])}</h2>'
                    f'<p class="carousel-bio">{esc(p["description"])}</p>' + (f'<dl class="meta-list">{meta}</dl>' if meta else "")
                    + (f'<p class="muted">{esc(p["tools"])}</p>' if p.get("tools") else "") + project_papers(p) + project_links(p) + "</article>")
    return (f'<div class="carousel carousel-wide" data-carousel tabindex="0" aria-roledescription="carousel" aria-label="{esc(label)}">'
            f'<div class="carousel-stage" data-stage>{cards}</div>'
            f'<button class="carousel-arrow carousel-prev" type="button" data-prev aria-label="Previous project">◀</button>'
            f'<button class="carousel-arrow carousel-next" type="button" data-next aria-label="Next project">▶</button>'
            f'<div class="carousel-dots" data-dots>{dots}</div></div>'
            f'<div class="carousel-details" aria-live="polite">{details}</div>')


def project_papers(p):
    """Lab papers from this project, linked to their project page (or the publication list)."""
    items = []
    for pid in p.get("papers", []):
        paper = next(x for x in PAPERS if x["id"] == pid)
        url = paper["links"].get("website") or f'../publications/#{pid}'
        name = paper["title"].split(":")[0]
        name = name if len(name) <= 40 else paper["title"]  # short names (SafeGuard ASF) for named systems, full titles otherwise
        items.append(f'<li><a href="{esc(url)}">{esc(name)}</a></li>')
    return f'<p class="project-papers-label">Papers</p><ul class="project-papers">{"".join(items)}</ul>' if items else ""


def project_links(p):
    labels = (("website", "Homepage"), ("github", "GitHub"))
    links = (f'<a class="chip-link chip-primary" href="../{esc(p["page"])}">Project page {ARROW}</a>' if p.get("page") else "") + "".join(
        f'<a class="chip-link" href="{esc(p["links"][k])}">{label} {EXT}</a>' for k, label in labels if p.get("links", {}).get(k))
    return f'<div class="chips">{links}</div>' if links else ""


def projects():
    P = LAB["projects"]
    ongoing = (project_ring(P["ongoing"], "Ongoing projects") if P["ongoing"] else
               '<div class="notice"><h3>Coming soon</h3><p>Current projects will be listed here when they are announced.</p></div>')
    body = (page_head("Projects", "Ongoing and past projects of the lab, including funded research.", "Projects")
            + f'<div class="shell"><section class="section" id="ongoing">{section_head("Ongoing projects", kicker="01 / Now")}{ongoing}</section>'
            f'<section class="section" id="past">{section_head("Past projects", kicker="02 / Completed")}{project_ring(P["past"], "Past projects")}</section></div>')
    render("projects", "Projects", "Ongoing and past projects of PAIRS Lab.", body)


def strike_robot():
    """Detail page of the Strike Robot project: one section per sub-problem, with its solution, links and demo videos."""
    D = json.loads((ROOT / "data/strike_robot.json").read_text(encoding="utf-8"))
    pre, media = "../../", "images/projects/strike-robot/"

    def video(src, poster, title, text, post=None, date="", also=None):
        src_link = (f' <a href="{esc(post)}">{esc(date[:7])} post {EXT}</a>' if post else "") + (f' <a href="{esc(also)}">repost {EXT}</a>' if also else "")
        return (f'<figure class="demo"><video controls muted playsinline preload="none" poster="{pre}{esc(fresh(poster))}"><source src="{pre}{esc(src)}" type="video/mp4"></video>'
                f'<figcaption><strong>{esc(title)}</strong>{esc(text)}{src_link}</figcaption></figure>')

    def links(ls):
        return '<div class="chips">' + "".join(f'<a class="chip-link" href="{esc(u)}">{esc(k)} {EXT}</a>' for k, u in ls.items()) + "</div>" if ls else ""

    toc = "".join(f'<a class="chip-link" href="#{esc(sec["id"])}">{esc(sec["title"])}</a>' for sec in D["sections"])
    secs = ""
    for i, sec in enumerate(D["sections"], 1):
        feats = ""
        if sec.get("features"):
            fm = sec.get("feature_media", [])
            feats = '<div class="sr-features">' + "".join(
                f'<div class="sr-feature">' + (f'<video autoplay muted loop playsinline preload="none" poster="{pre}{esc(fresh(media + fm[k] + ".jpg"))}" aria-hidden="true"><source src="{pre}{media}{esc(fm[k])}.mp4" type="video/mp4"></video>' if k < len(fm) else "")
                + f'<h4>{esc(t)}</h4><p>{esc(x)}</p></div>' for k, (t, x) in enumerate(sec["features"])) + "</div>"
        vids = [video(media + v["id"] + ".mp4", media + v["id"] + ".jpg", v["title"], v["text"], v["post"], v["date"], v.get("also")) for v in sec["videos"]]
        if sec.get("local_video"):
            lv = sec["local_video"]
            vids.insert(0, video(lv["src"], lv["poster"], lv["title"], lv["text"]))
        grid = f'<div class="demos">{"".join(vids)}</div>' if vids else ""
        kick = "%02d / %s" % (i, sec["problem"])
        secs += (f'<section class="section sr-section" id="{esc(sec["id"])}">{section_head(sec["title"], kicker=kick)}'
                 f'<p class="sr-text">{esc(sec["text"])}</p>{links(sec.get("links", {}))}{feats}{grid}</section>')
    hero = D["hero"]
    body = (page_head(D["title"], esc(D["intro"]), f'Past project · {D["period"]}')
            + f'<div class="shell"><div class="sr-top"><a class="back-link" href="../#past">← All projects</a>{links(D["links"])}</div>'
            f'<figure class="sr-hero"><video autoplay muted loop playsinline poster="{pre}{esc(fresh(media + hero + ".jpg"))}" aria-label="In a simulated factory, a quadruped with an arm on its back finds and walks to a microwave"><source src="{pre}{media}{hero}.mp4" type="video/mp4"></video></figure>'
            f'<nav class="chips sr-toc" aria-label="Sub-projects">{toc}</nav>{secs}'
            f'<p class="muted sr-credit">Videos: <a href="https://x.com/StrikeRobot_ai">Strike Robot</a>; each clip links to its original post. Descriptions follow the posts and strikerobot.ai.</p></div>')
    render("projects/strike-robot", D["title"], "Strike Robot: SR Platform, SR Agentic and their use on humanoids, quadrupeds and arms.", body)


def datasets():
    groups = {}
    for r in LAB.get("robots", []):
        groups.setdefault(r.get("group", "Robots"), []).append(
            {**r, "role": r["category"], "slug": slugify(r["name"]), "bio_text": r["description"], "group": r.get("group", "Robots")})
    machines = ""
    for name, items in groups.items():
        machines += (f'<div class="hw-group"><h3 class="hw-group-title">{esc(name)} <span>{len(items)}</span></h3>'
                     f'{carousel(items, LAB["short_name"] + " " + name.lower(), "../", profiles=False)}</div>')
    if not machines:
        machines = '<p class="notice">Our robot platforms, sensors and computing infrastructure will be listed here soon.</p>'
    tools = "".join(f'<article class="card"><p class="kicker">{esc(t["kicker"])}</p><h3>{esc(t["name"])}</h3><p>{esc(t["text"])}</p>'
                    f'<div class="chips"><a class="chip-link" href="{esc(t["url"])}">{esc(t["label"])} {EXT}</a></div></article>' for t in LAB.get("tools", []))
    tools = (f'<section class="section" id="tools">{section_head("Research Tools", kicker="02 / Tools")}<div class="card-grid">{tools}</div></section>' if tools else "")
    body = (page_head("Resources", "Research datasets, research tools, robot platforms and computing hardware of the lab.", "Open research")
            + f'<div class="shell"><section class="section" id="datasets">{section_head("Datasets", kicker="01 / Data")}'
            f'<div class="notice"><p class="kicker">Dataset releases</p><h3>Coming soon</h3>'
            f'<p>Dataset download links will be listed here when available. For resources associated with an existing paper, see its project page and repository.</p>'
            f'<div class="chips"><a class="chip-link" href="mailto:{esc(LAB["email"])}?subject=Research%20dataset%20inquiry">Ask about research data {EXT}</a>'
            f'<a class="chip-link" href="../publications/">Code is linked from each publication {ARROW}</a><a class="chip-link" href="{esc(LAB["github"])}">GitHub organization {EXT}</a></div></div>'
            f'<p class="muted">Please consult each repository for its license, usage instructions and citation information.</p></section>{tools}'
            f'<section class="section resources-panel" id="resources">{section_head("Robot Platforms & Computing", kicker=("03" if tools else "02") + " / Hardware")}{machines}</section></div>')
    render("datasets", "Resources", "Research datasets, research tools, robot platforms and infrastructure of PAIRS Lab.", body)


def life():
    """Lab Life: one section per event (data/life.json), newest first, with a photo gallery."""
    events = ""
    for e in LIFE:
        n = len(e["photos"])
        cards = "".join(f'<button class="carousel-card" type="button" data-card aria-label="Show photo {i + 1} of {n}">'
                        f'<span class="carousel-photo"><img src="../{esc(fresh(ph["src"]))}" alt="{esc(ph["alt"])}" width="1600" height="1200" loading="{"eager" if i < 6 else "lazy"}" decoding="async"></span></button>'
                        for i, ph in enumerate(e["photos"]))
        dots = "".join(f'<button type="button" data-dot aria-label="Show photo {i + 1} of {n}"></button>' for i in range(n))
        details = "".join(f'<p class="carousel-detail life-caption" data-detail>{esc(ph["alt"])}</p>' for ph in e["photos"])
        ring = (f'<div class="carousel carousel-wide" data-carousel tabindex="0" aria-roledescription="carousel" aria-label="{esc(e["title"])} photos">'
                f'<div class="carousel-stage" data-stage>{cards}</div>'
                f'<button class="carousel-arrow carousel-prev" type="button" data-prev aria-label="Previous photo">◀</button>'
                f'<button class="carousel-arrow carousel-next" type="button" data-next aria-label="Next photo">▶</button>'
                f'<div class="carousel-dots" data-dots>{dots}</div></div>'
                f'<div class="carousel-details" aria-live="polite">{details}</div>')
        events += (f'<section class="life-event" id="{esc(e["id"])}"><div class="life-head"><p class="kicker">{esc(e["date"])} · {esc(e["place"])}</p>'
                   f'<h2>{esc(e["title"])}</h2><p>{esc(e["text"])}</p></div>{ring}</section>')
    body = (page_head("Lab Life", "Dinners, celebrations and trips: the people of PAIRS Lab outside the lab.", "Beyond research")
            + f'<div class="shell section">{events}</div>')
    render("life", "Lab Life", "Gatherings and events of PAIRS Lab.", body)


def news():
    years = sorted({n["date"][:4] for n in NEWS}, reverse=True)
    body = page_head("News", "Papers, awards and other updates from the lab.", "Lab updates") + '<div class="shell section">' + "".join(
        f'<section class="year-group"><h2 class="year">{y}</h2><ul class="news-list">{news_items([n for n in NEWS if n["date"].startswith(y)], "../")}</ul></section>' for y in years) + "</div>"
    render("news", "News", "News from PAIRS Lab.", body)


# ---------- people ----------

def a_or_an(words):
    return ("an " if words[:1].upper() in "AEIOU" else "a ") + words


GRADE_LEVEL = {"D": "PhD", "M": "Master's", "E": "Engineering", "B": "Bachelor's"}  # E: engineer program, B: bachelor program
ORDINALS = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth"]


def member_role(m, g):
    """Role line; "grade": "M1" gives "First-year Master's Student" (alumni have no grade)."""
    grade = re.fullmatch(r"([DMEB])([1-6])", m.get("grade", ""))
    if grade:
        return f'{ORDINALS[int(grade[2]) - 1]}-year {GRADE_LEVEL[grade[1]]} Student'
    return m.get("role") or g["role"]


def member_records():
    """Flatten people groups and add slug, role, papers and a factual default bio.
    A person may be listed twice, e.g. a master's student who is also a Robotics Engineer alumnus: both cards
    share one profile page, and the photo, links, aliases and awards of either entry."""
    shared = {}
    for g in LAB["people"]:
        for m in g["members"]:
            s = shared.setdefault(slugify(m["name"]), {"awards": [], "aliases": []})
            s.update({k: m[k] for k in ("image", "url", "links") if m.get(k) and k not in s})
            for k in ("awards", "aliases"):
                s[k] += [x for x in m.get(k, []) if x not in s[k]]
            if g["group"] == "Alumni":
                s.setdefault("alumni", m)
            else:
                s.setdefault("current", member_role(m, g))
    records, seen = [], set()
    for g in LAB["people"]:
        for m in g["members"]:
            slug = slugify(m["name"])
            s = shared[slug]
            m = {**{k: v for k, v in s.items() if k in ("image", "url", "links")}, **m, "awards": s["awards"], "aliases": s["aliases"]}
            keys = {name_key(n) for n in [m["name"], *m["aliases"]]}
            papers = [p for p in PAPERS if keys & {name_key(a) for a in p["authors"]}] if m.get("match_papers", True) else []
            topics = [t for t, _ in Counter(t for p in papers for t in p["topics"]).most_common(3)]
            role = member_role(m, g)
            alum = s.get("alumni", {})
            grad = f'{a_or_an(alum["degree"])} in {alum["year"]}' if alum.get("degree") and alum.get("year") else ""  # "a Robotics Engineer in 2024"
            if m.get("bio"):
                bio = m["bio"]
            elif g["group"] == "Alumni" and s.get("current") and grad:
                bio = f'{m["name"]} graduated as {grad} and continues at {LAB["short_name"]} as {a_or_an(s["current"].lower())}.'
            elif g["group"] == "Alumni":
                bio = (f'{m["name"]} is a former member of {LAB["short_name"]}'
                       + (f' who graduated as {grad}' + (f' and is now at {m["note"]}.' if m.get("note") else ".") if grad else
                          (f', class of {m["year"]}' if m.get("year") else "") + (f', now at {m["note"]}.' if m.get("note") else ".")))
            else:
                bio = (f'{m["name"]} is {a_or_an(role.lower())} at {LAB["short_name"]}, {LAB["affiliation"]["institution_short"]}'
                       + (f', after graduating as {grad}.' if grad else "."))
            if papers and not m.get("bio"):
                words = [" ".join(w if w[:2].isupper() else w.lower() for w in t.split()) for t in topics]
                listed = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
                bio += f' {len(papers)} lab publication{"s" if len(papers) > 1 else ""} on {listed}.'
            if g["group"] == "Alumni" and m.get("year"):  # "year": the graduation year, or the year the member left the lab
                role += f' · {m["degree"]} {m["year"]}' if m.get("degree") else f' · Class of {m["year"]}'
            anchor = slug if slug not in seen else f'{slug}-{slugify(g["group"])}'  # the second card of a person needs its own id
            seen.add(slug)
            records.append({**m, "group": g["group"], "role": role, "slug": slug, "anchor": anchor, "profile": anchor == slug,
                            "papers": papers, "bio_text": bio, "image": m.get("image") or "images/people/default.svg"})
    return records


AWARD_ICON = ('<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
              'stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="6"/><path d="M15.5 12.9 17 22l-5-3-5 3 1.5-9.1"/></svg>')


def awards_list(r):
    return (f'<ul class="awards" aria-label="Awards">{"".join(f"<li>{AWARD_ICON}{esc(a)}</li>" for a in r["awards"])}</ul>'
            if r.get("awards") else "")


TROPHY_ICON = ('<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
               'stroke-linejoin="round" aria-hidden="true"><path d="M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M7 6H4v1a3 3 0 0 0 3 3"/>'
               '<path d="M17 6h3v1a3 3 0 0 1-3 3"/><path d="M12 14v6"/><path d="M8 20h8"/></svg>')
AWARD_ORDER = {"Valedictorian": 0, "Best Thesis Award": 1}


def and_join(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def awards_board(records):
    """Student awards on the Members page, by year: members' graduation awards ("awards": "Valedictorian 2026")
    and the lab's competition prizes (student_awards). Counts on top, one card per year."""
    won, seen = {}, set()
    for r in records:
        if r["slug"] not in seen:  # a person listed twice shares one awards list
            seen.add(r["slug"])
            for a in r["awards"]:
                title, year = re.fullmatch(r"(.+) (\d{4})", a).groups()
                won.setdefault((int(year), title), []).append(f'<a href="{esc(r["slug"])}/">{esc(r["name"])}</a>')
    comp = LAB["student_awards"]
    prizes = [(int(y), place) for place, y in (re.fullmatch(r"(.+), (\d{4})", x).groups() for x in comp["items"])]

    def row(icon, title, who):
        return f'<li><span class="award-icon">{icon}</span><span><b>{esc(title)}</b><span class="award-who">{who}</span></span></li>'

    cards = ""
    for y in sorted({y for y, _ in won} | {y for y, _ in prizes}, reverse=True):
        rows = [row(AWARD_ICON, t, and_join(names)) for (yy, t), names in sorted(won.items(), key=lambda kv: AWARD_ORDER.get(kv[0][1], 9)) if yy == y]
        rows += [row(TROPHY_ICON, comp["title"], f'{esc(place)}, {esc(comp["host"])}') for yy, place in prizes if yy == y]
        cards += f'<article class="award-year"><h3>{y}</h3><ul>{"".join(rows)}</ul></article>'
    counts = Counter()
    for (_, t), names in won.items():
        counts[t] += len(names)
    stats = [(n, t) for t, n in sorted(counts.items(), key=lambda kv: AWARD_ORDER.get(kv[0], 9))] + [(len(prizes), "Competition prize")]
    stats = "".join(f'<p><strong>{n}</strong><span>{esc(t[0] + t[1:].lower())}{"s" if n != 1 else ""}</span></p>' for n, t in stats)
    return (f'<section class="notice awards-board" aria-labelledby="student-awards"><div class="awards-head"><div>'
            f'<p class="kicker">Recognition</p><h2 id="student-awards">Student awards</h2>'
            f'<p class="awards-intro">Graduation awards of our members and prizes at the {esc(comp["title"])} of {esc(comp["host"])}.</p></div>'
            f'<div class="award-stats">{stats}</div></div><div class="award-years">{cards}</div>'
            f'<a class="text-link" href="../join/">Join the lab {ARROW}</a></section>')


def carousel(records, label, prefix, profiles=True):
    cards = "".join(f'<button class="carousel-card" type="button" data-card aria-label="Show {esc(r["name"])}">'
                    f'<span class="carousel-photo{" is-contain" if r.get("fit") == "contain" else ""}"><img src="{prefix}{esc(r["image"])}" alt="" loading="{"eager" if i < 6 else "lazy"}" decoding="async"></span>'
                    f'<span class="carousel-name">{esc(r["name"])}</span></button>' for i, r in enumerate(records))
    dots = "".join(f'<button type="button" data-dot aria-label="Show {esc(r["name"])}"></button>' for r in records)
    details = ""
    for r in records:
        if r["group"] == "Staff":
            heading = f'<h2 class="carousel-lead-title"><span>{esc(r["role"])}:</span> {esc(r["name"])}</h2>'
        else:
            heading = f'<p class="carousel-role">{esc(r["role"])}</p><h2>{esc(r["name"])}</h2>'
        more = f'<a class="profile-link" href="{esc(r["slug"])}/">View profile {EXT}</a>' if profiles else (
            f'<a class="profile-link" href="{esc(r["url"])}">Learn more {EXT}</a>' if r.get("url") else "")
        details += (f'<article class="carousel-detail" id="{esc(r.get("anchor", r["slug"]))}" data-detail>{heading}{awards_list(r)}'
                    f'<p class="carousel-bio">{esc(r["bio_text"])}</p>{more}</article>')
    return (f'<div class="carousel" data-carousel tabindex="0" aria-roledescription="carousel" aria-label="{esc(label)}">'
            f'<div class="carousel-stage" data-stage>{cards}</div>'
            f'<button class="carousel-arrow carousel-prev" type="button" data-prev aria-label="Previous member">◀</button>'
            f'<button class="carousel-arrow carousel-next" type="button" data-next aria-label="Next member">▶</button>'
            f'<div class="carousel-dots" data-dots>{dots}</div></div>'
            f'<div class="carousel-details" aria-live="polite">{details}</div>')


def people():
    records = member_records()
    current = [r for r in records if r["group"] != "Alumni"]
    alumni = [r for r in records if r["group"] == "Alumni"]
    search = ('<div class="member-search" data-member-search hidden><label for="member-search">Find a member</label>'
              '<input id="member-search" type="search" role="combobox" autocomplete="off" spellcheck="false" placeholder="Search by name…" '
              'aria-autocomplete="list" aria-expanded="false" aria-controls="member-search-results">'
              '<div class="member-search-popup" hidden><div id="member-search-results" role="listbox" aria-label="Members"></div>'
              '<p class="member-search-empty" role="status" hidden>No matching members. Try another name.</p></div></div>')
    rings, n = "", 0
    for g in LAB["people"]:
        members = [r for r in current if r["group"] == g["group"]]
        if not members:
            continue  # e.g. PhD Students appears once it has members
        n += 1
        rings += (f'<section class="member-group" id="group-{slugify(g["group"])}"><div class="panel-heading">'
                  f'<p class="kicker">0{n} / {esc(g["group"])}</p><h2>{esc(g["group"])}</h2></div>'
                  f'{carousel(members, LAB["short_name"] + " " + g["group"].lower(), "../")}</section>')
    body = f'''<section class="members-page"><div class="shell">
<header class="members-intro"><h1>Members</h1><p>Meet the staff, students and alumni of {esc(LAB["short_name"])}.</p></header>
<div class="member-tabs" role="tablist" aria-label="Choose directory">
<button class="is-active" type="button" role="tab" aria-selected="true" aria-controls="panel-people" data-tab="people">People</button>
<button type="button" role="tab" aria-selected="false" aria-controls="panel-alumni" data-tab="alumni">Alumni</button>
</div>
<section class="member-panel" id="panel-people" role="tabpanel" data-panel="people">
{search}
{rings}
</section>
<section class="member-panel" id="panel-alumni" role="tabpanel" data-panel="alumni">
<div class="panel-heading"><p class="kicker">Former members</p><h2>Alumni</h2></div>
{carousel(alumni, LAB["short_name"] + " alumni", "../")}
</section>
{awards_board(records)}
</div></section>'''
    render("people", "Members", "Faculty, students and alumni of PAIRS Lab.", body)
    for r in records:
        if r["profile"]:  # one page per person, from their first (current) entry
            profile(r)


PROFILE_LINKS = [("website", "Personal website"), ("scholar", "Google Scholar"), ("orcid", "ORCID"), ("github", "GitHub")]


def profile(r):
    prefix = "../../"
    if r.get("links"):
        link = "".join(f'<a class="chip-link" href="{esc(r["links"][k])}">{label} {EXT}</a>' for k, label in PROFILE_LINKS if r["links"].get(k))
    else:
        link = f'<a class="chip-link" href="{esc(r["url"])}">{"Personal website" if "scholar.google" not in r["url"] else "Google Scholar"} {EXT}</a>' if r.get("url") else ""
    topics = "".join(f'<span class="tag">{esc(t)}</span>' for t, _ in Counter(t for p in r["papers"] for t in p["topics"]).most_common(6))
    papers = "".join(paper_card(p, prefix, compact=True) for p in sorted(r["papers"], key=lambda p: (-p["year"], TYPE_ORDER[p["type"]])))
    pubs = (f'<section class="section-tight">{section_head("Lab publications")}<div class="paper-list compact">{papers}</div></section>' if papers else "")
    body = (f'<section class="profile"><div class="shell"><a class="back-link" href="../">← All members</a><div class="profile-grid">'
            f'<img class="profile-photo" src="{prefix}{esc(r["image"])}" alt="{esc(r["name"])}" width="280" height="280">'
            f'<div><p class="kicker">{esc(r["role"])}</p><h1>{esc(r["name"])}</h1>' + (f'<p class="muted">{esc(r["note"])}</p>' if r.get("note") else "")
            + f'{awards_list(r)}<p class="profile-bio">{esc(r["bio_text"])}</p><div class="tags">{topics}</div><div class="chips profile-links">{link}</div></div></div>{pubs}</div></section>')
    render(f'people/{r["slug"]}', r["name"], r["bio_text"], body)


def position_tags(p):
    return "".join('<span class="tag">' + esc(t) + "</span>" for t in p.get("tags", [p.get("tag", "")]) if t)


def join():
    office = LAB["office"]
    aff = LAB["affiliation"]
    cards = "".join(f'<article class="position"><span class="direction-num">0{i}</span><h3>{esc(p["title"])}</h3><p>{esc(p["text"])}</p><p class="tags">{position_tags(p)}</p></article>'
                    for i, p in enumerate(LAB["positions"], 1))
    body = (page_head(f'Join {LAB["short_name"]}', "Information for prospective students, research visitors and collaborators.", "Work with us")
            + f'<div class="shell"><section class="section notice"><p class="kicker">Position announcements</p><h2>Future opportunities</h2>'
            f'<p>Specific positions, funding details and application deadlines will be posted here when announced.</p></section>'
            f'<section class="section">{section_head("Who can join")}<div class="position-grid">{cards}</div></section>'
            f'<section class="section two-col"><div><h2>Research topics</h2><ul class="topic-list">{"".join(f"<li>{esc(t)}</li>" for t in LAB["join_topics"])}</ul></div>'
            f'<div><h2>In your inquiry</h2><p>A brief introduction, your research interests, and links to relevant projects or publications will help start the discussion. Please write in English.</p>'
            f'<a class="button" href="mailto:{esc(LAB["email"])}?subject=PAIRS%20Lab%20inquiry">Email us {EXT}</a></div></section>'
            f'<section class="section two-col" id="contact"><div><h2>Contact</h2>{contact_links()}'
            f'<address>Room {esc(office["room"])}, {esc(office["building"])}<br>{esc(aff["institution"])}<br>{esc(office["city"])}</address>'
            f'<p class="chips"><a class="chip-link" href="{esc(office["maps_url"])}">Google Maps {EXT}</a><a class="chip-link" href="{esc(aff["institution_url"])}">{esc(aff["institution_short"])} admissions &amp; info {EXT}</a></p></div>'
            f'<iframe class="map" title="Map of {esc(aff["institution_short"])}" src="{esc(office["embed_url"])}" loading="lazy" referrerpolicy="no-referrer-when-downgrade"></iframe></section></div>')
    render("join", "Join Us", "Open positions and research inquiries at PAIRS Lab.", body)


def main():
    if not (ROOT / LAB["hero_image"]).is_file():
        print(f"note: {LAB['hero_image']} not found; the home hero uses a plain color.")
    profiles = ROOT / "people"
    if profiles.is_dir():  # drop profile pages of people who were removed from data/lab.json
        keep = {slugify(m["name"]) for g in LAB["people"] for m in g["members"]}
        for d in profiles.iterdir():
            if d.is_dir() and d.name not in keep:
                shutil.rmtree(d)
    make_direction_figures.main()
    for build in (home, research, publications, projects, strike_robot, datasets, news, life, people, join):
        build()
    if MASCOTS:
        mascots_page()
    seo_files()
    print(f"Built {len(PAGES)} pages and {len({slugify(m['name']) for g in LAB['people'] for m in g['members']})} member profiles from {len(PAPERS)} publications and {len(NEWS)} news items.")


if __name__ == "__main__":
    main()
