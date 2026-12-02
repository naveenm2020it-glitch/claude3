#!/usr/bin/env python3
"""Historical backfill for NIFTY option data.

For each weekday in [BACKFILL_START, BACKFILL_END] it downloads the UDiFF F&O bhavcopy,
the index snapshot, participant-wise OI and F&O volatility (same URLs and headers as
nse_probe.py), and writes compact tables to the output folder:

  option_rows.csv.gz  NIFTY CE/PE rows with 0-60 days to expiry and strikes within 6% of spot
  daily_summary.csv   one row per processed session (index OHLC, VIX, volatility, participant OI)
  skipped.csv         every date not processed, with the reason
  backfill_summary.md counts and checks, also written to the workflow summary

Rules:
  * Weekdays that return 404 on every URL are treated as holidays or unpublished, not errors.
  * Legacy (pre-UDiFF) bhavcopies are skipped, not guessed at: their lot sizes and
    open-interest units are unverified.
  * Any unexpected column, lot size, or spot mismatch skips the session and says why.
  * A circuit breaker stops the run after MAX_NETWORK_FAILS consecutive network failures,
    so the run does not keep hitting NSE while it is blocking us.
  * Resumable: sessions already in daily_summary.csv are not downloaded again.

Standard library only. Run by the 'NSE Backfill' workflow.
"""
import csv
import datetime as dt
import gzip
import io
import math
import os
import time
import zipfile

import nse_probe as probe

PAUSE = float(os.environ.get("BACKFILL_PAUSE", "2"))
BACKOFF = float(os.environ.get("BACKFILL_BACKOFF", "10"))
MAX_NETWORK_FAILS = 8
EXPIRY_WINDOW_DAYS = 60
STRIKE_BAND = 0.06
PARTICIPANT_TYPES = ["Client", "DII", "FII", "Pro"]
PARTICIPANT_FIELDS = ["Option Index Call Long", "Option Index Put Long",
                      "Option Index Call Short", "Option Index Put Short"]
# Units, verified against the 27 Nov 2026 file:
#   OpnIntrst / ChngInOpnIntrst are in underlying units (1,711 of 1,774 non-zero OI values are
#   multiples of the lot size of 65). Rows that are not multiples are flagged (oi_flag = 1).
#   TtlTradgVol is in contracts (= lots): volume is never below one lot per trade, and only
#   13 of 1,478 traded rows are multiples of 65, so it must NOT be divided by the lot size.
#   TtlTrfVal (turnover) is excluded: its units could not be verified from this file.
OPTION_FIELDS = ["trade_date", "expiry", "strike", "opt_type", "open", "high", "low", "close",
                 "settle", "prev_close", "underlying", "oi_units", "oi_lots", "oi_flag",
                 "chg_oi_units", "chg_oi_lots", "volume_lots", "trades", "lot_size"]
PARTICIPANT_KEYS = [f"{t.lower()}_{f.lower().replace(' ', '_')}"
                    for t in PARTICIPANT_TYPES for f in PARTICIPANT_FIELDS]
DAILY_FIELDS = (["trade_date", "idx_open", "idx_high", "idx_low", "idx_close", "vix_close",
                 "fovolt_daily", "fovolt_annual"] + PARTICIPANT_KEYS)
REQUIRED_BHAV = ["TRADDT", "TCKRSYMB", "FININSTRMTP", "OPTNTP", "STRKPRIC", "OPNPRIC", "HGHPRIC",
                 "LWPRIC", "CLSPRIC", "PRVSCLSGPRIC", "STTLMPRIC", "UNDRLYGPRIC", "OPNINTRST",
                 "CHNGINOPNINTRST", "TTLTRADGVOL", "TTLTRFVAL", "TTLNBOFTXSEXCTD", "NEWBRDLOTQTY"]


def _iso(text):
    return dt.date.fromisoformat(text.strip())


def _num(text):
    """Blank or unparseable numbers become None (never silently zero)."""
    try:
        return float(text.strip().replace(",", ""))
    except (ValueError, AttributeError):
        return None


