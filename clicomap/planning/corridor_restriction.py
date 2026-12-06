"""Keep point observations, eligible crossings, and detoured emissions separate."""

from datetime import date, timedelta
from functools import lru_cache
import json
from math import fsum, isfinite
from pathlib import Path


STATION_DIRECTIONS = {'both':'양방향','toward_posco':'선릉역 → 포스코사거리','toward_seolleung':'포스코사거리 → 선릉역'}
DIRECTIONS = {**STATION_DIRECTIONS,'east':'동쪽 방향','west':'서쪽 방향','north':'북쪽 방향','south':'남쪽 방향'}
SCALARS = {
    'traffic_total': ('시행기간 전체 통행량','대'),
    'grade_pct': ('전체 통행 중 5등급 비중','%'),
    'exempt_pct': ('5등급 통행 중 면제 비중','%'),
    'eligible_total': ('시행기간 면제 제외 5등급 통행량','대'),
    'compliance': ('준수율','%'), 'after_compliance': ('변경 준수율','%'),
    'cancel_pct': ('준수 통행 중 미운행 비중','%'), 'detour_pct': ('준수 통행 중 우회 비중','%'),
    'segment_km': ('원래 제한구간 거리','km'), 'detour_km': ('기준안 우회구간 거리','km'),
    'extra_km': ('변경안 우회거리 증가','km'),
    'original_ef': ('원래 구간 5등급 NOx 계수','g/km'), 'detour_ef': ('우회구간 5등급 NOx 계수','g/km'),
}
CALENDAR = dict(title='우주항공청 · 2027년 월력요항',url='https://www.kasa.go.kr/prog/plcyBrf/brief/kor/sub01_01_04/view.do?plcyBrfNo=431')
SEOUL = dict(title='서울시 · 5등급 차량 운행제한 제도 현황',url='https://news.seoul.go.kr/env/archives/505710')
POINT = dict(title='서울시 TOPIS · 교통량 조사 지점과 공개자료',url='https://topis.seoul.go.kr/refRoom/openRefRoom_2.do')


@lru_cache(maxsize=1)
def load_seolleung():
    path = Path(__file__).resolve().parents[1]/'data/static/topis_seolleung_2025_01.json'
    return json.loads(path.read_text('utf-8'))


def active_days(fields):
    if 'dates' in fields:
        parsed = sorted({date.fromisoformat(day) for day in fields['dates']})
        if not 1<=len(parsed)<=31 or len(parsed)!=len(fields['dates']):
            raise ValueError('서로 다른 시행일을 1~31개 알려주세요.')
        return [day.isoformat() for day in parsed]
    if fields.get('first_workdays'):
        year,month,count = fields['first_workdays']
        if (year,month)!=(2027,1):
            return []
        start = date(year,month,1)
        days = [start+timedelta(days=i) for i in range(1,31)]
        weekdays = [day.isoformat() for day in days if day.weekday()<5]
        if not 1<=count<=len(weekdays):
            raise ValueError('2027년 1월의 첫 평일 수를 1~'+str(len(weekdays))+'일 범위로 알려주세요.')
        return weekdays[:count]
    return []


def historical_counts(hours, direction):
    data = load_seolleung()
    first,last = hours
    required = ('toward_posco','toward_seolleung') if direction=='both' else (direction,)
    rows = []
    for day, row in data['days'].items():
        if row['workday']:
            values = [value for key in required for value in row[key][first:last]]
            rows.append({'day':day,'count':None if any(value is None for value in values) else sum(values)})
    valid = [row['count'] for row in rows if row['count'] is not None]
    return dict(rows=rows,days=len(valid),expected=len(rows),total=sum(valid),
                mean=sum(valid)/len(valid) if valid else None,source=data['source'])


