#!/usr/bin/env python3
"""Audit Dynamics 365 Sales exports for data problems.

Read-only. Standard library only. Finds possible duplicates, missing fields,
invalid emails, records owned by disabled users and open deals without
activity. Prints a JSON summary; --out writes every issue to a CSV file.
Give any mix of files. Needs pipeline_health.py beside it.
"""
import argparse
import csv
import json
import os
import re
import sys
import unicodedata
from datetime import datetime

sys.dont_write_bytecode = True
from pipeline_health import FV, day, fail, load, number, text  # noqa: E402

OWNER = {"owner": ["_ownerid_value" + FV, "owner", "ownerid"],
         "owner_id": ["_ownerid_value"], "state": ["statecode", "status"]}
PHONES = {"phone": ["telephone1", "main phone", "business phone"],
          "mobile": ["mobilephone", "mobile phone"]}
TABLES = {
    "accounts": dict(OWNER, **PHONES, **{
        "id": ["accountid", "(do not modify) account"], "name": ["name", "account name"],
        "website": ["websiteurl", "website"], "email": ["emailaddress1", "email"],
        "city": ["address1_city", "address 1: city", "city"]}),
    "contacts": dict(OWNER, **PHONES, **{
        "id": ["contactid", "(do not modify) contact"], "name": ["fullname", "full name"],
        "email": ["emailaddress1", "email"],
        "account": ["_parentcustomerid_value" + FV, "company name", "account name",
                    "parentcustomerid", "_parentcustomerid_value"]}),
    "leads": dict(OWNER, **PHONES, **{
        "id": ["leadid", "(do not modify) lead"], "name": ["fullname", "name"],
        "topic": ["subject", "topic"], "company": ["companyname", "company name"],
        "email": ["emailaddress1", "email"]}),
    "opportunities": dict(OWNER, **{
        "id": ["opportunityid", "(do not modify) opportunity"], "name": ["name", "topic"],
        "customer": ["_customerid_value" + FV, "potential customer", "customer", "account",
                     "_customerid_value"],
        "amount": ["estimatedvalue", "est. revenue"],
        "close": ["estimatedclosedate", "est. close date"]}),
    "users": {"id": ["systemuserid", "(do not modify) user"], "name": ["fullname", "full name"],
              "disabled": ["isdisabled", "status"]},
    "activities": {"regarding": ["_regardingobjectid_value"], "state": ["statecode", "activity status"],
                   "due": ["scheduledend", "due date"]},
}
REQUIRED = {"accounts": ["name", "owner", "phone|website"],
            "contacts": ["name", "account", "email|phone|mobile"],
            "leads": ["name", "company", "email|phone|mobile"],
            "opportunities": ["name", "customer", "owner", "amount", "close"]}
ACTIVE = ("", "0", "open", "active")
CLOSED = ("1", "2", "inactive", "qualified", "disqualified", "won", "lost")
SUFFIX = re.compile(r"\s+(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|plc|gmbh)$")
SHARED_SITES = {"facebook.com", "linkedin.com", "instagram.com", "sites.google.com"}
EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;.]+")


def words(value):
    raw = unicodedata.normalize("NFKC", text(value)).casefold().replace("&", " and ")
    return " ".join(re.sub(r"[^\w\s]", "", raw).split())


def company(value):
    return SUFFIX.sub("", words(value))


def phone(value):
    raw = re.split(r"(?i)\s*(?:ext\.?|x|#)\s*\d+$", text(value))[0]
    digits = re.sub(r"\D", "", raw)
    return digits[-10:] if len(digits) >= 7 else ""


def domain(value):
    host = re.sub(r"^[a-z]+://", "", text(value).lower()).split("/")[0].split(":")[0]
    host = host[4:] if host.startswith("www.") else host
    return host if "." in host and host not in SHARED_SITES else ""


def guid(value):
    return text(value).strip("{}").lower()


