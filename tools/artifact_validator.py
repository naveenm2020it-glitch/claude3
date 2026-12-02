#!/usr/bin/env python3
"""Validate an NSE backfill artifact folder. Standard library only."""
import csv
import datetime as dt
import gzip
import math
import os
import sys
from collections import Counter, defaultdict

OPTION_FIELDS = ["trade_date", "expiry", "strike", "opt_type", "open", "high", "low", "close",
                 "settle", "prev_close", "underlying", "oi_raw", "oi_lot_equivalent_candidate",
                 "oi_non_lot_multiple_flag", "change_oi_raw", "change_oi_lot_equivalent_candidate",
                 "volume_raw", "trades", "lot_size"]
DAILY_REQUIRED = ["trade_date", "idx_open", "idx_high", "idx_low", "idx_close", "vix_close",
                  "fovolt_daily", "fovolt_annual"]
PARTICIPANT_FIELDS = ["option_index_call_long", "option_index_put_long",
                      "option_index_call_short", "option_index_put_short"]
PARTICIPANT_TYPES = ["client", "dii", "fii", "pro", "total"]
HOLIDAYS_2026 = {dt.date(*x) for x in [(2026,1,15),(2026,1,26),(2026,3,3),(2026,3,26),(2026,3,31),
    (2026,4,3),(2026,4,14),(2026,5,1),(2026,5,28),(2026,6,26),(2026,9,14),
    (2026,10,2),(2026,10,20),(2026,11,10),(2026,11,24),(2026,12,25)]}
fails, warns = [], []

def check(ok, name, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))
    if not ok: fails.append(name)

def warn(name, detail=""):
    print("WARN " + name + (f" -- {detail}" if detail else ""))
    warns.append(name)

