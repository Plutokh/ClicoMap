"""Connect verified classroom and operating inputs to the indoor balances."""

from copy import deepcopy
import re

from clicomap.planning.classroom_ventilation import COUNTS,FIELDS,KIND,compare,validate
from clicomap.reporting.classroom_ventilation import build
from .conversation_state import archive_result,result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import is_region_reply,resolve
from .source_selection import select


NUM=r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP=r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
PLACE=re.compile(r'어린이집|유치원|보육실|교실')
AIR=re.compile(r'급기\s*필터|외기\s*(?:공급|량)|(?:기계|환기)\s*환기')
RESET=re.compile(r'새\s*(?:대화|질문)|처음부터|다른\s*정책')
WORDS=dict(zip('한 두 세 네 다섯 여섯 일곱 여덟 아홉 열'.split(),range(1,11),strict=True))
TIME=r'(?:(오전|오후)\s*)?(\d{1,2})(?:\s*시(?:\s*(\d{1,2})\s*분)?|:(\d{2}))'
WINDOW=re.compile(TIME+r'\s*(?:부터|~|–)\s*'+TIME)
PM=r'PM\s*2\.5|초미세먼지'
CO=r'CO[₂2]|이산화탄소'
VOL=r'm³|m3|㎥'
FLOW=rf'(?:{VOL})\s*/\s*(?:h|시간)'
CONC=rf'(?:µg|μg|ug|㎍)\s*/\s*(?:{VOL})'
FORMS = {
    'facilities':(r'대상 시설 수','곳|개소'), 'hours':(r'재실\s*(?:비교\s*)?시간','시간|h'),
    'volume':(r'교실\s*(?:체적|부피)',VOL), 'base_flow':(r'(?:기존|기준)\s*(?:기계\s*)?외기량',FLOW),
    'vent_flow':(r'(?:환기\s*조정안|환기\s*확대안|대안)\s*(?:기계\s*)?외기량',FLOW),
    'high_flow':(r'(?:고농도\s*(?:때|시간의?|구간의?)|감축안)\s*(?:기계\s*)?외기량',FLOW),
    'leak':(r'(?:비여과\s*)?침기량',FLOW), 'penetration':(r'침기\s*(?:입자\s*)?통과율','%'),
    'base_filter':(rf'(?:기존|기준)\s*급기\s*필터\s*(?:{PM})?\s*(?:제거율|효율)','%'),
    'new_filter':(rf'(?:새|교체안)\s*급기\s*필터\s*(?:{PM})?\s*(?:제거율|효율)','%'),
    'cadr':(r'(?:실내\s*)?재순환\s*(?:유효\s*)?CADR',FLOW), 'deposition':(rf'(?:{PM})?\s*침착률',r'회\s*/\s*(?:h|시간)|1\s*/\s*h|h⁻¹'),
    'pm_initial':(rf'초기\s*(?:실내\s*)?(?:{PM})',CONC), 'pm_out':(rf'(?:보통|평상시)\s*외기\s*(?:{PM})',CONC),
    'pm_high':(rf'고농도\s*구간\s*외기\s*(?:{PM})',CONC), 'pm_source':(rf'실내\s*(?:{PM})\s*발생률',r'(?:µg|μg|ug|㎍)\s*/\s*(?:h|시간)'),
    'co_initial':(rf'초기\s*(?:실내\s*)?(?:{CO})','ppm'), 'co_out':(rf'외기\s*(?:{CO})','ppm'),
    'co_source':(rf'(?:총\s*)?실내\s*(?:{CO})\s*발생량',r'L\s*/\s*(?:h|시간)'),
    'children':(r'(?:교실\s*)?재실\s*(?:아동|어린이)','명'), 'adults':(r'(?:교실\s*)?재실\s*(?:성인|교사)','명'),
    'high_after':(r'재실\s*시작\s*후\s*고농도\s*시작','시간|h'), 'high_hours':(r'고농도\s*구간\s*길이','시간|h'),
    'short_minutes':(r'(?:가장\s*)?짧은\s*(?:제어[·ㆍ/ ]+재실|제어|재실)\s*(?:변화\s*)?구간','분'),
    'outside_minutes':(r'외기\s*(?:원자료\s*)?시간\s*간격','분'),
    'base_w':(r'기존\s*팬\s*소비전력','W'), 'filter_w':(r'필터\s*교체안\s*팬\s*소비전력','W'),
    'vent_w':(r'환기\s*조정안\s*팬\s*소비전력','W'), 'high_w':(r'고농도\s*감축\s*운전\s*팬\s*소비전력','W'),
    'grid':(rf'(?:소비단\s*전력|전력\s*소비단)\s*(?:{PM})\s*계수',r'g\s*/\s*kWh'),
}
REF=re.compile(r'(?:Persily|공개\s*재실)\s*(?:표\s*4\s*)?(?:CO[₂2]\s*)?(?:발생률|발생량)\s*(?:대용\s*)?(?:을|를)?\s*(?:적용(?!하지)|사용(?!하지)|써)',re.I)
AIRKOREA=re.compile(r'에어코리아\s*시간별\s*(?:자료|해상도)(?:를)?\s*(?:적용|사용|써)')
LIMIT=re.compile(r'(?:어린이집\s*)?(?:공표|국가|법정|실내공기질)\s*(?:유지\s*)?기준.{0,9}(?:같이|비교|보여|확인|조회)')


