import json
import os
import tempfile
import unittest
from unittest import mock

from trending import build, rank, store
from trending import backfill
from trending.backfill import parse_history


def repo(rid, name, **kw):
    return store.Repo(id=rid, node_id=f"n{rid}", name=name, **kw)


class SeriesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_backfill_then_snapshots(self):
        # total 100 at the end of 12-03 after gains of 5, 10, 20 on 12-01..12-03
        store.save_backfill(self.data, {1: ("2026-12-03", 100, [5, 10, 20])})
        store.save_snapshot(self.data, "2026-12-03", {1: (999, 0)})  # ignored: backfill covers it
        store.save_snapshot(self.data, "2026-12-04", {1: (130, 0)})
        latest, series = rank.build_series(self.data, log=lambda m: None)
        self.assertEqual(latest, "2026-12-04")
        self.assertEqual(series[1].start, "2026-12-01")
        self.assertEqual(list(series[1].totals), [70, 80, 100, 130])
        self.assertEqual(series[1].gained(1), 30)
        self.assertEqual(series[1].gained(3), 60)
        self.assertIsNone(series[1].gained(4))
        self.assertEqual(series[1].daily_gains(3), [10, 20, 30])

    def test_missed_snapshot_day_carries_total(self):
        store.save_snapshot(self.data, "2026-12-01", {1: (10, 0), 2: (5, 0)})
        store.save_snapshot(self.data, "2026-12-02", {2: (6, 0)})
        store.save_snapshot(self.data, "2026-12-03", {1: (16, 0), 2: (7, 0)})
        _, series = rank.build_series(self.data, log=lambda m: None)
        self.assertEqual(list(series[1].totals), [10, 10, 16])

    def test_stale_repo_is_left_out(self):
        store.save_snapshot(self.data, "2026-12-01", {1: (10, 0), 2: (5, 0)})
        store.save_snapshot(self.data, "2026-12-02", {2: (6, 0)})
        _, series = rank.build_series(self.data, log=lambda m: None)
        self.assertEqual(set(series), {2})

    def test_rankings(self):
        repos = {1: repo(1, "a/big", language="Go"), 2: repo(2, "b/small", language="Rust"),
                 3: repo(3, "c/archived", archived=True), 4: repo(4, "d/flat")}
        series = {
            1: rank.Series("2026-12-01", [10000, 10200]),
            2: rank.Series("2026-12-01", [100, 250]),
            3: rank.Series("2026-12-01", [100, 900]),
            4: rank.Series("2026-12-01", [50, 50]),
        }
        top = rank.trending(repos, series, "daily")
        self.assertEqual([e["repo"] for e in top], ["a/big", "b/small"])
        self.assertEqual(top[0]["gained"], 200)
        self.assertEqual(top[0]["growth_pct"], 2.0)
        self.assertEqual([e["repo"] for e in rank.trending(repos, series, "daily", language="Rust")], ["b/small"])
        self.assertEqual(rank.trending(repos, series, "weekly"), [])  # not enough history yet
        self.assertEqual([e["repo"] for e in rank.breakout(repos, series, "daily")], ["b/small", "a/big"])
        self.assertIsNone(top[0]["forks"])
        self.assertIsNone(top[0]["forks_gained"])

    def test_fork_growth_in_series_rankings_and_build(self):
        repos = {
            1: repo(1, "a/alpha", language="Python", stars=120),
            2: repo(2, "b/backfill-only", language="Go", stars=200),
        }
        store.save_repos(self.data, repos)
        store.save_backfill(self.data, {2: ("2026-12-08", 200, [10, 20, 30])})
        # Snapshot on 12-01, missed 12-02..12-06 (carried forward), then 12-07 and 12-08.
        store.save_snapshot(self.data, "2026-12-01", {1: (100, 10)})
        store.save_snapshot(self.data, "2026-12-07", {1: (110, 14)})
        store.save_snapshot(self.data, "2026-12-08", {1: (140, 22)})

        latest, series = rank.build_series(self.data, log=lambda m: None)
        self.assertEqual(latest, "2026-12-08")
        self.assertEqual(series[1].latest_forks(), 22)
        self.assertEqual(series[1].forks_gained(1), 8)
        self.assertEqual(series[1].forks_gained(7), 12)
        self.assertIsNone(series[1].forks_gained(30))
        self.assertIsNone(series[2].latest_forks())
        self.assertIsNone(series[2].forks_gained(1))

        daily = rank.trending(repos, series, "daily")
        by_repo = {e["repo"]: e for e in daily}
        self.assertEqual(by_repo["a/alpha"]["forks"], 22)
        self.assertEqual(by_repo["a/alpha"]["forks_gained"], 8)
        self.assertIsNone(by_repo["b/backfill-only"]["forks"])
        self.assertIsNone(by_repo["b/backfill-only"]["forks_gained"])

        out = os.path.join(self.data, "dist")
        fake_cols = [{"slug": "demo", "name": "Demo", "description": "Demo", "repos": ["a/alpha", "b/backfill-only"]}]
        with mock.patch("trending.collections.load", return_value=fake_cols):
            build.build(self.data, out, log=lambda m: None)

        with open(os.path.join(out, "api/v1/trending/daily.json"), encoding="utf-8") as fh:
            daily_api = {i["repo"]: i for i in json.load(fh)["items"]}
        self.assertEqual(daily_api["a/alpha"]["forks"], 22)
        self.assertEqual(daily_api["a/alpha"]["forks_gained"], 8)

        with open(os.path.join(out, "api/v1/collections/demo.json"), encoding="utf-8") as fh:
            col_api = {i["repo"]: i for i in json.load(fh)["items"]}
        self.assertEqual(col_api["a/alpha"]["forks"], 22)
        self.assertEqual(col_api["a/alpha"]["forks_gained_7d"], 12)
        self.assertIsNone(col_api["a/alpha"]["forks_gained_30d"])
        self.assertIsNone(col_api["b/backfill-only"]["forks"])
        self.assertIsNone(col_api["b/backfill-only"]["forks_gained_7d"])


