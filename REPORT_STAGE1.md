# Stage 1 Report: NSE Downloader Inspection and Validation

## 1. Status at a glance

| Requirement | Status |
|---|---|
| Inspect the existing downloader (scope limited to NSE download code) | Done |
| Test the existing downloader before reuse | Done for parsing, storage and calendar code (compiled and run). Live NSE download **not** tested (see 3.3). |
| Verify files can be extracted, parsed and used | Done against synthetic files shaped like NSE's. Real NSE files not yet checked. |
| Download historical NSE reports | **Not done.** NSE hosts do not resolve from the build sandbox. |
| Backtest and compare models | **Not done.** No real historical data available here. No results are reported. |
| Complete ZIP with source and project files | Done, but this package is a validation kit and live probe, not the final downloader or app. |
| Existing project left unmodified | Done. The project was only read and compiled from a copy. |

## 2. What the existing downloader does

The downloader spans five files, all under `app/src/main/java/com/nifty/sellerfootprint/data/`:

- **NseNetworkClient.kt** (OkHttp): visits `www.nseindia.com` once to collect cookies, then fetches each report from `nsearchives.nseindia.com`, falling back to `archives.nseindia.com`, and for the bhavcopy to a legacy path.
- **NseReportParsers.kt**: extracts the CSV from ZIP files, rejects HTML error pages, and parses the bhavcopy (new UDiFF layout and legacy layout), participant-wise open interest, the index snapshot, and the F&O volatility file.
- **NseDataRepository.kt**: builds the 22-session window. It fetches the target session first, then walks back through up to 34 candidate weekdays until it has 21 prior sessions.
- **TempStorageManager.kt**: caches each downloaded file in app cache, under `nse_temp_reports/<date>/`.
- **TradingCalendarEngine.kt**: validates dates (weekends, future dates, and a hard-coded holiday list) and generates candidate dates.

## 3. Test results

### 3.1 Method

The project's own test report says live NSE access was offline in its sandbox, that its JUnit tests were written and audited, and that no Kotlin compiler was installed there, so those tests were not executed in that environment. Here I compiled the project's real parser, storage, calendar and model files, unchanged, with Kotlin 2.0.21 on JDK 21, and ran them through a harness (`validation/Validation.kt`) using synthetic fixtures. The fixtures follow the column names the code expects and the project's test fixtures. They are not real NSE files.

### 3.2 Results

Command: `validation/run_validation.sh`. Full output: `validation/results/run.log`.

| Group | What was checked | Result |
|---|---|---|
| A | ZIP extraction: valid, no CSV, empty CSV, HTML payload | 4 / 4 pass |
| B | UDiFF bhavcopy: BOM stripping, NIFTY option filter, trade-date match, expiry parsing, lot conversion (650,000 units / 65 = 10,000 lots), HTML and unknown-schema rejection | 8 / 8 pass |
| C | Legacy bhavcopy layout: parsing, lot size, underlying price | 3 / 3 pass |
| D | Participant-wise OI: title line skipped, client-type rows | 2 / 2 pass |
| E | Index snapshot: Nifty 50 OHLC, India VIX, rejection of HTML | 2 / 2 pass |
| F | F&O volatility: NIFTY row (self-consistent fixture only) | 1 / 1 pass |
| G | Date parsing: four formats, quotes, day-first ambiguity, garbage input | 6 / 6 pass |
| H | CSV splitting with quoted commas | 1 / 1 pass |
| I | Temp storage: round trip, selective delete, cache behaviour with a bad file | 2 / 2 pass, 1 finding (see 4.1) |
| J | Calendar: weekend, listed holiday, normal weekday, future date, candidate generation, 2027 holiday | 5 / 5 pass, 1 finding (see 4.3) |
| **Total** | | **34 passed, 0 failed, 2 findings** |

One fixture was wrong on the first run (a four-column volatility row, which the parser correctly skipped). I fixed the fixture, not the code.

### 3.3 Live NSE probe: not yet run

Here, DNS for `nsearchives.nseindia.com`, `archives.nseindia.com` and `www.nseindia.com` fails, so nothing could be downloaded. The probe script (`scripts/nse_probe.py`) and its GitHub Actions workflow (`.github/workflows/nse-live-probe.yml`) are written to run on GitHub's servers, which may be able to reach NSE. The probe uses the same URLs, fallback order and browser headers as the app. Its validators were tested on synthetic files, and an offline run recorded every failure without crashing. **Live validation is the most important outstanding step.**

## 4. Defects and risks

Items marked *confirmed* were reproduced by the harness. Items marked *static review* were found by reading the code, because the network and repository code could not be compiled here (OkHttp and kotlinx-coroutines are not available offline).

1. **Cache trusts bad files (confirmed).** `NseDataRepository` saves the bhavcopy before parsing it, and `TempStorageManager` treats any non-empty file as valid. If NSE changes a layout, the unparseable file stays cached, and later runs skip the download until the user deletes temporary files.
2. **Legacy lot size is hard-coded to 65 (static review, confirmed in code).** The legacy path sets the lot size to 65 and treats the legacy open-interest field as raw units. NIFTY's contract lot size has changed over time, so 65 is wrong for older periods. I could not verify the legacy open-interest units against a real file. This is a priority to check on the first live probe.
3. **Holiday list ends in 2026 (confirmed).** A weekday holiday in 2027 is accepted as a trading day. Downloads for such dates fail with 404, and the app's error message does not say why.
4. **No throttling or retries (static review).** The repository makes about four requests per session, with no delay and no retry, so a 22-session run is roughly 88 requests back to back. NSE may rate-limit or block this pattern. Failed lookups are not remembered, so they are retried on every run.
5. **Storage in app cache (static review).** Reports sit in the app's private cache, which Android may clear, and the user cannot see or download them. This does not meet the requirement that reports be stored on the device and downloadable by the user.
6. **History too short for backtesting (static review).** The repository fetches 22 sessions per run. Backtesting needs a long history, so a separate backfill process is needed.
7. **Participant-OI and volatility headers unverified.** The parsers expect specific header text. Only synthetic files have been checked.

## 5. Reuse decision

- **Reuse unchanged** (verified by compilation and tests): ZIP extraction, UDiFF bhavcopy parsing, participant-OI and index parsing, date parsing, CSV splitting, and the calendar's date validation.
- **Reuse with changes** (planned for the new downloader): the network client gets throttling, retries with backoff and a negative cache; the repository validates a file before caching it; storage moves to user-visible app files, with a user delete action; the holiday list is extended or replaced with an NSE holiday source.
- **Most reliable method, provisional.** The existing approach (NSE's UDiFF bhavcopy from `nsearchives.nseindia.com`, with `archives.nseindia.com` and the legacy path as fallbacks) is the most sensible option on the evidence available. The live probe must confirm it before this is final.
- **The existing project is not modified.** The new downloader will be a separate module.

## 6. Backtesting and model comparison

Not performed. Backtesting needs several years of real NSE data, which this environment cannot download. The Stage 1 package therefore reports no backtest results and no model rankings. The backtest harness belongs in the next stage, after the live probe has confirmed the formats.

## 7. Outstanding requirements and next steps

1. Run the **NSE Live Probe** workflow on GitHub for at least three recent trading dates, and share the summary. This tests reachability, file formats and the legacy open-interest question.
2. Based on the probe results, build the new downloader in a separate module, with the fixes in section 4.
3. Build a backfill for several years of history, then the backtest and model comparison, with a results report.
4. Build the APK through GitHub Actions only, as specified.
5. Check NSE's website terms of use for automated downloading before running at scale.

The analysis is research support, not financial advice.
