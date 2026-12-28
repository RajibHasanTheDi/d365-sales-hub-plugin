# Quote and order checks

These checks are read-only. Closing, revising or creating a quote or order is a separate job that needs its own preview and approval.

## Before running

1. Ask whether the business creates quotes and orders in Dynamics 365 Sales. If orders start in an ERP or another system, skip the missing-order checks or read that system too.
2. Ask what Est. Revenue and Actual Revenue should include: tax, freight, or only the first year of a longer deal. A difference may be intended.
3. Use matching scope. A file filtered by owner or date makes orders look missing. Include all states.

## Get the data

| File | Columns, besides name, status, owner and currency |
|---|---|
| opportunities | `opportunityid`, `estimatedvalue`, `actualvalue`, `actualclosedate` |
| quotes | `quoteid`, `quotenumber`, `revisionnumber`, `_opportunityid_value`, `totalamount`, `totaltax`, `freightamount`, `effectiveto`, `expireson` |
| orders | `salesorderid`, `ordernumber`, `_quoteid_value`, `_opportunityid_value`, `totalamount`, `totaltax`, `freightamount` |

Live data links records by ID. Exports usually show only the name of the linked deal or quote. `--match-names` links by name when that name is unique in the file; say so in the report and confirm each result. With a quotes file alone, only the expiry checks run.

Order status codes: 0 Active, 1 Submitted, 2 Canceled, 3 Fulfilled, 4 Invoiced.

## Run

`python3 scripts/order_checks.py --opportunities F --quotes F --orders F --as-of YYYY-MM-DD --out issues.csv`

Leave out files you do not have. Defaults are 14 days for "expiring soon", 7 days' grace for a missing order and a 1% amount tolerance. These are starting points, not Microsoft rules. Use `--help` to change them.

A quote or order matches a deal if its total agrees with or without tax and freight. Orders are compared with their quote on full totals. Canceled orders are ignored, and several orders on one quote are added together.

## Report

1. Headline: records checked and the issues with money at stake. Keep currencies separate.
2. Won deals and won quotes without an order, largest first.
3. Amount differences, with both numbers and the gap.
4. Expired quotes, then those expiring soon.
5. Clean-up: open quotes on closed deals, several active quotes, orders on deals not won.
6. What was not checked, from `links_checked`, `unreadable_values` and `notes`.

One deal can appear under several checks, so do not add the lists together. Call a difference a mismatch, not lost revenue. Deliver the issues CSV and do not put it in a public place.

## If the user wants fixes

- **Expired quote:** ask whether to revise it with new dates or close it. An active quote is read-only, and revising closes the original and creates a new draft.
- **Missing order:** check the ERP and unlinked orders first. Create Order in the app closes the quote as won and can close the deal, so preview those effects.
- **Amount mismatch:** find out which figure is right before changing either. A won deal must be reopened to edit it.
- **Draft quote on a closed deal:** a draft must be activated before it can be closed. Leave deletion to the user.

## References

- https://learn.microsoft.com/en-us/dynamics365/sales/close-quote
- https://learn.microsoft.com/en-us/dynamics365/sales/create-edit-order-sales
- https://learn.microsoft.com/en-us/dynamics365/sales/sales-transactions
