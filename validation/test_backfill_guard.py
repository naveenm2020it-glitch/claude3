#!/usr/bin/env python3
"""Offline regression tests for zero-accepted-session protection."""
import csv
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import nse_backfill as bf  # noqa: E402


class BackfillGuardTests(unittest.TestCase):
    def setUp(self):
        self.original_fetch = bf.probe.fetch
        bf.PAUSE = 0
        bf.BACKOFF = 0

    def tearDown(self):
        bf.probe.fetch = self.original_fetch

    def run_and_check_red(self, fetch, start, end):
        bf.probe.fetch = fetch
        out = tempfile.mkdtemp(prefix="nse-zero-guard-")
        with self.assertRaisesRegex(SystemExit, "No session was accepted"):
            bf.run(start, end, out, max_sessions=25)
        for name in ("daily_summary.csv", "option_rows.csv.gz", "skipped.csv", "backfill_summary.md"):
            self.assertTrue(os.path.exists(os.path.join(out, name)), name)

    def test_all_404_fails_and_preserves_diagnostics(self):
        self.run_and_check_red(lambda url, referer=None: (404, b"", "HTTP 404"),
                               dt.date(2026, 11, 23), dt.date(2026, 11, 23))

    def test_nse_blocking_fails_and_preserves_diagnostics(self):
        self.run_and_check_red(lambda url, referer=None: (403, b"", "HTTP 403"),
                               dt.date(2026, 11, 23), dt.date(2026, 11, 23))

    def test_weekend_only_range_fails(self):
        self.run_and_check_red(lambda url, referer=None: (404, b"", "HTTP 404"),
                               dt.date(2026, 11, 28), dt.date(2026, 11, 29))

    def test_resume_with_existing_accepted_session_stays_green(self):
        out = tempfile.mkdtemp(prefix="nse-resume-")
        bf.write_outputs(out, [{"trade_date": "2026-11-27"}], [], {})
        bf.probe.fetch = lambda url, referer=None: (404, b"", "HTTP 404")
        bf.run(dt.date(2026, 11, 27), dt.date(2026, 11, 27), out, max_sessions=25)
        with open(os.path.join(out, "daily_summary.csv"), newline="", encoding="utf-8") as fh:
            self.assertEqual(len(list(csv.DictReader(fh))), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