def _clock(value):
    period,h,m1,m2=value
    hour,minute=int(h),int(m1 or m2 or 0)
    if minute>=60 or period and not 1<=hour<=12 or not period and hour>24 or hour==24 and minute:
        raise ValueError('재실 시작·종료 시각을 다시 확인해 주세요.')
    if period:
        hour=hour%12+(12 if period=='오후' else 0)
    return hour*60+minute


def _collect(text,old,opening,place,code):
    rows={}

    def add(key,value,quote,label=None):
        if key in rows and rows[key]['value']!=value:
            raise ValueError((label or FIELDS[key][0])+'에 적용할 값 하나를 알려주세요.')
        if key in FIELDS and key!='place':
            validate(key,value)
        rows[key]=dict(key=key,value=value,quote=quote.strip(),label=label or FIELDS[key][0])

    if place:
        part=place.split()[-1]
        quote=part if part in text else text
        add('place',place,quote)
        add('region',code,quote,'지역 식별')
    if match:=re.search(rf'(?:어린이집|유치원|시설)\s*({NUM}|'+ '|'.join(WORDS)+r')\s*(?:곳|개소)',text):
        token=match[1]
        add('facilities',WORDS[token] if token in WORDS else number_value(token),match[0])
    for key,(name,unit) in FORMS.items():
        for match in re.finditer(rf'{name}{SEP}({NUM})\s*(?:{unit})(?![\dA-Za-z])',text,re.I):
            end=text[match.end():]
            edit=re.match(rf'\s*에서\s*({NUM})\s*(?:{unit})(?:으)?로',end,re.I)
            if not edit and re.match(r'\s*(?:~|또는|이상|이하)',end):
                raise ValueError(FIELDS[key][0]+'에 적용할 값 하나를 알려주세요.')
            value=number_value(edit[1] if edit else match[1])
            add(key,value,match[0]+(edit[0] if edit else ''))
    if match:=WINDOW.search(text):
        if re.search(r'재실|이용자|이용\s*시간|체류',text) or (old.get('clarification') or {}).get('field')=='hours':
            a,b=_clock(match.groups()[:4]),_clock(match.groups()[4:])
            if b<=a:
                raise ValueError('하루 안에서 재실 시작이 종료보다 앞서도록 알려주세요.')
            add('hours',(b-a)/60,match[0])
            add('occupied_window',f'{a//60:02d}:{a%60:02d}–{b//60:02d}:{b%60:02d}',match[0],'재실 시간대')
    if match:=REF.search(text):
        add('use_emission_ref',True,match[0],'표 4의 3–5세·30–39세 1.4met 발생률 시나리오')
    if match:=AIRKOREA.search(text):
        add('outside_hourly',True,match[0],'에어코리아 시간별 자료 해상도')
    if match:=LIMIT.search(text):
        add('show_limits',True,match[0],'어린이집 국가 유지기준 조회')
    if match:=re.search(r'(?:고농도(?:인)?\s*날|고농도\s*때).{0,15}(?:운영|재실|이용)\s*시간\s*(?:내내|전체|종일)',text):
        add('high_full',True,match[0],'고농도인 날 재실 전체에 적용')
    target=(old.get('clarification') or {}).get('field')
    if not rows and target in FORMS:
        if match:=re.fullmatch(rf'({NUM})\s*(?:{FORMS[target][1]})(?:요|이요|입니다)?[.!]?',text,re.I):
            add(target,number_value(match[1]),match[0])
    if match:=re.search(r'(?:몇\s*분|시간\s*간격|해상도).{0,25}(?:자료|필요|맞추|기록|관측)|(?:재실\s*기록|자료\s*정렬).{0,25}(?:몇\s*분|관측|간격)',text):
        add('mode','sampling',match[0],'재실·외기 자료의 시간 간격 검토')
    elif match:=re.search(r'(?:실내\s*노출|재실\s*노출).{0,30}(?:배출|전력).{0,22}(?:구분|따로|별도|다른\s*지표)',text):
        add('mode','boundary',match[0],'실내 노출과 전력 배출 구분')
    elif match:=re.search(r'(?:고농도|미세먼지\s*높은).{0,30}(?:외기량|환기량).{0,14}(?:줄|감축)|고농도\s*시간\s*감축\s*비교',text):
        add('mode','high',match[0],'고농도 시간의 외기 감축 비교')
    elif 'high_full' in rows:
        add('mode','high',rows['high_full']['quote'],'고농도일 외기 감축 비교')
    elif opening and not old.get('fields',{}).get('mode') and (match:=AIR.search(text)):
        add('mode','compare',match[0],'급기 필터·외기량 비교')
    return list(rows.values())


