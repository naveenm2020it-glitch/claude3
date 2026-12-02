---
name: nifty-app
description: Nifty App project: native Android (Kotlin, Compose, Room) NIFTY 50 next-day S1/S2/R1/R2 seller-footprint research app; stack, workflow, screens, rules
aliases: [Nifty App, NIFTY seller footprint app, seller footprint research engine]
---

- building "Nifty App": native Android app in Kotlin, Jetpack Compose, Room/SQLite, local-only, real installable APK, GitHub Actions APK build workflow, GitHub-ready
- purpose: next-day intraday NIFTY 50 support/resistance research from potential option-seller footprints; outputs exactly four zones S1, S2, R1, R2 (compact, generally 10-20 pts, max 20); mark insufficient evidence honestly, no fabricated/demo data, no forced levels
- data: free public NSE reports only (no paid/broker APIs, cloud, subscriptions); 30-trading-session backfill, exchange-calendar-aware; 3/5/10/20/30-session windows; scheduler retries 4 PM to 8 PM IST with 8 PM hard cutoff, catch-up on reopen, downloads only and never auto-creates forecasts
- workflow: pick target date, auto-resolve nearest expiry (manually changeable), Download Reports, Start Analysis, forecast saved permanently; downloading never triggers analysis
- UI: Apple-inspired blue/white theme plus dark mode, no purple/violet, green support, red resistance, blue spot; six screens: Forecast, Seller Footprint Research, Forecast History, Data Management, Research Methodology, Settings
- storage: forecasts, evidence, scores, methodology version, outcomes, performance are permanent; raw reports deletable without deleting them
- also supplied a desktop Python/PySide6 spec for the same engine; experimental score weights there: OI concentration 20, OI change 20, premium behaviour 15, volume 10, 3-5 session persistence 15, 10-30 session persistence 10, spot interaction 10
- dev rules: never remove features without approval, build and test after major changes, never claim an APK build succeeded unless verified
- 2026-12-02 request: user has no coding knowledge, so every step must be doable by pressing buttons and picking a date and expiry
- no pivot points or standard/default formulas; levels must be derived from the NSE data itself
- model selection and backtesting are fully autonomous: start with one model, measure it, try others, keep the best by backtest; user does not choose models or run backtests
- expiry-day example: if the selected trade date (e.g. 1 Dec) is an expiry day, levels are generated for the next trading day
- deliverable: all source and project files packaged as one ZIP, complete and ready for GitHub Actions with configuration and workflow files; user reviews only the final version
- Stage 1 scope: inspect only the NSE download code in the user's uploaded existing repo (claude-main.zip), test it before reuse, do not modify the existing project or its unrelated functionality, deliver a ZIP with a report of implementation, tests, download/validation results, backtest results where completed, and limitations