def num(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def main(folder, start, end):
    names = ["daily_summary.csv", "option_rows.csv.gz", "skipped.csv", "backfill_summary.md"]
    paths = {n: os.path.join(folder, n) for n in names}
    missing = [n for n,p in paths.items() if not os.path.isfile(p)]
    check(not missing, "required artifact files", str(missing))
    if missing: return 1
    with open(paths["daily_summary.csv"], newline="", encoding="utf-8") as f:
        dr = csv.DictReader(f); daily_fields = dr.fieldnames or []; daily = list(dr)
    with gzip.open(paths["option_rows.csv.gz"], "rt", newline="", encoding="utf-8") as f:
        reader = csv.reader(f); header = next(reader, []); raw_rows = list(reader)
    with open(paths["skipped.csv"], newline="", encoding="utf-8") as f:
        skipped = list(csv.DictReader(f))
    check(header == OPTION_FIELDS, "option schema matches expected fields")
    check(all(c in daily_fields for c in DAILY_REQUIRED), "daily summary core schema")
    check(bool(daily), "at least one session accepted", f"{len(daily)} accepted")
    accepted = {r.get("trade_date","") for r in daily}
    skipped_dates = {r.get("trade_date","") for r in skipped}
    weekdays, day = [], start
    while day <= end:
        if day.weekday() < 5: weekdays.append(day)
        day += dt.timedelta(days=1)
    missing_days = [d.isoformat() for d in weekdays if d.isoformat() not in accepted | skipped_dates]
    check(not missing_days, "every weekday accounted for", str(missing_days[:10]))
    unexplained = [r["trade_date"] for r in skipped if r.get("reason") == "not_published"
                   and dt.date.fromisoformat(r["trade_date"]) not in HOLIDAYS_2026]
    if unexplained: warn("not_published weekdays need holiday verification", str(unexplained))
    other_skips = [r for r in skipped if r.get("reason") != "not_published"]
    if other_skips: warn("other skipped dates", str(Counter(r.get("reason") for r in other_skips)))
    malformed = [i for i,r in enumerate(raw_rows,1) if len(r) != len(header)]
    check(not malformed, "no malformed option rows", f"{len(malformed)} malformed")
    rows = [dict(zip(header,r)) for r in raw_rows if len(r) == len(header)]
    required = ["trade_date","expiry","strike","opt_type","underlying","oi_raw","volume_raw","trades","lot_size","close","settle"]
    blanks = [(i,c) for i,r in enumerate(rows,1) for c in required if not r.get(c)]
    check(not blanks, "no blank required option values", f"{len(blanks)} blanks")
    keys = [(r["trade_date"],r["expiry"],r["strike"],r["opt_type"]) for r in rows]
    duplicates = [k for k,n in Counter(keys).items() if n > 1]
    check(not duplicates, "no duplicate date/expiry/strike/type rows", f"{len(duplicates)} duplicates")
    bad_oi = bad_vol = bad_lot = bad_flag = below_trades = bad_expiry = 0
    daily_close = {r["trade_date"]:num(r.get("idx_close")) for r in daily}
    bad_underlying = 0
    by_date = defaultdict(list)
    for r in rows:
        by_date[r["trade_date"]].append(r)
        oi,vol,trades,lot = (num(r.get(k)) for k in ("oi_raw","volume_raw","trades","lot_size"))
        if oi is None or oi < 0 or oi != int(oi): bad_oi += 1
        if vol is None or vol < 0: bad_vol += 1
        if lot and lot > 0 and oi is not None:
            candidate = num(r.get("oi_lot_equivalent_candidate"))
            flag = num(r.get("oi_non_lot_multiple_flag"))
            if candidate is None or abs(candidate - oi/lot) > 1e-6: bad_lot += 1
            if flag is None or int(flag) != int(oi % lot != 0): bad_flag += 1
        if trades and trades > 0 and vol is not None and vol < trades: below_trades += 1
        if r.get("expiry","") < r.get("trade_date",""): bad_expiry += 1
        close = daily_close.get(r["trade_date"])
        underlying = num(r.get("underlying"))
        if close is not None and underlying is not None and abs(close-underlying) > 0.01: bad_underlying += 1
    check(not bad_oi, "raw OI are non-negative integers", str(bad_oi))
    check(not bad_vol, "raw volume are non-negative", str(bad_vol))
    check(not bad_lot, "lot-equivalent OI candidates consistent", str(bad_lot))
    check(not bad_flag, "non-lot-multiple flags consistent", str(bad_flag))
    check(not below_trades, "volume is not below trade count", str(below_trades))
    check(not bad_expiry, "expiry is not before trade date", str(bad_expiry))
    check(not bad_underlying, "option underlying matches index close", str(bad_underlying))
    check(set(by_date) == accepted, "option dates match accepted daily dates")
    for day, records in sorted(by_date.items()):
        ce = sum(r["opt_type"] == "CE" for r in records)
        pe = sum(r["opt_type"] == "PE" for r in records)
        check(ce > 0 and pe > 0, f"{day} has both CE and PE", f"CE={ce}, PE={pe}")
    daily_incomplete = []
    for r in daily:
        needed = DAILY_REQUIRED + [f"{t}_{f}" for t in PARTICIPANT_TYPES for f in PARTICIPANT_FIELDS]
        needed += [f"{f}_sum_minus_total" for f in PARTICIPANT_FIELDS]
        empty = [c for c in needed if not r.get(c)]
        if empty: daily_incomplete.append((r.get("trade_date"),empty))
    check(not daily_incomplete, "daily rows include index, VIX, FOVOLT and participant OI", str(daily_incomplete[:3]))
    flagged = sum(int(num(r.get("oi_non_lot_multiple_flag")) or 0) for r in rows)
    if flagged: warn("non-lot-multiple OI rows retained and flagged", f"{flagged}/{len(rows)}")
    print(f"\nRESULT: {len([1 for _ in []]) + (0 if fails else 1)} status; {len(fails)} FAIL, {len(warns)} WARN")
    print(f"Accepted sessions: {len(daily)} | option rows: {len(rows)} | CE: {sum(r['opt_type']=='CE' for r in rows)} | PE: {sum(r['opt_type']=='PE' for r in rows)}")
    return 1 if fails else 0

if __name__ == "__main__":
    if len(sys.argv) != 4: raise SystemExit("usage: artifact_validator.py <folder> <start-date> <end-date>")
    raise SystemExit(main(sys.argv[1], dt.date.fromisoformat(sys.argv[2]), dt.date.fromisoformat(sys.argv[3])))
