"""Take the daily snapshot: star and fork totals for every tracked repository.

A snapshot is labelled with the day that has just ended. Days end at 08:00 UTC
(store.DAY_ENDS_UTC_HOUR), so the job should run shortly after that. It is resumable: a second run only fetches the
repositories the first run did not reach.
"""
from concurrent.futures import ThreadPoolExecutor

from . import store
from .github import RateLimited

BATCH = 100  # GitHub's limit on one nodes() lookup
# One request may carry several lookups and still costs a single point of the
# hourly GraphQL quota, so the snapshot reads this many repositories at a time.
SNAPSHOT_BATCH = 300
# Requests in flight at once. Reading everything quickly keeps every total close
# to the end of the day; four at a time stays well inside GitHub's limits.
WORKERS = 4
FIELDS = """... on Repository {
      id databaseId nameWithOwner stargazerCount forkCount isArchived isPrivate
      createdAt description homepageUrl primaryLanguage { name }
    }"""
QUERY = "query($ids: [ID!]!) { nodes(ids: $ids) { %s } }" % FIELDS


FAILED = object()  # the lookup itself failed; says nothing about the repository


def fetch(client, node_ids):
    """Return the Repository nodes for the given node ids, in order.

    None means GitHub answered that the repository is gone. FAILED means the
    lookup did not come back, which must never be read as "gone".
    """
    if len(node_ids) <= BATCH:
        body = client.graphql(QUERY, {"ids": node_ids})
        return (body.get("data") or {}).get("nodes") or [FAILED] * len(node_ids)
    chunks = [node_ids[i:i + BATCH] for i in range(0, len(node_ids), BATCH)]
    params = ", ".join(f"$i{n}: [ID!]!" for n in range(len(chunks)))
    lookups = " ".join(f"a{n}: nodes(ids: $i{n}) {{ {FIELDS} }}" for n in range(len(chunks)))
    body = client.graphql(f"query({params}) {{ {lookups} }}", {f"i{n}": chunk for n, chunk in enumerate(chunks)})
    data = body.get("data") or {}
    nodes = []
    for n, chunk in enumerate(chunks):
        nodes += data.get(f"a{n}") or [FAILED] * len(chunk)
    return nodes


def apply(repo, node):
    """Copy fresh metadata from a GraphQL node onto a tracked repo."""
    repo.name = node["nameWithOwner"]
    repo.stars = node["stargazerCount"]
    repo.archived = node["isArchived"]
    repo.language = (node.get("primaryLanguage") or {}).get("name") or ""
    repo.description = store.clean(node.get("description"))
    repo.created = (node.get("createdAt") or "")[:10]
    homepage = node.get("homepageUrl") or ""
    repo.homepage = homepage if homepage.lower().startswith(("http://", "https://")) else ""


def snapshot(client, data, day=None, log=print):
    """Snapshot every tracked repo for `day` (default: the day that just ended)."""
    day = day or store.day_add(store.current_day(), -1)
    repos = store.load_repos(data)
    snap = store.load_snapshot(data, day)
    todo = [r for r in repos.values() if r.id not in snap]
    gone = failed = 0
    complete = True
    started = store.utc_stamp()
    batches = [todo[start:start + SNAPSHOT_BATCH] for start in range(0, len(todo), SNAPSHOT_BATCH)]
    stop = False

    def read(batch):
        if stop:
            return None
        try:
            return fetch(client, [r.node_id for r in batch])
        except RateLimited:
            return None
        except Exception as err:  # one bad request must not cost the whole day
            log(f"snapshot {day}: a request failed ({err}); those repositories are left for the next run")
            return [FAILED] * len(batch)

    with ThreadPoolExecutor(WORKERS) as pool:
        for count, (batch, nodes) in enumerate(zip(batches, pool.map(read, batches))):
            if nodes is None:
                stop = True  # the batches still queued return at once
                complete = False
                continue
            for repo, node in zip(batch, nodes):
                if node is FAILED:
                    failed += 1
                    continue
                if not node or node.get("isPrivate") or "stargazerCount" not in node:
                    gone += 1  # deleted or made private: keep its history, stop updating
                    continue
                apply(repo, node)
                snap[repo.id] = (node["stargazerCount"], node["forkCount"])
            if count % 20 == 0:
                log(f"snapshot {day}: {len(snap)}/{len(repos)}")
    if not complete:
        log("rate limit reached; the next run will finish this snapshot")
    if failed:
        complete = False
    store.save_snapshot(data, day, snap)
    store.save_repos(data, repos)
    if todo:
        store.note_read(data, day, started, store.utc_stamp(), complete)
    log(f"snapshot {day}: {len(snap)} repos, {gone} unavailable, {failed} not read, complete={complete}")
    return complete
