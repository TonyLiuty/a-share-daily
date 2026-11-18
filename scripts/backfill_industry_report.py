"""Fetch dated Eastmoney industry bars and save auditable report enrichment."""
import argparse
import csv
import json
import time
from datetime import date as Date, timedelta
from pathlib import Path
import requests


def backfill(directory):
    directory = Path(directory)
    date = directory.name
    with (directory / 'market_snapshot.csv').open(encoding='utf-8-sig') as f:
        market_amount = sum(float(r['amount'] or 0) for r in csv.DictReader(f))
    if market_amount <= 0:
        raise ValueError('Invalid market turnover denominator')
    snapshot = json.loads((directory / 'industry_snapshot.json').read_text(encoding='utf-8'))
    listing = requests.get('https://push2.eastmoney.com/api/qt/clist/get', params=dict(pn=1,pz=100,po=1,np=1,fltt=2,invt=2,fid='f12',fs='m:90+t:2',fields='f12,f14'), timeout=30)
    listing.raise_for_status()
    listing = listing.json()['data']
    page_size = len(listing['diff'])
    for page in range(2, (listing['total']+page_size-1)//page_size+1):
        time.sleep(0.4)
        response = requests.get('https://push2.eastmoney.com/api/qt/clist/get', params=dict(pn=page,pz=page_size,po=1,np=1,fltt=2,invt=2,fid='f12',fs='m:90+t:2',fields='f12,f14'), timeout=30)
        response.raise_for_status()
        listing['diff'].extend(response.json()['data']['diff'])
    codes = {r['f14']:r['f12'] for r in listing['diff']}
    if len(codes) != listing['total']:
        raise ValueError('Incomplete or ambiguous industry directory')
    prior = sorted(p.name for p in directory.parent.iterdir() if p.name < date and (p/'report.md').exists())
    previous_date = prior[-1] if prior else None
    rows = {}
    errors = {}
    cache = directory / 'industry_backfill.json'
    saved = json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
    for item in snapshot['rows']:
      name = item['name']
      try:
        if item.get('up_count') is None or item.get('down_count') is None:
            raise ValueError('Dated industry breadth missing; incompatible taxonomy cannot be substituted')
        code = codes[name]
        existing = saved.get('rows',{}).get(name)
        if saved.get('date') == date and existing and existing.get('previous_date') == previous_date:
            rows[name] = existing
            continue
        params={
            'secid': '90.' + code, 'klt': 101, 'fqt': 0,
            'beg': (Date.fromisoformat(date)-timedelta(days=180)).strftime('%Y%m%d'), 'end': date.replace('-', ''),
            'fields1': 'f1,f2,f3,f4,f5,f6',
            'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',
        }
        for attempt in range(3):
            try:
                time.sleep(0.4)
                host = 'push2his' if attempt != 1 else '61.push2his'
                response = requests.get('https://' + host + '.eastmoney.com/api/qt/stock/kline/get', params=params, timeout=15)
                response.raise_for_status()
                if not response.json().get('data'): raise ValueError('Empty industry bars')
                break
            except Exception:
                if attempt == 2: raise
        response.raise_for_status()
        raw = response.json()
        data = raw['data']
        bars = [v.split(',') for v in data['klines']]
        if data['name'] != name or bars[-1][0] != date or len(bars) < 21:
            raise ValueError('Industry name, date or history coverage mismatch')
        latest = bars[-1]
        if abs(float(latest[8])-float(item['change_pct'])) > 0.02:
            raise ValueError('Daily return differs from saved snapshot')
        previous = next((b for b in bars if b[0] == previous_date), None)
        if previous is None: raise ValueError('Previous report date missing')
        rows[name] = {
            'code': code, 'ret_1d': float(latest[8]),
            'previous': float(previous[8]), 'previous_date': previous_date,
            'ret_5d': (float(latest[2]) / float(bars[-6][2]) - 1) * 100,
            'ret_20d': (float(latest[2]) / float(bars[-21][2]) - 1) * 100,
            'amount': float(latest[6]),
            'amount_share': float(latest[6]) / market_amount * 100,
            'url': 'https://quote.eastmoney.com/bk/90.' + code + '.html',
            'request_url': response.url, 'raw': raw,
        }
      except Exception as exc:
        errors[name] = str(exc)
      print(f'Industry history: {len(rows)}/{len(snapshot["rows"])}; failures: {len(errors)}', flush=True)
    result = {'date': date, 'denominator_amount': market_amount,
              'note': f'补查来源：东方财富行业指数日K线，截止{date}，上一报告日{previous_date}。5/20日按收盘指数比值计算。成交占比=行业成交额/本报告股票池总成交额；行业层级重叠，各行不可相加。已补齐{len(rows)}/{len(snapshot["rows"])}个行业。',
              'rows': rows, 'errors': errors, 'complete': not errors and bool(rows)}
    (directory / 'industry_backfill.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if errors: raise RuntimeError(json.dumps(errors,ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    backfill(parser.parse_args().directory)
