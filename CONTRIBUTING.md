# Contributing

Thank you for helping. Most changes here are one small text edit, and you can make them in the GitHub web
editor without installing anything.

## Track a repository

Repositories with 500+ stars, 100+ stars and under a year old, or 50+ stars and under 90 days old, are found automatically. For anything else:

1. Open [`tracked.txt`](tracked.txt) and add a line with `owner/name`, keeping the list sorted.
2. Open a pull request.

The repository gets about seven months of history the next time the backfill runs. (Updates are paused since
December 16, 2026, so this happens when collection resumes.)

## Fix or extend a collection

Each collection is one file in [`collections/`](collections):

```toml
name = "Vector Database"
description = "Databases built for storing and searching embeddings."
repos = [
  "milvus-io/milvus",
  "qdrant/qdrant",
  "weaviate/weaviate",
]
```

Add, remove or correct entries and open a pull request. Say in a sentence why a project belongs.

## Add a collection

1. Create `collections/your-topic.toml`. The file name is lowercase words joined by hyphens and becomes the
   address: `trending.co/collections/your-topic/`.
2. Give it a `name` (3 to 60 characters), a one-sentence `description` (10 to 200 characters) and at least three
   `repos`.
3. Open a pull request.

Good collections answer a question someone would search for ("which open source vector databases are growing?")
and list real alternatives to each other. Lists of one company's repositories or of your own projects only are
not a good fit.

## Change the code

Python 3.11+, standard library only. Please keep it that way: no dependencies is a feature.

```sh
python -m trending validate              # check collections/ and tracked.txt
python -m unittest discover -s tests     # Python tests
node --test tests/chart.test.mjs         # chart tests
```

- `trending/` is the collector and the build. Start with `rank.py` (the formula) and `build.py` (the output).
- `proxy/functions/chart.mjs` draws the README chart.
- `site/style.css` is the whole stylesheet.

To see your change, get the data and build:

```sh
git fetch origin data && git worktree add data origin/data
python -m trending build --out dist && python -m http.server -d dist
```

For anything larger than a small fix, open an issue first so we can agree on the approach before you spend time.

## Change the ranking

Ranking changes affect everyone who uses the data, so they need a short written case: what the current formula
gets wrong, with examples, and what the change does to the current lists. [docs/ranking.md](docs/ranking.md) is
the specification; update it in the same pull request.

## Ground rules

- Be kind. See the [Code of Conduct](CODE_OF_CONDUCT.md).
- Do not add your own project to many collections at once, and do not ask for stars in issues.
- Pull requests are checked automatically. A red check usually means a typo in a collection file; the log says
  which line.

## Keep the README current

The README is the front door. If a pull request adds or changes something people use, such as an API address, an
image option or a command, it updates `README.md` and the page in `docs/` in the same pull request.
`tests/test_docs.py` fails when the build writes an API address that `docs/api.md` does not mention, or when the
README links to a file that does not exist.
