"""Fetch dated Eastmoney industry bars and save auditable report enrichment."""
import argparse
import csv
import json
import time
from datetime import date as Date, timedelta
from pathlib import Path
import requests

LISTING_PARAMS = dict(po=1, np=1, fltt=2, invt=2, fid='f12', fs='m:90+t:2', fields='f12,f14')
LISTING_HOSTS = ('push2', '82.push2', '81.push2')


def _load_cached_codes(directory, names):
    """Use only mappings saved by a report dated before the target date."""
    target = directory.name
    for previous in sorted(directory.parent.iterdir(), key=lambda p: p.name, reverse=True):
        if previous.name >= target or not previous.is_dir():
            continue
        path = previous / 'industry_backfill.json'
        if not path.exists():
            continue
        try:
            rows = json.loads(path.read_text(encoding='utf-8')).get('rows', {})
            codes = {name: row['code'] for name, row in rows.items() if row.get('code')}
            if all(name in codes for name in names) and len(set(codes.values())) == len(codes):
                return codes, previous.name
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return None, None


def _fetch_directory(directory, names):
    params = dict(LISTING_PARAMS, pn=1, pz=100)
    last = None
    attempts = []
    for attempt in range(5):
        host = LISTING_HOSTS[attempt % len(LISTING_HOSTS)]
        try:
            response = requests.get(f'https://{host}.eastmoney.com/api/qt/clist/get', params=params, timeout=20)
            response.raise_for_status()
            payload = response.json().get('data') or {}
            diff = payload.get('diff') or []
            total = int(payload.get('total') or len(diff))
            if not diff or total < len(diff):
                raise ValueError('Invalid industry directory response')
            page_size = len(diff)
            for page in range(2, (total + page_size - 1) // page_size + 1):
                time.sleep(0.25)
                page_params = dict(params, pn=page, pz=page_size)
                page_response = requests.get(f'https://{host}.eastmoney.com/api/qt/clist/get', params=page_params, timeout=20)
                page_response.raise_for_status()
                diff.extend((page_response.json().get('data') or {}).get('diff') or [])
            codes = {row.get('f14'): row.get('f12') for row in diff if row.get('f14') and row.get('f12')}
            if len(codes) != total or not all(name in codes for name in names):
                raise ValueError('Incomplete or ambiguous industry directory')
            return codes, f'{host}.eastmoney.com'
        except Exception as exc:
            last = exc
            attempts.append({'host': host, 'error': f'{type(exc).__name__}: {exc}'})
            time.sleep(1.0 + attempt * 0.5)
    cached, cached_date = _load_cached_codes(directory, names)
    if cached:
        return cached, f'cached:{cached_date}'
    detail = json.dumps({'stage': 'industry_directory', 'attempts': attempts}, ensure_ascii=False)
    raise RuntimeError(f'industry directory unavailable after retries: {detail}')


def _valid_cached_result(saved, date, previous_date, names):
    """Only reuse a complete Eastmoney result whose raw bars are auditable."""
    if saved.get('date') != date or saved.get('previous_date') not in (None, previous_date):
        return False
    if saved.get('source') == 'local_snapshot_fallback' or not saved.get('complete') or saved.get('errors'):
        return False
    rows = saved.get('rows') or {}
    if set(rows) != set(names):
        return False
    return all(row.get('code') and row.get('raw', {}).get('data', {}).get('klines') for row in rows.values())



def backfill(directory):
    directory = Path(directory)
    date = directory.name
    with (directory / 'market_snapshot.csv').open(encoding='utf-8-sig') as f:
        market_amount = sum(float(r['amount'] or 0) for r in csv.DictReader(f))
    if market_amount <= 0:
        raise ValueError('Invalid market turnover denominator')
    snapshot = json.loads((directory / 'industry_snapshot.json').read_text(encoding='utf-8'))
    names = [item['name'] for item in snapshot['rows']]
    try:
        codes, directory_source = _fetch_directory(directory, names)
    except RuntimeError as exc:
        diagnostic = {
            'stage': 'industry_directory', 'date': date, 'status': 'data_error',
            'error': str(exc), 'message': '行业目录未取得有效的同口径代码映射；未用日涨跌差分替代5/20日收益。',
        }
        (directory / 'failure_diagnostics.json').write_text(
            json.dumps(diagnostic, ensure_ascii=False, indent=2), encoding='utf-8')
        raise exc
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
        if _valid_cached_result(saved, date, previous_date, [x['name'] for x in snapshot['rows']]) and existing:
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
    result = {'date': date, 'denominator_amount': market_amount, 'source': 'eastmoney',
              'note': f'补查来源：东方财富行业指数日K线（目录节点：{directory_source}），截止{date}，上一报告日{previous_date}。5/20日按收盘指数比值计算。成交占比=行业成交额/本报告股票池总成交额；行业层级重叠，各行不可相加。已补齐{len(rows)}/{len(snapshot["rows"])}个行业。',
              'rows': rows, 'errors': errors, 'complete': not errors and bool(rows)}
    (directory / 'industry_backfill.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if errors: raise RuntimeError(json.dumps(errors,ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    backfill(parser.parse_args().directory)