def _validate(fields):
    for key,(label,unit) in SCALARS.items():
        if key not in fields:
            continue
        value = fields[key]
        upper = 100 if unit=='%' else 1e9
        lower = -1e4 if key=='extra_km' else 0
        if type(value) not in (int,float) or not isfinite(value) or not lower<=value<=upper:
            raise ValueError(f'{label}은 {lower:g}~{upper:g} {unit} 범위여야 합니다.')
        if unit=='대' and int(value)!=value:
            raise ValueError(f'{label}은 정수 대수로 알려주세요.')
    if fields.get('cancel_pct',0)+fields.get('detour_pct',0)>100+1e-9:
        raise ValueError('준수 통행 중 미운행 비중과 우회 비중의 합은 100% 이하여야 합니다.')
    if 'detour_km' in fields and fields['detour_km']+fields.get('extra_km',0)<0:
        raise ValueError('변경한 우회구간의 전체 길이는 0 이상이어야 합니다.')
    if hours:=fields.get('hours'):
        if len(hours)!=2 or any(type(h) is not int for h in hours) or not 0<=hours[0]<hours[1]<=24:
            raise ValueError('출근 시간대를 0~24시 사이의 정각으로 알려주세요. 예를 들어 오전 7시~10시입니다.')
    if 'direction' in fields and fields['direction'] not in DIRECTIONS:
        raise ValueError('조사 지점의 어느 방향 통행량인지 알려주세요.')
    for key,value in fields.get('observations',{}).items():
        date.fromisoformat(key)
        if value is not None and (type(value) is not int or not 0<=value<=1e9):
            raise ValueError('일별 교통량은 0 이상의 정수 또는 결측으로 알려주세요.')


def assess(fields):
    _validate(fields)
    days = active_days(fields)
    observations = fields.get('observations',{})
    known = [observations[day] for day in days if observations.get(day) is not None]
    work = dict(dates=days,traffic=None,traffic_basis=None,observed_count=len(known),
                observed_subtotal=sum(known),history=None,scenarios={})
    if fields.get('history') and fields.get('teheran') and fields.get('hours') and fields.get('direction') in STATION_DIRECTIONS:
        work['history'] = historical_counts(fields['hours'],fields['direction'])
    hist = work['history']
    scoped = bool(days and all(fields.get(key) for key in ('place','corridor','direction','hours')))
    if scoped and 'traffic_total' in fields:
        work.update(traffic=fields['traffic_total'],traffic_basis='user_total')
    elif scoped and len(known)==len(days):
        work.update(traffic=sum(known),traffic_basis='observed')
    elif (scoped and hist and hist['mean'] is not None and not set(days)&observations.keys()
          and all(day.startswith('2027-01-') and day!='2027-01-01' and date.fromisoformat(day).weekday()<5 for day in days)):
        work.update(traffic=hist['mean']*len(days),traffic_basis='historical')
    traffic = work['traffic']
    grade = traffic*fields['grade_pct']/100 if traffic is not None and 'grade_pct' in fields else None
    eligible = fields.get('eligible_total') if scoped else None
    if eligible is not None and traffic is not None and eligible>traffic:
        raise ValueError('면제를 뺀 5등급 통행량은 같은 범위의 전체 통행량보다 클 수 없습니다.')
    if eligible is None and grade is not None and 'exempt_pct' in fields:
        eligible = grade*(1-fields['exempt_pct']/100)
    work.update(grade=grade,eligible=eligible)
    if eligible is None:
        return work
    for side,rate_key in (('base','compliance'),('after','after_compliance')):
        if rate_key not in fields:
            continue
        obey = eligible*fields[rate_key]/100
        scenario = dict(obey=obey,continue_in_corridor=eligible-obey)
        work['scenarios'][side] = scenario
        if 'cancel_pct' in fields or not obey:
            scenario['cancelled'] = obey*fields.get('cancel_pct',0)/100
        if 'detour_pct' in fields or not obey:
            scenario['detoured'] = obey*fields.get('detour_pct',0)/100
        if not {'cancelled','detoured'}<=scenario.keys():
            continue
        cancelled,detoured = scenario['cancelled'],scenario['detoured']
        scenario['unknown_response'] = max(0,obey-cancelled-detoured)
        if {'segment_km','original_ef'}<=fields.keys() or not (cancelled or detoured):
            local = (cancelled+detoured)*fields.get('segment_km',0)*fields.get('original_ef',0)/1000
            scenario['local_nox'] = local
            if not detoured or {'detour_km','detour_ef'}<=fields.keys() and (
                    side=='base' or 'extra_km' in fields or fields.get('same_detour')):
                detour = fields.get('detour_km',0)+(fields.get('extra_km',0) if side=='after' else 0)
                additional = detoured*detour*fields.get('detour_ef',0)/1000
                scenario.update(detour_distance=detour,detour_nox=additional,net_nox=fsum((local,-additional)))
    if all('net_nox' in work['scenarios'].get(side,{}) for side in ('base','after')):
        work['net_change']=work['scenarios']['after']['net_nox']-work['scenarios']['base']['net_nox']
    return work
