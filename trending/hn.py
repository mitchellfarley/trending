"""Hacker News stories that link to tracked repositories.

One search request returns every story posted in a time window whose link
contains "github.com", so a sweep costs one request per day covered no matter
how many repositories are tracked. The search API is public and needs no key.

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


def sweep(data, days=7, now=None, opener=urllib.request.urlopen, log=print):
    """Record stories from the last `days` days and refresh the scores of those already recorded.

    A story keeps gaining points for a day or two, which is why recent days are
    swept again on every run.
    """
    by_name = {r.name.lower(): r.id for r in store.load_repos(data).values()}
    stories = store.load_hn(data)
    now = int(now if now is not None else time.time())
    added = 0
    for back in range(days):
        end = now - back * 86400
        for hit in fetch(end - 86400, end, opener):
            rid = by_name.get(repo_from_url(hit.get("url")) or "")
            if rid is None:
                continue
            item = int(hit["objectID"])
            added += item not in stories
            created = datetime.datetime.fromtimestamp(hit["created_at_i"], datetime.timezone.utc).date().isoformat()
            stories[item] = (rid, created, int(hit.get("points") or 0), int(hit.get("num_comments") or 0),
                             store.clean(hit.get("title"), 160))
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
