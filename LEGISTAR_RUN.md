# Run the Legistar minutes pipeline

From the repository folder, using Python 3.9 or later:

```sh
python3 scripts/run_legistar.py
```

This downloads Council meeting metadata and minutes from Legistar, extracts spoken public comments and public hearing comments, creates a review queue, and builds the searchable site. It uses no paid AI service. Written submissions and working sessions are excluded.

To rebuild cached local records without downloading:

```sh
python3 scripts/run_legistar.py --cached
```

Other options:

- `--through YYYY-MM-DD`: latest meeting date to fetch (default: today in America/Detroit).
- `--workers 1`: reduce parallel downloads (allowed: 1–8; default: 4).
- `--refresh`: retrieve current meeting inventory and event items again. Do not combine with `--cached`. This does not invalidate all older text/PDF caches.

On macOS or a Unix shell, `bash run_legistar.command` is an alternative launcher that uses a project-local `.venv` if available and otherwise uses `python3`. No third-party Python package is required for the current runner.

Downloads and database writes are incremental. Stop with Ctrl-C, wait for the prompt, then rerun to resume. Do not run two copies against the same database. Source availability and extraction remain incomplete even after a successful run.

## Outputs

- `data/comments.sqlite`: working database, source metadata and comments.
- `data/raw/`: downloaded source cache.
- `data/legistar-comments.html`: offline searchable table.
- `data/legistar-rows.jsonl`: exported individual rows.
- `data/legistar-coverage.json`: meeting coverage and unresolved counts.
- `data/legistar-review-queue.jsonl`: unresolved minutes sections.
- `data/legistar-run.log` and `data/legistar-run-status.json`: progress and failures.
- `site/`: generated website files; publication is a separate step.

See [MINUTES_REVIEW.md](MINUTES_REVIEW.md) for applying review decisions. The SQLite database, caches, audit files, review decisions and historical volumes are kept locally and are not included in a fresh code checkout. An existing historical collection must be backed up separately.

## Historical text imports

Given separately obtained historical text files:

```sh
python3 scripts/import_hathitrust.py /path/to/volume.txt
python3 scripts/legistar_table.py
```

The importer replaces rows per volume. Repeated imports do not create duplicates, but unusual OCR and date conflicts require review. It does not download the historical volumes for you.
