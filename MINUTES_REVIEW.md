# Batch review of flagged minutes

Run from this project folder. Standard-library Python only; no network, AI service, or paid API is used. This reviews the existing Legistar minutes audit, not the separate historical OCR review queue.

Preview decisions without changing comments or coverage:

```sh
python3 scripts/review_minutes_batch.py
```

Reports appear in `outputs/minutes-review/`:

- `all-passages.csv`: every flagged passage, source link, action, reason and proposed comment.
- `needs-review.csv`: passages that still require human review.
- `proposals.json`: full source text and proposed dispositions.
- `summary.json`: counts and whether the run was a preview or applied.

Apply clear decisions and rebuild the local webpage:

```sh
python3 scripts/review_minutes_batch.py --apply
python3 scripts/legistar_table.py
python3 scripts/review_queue.py --public-only
```

Each applied run backs up the SQLite database in the report folder. Source audit passages are retained unchanged. Decisions are saved in `data/minutes-review-decisions.json` and matched against exact source hashes when generating coverage and the review queue. Reruns do not duplicate comments. Changed source passages become pending again.

## Human review

Copy `needs-review.csv` to a different filename before editing; generated reports are overwritten on the next run. Inspect each passage and its source. Fill:

- `human_decision`: `no_comment`, `add_comment`, or `needs_review`.
- `human_notes`: the reason for your decision (required).
- For `add_comment`, fill `proposed_names` and `proposed_summaries` with one speaker and their source text. Both must occur in the original passage. Do not guess a name. A source description such as “The Rabhi from Temple Beth Israel” can be preserved as recorded.

Blank decisions remain unresolved. Multi-speaker passages should remain `needs_review` for a separate source-backed split; this importer accepts one manually specified comment per passage.

Preview your saved decisions first, then apply:

```sh
python3 scripts/review_minutes_batch.py --decisions-csv /absolute/path/to/reviewed.csv
python3 scripts/review_minutes_batch.py --decisions-csv /absolute/path/to/reviewed.csv --apply
python3 scripts/legistar_table.py
python3 scripts/review_queue.py --public-only
```

Previously applied human decisions persist on reruns. A reviewed CSV whose passages no longer match the current audit is rejected without committing comment changes.

These commands rebuild local files. They do not upload or publish to GitHub, and they do not modify the Google Sheet. After running, ask to publish the corrected webpage.

Automatic dispositions are rule-based processing, not claims of manual verification. Absence notices and empty hearings are cleared only when the complete passage matches a narrow rule. Unrecognized text remains pending. Public-comment versus hearing classification is inherited from the original source section.

## Review Google Sheet export

The second pass also accepts the review sheet's friendlier labels in `human_decision`: `Not a Comment`, `Not a public comment`, `Public Comment`, and `Public Hearing Comment` (case-insensitive). Keep the `source_key` and `passage` columns unchanged. Optional `human_notes` are preserved as the decision reason. Download the sheet as CSV, then preview:

```sh
python3 scripts/review_minutes_batch.py --sheet-csv /absolute/path/to/review-export.csv
```

Add `--apply` to apply the reviewed batch, then rebuild the queue and table as above. Existing human decisions are preserved; marked rows are matched by source key and whitespace-normalized passage. Conflicting labels, such as a comment marked on a passage explicitly saying the person could not speak, remain pending in `sheet-conflicts.json`. A generic Public Comment label does not override a hearing's source classification.

The second pass recognizes additional speaking verbs, splits explicit name lists using their source group statement, and distinguishes empty hearings with decimal ordinance titles from testimony. Listed topics already represented by a summary in the same source section are not counted again. Additional paragraphs for a previously recorded speaker stay pending rather than adding an unverified second appearance.
