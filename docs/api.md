# The API

Static JSON files, rebuilt with the site, served from a CDN with open CORS. No key and no rate limit of ours.
The base address is `https://trending.co`.

## Addresses

| Address | What it returns |
|---|---|
| `/api/v1/trending/{daily,weekly,monthly}.json` | Top 100 by stars gained |
| `/api/v1/trending/{period}/{language}.json` | Top 50 for one language, for example `weekly/rust.json` |
| `/api/v1/breakout/{daily,weekly,monthly}.json` | Top 50 by growth relative to size |
| `/api/v1/collections.json` | All collections |
| `/api/v1/collections/{slug}.json` | One collection, ranked |
| `/api/v1/repos/{owner}/{repo}.json` | Daily star totals for one repository (`?days=90`, `?days=all`) |
| `/api/v1/languages.json` | Languages that have their own lists, with `repos` (tracked) and `with_history` (those with more than a week of history, which is what weekly and monthly lists can draw on) |
| `/api/v1/hn.json` | Tracked repositories with a recent Hacker News story, most points first |
| `/api/v1/meta.json` | Latest day covered, when its snapshot was read (`snapshot_read`, UTC), how many repositories are tracked, and this project's own stars and forks |
| `/api/v1/series/NNNN.json` | Internal: the per-repository series, in 1,024 shards. Use `/api/v1/repos/` instead. |

Every response carries `day` (the latest day covered; days end at 08:00 UTC, as GitHub's star history does), `generated`, `source` and `license`.

## Atom feed

[/feed.xml](https://trending.co/feed.xml) includes one entry per stored daily
snapshot, newest first. It lists up to 10 repositories by positive star gains
between consecutive daily snapshots, excluding currently archived repositories.
It does not infer gains across missing days or use backfilled history.

## Fields

Ranking entries (`trending`, `breakout`):

| Field | Meaning |
|---|---|
| `rank`, `repo`, `url`, `description`, `language`, `created` | Identity |
| `stars` | Star total at the end of `day` |
| `gained` | Stars gained over the period. Collections report `null` when the day the period starts from was never recorded; rankings leave such repositories out |
| `growth_pct` | `gained` as a percentage of the stars at the start of the period |
| `forks`, `forks_gained` | Fork total and forks gained over the period; `null` until enough snapshots exist |
| `hn` | The most-discussed Hacker News story of the last 30 days that links to the repository, or a Show HN post that matches its configured homepage (`id`, `url`, `title`, `points`, `comments`, `date`), or `null` |

Homepage matching skips ambiguous URLs. The Show HN pass reads at most one result page for each covered day, so homepage coverage can be partial.

Collection entries carry `stars`, `gained_7d`, `gained_30d`, `forks`, `forks_gained_7d`, `forks_gained_30d` and `hn`.

The `hn` field is context only. It never changes the order of any list.

## Images

| Address | What it draws |
|---|---|
| `/chart/{owner}/{repo}.svg` | Star history. `?days=90`, `?days=all`, `?theme=light\|dark` |
| `/badge/{owner}/{repo}.svg` | Stars gained in the last seven days. `?theme=light\|dark` |
| `/card/{daily,weekly,monthly}.svg` | A live top 10 |
| `/card/{period}/{language}.svg` | A live top 10 for one language |

## Example

```sh
curl https://trending.co/api/v1/trending/weekly.json
```
