"""Resuming after a pause, late reads, and failures that must not lose a day."""
import tempfile
import unittest
from unittest import mock

from trending import backfill, discover, rank, snapshot, store
from trending.github import RateLimited


def repo(rid, name, **kw):
    return store.Repo(id=rid, node_id=f"n{rid}", name=name, **kw)


class GapTest(unittest.TestCase):
    def test_no_figure_is_measured_from_a_day_that_was_never_read(self):
        with tempfile.TemporaryDirectory() as data:
            for day, total in (("2026-12-01", 100), ("2026-12-02", 110), ("2026-12-03", 120)):
                store.save_snapshot(data, day, {1: (total, 1)})
            store.save_snapshot(data, "2026-12-12", {1: (900, 1)})  # first read after a nine-day pause
            _, series = rank.build_series(data, log=lambda _: None)
            s = series[1]
            self.assertIsNone(s.gained(1))   # yesterday was not read: no "today" figure
            self.assertIsNone(s.gained(7))   # December 5 was not read either
            self.assertEqual(s.gained(9), 780)   # December 3 was: this one is real
            store.save_snapshot(data, "2026-12-13", {1: (910, 1)})
            _, series = rank.build_series(data, log=lambda _: None)
            self.assertEqual(series[1].gained(1), 10)

    def test_refreshed_history_fills_the_gap_exactly(self):
        with tempfile.TemporaryDirectory() as data:
            store.save_snapshot(data, "2026-12-03", {1: (120, 1)})
            store.save_snapshot(data, "2026-12-12", {1: (900, 1)})
            store.save_backfill(data, {1: ("2026-12-12", 900, [10] * 3 + [86] * 8 + [92])})
            _, series = rank.build_series(data, log=lambda _: None)
            self.assertEqual(series[1].gained(1), 92)
            self.assertEqual(series[1].gained(7), 86 * 6 + 92)


class MergeTest(unittest.TestCase):
    def test_fresh_days_win_and_older_days_are_kept(self):
        old = ("2026-12-05", 150, [1, 2, 3, 4, 5])           # December 1 to 5
        new = ("2026-12-08", 200, [30, 40, 9, 9, 9])          # December 4 to 8
        self.assertEqual(backfill.merge_history(old, new), ("2026-12-08", 200, [1, 2, 3, 30, 40, 9, 9, 9]))

    def test_a_longer_fresh_history_replaces_the_stored_one(self):
        old = ("2026-12-05", 150, [4, 5])
        new = ("2026-12-08", 200, [1, 1, 1, 1, 1, 1, 1, 1])
        self.assertEqual(backfill.merge_history(old, new), new)

    def test_a_hole_between_them_is_not_papered_over(self):
        old = ("2026-01-05", 150, [4, 5])
        new = ("2026-12-08", 200, [1, 1])
        self.assertEqual(backfill.merge_history(old, new), new)


class FakeClient:
    """Answers snapshot lookups from `stars` and history requests from `history`."""

    def __init__(self, stars, history=None, fail_on=()):
        self.stars, self.history, self.fail_on = stars, history or {}, set(fail_on)
        self.asked = []

    def graphql(self, query, variables):
        out = {}
        for name, ids in variables.items():
            if any(i in self.fail_on for i in ids):
                raise RuntimeError("HTTP 502")
            nodes = [None if self.stars.get(i) is None else
                     {"nameWithOwner": i, "stargazerCount": self.stars[i], "forkCount": 0, "isArchived": False}
                     for i in ids]
            out["nodes" if name == "ids" else name.replace("i", "a")] = nodes
        return {"data": out}

    def check(self, resource):
        pass

    def get(self, path, **params):
        rid = int(path.split("/")[2])
        self.asked.append(rid)
        answer = self.history.get(rid, 404)
        return (answer, None, {}) if isinstance(answer, int) else (200, answer, {})


