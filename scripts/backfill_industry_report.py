"""Fetch dated Eastmoney industry bars and save auditable report enrichment."""
import argparse
import csv
import json
from pathlib import Path
import requests


def backfill(directory):
    directory = Path(directory)
    date = directory.name
    with (directory / 'market_snapshot.csv').open(encoding='utf-8-sig') as f:
        market_amount = sum(float(r['amount'] or 0) for r in csv.DictReader(f))
    if market_amount <= 0:
        raise ValueError('Invalid market turnover denominator')
    rows = {}
    for name, code in [('集成电路制造', 'BK1329'), ('橡胶助剂', 'BK1443')]:
        response = requests.get('https://push2his.eastmoney.com/api/qt/stock/kline/get', params={
            'secid': '90.' + code, 'klt': 101, 'fqt': 0,
            'beg': '20260901', 'end': date.replace('-', ''),
            'fields1': 'f1,f2,f3,f4,f5,f6',
            'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',
        }, timeout=30)
        response.raise_for_status()
        raw = response.json()
        data = raw['data']
        bars = [v.split(',') for v in data['klines']]
        if data['name'] != name or bars[-1][0] != date or len(bars) < 21:
            raise ValueError('Industry name, date or history coverage mismatch')
        latest = bars[-1]
        rows[name] = {
            'code': code, 'ret_1d': float(latest[8]),
            'previous': float(bars[-2][8]), 'previous_date': bars[-2][0],
            'ret_5d': (float(latest[2]) / float(bars[-6][2]) - 1) * 100,
            'ret_20d': (float(latest[2]) / float(bars[-21][2]) - 1) * 100,
            'amount': float(latest[6]),
            'amount_share': float(latest[6]) / market_amount * 100,
            'url': 'https://quote.eastmoney.com/bk/90.' + code + '.html',
            'request_url': response.url, 'raw': raw,
        }
    result = {'date': date, 'denominator_amount': market_amount,
              'note': '补查来源：东方财富行业指数日K线。5/20日按收盘指数比值计算；上一报告日为2026-11-16。成交占比=行业成交额/本报告股票池总成交额，行业层级重叠，不能将各行相加。',
              'rows': rows}
    (directory / 'industry_backfill.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: {a: b for a, b in v.items() if a != 'raw'} for k, v in rows.items()}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    backfill(parser.parse_args().directory)