def parse_index(text, day):
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    hm = {h.strip().upper(): i for i, h in enumerate(rows[0])}

    def pick(name):
        return next((r for r in rows[1:] if len(r) > hm["INDEX NAME"]
                     and r[hm["INDEX NAME"]].strip().upper() == name), None)

    nifty = pick("NIFTY 50")
    if nifty is None:
        raise ValueError("Nifty 50 row missing from index snapshot")
    file_date = dt.datetime.strptime(nifty[hm["INDEX DATE"]].strip(), "%d-%m-%Y").date()
    if file_date != day:
        raise ValueError(f"index file is for {file_date}, not {day}")
    vix = pick("INDIA VIX")
    return {
        "idx_open": _num(nifty[hm["OPEN INDEX VALUE"]]),
        "idx_high": _num(nifty[hm["HIGH INDEX VALUE"]]),
        "idx_low": _num(nifty[hm["LOW INDEX VALUE"]]),
        "idx_close": _num(nifty[hm["CLOSING INDEX VALUE"]]),
        "vix_close": _num(vix[hm["CLOSING INDEX VALUE"]]) if vix else None,
    }


def parse_participant(text):
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    hdr = next(i for i, r in enumerate(rows) if any("CLIENT TYPE" in c.upper() for c in r))
    hm = {h.strip().upper(): i for i, h in enumerate(rows[hdr])}
    out = {}
    for r in rows[hdr + 1:]:
        if not r or r[0].strip() not in PARTICIPANT_TYPES:
            continue
        t = r[0].strip()
        for field in PARTICIPANT_FIELDS:
            key = f"{t.lower()}_{field.lower().replace(' ', '_')}"
            out[key] = _num(r[hm[field.upper()]])
    return out


def parse_fovolt(text):
    """Same prefix matching as the corrected Kotlin parser (NseFovoltParserFix)."""
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    head = [h.strip().upper() for h in rows[0]]

    def col(prefix):
        return next((i for i, h in enumerate(head) if h.startswith(prefix)), None)

    sym = col("SYMBOL")
    daily = col("CURRENT DAY UNDERLYING DAILY VOLATILITY")
    ann = col("UNDERLYING ANNUALISED VOLATILITY")
    for r in rows[1:]:
        if sym is not None and daily is not None and len(r) > max(sym, daily) and r[sym].strip() == "NIFTY":
            d = _num(r[daily])
            a = _num(r[ann]) if ann is not None and ann < len(r) else None
            if d is None or d <= 0:
                raise ValueError("NIFTY daily volatility missing or not positive")
            return d, (a if a is not None else d * math.sqrt(365))
    raise ValueError("NIFTY volatility row missing")


def parse_bhavcopy(zip_bytes, day, spot):
    """Returns (option_rows, raw_counts). Raises ValueError on any unexpected layout."""
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    name = next((n for n in zf.namelist() if n.lower().endswith(".csv")), None)
    if name is None:
        raise ValueError("bhavcopy zip has no CSV")
    rows = list(csv.reader(io.StringIO(zf.read(name).decode("utf-8-sig"))))
    head = [h.strip().upper() for h in rows[0]]
    hm = {h: i for i, h in enumerate(head)}
    missing = [c for c in REQUIRED_BHAV if c not in hm]
    expiry_key = "FININSTRMACTLXPRYDT" if "FININSTRMACTLXPRYDT" in hm else "XPRYDT"
    if missing or expiry_key not in hm:
        raise ValueError(f"bhavcopy columns missing: {missing or [expiry_key]}")

    raw = {"CE": 0, "PE": 0, "underlying_values": set()}
    options = []
    for r in rows[1:]:
        if len(r) < len(head):
            continue

        def get(k):
            return r[hm[k]].strip()

        if get("TCKRSYMB") != "NIFTY" or get("FININSTRMTP") not in ("IDO", "OPTIDX"):
            continue
        typ = get("OPTNTP")
        if typ not in ("CE", "PE") or _iso(get("TRADDT")) != day:
            continue
        raw[typ] += 1
        und = _num(get("UNDRLYGPRIC"))
        raw["underlying_values"].add(round(und, 2) if und is not None else None)
        lot = int(_num(get("NEWBRDLOTQTY")) or 0)
        if lot <= 0:
            raise ValueError("lot size missing in bhavcopy")
        expiry = _iso(get(expiry_key))
        strike = _num(get("STRKPRIC"))
        days_left = (expiry - day).days
        if strike is None or not (0 <= days_left <= EXPIRY_WINDOW_DAYS):
            continue
        if abs(strike / spot - 1) > STRIKE_BAND:
            continue
        oi = int(_num(get("OPNINTRST")) or 0)
        chg = int(_num(get("CHNGINOPNINTRST")) or 0)
        vol = _num(get("TTLTRADGVOL")) or 0.0  # contracts (= lots), not units
        options.append({
            "trade_date": day.isoformat(), "expiry": expiry.isoformat(), "strike": strike,
            "opt_type": typ, "open": _num(get("OPNPRIC")), "high": _num(get("HGHPRIC")),
            "low": _num(get("LWPRIC")), "close": _num(get("CLSPRIC")),
            "settle": _num(get("STTLMPRIC")), "prev_close": _num(get("PRVSCLSGPRIC")),
            "underlying": und, "oi_units": oi, "oi_lots": oi / lot,
            "oi_flag": int(oi % lot != 0), "chg_oi_units": chg, "chg_oi_lots": chg / lot,
            "volume_lots": vol, "trades": int(_num(get("TTLNBOFTXSEXCTD")) or 0), "lot_size": lot,
        })
    return options, raw


