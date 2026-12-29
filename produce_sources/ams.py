"""USDA specialty-crop panels with bounded, complete date-window pulls."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import re

import pandas as pd
from dotenv import load_dotenv

from .common import ROOT, get, numeric
from extractors.utils import get_datasets_dir

BASE = 'https://marsapi.ams.usda.gov/services/v1.2/reports'
CROPS = ('Avocados', 'Blueberries', 'Mangoes', 'Papaya', 'Tomatoes')
SPEC_FIELDS = ('district', 'origin', 'variety', 'package', 'item_size', 'organic',
               'grade', 'environment', 'storage', 'quality', 'condition',
               'appearance', 'unit_sales', 'basis_of_sale', 'properties')
ALIASES = {'variety': ('variety', 'var'), 'package': ('package', 'pkg'),
           'environment': ('environment', 'env'), 'condition': ('condition', 'cond'),
           'appearance': ('appearance', 'appear'),
           'import_export_flag': ('import_export_flag','import/export'),
           'transport_mode': ('transport_mode','trans_mode'),
           'adjustment_flag': ('adjustment_flag','asw_flag'),
           'adjustment_date': ('adjustment_date','asw_date')}


def rows(payload):
    if isinstance(payload, list):
        return [r for section in payload for r in section.get('results', [])]
    return payload.get('results', [])


def pull(report, start, end, commodity=None, section='Report Details'):
    load_dotenv(ROOT / '.env')
    key = os.getenv('AMS_API_KEY')
    if not key:
        raise RuntimeError('AMS_API_KEY is required for produce market reports')
    query = f'report_begin_date={start:%m/%d/%Y}:{end:%m/%d/%Y}'
    if commodity:
        query += ';commodity=' + commodity
    cache = ROOT / 'cache' / 'produce' / 'ams'
    cache.mkdir(parents=True, exist_ok=True)
    identifier = hashlib.sha256(f'{report}|{section}|{query}'.encode()).hexdigest()
    path = cache / f'{identifier}.json'
    # Closed older periods are cached; the current quarter and overlap re-fetch.
    historical = end < date.today() - timedelta(days=120)
    if historical and path.exists():
        return json.loads(path.read_text())
    response = get(f'{BASE}/{report}/{section}', params={'q': query}, auth=(key, ''), timeout=150)
    try:
        payload = response.json()
    except ValueError:
        raise RuntimeError(f'AMS {report} returned non-JSON data') from None
    stats = payload.get('stats', {}) if isinstance(payload, dict) else {}
    if stats.get('totalRows', 0) > stats.get('returnedRows', 0):
        if start == end:
            raise RuntimeError(f'AMS {report} one-day result exceeded response cap')
        mid = start + (end - start) // 2
        return {'results': rows(pull(report, start, mid, commodity, section)) +
                           rows(pull(report, mid + timedelta(days=1), end, commodity, section))}
    if historical:
        path.write_text(json.dumps(payload))
    return payload


def window_start(stem, default='2020-01-01'):
    override = os.getenv('PRODUCE_START_DATE')
    if override:
        return pd.Timestamp(override).date()
    path = get_datasets_dir() / f'{stem}.csv'
    if path.exists():
        latest = pd.to_datetime(pd.read_csv(path, usecols=['DATE']).DATE).max()
        return (latest - pd.Timedelta(days=45)).date()
    return pd.Timestamp(default).date()


def windows(start, end=None):
    end = end or date.today()
    while start <= end:
        finish = min(start + timedelta(days=89), end)
        yield start, finish
        start = finish + timedelta(days=1)


def collect(reports, stem, *, crops=CROPS, default='2020-01-01', start=None):
    tasks = [(report, begin, finish, crop) for report in reports
             for begin, finish in windows(start or window_start(stem, default)) for crop in crops]
    def fetch(task):
        return rows(pull(*task))
    with ThreadPoolExecutor(max_workers=4) as pool:
        result = [row for batch in pool.map(fetch, tasks) for row in batch]
    return result


def field(row, name):
    # AMS mixes capitalization and abbreviated field names by report type.
    lowered = {str(k).lower(): v for k, v in row.items()}
    for key in ALIASES.get(name, (name,)):
        value = lowered.get(key.lower())
        if value is not None and str(value).strip() not in ('', 'N/A'):
            return str(value).strip()
    return ''


def prices(records):
    output = []
    for row in records:
        crop = field(row, 'commodity')
        if crop not in CROPS:
            continue
        low, high = numeric(field(row, 'low_price')), numeric(field(row, 'high_price'))
        if low is None and high is None:
            continue
        out = {'DATE': field(row, 'report_date'), 'COMMODITY': crop,
               'REPORT_ID': field(row, 'slug_id'), 'MARKET': field(row, 'market_location_city'),
               'LOW_PRICE': low, 'HIGH_PRICE': high,
               'MOSTLY_LOW_PRICE': numeric(field(row, 'mostly_low_price')),
               'MOSTLY_HIGH_PRICE': numeric(field(row, 'mostly_high_price')),
               'PUBLISHED_DATE': field(row, 'published_date'),
               'QUOTE_NOTES': field(row, 'rep_cmt'), 'SOURCE': field(row, 'report_title')}
        out.update({name.upper(): field(row, name) for name in SPEC_FIELDS})
        out['UNIT'] = 'USD_PER_LB' if re.search(r'per\s*(lb|pound)', out['UNIT_SALES'], re.I) else 'USD_PER_REPORTED_PACKAGE'
        out['MID_PRICE'] = (low + high) / 2 if low is not None and high is not None else low if low is not None else high
        output.append(out)
    return pd.DataFrame(output)


PRICE_KEYS = ['DATE', 'REPORT_ID', 'COMMODITY', 'MARKET', *[x.upper() for x in SPEC_FIELDS], 'UNIT']
PRICE_METRICS = ['LOW_PRICE', 'HIGH_PRICE', 'MOSTLY_LOW_PRICE', 'MOSTLY_HIGH_PRICE', 'MID_PRICE']
