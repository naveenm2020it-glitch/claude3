# Stage 2 — NSE data validation and backfill

Stage 2 prepares a validated NIFTY EOD option dataset for later backtesting. It does not calculate trading levels, place orders, or modify the Android application.

## Repository contents

- `scripts/nse_probe.py` — checks availability and required content of the four NSE reports.
- `scripts/nse_backfill.py` — downloads complete NIFTY CE/PE option rows and daily context from UDiFF reports.
- `.github/workflows/nse-live-probe.yml` — manually triggered live report check.
- `.github/workflows/nse-backfill.yml` — manually triggered historical download, with offline tests first.
- `.github/workflows/stage2-validation.yml` — offline CI on the Stage 2 branch and pull requests.
- `validation/test_stage2_contracts.py` — portable synthetic tests; no network or external files needed.
- `fixes/NseFovoltParserFix.kt` — candidate parser change only; not integrated into the Android app.
- `REPORT_STAGE2.md` — findings, evidence and remaining gates.

## First: run offline validation

The Stage 2 CI workflow runs automatically on pushes to `stage/**` and pull requests. To run locally:

```bash
python -m py_compile scripts/nse_probe.py scripts/nse_backfill.py validation/test_stage2_contracts.py
python validation/test_stage2_contracts.py
```

## Run a live NSE report check

1. Open **Actions → NSE Live Probe → Run workflow**.
2. Enter one or more dates in `YYYY-MM-DD` format, separated by spaces; leave blank to check the last five weekdays.
3. Inspect the summary and download the diagnostic artifact, including when validation fails.

A report is accepted only when its required content is present. A successful HTTP download alone is not a valid result.

## Start with a small backfill

1. Open **Actions → NSE Backfill → Run workflow**.
2. Start with a short date range, for example `2026-11-27` to `2026-11-27`.
3. Keep `max_sessions` small (for example 5) for the first live run.
4. Review `backfill_summary.md`, `daily_summary.csv`, `option_rows.csv.gz` and `skipped.csv` in the artifact before requesting a larger range.

Each accepted session requires UDiFF bhavcopy, index snapshot (NIFTY 50 and India VIX), participant OI and FOVOLT. Missing or malformed required input rejects the entire session; partial/degraded sessions are not accepted.

## Data rules and limitations

- All NIFTY CE and PE rows are retained separately. No expiry-window or strike-distance filter is applied to the raw archive.
- Raw OI, change-in-OI and volume are preserved. Lot-equivalent values are diagnostic candidates only; their units are not confirmed by a single session.
- Turnover is omitted until its units are verified.
- Participant category values, the reported TOTAL row and category-minus-total differences are kept separately.
- Legacy bhavcopy layouts are skipped until their field semantics and units are independently validated.
- The current evidence covers one real NSE session plus offline synthetic tests. It is not a validated multi-year history and does not establish model performance.
- GitHub-hosted workflow artifacts expire. Download and retain each accepted backfill artifact before its 90-day expiry. New workflow runs start on fresh runners and do not automatically resume from earlier artifacts.
- Do not commit full historical downloads to the repository. Check NSE website terms and use polite request spacing.

This is research tooling, not financial advice.
