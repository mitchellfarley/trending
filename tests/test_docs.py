"""The README and docs must keep up with what the build publishes."""
import os
import re
import tempfile
import unittest

from trending import build, store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


class DocsTest(unittest.TestCase):
    def test_every_published_api_address_is_documented(self):
        with tempfile.TemporaryDirectory() as data:
            store.save_repos(data, {1: store.Repo(id=1, node_id="n1", name="a/alpha", language="Python", stars=5)})
            store.save_snapshot(data, "2026-12-07", {1: (4, 0)})
            store.save_snapshot(data, "2026-12-08", {1: (5, 0)})
            out = os.path.join(data, "dist")
            build.build(data, out, log=lambda m: None)
            published = sorted(os.listdir(os.path.join(out, "api", "v1")))
            images = sorted(name for name in os.listdir(out) if name in ("card", "chart", "badge"))
        api = read("docs/api.md")
        for name in published:
            stem = name[:-5] if name.endswith(".json") else name
            self.assertIn(f"/api/v1/{stem}", api, f"docs/api.md does not mention /api/v1/{stem}")
        for name in images:
            self.assertIn(f"/{name}/", api, f"docs/api.md does not mention /{name}/")

    def test_readme_links_to_files_that_exist(self):
        readme = read("README.md")
        for target in re.findall(r"\]\(([^)#?]+)[^)]*\)", readme):
            if target.startswith(("http://", "https://", "../../", "mailto:")):
                continue
            self.assertTrue(os.path.exists(os.path.join(ROOT, target)), f"README links to missing file {target}")

    def test_readme_examples_use_addresses_the_site_serves(self):
        readme = read("README.md")
        for path in set(re.findall(r"https://trending\.co(/(?:api/v1|chart|badge|card)/[^\s)\"`]*)", readme)):
            family = "/" + "/".join(path.strip("/").split("/")[:3 if path.startswith("/api/") else 1])
            self.assertIn(family.rstrip("/").rsplit(".", 1)[0], read("docs/api.md"), f"README uses undocumented {path}")


if __name__ == "__main__":
    unittest.main()