def process_session(day, bhav_zip, index_text, participant_text=None, volt_text=None):
    """Pure function: turns one session's downloaded files into table rows.
    Returns (option_rows, daily_row, notes). Raises ValueError if the session fails a check."""
    notes = []
    idx = parse_index(index_text, day)
    spot = idx["idx_close"]
    if spot is None or spot <= 0:
        raise ValueError("index close missing")
    options, raw = parse_bhavcopy(bhav_zip, day, spot)
    if raw["CE"] + raw["PE"] == 0:
        raise ValueError("no NIFTY option rows for this date")
    if any(u is None or abs(u - round(spot, 2)) > 0.01 for u in raw["underlying_values"]):
        raise ValueError(f"bhavcopy underlying differs from index close {spot}")
    if not options:
        raise ValueError("no NIFTY options inside the expiry and strike window")
    daily = {"trade_date": day.isoformat(), **idx}
    if participant_text:
        try:
            daily.update(parse_participant(participant_text))
        except Exception as err:  # keep the session, record the gap
            notes.append(f"participant OI unreadable: {err}")
    else:
        notes.append("participant OI missing")
    if volt_text:
        try:
            daily["fovolt_daily"], daily["fovolt_annual"] = parse_fovolt(volt_text)
        except Exception as err:
            notes.append(f"FOVOLT unreadable: {err}")
    else:
        notes.append("FOVOLT missing")
    return options, daily, {"raw_CE": raw["CE"], "raw_PE": raw["PE"], "notes": notes}


# ---------- network layer (uses the probe's fetch, URLs and validation) ----------

def _fetch_first(urls):
    """Returns (body, outcome, statuses). outcome: 'ok', 'not_published', or 'network'."""
    statuses = []
    for url in urls:
        for attempt in range(3):
            status, body, _ = probe.fetch(url)
            time.sleep(PAUSE)
            if status == 200 and body and not body.lstrip().startswith(b"<"):
                return body, "ok", statuses
            statuses.append(status)
            if status == 404 or status == 200:
                break  # not published here; no point retrying this URL
            time.sleep(BACKOFF * (attempt + 1))
    outcome = "not_published" if statuses and all(s == 404 for s in statuses) else "network"
    return None, outcome, statuses


def fetch_bhavcopy(day):
    """Returns (body, outcome, detail). Tries UDiFF first, then the legacy layout."""
    urls = probe.urls_for(day)["bhavcopy"]
    body, outcome, statuses = _fetch_first(urls[:2])
    if body is not None:
        return body, "ok", "UDiFF"
    if outcome == "not_published":
        legacy_body, legacy_outcome, _ = _fetch_first(urls[2:])
        if legacy_body is not None:
            return None, "legacy_layout", "legacy bhavcopy exists; not processed (unverified units)"
        return None, "not_published", "no bhavcopy published (holiday, weekend, or not yet out)"
    return None, "network", f"statuses={statuses}"


