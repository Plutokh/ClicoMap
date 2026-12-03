"""Read dates and separate forecast issue time from observation availability."""

from datetime import date, datetime, timedelta, timezone
import re

from clicomap.planning.forecast_availability import KST, TIME_LABELS


NEW = re.compile(r'새\s*질문|처음부터|다른\s*정책')
_ASK = re.compile(r'(?:발표|발행|생성)\s*(?:당시|시각|시점|시간|때)|(?:입수|도착|공개|확정|발표|발행|생성).{0,8}(?:시각|시점|시간)|(?:미확정|잠정|확정\s*전).{0,15}(?:관측|자료|입력)|(?:입력|사용|이용).{0,15}(?:가능|가용).{0,8}(?:시각|시점|당시)|(?:원장|자료).{0,12}생성\s*(?:일|시)|(?:발표|발행|입수|도착|공개).{0,8}(?:20\d{2}|\d{1,2}:\d{2})',re.I)
_FORECAST = re.compile(r'예보|예측|전망|관측\s*자료|PM\s*2\.5|초미세먼지|관측.{0,15}(?:입수|도착|시각|시점|확정)',re.I)
_AUDIT = re.compile(r'(?:발표|발행)\s*(?:당시|시각|시간|때)|(?:공개|발표|발행)\s*시점.{0,20}(?:알\s*수|확인|언제)|'
                    r'(?:입수|도착|공개|공표|수신).{0,9}(?:시각|시점|시간).{0,20}(?:없|않|모르|확인|알려|알\s*수)|'
                    r'(?:원장|기록|자료).{0,12}생성\s*(?:일|시)|(?:입수|도착|수신).{0,15}언제',re.I)
_TIME_ROLE = re.compile(r'(?P<issue>(?:예보\s*|예측\s*)?(?:발표|발행)\s*(?:시각|시간|시점)?)|'
                        r'(?P<preliminary>잠정(?:치|본)?\s*(?:관측(?:치|값|자료)?|자료)?\s*(?:입수|도착|공개)\s*(?:시각|시점|시간)?)|'
                        r'(?P<final>확정(?:치|본)?\s*(?:관측(?:치|값|자료)?|자료)?\s*(?:입수|도착|공개)\s*(?:시각|시점|시간)?)|'
                        r'(?P<received>(?:관측(?:치|값|자료)?\s*|자료\s*)?(?:입수|도착|공개)\s*(?:시각|시점|시간)?)')
_DATE = r'(?P<year>20\d{2})\s*(?:[-./]\s*|년\s*)(?P<month>\d{1,2})\s*(?:[-./]\s*|월\s*)(?P<day>\d{1,2})\s*일?'
_TIME = re.compile(rf'{_DATE}\s*(?:T\s*|오전\s*|오후\s*)?(?P<hour>\d{{1,2}})(?::\s*(?P<minute>\d{{2}})|\s*시\s*(?:(?P<minute_kr>\d{{1,2}})\s*분)?)'
                   r'\s*(?P<tz>KST|UTC|한국\s*시간|Z|[+-]\d{2}:\d{2})?(?!\d|:\d)',re.I)
_PRECISION = re.compile(r'\d{1,2}\s*[:시]\s*\d{1,2}|\d{1,2}\s*시')
_OBS_DATE = re.compile(rf'(?:측정|관측)\s*(?:(?:집계|기준)\s*)?(?:일자|날짜|일)(?:은|는|이|가|을|를|:)?\s*{_DATE}')
_TARGET = re.compile(_DATE)
_SCOPE_LIMIT = re.compile(r'\s*(?:~|∼|부터|에서\s*\d|아니라|말고|이후|이전|쯤|경\s*(?:[,.!?]|$))')
_NAMES = {'issue':'issued_at','preliminary':'preliminary_at','final':'final_at','received':'received_at'}


