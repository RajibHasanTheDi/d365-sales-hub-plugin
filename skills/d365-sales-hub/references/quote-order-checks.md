# Quote and order checks

These checks are read-only. Closing, revising or creating a quote or order is a separate job that needs its own preview and approval.

## Before running

1. Ask whether the business creates quotes and orders in Dynamics 365 Sales. If orders start in Finance and Operations, follow the section below. For any other system, skip the missing-order checks or read that system too.
2. Ask what Est. Revenue and Actual Revenue should include: tax, freight, or only the first year of a longer deal. A difference may be intended.
3. Use matching scope. A file filtered by owner or date makes orders look missing. Include all states.

## Orders kept in Finance and Operations

Use this when orders are created or fulfilled in Dynamics 365 Finance or Supply Chain Management. First ask which case applies:

- **No sync to Sales:** skip the missing-order and order-amount checks, or compare with an order export from Finance and Operations. Never report these deals as having no order.
- **Dual-write or another sync:** orders can start in either system. Confirm that the order map is running and which company (legal entity) it covers.

With dual-write:

- **Missing link:** Microsoft's default order map lists no opportunity column. An order created in Finance and Operations can be in Sales without a link to its deal. Before reporting it missing, search by customer, `msdyn_salesordernumber` and `msdyn_quotationnumber`. The same customer alone is not proof of a match.
- **Status:** the Sales status can stay Active while the order is confirmed, picked or partly delivered. Read `msdyn_processingstatus` ("Processing Status") for progress. If it says Canceled but the Sales status does not, treat the order as canceled and correct the script's result by hand, saying so.
- **Amounts:** Finance and Operations may calculate prices, tax and charges. Totals in Sales can be blank or old until they sync, so check there before calling a difference a mismatch.
- **Fixes:** correct the order in the system that owns it. Do not create a second order in Sales to clear a warning; it may sync and duplicate the real one.

Report three groups: found in Sales, found only in Finance and Operations, and not found in either. If Finance and Operations was not checked, say "not found in Dynamics 365 Sales; Finance and Operations not checked".

This skill does not change Finance and Operations records. Hand those fixes to the team that owns them.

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
- https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/fin-ops/data-entities/dual-write-prospect-to-cash
- https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/data-entities/dual-write/sales-status-map
- https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/data-entities/dual-write/mapping-reference
