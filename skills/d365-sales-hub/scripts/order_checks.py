#!/usr/bin/env python3
"""Check Dynamics 365 quotes and orders against their opportunities.

Read-only. Standard library only. Finds expired quotes, quotes left open on
closed deals, won deals and quotes without an order, and amounts that do not
match. With --fo-orders it also looks for each order in a Finance and Operations
sales order header export. Prints JSON; --out writes every issue to a CSV file.
Needs pipeline_health.py beside it.
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter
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
        "closed": ["actualclosedate", "actual close date"],
        "account": ["accountnumber", "account number"]}),
    "quotes": dict(SHARED, **CHILD, **{
        "id": ["quoteid", "(do not modify) quote"], "name": ["name"],
        "number": ["quotenumber", "quote id"], "revision": ["revisionnumber", "revision id"],
        "expires": ["effectiveto", "effective to"], "due": ["expireson", "due by"],
        "account": ["accountnumber", "account number"],
        "fo_number": ["msdyn_quotenumber", "quote number", "quotation number"]}),
    "orders": dict(SHARED, **CHILD, **{
        "id": ["salesorderid", "(do not modify) order"], "name": ["name"],
        "number": ["ordernumber", "order id"], "quote_id": ["_quoteid_value"],
        "quote_name": ["_quoteid_value" + FV, "quote"], "account": ["accountnumber", "account number"],
        "fo_number": ["msdyn_salesordernumber", "sales order number"],
        "type": ["msdyn_ordertype", "order type"]}),
}
# Finance and Operations headers are compared without spaces, so labels also work.
FO_COLUMNS = {
    "number": ["salesordernumber", "salesorder"], "name": ["salesordername", "customername"],
    "company": ["dataareaid", "company"], "state": ["salesorderstatus", "status"],
    "account": ["orderingcustomeraccountnumber", "customeraccount"],
    "currency": ["currencycode", "currency"], "quotation": ["quotationnumber", "quotation"],
    "amount": ["ordertotalamount"], "tax": ["ordertotaltaxamount"],
    "freight": ["ordertotalchargesamount"], "calculated": ["aretotalscalculated", "aretotalsupdated"],
    "created": ["ordercreationdatetime"],
}
FO_STATES = ["none", "open", "delivered", "invoiced", "canceled"]
FO_CHECK = "order found in Finance and Operations"
ITEM_ORDER = ("", "192350000", "item-based", "item based")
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


def read_fo(path, args, unreadable, notes):
    """Read a sales order header export. Return the usable orders and the columns found."""
    rows, present = load(path), {}
    if not rows:
        fail("Finance and Operations file has no records; leave it out instead")
    for row in rows:
        for key in row:
            if key:
                present.setdefault("".join(key.lower().split()), key)
    cols = {f: next((present[n] for n in names if n in present), None)
            for f, names in FO_COLUMNS.items()}
    if not cols["number"] or not cols["state"]:
        fail("Finance and Operations file needs a sales order number and a status column. Found: %s"
             % ", ".join(map(str, rows[0])))
    if args.fo_company and not cols["company"]:
        fail("--fo-company needs a dataAreaId or Company column")
    groups, uncalculated = {}, 0
    for index, row in enumerate(rows, 1):
        item = {f: text(row.get(c)) if c else "" for f, c in cols.items()}
        if args.fo_company and plain(item["company"]) != plain(args.fo_company):
            continue
        if not item["number"]:
            unreadable.append({"table": "fo_orders", "row": index, "field": "number", "problem": "blank"})
            continue
        state = plain(item["state"]).replace("cancelled", "canceled") or "none"
        state = {"backorder": "open", "open order": "open"}.get(state, state)
        if state.isdigit() and int(state) < len(FO_STATES):
            state = FO_STATES[int(state)]
        if state not in FO_STATES:
            fail("Finance and Operations record %d has unknown status %r" % (index, item["state"]))
        item.update(row=index, table="fo_orders", id="", owner="", state=state,
                    name=item["name"] or item["number"])
        for field in ("amount", "tax", "freight"):
            try:
                item[field] = number(item[field], args.decimal)
            except ValueError as exc:
                unreadable.append({"table": "fo_orders", "row": index, "field": field, "problem": str(exc)})
                item[field] = None
        if plain(item["calculated"]) in ("no", "false", "0"):
            uncalculated += 1
            item["amount"] = None
        groups.setdefault((plain(item["company"]), plain(item["number"])), []).append(item)
    if not groups:
        fail("no Finance and Operations orders left to check; review --fo-company")
    repeated = [k for k, g in groups.items() if len(g) > 1]
    if repeated:
        fail("%d order numbers repeat in the Finance and Operations file. Export order headers, not "
             "lines, and include dataAreaId if it covers several companies" % len(repeated))
    if uncalculated:
        notes.append("%d Finance and Operations orders have totals that are not calculated, so their "
                     "amounts were not compared." % uncalculated)
    if not cols["company"]:
        notes.append("Finance and Operations file has no company column: confirm it covers one company.")
    if not cols["amount"]:
        notes.append("Finance and Operations file has no order total: amounts were not compared.")
    return [g[0] for g in groups.values()], cols


def fo_label(order):
    label = order["number"] + (" in " + order["company"] if order["company"] else "")
    created = order["created"].replace("T", " ").split()
    return "%s (%s%s)" % (label, order["state"], ", created " + created[0] if created else "")


def match_fo(args, data, cols, fo_orders, fo_cols, notes):
    """Match by order number, then by quotation number. Records links on the items themselves."""
    # Sales shows a currency name such as US Dollar; Finance and Operations uses its code.
    labels = {i["currency"] for rows in data.values() for i in rows if i["currency"]}
    codes = {f["currency"] for f in fo_orders if f["currency"]}
    if codes and any(not (len(c) == 3 and c.isalpha()) for c in labels):
        if len(labels) == 1 and len(codes) == 1:
            name = next(iter(labels))
            notes.append("Currency %s in Finance and Operations was treated as %s in Sales. Confirm it."
                         % (next(iter(codes)), name))
            for order in fo_orders:
                order["currency"] = name if order["currency"] else ""
        else:
            notes.append("Currency names in Sales could not be matched to Finance and Operations codes, so "
                         "those amounts were not compared. Use currency codes in the Sales files.")
            for order in fo_orders:
                order["amount"] = None

    def key_field(kind, usual):
        if cols[kind]["fo_number"]:
            return "fo_number"
        if cols[kind]["number"]:
            notes.append("%s: no %s column, so the ordinary %s number was used. That works only if both "
                         "systems share numbers." % (kind, usual, kind[:-1]))
            return "number"
        return None

    def index(field):
        out = {}
        for order in fo_orders:
            if order[field]:
                out.setdefault(plain(order[field]), []).append(order)
        return out

    mismatch = ambiguous = by_number = by_quotation = 0

    def same_customer(a, b):
        return not a["account"] or not b["account"] or plain(a["account"]) == plain(b["account"])

    if data["orders"]:
        field, numbers = key_field("orders", "msdyn_salesordernumber"), index("number")
        keys = [plain(o[field]) if field else "" for o in data["orders"]]
        uses = Counter(keys)
        for order, key in zip(data["orders"], keys):
            order["fo_key"] = order[field] if field else ""
            found = numbers.get(key, []) if key else []
            if len(found) > 1 or (found and uses[key] > 1):
                ambiguous += 1
                for item in [order] + found:
                    item["unsure_fo"] = True
            elif found and not same_customer(order, found[0]):
                mismatch += 1
                order["unsure_fo"] = found[0]["unsure_fo"] = True
            elif found:
                order["fo"], found[0]["sales"] = found[0], order
                by_number += 1
    if data["quotes"] and fo_cols["quotation"]:
        field, by_quote = key_field("quotes", "msdyn_quotenumber"), {}
        for quote in data["quotes"]:
            if field and quote[field]:
                quote["fo_searched"] = True
                by_quote.setdefault(plain(quote[field]), []).append(quote)
        for key, found in index("quotation").items():
            matches = by_quote.get(key, [])
            # Revisions can share a number; only the won one leads to an order.
            won = [q for q in matches if q["state"] == "won"]
            choice = won if won else matches
            if not choice:
                continue
            if len(choice) > 1 or len({plain(f["company"]) for f in found}) > 1:
                ambiguous += len(found)
                for quote in matches:
                    quote["fo_searched"] = False
                continue
            for order in found:
                quote = choice[0]
                if not same_customer(order, quote):
                    mismatch += 1
                    quote["fo_searched"] = False
                    continue
                order["quote"] = quote
                by_quotation += 1
                sales = order.get("sales")
                if sales and not (sales["quote_id"] or sales["quote_name"]):
                    sales["quote"] = quote
                    if "opp" in quote and not (sales["opp_id"] or sales["opp_name"]) and "opp" not in sales:
                        sales["opp"] = quote["opp"]
                    sales["linked_by_fo"] = True
    elif data["quotes"]:
        notes.append("Finance and Operations file has no quotation number: quotes were not matched to it.")
    if ambiguous:
        notes.append("%d possible number matches were not used because the number is shared by several "
                     "records or companies. Try --fo-company." % ambiguous)
    if mismatch:
        notes.append("%d number matches were not used because the customer account differs." % mismatch)
    if data["orders"] and not by_number:
        notes.append("No Sales order number appears in the Finance and Operations file. Orders may not be "
                     "synced, or the files cover different records, so one-sided orders were not listed.")
    return {"orders_read": len(fo_orders), "company": args.fo_company,
            "matched_by_order_number": by_number, "matched_by_quotation_number": by_quotation,
            "not_matched": sum("sales" not in f and "quote" not in f for f in fo_orders)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for kind in TABLES:
        parser.add_argument("--" + kind, metavar="FILE")
    parser.add_argument("--fo-orders", metavar="FILE",
                        help="sales order header export from Finance and Operations")
    parser.add_argument("--fo-company", help="only use this company (dataAreaId) from --fo-orders")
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
    if not (args.quotes or args.orders or (args.fo_orders and args.opportunities)):
        fail("give --quotes, --orders or both, or --opportunities with --fo-orders")
    if args.fo_company and not args.fo_orders:
        fail("--fo-company needs --fo-orders")

    data, cols, unreadable, issues, notes = {}, {}, [], [], []
    for kind in TABLES:
        if getattr(args, kind):
            data[kind], cols[kind] = read(kind, getattr(args, kind), args, unreadable)
        else:
            data[kind] = []
            notes.append("No orders file: orders were looked for only in Finance and Operations."
                         if kind == "orders" and args.fo_orders else
                         "No %s file: checks that need it were skipped." % kind)
    opps, quotes, orders = data["opportunities"], data["quotes"], data["orders"]
    fo_orders, fo_cols = read_fo(args.fo_orders, args, unreadable, notes) if args.fo_orders else ([], {})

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

    def live_of(group):
        """Drop canceled orders. Finance and Operations decides when it holds the order."""
        return [o for o in group if o.get("fo", o)["state"] != "canceled"]

    fo_summary = None
    if fo_orders:
        fo_summary = match_fo(args, data, cols, fo_orders, fo_cols, notes)
        for order in fo_orders:
            if "sales" in order:
                continue
            quote = order.get("quote")
            if quote and "opp" in quote:
                order["opp"] = quote["opp"]
    fo_only = [f for f in fo_orders if "sales" not in f]
    all_orders = orders + fo_only
    # Without a Sales orders file, Finance and Operations is the only place to look.
    judge_quotes = order_quote or bool(fo_orders and quotes and not orders)
    judge_opps = order_opp or bool(fo_orders and opps and not orders)

    def children_of(children, target):
        out = {}
        for child in children:
            if target in child:
                out.setdefault(id(child[target]), []).append(child)
        return out

    quotes_by_opp = children_of(quotes, "opp")
    orders_by_opp = children_of(all_orders, "opp")
    orders_by_quote = children_of(all_orders, "quote")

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

    def missing(check, item, target, group, when, searched):
        """Report a missing order, adding what the Finance and Operations file shows."""
        detail = ("only canceled orders" if group else "no linked order") + when
        if not fo_orders:
            issue(check, item, detail, target)
            return
        ways = ["quotation number"] if searched else []
        if item["account"] and target is not None and fo_cols["account"] and fo_cols["amount"]:
            ways.append("customer and amount")
            near = [f for f in live_of(fo_only) if "quote" not in f and f["amount"] is not None
                    and plain(f["account"]) == plain(item["account"])
                    and (not f["currency"] or not item["currency"]
                         or plain(f["currency"]) == plain(item["currency"]))
                    and any(abs(v - target) <= max(abs(target) * tolerance, Decimal("0.01"))
                            for v in (f["amount"], net(f)))]
            if near:
                issue("possible order in Finance and Operations", item, "same customer and amount: "
                      + ", ".join(fo_label(f) for f in near[:5])
                      + (" and %d more" % (len(near) - 5) if len(near) > 5 else ""), target)
                return
        if ways or group:
            issue(check, item, detail + ("; no match in Finance and Operations by " + " or ".join(ways)
                                         if ways and not group else ""), target)
        else:
            issue("order could not be looked up", item, detail + "; no quotation number, or customer "
                  "number and amount, to search Finance and Operations", target)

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
        if quote["state"] == "won" and judge_quotes and "orders" not in quote.get("unsure", ()):
            linked = orders_by_quote.get(id(quote), [])
            live = live_of(linked)
            if not live:
                missing("won quote without order", quote, quote["amount"], linked, "",
                        quote.get("fo_searched"))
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
        if opp["state"] != "won" or not judge_opps or "orders" in opp.get("unsure", ()):
            continue
        linked = orders_by_opp.get(id(opp), [])
        live = live_of(linked)
        if live:
            compare("orders differ from actual revenue", opp, live, opp["actual"],
                    "orders total", "actual revenue", False)
        elif not opp["closed"] or (today - opp["closed"]).days > args.grace_days:
            when = "won " + opp["closed"].isoformat() if opp["closed"] else "close date unknown"
            missing("won deal without order", opp, opp["actual"], linked, "; " + when,
                    any(q.get("fo_searched") for q in mine))
    for order in all_orders:
        opp = order.get("opp")
        if opp and opp["state"] != "won" and live_of([order]):
            issue("order on deal not won", order, "deal is " + opp["state"], order["amount"])

    blank = 0
    for order in orders:
        fo = order.get("fo")
        if fo:
            if order.get("linked_by_fo"):
                issue("order not linked in Sales", order, "Finance and Operations quotation %s points to "
                      "quote %s" % (fo["quotation"], fo["quote"]["number"] or fo["quote"]["name"]),
                      order["amount"])
            if (fo["state"] == "canceled") != (order["state"] == "canceled"):
                issue("canceled in one system only", order, "Sales is %s, Finance and Operations is %s"
                      % (order["state"], fo["state"]), order["amount"])
            elif fo["state"] != "canceled":
                if order["currency"] and fo["currency"] and plain(order["currency"]) != plain(fo["currency"]):
                    issue("currency differs", order, "Sales uses %s, Finance and Operations uses %s"
                          % (order["currency"], fo["currency"]), order["amount"])
                    continue
                if order["amount"] is None or fo["amount"] is None:
                    blank += 1
                compare("order differs from Finance and Operations", order, [order], fo["amount"],
                        "Sales total", "Finance and Operations total", True)
        elif (fo_summary and fo_summary["matched_by_order_number"] and order["state"] != "canceled"
              and "unsure_fo" not in order and plain(order["type"]) in ITEM_ORDER):
            issue("order not in Finance and Operations file", order,
                  "no match for " + order["fo_key"] if order["fo_key"] else "no sales order number to match",
                  order["amount"])
    for order in live_of(fo_only):
        if "quote" in order:
            issue(FO_CHECK, order, "%s, for quote %s; %s" % (
                fo_label(order), order["quote"]["number"] or order["quote"]["name"],
                "check Sales by hand" if "unsure_fo" in order else
                "not in the Sales orders file" if orders else "Sales orders not checked"), order["amount"])
        elif fo_summary["matched_by_order_number"] and "unsure_fo" not in order:
            issue("order only in Finance and Operations", order,
                  fo_label(order) + "; no matching Sales order or quote", order["amount"])
    if blank:
        notes.append("%d matched orders have a missing total in one system, so they were not compared."
                     % blank)

    for kind in TABLES:
        if data[kind] and not cols[kind]["currency"]:
            notes.append("%s: no currency column, so currencies could not be compared." % kind)
        for field in ("tax", "freight"):
            if data[kind] and field in cols[kind] and not cols[kind][field]:
                notes.append("%s: no %s column; amounts that differ only by %s will be reported."
                             % (kind, field, field))
    if fo_orders:
        notes.append("Finance and Operations results cover only the exported file. Check its company, "
                     "dates and filters before calling an order missing.")
    elif orders or opps:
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
    result = {
        "as_of": today.isoformat(), "records_checked": {k: len(v) for k, v in data.items() if v},
        "settings": {"expiring_days": args.expiring_days, "grace_days": args.grace_days,
                     "tolerance_percent": args.tolerance_percent, "linked_by_name": args.match_names},
        "links_checked": {"quotes_to_opportunities": quote_opp, "orders_to_opportunities": order_opp,
                          "orders_to_quotes": order_quote},
        "issue_counts": counts, "examples": examples, "unreadable_values": unreadable,
        "notes": notes, "issues_file": args.out,
    }
    if fo_summary:
        result["finance_and_operations"] = fo_summary
    print(json.dumps(result, indent=2, ensure_ascii=False, default=lambda v: "%.2f" % v))


if __name__ == "__main__":
    main()
