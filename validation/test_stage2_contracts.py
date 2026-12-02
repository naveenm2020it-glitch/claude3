#!/usr/bin/env python3
"""Portable offline contract tests for the Stage 2 NSE parsers."""
import csv
import datetime as dt
import io
import os
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import nse_backfill as bf
import nse_probe as probe

DAY = dt.date(2026, 11, 27)

def csv_text(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue()

def make_bhav(missing_oi=False):
    headers = bf.REQUIRED_BHAV + ["FININSTRMACTLXPRYDT"]
    rows = []
    for typ, strike, expiry in [("CE", "30000", "2027-12-30"), ("PE", "20000", "2028-12-28")]:
        values = {
            "TRADDT": "2026-11-27", "TCKRSYMB": "NIFTY", "FININSTRMTP": "IDO", "OPTNTP": typ,
            "STRKPRIC": strike, "OPNPRIC": "100", "HGHPRIC": "110", "LWPRIC": "90",
            "CLSPRIC": "105", "PRVSCLSGPRIC": "102", "STTLMPRIC": "104",
            "UNDRLYGPRIC": "25607.2", "OPNINTRST": "" if missing_oi else "130",
            "CHNGINOPNINTRST": "-5", "TTLTRADGVOL": "12", "TTLNBOFTXSEXCTD": "8",
            "NEWBRDLOTQTY": "65", "FININSTRMACTLXPRYDT": expiry
        }
        rows.append([values.get(h, "0") for h in headers])
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bhav.csv", csv_text([headers] + rows))
    return raw.getvalue()

def make_index():
    return csv_text([
        ["Index Name", "Index Date", "Open Index Value", "High Index Value", "Low Index Value", "Closing Index Value"],
        ["Nifty 50", "27-11-2026", "25800", "25900", "25500", "25607.2"],
        ["India VIX", "27-11-2026", "15", "17", "14", "16.55"]
    ])

def make_participant():
    header = ["Client Type"] + bf.PARTICIPANT_FIELDS
    rows = [header]
    for typ in bf.PARTICIPANT_TYPES + ["TOTAL"]:
        rows.append([typ] + ["100" if typ != "TOTAL" else "400"] * 4)
    return csv_text(rows)

def make_fovolt():
    return csv_text([
        ["Symbol", "Current Day Underlying Daily Volatility = formula", "Underlying Annualised Volatility = formula"],
        ["NIFTY", "0.008", "0.16"]
    ])

def check(name, fn):
    try:
        fn()
        print("PASS", name)
    except Exception as exc:
        print("FAIL", name, str(exc))
        raise

def test_all():
    options, raw = bf.parse_bhavcopy(make_bhav(), DAY, 25607.2)
    assert len(options) == 2 and raw["CE"] == 1 and raw["PE"] == 1
    assert {r["opt_type"] for r in options} == {"CE", "PE"}
    assert max(r["strike"] for r in options) > 25607.2 * 1.06
    assert max(dt.date.fromisoformat(r["expiry"]) for r in options) > DAY + dt.timedelta(days=60)
    assert all(r["oi_raw"] == 130 and r["volume_raw"] == 12 for r in options)
    assert all(r["oi_lot_equivalent_candidate"] == 2 for r in options)
    try:
        bf.parse_bhavcopy(make_bhav(missing_oi=True), DAY, 25607.2)
    except ValueError:
        pass
    else:
        raise AssertionError("missing OI was not rejected")
    index = bf.parse_index(make_index(), DAY)
    assert index["idx_close"] == 25607.2 and index["vix_close"] == 16.55
    part = bf.parse_participant(make_participant())
    assert part["client_option_index_call_long"] == 100
    assert part["total_option_index_call_long"] == 400
    assert part["option_index_call_long_sum_minus_total"] == 0
    assert bf.parse_fovolt(make_fovolt()) == (0.008, 0.16)
    assert probe.validate_bhavcopy(make_bhav())[0]
    assert probe.validate_index(make_index().encode())[0]
    assert probe.validate_participant(make_participant().encode())[0]
    assert probe.validate_fovolt(make_fovolt().encode())[0]
    assert not probe.validate_fovolt(csv_text([["Symbol", "Current Day Underlying Daily Volatility = formula"], ["NIFTY", "0.008"]]).encode())[0]
    assert not probe.validate_participant(csv_text([["Client Type"] + bf.PARTICIPANT_FIELDS, ["Client"] + ["1"] * 4]).encode())[0]
    bf.process_session(DAY, make_bhav(), make_index(), make_participant(), make_fovolt())
    for missing_part, missing_volt in [(None, make_fovolt()), (make_participant(), None)]:
        try:
            bf.process_session(DAY, make_bhav(), make_index(), missing_part, missing_volt)
        except ValueError:
            pass
        else:
            raise AssertionError("incomplete session was accepted")

if __name__ == "__main__":
    check("raw CE/PE rows retained without expiry or strike truncation; missing inputs fail closed", test_all)
    print("RESULT: ALL PASSED")