class LatestDayTest(unittest.TestCase):
    def test_history_newer_than_the_latest_snapshot_does_not_move_the_latest_day(self):
        with tempfile.TemporaryDirectory() as data:
            store.save_snapshot(data, "2026-12-08", {1: (100, 1), 2: (50, 1)})
            store.save_snapshot(data, "2026-12-09", {1: (110, 1), 2: (55, 1)})
            # Repository 2 was backfilled after the snapshot and already covers December 10.
            store.save_backfill(data, {2: ("2026-12-10", 70, [5, 5, 15])})
            latest, series = rank.build_series(data, log=lambda _: None)
            self.assertEqual(latest, "2026-12-09")
            self.assertEqual(sorted(series), [1, 2])
            self.assertEqual(list(series[2].totals), [50, 55])
            self.assertEqual(series[1].gained(1), 10)


class SnapshotFetchTest(unittest.TestCase):
    def test_large_batches_use_one_request_and_keep_order(self):
        from trending import snapshot
        calls = []

        class Client:
            def graphql(self, query, variables):
                calls.append(variables)
                # The second lookup comes back empty, as it does when GitHub drops part of a reply.
                return {"data": {name.replace("i", "a"): [{"databaseId": nid} for nid in ids]
                                 for name, ids in variables.items() if name != "i1"}}

        ids = list(range(250))
        nodes = snapshot.fetch(Client(), ids)
        self.assertEqual(len(calls), 1)
        self.assertEqual([len(v) for v in calls[0].values()], [100, 100, 50])
        self.assertEqual([n["databaseId"] for n in nodes[:100]], ids[:100])
        self.assertTrue(all(n is snapshot.FAILED for n in nodes[100:200]))
        self.assertEqual([n["databaseId"] for n in nodes[200:]], ids[200:])


