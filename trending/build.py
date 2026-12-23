"""Build the static API and the website into one output directory."""
import datetime
import html
from heapq import nlargest
import json
import os
import re
import shutil
import urllib.request
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from . import collections, hn, rank, store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_URL_OVERRIDE = os.environ.get("TRENDING_SITE_URL")
SITE_URL = (SITE_URL_OVERRIDE or "https://trending.co").rstrip("/")
REPO_URL = (os.environ.get("TRENDING_REPO_URL") or "https://github.com/mitchellfarley/trending").rstrip("/")
BEHIND_AFTER_HOURS = 48  # a day closes, then its snapshot is read and published; later than this is "behind"
OWN_STARS_SHOWN_FROM = 25  # below this the project's own star count stays off the home page
LANGUAGE_MIN_REPOS = 150  # languages with fewer tracked repos get no list of their own
PERIOD_LABEL = {"daily": "Today", "weekly": "This week", "monthly": "This month"}
PERIOD_WORDS = {"daily": "the last day", "weekly": "the last 7 days", "monthly": "the last 30 days"}


def slugify(text):
    text = text.lower().replace("+", "p").replace("#", "sharp")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def write_json(out, path, doc):
    full = os.path.join(out, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))


def write_text(out, path, text):
    full = os.path.join(out, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        fh.write(text)


def atom_feed(data, repos, generated):
    """Build one Atom entry per stored snapshot, newest first."""
    days = store.snapshot_days(data)
    home_url = f"{SITE_URL}/"
    feed_url = f"{home_url}feed.xml"

    def day_end(day):
        return f"{store.day_add(day, 1)}T{store.DAY_ENDS_UTC_HOUR:02d}:00:00Z"

    feed = ET.Element("feed", xmlns="http://www.w3.org/2005/Atom")
    ET.SubElement(feed, "title").text = "Trending on GitHub"
    ET.SubElement(feed, "id").text = feed_url
    ET.SubElement(feed, "updated").text = day_end(days[-1]) if days else generated
    ET.SubElement(ET.SubElement(feed, "author"), "name").text = "trending.co"
    ET.SubElement(feed, "link", rel="self", href=feed_url, type="application/atom+xml")
    ET.SubElement(feed, "link", rel="alternate", href=home_url)

    # Keep only two snapshots in memory. A gap is not a one-day gain.
    today = store.load_snapshot(data, days[-1]) if days else {}
    for i in range(len(days) - 1, -1, -1):
        day = days[i]
        previous = store.load_snapshot(data, days[i - 1]) if i else {}
        rows = []
        if i and days[i - 1] == store.day_add(day, -1):
            rows = (
                (stars - previous[rid][0], stars, rid)
                for rid, (stars, _) in today.items()
                if rid in previous and rid in repos and not repos[rid].archived and stars > previous[rid][0]
            )
        top = nlargest(10, rows)
        entry = ET.SubElement(feed, "entry")
        ET.SubElement(entry, "title").text = f"Trending on GitHub: {day}"
        ET.SubElement(entry, "id").text = f"{feed_url}#{day}"
        ET.SubElement(entry, "updated").text = day_end(day)
        ET.SubElement(entry, "content", type="text").text = (
            "\n".join(f"{n}. {repos[rid].name} (+{gain:,} stars)" for n, (gain, _, rid) in enumerate(top, 1))
            or "No positive one-day gains from comparable snapshots."
        )
        today = previous
    return ET.tostring(feed, encoding="unicode", xml_declaration=True) + "\n"


def project_stats(repos, series):
    """Stars and forks of this project's own repository, for the home page.

    Uses the latest snapshot. With TRENDING_LIVE_COUNTS set (the scheduled jobs do) it asks the API for the current
    numbers so the page is not a day behind, and falls back to the snapshot.
    """
    name = "/".join(urlsplit(REPO_URL).path.strip("/").split("/")[:2])
    stats = None
    repo = next((r for r in repos.values() if r.name.lower() == name.lower()), None)
    s = series.get(repo.id) if repo else None
    if s:
        stats = {"stars": s.totals[-1], "forks": s.latest_forks() or 0}
    if os.environ.get("TRENDING_LIVE_COUNTS") and "github.com" in REPO_URL:
        try:
            request = urllib.request.Request(f"https://api.github.com/repos/{name}", headers={"User-Agent": "trending"})
            token = os.environ.get("GITHUB_TOKEN")
            if token:
                request.add_header("Authorization", f"Bearer {token}")
            with urllib.request.urlopen(request, timeout=10) as response:
                doc = json.load(response)
            stats = {"stars": doc["stargazers_count"], "forks": doc["forks_count"]}
        except (OSError, KeyError, ValueError):
            pass
    return stats


def build(data, out, log=print):
    repos = store.load_repos(data)
    latest, series = rank.build_series(data, log=log)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    generated = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    envelope = {"day": latest, "generated": generated, "source": SITE_URL, "license": "CC0-1.0"}

    # Hacker News stories are attached to entries after ranking; they never affect the order.
    by_name = {r.name.lower(): r for r in repos.values()}
    stories = hn.best_by_repo(store.load_hn(data), latest) if latest else {}

    def with_hn(items):
        for item in items:
            repo = by_name.get(item["repo"].lower())
            item["hn"] = stories.get(repo.id) if repo else None
        return items

    # Rankings
    lists = {}
    for period in rank.PERIODS:
        lists[period] = with_hn(rank.trending(repos, series, period))
        write_json(out, f"api/v1/trending/{period}.json", dict(envelope, period=period, items=lists[period]))
        write_text(out, f"card/{period}.svg", card(f"Trending {PERIOD_LABEL[period].lower()}", lists[period], latest))
        write_json(out, f"api/v1/breakout/{period}.json",
                   dict(envelope, period=period, items=with_hn(rank.breakout(repos, series, period))))
    counts = {}
    for repo in repos.values():
        if repo.language:
            counts[repo.language] = counts.get(repo.language, 0) + 1
    languages = sorted((l for l, n in counts.items() if n >= LANGUAGE_MIN_REPOS), key=str.lower)
    with_history = {}  # weekly and monthly lists can only include these
    for rid, s in series.items():
        if len(s.totals) > 7 and rid in repos and repos[rid].language:
            with_history[repos[rid].language] = with_history.get(repos[rid].language, 0) + 1
    lang_index = []
    for language in languages:
        slug = slugify(language)
        lang_index.append({"language": language, "slug": slug, "repos": counts[language],
                           "with_history": with_history.get(language, 0)})
        for period in rank.PERIODS:
            items = with_hn(rank.trending(repos, series, period, language=language, limit=50))
            write_json(out, f"api/v1/trending/{period}/{slug}.json",
                       dict(envelope, period=period, language=language, items=items))
            write_text(out, f"card/{period}/{slug}.svg",
                       card(f"Trending {PERIOD_LABEL[period].lower()} · {language}", items, latest))
    write_json(out, "api/v1/languages.json", dict(envelope, items=lang_index))

    # Discussions, most points first
    discussed = []
    for rid, story in stories.items():
        repo, s = repos.get(rid), series.get(rid)
        if repo is not None:
            discussed.append({"repo": repo.name, "url": "https://github.com/" + repo.name,
                              "stars": s.totals[-1] if s else repo.stars,
                              "gained_7d": s.gained(7) if s else None, "hn": story})
    discussed.sort(key=lambda i: (-i["hn"]["points"], i["repo"].lower()))
    write_json(out, "api/v1/hn.json", dict(envelope, items=discussed))

    # Collections
    cols = []
    for col in collections.load():
        items = []
        for name in col["repos"]:
            repo = by_name.get(name.lower())
            s = series.get(repo.id) if repo else None
            item = {"repo": repo.name if repo else name, "url": "https://github.com/" + (repo.name if repo else name),
                    "description": repo.description if repo else "", "language": (repo.language or None) if repo else None,
                    "stars": s.totals[-1] if s else (repo.stars if repo else None),
                    "gained_7d": s.gained(7) if s else None, "gained_30d": s.gained(30) if s else None,
                    "forks": s.latest_forks() if s else None,
                    "forks_gained_7d": s.forks_gained(7) if s else None,
                    "forks_gained_30d": s.forks_gained(30) if s else None}
            items.append(item)
        with_hn(items)
        items.sort(key=lambda i: (-(i["gained_30d"] if i["gained_30d"] is not None else -10**9), -(i["stars"] or 0)))
        doc = dict(envelope, slug=col["slug"], name=col["name"], description=col["description"], items=items)
        write_json(out, f"api/v1/collections/{col['slug']}.json", doc)
        cols.append(doc)
    write_json(out, "api/v1/collections.json", dict(envelope, items=[
        {"slug": c["slug"], "name": c["name"], "description": c["description"], "repos": len(c["items"])} for c in cols]))

    # Per-repository series, sharded so one small file answers any chart request
    shards = {}
    for rid, s in series.items():
        repo = repos.get(rid)
        if repo is None:
            continue
        totals = s.totals
        shards.setdefault(store.series_shard(repo.name), {})[repo.name.lower()] = {
            "repo": repo.name, "start": s.start, "first": totals[0],
            "gains": [b - a for a, b in zip(totals, totals[1:])],
        }
    for shard in range(store.SERIES_SHARDS):
        write_json(out, f"api/v1/series/{shard:04d}.json", dict(day=latest, repos=shards.get(shard, {})))

    reads = store.load_reads(data)
    meta = dict(envelope, snapshot_read=reads[latest][1] if latest in reads else None, tracked=len(repos), with_history=sum(1 for s in series.values() if len(s.totals) > 7), collections=len(cols),
                languages=len(languages), repo=REPO_URL, project=project_stats(repos, series))
    write_json(out, "api/v1/meta.json", meta)

    # Website
    shutil.copy(os.path.join(ROOT, "site", "style.css"), os.path.join(out, "style.css"))
    for extra in ("favicon.svg", "og.png", "robots.txt"):
        src = os.path.join(ROOT, "site", extra)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(out, extra))
    write_text(out, ".nojekyll", "")
    write_text(out, "feed.xml", atom_feed(data, repos, generated))
    write_text(out, "index.html", page_home(meta, lists, series, repos, cols, discussed))
    write_text(out, "collections/index.html", page_collections(meta, cols))
    for col in cols:
        write_text(out, f"collections/{col['slug']}/index.html", page_collection(meta, col))
    write_text(out, "404.html", page_404(meta))
    log(f"build: {len(repos)} tracked, {len(series)} with history, {len(cols)} collections, day {latest}")


