"""Turn the stored data into per-repository star series and rankings.

The ranking rules here are the project's published formula. They are
deliberately simple; see docs/ranking.md before changing them.
"""
from array import array

from . import store

PERIODS = {"daily": 1, "weekly": 7, "monthly": 30}
# Breakout lists need a minimum gain so tiny repositories cannot top them.
BREAKOUT_MIN_GAIN = {"daily": 25, "weekly": 100, "monthly": 300}
BREAKOUT_MIN_BASE = 50


class Series:
    """Star (and optional snapshot fork) totals at the end of each day from `start` to the latest day."""
    __slots__ = ("start", "totals", "forks", "carried")

    def __init__(self, start, totals, forks=None, carried=None):
        self.start = start
        self.totals = totals
        self.forks = forks
        # Positions in `totals` that were not measured: a day with no snapshot,
        # filled with the last known total so the series has no holes.
        self.carried = carried or frozenset()

    def gained(self, days):
        """Stars gained over the last `days` days, or None without enough history.

        Also None when the day the period starts from was never measured. The
        total carried across a gap is not that day's total, and using it would
        report the whole gap as part of the period.
        """
        if len(self.totals) <= days:
            return None
        if len(self.totals) - 1 - days in self.carried:
            return None
        return self.totals[-1] - self.totals[-1 - days]

    def latest_forks(self):
        """Latest recorded fork total, or None when no snapshot fork history reaches the latest day."""
        return self.forks[-1] if self.forks else None

    def forks_gained(self, days):
        """Forks gained over the last `days` days, or None without enough snapshot history."""
        if not self.forks or len(self.forks) <= days:
            return None
        return self.forks[-1] - self.forks[-1 - days]

    def daily_gains(self, days):
        t = self.totals[-(days + 1):]
        return [b - a for a, b in zip(t, t[1:])]


def build_series(data, log=print):
    """Return (latest_day, {repo_id: Series}) for repos whose data reaches latest_day."""
    backfill = store.load_backfill(data)
    days = store.snapshot_days(data)
    # The latest day is the latest snapshot. A history fetched after that can
    # already cover a newer day for a few repositories; if that day won, every
    # repository without it would drop out until the next snapshot.
    latest = max(days, default=None) or max((b[0] for b in backfill.values()), default=None)
    if latest is None:
        return None, {}
    points = {}  # repo_id -> {day: total}, from snapshots
    fork_points = {}  # repo_id -> {day: forks}, from snapshots
    for day in days:
        for rid, (stars, forks) in store.load_snapshot(data, day).items():
            points.setdefault(rid, {})[day] = stars
            fork_points.setdefault(rid, {})[day] = forks
    series = {}
    for rid in set(backfill) | set(points):
        totals = array("i")
        carried = set()
        start = None
        last = None
        if rid in backfill:
            last, total, gains = backfill[rid]
            ahead = _ord(last) - _ord(latest)
            if ahead > 0:  # trim the days after the latest snapshot
                total -= sum(gains[-ahead:])
                gains = gains[:-ahead] if ahead < len(gains) else []
                last = latest
            run = [total]
            for gain in reversed(gains):
                run.append(run[-1] - gain)
            run.reverse()  # run[0] is the total before the first backfilled day
            totals.extend(max(0, t) for t in run[1:])
            start = store.day_add(last, -(len(gains) - 1)) if gains else None
            if not gains:
                totals = array("i", [total])
                start = last
        snaps = points.get(rid, {})
        for day in sorted(snaps):
            if last is not None and day <= last:
                continue  # the backfill already covers this day
            if start is None:
                start = day
            else:
                gap = (_ord(day) - _ord(last)) - 1
                carried.update(range(len(totals), len(totals) + gap))
                totals.extend([totals[-1]] * gap)  # carry the total across missed days
            totals.append(snaps[day])
            last = day
        if last == latest and len(totals):
            fork_totals = None
            fsnaps = fork_points.get(rid, {})
            if fsnaps:
                ft = array("i")
                flast = None
                for day in sorted(fsnaps):
                    if flast is not None:
                        gap = (_ord(day) - _ord(flast)) - 1
                        ft.extend([ft[-1]] * gap)
                    ft.append(fsnaps[day])
                    flast = day
                if flast == latest and len(ft):
                    fork_totals = ft
            series[rid] = Series(start, totals, fork_totals, frozenset(carried))
    log(f"series: {len(series)} repositories reach {latest}")
    return latest, series


def _ord(day):
    import datetime
    return datetime.date.fromisoformat(day).toordinal()


def entry(repo, s, period_days):
    gained = s.gained(period_days)
    before = s.totals[-1] - gained
    return {
        "repo": repo.name,
        "url": "https://github.com/" + repo.name,
        "description": repo.description,
        "language": repo.language or None,
        "stars": s.totals[-1],
        "gained": gained,
        "growth_pct": round(100 * gained / before, 1) if before > 0 else None,
        "forks": s.latest_forks(),
        "forks_gained": s.forks_gained(period_days),
        "created": repo.created or None,
    }


def trending(repos, series, period, language=None, limit=100):
    """Repositories that gained the most stars in the period."""
    days = PERIODS[period]
    rows = []
    for rid, s in series.items():
        repo = repos.get(rid)
        if repo is None or repo.archived or (language and repo.language != language):
            continue
        gained = s.gained(days)
        if gained is None or gained <= 0:
            continue
        rows.append((gained, s.totals[-1], rid))
    rows.sort(reverse=True)
    return [dict(entry(repos[rid], series[rid], days), rank=i + 1) for i, (_, _, rid) in enumerate(rows[:limit])]


def breakout(repos, series, period, limit=50):
    """Repositories growing fastest relative to their size, above a minimum gain."""
    days = PERIODS[period]
    rows = []
    for rid, s in series.items():
        repo = repos.get(rid)
        if repo is None or repo.archived:
            continue
        gained = s.gained(days)
        if gained is None or gained < BREAKOUT_MIN_GAIN[period]:
            continue
        before = max(s.totals[-1] - gained, BREAKOUT_MIN_BASE)
        rows.append((gained / before, gained, rid))
    rows.sort(reverse=True)
    return [dict(entry(repos[rid], series[rid], days), rank=i + 1) for i, (_, _, rid) in enumerate(rows[:limit])]
