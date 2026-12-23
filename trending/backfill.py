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


def movement(data, window=8):
    """{repo_id: stars gained or lost across the last `window` snapshots} and the latest snapshot's ids.

    Most tracked repositories barely move; the ones that do are the ones that
    reach a ranking, so they are worth a history request first.
    """
    days = store.snapshot_days(data)[-window:]
    if not days:
        return {}, None
    newest = store.load_snapshot(data, days[-1])
    moved = {}
    for day in days[:-1]:
        for rid, (stars, _) in store.load_snapshot(data, day).items():
            if rid in newest and rid not in moved:
                moved[rid] = abs(newest[rid][0] - stars)  # against the oldest snapshot that has it
    return moved, set(newest)


def priority(repo, in_collections, today, moved=None):
    """Lower sorts first: curated, then young, then the ones that move; None for the quiet rest."""
    gain = (moved or {}).get(repo.id, 0)
    if repo.name.lower() in in_collections:
        return (0, -gain, -repo.stars)
    age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(repo.created)).days if repo.created else 9999
    if age <= 180:
        return (1, -gain, -repo.stars)
    if moved is None:
        return (2, 0, -repo.stars)  # no snapshots to judge movement by yet
    if gain > 0:
        return (2, -gain, -repo.stars)
    return None  # has not moved: left until someone asks for it


def waiting(data, in_collections=()):
    """The backfill queue, most useful first, and how many quiet repositories were left out."""
    repos = store.load_repos(data)
    done = store.load_backfill(data)
    skips = store.load_skips(data)
    today = store.current_day()
    names = {n.lower() for n in in_collections}
    moved, present = movement(data)
    queue, quiet = [], 0
    for repo in repos.values():
        if repo.id in done or repo.id in skips:
            continue
        if present is not None and repo.id not in present:
            continue  # not in the latest snapshot: deleted, private, or not read yet
        key = priority(repo, names, today, moved if present is not None else None)
        if key is None:
            quiet += 1
        else:
            queue.append((key, repo.id))
    queue.sort()
    return [repos[rid] for _, rid in queue], quiet


def _history(client, repo, data_skips, today):
    """One repository's first page of history, or None. Records the ones GitHub will not serve."""
    client.check("core")
    status, weeks, _ = client.get(f"/repositories/{repo.id}/stargazers/history")
    if status in (403, 404, 410, 422, 451):
        data_skips[repo.id] = (today, str(status))  # gone or blocked: do not ask again every run
        return None
    if status != 200 or not isinstance(weeks, list):
        return None  # a passing failure: try again next run
    return parse_history(weeks, today)


def backfill(client, data, budget=None, in_collections=(), log=print):
    """Backfill repositories that have no history yet, up to `budget` (default: as far as the quota goes)."""
    repos = store.load_repos(data)
    done = store.load_backfill(data)
    skips = store.load_skips(data)
    known_skips = len(skips)
    today = store.current_day()
    queue, quiet = waiting(data, in_collections)
    left = len(queue)
    if budget is not None:
        queue = queue[:budget]
    written = []
    try:
        for start in range(0, len(queue), snap_mod.BATCH):
            batch = [repos[r.id] for r in queue[start:start + snap_mod.BATCH]]
            # Fresh totals first, so each history can be anchored to a real count.
            nodes = snap_mod.fetch(client, [r.node_id for r in batch])
            for repo, node in zip(batch, nodes):
                if node is snap_mod.FAILED or not node or "stargazerCount" not in node:
                    continue
                parsed = _history(client, repo, skips, today)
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
    if len(skips) != known_skips:
        store.save_skips(data, skips)
    log(f"backfill: {len(written)} repositories added, {left - len(written)} still waiting, "
        f"{quiet} quiet ones left for later, {len(skips)} cannot be fetched")
    return len(written)


def merge_history(old, new):
    """Join a stored history with a freshly fetched one, keeping the older days only the stored one has.

    Both are (last_day, total, gains). The fresh one wins wherever they overlap,
    which is how days that were read late get corrected.
    """
    if not old or not old[2]:
        return new
    old_last, _, old_gains = old
    new_last, new_total, new_gains = new
    if not new_gains:
        return old
    old_first = store.day_add(old_last, -(len(old_gains) - 1))
    new_first = store.day_add(new_last, -(len(new_gains) - 1))
    if new_first <= old_first:
        return new
    keep = (datetime.date.fromisoformat(new_first) - datetime.date.fromisoformat(old_first)).days
    if keep > len(old_gains):
        return new  # a hole between the two: the fresh page alone is the honest record
    return new_last, new_total, old_gains[:keep] + new_gains


def stale(data, in_collections=()):
    """Repositories whose stored history stops before yesterday, most visible first."""
    repos = store.load_repos(data)
    done = store.load_backfill(data)
    skips = store.load_skips(data)
    latest = store.day_add(store.current_day(), -1)
    names = {n.lower() for n in in_collections}
    moved, present = movement(data)
    queue = []
    for rid, (last_day, _, _) in done.items():
        repo = repos.get(rid)
        if repo is None or rid in skips or last_day >= latest or repo.archived:
            continue
        if present is not None and rid not in present:
            continue
        queue.append(((0 if repo.name.lower() in names else 1, -moved.get(rid, 0), -repo.stars), rid))
    queue.sort()
    return [repos[rid] for _, rid in queue]


def refresh(client, data, budget, in_collections=(), log=print):
    """Bring stored histories up to yesterday for the repositories most likely to be listed.

    A snapshot can be read hours late, and a pause leaves days with no snapshot
    at all. GitHub's star history has the true daily counts for those days, so
    refreshing a history replaces estimates with what really happened.
    """
    repos = store.load_repos(data)
    done = store.load_backfill(data)
    skips = store.load_skips(data)
    known_skips = len(skips)
    today = store.current_day()
    queue = stale(data, in_collections)
    left = len(queue)
    queue = queue[:budget]
    written = []
    try:
        for start in range(0, len(queue), snap_mod.BATCH):
            batch = [repos[r.id] for r in queue[start:start + snap_mod.BATCH]]
            nodes = snap_mod.fetch(client, [r.node_id for r in batch])
            for repo, node in zip(batch, nodes):
                if node is snap_mod.FAILED or not node or "stargazerCount" not in node:
                    continue
                parsed = _history(client, repo, skips, today)
                if not parsed:
                    continue
                last_day, gains, partial = parsed
                snap_mod.apply(repo, node)
                done[repo.id] = merge_history(done.get(repo.id), (last_day, node["stargazerCount"] - partial, gains))
                written.append(repo.id)
            log(f"refresh: {len(written)}/{len(queue)}")
    except RateLimited:
        log("rate limit reached; the refresh continues on the next run")
    if written:
        store.save_backfill(data, done, only_ids=written)
        store.save_repos(data, repos)
    if len(skips) != known_skips:
        store.save_skips(data, skips)
    log(f"refresh: {len(written)} histories brought up to date, {left - len(written)} still behind")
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
        if node is snap_mod.FAILED:
            node = None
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
