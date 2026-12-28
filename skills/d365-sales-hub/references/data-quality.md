# Data quality audit

This audit is read-only. Fixing records is a separate job that needs its own preview and approval.

## Get the data

Use what the user has; every file is optional, but at least one of the first four is needed.

| File | Columns to include, besides the record ID and status |
|---|---|
| accounts | name, website, main phone, email, owner |
| contacts | full name, company, email, business and mobile phone, owner |
| leads | name, topic, company, email, phone, owner |
| opportunities | topic, customer, owner, est. revenue, est. close date |
| users | full name and status, for all users including disabled ones |
| activities | `_regardingobjectid_value`, `statecode`, `scheduledend` |

- User table: `systemusers`, columns `systemuserid`, `fullname`, `isdisabled`.
- The activity check needs record IDs, so it normally needs live access. Read `activitypointers` for all states and all dates, every page. A partial file makes active deals look neglected.
- Keep the hidden first column of Excel exports; it holds the record ID.
- Ask which fields the business treats as required. If the user has no list, use the defaults and say they are defaults.

## Run

`python3 scripts/data_quality.py --accounts F --contacts F --leads F --opportunities F --users F --activities F --as-of YYYY-MM-DD --out issues.csv`

Leave out files you do not have. Change required fields with, for example, `--require "accounts=name,owner,city"`. Use `--help` for date and number options.

## Report

1. Headline: records checked and the two or three problems that matter most.
2. Table: check, table, count, suggested owner of the fix.
3. Duplicate groups, stronger matches first. "Stronger" means two or more reasons, not certainty.
4. Field completeness as filled out of checked. Do not invent an overall quality score.
5. What was not checked, from `notes` and any "not checked" field.
6. A fix order: disabled owners on open deals, then stronger duplicates, then missing fields.

Deliver the issues CSV. It holds customer data, so do not put it in a public place.

## If the user wants fixes

- **Duplicates:** never merge from the audit alone. Show both records, their related records and the proposed primary, and let the user decide. Merging works for two records of the same table: accounts, contacts or leads. It moves related records to the primary and deactivates the other. Treat it as something that cannot be cleanly undone. Prefer the Merge command in the app.
- **Disabled owners:** ask who takes over. Reassigning an account can also reassign related records, depending on relationship settings, so test one first.
- **Missing fields:** never guess a value. Take it from the user or a named source.
- **Prevention:** suggest required fields or duplicate detection rules, and test them in a sandbox.

## References

- https://learn.microsoft.com/en-us/power-platform/admin/detect-duplicate-records
- https://learn.microsoft.com/en-us/power-platform/admin/merge-data