def read(kind, path):
    rows, present = load(path), {}
    if not rows:
        fail("%s file has no records" % kind)
    for row in rows:
        for key in row:
            if key:
                present.setdefault(key.strip().lower(), key)
    cols = {f: next((present[n.lower()] for n in names if n.lower() in present), None)
            for f, names in TABLES[kind].items()}
    out, seen, skipped = [], set(), {"inactive_or_closed": 0, "repeated_id": 0}
    for index, row in enumerate(rows, 1):
        item = {f: text(row.get(c)) if c else "" for f, c in cols.items()}
        item["row"] = index
        if kind in REQUIRED:
            state = item["state"].lower()
            if state in CLOSED:
                skipped["inactive_or_closed"] += 1
                continue
            if state not in ACTIVE:
                fail("%s record %d has unknown status %r" % (kind, index, item["state"]))
            key = guid(item["id"])
            if key and key in seen:
                skipped["repeated_id"] += 1
                continue
            seen.add(key)
        out.append(item)
    return out, cols, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for kind in TABLES:
        parser.add_argument("--" + kind, metavar="FILE")
    parser.add_argument("--as-of", required=True, help="audit date, YYYY-MM-DD")
    parser.add_argument("--require", action="append", default=[], metavar="TABLE=FIELD,FIELD",
                        help="replace the default required fields; use a|b for either")
    parser.add_argument("--date-order", choices=["mdy", "dmy"], help="needed for dates like 3/4/2026")
    parser.add_argument("--decimal", choices=["point", "comma"], default="point")
    parser.add_argument("--limit", type=int, default=25, help="examples shown per check")
    parser.add_argument("--out", metavar="CSV", help="write all issues here; will not overwrite")
    args = parser.parse_args()
    try:
        today = datetime.strptime(args.as_of, "%Y-%m-%d").date()
    except ValueError:
        fail("--as-of must be YYYY-MM-DD")
    required = dict(REQUIRED)
    for rule in args.require:
        kind, _, fields = rule.partition("=")
        fields = [f.strip() for f in fields.split(",") if f.strip()]
        bad = [p for f in fields for p in f.split("|") if p not in TABLES.get(kind, {})]
        if kind not in REQUIRED or not fields or bad:
            fail("bad --require %r. Fields: %s" % (rule, ", ".join(TABLES.get(kind, REQUIRED))))
        required[kind] = fields
    if args.out and os.path.exists(args.out):
        fail("%s already exists" % args.out)

    data, cols, skipped = {}, {}, {}
    for kind in TABLES:
        if getattr(args, kind):
            data[kind], cols[kind], skipped[kind] = read(kind, getattr(args, kind))
    audited = [k for k in REQUIRED if k in data]
    if not audited:
        fail("give at least one of: " + ", ".join("--" + k for k in REQUIRED))

    issues, notes, completeness = [], [], {}

    def issue(check, kind, item, detail, group=""):
        issues.append({"check": check, "table": kind, "group": group, "id": guid(item["id"]),
                       "row": item["row"], "name": item["name"] or item.get("topic", ""),
                       "owner": item["owner"], "detail": detail})

    # Possible duplicates: one group per matching set of records, with every reason.
    keys = {
        "accounts": {"same name": lambda r: company(r["name"]), "same website": lambda r: domain(r["website"]),
                     "same phone": lambda r: phone(r["phone"]), "same email": lambda r: r["email"].lower()},
        "contacts": {"same email": lambda r: r["email"].lower(),
                     "same name and account": lambda r: words(r["name"]) and company(r["account"])
                     and (words(r["name"]), company(r["account"])),
                     "same name and phone": lambda r: words(r["name"]) and (phone(r["mobile"]) or phone(r["phone"]))
                     and (words(r["name"]), phone(r["mobile"]) or phone(r["phone"]))},
        "leads": {"same email": lambda r: r["email"].lower(),
                  "same name and company": lambda r: words(r["name"]) and company(r["company"])
                  and (words(r["name"]), company(r["company"]))},
    }
    groups = []
    for kind in audited:
        found = {}
        for reason, make in keys.get(kind, {}).items():
            buckets = {}
            for pos, item in enumerate(data[kind]):
                key = make(item)
                if key:
                    buckets.setdefault(key, []).append(pos)
            for members in buckets.values():
                if len(members) > 1:
                    found.setdefault(tuple(members), []).append(reason)
        for members, reasons in found.items():
            groups.append((kind, members, reasons))
    groups.sort(key=lambda g: (-len(g[2]), g[0], len(g[1]), g[1]))
    duplicates = []
    for n, (kind, members, reasons) in enumerate(groups, 1):
        label, strength = "D%d" % n, "stronger" if len(reasons) > 1 else "weaker"
        records = [data[kind][m] for m in members]
        for item in records:
            issue("possible duplicate", kind, item, "%s match: %s" % (strength, ", ".join(reasons)), label)
        duplicates.append({"group": label, "table": kind, "match": strength, "reasons": reasons,
                           "size": len(records),
                           "records": [{"id": guid(r["id"]) or None, "row": r["row"], "name": r["name"],
                                        "owner": r["owner"]} for r in records[:10]]})
    if "leads" in data and "contacts" in data:
        known = {c["email"].lower(): c for c in data["contacts"] if c["email"]}
        for lead in data["leads"]:
            match = known.get(lead["email"].lower())
            if match:
                issue("open lead matches a contact", "leads", lead, "same email as contact %s"
                      % (match["name"] or "row %d" % match["row"]))

    disabled, users, names = {}, {}, {}
    if "users" in data:
        if not cols["users"]["disabled"] or not (cols["users"]["id"] or cols["users"]["name"]):
            fail("users file needs a status column and an ID or full name")
        for user in data["users"]:
            value = user["disabled"].lower()
            if value not in ("true", "false", "1", "0", "disabled", "enabled", "yes", "no"):
                fail("users record %d has unknown status %r" % (user["row"], user["disabled"]))
            off = value in ("true", "1", "disabled", "yes")
            if user["id"]:
                users[guid(user["id"])] = off
            names.setdefault(words(user["name"]), []).append(off)
        disabled = {n: v[0] for n, v in names.items() if n and len(set(v)) == 1}
    else:
        notes.append("No users file: disabled owners were not checked.")

    for kind in audited:
        rows, have = data[kind], cols[kind]
        completeness[kind] = {}
        for rule in required[kind]:
            fields = [f for f in rule.split("|") if have[f]]
            label = " or ".join(rule.split("|"))
            if not fields:
                completeness[kind][label] = "not checked: column missing"
                continue
            if len(fields) < len(rule.split("|")):
                notes.append("%s: '%s' was checked using only %s." % (kind, label, ", ".join(fields)))
            empty = [r for r in rows if not any(r[f] for f in fields)]
            for item in empty:
                issue("missing field", kind, item, "no " + label)
            completeness[kind][label] = {"filled": len(rows) - len(empty), "checked": len(rows),
                                         "percent": round(100 * (len(rows) - len(empty)) / len(rows), 1)
                                         if rows else None}
        if have.get("email"):
            for item in rows:
                if item["email"] and not EMAIL.fullmatch(item["email"]):
                    issue("invalid email", kind, item, item["email"])
        if kind == "opportunities":
            for item in rows:
                for field in ("amount", "close"):
                    try:
                        value = (number(item[field], args.decimal) if field == "amount"
                                 else day(item[field], args.date_order))
                        if field == "amount" and value is not None and value <= 0:
                            issue("amount not positive", kind, item, item[field])
                    except ValueError as exc:
                        issue("unreadable value", kind, item, "%s: %s" % (field, exc))
        if "users" in data:
            unknown = 0
            for item in rows:
                owner = guid(item["owner_id"])
                off = users.get(owner) if owner and users else disabled.get(words(item["owner"]))
                if off:
                    issue("disabled owner", kind, item, item["owner"] or owner)
                elif off is None and (owner or item["owner"]):
                    unknown += 1
            if unknown:
                notes.append("%s: %d records have an owner that is a team, not in the users file, "
                             "or shares a name with another user. Not judged." % (kind, unknown))

    if "opportunities" in data:
        if "activities" not in data:
            notes.append("No activities file: open deals without activity were not checked.")
        elif not cols["activities"]["regarding"] or not cols["activities"]["state"] \
                or not cols["opportunities"]["id"]:
            notes.append("Deal activity was not checked: it needs opportunity IDs, plus "
                         "_regardingobjectid_value and statecode on activities. Names are not safe to match.")
        else:
            by_deal = {}
            for act in data["activities"]:
                by_deal.setdefault(guid(act["regarding"]), []).append(act)
            for deal in data["opportunities"]:
                if not deal["id"]:
                    continue
                acts = by_deal.get(guid(deal["id"]), [])
                planned = [a for a in acts if a["state"].lower() in ("0", "3", "open", "scheduled")]
                if not acts:
                    issue("no activity on open deal", "opportunities", deal, "none in the activities file")
                elif not planned:
                    issue("no planned activity on open deal", "opportunities", deal, "past activity only")
                else:
                    try:
                        due = [day(a["due"], args.date_order) for a in planned]
                    except ValueError as exc:
                        fail("activities: %s" % exc)
                    if all(due) and max(due) < today:
                        issue("only overdue activity on open deal", "opportunities", deal,
                              "latest was due " + max(due).isoformat())

    counts, examples = {}, {}
    for item in issues:
        counts.setdefault(item["check"], {}).setdefault(item["table"], 0)
        counts[item["check"]][item["table"]] += 1
        if item["check"] != "possible duplicate":
            shown = examples.setdefault(item["check"], [])
            if len(shown) < args.limit:
                shown.append({k: item[k] for k in ("table", "id", "row", "name", "owner", "detail")})
    for kind in audited:
        if not cols[kind]["state"]:
            notes.append("%s: no status column, so every record was treated as active." % kind)
        if not cols[kind]["id"]:
            notes.append("%s: no record ID column, so results use row numbers." % kind)
    if len(duplicates) > args.limit:
        notes.append("Showing %d of %d duplicate groups." % (args.limit, len(duplicates)))
    notes.append("Duplicate groups can overlap and are leads to review, not proof. "
                 "Branches, parent companies and shared mailboxes match legitimately.")

    if args.out:
        fields = ["check", "table", "group", "id", "row", "name", "owner", "detail"]
        with open(args.out, "x", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fields)
            writer.writeheader()
            for item in issues:
                # A leading quote stops spreadsheets running cell text as a formula.
                writer.writerow({k: "'" + v if isinstance(v, str) and v[:1] in tuple("=+-@\t\r") else v
                                 for k, v in item.items()})
    print(json.dumps({
        "as_of": today.isoformat(),
        "records_checked": {k: len(data[k]) for k in audited}, "skipped": {k: skipped[k] for k in audited},
        "issue_counts": counts, "duplicate_groups": len(duplicates),
        "duplicates": duplicates[:args.limit], "completeness": completeness,
        "examples": examples, "notes": notes, "issues_file": args.out,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
