# Stage 2 Report — NSE probe and historical backfill

## Result

Stage 2 tooling is implemented on the feature branch. It is not a production-ready trading model and it does not modify the Android application.

## Evidence available

The 27-Nov-2026 NSE artifact contains four reports: UDiFF F&O bhavcopy, participant-wise OI, index close and F&O volatility. The bhavcopy contains 2,134 NIFTY option rows: 1,059 CE and 1,075 PE. The NIFTY 50 close is 25,607.2 and India VIX close is 16.55.

The original Kotlin FOVOLT parser used exact header matching and returned no value because NSE appends formula descriptions to the column names. The candidate parser in `fixes/NseFovoltParserFix.kt` uses stable header prefixes. The raw file's NIFTY daily and annualised values are 0.00877871 and 0.16771696. This candidate has not been integrated into or compiled with the Android app.

## Defects addressed in the Stage 2 backfill

1. Missing OI, change-in-OI, volume, trade count and price values are rejected, not silently converted to zero.
2. Missing participant OI or FOVOLT rejects the entire session. Partial/degraded sessions are not accepted.
3. The archive retains all NIFTY CE/PE rows; no unapproved 0–60 day expiry or ±6% strike truncation is applied.
4. The backfill preserves raw OI, change-in-OI and volume. Lot-equivalent fields are candidates only.
5. Participant category values, TOTAL values and category-sum-minus-TOTAL differences are retained separately.
6. Legacy fallback failures are not reported as unpublished dates unless all fallback URLs return 404.
7. The live probe checks participant categories and required option-index OI columns, NIFTY OHLC and India VIX close, and both FOVOLT volatility values.

## Raw-unit conclusions remain open

One session is insufficient to establish the semantic unit of OI or volume. The 27-Nov-2026 sample has 1,711 of 1,774 non-zero OI values divisible by lot size 65, with 63 non-multiples. That pattern is suggestive, not proof. For volume, all 1,478 traded rows have raw volume at least equal to trade count, while none reaches trade count multiplied by 65; only 13 of 1,478 non-zero volume values are multiples of 65. This is diagnostic evidence only, not authoritative confirmation of the field definition.

Implementation therefore preserves `OpnIntrst`, `ChngInOpnIntrst` and `TtlTradgVol` as raw values. Turnover (`TtlTrfVal`) is omitted because its units remain unresolved. No unit conversion should be used in model scoring until multiple dates and authoritative field definitions are checked.

## Validation

- Local offline synthetic tests: passed.
- Local real 27-Nov-2026 fixture tests: passed; 2,134 rows retained (1,059 CE, 1,075 PE).
- GitHub Actions offline contract tests: passed on the Stage 2 feature branch.
- Multi-date unit verification: not completed.
- Multi-year backfill: not completed.
- Backtest/model comparison: not completed.
- Android/Kotlin integration build: not run; Android files were not changed.

## Next gates

1. Run the live probe from this repository and review all four reports.
2. Run a one-session backfill first; verify the output artifact before increasing the date range.
3. Collect multiple dates across expiry cycles and verify OI/volume units against NSE field definitions and cross-report reconciliation.
4. Check holidays, historical report availability and 404 behaviour across the requested date range.
5. Backfill history in chunks of no more than 250 accepted sessions per workflow run; download artifacts before expiry.
6. Only after data semantics and history are validated should the project proceed to backtesting and model comparison.
7. Integrate the Kotlin FOVOLT candidate only after a separate review and Android build approval.

This is research tooling, not financial advice.
