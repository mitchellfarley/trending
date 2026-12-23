# The data

Everything this project knows is in plain CSV files on the [`data` branch](../../../tree/data). It is
dedicated to the public domain (CC0 1.0). Download it, mirror it, build on it.

## Files

| File | What it holds |
|---|---|
| `repos.csv` | One row per tracked repository: GitHub id, name, language, creation date, archived flag, latest star count, description, homepage (the website set on the repository, used only to match Show HN posts; older files may lack the column). |
| `snapshots/YYYY/YYYY-MM-DD.csv` | `id,stars,forks` for every tracked repository at the end of that day. One new file a day. |
| `backfill/NN.csv` | Daily star gains from before tracking began: `id,last_day,total,gains`. `gains` is a space-separated list, oldest first, ending on `last_day`; `total` is the star count at the end of `last_day`. |
| `reads.csv` | `day,first_read,last_read,complete`: when each snapshot was really read (UTC) and whether every repository was reached. |
| `skips.csv` | `id,day,reason`: repositories whose star history GitHub would not serve (deleted, blocked), so they are not asked for again. Delete a row to retry. |
| `hn.csv` | Hacker News stories that link to a tracked repository: `item,repo_id,created,points,comments,title`. Swept every hour for the last 7 days, so points and comments keep updating for a week after a story is posted. Stories under 10 points or older than 30 days are stored but not shown. |

Repositories are keyed by GitHub's numeric id, so renames and transfers do not break a history.

## Which repositories are tracked

1. Every public repository with **500 or more stars**.
2. Every public repository **under a year old with 100 or more stars**.
3. Every public repository **under 90 days old with 50 or more stars**, so new projects are caught while
   they are taking off.
4. Every repository named in [`collections/`](../collections) or [`tracked.txt`](../tracked.txt).

A repository that drops below a threshold stays tracked. A repository that is deleted or made private keeps its
history but stops updating.

## How it is collected

- **Snapshot (daily, just after 08:00 UTC).** One GraphQL request reads the star and fork totals of 300
  repositories, so the whole set costs a few hundred requests. The snapshot is labelled with the day that
  just ended. The Clock workflow starts it (see [hosting.md](hosting.md)); without its `chain` mode GitHub can
  start it many hours late. The commit time of each snapshot on the data branch shows when it was read.
- **What a day is.** A day here ends at 08:00 UTC, not at midnight. That is when GitHub's own star history
  closes a day (midnight Pacific standard time, measured in December 2026), and following it keeps snapshots
  and backfilled history on the same clock. The hour is `DAY_ENDS_UTC_HOUR` in `trending/store.py`.
- **Discovery (daily and weekly).** GitHub search finds repositories that newly meet the rules. The daily search
  for young repositories runs after the snapshot is published, so it never delays it; the weekly search for
  established ones takes about two hours and has its own job ("Weekly sweep").
- **Backfill (hourly until done).** `GET /repos/{owner}/{repo}/stargazers/history` returns daily star counts.
  One request covers about 30 weeks for one repository, so new repositories get roughly seven months of history
  when they are first tracked. The queue is: repositories in collections and `tracked.txt`, then repositories
  under six months old, then the rest in order of how much their star count moved in recent snapshots. A
  repository whose count has not moved waits until someone adds it to `tracked.txt`.
- **Refresh.** `python -m trending backfill --refresh` fetches the same history again for repositories that
  already have one and merges it in. This is how days that were read late, or not read at all during a pause,
  are corrected: GitHub's history has the true count for each day.

## Why snapshots

Until 2025 the public GitHub event feed carried every star, and tools could count them. It no longer does, and
since mid-2026 the list of who starred a repository is private. A daily snapshot of totals is the cheap,
durable way to keep a record that covers many repositories at once.

## Known limits

- Rankings only cover repositories whose history reaches the latest day.
- When a day has no snapshot, the total is carried across it so charts have no holes, but no gain is reported
  for a period that starts on such a day. Lists can be short or empty for a few days after a gap, until the
  refresh fills it in.
- GitHub's star history does not show stars it later removed. A refreshed history therefore spreads such a
  removal over earlier days instead of showing it on the day it happened.
- A repository that gains and loses the same number of stars in one day shows no change.
- Before the first snapshot of a repository, history is limited to what the backfill returned.
