"""Bind dates and rates to a stated alternative and generating unit."""

from datetime import date
import re

from .extraction_grounding import NEG, NUM, number_value
from .shore_cost_boundary_question import ATTACH, TAIL


OPEN = re.compile(r'영흥|옹진')
TOPIC = re.compile(r'예방\s*정비|정비|재가동|기동\s*및\s*정지|가동\s*중단')
UNIT = re.compile(r'(?:대안\s*)?([AB])\s*(?:안)?\s*[,·:]?\s*#?\s*(\d{1,2})\s*호기',re.I)
DATE = r'20\d{2}-\d{1,2}-\d{1,2}'
VALUE = {
    'normal':(r'정상\s*(?:운전\s*)?배출(?:량)?',r'kg\s*/\s*(?:일|d)'),
    'excess':(r'재가동\s*추가\s*(?:배출(?:량)?)?',r'kg\s*/\s*(?:일|d)'),
}
DAY = {'이틀':2,'하루':1,'사흘':3}
POLLUTANTS = {'NOx':r'NO\s*x|질소산화물','SOx':r'SO\s*x|황산화물','총먼지':r'총\s*먼지|TSP',
              'PM10':r'PM\s*10','PM2.5':r'PM\s*2\.5'}


def matches(text):
    return bool(OPEN.search(text) and TOPIC.search(text) and re.search(r'발전|호기|굴뚝',text))


def _event(case,unit,body):
    values = dict(case=case.upper(),unit=int(unit))
    dates = re.findall(DATE,body)
    if len(dates)>1 or re.search(r'\d{1,2}:\d{2}|\d+\s*(?:시간|시\b)',body):
        raise ValueError('호기별 정지 시작일을 하나 지정하고, 정지·재가동 기간을 하루 단위로 알려주세요.')
    if dates:
        date_parts = [int(part) for part in dates[0].split('-')]
        values['start'] = date(*date_parts).isoformat()
    for key,label in (('stop','정지'),('restart','재가동')):
        matches = list(re.finditer(rf'(?:{label}\s*(?:일수|기간)?{ATTACH}(\d{{1,3}})\s*일|(\d{{1,3}})\s*일\s*{label})(?![0-9])',body))
        days = {int(match[1] or match[2]) for match in matches if not re.match(NEG,body[match.end():])}
        if len(days)>1:
            raise ValueError('대안·호기의 정지 또는 재가동 일수를 하나로 알려주세요.')
        if days:
            values[key] = days.pop()
    for key,(label,unit_pattern) in VALUE.items():
        valid = [m for m in re.finditer(rf'{label}{ATTACH}({NUM})\s*(?:{unit_pattern})(?![a-z])',body,re.I)
                 if not re.match(NEG,body[m.end():])]
        numbers = {number_value(m[1]) for m in valid}
        if len(numbers)>1 or any(re.match(TAIL,body[m.end():]) for m in valid):
            raise ValueError('대안·호기의 정상 또는 추가 배출률을 하나씩 알려주세요.')
        if numbers:
            values[key] = numbers.pop()
    if values.get('restart')==0:
        values.setdefault('excess',0)
    return values


def read(text,put,previous):
    if ambient:=re.search(r'정비\s*기간.{0,45}(?:관측|주변\s*농도|대기\s*농도)|(?:관측|주변\s*농도).{0,40}(?:정비\s*기간|다른\s*날)',text):
        put('maintenance_ambient',True,ambient[0],'측정소의 대기농도 비교')
    only_generation = re.search(r'발전량만\s*(?:있|가지고|알고)',text)
    if only_generation:
        put('maintenance_generation_only',True,only_generation[0],'제공 가능한 자료는 발전량')
    explicit_review = re.search(r'(?:공개|공표|기존|실제).{0,38}(?:뒷받침|증명|확인|일지|원장)|(?:정비|재가동).{0,28}자료\s*대조',text)
    if explicit_review and not only_generation:
        put('maintenance_review',True,explicit_review[0],'공개 정비·운전 자료 대조')
        if not ambient and previous.get('maintenance_ambient'):
            put('maintenance_ambient',False,explicit_review[0],'공개 운전자료 대조')
    elif match:=re.search(r'대안\s*계산|일정\s*계산|시나리오로\s*돌아',text):
        put('maintenance_review',False,match[0],'입력 일정 계산으로 전환')
        if not ambient and previous.get('maintenance_ambient'):
            put('maintenance_ambient',False,match[0],'굴뚝 시나리오 계산')
    if match:=re.search(r'(20\d{2})\s*년',text):
        put('maintenance_year',int(match[1]),match[0],'사용자가 지정한 평가 연도')
    named = [(code,match[0]) for code,pattern in POLLUTANTS.items() if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():])]
    if len(named)>1:
        raise ValueError('이번 일정에 적용할 정상 및 추가 kg/일의 물질을 하나 지정해 주세요.')
    if named:
        put('maintenance_pollutant',named[0][0],named[0][1],'굴뚝 배출 물질')
    if match:=re.search(r'한\s*호기씩.{0,34}동시|(?:두|2개)\s*대안|대안\s*A.{0,50}대안\s*B',text,re.I):
        put('maintenance_compare',True,match[0],'두 대안 비교')
    if match:=re.search(r'(?:재가동|다시\s*가동)(?:할\s*때|\s*후)?\s*(이틀|하루|사흘)(?:간|\s*동안)?',text):
        put('restart_hint',DAY[match[1]],match[0],'검토할 재가동 기간(일)')

    matches_in_text = list(UNIT.finditer(text))
    event_edits = []
    for index,match in enumerate(matches_in_text):
        end = matches_in_text[index+1].start() if index+1<len(matches_in_text) else len(text)
        event = _event(match[1],match[2],text[match.end():end])
        if len(event)>2:
            event_edits.append(event)
    if not matches_in_text and len(previous.get('maintenance_events',[]))==1:
        old = previous['maintenance_events'][0]
        event = _event(old['case'],old['unit'],text)
        if len(event)>2:
            event_edits.append(event)
    if event_edits:
        put('maintenance_event_edits',event_edits,text,'대안·호기별 날짜, 정지·재가동과 배출률')
        if not ambient and previous.get('maintenance_ambient'):
            put('maintenance_ambient',False,text,'굴뚝 시나리오 계산')
        if not explicit_review or only_generation:
            put('maintenance_review',False,text,'입력 일정 계산')


def merge(fields,updates):
    result = {**fields,**updates}
    edits = result.pop('maintenance_event_edits',[])
    events = [row.copy() for row in fields.get('maintenance_events',[])]
    if (new:=updates.get('maintenance_pollutant')) and fields.get('maintenance_pollutant') not in (None,new):
        for row in events:
            row.pop('normal',None)
            row.pop('excess',None)
    for edit in edits:
        candidates = [row for row in events if row['case']==edit['case'] and row['unit']==edit['unit'] and
                      (not edit.get('start') or row.get('start') in (None,edit['start']))]
        if len(candidates)>1:
            raise ValueError('같은 대안·호기에 여러 일정이 있습니다. 수정할 정지 시작일을 YYYY-MM-DD로 알려주세요.')
        if candidates:
            candidates[0].update(edit)
        else:
            events.append(edit.copy())
    if 'restart_hint' in result:
        for row in events:
            row.setdefault('restart',result['restart_hint'])
    if len(events)>12:
        raise ValueError('한 비교에서 최대 12개 정지·재가동 일정을 검토할 수 있습니다.')
    if events:
        result['maintenance_events'] = events
    return result
