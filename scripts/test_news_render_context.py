"""Regression: a nonempty news list must render using the passed market context."""
from collections import defaultdict
import unittest
from run_daily import render_market_overview_lines


class NewsRenderContextTests(unittest.TestCase):
    def test_event_uses_passed_market(self):
        market = defaultdict(int, regime='regression regime', breadth_text='regression breadth')
        event = dict(title='政策发布', time='2026-12-03 10:00:00',
                     source='test', url='https://example.com/news', sectors='电子')
        lines = render_market_overview_lines(market, {}, None, {'events': [event]})
        self.assertIn('当日反馈：regression regime；regression breadth', '\n'.join(lines))
