#!/usr/bin/env python3
"""Checks the units of NSE bhavcopy fields against the real 27 Nov 2026 file.
Run: python3 units_check.py /path/to/2026-11-27/bhavcopy.zip"""
import collections
import csv
import io
import statistics
import sys
import zipfile

path = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/live/2026-11-27/bhavcopy.zip"
zf = zipfile.ZipFile(path)
rows = list(csv.DictReader(io.StringIO(zf.read(zf.namelist()[0]).decode("utf-8-sig"))))
nifty = [r for r in rows if r["TckrSymb"].strip() == "NIFTY"
         and r["FinInstrmTp"].strip() in ("IDO", "OPTIDX") and r["OptnTp"].strip() in ("CE", "PE")]
LOT = 65
traded = [r for r in nifty if float(r["TtlNbOfTxsExctd"]) > 0]
print(f"NIFTY option rows: {len(nifty)}; rows with trades: {len(traded)}")
print(f"lot size values in file: {sorted({r['NewBrdLotQty'] for r in nifty})}")

print("\n[1] Traded volume (TtlTradgVol)")
as_units = sum(float(r["TtlTradgVol"]) >= float(r["TtlNbOfTxsExctd"]) * LOT for r in traded)
as_lots = sum(float(r["TtlTradgVol"]) >= float(r["TtlNbOfTxsExctd"]) for r in traded)
print(f"  consistent with units (volume >= trades x {LOT}): {as_units} of {len(traded)}")
print(f"  consistent with lots  (volume >= trades):         {as_lots} of {len(traded)}")
mult = sum(int(float(r["TtlTradgVol"])) % LOT == 0 for r in traded if float(r["TtlTradgVol"]) > 0)
print(f"  multiples of {LOT}: {mult} of {sum(float(r['TtlTradgVol']) > 0 for r in traded)} non-zero")
ratios = sorted(float(r["TtlTradgVol"]) / float(r["TtlNbOfTxsExctd"]) for r in traded)
print(f"  contracts per trade: min {ratios[0]:.2f}, median {statistics.median(ratios):.2f}, max {ratios[-1]:.2f}")

print("\n[2] Open interest (OpnIntrst, ChngInOpnIntrst)")
oi = [int(float(r["OpnIntrst"])) for r in nifty if float(r["OpnIntrst"]) != 0]
print(f"  multiples of {LOT}: {sum(v % LOT == 0 for v in oi)} of {len(oi)} non-zero")
flag_by_expiry = collections.Counter(r["XpryDt"] for r in nifty
                                     if float(r["OpnIntrst"]) != 0 and int(float(r["OpnIntrst"])) % LOT != 0)
print(f"  non-multiple rows by expiry: {dict(flag_by_expiry.most_common(5))}")

print("\n[3] Turnover (TtlTrfVal) against volume x price (for information only)")
ratio = [float(r["TtlTrfVal"]) / (float(r["TtlTradgVol"]) * float(r["ClsPric"]))
         for r in traded if float(r["TtlTradgVol"]) > 0 and float(r["ClsPric"]) > 0]
print(f"  turnover / (volume x close): median {statistics.median(ratio):.1f}, "
      f"10th-90th pct {sorted(ratio)[len(ratio)//10]:.1f} to {sorted(ratio)[9*len(ratio)//10]:.1f}")
print("  conclusion: the unit basis cannot be determined from this file, so turnover is not used")
