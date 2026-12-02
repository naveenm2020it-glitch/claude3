# Stage 2 Report: Live Data Verification and Backfill Tooling

## 1. Workflow artifact verification

I unpacked `nse-live-probe-results.zip` and checked each claim against the files.

| Claim | Verified? | Evidence |
|---|---|---|
| Four NSE reports for 27 Nov 2026 present | Yes | `bhavcopy.zip`, `participant_oi.csv`, `index_close.csv`, `fovolt.csv`, `summary.md` |
| Bhavcopy contains 2,134 NIFTY option records | Yes | Existing project's parser: 2,134 records |
| 1,059 CE and 1,075 PE | Yes | Existing project's parser: CE 1,059, PE 1,075 |
| Participant OI, index close and FOVOLT "Passed" | **Partly.** The downloads succeeded. The probe's FOVOLT check was too weak. The app's own parser returns no volatility value from this file (see 3.1). | `livecheck_original_parsers.log` |
| Workflow "successful" | Inferred, not directly seen. The artifact upload step only runs after the probe step succeeds, so the artifact's presence implies the probe step passed. Please confirm the green status on the run page. | Workflow file design |

The probe summary reports the date as 27 Nov 2026, which is a Friday. The bhavcopy's trade date and the index file's date both match it.

## 2. Real-data validation

I ran the project's own parser code, unchanged, against the real files. Results are in `validation/livecheck_original_parsers.log`.

| Check | Result | Status |
|---|---|---|
| Bhavcopy extraction and parsing | 2,134 records, CE 1,059, PE 1,075, lot size 65 in file | Pass |
| Underlying price in bhavcopy vs index close | Both 25,607.2 | Pass |
| Participant-wise OI | 5 rows (Client, DII, FII, Pro, TOTAL); the TOTAL row must be excluded downstream | Pass |
| Index snapshot | Nifty 50 close 25,607.2; India VIX 16.55 | Pass |
| FOVOLT with the existing parser | Returns no value | **Fail (defect, fixed; see 3.1)** |
| Expiries in the file | 18 distinct, from 1 Dec 2026 to 24 Jun 2031. The nearest expiry after 27 Nov is **1 Dec 2026**, which is the expiry in your example. | Information |

## 3. Defects found, and what changed

Nothing in your existing project was modified. Each fix is in the new kit and needs to be carried into the new downloader module.

### 3.1 FOVOLT parser returns nothing (fixed)

The existing parser looks up exact header text. NSE's current headers contain formula notes, such as "Current Day Underlying Daily Volatility (E) = Sqrt (...)", so the lookup misses and the parser returns null for every real file. The fix (`fixes/NseFovoltParserFix.kt`) matches the stable part of each header. On 27 Nov 2026 it returns daily volatility 0.00877871 and annualised 0.16771696. Both match an independent read of the raw column (`validation/fovolt_fix_check.log`: all checks pass).

### 3.2 Probe overclaimed FOVOLT (fixed)

The probe's FOVOLT check only confirmed that a NIFTY row existed, so it marked a file "Valid" that the app could not use. The probe now checks the volatility columns itself. On the real file the old check and the new check disagree, as shown in the probe-test output (old: "Valid"; new: returns the values).

### 3.3 Traded volume is in contracts, not units (existing project is wrong by 65x)

The existing project divides `TtlTradgVol` by the lot size, which treats it as units. The file says otherwise:
- Every traded row has volume at least equal to its trade count (1,478 of 1,478). In units, volume would have to be at least 65 times the trade count, which fails for every row.
- Only 13 of 1,478 traded rows are multiples of 65.

So volume is in lots (contracts). Dividing by 65 understates volume by a factor of 65. The existing project's legacy path treats its volume field the other way round, so the two layouts disagree. The new backfill stores volume as the raw contract count. Evidence: `validation/units_check.log`.

### 3.4 Turnover units cannot be determined (excluded)

Turnover (`TtlTrfVal`) does not follow a simple volume × price relationship in this file. The ratio to volume × close has a median of about 5,975, and the 10th to 90th percentile spans roughly 856 to 424,278. For one 24100 PE the implied value is about 1.76 × 10¹¹, which is not a plausible premium turnover. The backfill excludes turnover entirely. **Do not use the existing project's turnover-based features until the units are confirmed.**

### 3.5 Open interest: units confirmed, with 6 flagged rows