def run(start, end, out_dir, max_sessions):
    os.makedirs(out_dir, exist_ok=True)
    daily_path = os.path.join(out_dir, "daily_summary.csv")
    options_path = os.path.join(out_dir, "option_rows.csv.gz")
    skipped_path = os.path.join(out_dir, "skipped.csv")

    daily_rows, option_rows, skipped = [], [], {}
    if os.path.exists(daily_path):
        with open(daily_path, newline="", encoding="utf-8") as fh:
            daily_rows = list(csv.DictReader(fh))
    if os.path.exists(options_path):
        with gzip.open(options_path, "rt", newline="", encoding="utf-8") as fh:
            option_rows = list(csv.DictReader(fh))
    if os.path.exists(skipped_path):
        with open(skipped_path, newline="", encoding="utf-8") as fh:
            skipped = {r["trade_date"]: r for r in csv.DictReader(fh)}
    done = {r["trade_date"] for r in daily_rows}

    probe.fetch("https://www.nseindia.com/", referer="https://www.nseindia.com/")  # session cookies
    processed, network_fails = 0, 0
    day = start
    while day <= end:
        if day.weekday() >= 5 or day.isoformat() in done:
            day += dt.timedelta(days=1)
            continue
        if processed >= max_sessions or network_fails >= MAX_NETWORK_FAILS:
            reason = "not attempted: run limit reached" if processed >= max_sessions \
                else "not attempted: circuit breaker (NSE blocking requests)"
            skipped[day.isoformat()] = {"trade_date": day.isoformat(), "reason": reason, "detail": ""}
            day += dt.timedelta(days=1)
            continue

        body, outcome, detail = fetch_bhavcopy(day)
        if outcome != "ok":
            network_fails = network_fails + 1 if outcome == "network" else 0
            skipped[day.isoformat()] = {"trade_date": day.isoformat(), "reason": outcome, "detail": detail}
            day += dt.timedelta(days=1)
            continue

        index_body, index_outcome, _ = _fetch_first(probe.urls_for(day)["index_close"])
        if index_body is None:
            network_fails = network_fails + 1 if index_outcome == "network" else 0
            skipped[day.isoformat()] = {"trade_date": day.isoformat(), "reason": "index snapshot unavailable", "detail": index_outcome}
            day += dt.timedelta(days=1)
            continue
        part_body, _, _ = _fetch_first(probe.urls_for(day)["participant_oi"])
        volt_body, _, _ = _fetch_first(probe.urls_for(day)["fovolt"])
        network_fails = 0
        try:
            options, daily, info = process_session(
                day, body, index_body.decode("utf-8-sig", errors="replace"),
                part_body.decode("utf-8-sig", errors="replace") if part_body else None,
                volt_body.decode("utf-8-sig", errors="replace") if volt_body else None)
        except Exception as err:
            skipped[day.isoformat()] = {"trade_date": day.isoformat(), "reason": "failed checks", "detail": str(err)}
            day += dt.timedelta(days=1)
            continue
        daily_rows.append({k: ("" if daily.get(k) is None else daily.get(k)) for k in DAILY_FIELDS}
                          | {"notes": "; ".join(info["notes"])})
        option_rows.extend(options)
        skipped.pop(day.isoformat(), None)
        processed += 1
        print(f"processed {day}: options={len(options)} CE={info['raw_CE']} PE={info['raw_PE']} notes={info['notes']}")
        day += dt.timedelta(days=1)

    write_outputs(out_dir, daily_rows, option_rows, skipped)


def write_outputs(out_dir, daily_rows, option_rows, skipped):
    with open(os.path.join(out_dir, "daily_summary.csv"), "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=DAILY_FIELDS + ["notes"])
        writer.writeheader()
        writer.writerows(sorted(daily_rows, key=lambda r: r["trade_date"]))
    with gzip.open(os.path.join(out_dir, "option_rows.csv.gz"), "wt", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=OPTION_FIELDS)
        writer.writeheader()
        writer.writerows(sorted(option_rows, key=lambda r: (r["trade_date"], r["expiry"], float(r["strike"]), r["opt_type"])))
    with open(os.path.join(out_dir, "skipped.csv"), "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["trade_date", "reason", "detail"])
        writer.writeheader()
        writer.writerows(sorted(skipped.values(), key=lambda r: r["trade_date"]))

    reasons = {}
    for r in skipped.values():
        reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    dates = sorted(r["trade_date"] for r in daily_rows)
    lines = ["# NSE backfill summary",
             f"Sessions in daily_summary.csv: {len(daily_rows)}",
             f"Option rows: {len(option_rows)}",
             f"Date range: {dates[0] if dates else 'none'} to {dates[-1] if dates else 'none'}",
             "Skipped dates by reason:"]
    lines += [f"- {k}: {v}" for k, v in sorted(reasons.items())] or ["- none"]
    text = "\n".join(lines) + "\n"
    with open(os.path.join(out_dir, "backfill_summary.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)
    print(text)


if __name__ == "__main__":
    start = _iso(os.environ["BACKFILL_START"])
    end = _iso(os.environ["BACKFILL_END"])
    if end < start:
        raise SystemExit("BACKFILL_END is before BACKFILL_START")
    run(start, end, os.environ.get("BACKFILL_OUT", "backfill_out"),
        int(os.environ.get("BACKFILL_MAX", "250")))
