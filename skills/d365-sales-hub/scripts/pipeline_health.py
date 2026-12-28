#!/usr/bin/env python3
"""Total and flag open Dynamics 365 opportunities from a CSV or JSON export.

Read-only. Standard library only. Prints JSON. Totals are kept per currency.
"""
import argparse
import csv
import json
import re
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

FV = "@OData.Community.Display.V1.FormattedValue"
COLUMNS = {
    "id": ["opportunityid", "(do not modify) opportunity", "opportunity"],
    "name": ["name", "topic"],
    "customer": ["_customerid_value" + FV, "potential customer", "customer", "account",
                 "customerid", "_customerid_value"],
    "owner": ["_ownerid_value" + FV, "owner", "ownerid", "_ownerid_value"],
    "amount": ["estimatedvalue", "est. revenue", "estimated revenue"],
    "currency": ["_transactioncurrencyid_value" + FV, "currency", "transactioncurrencyid",
                 "_transactioncurrencyid_value"],
    "close": ["estimatedclosedate", "est. close date", "estimated close date"],
    "probability": ["closeprobability", "probability"],
    "modified": ["modifiedon", "modified on", "(do not modify) modified on"],
    "next": ["next_activity", "next activity", "next activity date"],
    "state": ["statecode", "status"],
}


def fail(message):
    sys.exit("error: " + message)


