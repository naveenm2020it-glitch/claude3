#!/usr/bin/env python3
"""Tests for scripts/nse_backfill.py. Uses the real 2026-11-27 NSE files from the GitHub probe."""
import csv
import datetime as dt
import gzip
import io
import os
import shutil
import sys
import tempfile
import zipfile

os.environ["BACKFILL_PAUSE"] = "0"
os.environ["BACKFILL_BACKOFF"] = "0"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import nse_backfill as bf  # noqa: E402
import nse_probe as probe  # noqa: E402

REAL = os.environ.get("REAL_DIR", "/home/claude/live/2026-11-27")
DAY = dt.date(2026, 11, 27)
failures = []


def check(name, ok, detail=""):
    print(("PASS   " if ok else "FAIL   ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        failures.append(name)


def read(name, mode="rb"):
    with open(os.path.join(REAL, name), mode) as fh:
        return fh.read()


bhav = read("bhavcopy.zip")
index_text = read("index_close.csv").decode("utf-8-sig")
part_text = read("participant_oi.csv").decode("utf-8-sig")
volt_text = read("fovolt.csv").decode("utf-8-sig")

# ---------- Test 1: per-session processing on real bytes ----------
options, daily, info = bf.process_session(DAY, bhav, index_text, part_text, volt_text)
check("raw CE count matches real file (1059)", info["raw_CE"] == 1059, info["raw_CE"])
check("raw PE count matches real file (1075)", info["raw_PE"] == 1075, info["raw_PE"])
check("no notes when all files present", info["notes"] == [], info["notes"])
check("index close is 25607.2", daily["idx_close"] == 25607.2, daily["idx_close"])
check("VIX close is 16.55", daily["vix_close"] == 16.55, daily["vix_close"])
check("FOVOLT daily matches corrected parser (0.00877871)", abs(daily["fovolt_daily"] - 0.00877871) < 1e-12, daily["fovolt_daily"])
check("FOVOLT annual matches corrected parser (0.16771696)", abs(daily["fovolt_annual"] - 0.16771696) < 1e-12, daily["fovolt_annual"])
check("participant Pro option-index call-short is 1380645", daily["pro_option_index_call_short"] == 1380645, daily.get("pro_option_index_call_short"))

expiries = sorted({o["expiry"] for o in options})
expected_expiries = ["2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-25"]
check("expiry window keeps expiries within 60 days", expiries == expected_expiries, expiries)
lo, hi = 25607.2 * 0.94, 25607.2 * 1.06
check("all strikes inside the +/-6% band", all(lo <= o["strike"] <= hi for o in options))
check("lot size 65 on every row", all(o["lot_size"] == 65 for o in options))
check("turnover field is not emitted (units unverified)", all("turnover" not in o for o in options))
check("volume_lots equals raw contract count (not divided by lot size)",
      all(o["volume_lots"] >= o["trades"] for o in options if o["trades"] > 0),
      "a trade is at least one contract, so volume must be >= trades")
_zf = zipfile.ZipFile(io.BytesIO(bhav))
raw_rows = list(csv.DictReader(io.StringIO(_zf.read(_zf.namelist()[0]).decode("utf-8-sig"))))
raw_by_key = {}
for r in raw_rows:
    if r["TckrSymb"].strip() != "NIFTY" or r["OptnTp"].strip() not in ("CE", "PE"):
        continue
    key = (r["XpryDt"].strip(), float(r["StrkPric"]), r["OptnTp"].strip())
    raw_by_key[key] = r
volume_ok = all(abs(o["volume_lots"] - float(raw_by_key[(o["expiry"], o["strike"], o["opt_type"])]["TtlTradgVol"])) < 1e-9
                for o in options)
check("volume_lots matches raw TtlTradgVol for every kept row", volume_ok)
flag_expected = sum(1 for o in options if int(float(raw_by_key[(o["expiry"], o["strike"], o["opt_type"])]["OpnIntrst"])) % 65 != 0)
check("oi_flag count matches independent count of non-multiple OI rows",
      sum(o["oi_flag"] for o in options) == flag_expected,
      f"flag={sum(o['oi_flag'] for o in options)} expected={flag_expected}")
print(f"        kept rows with non-lot-multiple OI (flagged): {flag_expected} of {len(options)}")

# Independent recomputation of one row's OI in lots, read directly with the csv module
zf = zipfile.ZipFile(io.BytesIO(bhav))
raw_rows = list(csv.DictReader(io.StringIO(zf.read(zf.namelist()[0]).decode("utf-8-sig"))))
sample = next(r for r in raw_rows if r["TckrSymb"] == "NIFTY" and r["OptnTp"] == "CE"
              and r["XpryDt"] == "2026-12-01" and float(r["StrkPric"]) == 25600.0)
expected_oi_lots = float(sample["OpnIntrst"]) / float(sample["NewBrdLotQty"])
got = next(o for o in options if o["expiry"] == "2026-12-01" and o["strike"] == 25600.0 and o["opt_type"] == "CE")
check("25600 CE (1 Dec) OI in lots matches independent calculation", abs(got["oi_lots"] - expected_oi_lots) < 1e-9,
      f"got={got['oi_lots']} expected={expected_oi_lots}")

# Negative checks: the session must be rejected, not silently accepted
try:
    bf.process_session(dt.date(2026, 11, 26), bhav, index_text, part_text, volt_text)
    check("wrong trade date is rejected", False, "accepted")
except ValueError:
    check("wrong trade date is rejected", True)
bad_index = index_text.replace("25607.2", "25617.2")
try:
    bf.process_session(DAY, bhav, bad_index, part_text, volt_text)
    check("spot mismatch between index and bhavcopy is rejected", False, "accepted")
except ValueError:
    check("spot mismatch between index and bhavcopy is rejected", True)

# ---------- Test 2: full run loop with real bytes for one date, 404 for everything else ----------
REAL_URLS = {}
urls = probe.urls_for(DAY)
for key in ("bhavcopy", "index_close", "participant_oi", "fovolt"):
    for u in urls[key][:1]:
        REAL_URLS[u] = {"bhavcopy": bhav, "index_close": read("index_close.csv"),
                        "participant_oi": read("participant_oi.csv"), "fovolt": read("fovolt.csv")}[key]
requested = []


def fake_fetch(url, referer=None):
    requested.append(url)
    if url in REAL_URLS:
        return 200, REAL_URLS[url], ""
    return 404, b"", "HTTP 404"


probe.fetch = fake_fetch
out = tempfile.mkdtemp(prefix="bf-out-")
try:
    bf.run(dt.date(2026, 11, 23), dt.date(2026, 12, 4), out, max_sessions=250)
    with open(os.path.join(out, "daily_summary.csv"), newline="") as fh:
        daily_rows = list(csv.DictReader(fh))
    with gzip.open(os.path.join(out, "option_rows.csv.gz"), "rt", newline="") as fh:
        option_rows = list(csv.DictReader(fh))
    with open(os.path.join(out, "skipped.csv"), newline="") as fh:
        skipped = list(csv.DictReader(fh))
    check("run: exactly one session processed", len(daily_rows) == 1, len(daily_rows))
    check("run: option rows written match single-session processing", len(option_rows) == len(options),
          f"file={len(option_rows)} direct={len(options)}")
    check("run: nine other weekdays recorded as not published", sum(r["reason"] == "not_published" for r in skipped) == 9,
          [r["reason"] for r in skipped])
    check("run: processed date is not also listed as skipped", all(r["trade_date"] != "2026-11-27" for r in skipped))
    shutil.copy(os.path.join(out, "daily_summary.csv"), "/home/claude/stage2/samples/daily_summary_2026-11-27.csv")
    shutil.copy(os.path.join(out, "option_rows.csv.gz"), "/home/claude/stage2/samples/option_rows_2026-11-27.csv.gz")
    shutil.copy(os.path.join(out, "skipped.csv"), "/home/claude/stage2/samples/skipped_example.csv")
    shutil.copy(os.path.join(out, "backfill_summary.md"), "/home/claude/stage2/samples/backfill_summary_example.md")
    # Resume: a second run over the same window must not download the processed session again
    requested.clear()
    bf.run(dt.date(2026, 11, 23), dt.date(2026, 12, 4), out, max_sessions=250)
    with open(os.path.join(out, "daily_summary.csv"), newline="") as fh:
        check("resume: processed session is not duplicated", len(list(csv.DictReader(fh))) == 1)
    check("resume: processed date's bhavcopy is not requested again",
          not any(u in requested for u in urls["bhavcopy"]), [u for u in requested if "BhavCopy" in u][:3])
finally:
    shutil.rmtree(out, ignore_errors=True)

# ---------- Test 3: NSE blocking everything -> circuit breaker stops the run ----------
def blocked_fetch(url, referer=None):
    return 403, b"", "HTTP 403"


probe.fetch = blocked_fetch
out2 = tempfile.mkdtemp(prefix="bf-block-")
try:
    bf.run(dt.date(2026, 11, 23), dt.date(2026, 12, 4), out2, max_sessions=250)
    with open(os.path.join(out2, "skipped.csv"), newline="") as fh:
        rows = list(csv.DictReader(fh))
    network = [r for r in rows if r["reason"] == "network"]
    breaker = [r for r in rows if "circuit breaker" in r["reason"]]
    check("breaker: exactly MAX_NETWORK_FAILS network failures recorded", len(network) == bf.MAX_NETWORK_FAILS,
          f"network={len(network)}")
    check("breaker: remaining dates marked not attempted", len(breaker) == 10 - bf.MAX_NETWORK_FAILS, f"breaker={len(breaker)}")
finally:
    shutil.rmtree(out2, ignore_errors=True)

print()
print(f"RESULT: {'ALL PASSED' if not failures else str(len(failures)) + ' FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
