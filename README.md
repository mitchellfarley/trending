<div align="center">

# ☄️ trending

**An open daily record of what is rising in open source.**

Star growth for more than 175,000 GitHub repositories, recorded every day and published as free rankings,<br>
an API, README charts and public-domain data. No account, no key, no cost.

[**trending.co**](https://trending.co) · [API](docs/api.md) · [Collections](https://trending.co/collections/) · [Contribute](CONTRIBUTING.md) · [Discussions](../../discussions)

[![Tests](https://github.com/mitchellfarley/trending/actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![Code: MIT](https://img.shields.io/badge/code-MIT-blue.svg)](LICENSE)
[![Data: CC0](https://img.shields.io/badge/data-CC0-blue.svg)](NOTICE)
[![Pull requests welcome](https://img.shields.io/badge/pull%20requests-welcome-brightgreen.svg)](CONTRIBUTING.md)

<a href="https://trending.co"><img src="https://trending.co/card/weekly.svg" alt="Trending this week" width="480"></a>

<sub>This list is frozen: see the note below.</sub>

</div>

> [!NOTE]
> **This project is archived as of December 23, 2026.** Data collection stopped on December 16; the site, the API
> and the charts still work but show data through December 14, 2026 and no longer update. The code is MIT and the
> data is public domain, so anyone is welcome to fork it and carry on: [docs/hosting.md](docs/hosting.md) explains
> how to run a copy. Thank you to everyone who contributed.

## Contents

- [What you get](#what-you-get)
- [Put it in your README](#put-it-in-your-readme)
- [Use the API](#use-the-api)
- [Why this exists](#why-this-exists)
- [Contribute](#contribute)
- [Fork it to track your own corner of open source](#fork-it-to-track-your-own-corner-of-open-source)
- [Run it locally](#run-it-locally)
- [How it works](#how-it-works)
- [Honest limits](#honest-limits)

## What you get

| | |
|---|---|
| **Trending** | The repositories that gained the most stars today, this week and this month, overall and for more than 40 languages. |
| **Breakout** | The repositories growing fastest relative to their size, so small projects taking off are not buried. |
| **Collections** | 138 curated lists (vector databases, coding agents, web frameworks and more), each ranked by recent growth. |
| **Context** | Hacker News discussions shown beside the repositories they link to. Show HN can also match a repository's configured homepage. |
| **Charts and badges** | Live images for any tracked repository, ready to paste into a README. |
| **Open data** | Every daily snapshot as a CSV file, public domain. |

The ranking rule is a few lines of Python that anyone can read and change: [docs/ranking.md](docs/ranking.md).

## Put it in your README

Every image follows the reader's light or dark theme and updates by itself.

**Star history**

[![Star history of rustdesk/rustdesk](https://trending.co/chart/rustdesk/rustdesk.svg)](https://trending.co)

```markdown
[![Star history](https://trending.co/chart/OWNER/REPO.svg)](https://trending.co)
```

Add `?days=90` for a shorter window or `?days=all` for everything recorded. The default is the last year.

**Stars gained this week**

[![Stars gained this week](https://trending.co/badge/rustdesk/rustdesk.svg)](https://trending.co)

```markdown
[![Stars gained this week](https://trending.co/badge/OWNER/REPO.svg)](https://trending.co)
```

**A live top 10**

[![Trending this week in Rust](https://trending.co/card/weekly/rust.svg)](https://trending.co)

```markdown
[![Trending this week](https://trending.co/card/weekly.svg)](https://trending.co)
[![Trending this week in Rust](https://trending.co/card/weekly/rust.svg)](https://trending.co)
```

Use `daily`, `weekly` or `monthly`, and any language from [`/api/v1/languages.json`](https://trending.co/api/v1/languages.json).

All of them accept `?theme=light` or `?theme=dark` to force a theme.

> **Moving from an OSSInsight star history widget?** Replace the old image address with the chart address above
> and add `?days=all`. If the chart starts later than your repository did, open an issue and we will load its
> complete history.

Is your repository not tracked? Add one line to [`tracked.txt`](tracked.txt).

## Use the API

Static JSON from a CDN, open to any origin, no key. Subscribe to the [daily Atom feed](https://trending.co/feed.xml) in your feed reader.

```sh
curl https://trending.co/api/v1/trending/weekly.json
curl https://trending.co/api/v1/trending/weekly/rust.json
curl https://trending.co/api/v1/breakout/weekly.json
curl https://trending.co/api/v1/collections/vector-database.json
curl https://trending.co/api/v1/repos/rustdesk/rustdesk.json
```

Every address and field is listed in [docs/api.md](docs/api.md). The raw daily snapshots are CSV files on the
[`data` branch](../../tree/data), described in [docs/data.md](docs/data.md).

## Why this exists

For years anyone could work out which projects were taking off, because GitHub's public data showed every star
as it happened. In 2026 that changed:

- The public event feed stopped carrying most star events.
- The list of who starred a repository became private to its maintainers.
- [OSSInsight](https://github.com/pingcap/ossinsight), the main open analytics site, shut down on
  December 4, 2026. Its API is gone and its README charts are frozen.

GitHub's own trending page has no history, no API and an unpublished formula. So this project keeps the record
itself, in the open, in a way that costs nothing to run and that anyone can fork.

## Contribute

Most contributions are one small text change and need nothing installed.

| I want to… | Do this |
|---|---|
| Track a repository | Add one line to [`tracked.txt`](tracked.txt) |
| Fix or extend a collection | Edit its file in [`collections/`](collections) |
| Start a new collection | Add a file to [`collections/`](collections) |
| Improve the ranking | Read [docs/ranking.md](docs/ranking.md), then open an issue or pull request |
| Build something on the data | Use the API, then show it in [Discussions](../../discussions) |

[CONTRIBUTING.md](CONTRIBUTING.md) has the details. New here? Pick up a
[good first issue](../../issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).

Thank you to everyone who has contributed:

<a href="https://github.com/mitchellfarley/trending/graphs/contributors"><img src="https://contrib.rocks/image?repo=mitchellfarley/trending" alt="Contributors"></a>

## Fork it to track your own corner of open source

A fork is a complete, free tracker of its own: daily snapshots, rankings, an API and a site on GitHub Pages. Use it
for your organization's repositories, your ecosystem, or the competitors you watch.

1. Fork this repository.
2. Put the repositories you care about in `tracked.txt` and `collections/` (delete the collections you do not want).
3. In the fork's settings: set Pages to deploy from GitHub Actions, and add a repository variable
   `TRENDING_TIERS` with the value `named` so it tracks only your list.
4. Enable Actions in the fork and run the "Collect" workflow once.

Your site appears at `https://YOUR-NAME.github.io/trending/` and updates itself every day. Details are in
[docs/hosting.md](docs/hosting.md). If you build something with it, open a discussion and show it.

## Run it locally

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
python -m trending hn           # record Hacker News stories
```

## How it works

```
GitHub API ──► daily snapshot (GitHub Actions) ──► CSV files on the data branch
                                                        │
                                  build: rankings, API, site ──► GitHub Pages ──► trending.co
```

No database, no server. [docs/hosting.md](docs/hosting.md) explains each piece.

## Honest limits

- History is daily, not live. A day ends at 08:00 UTC, when GitHub closes its own daily star counts.
- Only tracked repositories are ranked. The rule is in [docs/data.md](docs/data.md); anyone can add more.
- Suspicious stars are not discounted yet. That is the most valuable open problem here
  ([#1](../../issues/1)).
- Most charts start about seven months before the repository was first tracked. Complete history is loaded on
  request.

## Credits and license

Code: [MIT](LICENSE). Data: CC0 1.0. The first collections were converted from OSSInsight's, which are
Apache 2.0 (see [NOTICE](NOTICE)). Thank you to the OSSInsight team and everyone who curated them.

This project is not affiliated with GitHub.
