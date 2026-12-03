"""Ground two-area monitoring questions and retain their follow-up filters."""

from calendar import monthrange
from copy import deepcopy
from datetime import date
import re

from clicomap.data_access.neighbor_pm import load_archive
from clicomap.planning.neighbor_pm import DIRECTIONS, LABELS
from clicomap.reporting.neighbor_pm import KIND, build

from .boundary_traffic_intake import NEW
from .conversation_state import archive_result
from .provider import ProviderError
from .source_selection import select


_SEOSAN = re.compile(r'서산(?:시)?')
_DANGJIN = re.compile(r'당진(?:시)?')
_OPEN = re.compile(r'측정소|관측|바람|풍향|농도|넘어온\s*오염|유입')
_SOURCE = re.compile(r'정합|자료를\s*(?:보여|맞추|연결)|배출량\s*자료|지역\s*내부\s*배출|넘어온\s*오염|배출원별|출처|근거')
_TIMELINE = re.compile(r'날짜별|시계열|일별|그래프|날짜\s*목록')
_OBS = re.compile(r'관측|평균|비교|PM\s*2\.5|초미세먼지',re.I)
_FILTER = re.compile(r'바람.{0,25}(?:제외|빼|반대)|반대.{0,12}(?:바람|풍향)|(?:바람|풍향).{0,12}조건')
_CLEAR = re.compile(r'바람\s*(?:조건|필터)(?:을|를)?\s*(?:끄|해제|빼)|(?:방향|바람)\s*제한\s*없이|전체\s*날짜로\s*돌아')
_INLAND = re.compile(r'내륙(?:만|\s*(?:측정소|끼리))|도심(?:만|\s*(?:측정소|끼리))|동문동|합덕읍')
_COAST = re.compile(r'해안(?:만|\s*(?:측정소|끼리))|연안(?:만|\s*(?:측정소|끼리))|독곶리|송산면')
_BOTH = re.compile(r'(?:해안|연안)(?:과|와|·|\s)\s*(?:도심(?:·내륙)?|내륙)|(?:내륙|도심)(?:과|와|·|\s)\s*(?:해안|연안)|둘\s*다|두\s*그룹')
_DIR = '|'.join(sorted(DIRECTIONS,key=len,reverse=True))
_DIRECTION = re.compile(rf'(?P<word>{_DIR})(?:\s*계열)?(?:이|가|은|는|을|를|인|이\s*부는)?\s*(?:날(?:짜)?(?:을|를|만)?\s*)?(?:제외|빼|거르)')
_WIND_CITY = re.compile(r'(?P<city>서산|당진)(?:시)?(?:의|에서|에)?\s*(?:ERA5\s*)?(?:바람|풍향)(?:을|를|으로)?\s*(?:기준|사용|써|으로|만|으로\s*보)')
_DATE = r'20\d{2}-\d{2}-\d{2}'
_ISO = re.compile(rf'(?P<start>{_DATE})(?:\s*(?:~|∼|부터|–)\s*(?P<end>{_DATE}))?')
_KR_SPAN = re.compile(r'(?P<y>20\d{2})\s*년\s*(?P<m>\d{1,2})\s*월\s*(?P<d>\d{1,2})\s*일\s*(?:~|∼|부터|–)\s*(?:(?P<q>\d{1,2})\s*월\s*)?(?P<e>\d{1,2})\s*일')
_MONTH = re.compile(r'(?P<y>20\d{2})\s*년\s*(?P<m>\d{1,2})\s*(?:월\s*)?(?:\s*(?:~|∼|부터|–)\s*(?:(?P<z>20\d{2})\s*년\s*)?(?P<q>\d{1,2})\s*월|월)(?:\s*(?P<d>\d{1,2})\s*일)?')
_SEASON = re.compile(r'20\d{2}\s*년\s*(?:겨울|겨울철|동절기)')
_PERIOD_PROMPT = ('어느 기간을 볼까요? 2024년 12월~2025년 2월과 2025년 12월의 관측을 보관하고 있습니다. '
                  '바람 방향까지 비교하려면 2025년 1월을 선택해 주세요.')
_WIND_PROMPT = ('어느 방향의 바람이 부는 날을 제외할까요? 예를 들어 ‘서풍 계열 제외’라고 답하면, '
                '서쪽에서 불어오는 방향을 중심으로 ±45°인 날을 제외합니다.')


def _period(text):
    if match := _ISO.search(text):
        return match, [date.fromisoformat(match['start']).isoformat(), date.fromisoformat(match['end'] or match['start']).isoformat()]
    if match := _KR_SPAN.search(text):
        year,month,day,end_month,end = (int(match[k]) if match[k] else None for k in ('y','m','d','q','e'))
        return match, [date(year,month,day).isoformat(), date(year,end_month or month,end).isoformat()]
    if match := _MONTH.search(text):
        year,month,end_year,end_month,day = (int(match[k]) if match[k] else None for k in ('y','m','z','q','d'))
        if day is not None:
            stamp=date(year,month,day).isoformat()
            return match,[stamp,stamp]
        end_year,end_month=end_year or year,end_month or month
        return match,[date(year,month,1).isoformat(),date(end_year,end_month,monthrange(end_year,end_month)[1]).isoformat()]
    return None,None