Open interest (`OpnIntrst`) is in underlying units: 1,711 of 1,774 non-zero values are multiples of the lot size of 65. This is far more than chance would give. The remaining 63 values, concentrated in far-dated expiries (30 of them on 29 Dec 2026), are not multiples. The backfill keeps the raw units and sets `oi_flag = 1` on those rows. Within the 60-day window the backfill keeps, 6 of 732 rows are flagged. The backtest must decide how to treat them, and should report results with and without them.

### 3.6 Carried over from Stage 1 (still open in the existing project)

- Cache trusts unparseable files (confirmed in Stage 1). The backfill does not use the cache, so it is not affected.
- Holiday list ends in 2026 (confirmed). The backfill uses the exchange's 404 response instead of a holiday list, which is safer, but that behaviour is not yet confirmed live (see section 5).
- Legacy bhavcopy layout is unverified (hard-coded lot size 65). The backfill skips legacy sessions and records them, rather than guessing.
- No throttling or retries in the existing downloader. The backfill adds both, plus a circuit breaker.

## 4. Backfill tooling (`scripts/nse_backfill.py`)

The backfill runs on GitHub Actions, where the probe showed NSE is reachable. For each weekday in a date range it downloads the bhavcopy, index snapshot, participant OI and FOVOLT, and writes compact tables:

- `option_rows.csv.gz`: NIFTY CE and PE rows with 0 to 60 days to expiry and strikes within 6% of spot. Columns include raw open-interest units, lot-based open interest, the flag, change in open interest, contract volume and trade count.
- `daily_summary.csv`: one row per session, with index OHLC, VIX, FOVOLT volatility and participant OI.
- `skipped.csv`: every date not processed, with the reason.
- `backfill_summary.md`: counts.

Design rules:
- A weekday returning 404 on every URL is recorded as "not published" (holiday, weekend, or not yet out), not as an error.
- Legacy (pre-UDiFF) sessions are recorded as "legacy_layout" and not processed, because their units are unverified.
- Any unexpected column, missing lot size, index date mismatch, or spot mismatch between the index and the bhavcopy rejects that session with the reason.
- Requests are spaced 2 seconds apart, with retries and backoff.
- A circuit breaker stops the run after 8 consecutive network failures, so the run does not keep hitting a server that is blocking it.
- Resumable: sessions already in `daily_summary.csv` are not downloaded again.

### Tests (`validation/backfill_test.log`)

All checks pass (exit code 0). They cover:
- Per-session processing on the real 27 Nov 2026 files: raw CE and PE counts, index close, VIX, FOVOLT values, participant values, expiry window, strike band, lot size, an independent recalculation of one row's open interest in lots, volume equal to the raw contract count, no turnover field, and the flag count against an independent count.
- Rejection of a wrong trade date and of a spot mismatch between index and bhavcopy.
- A full run over 23 Nov to 4 Dec 2026, with real bytes for 27 Nov and 404 for every other date: one session processed, nine recorded as not published.
- Resume: the processed session is not duplicated and its bhavcopy is not requested again.
- Simulated blocking: exactly 8 network failures are recorded, then the circuit breaker stops the run and the remaining 2 dates are marked not attempted.

These tests use one real day and simulated responses for the rest. They do not prove the 404 behaviour, the historical availability of each report, or NSE's rate limits over a long run.

## 5. Not verified, and why

1. **Live holiday behaviour.** The backfill assumes NSE returns 404 for non-trading weekdays. The probe has not yet tested a known holiday.
2. **Historical availability.** Participant OI and FOVOLT may not exist for older dates. The backfill records missing files as blanks and notes them. The first real run will show the pattern.
3. **Legacy layout.** Sessions before the UDiFF switch are skipped. Whether they can be used depends on verifying the legacy units against a real file.
4. **Rate limits over long runs.** NSE may block a longer run even with throttling. The circuit breaker limits the damage, but the first real run will show whether it is needed.
5. **Backtesting.** Not performed. It needs history, which requires the backfill to run first.
6. **Android build.** Not performed.

## 6. Next steps

1. Run the **NSE Backfill** workflow for a small test range first, for example 1 Oct to 1 Dec 2026. This confirms the workflow, the holiday handling and the output files.
2. If the test run looks right, run it for larger ranges, up to 250 sessions per run, starting from 8 Jul 2024 (the UDiFF switch). Legacy dates before that are skipped and recorded.
3. Upload each artifact to the chat. I will merge the runs, check them, and build the backtest and model comparison, then report the results.
4. Carry the FOVOLT fix, the volume rule and the exclusion of turnover into the new downloader module.

This is research support, not financial advice.