# ---------- Cards ----------

CARD_STYLE = ('svg{--bg:#ffffff;--fg:#16181d;--muted:#666c78;--line:#e6e8ec;--accent:#e8470f;--up:#1a7f37;'
              'font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}'
              '@media (prefers-color-scheme: dark){svg{--bg:#0e1014;--fg:#e8eaee;--muted:#9299a6;--line:#23272f;'
              '--accent:#ff6a36;--up:#4cc26b}}'
              '.bg{fill:var(--bg);stroke:var(--line)}.fg{fill:var(--fg)}.muted{fill:var(--muted)}'
              '.up{fill:var(--up)}.accent{fill:var(--accent)}.rule{stroke:var(--line)}')
CARD_ROWS = 10


def card(title, items, day):
    """A small SVG list of the top repositories, for embedding in a README or a blog post."""
    width, row, top = 480, 26, 58
    items = items[:CARD_ROWS]
    height = top + row * max(1, len(items)) + 30
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
             f'role="img" aria-label="{esc(title)}"><title>{esc(title)}</title><style>{CARD_STYLE}</style>',
             f'<rect class="bg" x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8"/>',
             f'<text class="fg" x="20" y="31" font-size="16" font-weight="600">{esc(title)}</text>',
             f'<text class="muted" x="{width - 20}" y="31" font-size="12" text-anchor="end">stars gained</text>',
             f'<line class="rule" x1="20" x2="{width - 20}" y1="44" y2="44"/>']
    if not items:
        parts.append(f'<text class="muted" x="20" y="{top + 16}" font-size="13">Not enough history yet.</text>')
    for i, item in enumerate(items):
        y = top + row * i + 16
        name = item["repo"] if len(item["repo"]) <= 44 else item["repo"][:43] + "…"
        parts.append(f'<text class="muted" x="20" y="{y}" font-size="13">{i + 1}</text>'
                     f'<text class="fg" x="46" y="{y}" font-size="13">{esc(name)}</text>'
                     f'<text class="up" x="{width - 20}" y="{y}" font-size="13" font-weight="600" text-anchor="end">'
                     f'+{num(item["gained"])}</text>')
    parts.append(f'<text class="muted" x="20" y="{height - 14}" font-size="11">{esc(day or "")}</text>'
                 f'<text class="accent" x="{width - 20}" y="{height - 14}" font-size="11" text-anchor="end">trending.co</text></svg>')
    return "".join(parts)


