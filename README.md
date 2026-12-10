# Ann Arbor Public Comments

Searchable public comments and public hearing testimony from Ann Arbor City Council minutes.

**[Open the website](https://awesomark.github.io/ann-arbor-public-comments/)**

## Scraper and processing code

The `scripts/` directory contains the Legistar scraper, SQLite importers, comment extractors, review tools and static-site generator. The current pipeline publishes spoken comments and hearing testimony recorded in minutes. Written submissions and working sessions are excluded.

### Run locally

Use Python 3.9 or later with SQLite FTS5 support. The current Legistar minutes pipeline uses the Python standard library and does not require paid APIs or AI credits.

```sh
git clone https://github.com/Awesomark/ann-arbor-public-comments.git
cd ann-arbor-public-comments
python3 scripts/run_legistar.py
```

The initial download can take a while. Downloads are cached under `data/raw/` and completed meetings are stored incrementally in `data/comments.sqlite`. Stop with Ctrl-C and rerun to resume. Use one runner at a time against a database.

```sh
# Rebuild using existing local downloads, with no network requests.
python3 scripts/run_legistar.py --cached

# Refresh the meeting inventory and source items through a chosen date.
python3 scripts/run_legistar.py --refresh --through YYYY-MM-DD

# Check the local database.
python3 scripts/database.py status
```

`--refresh` does not invalidate every legacy text or PDF cache. Upstream source revisions may require targeted cache refreshes. Network restrictions or Legistar outages may prevent downloads; failed and unfinished sections must be reviewed rather than interpreted as no comments.

### Files and entry points

| File | Purpose |
| --- | --- |
| `scripts/run_legistar.py` | Run the current minutes pipeline |
| `scripts/database.py` | Download the Council meeting inventory and Legistar event items into SQLite |
| `scripts/legacy.py` | Retrieve older minutes stored as legislative-file text |
| `scripts/extract_comments.py --public-only` | Extract named minutes summaries; omit written submissions |
| `scripts/extract_minutes.py` | Extract individual summaries from grouped and legacy sections |
| `scripts/review_minutes_batch.py` | Propose or apply narrow review rules and import human CSV decisions |
| `scripts/review_queue.py --public-only` | Export unresolved minutes sections |
| `scripts/legistar_table.py` | Build the current searchable table, coverage and layout editor |
| `scripts/import_hathitrust.py` | Import historical text files supplied separately |
| `schema.sql` | Database tables and full-text search indexes |

See [LEGISTAR_RUN.md](LEGISTAR_RUN.md) for commands and [MINUTES_REVIEW.md](MINUTES_REVIEW.md) for the review workflow. Supporting modules include publication corrections, source exclusions and layout settings. Some modules retain older written-comment parsing functions; the current runner explicitly uses public-only mode.

### Review and tests

```sh
python3 scripts/review_minutes_batch.py
python3 -m unittest discover -s tests -v
```

The first command is a preview and requires a previous extraction audit. Use `--apply` to apply clear decisions, then rebuild with `python3 scripts/legistar_table.py`. Review decisions and corrections are local data; they are not distributed in this code checkout.

### Generated website and publication

The runner creates `site/index.html`, `site/records.json.gz`, `site/editor.html` and `site/.nojekyll`. To preview locally:

```sh
python3 -m http.server 8000 --directory site
```

Open http://localhost:8000. Running or rebuilding locally **does not publish**. This repository serves GitHub Pages from its root: copy the generated website files to the repository root and commit them when intentionally publishing. Keep the scraper and documentation alongside those root website files.

## Data and limitations

The root `records.json.gz` is the published search snapshot. A fresh source checkout does not include the working SQLite database, raw downloads, historical source volumes, review decisions or manually entered supplements. Fetching Legistar afresh will not exactly reproduce the published historical and reviewed collection. Back up the local `data/` directory separately.

Minutes contain summaries or listed topics, not verbatim transcripts. Names and source wording can contain errors. Draft minutes can change. A completed run is not proof of complete coverage, and zero extracted comments is not proof nobody spoke. Historical scans use OCR and require additional review. The separate historical review queue is not handled by the Legistar batch-review script.

Optional PDF tools in `requirements.txt` are retained for related historical/PDF work; they are not needed by the current Legistar minutes runner. No automatic recurring scraping or publishing is configured.
