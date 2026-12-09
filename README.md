# trending ☄️

**An open daily record of what is rising in open source.**

trending records the star count of tens of thousands of GitHub repositories every day and publishes the result
as free data: rankings, a JSON API, charts for your README, and the raw CSV files. No account, no key, no cost.

**Live site: [trending.co](https://trending.co)**

[![Trending this week](https://trending.co/card/weekly.svg)](https://trending.co)

That list is live: it is rebuilt from the data every day. If this is useful to you, a star helps other people find it.

## Why

For years anyone could work out which projects were taking off, because GitHub's public data showed every star
as it happened. In 2026 that changed:

- The public event feed stopped carrying most star events.
- The list of who starred a repository became private to its maintainers.
- [OSSInsight](https://github.com/pingcap/ossinsight), the main open analytics site, shut down on
  December 4, 2026. Its API is gone and its README charts are frozen.

GitHub's own trending page has no history, no API and an unpublished formula. So this project keeps the record
itself, in the open, in a way that costs nothing to run and that anyone can fork.

## What you get

### Rankings

- **Trending:** repositories that gained the most stars today, this week and this month, overall and by language.
- **Breakout:** repositories growing fastest relative to their size.
- **Collections:** 130+ curated lists (vector databases, coding agents, web frameworks and more), each ranked by
  recent growth.

The formula is a few lines of Python, documented in [docs/ranking.md](docs/ranking.md).

### Charts

A star history chart for any tracked repository. It follows the reader's light or dark theme.

```markdown
[![Star history](https://trending.co/chart/OWNER/REPO.svg)](https://trending.co)
```

Options: `?days=90` for a shorter window, `?days=all` for everything recorded, `?theme=light` or `?theme=dark`
to force a theme. The default is the last year.

For a compact badge showing the last seven days of star growth:

```markdown
[![Stars gained this week](https://trending.co/badge/OWNER/REPO.svg)](https://trending.co)
```

The badge also supports `?theme=light` and `?theme=dark`.

For a live top 10 you can put in a README or a blog post:

```markdown
[![Trending this week](https://trending.co/card/weekly.svg)](https://trending.co)
[![Trending this week in Rust](https://trending.co/card/weekly/rust.svg)](https://trending.co)
```

Use `daily`, `weekly` or `monthly`, and any language slug from `/api/v1/languages.json`.

Moving from an OSSInsight chart? Replace the old image address with the one above.

### API

Static JSON, served from a CDN, with open CORS. No key.

| Address | What it returns |
|---|---|
| `/api/v1/trending/{daily,weekly,monthly}.json` | Top 100 by stars gained (includes `stars`, `gained`, `growth_pct`, `forks`, `forks_gained`) |
| `/api/v1/trending/{period}/{language}.json` | Top 50 for one language, for example `weekly/rust.json` (same fields as trending) |
| `/api/v1/breakout/{daily,weekly,monthly}.json` | Top 50 by growth relative to size (includes `stars`, `gained`, `growth_pct`, `forks`, `forks_gained`) |
| `/api/v1/collections.json` | All collections |
| `/api/v1/collections/{slug}.json` | One collection, ranked (includes `stars`, `gained_7d`, `gained_30d`, `forks`, `forks_gained_7d`, `forks_gained_30d`) |
| `/api/v1/repos/{owner}/{repo}.json` | Daily star totals for one repository |
| `/api/v1/languages.json` | Languages that have their own lists |
| `/api/v1/hn.json` | Tracked repositories with a recent Hacker News story, most points first |
| `/api/v1/meta.json` | Latest day covered and how many repositories are tracked |

Every ranking and collection entry also has an `hn` field: the most-discussed Hacker News story of the last 30 days that links to the repository (`id`, `url`, `title`, `points`, `comments`, `date`), or `null`. It is context only and never changes the order.

```sh
curl https://trending.co/api/v1/trending/weekly.json
```

### Data

Every daily snapshot is a CSV file on the [`data` branch](../../tree/data), public domain (CC0).
[docs/data.md](docs/data.md) describes the files and exactly which repositories are tracked.

## Contribute

Most contributions are one small text change and need nothing installed.

| I want to… | Do this |
|---|---|
| Track a repository | Add one line to [`tracked.txt`](tracked.txt) |
| Fix or extend a collection | Edit its file in [`collections/`](collections) |
| Start a new collection | Add a file to [`collections/`](collections) |
| Improve the ranking | Read [docs/ranking.md](docs/ranking.md), then open an issue or pull request |
| Build something on the data | Use the API, then tell us in Discussions |

[CONTRIBUTING.md](CONTRIBUTING.md) has the details. New here? Try a
[good first issue](../../issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).

## Run it yourself

Python 3.11 or newer. No dependencies.

```sh
git clone https://github.com/mitchellfarley/trending && cd trending
git fetch origin data && git worktree add data origin/data   # the dataset
python -m trending build --out dist                           # build the site and API
python -m http.server -d dist                                 # open http://localhost:8000
python -m unittest discover -s tests                          # run the tests
```

To collect data yourself you need a GitHub token in `GITHUB_TOKEN` (or the GitHub CLI logged in):

```sh
python -m trending discover     # find repositories to track
python -m trending snapshot     # record today's totals
python -m trending backfill     # fetch earlier history
```

## Fork it to track your own corner of open source

A fork is a complete, free tracker of its own: daily snapshots, rankings, an API and a site on GitHub Pages. Use it
for your organization's repositories, your ecosystem, or the competitors you watch.

1. Fork this repository.
2. Put the repositories you care about in `tracked.txt` and `collections/` (delete the collections you do not want).
3. In the fork's settings: set Pages to deploy from GitHub Actions, and add a repository variable
   `TRENDING_TIERS` with the value `named` so it tracks only your list.
4. Enable Actions in the fork and run the "Daily snapshot" workflow once.

Your site appears at `https://YOUR-NAME.github.io/trending/` and updates itself every day. Details are in
[docs/hosting.md](docs/hosting.md). If you build something with it, open a discussion and show it.

## How it works

```
GitHub API ──► daily snapshot (GitHub Actions) ──► CSV files on the data branch
                                                        │
                                  build: rankings, API, site ──► GitHub Pages ──► trending.co
```

No database, no server. [docs/hosting.md](docs/hosting.md) explains each piece.

## Honest limits

- History is daily, not live.
- Only tracked repositories are ranked. The rule is in [docs/data.md](docs/data.md); anyone can add more.
- Suspicious stars are not discounted yet. That is the most valuable open problem here.
- Charts go back about seven months before a repository was first tracked, and grow from there.

## Credits and license

Code: [MIT](LICENSE). Data: CC0 1.0. The first collections were converted from OSSInsight's, which are
Apache 2.0 (see [NOTICE](NOTICE)). Thank you to the OSSInsight team and everyone who curated them.

This project is not affiliated with GitHub.
