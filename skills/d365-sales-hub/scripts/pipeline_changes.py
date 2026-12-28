#!/usr/bin/env python3
"""Compare two dated snapshots of Dynamics 365 opportunities.

Read-only. Standard library only. Prints JSON with an opening-to-closing bridge
per currency and a list of changed deals. Needs pipeline_health.py beside it.
"""
import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal

sys.dont_write_bytecode = True
from pipeline_health import FV, day, fail, find_columns, load, number, text  # noqa: E402

STATES = {"": "open", "0": "open", "open": "open", "1": "won", "won": "won",
          "2": "lost", "lost": "lost"}
STEPS = ("new", "reopened", "increased", "decreased", "currency_changed_in",
         "currency_changed_out", "won", "lost", "missing")


def category_column(rows):
    names = ["msdyn_forecastcategory" + FV, "forecast category", "msdyn_forecastcategory"]
    present = {k.strip().lower(): k for row in rows for k in row if k}
    return next((present[n.lower()] for n in names if n.lower() in present), None)


def snapshot(path, label, args):
    rows = load(path)
    if not rows:
        fail("%s snapshot has no records" % label)
    cols = find_columns(rows)
    missing = [f for f in ("id", "name", "amount", "close") if not cols[f]]
    if missing:
        fail("%s snapshot is missing columns: %s. Found: %s"
             % (label, ", ".join(missing), ", ".join(map(str, rows[0]))))
    category = category_column(rows)
    deals, errors, raw = {}, [], {}
    for index, row in enumerate(rows, 1):
        key = text(row.get(cols["id"])).strip("{}").lower()
        name = text(row.get(cols["name"])) or "(no name)"
        if not key:
            fail("%s snapshot record %d (%s) has no ID" % (label, index, name))
        if key in deals:
            if raw[key] == row:
                continue
            fail("%s snapshot has conflicting rows for ID %s" % (label, key))
        raw[key] = row
        state = text(row.get(cols["state"])).lower() if cols["state"] else ""
        if state not in STATES:
            fail("%s snapshot record %d has unknown status %r; expected Open, Won or Lost"
                 % (label, index, state))
        deal = {"id": key, "deal": name, "state": STATES[state]}
        for field in ("customer", "owner"):
            deal[field] = text(row.get(cols[field])) if cols[field] else None
        deal["category"] = text(row.get(category)) if category else None
        deal["currency"] = (text(row.get(cols["currency"])) if cols["currency"] else "") \
            or args.currency or "unspecified"
        for field in ("amount", "probability", "close"):
            value = row.get(cols[field]) if cols[field] else None
            try:
                deal[field] = (day(value, args.date_order) if field == "close"
                               else number(value, args.decimal))
            except ValueError as exc:
                deal[field] = None
                errors.append({"snapshot": label, "record": index, "deal": name,
                               "field": field, "problem": str(exc)})
        deals[key] = deal
    return deals, cols, category, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--old-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--new-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--period-end", help="flag deals that slipped past this date, YYYY-MM-DD")
    parser.add_argument("--date-order", choices=["mdy", "dmy"], help="needed for dates like 3/4/2026")
    parser.add_argument("--decimal", choices=["point", "comma"], default="point")
    parser.add_argument("--currency", help="label to use when the files have no currency column")
    args = parser.parse_args()
    try:
        old_date, new_date = (datetime.strptime(v, "%Y-%m-%d").date()
                              for v in (args.old_date, args.new_date))
        period_end = datetime.strptime(args.period_end, "%Y-%m-%d").date() if args.period_end else None
    except ValueError:
        fail("dates must be YYYY-MM-DD")
    if old_date >= new_date:
        fail("--old-date must be before --new-date")

    old, old_cols, old_cat, errors = snapshot(args.old, "old", args)
    new, new_cols, new_cat, more = snapshot(args.new, "new", args)
    errors += more
    for field in ("currency",):
        if bool(old_cols[field]) != bool(new_cols[field]):
            fail("only one snapshot has a %s column; export both with the same view" % field)

    bridge = {}

    def add(currency, step, value):
        bucket = bridge.setdefault(currency, dict(
            {"opening": Decimal(0), "closing": Decimal(0)}, **{s: Decimal(0) for s in STEPS}))
        bucket[step] += value

    changes = {k: [] for k in ("new", "reopened", "won", "lost", "missing", "amount_changed",
                               "slipped", "pulled_in", "other_changes", "opened_and_closed_between")}

    def brief(deal, **extra):
        out = {k: deal[k] for k in ("deal", "id", "customer", "owner", "currency", "amount")}
        out["close_date"] = deal["close"]
        out.update(extra)
        return out

    for key in sorted(set(old) | set(new)):
        a, b = old.get(key), new.get(key)
        was_open, is_open = bool(a) and a["state"] == "open", bool(b) and b["state"] == "open"
        if was_open:
            add(a["currency"], "opening", a["amount"] or 0)
        if is_open:
            add(b["currency"], "closing", b["amount"] or 0)
        if is_open and not was_open:
            step = "reopened" if a else "new"
            add(b["currency"], step, b["amount"] or 0)
            changes[step].append(brief(b))
        elif was_open and not is_open:
            step = b["state"] if b else "missing"
            add(a["currency"], step, -(a["amount"] or 0))
            changes[step].append(brief(a))
        elif b and not a:
            changes["opened_and_closed_between"].append(brief(b, state=b["state"]))
        if not (was_open and is_open):
            continue

        before, after = a["amount"] or Decimal(0), b["amount"] or Decimal(0)
        if a["currency"] != b["currency"]:
            add(a["currency"], "currency_changed_out", -before)
            add(b["currency"], "currency_changed_in", after)
        elif before != after:
            add(b["currency"], "increased" if after > before else "decreased", after - before)
        if a["currency"] == b["currency"] and a["amount"] != b["amount"]:
            changes["amount_changed"].append(brief(b, old_amount=a["amount"], change=after - before))
        if a["close"] and b["close"] and a["close"] != b["close"]:
            days = (b["close"] - a["close"]).days
            extra = {"old_close_date": a["close"], "days": abs(days)}
            if period_end and days > 0:
                extra["left_period"] = a["close"] <= period_end < b["close"]
            changes["slipped" if days > 0 else "pulled_in"].append(brief(b, **extra))
        other = {}
        for field, available in (
                ("deal", True), ("currency", True),
                ("owner", old_cols["owner"] and new_cols["owner"]),
                ("probability", old_cols["probability"] and new_cols["probability"]),
                ("category", old_cat and new_cat)):
            if available and a[field] != b[field]:
                other[field] = {"old": a[field], "new": b[field]}
        if bool(a["close"]) != bool(b["close"]):
            other["close_date"] = {"old": a["close"], "new": b["close"]}
        if other:
            changes["other_changes"].append(brief(b, changed=other))

    for currency, bucket in bridge.items():
        if bucket["opening"] + sum(bucket[s] for s in STEPS) != bucket["closing"]:
            fail("bridge does not reconcile for %s" % currency)
        bucket["net_change"] = bucket["closing"] - bucket["opening"]
    for items in changes.values():
        items.sort(key=lambda d: (d["currency"], -abs(d.get("change") or d["amount"] or 0), d["deal"]))

    notes = []
    if changes["missing"]:
        notes.append("Missing deals are not proof of a loss: they may be closed, deleted, "
                     "reassigned or outside the view. Look each one up.")
    if not (old_cols["state"] and new_cols["state"]):
        notes.append("A snapshot has no status column: its records were assumed open.")
    if not old_cols["currency"]:
        notes.append("No currency column: confirm all amounts use one currency.")
    for field, ok in (("owner", old_cols["owner"] and new_cols["owner"]),
                      ("probability", old_cols["probability"] and new_cols["probability"]),
                      ("forecast category", old_cat and new_cat)):
        if not ok:
            notes.append("Changes in %s were not checked: column missing." % field)
    blanks = sum(d["amount"] is None for s in (old, new) for d in s.values() if d["state"] == "open")
    if blanks:
        notes.append("%d open rows across both snapshots have no readable amount and count as zero."
                     % blanks)
    notes.append("Won and lost steps use the opening amount, not actual revenue.")

    def encode(value):
        if isinstance(value, Decimal):
            return "%.2f" % value
        if isinstance(value, date):
            return value.isoformat()
        raise TypeError(type(value))

    print(json.dumps({
        "old_date": old_date, "new_date": new_date, "period_end": period_end,
        "open_deals": {"old": sum(d["state"] == "open" for d in old.values()),
                       "new": sum(d["state"] == "open" for d in new.values())},
        "bridge_by_currency": bridge, "changes": changes,
        "unreadable_values": errors, "notes": notes,
    }, indent=2, default=encode, ensure_ascii=False))


if __name__ == "__main__":
    main()
