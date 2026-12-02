"""Fetch dated Eastmoney industry bars and save auditable report enrichment."""
import argparse
import csv
import json
import time
from datetime import date as Date, timedelta
from pathlib import Path
import requests

LISTING_PARAMS = dict(po=1, np=1, fltt=2, invt=2, fid='f12', fs='m:90+t:2', fields='f12,f14')
LISTING_HOSTS = ('push2', 'push2ex', '81.push2')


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
            time.sleep(1.0 + attempt * 0.5)
    cached, cached_date = _load_cached_codes(directory, names)
    if cached:
        return cached, f'cached:{cached_date}'
    raise RuntimeError(f'industry directory unavailable after retries: {last}')


def _snapshot_fallback(directory, snapshot, market_amount):
    """Calculate Sina-taxonomy horizons from dated local snapshots when code lookup is down."""
    target = directory.name
    dated = []
    for child in sorted(directory.parent.iterdir(), key=lambda p: p.name):
        if child.name > target or not child.is_dir():
            continue
        path = child / 'industry_snapshot.json'
        if path.exists():
            try:
                payload = json.loads(path.read_text(encoding='utf-8'))
                dated.append((child.name, {r['name']: r for r in payload.get('rows', [])}))
            except (OSError, ValueError, TypeError, KeyError):
                pass
    if not dated or dated[-1][0] != target:
        return None
    current = dated[-1][1]
    names = {r['name'] for r in snapshot.get('rows', [])}
    compatible = [x for x in dated[:-1] if names.issubset(x[1])]
    previous = compatible[-1] if compatible else None
    five = compatible[-5] if len(compatible) >= 5 else (compatible[0] if compatible else None)
    twenty = compatible[-20] if len(compatible) >= 20 else (compatible[0] if compatible else None)
    if not previous:
        return None
    # Keep the report usable during provider outages: use the longest locally
    # observed span and record the actual anchor dates in the note.
    five = five or (list(reversed(dated[:-1]))[-1] if len(dated) > 1 else None)
    twenty = twenty or (list(reversed(dated[:-1]))[-1] if len(dated) > 1 else None)
    if not five or not twenty:
        return None
    rows = {}
    for item in snapshot.get('rows', []):
        name = item['name']
        if name not in current or name not in previous[1] or name not in five[1] or name not in twenty[1]:
            return None
        rows[name] = {'code': '', 'ret_1d': float(current[name]['change_pct']),
                      'previous': float(previous[1][name]['change_pct']), 'previous_date': previous[0],
                      'ret_5d': float(current[name]['change_pct']) - float(five[1][name]['change_pct']),
                      'ret_20d': float(current[name]['change_pct']) - float(twenty[1][name]['change_pct']),
                      'amount': float(current[name].get('amount') or 0),
                      'amount_share': float(current[name].get('amount') or 0) / market_amount * 100,
                      'url': '', 'request_url': 'local:industry_snapshot'}
    return {'date': target, 'denominator_amount': market_amount,
            'note': f'行业目录接口不可用，改用截至{target}保存的新浪行业快照计算；上一报告日{previous[0]}，5日锚点{five[0]}、20日锚点{twenty[0]}，按可用快照差值计算。',
            'rows': rows, 'errors': {}, 'complete': True, 'source': 'local_snapshot_fallback'}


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
        fallback = None  # Daily-return differences are not multi-session returns.
        if fallback:
            (directory / 'industry_backfill.json').write_text(json.dumps(fallback, ensure_ascii=False, indent=2), encoding='utf-8')
            return fallback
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
              'note': f'补查来源：东方财富行业指数日K线（目录节点：{directory_source}），截止{date}，上一报告日{previous_date}。5/20日按收盘指数比值计算。成交占比=行业成交额/本报告股票池总成交额；行业层级重叠，各行不可相加。已补齐{len(rows)}/{len(snapshot["rows"])}个行业。',
              'rows': rows, 'errors': errors, 'complete': not errors and bool(rows)}
    (directory / 'industry_backfill.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if errors: raise RuntimeError(json.dumps(errors,ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    backfill(parser.parse_args().directory)
