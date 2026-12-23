# How the ranking works

The whole formula lives in [`trending/rank.py`](../trending/rank.py). It is short on purpose. If you think it
is wrong, open an issue or a pull request: the ranking is meant to be argued about in public.

## The data behind it

For every tracked repository we keep the star total at the end of each day. A day ends at 08:00 UTC, the moment GitHub's own star history closes it. A gain is only reported when the days at both ends of the window were actually recorded. "Gained" always means the
total at the end of the latest day minus the total at the end of an earlier day:

| List | Window |
|---|---|
| daily | 1 day |
| weekly | 7 days |
| monthly | 30 days |

A repository appears in a list only when its history covers the whole window.

## Trending

Repositories sorted by stars gained in the window, largest first. Ties go to the repository with more stars.
Archived repositories are left out. That is all.

## Breakout

Trending favours projects that are already large. Breakout ranks by growth relative to size:

```
score = gained / max(stars at the start of the window, 50)
```

To keep tiny repositories from topping the list on a handful of stars, a repository needs a minimum gain to
qualify: 25 stars for daily, 100 for weekly, 300 for monthly.

## What the ranking does not do yet

- **It does not discount suspicious stars.** Researchers have documented millions of purchased stars on GitHub.
  We publish raw gains today and want an open, testable way to flag star patterns that look bought. This is the
  most valuable open problem in the project; see the issue tracker.
- **It only looks at stars.** Forks, contributors, releases and downloads would say more about real use.
- **It only covers tracked repositories.** See [data.md](data.md) for the tracking rule.

## Two kinds of numbers

History from before a repository was tracked comes from GitHub's star history endpoint, which counts stars that
still exist by the day they were given. History from the daily snapshots is the change in the total, so it also
reflects people removing stars. The two agree closely but not exactly.
