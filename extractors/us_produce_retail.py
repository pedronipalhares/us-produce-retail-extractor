"""USDA grocery advertisements: prices and stores, not scanner sales."""
from import_utils import _ensure_utils_import
import pandas as pd
from produce_sources.ams import collect, field
from produce_sources.common import numeric, publish

def parse(records):
    output = []
    for r in records:
        price, stores = numeric(field(r, 'wtd_avg_price')), numeric(field(r, 'store_count'))
        if price is None and stores is None:
            continue
        output.append({'DATE': field(r, 'report_end_date'), 'PERIOD_START': field(r, 'report_begin_date'),
                       'COMMODITY': field(r, 'commodity'), 'VARIETY': field(r, 'variety'),
                       'REGION': field(r, 'region'), 'PACKAGE': field(r, 'size'),
                       'ORGANIC': field(r, 'organic'), 'ENVIRONMENT': field(r, 'environment'),
                       'AD_PRICE_USD': price, 'AD_STORE_COUNT': stores,
                       'PUBLISHED_DATE': field(r, 'published_date'), 'UNIT': 'USD_PER_ADVERTISED_PACKAGE',
                       'SOURCE': 'USDA AMS FVWRETAIL'})
    return pd.DataFrame(output)

def run():
    data = parse(collect(['3324'], 'US_PRODUCE_RETAIL_ADS_WEEKLY'))
    return publish(data, 'US_PRODUCE_RETAIL_ADS_WEEKLY',
                   keys=['DATE', 'COMMODITY', 'VARIETY', 'REGION', 'PACKAGE', 'ORGANIC', 'ENVIRONMENT'],
                   numeric=['AD_PRICE_USD', 'AD_STORE_COUNT'], source='USDA AMS FVWRETAIL',
                   note='Advertised features and store counts. Not actual sales or unique stores across products/regions.')

if __name__ == '__main__':
    run()