# ---------- HTML ----------

def esc(text):
    return html.escape(str(text if text is not None else ""), quote=True)


def num(n):
    return f"{n:,}" if n is not None else "–"


def layout(title, description, body, root, meta, path=""):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{SITE_URL}/{path}">
<link rel="alternate" type="application/atom+xml" title="Trending on GitHub" href="{esc(SITE_URL)}/feed.xml">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{SITE_URL}/{path}">
<meta property="og:image" content="{SITE_URL}/og.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{root}favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{root}style.css">
</head>
<body>
<div class="wrap">
<header class="top">
  <a class="brand" href="{root}">trending <span aria-hidden="true">☄️</span></a>
  <nav><a href="{root}collections/">Collections</a><a href="{REPO_URL}/blob/main/docs/api.md">API</a><a href="{REPO_URL}">GitHub</a></nav>
</header>
{behind_notice(meta)}
{body}
<footer>
  <p>Open source, built in public. Code is MIT, data is CC0. Not affiliated with GitHub.<br>
  Star counts come from the GitHub API. Data through {esc(meta['day'] or 'n/a')}. Days end at 08:00 UTC, as GitHub's do.
  <a href="{REPO_URL}">Source and data</a> · <a href="{REPO_URL}/blob/main/docs/ranking.md">How the ranking works</a></p>