class DiscoverRulesTest(unittest.TestCase):
    def test_new_tier_searches_each_age_rule_below_the_established_floor(self):
        import datetime
        from trending import discover
        queries = []

        class Client:
            def get(self, path, **params):
                queries.append(params["q"])
                return 200, {"total_count": 0, "items": []}, {}

        with mock.patch.object(discover.time, "sleep"):
            discover.discover(Client(), ["new"], today=datetime.date(2026, 12, 12), log=lambda _: None)
        self.assertEqual(queries, ["created:>=2026-09-13 stars:50..499", "created:>=2025-12-12 stars:100..499"])


class HistoryTest(unittest.TestCase):
    def test_parse_history(self):
        # Weeks start on Sunday. 2026-12-06 is a Sunday (1796515200).
        weeks = [
            {"week": 1796515200, "total": 14, "days": [6, 6, 2, 0, 0, 0, 0]},
            {"week": 1795910400, "total": 36, "days": [10, 3, 6, 7, 2, 4, 4]},
        ]
        last_day, gains, partial = parse_history(weeks, "2026-12-08")
        self.assertEqual(last_day, "2026-12-07")
        self.assertEqual(gains, [10, 3, 6, 7, 2, 4, 4, 6, 6])
        self.assertEqual(partial, 2)

    def test_parse_history_empty(self):
        self.assertIsNone(parse_history([], "2026-12-08"))


class StoreTest(unittest.TestCase):
    def test_day_follows_githubs_boundary_not_midnight_utc(self):
        import datetime
        at = lambda h, m=0: datetime.datetime(2026, 12, 9, h, m, tzinfo=datetime.timezone.utc)
        # Before 08:00 UTC GitHub is still counting stars into the previous day.
        self.assertEqual(store.current_day(at(0, 10)), "2026-12-08")
        self.assertEqual(store.current_day(at(7, 59)), "2026-12-08")
        self.assertEqual(store.current_day(at(8)), "2026-12-09")
        self.assertEqual(store.current_day(at(23, 59)), "2026-12-09")

    def test_repos_round_trip(self):
        with tempfile.TemporaryDirectory() as data:
            r = repo(7, "o/n", language="C", created="2020-01-02", archived=True, stars=5,
                     description='has, commas "and quotes"')
            store.save_repos(data, {7: r})
            self.assertEqual(store.load_repos(data), {7: r})
            self.assertTrue(os.path.exists(os.path.join(data, "repos.csv")))

    def test_clean(self):
        self.assertEqual(store.clean("a\n b\t c"), "a b c")
        self.assertEqual(len(store.clean("x" * 500)), 200)
        self.assertEqual(store.clean(None), "")

    def test_series_shard_is_case_insensitive(self):
        self.assertEqual(store.series_shard("Torvalds/Linux"), store.series_shard("torvalds/linux"))
        # Fixed value: the chart function computes the same shard in JavaScript.
        self.assertEqual(store.series_shard("torvalds/linux"), 913)


class FullHistoryTest(unittest.TestCase):
    def test_follows_pages_until_a_short_one(self):
        week = 1796515200  # Sunday 2026-12-06
        pages = {1: [{"week": week - 7 * 86400 * n, "days": [1] * 7} for n in range(30)],
                 2: [{"week": week - 7 * 86400 * (30 + n), "days": [2] * 7} for n in range(4)]}

        class Client:
            calls = []

            def check(self, resource):
                pass

            def get(self, path, **params):
                self.calls.append(params["page"])
                return 200, pages.get(params["page"], []), {}

        client = Client()
        weeks = backfill.full_history(client, 1)
        self.assertEqual(client.calls, [1, 2])
        self.assertEqual(len(weeks), 34)
        last_day, gains, partial = parse_history(weeks, "2026-12-09")
        self.assertEqual(last_day, "2026-12-08")
        self.assertEqual(len(gains), 33 * 7 + 3)
        self.assertEqual(gains[0], 2)


if __name__ == "__main__":
    unittest.main()
