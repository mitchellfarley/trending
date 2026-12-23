import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from trending import build, store


ATOM = {"a": "http://www.w3.org/2005/Atom"}


class FeedTest(unittest.TestCase):
    def test_build_emits_snapshot_ranking_and_autodiscovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            out = Path(tmp) / "dist"
            home = "https://example.test/group/trending"
            repos = {i: store.Repo(i, str(i), f"demo/repo-{i}") for i in range(1, 15)}
            repos[10].name = "demo/repo&ten"
            repos[13].archived = True
            store.save_repos(data, repos)
            store.save_snapshot(data, "2026-12-01", {i: (100 + i, 0) for i in range(1, 14)})
            day_two = {i: (105 + i, 0) for i in range(1, 13)}
            day_two.update({3: (118, 0), 13: (500, 0), 14: (600, 0)})
            store.save_snapshot(data, "2026-12-02", day_two)
            store.save_snapshot(data, "2026-12-04", {3: (900, 0)})

            with patch.dict(os.environ, TRENDING_LIVE_COUNTS=""), patch.object(build, "SITE_URL", home):
                build.build(data, out, log=lambda _: None)

            feed = ET.parse(out / "feed.xml").getroot()
            self.assertEqual(feed.tag, "{http://www.w3.org/2005/Atom}feed")
            self.assertEqual(feed.findtext("a:id", namespaces=ATOM), home + "/feed.xml")
            self.assertEqual(feed.findtext("a:updated", namespaces=ATOM), "2026-12-05T08:00:00Z")
            self.assertEqual(feed.find("a:link[@rel='self']", ATOM).get("href"), home + "/feed.xml")
            entries = feed.findall("a:entry", ATOM)
            self.assertEqual([e.findtext("a:id", namespaces=ATOM) for e in entries],
                             [home + "/feed.xml#" + d for d in ("2026-12-04", "2026-12-02", "2026-12-01")])
            contents = [e.findtext("a:content", namespaces=ATOM) for e in entries]
            lines = contents[1].splitlines()
            self.assertEqual(len(lines), 10)
            self.assertEqual(lines[:2], ["1. demo/repo-3 (+15 stars)", "2. demo/repo-12 (+5 stars)"])
            self.assertIn("4. demo/repo&ten (+5 stars)", lines)
            self.assertNotIn("demo/repo-13", contents[1])
            self.assertNotIn("demo/repo-14", contents[1])
            self.assertEqual(contents[0], "No positive one-day gains from comparable snapshots.")
            self.assertEqual(contents[-1], contents[0])
            for page in (out / "index.html", out / "collections/index.html", out / "404.html"):
                self.assertIn(f'rel="alternate" type="application/atom+xml" title="Trending on GitHub" href="{home}/feed.xml"',
                              page.read_text(encoding="utf-8"))

    def test_empty_feed_uses_build_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            generated = "2026-12-02T09:00:00Z"
            feed = ET.fromstring(build.atom_feed(tmp, {}, generated))
            self.assertEqual(feed.findtext("a:updated", namespaces=ATOM), generated)
            self.assertEqual(feed.findall("a:entry", ATOM), [])
