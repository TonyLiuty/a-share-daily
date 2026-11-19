import unittest
from itertools import product
from report_insights import industry_state


class IndustryStateTest(unittest.TestCase):
    def test_user_examples(self):
        self.assertEqual(industry_state(-0.36, -9.07, -16.55), '短中期均下跌')
        self.assertEqual(industry_state(1, 2, -3), '当日、5日上涨，20日仍下跌')
        self.assertEqual(industry_state(1, -2, -3), '仅当日反弹，5日、20日仍下跌')

    def test_sign_combinations_are_distinct(self):
        states = [industry_state(*s) for s in product((-1, 0, 1), repeat=3)]
        self.assertEqual(len(set(states)), 27)
        self.assertTrue(all('涨跌分化' not in s for s in states))

    def test_rounding_and_missing(self):
        self.assertIn('当日持平', industry_state(-0.001, 1, -1))
        self.assertEqual(industry_state(1, None, -1), '当日上涨 / 5日待补查 / 20日下跌')


if __name__ == '__main__':
    unittest.main()
