# Stage 2 Package: Verified Data Pipeline

Start with `REPORT_STAGE2.md`. It explains what was checked against the real NSE files, what was wrong, and what changed.

## What is inside

| Path | What it is for |
|---|---|
| `REPORT_STAGE2.md` | Full Stage 2 report |
| `scripts/nse_probe.py` | Updated probe. Its FOVOLT check now confirms the values the app needs |
| `scripts/nse_backfill.py` | Historical backfill that writes compact tables for backtesting |
| `.github/workflows/nse-live-probe.yml` | Probe workflow (unchanged from Stage 1) |
| `.github/workflows/nse-backfill.yml` | Backfill workflow, started from the Actions tab |
| `fixes/NseFovoltParserFix.kt` | Corrected volatility parser. Goes into the new downloader module, not the existing project |
| `validation/` | Test scripts and their logs |
| `samples/` | Example outputs built from the real 27 Nov 2026 files |
| `live-results/summary.md` | Your probe summary, kept for reference |

## Step 1: Add the new files to your repository

Only add or replace the files in this package. Do not change anything else in your repository.

1. Open your repository on GitHub and click **Add file** → **Upload files**.
2. Drag in the `scripts` and `.github` folders from this package, keeping their structure.
3. If `.github` does not upload (macOS sometimes hides it), create the files by hand: **Add file** → **Create new file**, type the full path such as `.github/workflows/nse-backfill.yml`, and paste the contents.
4. Replace `scripts/nse_probe.py` with the new version. The backfill uses it.
5. Click **Commit changes**.

## Step 2: Run a small test first

1. Click the **Actions** tab, then **NSE Backfill** on the left, then **Run workflow**.
2. Enter a short range, for example `start` = `2026-10-01` and `end` = `2026-12-01`.
3. Leave **max_sessions** at 250.
4. Click **Run workflow**. The run takes as long as NSE's responses take. The summary shows the result when it finishes.
5. When it finishes, open the run. The **Summary** page shows how many sessions were processed and why any dates were skipped.

## Step 3: Run the full history

Run the workflow for these ranges, one run each, waiting for each to finish:

1. `2024-07-08` to `2025-06-30`
2. `2025-07-01` to `2026-06-30`
3. `2026-07-01` to `2026-12-01`

Dates before 8 July 2024 use an older file layout that is not yet verified, so they are skipped and listed in the output, not guessed at.

## Step 4: Send the results to me

1. Open each finished run and scroll to **Artifacts** at the bottom of the page.
2. Click the artifact name to download its zip file.
3. Attach the zip files to the chat, one per run.

## Notes

- Each run saves only compact tables, not the raw NSE files, so the downloads stay small.
- Each run takes its own date range. If a run stops early, the summary says why, and you can run that range again.
- NSE's website terms govern automated downloading. The workflow waits between requests and stops itself if NSE starts blocking it. Please check the terms before running it repeatedly.
- This is research support, not financial advice.
