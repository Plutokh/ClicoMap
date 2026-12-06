"""One-time public spending for lorry retirement and electric vehicle support."""

SPECS = {
    'scrap_count': ('조기폐차 대수', '대', 1_000_000),
    'ev_count': ('전기차 지원 대수', '대', 1_000_000),
    'years': ('평가 기간', '년', 50),
    'scrap_rate': ('조기폐차 대당 공공지원금', '원/대', 10**9),
    'ev_rate': ('전기차 대당 공공지원금', '원/대', 10**9),
    'charger_cost': ('충전기 일회성 공사비', '원', 10**12),
    'charger_city_share': ('충전기 공사비 중 시비 부담액', '원', 10**12),
}
CHARGER = {
    'city': '충전기 공사비 전액을 시비에 포함',
    'city_share': '충전기 공사비 중 명시한 시비 부담액만 포함',
    'excluded': '충전기 공사비를 이번 공공 지출에서 제외',
    'unresolved': '충전기 공사비 중에서 공공이 부담할 금액 미확정',
}


def assess(fields):
    for key, (label, _, limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        minimum = 1 if key == 'years' else 0
        if type(value) is not int or not minimum <= value <= limit:
            raise ValueError(f'{label}은 {minimum:,}부터 {limit:,} 사이의 정수로 알려주세요.')
    if fields.get('charger_scope') not in (None, *CHARGER):
        raise ValueError('충전기 공사비의 공공 부담 범위를 확인해 주세요.')
    if fields.get('charger_scope') == 'city_share' and {'charger_city_share', 'charger_cost'} <= fields.keys():
        if fields['charger_city_share'] > fields['charger_cost']:
            raise ValueError('충전기 시비 부담액은 공사비 총액 이하여야 합니다.')

    rows = []

    def append(label, value, applied, equation):
        rows.append(dict(label=label, value=value, applied=applied, equation=f'{equation} = {value:,}원'))

    amounts = {}
    for key, label in (('scrap', '조기폐차'), ('ev', '전기차')):
        count, rate = fields.get(key+'_count'), fields.get(key+'_rate')
        if count is not None and rate is not None:
            amounts[key] = count * rate
            append(label+' 차량 지원금', amounts[key], f'{count:,}대 · {rate:,}원/대', f'{count:,} × {rate:,}')

    scope = fields.get('charger_scope')
    key_by_scope = {'city': 'charger_cost', 'city_share': 'charger_city_share'}
    charger = 0 if scope == 'excluded' else fields.get(key_by_scope.get(scope))
    if scope == 'city' and charger is not None:
        append('충전기 공사비 시비', charger, f'공사비 {charger:,}원 · 시비 100%', f'{charger:,} × 1')
    if scope == 'city_share' and charger is not None:
        append('충전기 공사비 시비', charger, f'명시한 시비 부담액 {charger:,}원', f'{charger:,} × 1회')
    if amounts.keys() >= {'scrap', 'ev'} and charger is not None:
        electric = amounts['ev'] + charger
        append('전기차안 일회성 공공 지출', electric, f'차량 {amounts["ev"]:,}원 · 공사비 반영 {charger:,}원',
               f'{amounts["ev"]:,} + {charger:,}')
        append('일회성 지출 차이 · 전기차안 − 조기폐차안', electric - amounts['scrap'],
               f'전기차안 {electric:,}원 · 조기폐차안 {amounts["scrap"]:,}원', f'{electric:,} − {amounts["scrap"]:,}')
    return rows


def missing(fields):
    if fields.get('charger_scope') == 'city' and 'charger_cost' not in fields:
        return ('charger_cost',), '시비에 넣을 충전기 공사비 총액은 얼마인가요?'
    if fields.get('charger_scope') == 'city_share' and 'charger_city_share' not in fields:
        return ('charger_city_share',), '충전기 공사비 중 실제 시비 부담액을 알려주세요.'
    counts = tuple(key for key in ('scrap_count', 'ev_count') if key not in fields)
    if counts:
        return counts, ' · '.join(SPECS[key][0] for key in counts)+'를 알려주세요.'
    prices = tuple(key for key in ('scrap_rate', 'ev_rate') if key not in fields)
    if prices:
        return prices, ' · '.join(SPECS[key][0] for key in prices)+'을 알려주세요. 지원하지 않는 항목은 0원으로 입력할 수 있습니다.'
    if fields.get('charger_scope') not in ('city', 'city_share', 'excluded'):
        return ('charger_scope',), '충전기 공사비는 시비로 전액 부담할까요, 이번 비교에서 제외할까요? 분담하는 경우 시비 부담액을 알려주세요.'
    return (), ''