def load(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            if path.lower().endswith(".json"):
                data = json.load(handle)
                if isinstance(data, dict):
                    if data.get("@odata.nextLink"):
                        fail("JSON has @odata.nextLink; combine all pages first")
                    data = data.get("value")
                if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
                    fail("JSON must be a list of records or an object with a 'value' list")
                return data
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            return list(csv.DictReader(handle, dialect=dialect))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        fail(str(exc))


def find_columns(rows):
    present = {}
    for row in rows:
        for key in row:
            if key:
                present.setdefault(key.strip().lower(), key)
    return {field: next((present[n.lower()] for n in names if n.lower() in present), None)
            for field, names in COLUMNS.items()}


def text(value):
    return "" if value is None else str(value).strip()


def number(value, decimal):
    raw = text(value)
    if not raw:
        return None
    negative = raw.startswith("(") and raw.endswith(")")
    raw = re.sub(r"[^\d.,\-]", "", raw).strip(".,")
    raw = raw.replace(".", "").replace(",", ".") if decimal == "comma" else raw.replace(",", "")
    try:
        result = Decimal(raw)
    except InvalidOperation:
        raise ValueError("cannot read number %r" % text(value))
    return -result if negative else result


def day(value, order):
    raw = text(value)
    if not raw:
        return None
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if match:
        return date(*map(int, match.groups()))
    match = re.match(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", raw)
    if not match:
        raise ValueError("cannot read date %r" % raw)
    first, second, year = map(int, match.groups())
    if not order:
        fail("date %r is ambiguous; rerun with --date-order mdy or dmy" % raw)
    month, dom = (first, second) if order == "mdy" else (second, first)
    return date(year, month, dom)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--as-of", required=True, help="review date, YYYY-MM-DD")
    parser.add_argument("--stale-days", type=int, default=30)
    parser.add_argument("--date-order", choices=["mdy", "dmy"], help="needed for dates like 3/4/2026")
    parser.add_argument("--decimal", choices=["point", "comma"], default="point")
    parser.add_argument("--currency", help="label to use when the file has no currency column")
    args = parser.parse_args()
    try:
        today = datetime.strptime(args.as_of, "%Y-%m-%d").date()
    except ValueError:
        fail("--as-of must be YYYY-MM-DD")

    rows = load(args.file)
    if not rows:
        fail("no records found")
    cols = find_columns(rows)
    missing = [f for f in ("name", "amount", "close") if not cols[f]]
    if missing:
        fail("missing columns: %s. Found: %s" % (", ".join(missing), ", ".join(map(str, rows[0]))))

    def cell(row, field):
        return row.get(cols[field]) if cols[field] else None

    totals, deals, errors, seen = {}, [], [], set()
    skipped = duplicates = open_count = 0
    for index, row in enumerate(rows, 1):
        if text(cell(row, "state")).lower() not in ("", "0", "open"):
            skipped += 1
            continue
        key = text(cell(row, "id"))
        if key and key in seen:
            duplicates += 1
            continue
        seen.add(key)
        open_count += 1
        name = text(cell(row, "name")) or "(no name)"
        values = {}
        for field in ("amount", "probability", "close", "modified", "next"):
            try:
                values[field] = (number(cell(row, field), args.decimal)
                                 if field in ("amount", "probability")
                                 else day(cell(row, field), args.date_order))
            except ValueError as exc:
                values[field] = None
                errors.append({"record": index, "deal": name, "field": field, "problem": str(exc)})
        amount, prob = values["amount"], values["probability"]
        if prob is not None and not 0 <= prob <= 100:
            errors.append({"record": index, "deal": name, "field": "probability",
                           "problem": "outside 0-100"})
            prob = None
        currency = text(cell(row, "currency")) or args.currency or "unspecified"
        bucket = totals.setdefault(currency, {
            "open_deals": 0, "amount": Decimal(0), "weighted_amount": Decimal(0),
            "amount_needing_action": Decimal(0), "deals_without_amount": 0,
            "deals_left_out_of_weighted": 0})
        bucket["open_deals"] += 1
        bucket["amount"] += amount or 0
        bucket["deals_without_amount"] += amount is None
        if amount is None or prob is None:
            bucket["deals_left_out_of_weighted"] += 1
        else:
            bucket["weighted_amount"] += amount * prob / 100

        reasons = []
        if values["close"] is None:
            reasons.append("no valid close date")
        elif values["close"] < today:
            reasons.append("close date passed %d days ago" % (today - values["close"]).days)
        if amount is None or amount <= 0:
            reasons.append("no positive amount")
        if values["modified"] and (today - values["modified"]).days >= args.stale_days:
            reasons.append("not modified for %d days" % (today - values["modified"]).days)
        if cols["next"]:
            if values["next"] is None:
                reasons.append("no next activity")
            elif values["next"] < today:
                reasons.append("next activity is overdue")
        if reasons:
            bucket["amount_needing_action"] += amount or 0
            deals.append({"deal": name, "id": key or None,
                          "customer": text(cell(row, "customer")) or None,
                          "owner": text(cell(row, "owner")) or None,
                          "currency": currency, "amount": amount,
                          "close_date": values["close"], "reasons": reasons})

    deals.sort(key=lambda d: (d["currency"], -(d["amount"] or 0), d["deal"]))
    notes = []
    if not cols["state"]:
        notes.append("No status column: every record was assumed open.")
    if not cols["id"]:
        notes.append("No record ID column: duplicates could not be checked.")
    if not cols["currency"]:
        notes.append("No currency column: confirm all amounts use one currency.")
    if not cols["modified"]:
        notes.append("No modified date: inactivity was not checked.")
    if not cols["next"]:
        notes.append("No next activity column: missing next steps were not checked.")
    if not cols["probability"]:
        notes.append("No probability column: weighted totals are not available.")
        for bucket in totals.values():
            bucket["weighted_amount"] = None

    def encode(value):
        return "%.2f" % value if isinstance(value, Decimal) else value.isoformat()

    print(json.dumps({
        "as_of": today, "stale_days": args.stale_days, "records_read": len(rows),
        "open_deals": open_count, "not_open_skipped": skipped,
        "duplicate_ids_skipped": duplicates, "totals_by_currency": totals,
        "deals_needing_action": deals, "unreadable_values": errors, "notes": notes,
    }, indent=2, default=encode, ensure_ascii=False))


if __name__ == "__main__":
    main()
