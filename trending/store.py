"""Reading and writing the dataset (the files on the `data` branch).

Layout, relative to the data directory:

  repos.csv                       one row per tracked repository
  snapshots/YYYY/YYYY-MM-DD.csv   star and fork totals at the end of that day (see DAY_ENDS_UTC_HOUR)
  reads.csv                       when each snapshot was really read, and whether it is complete
  skips.csv                       repositories whose star history could not be fetched
  backfill/NN.csv                 daily star gains before tracking began, from
                                  GitHub's star history endpoint
  hn.csv                          Hacker News stories that link to a tracked
                                  repository
"""
import csv
import dataclasses
import datetime
import os
import zlib

BACKFILL_SHARDS = 64
SERIES_SHARDS = 1024
REPO_FIELDS = ["id", "node_id", "name", "language", "created", "archived", "stars", "description", "homepage"]


@dataclasses.dataclass
class Repo:
    id: int
    node_id: str
    name: str
    language: str = ""
    created: str = ""
    archived: bool = False
    description: str = ""
    stars: int = 0
    homepage: str = ""


def clean(text, limit=200):
    """One-line, length-capped text that is safe to keep in a CSV cell."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def series_shard(name):
    """Which series file holds a repository. Must match site/netlify/functions/chart.mjs."""
    return zlib.crc32(name.lower().encode()) % SERIES_SHARDS


def _write(path, header, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh, lineterminator="\n")
        out.writerow(header)
        out.writerows(rows)
    os.replace(tmp, path)


def load_repos(data):
    repos = {}
    path = os.path.join(data, "repos.csv")
    if not os.path.exists(path):
        return repos
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            repos[int(row["id"])] = Repo(
                id=int(row["id"]), node_id=row["node_id"], name=row["name"], language=row["language"],
                created=row["created"], archived=row["archived"] == "1",
                description=row["description"], stars=int(row["stars"] or 0),
                homepage=row.get("homepage") or "",
            )
    return repos


def save_repos(data, repos):
    rows = [
        [r.id, r.node_id, r.name, r.language, r.created, "1" if r.archived else "0", r.stars, r.description,
         r.homepage]
        for r in sorted(repos.values(), key=lambda r: r.id)
    ]
    _write(os.path.join(data, "repos.csv"), REPO_FIELDS, rows)


def snapshot_path(data, day):
    return os.path.join(data, "snapshots", day[:4], day + ".csv")


def load_snapshot(data, day):
    """{repo_id: (stars, forks)} for one day, or {} when there is no snapshot."""
    path = snapshot_path(data, day)
    snap = {}
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)
            for rid, stars, forks in reader:
                snap[int(rid)] = (int(stars), int(forks))
    return snap


def save_snapshot(data, day, snap):
    rows = [[rid, s, f] for rid, (s, f) in sorted(snap.items())]
    _write(snapshot_path(data, day), ["id", "stars", "forks"], rows)


def snapshot_days(data):
    days = []
    root = os.path.join(data, "snapshots")
    for dirpath, _, files in os.walk(root):
        days += [f[:-4] for f in files if f.endswith(".csv") and f[:1].isdigit()]
    return sorted(days)


def load_backfill(data):
    """{repo_id: (last_day, total_at_end_of_last_day, [daily gains, oldest first])}"""
    out = {}
    root = os.path.join(data, "backfill")
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        if not name.endswith(".csv"):
            continue
        with open(os.path.join(root, name), newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)
            for rid, last_day, total, gains in reader:
                out[int(rid)] = (last_day, int(total), [int(g) for g in gains.split()])
    return out


def save_backfill(data, backfill, only_ids=None):
    """Write backfill shards. With `only_ids`, rewrite just the shards those ids live in."""
    shards = {}
    wanted = None if only_ids is None else {rid % BACKFILL_SHARDS for rid in only_ids}
    for rid, (last_day, total, gains) in backfill.items():
        shard = rid % BACKFILL_SHARDS
        if wanted is None or shard in wanted:
            shards.setdefault(shard, []).append([rid, last_day, total, " ".join(map(str, gains))])
    for shard, rows in shards.items():
        _write(os.path.join(data, "backfill", f"{shard:02d}.csv"), ["id", "last_day", "total", "gains"], sorted(rows))


def load_skips(data):
    """{repo_id: (day, reason)} for repositories whose star history could not be fetched."""
    out = {}
    path = os.path.join(data, "skips.csv")
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)
            for rid, day, reason in reader:
                out[int(rid)] = (day, reason)
    return out


def save_skips(data, skips):
    rows = [[rid, day, reason] for rid, (day, reason) in sorted(skips.items())]
    _write(os.path.join(data, "skips.csv"), ["id", "day", "reason"], rows)


def load_reads(data):
    """{day: (first_read, last_read, complete)}: when each snapshot was really read, in UTC."""
    out = {}
    path = os.path.join(data, "reads.csv")
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)
            for day, first, last, complete in reader:
                out[day] = (first, last, complete == "1")
    return out


def note_read(data, day, started, finished, complete):
    """Record one read of `day`. A later read of the same day widens the window."""
    reads = load_reads(data)
    first = reads[day][0] if day in reads else started
    reads[day] = (first, finished, complete)
    rows = [[d, a, b, "1" if c else "0"] for d, (a, b, c) in sorted(reads.items())]
    _write(os.path.join(data, "reads.csv"), ["day", "first_read", "last_read", "complete"], rows)


def utc_stamp(now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%MZ")


def load_hn(data):
    """{hn_item_id: (repo_id, day_posted, points, comments, title)}"""
    stories = {}
    path = os.path.join(data, "hn.csv")
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)
            for item, rid, created, points, comments, title in reader:
                stories[int(item)] = (int(rid), created, int(points), int(comments), title)
    return stories


def save_hn(data, stories):
    rows = [[item, *story] for item, story in sorted(stories.items())]
    _write(os.path.join(data, "hn.csv"), ["item", "repo_id", "created", "points", "comments", "title"], rows)


def day_add(day, n):
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()


# GitHub's star history closes a day at 08:00 UTC (midnight Pacific standard
# time), not at midnight UTC. Our days follow GitHub's so that snapshots and
# backfilled history line up. Measured in December 2026; see docs/data.md.
DAY_ENDS_UTC_HOUR = 8


def current_day(now=None):
    """The day GitHub is still counting stars into, as YYYY-MM-DD."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return (now - datetime.timedelta(hours=DAY_ENDS_UTC_HOUR)).date().isoformat()
