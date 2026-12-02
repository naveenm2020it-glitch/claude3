#!/usr/bin/env python3
"""Live NSE archive probe.

Downloads the same report types the existing app uses (same URLs, same fallback
order, same browser headers), validates each file, and writes probe/summary.md.
Uses only the Python standard library. Run by the GitHub Actions workflow
'NSE Live Probe'; can also be run locally with: python3 scripts/nse_probe.py
"""
import csv
import datetime as dt
import http.cookiejar
import io
import os
import time
import urllib.error
import urllib.request
import zipfile

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
OUT = "probe"
PAUSE_SECONDS = 2  # polite gap between requests

_jar = http.cookiejar.CookieJar()
_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_jar))


def fetch(url, referer="https://www.nseindia.com/all-reports"):
    """Returns (status, body_bytes, note). Status 0 means a network error."""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9", "Referer": referer})
    try:
        with _opener.open(req, timeout=40) as resp:
            return resp.status, resp.read(), ""
    except urllib.error.HTTPError as err:
        return err.code, b"", f"HTTP {err.code}"
    except Exception as err:  # DNS, TLS, timeout
        return 0, b"", str(err)[:120]


def urls_for(d):
    ymd, dmy = d.strftime("%Y%m%d"), d.strftime("%d%m%Y")
    ddmmmyyyy = d.strftime("%d%b%Y").upper()
    yyyy, mmm = d.strftime("%Y"), d.strftime("%b").upper()
    return {
        "bhavcopy": [
            f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip",
            f"https://archives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip",
            f"https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{yyyy}/{mmm}/fo{ddmmmyyyy}bhav.csv.zip",
        ],
        "participant_oi": [
            f"https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{dmy}.csv",
            f"https://archives.nseindia.com/content/nsccl/fao_participant_oi_{dmy}.csv",
        ],
        "index_close": [
            f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{dmy}.csv",
            f"https://archives.nseindia.com/content/indices/ind_close_all_{dmy}.csv",
        ],
        "fovolt": [
            f"https://nsearchives.nseindia.com/archives/nsccl/volt/FOVOLT_{dmy}.csv",
            f"https://archives.nseindia.com/archives/nsccl/volt/FOVOLT_{dmy}.csv",
        ],
    }


def _rows(text):
    return list(csv.reader(io.StringIO(text)))


def _col(header_map, row, name):
    pos = header_map.get(name)
    return row[pos].strip() if pos is not None and pos < len(row) else ""


