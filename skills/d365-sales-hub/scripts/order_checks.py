#!/usr/bin/env python3
"""Check Dynamics 365 quotes and orders against their opportunities.

Read-only. Standard library only. Finds expired quotes, quotes left open on
closed deals, won deals and quotes without an order, and amounts that do not
match. Prints JSON; --out writes every issue to a CSV file.
Needs pipeline_health.py beside it.
"""
import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal

sys.dont_write_bytecode = True
from pipeline_health import FV, day, fail, load, number, text  # noqa: E402

SHARED = {"owner": ["_ownerid_value" + FV, "owner", "_ownerid_value"],
          "currency": ["_transactioncurrencyid_value" + FV, "currency", "_transactioncurrencyid_value"],
          "state": ["statecode", "status"]}
CHILD = {"opp_id": ["_opportunityid_value"], "opp_name": ["_opportunityid_value" + FV, "opportunity"],
         "amount": ["totalamount", "total amount"], "tax": ["totaltax", "total tax"],
         "freight": ["freightamount", "freight amount"]}
TABLES = {
    "opportunities": dict(SHARED, **{
        "id": ["opportunityid", "(do not modify) opportunity"], "name": ["name", "topic"],
        "estimated": ["estimatedvalue", "est. revenue"], "actual": ["actualvalue", "actual revenue"],
        "closed": ["actualclosedate", "actual close date"]}),
    "quotes": dict(SHARED, **CHILD, **{
        "id": ["quoteid", "(do not modify) quote"], "name": ["name"],
        "number": ["quotenumber", "quote id"], "revision": ["revisionnumber", "revision id"],
        "expires": ["effectiveto", "effective to"], "due": ["expireson", "due by"]}),
    "orders": dict(SHARED, **CHILD, **{
        "id": ["salesorderid", "(do not modify) order"], "name": ["name"],
        "number": ["ordernumber", "order id"], "quote_id": ["_quoteid_value"],
        "quote_name": ["_quoteid_value" + FV, "quote"]}),
}
STATES = {
    "opportunities": ["open", "won", "lost"],
    "quotes": ["draft", "active", "won", "closed"],
    "orders": ["active", "submitted", "canceled", "fulfilled", "invoiced"],
}
MONEY = {"opportunities": ("estimated", "actual"), "quotes": ("amount", "tax", "freight"),
         "orders": ("amount", "tax", "freight")}
DATES = {"opportunities": ("closed",), "quotes": ("expires", "due"), "orders": ()}


def guid(value):
    return text(value).strip("{}").lower()


def plain(value):
    return " ".join(text(value).casefold().split())


