"""Supplier- and month-matched gross gas heat values from KOGAS."""

import csv
from datetime import date
from functools import lru_cache
from hashlib import sha256
from io import StringIO

from .paths import REPOSITORY


TABLE = REPOSITORY / 'data/household_gas_tariffs/2026-11-22/supplier-monthly-heat.csv'
SHA256 = '7e077f945f18756294e088497356dbef6f9e9880aaca16440df5e8457c23b0ae'
SOURCE = {
    'title': '한국가스공사 · 도시가스 공급열량실적',
    'url': 'https://www.kogas.or.kr/site/koGas/userSplCalRslt.do?Key=1040502020000',
    'locator': '회사별 고위발열량 MJ/N㎥ · 2024년 1월~2026년 10월 공개 조회',
}
# Match areas already reviewed in tariff sources. Area-wide mixed suppliers remain unmapped.
SUPPLIERS = {
    '코원에너지서비스(주)': ('11680','11710','11740','4113','41290','41450','41500','41610','41670'),
    '(주)부산도시가스': ('26',),
    '대성에너지(주)': ('27110','27140','27170','27200','27230','27260','27290','27710','47290'),
    '인천도시가스(주)': ('28260',),
    '(주)해양에너지': ('29','46170','46710','46790','46800','46820','46860','46870','46880'),
    '(주)경동도시가스': ('31','48330'),
    '씨엔씨티에너지(주)': ('30',),
    '강원도시가스(주)': ('42110','42190','42720','42750','42770','51110','51190','51720','51750','51770'),
    '참빛원주도시가스(주)': ('42130','51130'),
    '충청에너지서비스(주)': ('4311','43150','43720','43730','43740','43745','43750','43760','43770','43800'),
    '참빛충북도시가스(주)': ('43130',),
    '제이비(주)': ('4413',),
    '(주)미래엔서해에너지': ('44210',),
    '전북도시가스(주)': ('4511','5211'),
    '군산도시가스(주)': ('45130','52130'),
    '전북에너지서비스(주)': ('45140','45180','52140','52180'),
    '엠씨에너지(주)': ('46110',),
    '대화도시가스(주)': ('46130',),
    '전남도시가스(주)': ('46150','46230','46720','46730','46770','46780'),
    '대성청정에너지(주)': ('27720','47170','47210','47720','47730','47900','47920'),
    '영남에너지서비스(주)포항': ('4711','47770','47930'),
    '영남에너지서비스(주)구미': ('47150','47190','47250','47280','47820','47840','47850'),
    '서라벌도시가스(주)': ('47130',),
    '경남에너지(주)': ('4812',),
    '(주)지에스이': ('48170',),
}


@lru_cache(maxsize=1)
def _load():
    extract = TABLE.read_bytes().replace(b'\r\n', b'\n')
    if sha256(extract).hexdigest() != SHA256:
        raise ValueError('공급사별 월간 발열량의 해시가 일치하지 않습니다.')
    return {(row['supplier'],row['month']):(float(row['gross_mj_nm3']),row['source_record_date'])
            for row in csv.DictReader(StringIO(extract.decode('utf-8'))) if row['supplier']!='합계'}


def monthly_reference(region, start, end, today):
    """Provide full-window data only for closed months and one reviewed supplier."""
    if end[:7]>=today[:7]:
        return None
    matching = [name for name, prefixes in SUPPLIERS.items() if region.startswith(prefixes)]
    if len(matching)!=1:
        return None
    try:
        heat = _load()
    except (OSError, ValueError):
        return None  # This optional reference must not prevent the tariff-only estimate.
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    first_index = first.year*12+first.month-1
    last_index = last.year*12+last.month-1
    supplier = matching[0]
    values = {}
    for index in range(first_index,last_index+1):
        month = f'{index//12:04d}-{index%12+1:02d}'
        reading = heat.get((supplier,month))
        if reading is None or not reading[1] or reading[1]>today:
            return None
        values[month] = reading[0]
    if not values:
        return None
    return dict(supplier=supplier, months=values, source=dict(SOURCE))