def validate_bhavcopy(body):
    """Returns (ok, note). Accepts UDiFF (2024 onward) or legacy layouts."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile:
        return False, "not a ZIP archive"
    csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
    if not csv_names:
        return False, "ZIP contains no CSV"
    rows = _rows(zf.read(csv_names[0]).decode("utf-8-sig", errors="replace"))
    if len(rows) < 2:
        return False, "CSV has no data rows"
    head = [h.strip().upper() for h in rows[0]]
    hm = {h: i for i, h in enumerate(head)}
    if "TCKRSYMB" in hm and "STRKPRIC" in hm:
        opts = [r for r in rows[1:]
                if _col(hm, r, "TCKRSYMB") == "NIFTY"
                and _col(hm, r, "FININSTRMTP") in ("IDO", "OPTIDX")
                and _col(hm, r, "OPTNTP") in ("CE", "PE")]
        lot = _col(hm, opts[0], "NEWBRDLOTQTY") if opts else "n/a"
        dates = sorted({_col(hm, r, "TRADDT") for r in opts})
        return bool(opts), (f"UDiFF; file={csv_names[0]}; NIFTY option rows={len(opts)}; "
                            f"trade dates={dates[:2]}; lot size in file={lot}")
    if "SYMBOL" in hm and "STRIKE_PR" in hm:
        opts = [r for r in rows[1:]
                if _col(hm, r, "SYMBOL") == "NIFTY"
                and _col(hm, r, "INSTRUMENT") == "OPTIDX"
                and _col(hm, r, "OPTION_TYP") in ("CE", "PE")]
        return bool(opts), f"legacy; NIFTY option rows={len(opts)}; no lot size in file"
    return False, f"unrecognised headers: {', '.join(rows[0][:8])}"


def validate_participant(body):
    text = body.decode("utf-8-sig", errors="replace")
    rows = _rows(text)
    hdr = next((i for i, r in enumerate(rows) if any("CLIENT TYPE" in c.upper() for c in r)), None)
    if hdr is None:
        return False, "no 'Client Type' header row"
    types = [r[0].strip() for r in rows[hdr + 1:] if r and r[0].strip()]
    return True, f"header row {hdr + 1}; client types={types[:6]}"


def validate_index(body):
    rows = _rows(body.decode("utf-8-sig", errors="replace"))
    if not rows:
        return False, "empty file"
    hm = {h.strip().upper(): i for i, h in enumerate(rows[0])}
    nifty = next((r for r in rows[1:] if _col(hm, r, "INDEX NAME").upper() in ("NIFTY 50", "CNX NIFTY")), None)
    vix = any(_col(hm, r, "INDEX NAME").upper() == "INDIA VIX" for r in rows[1:])
    if nifty is None:
        return False, "Nifty 50 row not found"
    return True, (f"Nifty 50 close={_col(hm, nifty, 'CLOSING INDEX VALUE')}; "
                  f"India VIX row present={vix}")


def validate_fovolt(body):
    """Checks the columns the app uses (daily volatility E, annualised F), matched by
    prefix because NSE's header text includes formula notes."""
    rows = _rows(body.decode("utf-8-sig", errors="replace"))
    if len(rows) < 2:
        return False, "no data rows"
    head = [h.strip().upper() for h in rows[0]]

    def col(prefix):
        return next((i for i, h in enumerate(head) if h.startswith(prefix)), None)

    sym = col("SYMBOL")
    daily = col("CURRENT DAY UNDERLYING DAILY VOLATILITY")
    ann = col("UNDERLYING ANNUALISED VOLATILITY")
    if sym is None or daily is None:
        return False, "volatility columns not found"
    nifty = next((r for r in rows[1:] if len(r) > max(sym, daily) and r[sym].strip() == "NIFTY"), None)
    if nifty is None:
        return False, "NIFTY row not found"
    try:
        value = float(nifty[daily])
    except ValueError:
        return False, "daily volatility is not a number"
    if value <= 0:
        return False, "daily volatility is not positive"
    annual = nifty[ann].strip() if ann is not None and ann < len(nifty) else "n/a"
    return True, f"NIFTY daily volatility={value}; annualised={annual}"


VALIDATORS = {"bhavcopy": validate_bhavcopy, "participant_oi": validate_participant,
              "index_close": validate_index, "fovolt": validate_fovolt}
EXTENSIONS = {"bhavcopy": "zip", "participant_oi": "csv", "index_close": "csv", "fovolt": "csv"}


def default_dates():
    """Last five weekdays before today (UTC). NSE holidays will show as 'not found'."""
    out, d = [], dt.date.today()
    while len(out) < 5:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return out


def main():
    raw = os.environ.get("PROBE_DATES", "").split()
    dates = [dt.date.fromisoformat(x) for x in raw] or default_dates()
    os.makedirs(OUT, exist_ok=True)
    fetch("https://www.nseindia.com/", referer="https://www.nseindia.com/")  # session cookies, as the app does

    lines = [
        "# NSE live probe results",
        f"Run at {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC. Dates tested: "
        + ", ".join(d.isoformat() for d in dates),
        "",
        "| Date | Report | Result | URL used | Bytes | Validation note |",
        "|---|---|---|---|---|---|",
    ]
    for d in dates:
        day_dir = os.path.join(OUT, d.isoformat())
        os.makedirs(day_dir, exist_ok=True)
        for name, candidates in urls_for(d).items():
            status_text, used, size, note, ok = "Not downloaded", "-", 0, "", False
            for url in candidates:
                status, body, err = fetch(url)
                time.sleep(PAUSE_SECONDS)
                if status == 200 and body and not body.lstrip().startswith(b"<"):
                    used, size = url.split("//")[1].split("/")[0], len(body)
                    with open(os.path.join(day_dir, f"{name}.{EXTENSIONS[name]}"), "wb") as fh:
                        fh.write(body)
                    ok, note = VALIDATORS[name](body)
                    status_text = "Valid" if ok else "Downloaded, failed validation"
                    break
                status_text = f"Failed ({err or 'empty or HTML payload'})"
            lines.append(f"| {d} | {name} | {status_text} | {used} | {size} | {note} |")

    text = "\n".join(lines) + "\n"
    with open(os.path.join(OUT, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(text)
    print(text)


if __name__ == "__main__":
    main()