def read(kind, path, args, unreadable):
    rows, present = load(path), {}
    if not rows:
        fail("%s file has no records; leave it out instead" % kind)
    for row in rows:
        for key in row:
            if key:
                present.setdefault(key.strip().lower(), key)
    cols = {f: next((present[n.lower()] for n in names if n.lower() in present), None)
            for f, names in TABLES[kind].items()}
    if not cols["state"] or not cols["name"]:
        fail("%s file needs a name and a status column. Found: %s" % (kind, ", ".join(map(str, rows[0]))))
    out, seen = [], set()
    for index, row in enumerate(rows, 1):
        item = {f: text(row.get(c)) if c else "" for f, c in cols.items()}
        item.update(row=index, table=kind)
        for field in ("id", "opp_id", "quote_id"):
            if field in item:
                item[field] = guid(item[field])
        if item["id"] and item["id"] in seen:
            continue
        seen.add(item["id"])
        state = item["state"].lower().replace("cancelled", "canceled")
        names = STATES[kind]
        if state.isdigit() and int(state) < len(names):
            state = names[int(state)]
        if state not in names:
            fail("%s record %d has unknown status %r; expected %s"
                 % (kind, index, item["state"], ", ".join(names)))
        item["state"] = state
        for field in MONEY[kind] + DATES[kind]:
            try:
                item[field] = (number(item[field], args.decimal) if field in MONEY[kind]
                               else day(item[field], args.date_order))
            except ValueError as exc:
                unreadable.append({"table": kind, "row": index, "field": field, "problem": str(exc)})
                item[field] = None
        out.append(item)
    return out, cols


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for kind in TABLES:
        parser.add_argument("--" + kind, metavar="FILE")
    parser.add_argument("--as-of", required=True, help="check date, YYYY-MM-DD")
    parser.add_argument("--expiring-days", type=int, default=14)
    parser.add_argument("--grace-days", type=int, default=7,
                        help="days allowed after winning before a missing order is reported")
    parser.add_argument("--tolerance-percent", default="1", help="amount difference to ignore")
    parser.add_argument("--match-names", action="store_true",
                        help="link by name when IDs are absent; only unique names are used")
    parser.add_argument("--date-order", choices=["mdy", "dmy"], help="needed for dates like 3/4/2026")
    parser.add_argument("--decimal", choices=["point", "comma"], default="point")
    parser.add_argument("--limit", type=int, default=25, help="examples shown per check")
    parser.add_argument("--out", metavar="CSV", help="write all issues here; will not overwrite")
    args = parser.parse_args()
    try:
        today = datetime.strptime(args.as_of, "%Y-%m-%d").date()
        tolerance = Decimal(args.tolerance_percent) / 100
    except (ValueError, ArithmeticError):
        fail("--as-of must be YYYY-MM-DD and --tolerance-percent a number")
    if args.out and os.path.exists(args.out):
        fail("%s already exists" % args.out)
    if not (args.quotes or args.orders):
        fail("give --quotes, --orders or both")

    data, cols, unreadable, issues, notes = {}, {}, [], [], []
    for kind in TABLES:
        if getattr(args, kind):
            data[kind], cols[kind] = read(kind, getattr(args, kind), args, unreadable)
        else:
            data[kind] = []
            notes.append("No %s file: checks that need it were skipped." % kind)
    opps, quotes, orders = data["opportunities"], data["quotes"], data["orders"]

    def issue(check, item, detail, amount=None):
        issues.append({"check": check, "table": item["table"], "id": item["id"], "row": item["row"],
                       "number": item.get("number", ""), "name": item["name"], "owner": item["owner"],
                       "currency": item["currency"], "amount": amount, "detail": detail})

    def link(children, parents, id_field, name_field, target, label):
        """Attach each child to its parent. Return True when every child could be judged."""
        if not children or not parents:
            return False
        by_id = {p["id"]: p for p in parents if p["id"]}
        by_name = {}
        for parent in parents:
            by_name.setdefault(plain(parent["name"]), []).append(parent)
        ids = bool(cols[children[0]["table"]][id_field]) and bool(by_id)
        named = bool(cols[children[0]["table"]][name_field])
        if not ids and not (args.match_names and named):
            notes.append("%s were not linked: IDs are missing. Use live data, or --match-names." % label)
            return False
        lost = 0
        for child in children:
            key = child[id_field] if ids else plain(child[name_field])
            if not key:
                continue
            found = by_id.get(key) if ids else by_name.get(key, [])
            if not ids:
                found = found[0] if len(found) == 1 else None
            if found:
                child[target] = found
            else:
                lost += 1
        if not ids:
            notes.append("%s were linked by name. Confirm each result before acting." % label)
            shared = [p for group in by_name.values() if len(group) > 1 for p in group]
            for parent in shared:
                parent.setdefault("unsure", set()).add(children[0]["table"])
            if shared:
                notes.append("%s: %d records share a name, so they were not judged for missing or "
                             "mismatched links." % (label, len(shared)))
        if lost:
            notes.append("%s: %d links point to a record that is not in the file%s. Missing-order "
                         "results may be wrong." % (label, lost, "" if ids else " or shares its name"))
        return True

    quote_opp = link(quotes, opps, "opp_id", "opp_name", "opp", "Quotes to opportunities")
    order_opp = link(orders, opps, "opp_id", "opp_name", "opp", "Orders to opportunities")
    order_quote = link(orders, quotes, "quote_id", "quote_name", "quote", "Orders to quotes")
    for order in orders:
        if "opp" not in order and "opp" in order.get("quote", {}):
            order["opp"] = order["quote"]["opp"]

    def children_of(children, target):
        out = {}
        for child in children:
            if target in child:
                out.setdefault(id(child[target]), []).append(child)
        return out

    quotes_by_opp = children_of(quotes, "opp")
    orders_by_opp = children_of(orders, "opp")
    orders_by_quote = children_of(orders, "quote")

    def net(item):
        return item["amount"] - (item["tax"] or 0) - (item["freight"] or 0)

    def compare(check, item, group, target, group_label, target_label, both_total):
        """Compare summed totals with a target. Accept a match before tax and freight too."""
        if target is None or any(g["amount"] is None for g in group):
            return
        currencies = {g["currency"] for g in group} | {item["currency"]}
        if len(currencies - {""}) > 1:
            issue("currency differs", item, "%s and %s use %s"
                  % (group_label, target_label, ", ".join(sorted(currencies - {""}))))
            return
        gross = sum(g["amount"] for g in group)
        options = [gross] if both_total else [gross, sum(net(g) for g in group)]
        if all(abs(value - target) > max(abs(target) * tolerance, Decimal("0.01")) for value in options):
            issue(check, item, "%s %.2f, %s %.2f, difference %.2f"
                  % (group_label, gross, target_label, target, gross - target), gross - target)

    soon = today + timedelta(days=args.expiring_days)
    no_expiry = 0
    for quote in quotes:
        opp = quote.get("opp")
        if quote["state"] == "active":
            end = quote["expires"] or quote["due"]
            if end is None:
                no_expiry += 1
            elif end < today:
                issue("expired quote still active", quote, "ended " + end.isoformat(), quote["amount"])
            elif end <= soon:
                issue("quote expiring soon", quote, "ends " + end.isoformat(), quote["amount"])
        if opp and opp["state"] != "open" and quote["state"] in ("draft", "active"):
            issue("open quote on closed deal", quote, "quote is %s, deal is %s"
                  % (quote["state"], opp["state"]), quote["amount"])
        if opp and opp["state"] != "won" and quote["state"] == "won":
            issue("won quote on deal not won", quote, "deal is " + opp["state"], quote["amount"])
        if quote["state"] == "won" and order_quote and "orders" not in quote.get("unsure", ()):
            linked = orders_by_quote.get(id(quote), [])
            live = [o for o in linked if o["state"] != "canceled"]
            if not live:
                issue("won quote without order", quote,
                      "only canceled orders" if linked else "no linked order", quote["amount"])
            else:
                compare("orders differ from quote", quote, live, quote["amount"],
                        "orders total", "quote total", True)
    if no_expiry:
        notes.append("%d active quotes have no readable end date." % no_expiry)

    for opp in opps:
        mine = quotes_by_opp.get(id(opp), [])
        active = [q for q in mine if q["state"] == "active"]
        if opp["state"] == "open":
            if len(active) > 1:
                issue("several active quotes", opp, "%d active: %s" % (
                    len(active), ", ".join(q["number"] or q["name"] for q in active)))
            elif active:
                compare("quote differs from est. revenue", opp, active, opp["estimated"],
                        "quote total", "est. revenue", False)
        if opp["state"] != "won" or not order_opp or "orders" in opp.get("unsure", ()):
            continue
        linked = orders_by_opp.get(id(opp), [])
        live = [o for o in linked if o["state"] != "canceled"]
        if live:
            compare("orders differ from actual revenue", opp, live, opp["actual"],
                    "orders total", "actual revenue", False)
        elif not opp["closed"] or (today - opp["closed"]).days > args.grace_days:
            when = "won " + opp["closed"].isoformat() if opp["closed"] else "close date unknown"
            issue("won deal without order", opp, "%s; %s" % (
                "only canceled orders" if linked else "no linked order", when), opp["actual"])
    for order in orders:
        opp = order.get("opp")
        if opp and opp["state"] != "won" and order["state"] != "canceled":
            issue("order on deal not won", order, "deal is " + opp["state"], order["amount"])

    for kind in TABLES:
        if data[kind] and not cols[kind]["currency"]:
            notes.append("%s: no currency column, so currencies could not be compared." % kind)
        for field in ("tax", "freight"):
            if data[kind] and field in cols[kind] and not cols[kind][field]:
                notes.append("%s: no %s column; amounts that differ only by %s will be reported."
                             % (kind, field, field))
    if orders or opps:
        notes.append("Orders created only in an ERP or another system will look missing here.")

    counts, examples = {}, {}
    for item in issues:
        counts[item["check"]] = counts.get(item["check"], 0) + 1
        shown = examples.setdefault(item["check"], [])
        shown.append(item)
    for check, shown in examples.items():
        shown.sort(key=lambda i: (i["currency"], -abs(i["amount"] or 0), i["name"]))
        examples[check] = shown[:args.limit]

    if args.out:
        fields = ["check", "table", "id", "row", "number", "name", "owner", "currency", "amount", "detail"]
        with open(args.out, "x", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fields)
            writer.writeheader()
            for item in issues:
                # A leading quote stops spreadsheets running cell text as a formula.
                writer.writerow({k: "'" + v if isinstance(v, str) and v[:1] in tuple("=+-@\t\r") else v
                                 for k, v in item.items()})
    print(json.dumps({
        "as_of": today.isoformat(), "records_checked": {k: len(v) for k, v in data.items() if v},
        "settings": {"expiring_days": args.expiring_days, "grace_days": args.grace_days,
                     "tolerance_percent": args.tolerance_percent, "linked_by_name": args.match_names},
        "links_checked": {"quotes_to_opportunities": quote_opp, "orders_to_opportunities": order_opp,
                          "orders_to_quotes": order_quote},
        "issue_counts": counts, "examples": examples, "unreadable_values": unreadable,
        "notes": notes, "issues_file": args.out,
    }, indent=2, ensure_ascii=False, default=lambda v: "%.2f" % v))


if __name__ == "__main__":
    main()
