import json
import tempfile
import unittest
from pathlib import Path

from run_daily import report_is_published


class ReportRetryTests(unittest.TestCase):
    def test_invalid_report_with_complete_cache_is_retryable(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            for name in ('report.md', 'report.html', 'candidates.csv', 'fundamentals.csv'):
                (directory / name).write_text('partial', encoding='utf-8')
            (directory / 'industry_backfill.json').write_text(
                json.dumps({'source': 'eastmoney', 'complete': True}), encoding='utf-8')
            self.assertFalse(report_is_published(directory))

    def test_partial_report_is_retryable(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / 'report.md').write_text('partial', encoding='utf-8')
            self.assertFalse(report_is_published(directory))

    def test_invalid_fallback_is_not_published(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            for name in ('report.md', 'report.html', 'candidates.csv', 'fundamentals.csv'):
                (directory / name).write_text('x', encoding='utf-8')
            (directory / 'industry_backfill.json').write_text(json.dumps({
                'source': 'local_snapshot_fallback', 'complete': True,
            }), encoding='utf-8')
            self.assertFalse(report_is_published(directory))

