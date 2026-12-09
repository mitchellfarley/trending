import io
import re
import json
import os
import tempfile
import unittest
import urllib.parse

from trending import build, hn, store


def repo(rid, name, **kw):
    return store.Repo(id=rid, node_id=f"n{rid}", name=name, **kw)


class UrlTest(unittest.TestCase):
    def test_repo_from_url(self):
        cases = {
            "https://github.com/Owner/Repo": "owner/repo",
            "https://github.com/owner/repo/releases/tag/v1": "owner/repo",
            "http://www.github.com/owner/repo.git": "owner/repo",
            "https://github.com/owner": None,
            "https://github.com/orgs/owner/discussions/1": None,
            "https://gist.github.com/owner/abc": None,
            "https://blog.github.com/owner/repo": None,
            "https://example.com/?u=github.com/owner/repo": None,
            "": None,
            None: None,
        }
        for url, want in cases.items():
            self.assertEqual(hn.repo_from_url(url), want, url)


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = self.tmp.name
        store.save_repos(self.data, {1: repo(1, "a/alpha", stars=500), 2: repo(2, "b/beta", stars=90),
                                     3: repo(3, "mitchellfarley/trending", stars=12)})
        self.now = 1796774400  # 2026-12-09 00:00 UTC

    def tearDown(self):
        self.tmp.cleanup()

    def opener(self, hits):
        def open_(request, timeout=None):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
            lo, hi = map(int, re.findall(r"\d+", query["numericFilters"][0].replace("created_at_i", "")))
            found = [h for h in hits if lo <= h["created_at_i"] < hi]
            return io.BytesIO(json.dumps({"hits": found, "nbPages": 1}).encode())
        return open_

    def hit(self, item, url, points, age_hours=1, comments=3):
        return {"objectID": str(item), "url": url, "points": points, "num_comments": comments,
                "title": f"Story {item}", "created_at_i": self.now - age_hours * 3600}

    def test_sweep_records_tracked_repositories_and_refreshes_scores(self):
        hits = [self.hit(10, "https://github.com/A/Alpha", 4),
                self.hit(11, "https://github.com/nobody/untracked", 900),
                self.hit(12, "https://github.com/b/beta/issues/7", 40, age_hours=30)]
        stories = hn.sweep(self.data, days=2, now=self.now, opener=self.opener(hits), log=lambda m: None)
        self.assertEqual(sorted(stories), [10, 12])
        self.assertEqual(stories[12], (2, "2026-12-07", 40, 3, "Story 12"))

        hits[0]["points"] = 250
        hn.sweep(self.data, days=2, now=self.now, opener=self.opener(hits), log=lambda m: None)
        self.assertEqual(store.load_hn(self.data)[10][2], 250)

    def test_best_story_needs_points_and_must_be_recent(self):
        stories = {1: (1, "2026-12-08", 9, 0, "too quiet"), 2: (1, "2026-12-07", 30, 5, "good"),
                   3: (1, "2026-12-06", 80, 9, "better"), 4: (2, "2026-10-01", 500, 99, "too old")}
        best = hn.best_by_repo(stories, "2026-12-08")
        self.assertEqual(list(best), [1])
        self.assertEqual(best[1]["title"], "better")
        self.assertEqual(best[1]["url"], "https://news.ycombinator.com/item?id=3")

    def test_build_attaches_stories_without_changing_the_order(self):
        store.save_snapshot(self.data, "2026-12-07", {1: (400, 1), 2: (80, 1)})
        store.save_snapshot(self.data, "2026-12-08", {1: (500, 1), 2: (90, 1), 3: (12, 4)})
        store.save_hn(self.data, {7: (2, "2026-12-08", 300, 120, "Show HN: beta")})
        out = os.path.join(self.data, "dist")
        build.build(self.data, out, log=lambda m: None)
        with open(os.path.join(out, "api/v1/trending/daily.json"), encoding="utf-8") as fh:
            items = json.load(fh)["items"]
        self.assertEqual([i["repo"] for i in items], ["a/alpha", "b/beta"])
        self.assertIsNone(items[0]["hn"])
        self.assertEqual(items[1]["hn"]["points"], 300)
        with open(os.path.join(out, "api/v1/hn.json"), encoding="utf-8") as fh:
            self.assertEqual([i["repo"] for i in json.load(fh)["items"]], ["b/beta"])
        with open(os.path.join(out, "index.html"), encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("news.ycombinator.com/item?id=7", page)
        self.assertIn('<b id="own-stars">12</b> <span id="own-stars-word">stars</span>', page)
        with open(os.path.join(out, "card/daily.svg"), encoding="utf-8") as fh:
            svg = fh.read()
        self.assertIn("Trending today", svg)
        self.assertLess(svg.index("a/alpha"), svg.index("b/beta"))
        self.assertIn("+100", svg)
        self.assertIn('<b id="own-forks">4</b> <span id="own-forks-word">forks</span>', page)
        self.assertIn("api.github.com/repos/mitchellfarley/trending", page)


if __name__ == "__main__":
    unittest.main()
