"""Annual VOC and cost accounting for dry-cleaning programs."""

from math import isfinite


SPECS = {
    'base_l': ('기준 연간 용제량', 'L/년'),
    'policy_l': ('대안 연간 용제량', 'L/년'),
    'base_purchase_l': ('기준 연간 용제 구매량', 'L/년'),
    'policy_purchase_l': ('대안 연간 용제 구매량', 'L/년'),
    'base_content': ('기준 VOC 함유량', 'g/L'),
    'policy_content': ('대안 VOC 함유량', 'g/L'),
    'base_air': ('기준 공기 방출분율', '%'),
    'policy_air': ('대안 추가 회수 전 공기 방출분율', '%'),
    'working_share': ('회수기 가동 몫(대안 방출잠재량 기준)', '%'),
    'incremental_recovery': ('가동 부분 추가 회수율', '%'),
    'washer_count': ('일체형세탁기 대수', '대'),
    'washer_grant': ('일체형세탁기 대당 보조금', '원/대'),
    'dryer_count': ('회수건조기 대수', '대'),
    'dryer_grant': ('회수건조기 대당 보조금', '원/대'),
    'waste': ('연간 외부 위탁 폐용제량', 'kg/년'),
    'disposal_rate': ('폐용제 처리 단가', '원/kg'),
    'city_capital': ('장비 설치에 쓰는 시비', '원'),
    'owner_capital': ('장비 설치 자부담', '원'),
    'annual_operation': ('같은 사업의 연간 운영비', '원/년'),
}
COUNTS = {'washer_count', 'dryer_count'}
LEDGER_FIELDS = ('city_capital', 'owner_capital', 'annual_operation')
MODES = {'material', 'operation', 'evidence', 'cost', 'ledger', 'public'}
DEVICES = {'washer': '일체형세탁기', 'dryer': '회수건조기'}
GRANT_NOTICE = dict(rate_pct=80, washer_cap=40000000, dryer_cap=14000000,
                    year=2026, region='서울특별시',
                    url='https://www.seoul.go.kr/news/news_report.do?nttNo=455426&srchCtgry=471')
PUBLIC_STUDY = dict(sites=36, before_kg=21973, after_kg=9192,
                    period='2023–2024년 지원 세탁업체 · 연간 배출 추정',
                    url='https://si.re.kr/bbs/view.do?key=2024100039&pstSn=2602040006')


def calculate(fields):
    """Use matched annual boundaries. Missing inputs propagate as unavailable."""
    mode = fields.get('mode', 'material')
    if mode not in MODES:
        raise ValueError('계산할 세탁소 평가 항목을 확인해 주세요.')
    for key in SPECS.keys() & fields.keys():
        value = fields[key]
        unit = SPECS[key][1]
        if (type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1e15
                or (unit == '%' and value > 100)
                or (key in COUNTS and int(value) != value)):
            raise ValueError(f'{SPECS[key][0]}에 적용할 {unit} 값을 확인해 주세요.')

    if mode == 'ledger':
        return {key: fields.get(key) for key in LEDGER_FIELDS}

    def multiply(a, b, divisor=1):
        x, y = fields.get(a), fields.get(b)
        return x * y / divisor if x is not None and y is not None else None

    def delta(before, after):
        return before - after if before is not None and after is not None else None

    quantity_keys = {arm: arm+('_purchase_l' if mode == 'evidence' else '_l') for arm in ('base', 'policy')}
    amounts = {arm: multiply(key, arm+'_content', 1000) for arm, key in quantity_keys.items()}
    air = {arm: amount * fields[arm+'_air'] / 100
           if amount is not None and arm+'_air' in fields and mode != 'evidence' else None
           for arm, amount in amounts.items()}
    mix, always, gain = None, None, None
    if mode == 'operation' and air['policy'] is not None and 'incremental_recovery' in fields:
        potential = air['policy']
        rate = fields['incremental_recovery'] / 100
        always = potential * (1 - rate)
        if 'working_share' in fields:
            share = fields['working_share'] / 100
            mix = potential * (1 - share * rate)
            gain = potential * (1 - share) * rate
    # A zero device count establishes zero public equipment payments for that line.
    costs = {arm: 0 if fields.get(arm+'_count') == 0 else multiply(arm+'_count', arm+'_grant')
             for arm in DEVICES}
    total_grant = sum(costs.values()) if all(value is not None for value in costs.values()) else None
    disposal = 0 if fields.get('waste') == 0 else multiply('waste', 'disposal_rate')
    return dict(amounts=amounts, air=air, mix=mix, always=always, gap=gain,
                reduction=delta(air['base'], mix if mode == 'operation' else air['policy']),
                cost=costs, grant=total_grant, disposal=disposal)
