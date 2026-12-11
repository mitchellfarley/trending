"""Take the daily snapshot: star and fork totals for every tracked repository.

A snapshot is labelled with the day that has just ended. Days end at 08:00 UTC
(store.DAY_ENDS_UTC_HOUR), so the job should run shortly after that. It is resumable: a second run only fetches the
repositories the first run did not reach.
"""
from . import store
from .github import RateLimited

BATCH = 100
QUERY = """
query($ids: [ID!]!) {
  nodes(ids: $ids) {
    ... on Repository {
      id databaseId nameWithOwner stargazerCount forkCount isArchived isPrivate
      createdAt description homepageUrl primaryLanguage { name }
    }
  }
}
"""


def fetch(client, node_ids):
    """Return the Repository nodes for a batch of node ids (None for ones that are gone)."""
    body = client.graphql(QUERY, {"ids": node_ids})
    return (body.get("data") or {}).get("nodes") or [None] * len(node_ids)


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
    gone = 0
    complete = True
    try:
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            nodes = fetch(client, [r.node_id for r in batch])
            for repo, node in zip(batch, nodes):
                if not node or node.get("isPrivate") or "stargazerCount" not in node:
                    gone += 1  # deleted or made private: keep its history, stop updating
                    continue
                apply(repo, node)
                snap[repo.id] = (node["stargazerCount"], node["forkCount"])
            if start % (BATCH * 50) == 0:
                log(f"snapshot {day}: {len(snap)}/{len(repos)}")
    except RateLimited:
        complete = False
        log("rate limit reached; the next run will finish this snapshot")
    store.save_snapshot(data, day, snap)
    store.save_repos(data, repos)
    log(f"snapshot {day}: {len(snap)} repos, {gone} unavailable, complete={complete}")
    return complete
