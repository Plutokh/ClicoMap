"""Seasonal fertilizer-induced ammonia in paired paddy scenarios."""

from math import isfinite


REFERENCE = {
    'id': 'canatoy_2024_paddy_urea',
    'title': 'Canatoy et al. (2024) · 국내 담수 논 요소 시비량 비교',
    'url': 'https://www.frontiersin.org/journals/environmental-science/articles/10.3389/fenvs.2024.1479712/full',
    'locator': '§2.1–2.2, §3.2 및 그림 2 · 무질소 대조 차감',
}
FACTORS = {45: 13, 90: 23, 180: 44}
MASS_RATIO = 17 / 14
RATES = {'before_rate': '기준 질소 시비량', 'after_rate': '대안 질소 시비량'}
OVERRIDES = {'before_factor': '기준 NH₃-N 배출분율', 'after_factor': '대안 NH₃-N 배출분율'}
UNITS = {'area': 'ha', **dict.fromkeys(RATES, 'kg N/ha'), **dict.fromkeys(OVERRIDES, '%')}
LABELS = {'area': '대상 면적', **RATES, **OVERRIDES, 'reference': '국내 담수 논 시험 조건'}
SCOPE = ('경남 진주 2년 포장 시험 · 담수 신동진 벼 · 질소원은 요소 · 기비 50%를 0~15cm 토양층 혼입, '
         '이앙 15일·45일 후 웃거름 20%·30% · 한 작기 · 무질소 대조 차감')
LIMITS = {'area': 1_000_000, **dict.fromkeys(RATES, 2_000), **dict.fromkeys(OVERRIDES, 100)}


def valid_input(key, value):
    if key == 'reference':
        return type(value) is bool
    return (type(value) in (int, float) and isfinite(value) and 0 <= value <= LIMITS[key]
            and (key != 'area' or value > 0))


def assess(fields):
    """Select factors per scenario at its tested rate or from a supplied field value."""
    if 'reference' in fields and not valid_input('reference', fields['reference']):
        raise ValueError('공개 시험을 적용할지 확인해 주세요.')
    for key in LIMITS:
        if key in fields and not valid_input(key, fields[key]):
            raise ValueError(f'{LABELS[key]}의 수치와 단위를 확인해 주세요.')

    area = fields.get('area')
    rows = []
    for side, name in (('before', '기준'), ('after', '대안')):
        rate = fields.get(side + '_rate')
        factor = fields.get(side + '_factor')
        source = '사용자 입력'
        if rate == 0:
            factor = None
            source = '질소 시비 없음 · 0에서 파생'
        elif factor is None:
            source = '별도 확인'
            if fields.get('reference') and rate in FACTORS:
                factor = FACTORS[rate]
                source = '국내 시험 대용값'
        nitrogen = area * rate if area is not None and rate is not None else None
        nh3 = (0 if nitrogen == 0 else nitrogen * factor / 100 * MASS_RATIO
               if nitrogen is not None and factor is not None else None)
        rows.append(dict(side=side, name=name, rate=rate, factor=factor, source=source,
                         nitrogen_kg=nitrogen, nh3_kg=nh3))
    base, policy = (row['nh3_kg'] for row in rows)
    return dict(rows=rows, reduction_kg=base-policy if base is not None and policy is not None else None)