class SnapshotFailureTest(unittest.TestCase):
    def test_one_failed_request_keeps_the_rest_and_marks_the_day_incomplete(self):
        with tempfile.TemporaryDirectory() as data:
            repos = {i: repo(i, f"o/r{i}") for i in range(1, 401)}
            store.save_repos(data, repos)
            client = FakeClient({f"n{i}": 10 + i for i in range(1, 401)}, fail_on={"n350"})
            done = snapshot.snapshot(client, data, "2026-12-10", log=lambda _: None)
            self.assertFalse(done)
            snap = store.load_snapshot(data, "2026-12-10")
            self.assertEqual(len(snap), 300)          # the failed request held 100
            self.assertFalse(store.load_reads(data)["2026-12-10"][2])
            client.fail_on.clear()
            self.assertTrue(snapshot.snapshot(client, data, "2026-12-10", log=lambda _: None))
            self.assertEqual(len(store.load_snapshot(data, "2026-12-10")), 400)
            self.assertTrue(store.load_reads(data)["2026-12-10"][2])

    def test_a_repository_github_says_is_gone_does_not_make_the_day_incomplete(self):
        with tempfile.TemporaryDirectory() as data:
            store.save_repos(data, {1: repo(1, "o/a"), 2: repo(2, "o/b")})
            client = FakeClient({"n1": 5, "n2": None})
            self.assertTrue(snapshot.snapshot(client, data, "2026-12-10", log=lambda _: None))
            self.assertEqual(sorted(store.load_snapshot(data, "2026-12-10")), [1])


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = self.tmp.name
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(store, "current_day", return_value="2026-12-12")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repos = {
            1: repo(1, "o/quiet", created="2020-01-01", stars=90000),
            2: repo(2, "o/mover", created="2020-01-01", stars=600),
            3: repo(3, "o/curated", created="2020-01-01", stars=700),
            4: repo(4, "o/deleted", created="2020-01-01", stars=80000),
            5: repo(5, "o/young", created="2026-11-20", stars=60),
        }
        store.save_repos(self.data, self.repos)
        store.save_snapshot(self.data, "2026-12-10", {1: (90000, 1), 2: (500, 1), 3: (700, 1), 4: (80000, 1), 5: (40, 1)})
        store.save_snapshot(self.data, "2026-12-11", {1: (90000, 1), 2: (600, 1), 3: (700, 1), 5: (60, 1)})

    def test_order_is_curated_young_movers_and_quiet_or_deleted_ones_wait(self):
        queue, quiet = backfill.waiting(self.data, ["o/curated"])
        self.assertEqual([r.name for r in queue], ["o/curated", "o/young", "o/mover"])
        self.assertEqual(quiet, 1)

    def test_a_history_github_will_not_serve_is_asked_for_once(self):
        week = {"week": 1796515200, "days": [1, 2, 3, 4, 5, 0, 0]}  # Sunday 2026-12-06
        client = FakeClient({"n2": 600, "n3": 700, "n5": 60}, history={2: [week], 3: 404, 5: [week]})
        added = backfill.backfill(client, self.data, None, ["o/curated"], log=lambda _: None)
        self.assertEqual(added, 2)
        self.assertEqual(store.load_skips(self.data)[3][1], "404")
        client.asked.clear()
        backfill.backfill(client, self.data, None, ["o/curated"], log=lambda _: None)
        self.assertEqual(client.asked, [])

    def test_refresh_brings_a_stored_history_up_to_yesterday(self):
        store.save_backfill(self.data, {2: ("2026-12-08", 480, [7, 7, 7])})   # December 6 to 8
        week = {"week": 1796515200, "days": [7, 7, 7, 10, 10, 100, 3]}        # December 6 to 12
        client = FakeClient({"n2": 624}, history={2: [week]})
        self.assertEqual(backfill.refresh(client, self.data, 10, log=lambda _: None), 1)
        last, total, gains = store.load_backfill(self.data)[2]
        self.assertEqual((last, total), ("2026-12-11", 621))                  # 624 minus today's 3 so far
        self.assertEqual(gains[-3:], [10, 10, 100])
        self.assertEqual(backfill.stale(self.data), [])


class DiscoverTest(unittest.TestCase):
    def test_merge_keeps_the_recorded_homepage(self):
        repos = {1: repo(1, "o/a", homepage="https://a.example")}
        discover.merge(repos, {1: {"node_id": "n1", "full_name": "o/a", "stargazers_count": 9}})
        self.assertEqual(repos[1].homepage, "https://a.example")


if __name__ == "__main__":
    unittest.main()
