"""Hacker News stories that link to tracked repositories.

The original GitHub-link sweep paginates and retries. A separate Show HN
sweep for project homepages makes at most one request per covered day.

Stories are context shown beside a repository. They never feed the ranking.
"""
import datetime
import json
import time
import urllib.parse
import urllib.request

from . import store

SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
ITEM_URL = "https://news.ycombinator.com/item?id="
PAGE_SIZE = 1000
DISPLAY_MIN_POINTS = 10   # below this a story was not much of a discussion
DISPLAY_MAX_AGE_DAYS = 30
# First path segments on github.com that are not accounts.
NOT_OWNERS = {"about", "apps", "collections", "customer-stories", "enterprise", "events", "explore", "features",
              "login", "marketplace", "notifications", "orgs", "pricing", "readme", "search", "security",
              "settings", "site", "sponsors", "topics", "trending", "users"}


def repo_from_url(url):
    """"owner/name" in lower case for a link into a GitHub repository, else None."""
    try:
        parts = urllib.parse.urlsplit(url or "")
    except ValueError:
        return None
    if (parts.hostname or "").lower() not in ("github.com", "www.github.com"):
        return None
    path = [p for p in parts.path.split("/") if p]
    if len(path) < 2 or path[0].lower() in NOT_OWNERS:
        return None
    name = path[1][:-4] if path[1].lower().endswith(".git") else path[1]
    return f"{path[0]}/{name}".lower() if name else None


def fetch(start, end, opener=urllib.request.urlopen):
    """Stories created in [start, end) (unix seconds) whose link mentions github.com."""
    hits, page = [], 0
    while True:
        query = urllib.parse.urlencode({
            "query": "github.com", "restrictSearchableAttributes": "url", "tags": "story",
            "hitsPerPage": PAGE_SIZE, "page": page,
            "numericFilters": f"created_at_i>={start},created_at_i<{end}",
        })
        request = urllib.request.Request(f"{SEARCH}?{query}", headers={"User-Agent": "trending"})
        for attempt in range(3):
            try:
                with opener(request, timeout=30) as response:
                    doc = json.load(response)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        hits += doc.get("hits", [])
        page += 1
        if page >= doc.get("nbPages", 0):
            return hits


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_show_hn(start, end, opener=None, log=print):
    """Fetch a single Show HN page without redirects, pagination or retries."""
    if opener is None:
        opener = urllib.request.build_opener(_NoRedirect()).open
    query = urllib.parse.urlencode({
        "tags": "show_hn", "hitsPerPage": PAGE_SIZE, "page": 0,
        "numericFilters": f"created_at_i>={start},created_at_i<{end}",
    })
    request = urllib.request.Request(f"{SEARCH}?{query}", headers={"User-Agent": "trending"})
    try:
        with opener(request, timeout=30) as response:
            doc = json.load(response)
        if not isinstance(doc, dict) or not isinstance(doc.get("hits"), list):
            raise ValueError("invalid Show HN response")
    except (OSError, ValueError):
        log(f"hn: Show HN window ending {end} incomplete: request or response failed")
        return []
    if doc.get("nbPages") not in (0, 1):
        log(f"hn: Show HN window ending {end} incomplete: first page only")
    return doc["hits"]


def homepage_key(url):
    """Use an exact path (and query/fragment) even on shared hosting."""
    if not isinstance(url, str) or any(ch.isspace() for ch in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if not host or host in ("github.com", "www.github.com") or parts.username is not None:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    default_port = 443 if parts.scheme == "https" else 80
    return (parts.scheme, host, default_port if port is None else port, parts.path.removesuffix("/"),
            parts.query, parts.fragment)


def sweep(data, days=7, now=None, opener=urllib.request.urlopen, log=print, *, show_opener=None):
    """Record stories from the last `days` days and refresh the scores of those already recorded.

    A story keeps gaining points for a day or two, which is why recent days are
    swept again on every run.
    """
    repos = store.load_repos(data)
    by_name = {r.name.lower(): r.id for r in repos.values()}
    by_homepage = {}
    for repo in repos.values():
        key = homepage_key(repo.homepage)
        if key is not None:
            by_homepage[key] = repo.id if key not in by_homepage else None
    by_homepage = {key: rid for key, rid in by_homepage.items() if rid is not None}
    stories = store.load_hn(data)
    now = int(now if now is not None else time.time())
    added = 0

    def record(hit, rid):
        nonlocal added
        item = int(hit["objectID"])
        created = datetime.datetime.fromtimestamp(hit["created_at_i"], datetime.timezone.utc).date().isoformat()
        title = hit.get("title")
        story = (rid, created, int(hit.get("points") or 0), int(hit.get("num_comments") or 0),
                 store.clean(title if isinstance(title, str) else "", 160))
        added += item not in stories
        stories[item] = story
        return item

    for back in range(days):
        end = now - back * 86400
        start = end - 86400
        seen = set()
        for hit in fetch(start, end, opener):
            rid = by_name.get(repo_from_url(hit.get("url")) or "")
            if rid is not None:
                seen.add(record(hit, rid))
        if by_homepage:
            for hit in fetch_show_hn(start, end, show_opener, log):
                if not isinstance(hit, dict):
                    continue
                rid = by_homepage.get(homepage_key(hit.get("url")))
                if rid is not None:
                    try:
                        if int(hit["objectID"]) not in seen:
                            seen.add(record(hit, rid))
                    except (KeyError, TypeError, ValueError, OverflowError, OSError):
                        log(f"hn: skipped malformed Show HN result in window ending {end}")
    store.save_hn(data, stories)
    log(f"hn: {added} new stories, {len(stories)} recorded")
    return stories


def best_by_repo(stories, latest_day):
    """{repo_id: story} with the highest-scoring recent story for each repository."""
    oldest = store.day_add(latest_day, -DISPLAY_MAX_AGE_DAYS)
    best = {}
    for item, (rid, created, points, comments, title) in stories.items():
        if points < DISPLAY_MIN_POINTS or created < oldest:
            continue
        if rid not in best or points > best[rid]["points"]:
            best[rid] = {"id": item, "url": ITEM_URL + str(item), "title": title, "points": points,
                         "comments": comments, "date": created}
    return best
