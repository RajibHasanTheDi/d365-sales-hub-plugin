# Sales tables, codes and actions

Standard values checked against Microsoft Learn in December 2026. Organizations can add columns and status reasons, so confirm against live metadata before writing.

## Tables

| Table (Web API set) | Useful columns |
|---|---|
| lead (`leads`) | `subject`, `companyname`, `emailaddress1`, `leadsourcecode`, `leadqualitycode`, `estimatedamount`, `estimatedclosedate`, `budgetstatus`, `budgetamount`, `decisionmaker`, `purchasetimeframe`, `need`, `parentaccountid`, `parentcontactid` |
| opportunity (`opportunities`) | `name`, `customerid`, `parentaccountid`, `parentcontactid`, `estimatedvalue`, `estimatedvalue_base`, `estimatedclosedate`, `closeprobability`, `msdyn_forecastcategory`, `isrevenuesystemcalculated`, `transactioncurrencyid`, `originatingleadid`, `actualvalue`, `actualclosedate`, `ownerid`, `modifiedon` |
| activity (`activitypointers`) | `subject`, `activitytypecode`, `regardingobjectid`, `scheduledend`, `actualend`, `statecode` |
| quote (`quotes`) | `opportunityid`, `totalamount`, `effectivefrom`, `effectiveto`, `statecode`, `statuscode` |
| order (`salesorders`) | `opportunityid`, `quoteid`, `statecode`, `statuscode` |

In Web API reads, a lookup appears as `_<column>_value`, for example `_ownerid_value`.

## Status codes

| Table | State | Status reasons |
|---|---|---|
| lead | 0 Open | 1 New, 2 Contacted |
| lead | 1 Qualified | 3 Qualified |
| lead | 2 Disqualified | 4 Lost, 5 Cannot Contact, 6 No Longer Interested, 7 Canceled |
| opportunity | 0 Open | 1 In Progress, 2 On Hold |
| opportunity | 1 Won | 3 Won |
| opportunity | 2 Lost | 4 Canceled, 5 Out-Sold |
| quote | 0 Draft | 1 In Progress |
| quote | 1 Active | 2 In Progress, 3 Open |
| quote | 2 Won | 4 Won |
| quote | 3 Closed | 5 Lost, 6 Canceled, 7 Revised |
| activity | 0 Open, 1 Completed, 2 Canceled, 3 Scheduled | Varies by activity type |

Forecast category (`msdyn_forecastcategory`): 100000001 Pipeline, 100000002 Best case, 100000003 Committed, 100000004 Omitted, 100000005 Won, 100000006 Lost.

Lead rating (`leadqualitycode`): 1 Hot, 2 Warm, 3 Cold.

## Traps

- `estimatedvalue` is in the deal's own currency. Use `estimatedvalue_base` for a cross-currency total and label it as base currency.
- Do not write `estimatedvalue` when `isrevenuesystemcalculated` is true.
- `salesstage` and `stepname` may not match the stage bar on screen. The bar comes from the process instance: `opportunitysalesprocesses` or `leadtoopportunitysalesprocesses`, column `activestageid`. A custom process has its own table.
- Won and lost opportunities are read-only until reopened.
- For next activity, use states 0 and 3. Appointments are normally Scheduled, not Open.

## Read examples

Open opportunities, with readable labels:

```http
GET {org}/api/data/v9.2/opportunities?$select=name,estimatedvalue,estimatedvalue_base,estimatedclosedate,closeprobability,msdyn_forecastcategory,_customerid_value,_ownerid_value,_transactioncurrencyid_value,modifiedon&$filter=statecode eq 0&$orderby=estimatedclosedate asc
Prefer: odata.include-annotations="OData.Community.Display.V1.FormattedValue"
```

Follow `@odata.nextLink` until it is absent. Add `_ownerid_value eq {userId}` for one owner; get the user ID from `WhoAmI`.

Upcoming activities for one opportunity:

```http
GET {org}/api/data/v9.2/activitypointers?$select=subject,activitytypecode,scheduledend,statecode&$filter=_regardingobjectid_value eq {opportunityId} and (statecode eq 0 or statecode eq 3)&$orderby=scheduledend asc
```

## Write examples

Follow the preview and approval rules in `SKILL.md` first.

Create or update with duplicate detection on. Updates through the Web API skip it by default:

```http
MSCRM.SuppressDuplicateDetection: false
```

Error `0x80040333` means a duplicate exists. Show the match; do not switch the header to true to get past it. Standard rules cover accounts, contacts and leads only. On updates also send `If-Match: *` so a wrong ID cannot create a new record.

Qualify a lead:

```http
POST {org}/api/data/v9.2/leads({leadId})/Microsoft.Dynamics.CRM.QualifyLead

{"CreateAccount": false, "CreateContact": false, "CreateOpportunity": true, "Status": 3,
 "OpportunityCustomerId": {"@odata.type": "Microsoft.Dynamics.CRM.account", "accountid": "{accountId}"}}
```

Close as won. For lost, post to `LoseOpportunity` with status 4 or 5:

```http
POST {org}/api/data/v9.2/WinOpportunity

{"Status": 3,
 "OpportunityClose": {"subject": "Won: {deal name}", "actualrevenue": 240000, "actualend": "2026-12-28T17:00:00Z",
  "description": "{reason}", "opportunityid@odata.bind": "/opportunities({opportunityId})"}}
```

Quote lifecycle actions include `GenerateQuoteFromOpportunity`, `ReviseQuote`, `WinQuote`, `CloseQuote` and `ConvertQuoteToSalesOrder`. Read the parameters from the environment's `$metadata` before calling one. If orders or prices are integrated with an ERP, confirm which system owns them first.

## Microsoft references

- https://learn.microsoft.com/en-us/dynamics365/developer/reference/entities/opportunity
- https://learn.microsoft.com/en-us/dynamics365/developer/reference/entities/lead
- https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/manage-duplicate-detection-create-update
- https://learn.microsoft.com/en-us/dynamics365/sales/define-lead-qualification-experience
