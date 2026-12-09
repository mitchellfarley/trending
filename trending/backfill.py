"""Backfill daily star history from GitHub's star history endpoint.

GET /repos/{owner}/{repo}/stargazers/history returns weekly rows, newest first,
each with seven daily counts (Sunday to Saturday). GitHub closes each of those
days at 08:00 UTC, which is why `today` below comes from store.current_day(). One request covers
about 30 weeks. It costs one request per repository, so the backfill works
through the tracked set a little at a time, most interesting repositories first.
"""
import datetime

from . import snapshot as snap_mod
from . import store
from .github import RateLimited

PAGE_WEEKS = 30  # rows per page of the star history endpoint


def parse_history(weeks, today):
    """Turn the endpoint's weekly rows into (last_day, gains, partial_today).

    `gains` are daily star gains, oldest first, ending on `last_day` (yesterday,
    the latest complete day). `partial_today` is what today has seen so far.
    """
    per_day = {}
    for week in weeks:
        start = datetime.datetime.fromtimestamp(week["week"], datetime.timezone.utc).date()
        for offset, count in enumerate(week["days"]):
            per_day[(start + datetime.timedelta(days=offset)).isoformat()] = count
    if not per_day:
        return None
    last_day = store.day_add(today, -1)
    first = min(per_day)
    gains = []
    day = first
    while day <= last_day:
        gains.append(per_day.get(day, 0))
        day = store.day_add(day, 1)
    return last_day, gains, per_day.get(today, 0)


def priority(repo, in_collections, today):
    """Lower sorts first: curated repos, then young repos, then the rest by stars."""
    if repo.name.lower() in in_collections:
        return (0, -repo.stars)
    age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(repo.created)).days if repo.created else 9999
    if age <= 180:
        return (1, -repo.stars)
    return (2, -repo.stars)


def backfill(client, data, budget, in_collections=(), log=print):
    """Backfill up to `budget` repositories that have no history yet."""
    repos = store.load_repos(data)
    done = store.load_backfill(data)
    today = store.current_day()
    in_collections = {n.lower() for n in in_collections}
    queue = sorted((r for r in repos.values() if r.id not in done), key=lambda r: priority(r, in_collections, today))
    queue = queue[:budget]
    written = []
    try:
        for start in range(0, len(queue), snap_mod.BATCH):
            batch = queue[start:start + snap_mod.BATCH]
            # Fresh totals first, so each history can be anchored to a real count.
            nodes = snap_mod.fetch(client, [r.node_id for r in batch])
            for repo, node in zip(batch, nodes):
                if not node or "stargazerCount" not in node:
                    continue
                client.check("core")
                status, weeks, _ = client.get(f"/repositories/{repo.id}/stargazers/history")
                if status != 200 or not isinstance(weeks, list):
                    continue
                parsed = parse_history(weeks, today)
                if not parsed:
                    continue
                last_day, gains, partial = parsed
                snap_mod.apply(repo, node)
                done[repo.id] = (last_day, node["stargazerCount"] - partial, gains)
                written.append(repo.id)
            log(f"backfill: {len(written)}/{len(queue)}")
    except RateLimited:
        log("rate limit reached; the backfill continues on the next run")
    if written:
        store.save_backfill(data, done, only_ids=written)
        store.save_repos(data, repos)
    log(f"backfill: {len(written)} repositories added, {len(repos) - len(done)} still waiting")
    return len(written)


def full_history(client, repo_id):
    """Every weekly row GitHub has for a repository, following the pages back to its first star."""
    weeks, page = [], 1
    while True:
        client.check("core")
        status, rows, _ = client.get(f"/repositories/{repo_id}/stargazers/history", page=page)
        if status != 200 or not isinstance(rows, list):
            return weeks if page > 1 else None
        weeks += rows
        if len(rows) < PAGE_WEEKS:
            return weeks
        page += 1


def backfill_named(client, data, names, log=print):
    """Fetch the complete star history of the named repositories, replacing any shorter history.

    The regular backfill takes one page (about seven months) per repository so
    that it can cover everything. This is for repositories whose full curve
    matters, such as one that embeds a chart in its README.
    """
    repos = store.load_repos(data)
    by_name = {r.name.lower(): r for r in repos.values()}
    done = store.load_backfill(data)
    today = store.current_day()
    written = []
    for name in names:
        repo = by_name.get(name.lower())
        if repo is None:
            log(f"backfill: {name} is not tracked; add it to tracked.txt first")
            continue
        node = snap_mod.fetch(client, [repo.node_id])[0]
        weeks = full_history(client, repo.id) if node and "stargazerCount" in node else None
        parsed = parse_history(weeks, today) if weeks else None
        if not parsed:
            log(f"backfill: no history available for {name}")
            continue
        last_day, gains, partial = parsed
        snap_mod.apply(repo, node)
        done[repo.id] = (last_day, node["stargazerCount"] - partial, gains)
        written.append(repo.id)
        log(f"backfill: {repo.name} {len(gains)} days")
    if written:
        store.save_backfill(data, done, only_ids=written)
        store.save_repos(data, repos)
    return len(written)
