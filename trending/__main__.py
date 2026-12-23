"""Command line entry point: python -m trending <command>."""
import argparse
import sys

from . import collections, store
from .github import Client


def main(argv=None):
    parser = argparse.ArgumentParser(prog="trending", description=__doc__)
    parser.add_argument("--data", default="data", help="path to a checkout of the data branch")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("discover", help="find repositories to track")
    p.add_argument("--tier", action="append", choices=["established", "new", "named"],
                   help="which tiers to refresh (default: all)")
    p = sub.add_parser("snapshot", help="record today's star and fork totals")
    p.add_argument("--day", help="label for the snapshot (default: the day that just ended, at 08:00 UTC)")
    p = sub.add_parser("backfill", help="fetch star history for repositories that have none")
    p.add_argument("--budget", type=int, default=None,
                   help="most repositories to fetch in this run (default: as far as the hourly quota goes)")
    p.add_argument("--refresh", action="store_true",
                   help="bring existing histories up to yesterday instead of fetching new ones (needs --budget)")
    p.add_argument("--repo", action="append", metavar="OWNER/NAME",
                   help="fetch the complete history of this repository (repeatable)")
    p = sub.add_parser("hn", help="record Hacker News stories that link to tracked repositories")
    p.add_argument("--days", type=int, default=7, help="how many days back to sweep")
    p = sub.add_parser("build", help="build the API files and the website")
    p.add_argument("--out", default="dist")
    sub.add_parser("validate", help="check collections/ and tracked.txt")
    args = parser.parse_args(argv)

    if args.cmd == "validate":
        problems = collections.validate()
        for problem in problems:
            print(problem)
        print("ok" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    if args.cmd == "build":
        from . import build
        build.build(args.data, args.out)
        return 0
    if args.cmd == "hn":
        from . import hn
        hn.sweep(args.data, args.days)
        return 0

    client = Client()
    if args.cmd == "discover":
        from . import discover, resolve
        tiers = args.tier or ["established", "new", "named"]
        repos = store.load_repos(args.data)
        found = discover.discover(client, [t for t in tiers if t != "named"])
        added = discover.merge(repos, found)
        if "named" in tiers:
            before = len(repos)
            resolve.resolve(client, repos, collections.all_names())
            added += len(repos) - before
        store.save_repos(args.data, repos)
        print(f"discover: {added} new, {len(repos)} tracked")
    elif args.cmd == "snapshot":
        from . import snapshot
        snapshot.snapshot(client, args.data, args.day)
    elif args.cmd == "backfill":
        from . import backfill
        if args.repo:
            backfill.backfill_named(client, args.data, args.repo)
        elif args.refresh:
            backfill.refresh(client, args.data, args.budget or 500, collections.all_names())
        else:
            backfill.backfill(client, args.data, args.budget, collections.all_names())
    return 0


if __name__ == "__main__":
    sys.exit(main())