def _extract(text):
    items={}

    def take(key,value,match):
        items[key]=dict(key=key,value=value,quote=match[0],label=LABELS[key])

    for key, pattern, value in (('city_seosan',_SEOSAN,'서산시'),('city_dangjin',_DANGJIN,'당진시')):
        if match := pattern.search(text):
            take(key,value,match)
    match,period=_period(text)
    if match:
        take('period',period,match)
    elif match := _SEASON.search(text):
        take('season',match[0],match)
    for group,pattern in (('both',_BOTH),('coastal',_COAST),('inland',_INLAND)):
        if match := pattern.search(text):
            take('group',group,match)
            break
    if match := _CLEAR.search(text):
        take('wind',None,match)
        take('filter_intent',False,match)
    elif match := _DIRECTION.search(text):
        take('wind',match['word'],match)
        take('filter_intent',True,match)
    elif match := _FILTER.search(text):
        take('filter_intent',True,match)
    if match := _WIND_CITY.search(text):
        take('wind_city','44210' if match['city']=='서산' else '44270',match)
    for intent,pattern in (('sources',_SOURCE),('timeline',_TIMELINE),('observe',_OBS)):
        if match := pattern.search(text):
            take('intent',intent,match)
            break
    return items


def try_respond(previous,text,*,config=None):
    previous=previous or {}
    active=previous.get('route')==KIND and not NEW.search(text)
    opening=not NEW.search(text) and _SEOSAN.search(text) and _DANGJIN.search(text) and _OPEN.search(text)
    if not (active or opening):
        return None
    if active and not (opening or _SEOSAN.search(text) or _DANGJIN.search(text) or _OPEN.search(text) or _SOURCE.search(text)
                       or _TIMELINE.search(text) or _ISO.search(text) or _MONTH.search(text) or _BOTH.search(text)
                       or _COAST.search(text) or _INLAND.search(text) or _DIRECTION.search(text) or _SEASON.search(text)):
        return None
    if active and not opening and re.search(r'교체\s*비용|지원금|사업\s*예산|운행\s*제한',text) and not _SOURCE.search(text):
        return None

    from .conversation import new_state

    old=deepcopy(previous or new_state())
    archive_result(old)
    base=old['fields'] if active else {}
    state=new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if base else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='비교 기간과 측정소를 고정하고 날짜마다 같은 기준을 적용합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    try:
        items=_extract(text)
        if not items:
            return reply(_WIND_PROMPT,_WIND_PROMPT)
        updates={key:item['value'] for key,item in items.items()}
        fields={**base,**updates}
        if 'period' in items:
            fields.pop('season',None)
        if 'season' in items:
            fields.pop('period',None)
        if 'intent' not in items and updates.keys() & {'period','group','wind','wind_city','filter_intent','season'}:
            fields['intent']='observe'
        confirmed=select(text,list(items.values()),
                         '비교하는 두 도시, 관측 기간, 측정소 그룹, 제외할 바람 방향과 자료 종류를 원문에서 확인하세요.',
                         config) if config is not None else []
        result=build(fields,state['question'],load_archive())
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 이번 조건을 확인하지 못했습니다. 앞선 계산은 기록에 보관했습니다.',
                     '비교 날짜, 측정소 또는 제외할 바람 방향을 다시 알려주세요.')
    except (ValueError, OSError) as error:
        prompt = str(error) if '알려주세요' in str(error) else _PERIOD_PROMPT
        return reply(prompt,prompt)

    state['fields']=fields
    if confirmed:
        applied={row['key']:row['value'] for row in confirmed}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='비교 관측의 지역, 기간과 필터를 원문에서 확인') for row in confirmed])
    sources=fields.get('intent')=='sources'
    if fields.get('period') or sources:
        state['result']=result
    answers=[result['summary']]
    if _SOURCE.search(text) or re.search(r'정책\s*효과|산업\s*가동|기여율|넘어온',text):
        answers.append('사업장 영향량을 구하려면 같은 날짜의 시설별 가동·배출 기록과 바람 경로, 배출원을 바꿔 돌린 대기모의가 필요합니다.')
    prompt=None
    if not fields.get('period') and not sources:
        prompt=_PERIOD_PROMPT
    elif fields.get('filter_intent') and not fields.get('wind') and not sources:
        prompt=_WIND_PROMPT
    elif fields.get('wind') and not result['document']['work']['wind_days'] and not sources:
        prompt='이 기간에 쓸 수 있는 바람 자료가 없습니다. 바람 제외 비교는 2025년 1월 기간으로 바꿔 주세요.'
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers),prompt)
