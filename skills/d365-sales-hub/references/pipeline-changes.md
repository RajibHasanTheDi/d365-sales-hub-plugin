# Pipeline changes over time

Compare two saved snapshots. Dynamics 365 rows show current values only, so never rebuild an earlier pipeline from "Modified on".

## Get two comparable snapshots

- Use the same view, filters, owner scope and columns both times.
- Required: opportunity ID, topic, est. revenue, est. close date. Also include status, currency, owner, customer, probability and forecast category.
- Include deals won or lost since the first snapshot in the newer file. An open-only file cannot show whether a missing deal was won or lost.
- Excel exports normally hold the record ID in a hidden first column. Keep it when converting to CSV. If the ID is absent, ask for a new export; do not match on deal name.
- With live access, read open deals plus those with `actualclosedate` on or after the first snapshot date, all pages.

If the user has only one snapshot, save it as the baseline, say no comparison is possible yet, and give the date to repeat it. Name files `pipeline-YYYY-MM-DD.csv`. Ask where to keep them, because the next run needs the file. These files hold customer data; do not put them in a public place. Offer a weekly schedule only if the user wants one.

## Run

`python3 scripts/pipeline_changes.py OLD NEW --old-date YYYY-MM-DD --new-date YYYY-MM-DD --period-end YYYY-MM-DD`

`--period-end` is optional and marks deals that slipped out of that month or quarter. Use `--help` for date, decimal and currency options. Do not adjust the bridge by hand.

## Report

1. Headline: opening, closing and net change per currency, with the biggest cause.
2. Bridge: opening, new, reopened, increased, decreased, won, lost, missing, closing. Show currency changes only if there are any.
3. Deals that slipped, largest first, with old and new close dates and whether they left the period.
4. Largest amount changes, then owner, probability and forecast category changes that matter.
5. Missing deals. Look each up if live access exists; otherwise call them unexplained, never lost.
6. Data gaps from `notes` and `unreadable_values`.

State what changed, not why, unless a note or activity gives the reason. A deal can slip and change amount, so do not add those lists together.
