"""Compare earthwork support, paused activity, and separately recorded dates."""

from calendar import monthrange
from datetime import date
from math import isfinite


SPECS = {
    'months': ('계획 토공 기간','개월'),
    'area': ('지원 대상 토공 면적','m²'),
    'area_rate': ('면적당 지원금','원/m²'),
    'hours': ('계획 적격 작업시간','시간'),
    'hour_rate': ('시간당 지원금','원/시간'),
    'stopped': ('장마로 중단한 적격 작업시간','시간'),
    'recovered': ('평가 마감 전 보충한 작업시간','시간'),
    'pm_rate': ('같은 작업의 PM10 배출계수','g/시간'),
    'tonnes': ('상하차 작업량','톤'),
    'wind': ('상하차 평균 풍속','m/s'),
    'moisture': ('토사 수분함량','%'),
    'silt': ('토사 실트함량','%'),
}
AP42 = dict(title='미국 EPA · AP-42 13.2.4 식 1과 검증 범위',
            url='https://www.epa.gov/sites/default/files/2020-10/documents/13.2.4_aggregate_handling_and_storage_piles.pdf',
            scope='골재 등 입상 물질의 상하차 낙하 · 풍속, 수분과 입경별 계수')
COST = dict(title='국토교통부 · 환경관리비의 산출기준 및 관리에 관한 지침',
            url='https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq=2100000149175',
            scope='제6조 · 설치·운영·철거의 비용 구성과 사용실적 확인. 공공지원 단가와는 별개.')
RAIN = dict(title='기상청 · 종관기상관측(ASOS) 강수 자료',
            url='https://data.kma.go.kr/data/grnd/selectAsosRltmList.do?pgmNo=36',
            scope='인천 관측 지점 112의 강수는 작업일보와 대조할 수 있는 보조 근거')
TRANSFER = '토사 상하차 AP-42 적용'
K = {'PM10':.35,'PM2.5':.053}
EVENTS = {'payment':'실제 집행일','operation':'장비 가동 시작일','observed':'최초 저감 확인일'}


def start_window(fields):
    month = fields.get('start_month')
    if month is None:
        return None
    months = fields.get('months')
    year, day = fields.get('start_year'), fields.get('start_day')
    if not 1 <= month <= 12 or year is not None and not 1900 <= year <= 2198:
        raise ValueError('토공 시작 연도와 월을 확인해 주세요.')
    if day is not None:
        first = date(year,month,day)
        if months is None:
            return dict(start=first.isoformat(),end=None)
        finish, offset = divmod(month-1+int(months),12)
        end = date(year+finish,offset+1,min(day,monthrange(year+finish,offset+1)[1]))
        return dict(start=first.isoformat(),end=end.isoformat(),exact=True)
    start = f'{year:04d}-{month:02d}' if year else f'{month}월'
    if months is None:
        return dict(start=start,end=None)
    finish, offset = divmod(month+int(months)-2,12)
    end = f'{year+finish:04d}-{offset+1:02d}' if year else ('다음 해 ' if finish==1 else f'{finish}년 뒤 ' if finish else '')+f'{offset+1}월'
    return dict(start=start,end=end,exact=False)


def drop_factor(k,wind,moisture):
    """AP-42 13.2.4 Eq. 1, kg per metric tonne at an open drop point."""
    return k*.0016*(wind/2.2)**1.3/(moisture/2)**1.4