def _merge(prior,rows):
    updates={row['key']:row['value'] for row in rows}
    f=deepcopy(prior)
    if updates.get('region',f.get('region'))!=f.get('region') and f.get('region'):
        f={'mode':f.get('mode','compare')}
    if 'hours' in updates and 'occupied_window' not in updates:
        f.pop('occupied_window',None)
    if 'co_source' in updates:
        f.pop('use_emission_ref',None)
    if 'outside_minutes' in updates:
        f.pop('outside_hourly',None)
    if {'high_after','high_hours'} & updates.keys():
        if updates.get('high_full'):
            raise ValueError('고농도 감축을 재실 전체에 적용할지, 특정 구간에만 적용할지 알려주세요.')
        f.pop('high_full',None)
    if updates.get('high_full'):
        for key in ('high_after','high_hours'):
            f.pop(key,None)
    if updates.get('outside_hourly'):
        if updates.get('outside_minutes',60)!=60:
            raise ValueError('에어코리아 시간별 자료와 직접 입력한 해상도 중 어느 값을 쓸지 알려주세요.')
        f['outside_minutes']=60
    if updates.get('use_emission_ref'):
        if 'co_source' in updates:
            raise ValueError('직접 입력한 CO₂ 발생량과 공개 대용값 중 하나를 선택해 주세요.')
        f.pop('co_source',None)
    f.update(updates)
    return f


