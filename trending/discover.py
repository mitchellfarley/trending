"""Find repositories to track, using GitHub's repository search.

Search returns at most 1,000 results per query, so each tier is sliced into
star ranges small enough to page through completely.
"""
import datetime
import time

from . import store

# Published tracking rule (see docs/data.md). Change it there too.
ESTABLISHED_MIN_STARS = 500
# Younger repositories are tracked from fewer stars: (most days old, fewest stars).
NEW_RULES = ((90, 50), (365, 100))
SEARCH_PAUSE = 2.1  # search allows 30 requests a minute
MAX_STARS = 2_000_000


def _search(client, query, page=1):
    time.sleep(SEARCH_PAUSE)
    status, body, _ = client.get("/search/repositories", q=query, per_page=100, page=page, sort="stars", order="desc")
    if status != 200 or body is None:
        return None
    return body


def _slice(client, base, lo, hi, found, log):
    """Collect every repo matching `base` with lo <= stars <= hi."""
    query = f"{base} stars:{lo}..{hi}"
    first = _search(client, query)
    if first is None:
        log(f"search failed for {query}")
        return
    total = first["total_count"]
    if total > 1000 and lo < hi:
        # Star counts are heavily skewed, so split at the geometric midpoint.
        mid = max(lo, min(hi - 1, int((lo * hi) ** 0.5)))
        _slice(client, base, lo, mid, found, log)
        _slice(client, base, mid + 1, hi, found, log)
        return
    pages = min(10, (total + 99) // 100)
    body = first
    for page in range(1, pages + 1):
        if page > 1:
            body = _search(client, query, page)
            if body is None:
                break
        for item in body["items"]:
            found[item["id"]] = item
    log(f"{query}: {total} repos, {len(found)} so far")


def discover(client, tiers=("established", "new"), today=None, log=print):
    """Return {repo_id: search item} for the requested tiers."""
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    found = {}
    if "new" in tiers:
        for max_age, min_stars in NEW_RULES:
            since = today - datetime.timedelta(days=max_age)
            _slice(client, f"created:>={since.isoformat()}", min_stars, ESTABLISHED_MIN_STARS - 1, found, log)
    if "established" in tiers:
        _slice(client, "", ESTABLISHED_MIN_STARS, MAX_STARS, found, log)
    return found


def merge(repos, found):
    """Add newly discovered repos to the tracked set. Returns how many were added."""
    added = 0
    for rid, item in found.items():
        if item.get("private") or item.get("fork"):
            continue
        if rid not in repos:
            added += 1
        # Search results carry no homepage; keep the one the snapshot recorded.
        homepage = repos[rid].homepage if rid in repos else ""
        repos[rid] = store.Repo(
            id=rid,
            node_id=item["node_id"],
            name=item["full_name"],
            language=item.get("language") or "",
            created=(item.get("created_at") or "")[:10],
            archived=bool(item.get("archived")),
            description=store.clean(item.get("description")),
            stars=item.get("stargazers_count", 0),
            homepage=homepage,
        )
    return added
