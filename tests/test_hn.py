import io
import re
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from trending import build, hn, snapshot, store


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

    def test_homepages_skip_ambiguous_and_shared_path_mismatches_without_changing_ranking(self):
        repos = {
            1: repo(1, "a/alpha", stars=500, homepage="https://shared.example/a"),
            2: repo(2, "b/beta", stars=90, homepage="https://shared.example/b/"),
            3: repo(3, "c/gamma", stars=12, homepage="https://common.example/"),
            4: repo(4, "d/delta", stars=10, homepage="https://common.example"),
        }
        store.save_repos(self.data, repos)
        self.assertEqual(store.load_repos(self.data), repos)
        store.save_snapshot(self.data, "2026-12-07", {1: (400, 1), 2: (80, 1)})
        store.save_snapshot(self.data, "2026-12-08", {1: (500, 1), 2: (90, 1)})
        direct = self.opener([self.hit(1, "https://github.com/a/alpha", 40)])
        homepage = self.opener([self.hit(1, "https://shared.example/b", 4000),
                                self.hit(2, "https://SHARED.example:443/b", 3000),
                                self.hit(3, "https://shared.example/b/other", 4000),
                                self.hit(4, "https://common.example", 4000),
                                self.hit(5, "https://shared.example/B", 4000),
                                self.hit(6, "https://shared.example/b?project=other", 4000)])
        out = os.path.join(self.data, "dist")

        def ranked_items():
            build.build(self.data, out, log=lambda _: None)
            with open(os.path.join(out, "api/v1/trending/daily.json"), encoding="utf-8") as fh:
                return json.load(fh)["items"]

        hn.sweep(self.data, days=1, now=self.now, opener=direct, log=lambda _: None,
                 show_opener=self.opener([]))
        before = ranked_items()
        stories = hn.sweep(self.data, days=1, now=self.now, opener=direct, log=lambda _: None,
                           show_opener=homepage)
        after = ranked_items()
        self.assertEqual({item: (value[0], value[2]) for item, value in stories.items()},
                         {1: (1, 40), 2: (2, 3000)})
        self.assertIsNone(before[1]["hn"])
        self.assertEqual(after[1]["hn"]["id"], 2)
        self.assertEqual([{k: v for k, v in item.items() if k != "hn"} for item in before],
                         [{k: v for k, v in item.items() if k != "hn"} for item in after])

    def test_show_hn_budget_includes_failed_or_truncated_day(self):
        repos = store.load_repos(self.data)
        repos[2].homepage = "https://beta.example"
        store.save_repos(self.data, repos)
        log, requests = [], []

        def open_show(req, timeout=None):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
            requests.append(query)
            if len(requests) == 2:
                raise OSError("fixture transport failure")
            return io.BytesIO(json.dumps({
                "hits": [self.hit(2, "https://beta.example", 25)], "nbPages": 3,
            }).encode())

        direct = self.opener([self.hit(1, "https://github.com/a/alpha", 40, age_hours=30)])
        stories = hn.sweep(self.data, days=2, now=self.now, opener=direct, log=log.append, show_opener=open_show)
        self.assertEqual(sorted(stories), [1, 2])
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(q["tags"] == ["show_hn"] and q["page"] == ["0"] for q in requests))
        self.assertNotEqual(requests[0]["numericFilters"], requests[1]["numericFilters"])
        self.assertTrue(any("incomplete: first page only" in entry for entry in log))
        self.assertTrue(any("incomplete: request or response failed" in entry for entry in log))

    def test_show_hn_does_not_follow_redirects(self):
        paths = []

        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(urllib.parse.urlsplit(self.path).path)
                self.send_response(302)
                self.send_header("Location", "/another-request")
                self.end_headers()

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Redirect) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                log = []
                with patch.object(hn, "SEARCH", f"http://127.0.0.1:{server.server_port}/search"):
                    self.assertEqual(hn.fetch_show_hn(self.now - 86400, self.now, log=log.append), [])
                self.assertEqual(paths, ["/search"])
                self.assertTrue(any("incomplete" in entry for entry in log))
            finally:
                server.shutdown()
                thread.join()

    def test_old_csv_builds_and_snapshot_keeps_optional_homepage(self):
        with open(os.path.join(self.data, "repos.csv"), "w", encoding="utf-8") as fh:
            fh.write("id,node_id,name,language,created,archived,stars,description\n1,n1,a/alpha,,,0,500,old\n")
        self.assertEqual(store.load_repos(self.data)[1].homepage, "")
        store.save_snapshot(self.data, "2026-12-07", {1: (400, 1)})
        store.save_snapshot(self.data, "2026-12-08", {1: (500, 1)})
        build.build(self.data, os.path.join(self.data, "old-dist"), log=lambda _: None)
        self.assertTrue(os.path.isfile(os.path.join(self.data, "old-dist", "api/v1/trending/daily.json")))
        stories = hn.sweep(self.data, days=1, now=self.now,
                           opener=self.opener([self.hit(1, "https://github.com/a/alpha", 40)]),
                           log=lambda _: None, show_opener=lambda *_a, **_k: self.fail("unnecessary Show HN request"))
        self.assertIn(1, stories)

        class Client:
            def graphql(self, query, variables):
                if "homepageUrl" not in query:
                    raise AssertionError("snapshot must request homepageUrl")
                return {"data": {"nodes": [{"nameWithOwner": "a/alpha", "stargazerCount": 530, "forkCount": 2,
                                           "isArchived": False, "homepageUrl": "https://alpha.example/"}]}}

        self.assertTrue(snapshot.snapshot(Client(), self.data, "2026-12-09", log=lambda _: None))
        self.assertEqual(store.load_repos(self.data)[1].homepage, "https://alpha.example/")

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