</footer>
</div>
</body>
</html>
"""


def behind_notice(meta):
    """A notice that shows itself when the newest data is old. The page is static, so the visitor's clock decides."""
    day = meta.get("day")
    if not day:
        return ""
    closed = f"{store.day_add(day, 1)}T{store.DAY_ENDS_UTC_HOUR:02d}:00:00Z"  # when that day ended
    return (f'<p class="notice" id="behind" hidden>Updates are behind. The newest data here is from {esc(day)}.</p>'
            f'<script>if(Date.now()-Date.parse("{closed}")>{BEHIND_AFTER_HOURS}*36e5)'
            'document.getElementById("behind").hidden=false;</script>')


def spark(gains):
    if not gains or max(gains) <= 0:
        return ""
    w, h, top = 84.0, 26.0, max(gains)
    step = w / max(1, len(gains) - 1)
    pts = " ".join(f"{'M' if i == 0 else 'L'}{i * step:.1f},{h - 2 - (h - 4) * max(0, g) / top:.1f}" for i, g in enumerate(gains))
    return f'<svg class="spark" viewBox="0 0 84 26" aria-hidden="true"><path d="{pts}"/></svg>'


def hn_link(item):
    story = item.get("hn")
    if not story:
        return ""
    return (f' · <a class="hn" href="{esc(story["url"])}" title="{esc(story["title"])}">'
            f'Hacker News: {num(story["points"])} points, {num(story["comments"])} comments</a>')