def starts(text):
    return not NEW.search(text) and bool(_FORECAST.search(text) and (
        _AUDIT.search(text) or _TIME_ROLE.search(text) and _TIME.search(text)))


def follows(text):
    return bool(_ASK.search(text) or _TIME_ROLE.search(text) or _TARGET.search(text))


def purpose(text):
    return _ASK.search(text)


def _date(match):
    try:
        return date(*(int(match[name]) for name in ('year','month','day')))
    except ValueError as error:
        raise ValueError('달력에 있는 날짜를 다시 알려주세요.') from error


def _clock(match):
    raw=match['tz']
    zone=raw.upper() if raw else ''
    tz=KST
    if zone in ('UTC','Z'):
        tz=timezone.utc
    elif zone.startswith(('-','+')):
        hour,minute=map(int,zone[1:].split(':'))
        if hour>14 or minute>=60 or hour==14 and minute:
            raise ValueError('타임존 오프셋을 확인해 주세요. 예 · KST 또는 +09:00.')
        tz=timezone((1 if zone[0]=='+' else -1)*timedelta(hours=hour,minutes=minute))
    hour=int(match['hour'])
    if re.search(r'오[전후]',match[0]):
        if not 1<=hour<=12:
            raise ValueError('오전·오후 표기는 1~12시로 알려주세요.')
        hour=hour%12+(12 if '오후' in match[0] else 0)
    try:
        point=datetime.combine(_date(match),datetime.min.time(),tz).replace(hour=hour,minute=int(match['minute'] or match['minute_kr'] or 0))
    except ValueError as error:
        raise ValueError('올바른 날짜와 시·분을 다시 알려주세요.') from error
    return dict(at=point.astimezone(KST).isoformat(),assumed_kst=raw is None)


def extract(text):
    items, occupied={},[]

    def keep(key,value,start,end,label):
        if key in items:
            raise ValueError(f'{label}에 적용할 한 값을 알려주세요.')
        items[key]=dict(key=key,value=value,quote=text[start:end],label=label)
        occupied.append((start,end))

    matches=list(_TIME_ROLE.finditer(text))
    for index,role in enumerate(matches):
        limit=matches[index+1].start() if index+1<len(matches) else len(text)
        chunk=text[role.end():limit]
        value_text=chunk.lstrip(' :：=은는이을가를')
        stamp=_TIME.match(value_text)
        if not stamp:
            if _TARGET.match(value_text):
                raise ValueError('비교하려는 날의 시·분까지 알려주세요. 예 · 예보 발표 2026-03-04 09:00 KST.')
            if _PRECISION.search(chunk) and not _TIME.search(chunk):
                raise ValueError('시각의 날짜를 함께 알려주세요. 예 · 예보 발표 2026-03-04 09:00 KST.')
            continue
        offset=limit-len(value_text)
        end=offset+stamp.end()
        if stamp['tz'] is None and re.match(r'\s*(?:[A-Z]{2,5}\b|[+-]\d)',text[end:]):
            raise ValueError('시간대를 KST, UTC 또는 +09:00 같은 오프셋으로 알려주세요.')
        if _SCOPE_LIMIT.match(text,end):
            raise ValueError('비교할 시각 하나를 날짜·시·분으로 알려주세요.')
        key=_NAMES[role.lastgroup]
        keep(key,_clock(stamp),role.start(),end,TIME_LABELS[key])
    if match:=_OBS_DATE.search(text):
        keep('observation_date',_date(match).isoformat(),*match.span(),'관측 집계일')
    leftovers=[m for m in _TARGET.finditer(text) if not any(a<=m.start() and m.end()<=b for a,b in occupied)]
    if len(leftovers)>1 or any(_SCOPE_LIMIT.match(text,m.end()) for m in leftovers):
        raise ValueError('원장에서 확인할 예보 대상일을 한 날짜로 알려주세요.')
    if leftovers:
        match=leftovers[0]
        keep('target_date',_date(match).isoformat(),*match.span(),'예보 대상일')
    return items
