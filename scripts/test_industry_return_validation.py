import json
import tempfile
import unittest
from pathlib import Path
from validate_report import validate


class IndustryReturnValidationTests(unittest.TestCase):
    def test_rejects_daily_difference_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            report = root / 'report.md'
            report.write_text('', encoding='utf-8')
            (root / 'industry_backfill.json').write_text(
                json.dumps({'source': 'local_snapshot_fallback', 'complete': True}),
                encoding='utf-8')
            result = validate(report, None)
            self.assertTrue(any('daily-change differences' in e for e in result['errors']))