def _pending(f,w):
    if 'place' not in f:
        return 'place','어느 지역의 교실을 검토하나요?'
    mode=f.get('mode','compare')
    if mode!='sampling' and 'hours' not in f:
        return 'hours','시설을 실제로 이용하는 시작·종료 시각이나 총 재실 시간을 알려주세요.'
    questions=[('volume','비교할 한 교실의 체적(m³)을 알려주세요. 같은 시설 세 곳이라도 교실별 조건이 다를 수 있습니다.'),
               ('base_flow','기존 기계 외기량(m³/h)을 알려주세요. 급기 총풍량에 재순환이 섞여 있으면 외기 부분이 필요합니다.'),
               ('leak','기계 외기와 별도인 비여과 침기량(m³/h)을 알려주세요. 0은 침기를 무시하는 시나리오입니다.')]
    if mode=='sampling':
        questions.append(('short_minutes','로그에 구분해야 하는 가장 짧은 제어·재실 변화 구간(분)을 알려주세요. 외기 원자료 시간 간격도 별도로 표시할 수 있습니다.'))
    elif mode=='high':
        if not f.get('high_full'):
            questions.extend((('high_after','재실 시작 후 몇 시간에 고농도 구간이 시작되는지 알려주세요. 하루 동안 적용하면 ‘고농도인 날 재실 시간 내내’라고 답할 수 있습니다.'),
                              ('high_hours','고농도 구간이 이어지는 시간(시간)을 알려주세요.')))
        questions.extend((('high_flow','고농도 때 적용할 기계 외기량(m³/h)을 알려주세요.'),
                          ('co_initial','재실 시작 시 교실 CO₂(ppm)를 알려주세요.'),('co_out','외기 CO₂(ppm)를 알려주세요.')))
    else:
        questions.extend((('new_filter','새 급기 필터의 해당 풍량 조건 PM2.5 제거율(%)을 알려주세요.'),
                          ('vent_flow','환기 조정안의 기계 외기량(m³/h)을 알려주세요.')) if mode=='compare' else ())
        if mode=='boundary' and not {'vent_flow','new_filter'} & f.keys():
            questions.append(('vent_flow','비교할 환기 조정안의 기계 외기량이나 교체 필터의 PM2.5 제거율을 알려주세요.'))
        for key in ('pm_initial','pm_out','base_filter','penetration','cadr','deposition','pm_source'):
            label,unit=FIELDS[key]
            questions.append((key,f'{label}({unit}) 값을 알려주세요. 확인된 0과 미확인 값은 구분합니다.'))
    if missing:=next(((key,prompt) for key,prompt in questions if key not in f),None):
        return missing
    if mode=='high' and w['emission'] is None:
        return 'co_source','재실 인원의 총 CO₂ 발생량(L/h)을 알려주세요. 3–5세 아동·30–39세 성인의 1.4met 시나리오는 인원과 함께 ‘Persily CO₂ 발생률 적용’으로 선택할 수 있습니다.'
    if mode=='boundary' and 'base' not in w['energy']:
        return 'base_w','실내 노출과 전력 배출을 나누려면 기존 팬 소비전력(W)과 대안 소비전력을 각각 알려주세요.'
    if mode=='boundary' and len(w['energy'])<2:
        return None,'대안 팬 소비전력(W)을 알려주세요.'
    if mode=='boundary' and 'grid' not in f:
        return 'grid','전력공급 PM2.5 질량에는 다른 연료와 섞이지 않은 소비단 전력 PM2.5 계수(g/kWh)가 필요합니다.'
    return None,None


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    opening=bool(PLACE.search(text) and AIR.search(text))
    active=old.get('route')==KIND and not RESET.search(text)
    if not (opening or active):
        return None
    prior=old['fields'] if active else {}
    code,issue=resolve(text,regions)
    place=next((r['name'] for r in regions if r['code']==code),None)
    if active and place and not (opening or is_region_reply(text,code,regions) or '지역' in text):
        place=None
    state=deepcopy(old)
    try:
        rows=_collect(text,old if active else {},opening,place,code)
        replay=active and text.splitlines()[0]=='확인한 교실 환기 조건으로 다시 계산'
        if not rows and not replay:
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        f=_merge(prior,rows)
        key,prompt=_pending(f,compare(f))
        selected=select(text,rows,'한 교실의 재실 시각·외기량·농도와 필터 및 운전안에서 명시된 값만 확인하세요.',config) if config and rows else []
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result=build(f,question,prompt)
    except (ValueError,ProviderError) as exc:
        mode='llm_rejected' if isinstance(exc,ProviderError) else 'local'
        message='AI가 이번 조건을 확인하지 못했습니다. 항목과 단위를 다시 알려주세요.' if mode=='llm_rejected' else str(exc)
        extraction=dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if mode=='llm_rejected':
            extraction['failure_code']=exc.code
        state.update(route=KIND,fields=prior,revision=old['revision']+1,view_request='대화',interpreter=mode,extraction=extraction,
                     result_revision=result_revision(old) if old.get('result') else None,
                     clarification=dict(prompt=message,choices=[],reason='재실과 환기·농도 입력 확인'),
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=message)])
        return state
    archive_result(state)
    for name in ('view_request','pending_recheck'):
        state.pop(name,None)
    mode='compatible_llm' if selected else 'local'
    changes={row['key']:row['value'] for row in rows}
    extraction=dict(message=text,interpreter=mode,applied_fields=changes)
    if selected:
        extraction.update(ai_updates=changes,proposals=[dict(key=r['label'],value=r['value'],quote=r['quote'],status='accepted',reason='원문과 단위 확인') for r in selected])
    else:
        extraction['local_updates']=changes
    state.update(route=KIND,fields=f,question=question,result=result,revision=old['revision']+1,interpreter=mode,extraction=extraction,
                 clarification=dict(prompt=prompt,field=key,choices=[],reason='계산에 필요한 다음 조건') if prompt else None,
                 messages=[*old['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return state
