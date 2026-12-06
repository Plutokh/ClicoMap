"""Choose an auditable fixed reference price for household LNG heating."""
import csv
from datetime import date
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from io import StringIO
import json

from .paths import REPOSITORY
from .household_gas_heat import monthly_reference


BUNDLE = REPOSITORY / 'data/household_gas_tariffs/2026-11-12'
LOCAL_RATES = BUNDLE.parent / '2026-11-21/local-heating-rates.json'
LOCAL_RATES_SHA256 = 'b27ef4d036735495b1f2ae4971d701b7fec8ab30e23ea9ccd86102a45cfc1497'
SUPPLIER_RATES = BUNDLE.parent / '2026-11-22/supplier-heating-rates.json'
SUPPLIER_RATES_SHA256 = 'ee6ecd7949ebf9737d1424258b0a89f0aed4b05f63ded3261bf59b22271d6277'
SUPPLEMENTAL_RATES = SUPPLIER_RATES.with_name('supplemental-heating-rates.json')
SUPPLEMENTAL_RATES_SHA256 = '63eb971e86d44a30989aad393fa563118400673b69c6e9d48f49faa3a6726567'


def _published_rates(path, digest):
    extract = path.read_bytes().replace(b'\r\n', b'\n')
    if sha256(extract).hexdigest() != digest:
        raise ValueError('지자체·공급사 주택난방 요금 발췌 자료 해시가 일치하지 않습니다.')
    return json.loads(extract)


@lru_cache(maxsize=1)
def load_household_gas_tariffs():
    manifest = json.loads((BUNDLE / 'manifest.json').read_bytes())
    extract = (BUNDLE / 'heating-rates.csv').read_bytes().replace(b'\r\n', b'\n')
    if manifest['version'] != 1 or sha256(extract).hexdigest() != manifest['extract_sha256']:
        raise ValueError('주택난방 요금 발췌 자료 해시가 일치하지 않습니다.')
    manifest['local_rates'] = _published_rates(LOCAL_RATES, LOCAL_RATES_SHA256)
    tariffs = _published_rates(SUPPLIER_RATES, SUPPLIER_RATES_SHA256)
    tariffs += _published_rates(SUPPLEMENTAL_RATES, SUPPLEMENTAL_RATES_SHA256)
    for row in tariffs:
        supply_limit = '공급권역 내 도시가스 개별난방 가구 기준입니다. 주소별 공급과 고지서의 온압보정은 별도입니다.'
        row['scope_note'] = ' '.join(filter(None, (row.get('scope_note'), supply_limit)))
        manifest['local_rates'].append(row)
    rows = tuple(csv.DictReader(StringIO(extract.decode('utf-8'))))
    return manifest, rows


def reference(bundle, region, start, today, *, end=None):
    """Use the opening month's published value, or a dated scenario reference."""
    manifest, rows = bundle
    as_of = min(date.fromisoformat(start), date.fromisoformat(today)).isoformat()
    sources = [manifest['heat_range']]
    scope_note = ''
    local = max((row for row in manifest.get('local_rates', ()) if row['effective_date'] <= as_of
                 and region.startswith(tuple(row['region_prefixes']))),
                key=lambda row: row['effective_date'], default=None)
    koone = manifest['koone']
    if as_of >= koone['effective_date'] and region in koone['districts'] and (
        local is None or koone['effective_date'] >= local['effective_date']
    ):
        effective = koone['effective_date']
        price = koone['krw_per_mj']
        area = '코원에너지서비스 서울 공급권역'
        locator = koone['locator']
        sources.extend([koone, {'title': '코원에너지서비스 공급권역', 'url': koone['area_url']}])
    elif local:
        effective, price = local['effective_date'], local['krw_per_mj']
        area, locator = local['area'], local['locator']
        sources.extend(local['sources'])
        scope_note = local.get('scope_note', '')
    else:
        period = min(as_of[:7], '2025-12')
        candidates = [row for row in rows if region.startswith(row['region_prefix'])
                      and not (region == '27720' and row['region_prefix'] == '27')
                      and row['effective_date'][:7] == period and row['effective_date'] <= as_of]
        if not candidates:
            return None
        selected = max(candidates, key=lambda row: row['effective_date'])
        effective, price = selected['effective_date'], selected['krw_per_mj']
        area = f"{selected['area']} ({selected['supplier']})"
        locator = f"{selected['workbook']} / {selected['sheet']}!{selected['cell']}"
        sources.append(manifest['source'])
    heat = manifest['heat_range']['mj_per_nm3']
    prices = [float(Decimal(price) * Decimal(str(value))) for value in heat]
    record = {
        'region': region, 'area': area, 'effective_date': effective, 'as_of': as_of,
        'locator': locator, 'krw_per_mj': float(price), 'heat_mj_per_nm3': list(heat),
        'krw_per_nm3_range': prices, 'sources': [dict(source) for source in sources],
        'basis': f'{effective} {area} 주택난방 공표단가 {price}원/MJ를 평가기간에 고정 적용. '
                 f'모형 가스량의 표준부피 환산과 공급열량 {heat[0]}~{heat[1]}MJ/Nm³ 가정. '
                 '기본료·부가세·복지할인 제외.' + (' ' + scope_note if scope_note else ''),
    }
    if end:
        measured = monthly_reference(region, start, end, today)
        if measured:
            record['monthly_heat'] = measured['months']
            record['heat_supplier'] = measured['supplier']
            record['sources'][0] = measured['source']
            record['basis'] = (f'{effective} {area} 주택난방 공표단가 {price}원/MJ를 평가기간에 고정 적용. '
                               f"{measured['supplier']} 월별 공개 고위발열량 × 모형 절감 표준부피. "
                               '가구별 고지 열량·온압보정·기본료·부가세·할인 제외.'
                               + (' ' + scope_note if scope_note else ''))
    return record