def rows(items, by_name, series, gained_key="gained", limit=10):
    if not items:
        return ('<p class="empty">No figures for this period yet. A gain is only shown when the days at both ends of '
                'the period were actually recorded, so this list returns as daily snapshots accumulate.</p>')
    out = ['<ol class="list">']
    for i, item in enumerate(items[:limit]):
        repo = by_name.get(item["repo"].lower())
        s = series.get(repo.id) if repo else None
        chart = spark(s.daily_gains(30)) if s and len(s.totals) > 3 else ""
        meta = " · ".join(x for x in [item.get("language") or "", f"{num(item['stars'])} stars"] if x)
        gained = item.get(gained_key)
        gain = f"<b>+{num(gained)}</b>" if gained is not None and gained >= 0 else f"<b>{num(gained)}</b>"
        out.append(
            f'<li><span class="rank">{i + 1}</span><div><a class="name" href="{esc(item["url"])}">{esc(item["repo"])}</a>'
            f'<p class="desc">{esc(item["description"])}</p><span class="meta">{esc(meta)}{hn_link(item)}</span></div>'
            f'{chart or "<span></span>"}<div class="gain">{gain}<small>stars</small></div></li>')
    out.append("</ol>")
    return "\n".join(out)


def page_home(meta, lists, series, repos, cols, discussed=()):
    by_name = {r.name.lower(): r for r in repos.values()}
    panels = []
    for period in rank.PERIODS:
        panels.append(f'<div class="panel p-{period}"><p class="sub">Most stars gained in {PERIOD_WORDS[period]}.</p>'
                      f'{rows(lists[period], by_name, series)}</div>')
    default = "weekly" if lists["weekly"] else "daily"
    radios = "".join(f'<input class="tab" type="radio" name="period" id="t-{p}"{" checked" if p == default else ""}>'
                     for p in rank.PERIODS)
    labels = "".join(f'<label for="t-{p}">{PERIOD_LABEL[p]}</label>' for p in rank.PERIODS)
    featured = sorted(cols, key=lambda c: -sum((i["gained_30d"] or 0) for i in c["items"]))[:9]
    cards = "".join(f'<a class="card" href="collections/{esc(c["slug"])}/"><b>{esc(c["name"])}</b>'
                    f'<span>{len(c["items"])} repositories</span></a>' for c in featured)
    talk = ""
    if discussed:
        lines = "".join(
            f'<li><a class="name" href="{esc(d["url"])}">{esc(d["repo"])}</a> '
            f'<a class="hn" href="{esc(d["hn"]["url"])}">{esc(d["hn"]["title"])}</a>'
            f'<span class="meta">{num(d["hn"]["points"])} points · {num(d["hn"]["comments"])} comments · {d["hn"]["date"]}</span></li>'
            for d in discussed[:6])
        talk = (f'<h2>Discussed on Hacker News</h2><p class="sub">Tracked repositories with the most-discussed '
                f'stories of the last {hn.DISPLAY_MAX_AGE_DAYS} days. Shown for context; they do not affect the ranking.</p>'
                f'<ul class="talk">{lines}</ul>'
                f'<p class="sub" style="margin-top:14px">All of them are in the <a href="api/v1/hn.json">API</a>.</p>')
    counts = ""
    if meta.get("project"):
        stars, forks = meta["project"]["stars"], meta["project"]["forks"]
        name = "/".join(urlsplit(REPO_URL).path.strip("/").split("/")[:2])
        # A star count is only worth showing once there is something to show.
        shy = "" if stars >= OWN_STARS_SHOWN_FROM else " hidden"
        counts = (f'<a class="count" id="own-stars-link" href="{REPO_URL}/stargazers"{shy}><b id="own-stars">{num(stars)}</b> '
                  f'<span id="own-stars-word">{"star" if stars == 1 else "stars"}</span></a>'
                  f'<a class="count" href="{REPO_URL}/forks"><b id="own-forks">{num(forks)}</b> '
                  f'<span id="own-forks-word">{"fork" if forks == 1 else "forks"}</span></a>')
        if "github.com" in REPO_URL:
            # The built numbers can be an hour old, so the page asks GitHub for the current ones.
            counts += ("<script>fetch(" + json.dumps(f"https://api.github.com/repos/{name}") + ")"
                       ".then(function(r){return r.ok?r.json():null}).then(function(d){if(!d)return;"
                       "[['stars',d.stargazers_count,'star'],['forks',d.forks_count,'fork']].forEach(function(x){"
                       "if(typeof x[1]!=='number')return;"
                       "document.getElementById('own-'+x[0]).textContent=x[1].toLocaleString('en-US');"
                       "document.getElementById('own-'+x[0]+'-word').textContent=x[2]+(x[1]===1?'':'s');});"
                       f"if(d.stargazers_count>={OWN_STARS_SHOWN_FROM})document.getElementById('own-stars-link').hidden=false;}})"
                       ".catch(function(){});</script>")
    # A round figure reads better than an exact count that changes daily; the exact one is in meta.json.
    tracked = (f"more than {num(meta['tracked'] // 1000 * 1000)}" if meta["tracked"] >= 2000
               else num(meta["tracked"]))
    waiting = meta["tracked"] - meta["with_history"]
    progress = (f" Earlier history is loaded for {num(meta['with_history'])} of them so far." if waiting > 0 else "")
    body = f"""
<main>
<h1>What is rising in open source, recorded every day.</h1>
<p class="lede">trending tracks {tracked} GitHub repositories and records their stars every day.
The rankings, the API, the README charts and the data itself are free and open.</p>
<div class="actions">
  <a class="btn primary" href="{REPO_URL}">View on GitHub</a>
  <a class="btn" href="{REPO_URL}/blob/main/CONTRIBUTING.md">Contribute</a>
  {counts}
</div>

<h2>Trending now</h2>
<p class="sub">Data through {esc(meta['day'] or 'n/a')}.</p>
<div class="tabset">
{radios}
<div class="tabs" role="group" aria-label="Period">{labels}</div>
{"".join(panels)}
</div>
<p class="sub" style="margin-top:14px">The top 100 for each period, and lists by language, are in the
<a href="api/v1/trending/weekly.json">API</a>.{progress}</p>
<p class="sub">These lists count every star as GitHub reports it. Stars that look bought are not filtered out yet;
<a href="{REPO_URL}/issues/1">help design that rule</a>.</p>

{talk}

<h2>Why this exists</h2>
<p>For years anyone could work out which projects were taking off, because GitHub's public data showed every star
as it happened. In 2026 that stopped: the public event feed no longer carries most stars, the list of who starred a
repository became private, and OSSInsight, the main open analytics site, shut down in December. GitHub's own trending
page has no history, no API and an unpublished formula.</p>
<p>So trending keeps the record itself, in the open. A scheduled job saves a snapshot each day, the data lives in
the repository as plain CSV files, and the ranking formula is a few lines of code anyone can read and improve.</p>

<h2>Use it</h2>
<p class="sub">A star chart for any tracked repository. Paste it into a README:</p>
<pre><code>[![Star history]({SITE_URL}/chart/OWNER/REPO.svg)]({SITE_URL})</code></pre>
<p class="sub">Rankings as JSON, no key needed:</p>
<pre><code>curl {SITE_URL}/api/v1/trending/weekly.json
curl {SITE_URL}/api/v1/trending/weekly/rust.json
curl {SITE_URL}/api/v1/collections/vector-database.json</code></pre>
<p class="sub">Every daily snapshot is a CSV file on the repository's
<a href="{REPO_URL}/tree/data">data branch</a>, free to download and reuse.</p>

<h2>Collections</h2>
<p class="sub">Hand-curated lists, ranked by recent growth. Each one is a short text file that anyone can edit.</p>
<div class="grid">{cards}</div>
<p class="sub" style="margin-top:14px"><a href="collections/">All {len(cols)} collections</a></p>

<h2>Help build it</h2>
<ol class="steps">
  <li><b>Add a repository.</b> One line in <code>tracked.txt</code>.</li>
  <li><b>Add or fix a collection.</b> One small file in <code>collections/</code>.</li>
  <li><b>Improve the ranking.</b> The formula is public, including how it should treat suspicious stars.</li>
  <li><b>Build on the data.</b> Charts, badges, feeds, bots: the API is open.</li>
</ol>
<p><a href="{REPO_URL}/blob/main/CONTRIBUTING.md">Read the contributing guide</a> or pick up a
<a href="{REPO_URL}/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22">good first issue</a>.</p>
</main>
"""
    return layout("trending: what is rising in open source",
                  "An open daily record of GitHub star growth. Free rankings, API, README charts and data.",
                  body, "", meta)