def assess(fields):
    for key,(label,_) in SPECS.items():
        if key in fields and (not isfinite(fields[key]) or fields[key] < 0 or fields[key] > 1e12):
            raise ValueError(label+'의 입력값과 단위를 확인해 주세요.')
    months = fields.get('months')
    if months is not None and (months != int(months) or not 1 <= months <= 120):
        raise ValueError('계획 토공 기간은 1~120개월의 정수로 알려주세요.')
    if fields.get('area') == 0:
        raise ValueError('적용할 토공 면적은 0보다 커야 합니다.')
    limits = {'wind':(.6,6.7), 'moisture':(.25,4.8), 'silt':(.44,19)}
    for key,(low,high) in limits.items():
        if fields.get('ap42') and key in fields and not low <= fields[key] <= high:
            raise ValueError(f'{SPECS[key][0]}은 AP-42 식의 검증 범위 {low:g}~{high:g}{SPECS[key][1]} 안에서 적용합니다.')
    hours, stopped, recovered = (fields.get(key) for key in ('hours','stopped','recovered'))
    if hours is not None and stopped is not None and stopped > hours:
        raise ValueError('중단한 적격 시간은 계획 적격 작업시간 이하여야 합니다.')
    if stopped is not None and recovered is not None and recovered > stopped:
        raise ValueError('보충 작업시간은 이번 장마로 중단한 시간 이하여야 합니다.')

    def multiply(key_a, key_b):
        return fields[key_a]*fields[key_b] if {key_a,key_b} <= fields.keys() else None

    deferred = stopped-recovered if None not in (stopped,recovered) else None
    actual = hours-deferred if None not in (hours,deferred) else None
    pm_original = multiply('hours','pm_rate')
    pm_after = actual*fields['pm_rate']/1000 if actual is not None and 'pm_rate' in fields else None
    transfer = {}
    if fields.get('ap42') and {'tonnes',*limits} <= fields.keys():
        for species,k in K.items():
            factor = drop_factor(k,fields['wind'],fields['moisture'])
            transfer[species] = dict(factor=factor,mass=factor*fields['tonnes'])
    date_rows = {}
    for name,values in sorted(fields.get('events',{}).items()):
        paid, operation, observed = (date.fromisoformat(values[key]) if key in values else None for key in EVENTS)
        if operation and observed and observed < operation:
            raise ValueError(f'{name}의 저감 확인일이 장비 가동일보다 앞섭니다. 같은 장비의 날짜를 확인해 주세요.')
        date_rows[name] = {**values,'lag':(observed-paid).days if observed and paid else None}
    area_award, hour_award = multiply('area','area_rate'), multiply('hours','hour_rate')
    return dict(window=start_window(fields), area_award=area_award, hour_award=hour_award,
                difference=hour_award-area_award if None not in (area_award,hour_award) else None,
                deferred=deferred, actual=actual, pm_original=pm_original/1000 if pm_original is not None else None,
                pm_after=pm_after, pm_deferred=deferred*fields['pm_rate']/1000 if deferred is not None and 'pm_rate' in fields else None,
                actual_award=actual*fields['hour_rate'] if actual is not None and 'hour_rate' in fields else None,
                transfer=transfer, events=date_rows)


def missing(fields):
    mode = fields['mode']
    if mode == 'evidence':
        return (), ''
    if mode == 'timeline':
        events = fields.get('events',{})
        if not events or any(not {'payment','observed'} <= row.keys() for row in events.values()):
            return ('events',), '업체별 실제 집행일과 최초 저감 확인일을 연·월·일로 알려주세요. 장비 가동 시작일도 있으면 함께 표시합니다.'
        return (), ''
    if mode == 'transfer' and not fields.get('ap42'):
        return ('ap42',), '계근표의 질량과 같은 작업의 풍속·수분·실트를 갖춘 야외 토사 상하차인가요? 예비 추정이면 “토사 상하차 AP-42 적용”을 선택해 주세요.'
    keys = {'support':('area','area_rate','hours','hour_rate'),
            'rain':('hours','stopped','recovered','pm_rate'),
            'transfer':('tonnes','wind','moisture','silt')}[mode]
    for key in keys:
        if key not in fields:
            label, unit = SPECS[key]
            prompt = '장마로 중단한 시간 중 원래 평가 마감일까지 몇 시간을 보충하나요? 보충하지 않으면 0시간으로 알려주세요.' if key=='recovered' else f'{label}을 {unit} 기준으로 알려주세요.'
            return (key,), prompt
    return (), ''
