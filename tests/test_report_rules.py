import unittest
from datetime import datetime, timezone
from report_rules import summarize, store_run, format_report, MONITOR_FIELDS


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 10, tzinfo=timezone.utc)

    def test_run_idempotent(self):
        raw = store_run("", "1:1", {"scans": 1, "ai_calls": 2}, MONITOR_FIELDS)
        raw = store_run(raw, "1:1", {"scans": 1, "ai_calls": 3}, MONITOR_FIELDS)
        raw = store_run(raw, "2:1", {"scans": 1, "ai_calls": 1}, MONITOR_FIELDS)
        report = summarize([], {"stats_monitor_2026-12-04": raw}, self.now)
        self.assertEqual(report["monitor"]["scans"], 2)
        self.assertEqual(report["monitor"]["ai_calls"], 4)

    def test_italian_midnight_and_categories(self):
        rows = [{"stato": "PUBBLICATO", "titolo": "Notebook Pro",
                 "aggiunto_il": "2026-12-03T22:00:00+00:00",
                 "pubblicato_il": "2026-12-03T23:10:00+00:00"}]
        report = summarize(rows, {}, self.now)
        self.assertEqual(report["rows"]["published"], 1)
        self.assertEqual(report["rows"].get("added", 0), 0)
        self.assertEqual(report["categories"], {"Informatica": 1})

    def test_expired_and_uncertain(self):
        rows = [{"stato": "APPROVATO", "scade_il": "2026-12-04T08:00:00+00:00"},
                {"stato": "IN_PUBBLICAZIONE", "scade_il": "2026-12-04T08:00:00+00:00"},
                {"stato": "PUBBLICATO", "scade_il": "2026-12-04T08:00:00+00:00"}]
        report = summarize(rows, {}, self.now)
        self.assertEqual(report["rows"]["expired_unpublished"], 1)
        self.assertEqual(report["rows"]["uncertain_now"], 1)
        self.assertEqual(report["rows"]["missing_sent_date"], 1)

    def test_manual_discard_window(self):
        settings = {"stats_discard_a": "2026-12-03T23:59:00+00:00",
                    "stats_discard_b": "2026-11-28T08:00:00+00:00",
                    "stats_discard_c": "bad"}
        self.assertEqual(summarize([], settings, self.now)["rows"]["discarded"], 1)
        self.assertEqual(summarize([], settings, self.now, 7)["rows"]["discarded"], 2)

    def test_missing_not_zero(self):
        report = summarize([], {}, self.now, 7)
        self.assertEqual(report["monitor_days"], 0)
        self.assertIn("Nessun dato di monitoraggio", format_report(report))

    def test_invalid_record_is_flagged(self):
        report = summarize([], {"stats_monitor_2026-12-04": '{"a":{"scans":-1}}'}, self.now)
        self.assertEqual(report["invalid_days"], 1)
        self.assertEqual(report["monitor_days"], 0)

    def test_future_publication_not_counted(self):
        row = {"stato": "PUBBLICATO", "pubblicato_il": "2026-12-04T20:00:00+00:00"}
        self.assertEqual(summarize([row], {}, self.now)["rows"].get("published", 0), 0)