def page_collections(meta, cols):
    cards = "".join(f'<a class="card" href="{esc(c["slug"])}/"><b>{esc(c["name"])}</b>'
                    f'<span>{len(c["items"])} repositories</span></a>' for c in cols)
    body = f"""
<main>
<h1>Collections</h1>
<p class="lede">Hand-curated lists of repositories, ranked by recent growth. Each is one small file in the
repository, so adding or fixing one takes a minute.</p>
<div class="actions"><a class="btn" href="{REPO_URL}/blob/main/CONTRIBUTING.md#add-a-collection">Add a collection</a></div>
<h2>All collections</h2>
<div class="grid">{cards}</div>
</main>
"""
    return layout("Collections · trending", "Curated lists of open source repositories, ranked by recent star growth.",
                  body, "../", meta, "collections/")


def page_collection(meta, col):
    items = [dict(i, gained=i["gained_30d"]) for i in col["items"]]
    has_30 = any(i["gained"] is not None for i in items)
    if not has_30:
        items = [dict(i, gained=i["gained_7d"]) for i in col["items"]]
    window = "30 days" if has_30 else "7 days"
    out = ['<ol class="list">']
    for n, item in enumerate(items):
        meta_line = " · ".join(x for x in [item.get("language") or "", f"{num(item['stars'])} stars"] if x)
        g = item["gained"]
        if g is None:
            gain = "<small>history pending</small>"
        elif g < 0:  # GitHub removes stars from deleted and fake accounts; say so instead of a bare minus
            gain = f"<b>{num(g)}</b><small>{window}, stars removed</small>"
        else:
            gain = f"<b>+{num(g)}</b><small>{window}</small>"
        out.append(f'<li><span class="rank">{n + 1}</span><div><a class="name" href="{esc(item["url"])}">{esc(item["repo"])}</a>'
                   f'<p class="desc">{esc(item["description"])}</p><span class="meta">{esc(meta_line)}{hn_link(item)}</span></div>'
                   f'<span></span><div class="gain">{gain}</div></li>')
    out.append("</ol>")
    edit = f"{REPO_URL}/edit/main/collections/{col['slug']}.toml"
    body = f"""
<main>
<h1>{esc(col['name'])}</h1>
<p class="lede">{esc(col['description'])}</p>
<div class="actions"><a class="btn" href="{esc(edit)}">Edit this collection</a>
<a class="btn" href="../../api/v1/collections/{esc(col['slug'])}.json">JSON</a></div>
<h2>Ranked by stars gained</h2>
{''.join(out)}
</main>
"""
    return layout(f"{col['name']} · trending", col["description"], body, "../../", meta, f"collections/{col['slug']}/")


def page_404(meta):
    # Pages serves this document at the missing URL, not necessarily at /404.html.
    root = "/"
    if SITE_URL_OVERRIDE:
        root = "/" + urlsplit(SITE_URL).path.strip("/")
        if root != "/":
            root += "/"
    else:
        # GitHub Actions sets owner/repo for the deployment; only the upstream
        # site defaults to the root-level trending.co proxy.
        repository = os.environ.get("GITHUB_REPOSITORY", "")
        owner, _, name = repository.partition("/")
        if (name and repository.lower() != "mitchellfarley/trending"
                and name.lower() != f"{owner.lower()}.github.io"):
            root = f"/{name}/"
    root = esc(root)
    body = (f'<main><h1>Page not found</h1><p class="lede">That page does not exist. '
            f'<a href="{root}">Go to the home page</a>.</p></main>')
    return layout("Not found · trending", "Page not found.", body, root, meta)
