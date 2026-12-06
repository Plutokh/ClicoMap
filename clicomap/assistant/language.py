"""Bounded Korean slot intake with optional LLM; neither path calculates."""
from copy import deepcopy
from datetime import date
import math
import re

PERCENT_LABELS = {'target_share': r'대상\s*(?:차량의\s*도로\s*배출\s*)?비중',
                  'restriction': r'주행\s*감소(?:율)?', 'compliance': r'준수율',
                  'excluded': r'(?:면제|제외)(?:\s*비율|율)?', 'time_share': r'시간대\s*활동\s*비중'}
PERCENT_KEYS = set(PERCENT_LABELS)
ALLOWED = {'region', 'region_name', 'start', 'days', 'target_group', *PERCENT_KEYS,
           'daily_start_hour', 'daily_end_hour'}
TEMPORAL = {'region','region_name','start','days'}
DATE_UNRESOLVED = '연·월·일이 완전하지 않은 날짜는 추정하지 않습니다. 시작일과 비교 기간을 직접 확인해 주세요.'
FULL_DATE = re.compile(r'(?<!\d)(?:(\d{4})-(\d{2})-(\d{2})|(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일|(\d{4})\.(\d{1,2})\.(\d{1,2})\.?)(?!\d)')
UNSUPPORTED = (r'혼잡\s*통행료|주차\s*요금|대중교통|증편|저배출\s*구역|재택|도로\s*청소|사업장|공장|산업|전기차|보조금|통행료'
               r'|보일러|히트펌프|공사장|건설기계|세륜|방진막|살수|재비산|항만|선박|육상전원|하역|농업|축산|축사'
               r'|분뇨|비료|암모니아|영농|소각|조리|급식|도료|용제|세탁소|주유소|집진|탈질|탈황|발전소'
               r'|공기청정|환기|지하역사|도시숲|가로수|바람길|측정망|센서|단열|창호'
               r'|공동배송|신호최적화|공회전|에코드라이빙|배출가스점검|조기폐차|수소차|전동화'
               r'|야적|방풍|비포장|타이어|브레이크|급식|화목|장작|펠릿|질소저감|저단백|바이오가스'
               r'|폐기물|유증기|석탄|태양광|풍력|재생에너지|저유황|펜스라인|쉼터|마스크'
               r'|(?<![a-zA-Z])(?:AMP|GHP|LDAR|RTO|HEPA|DPF|SCR|SNCR|BRT)(?![a-zA-Z])')


def _normal(value):
    return re.sub(r'\s+', '', value.replace('특별시', '').replace('광역시', '').replace('특별자치시', ''))


def default_question_goal(text):
    """Bounded recommendation only; the user can always choose the other purpose."""
    hypothetical=r'가정|만약|한다면|한다고|할\s*때|하면|계획|시나리오|예정'
    historical=(re.search(r'공고|발령|비상저감조치',text) and re.search(r'과거|실제|당시|지난|전후|관측|실측|이행',text))
    return 'historical_review' if historical and not re.search(hypothetical,text) else 'scenario'


def _calendar(text):
    explicit=[]
    for match in FULL_DATE.finditer(text):
        values=[int(v) for v in match.groups() if v is not None]
        try:day=date(*values)
        except ValueError:raise ValueError('달력에 존재하는 연·월·일을 확인해 주세요.') from None
        explicit.append((day.isoformat(),match.start(),match.end()))
    remainder=FULL_DATE.sub(' ',text)
    partial_patterns=[r'(?<!\d)\d{1,2}\s*월\s*\d{1,2}\s*일',r'(?<![\d-])\d{1,2}\s*일(?=\s*(?:부터|까지|에))']
    incomplete=False
    for pattern in partial_patterns:
        incomplete |= bool(re.search(pattern,remainder))
        remainder=re.sub(pattern,' ',remainder)
    range_days=None
    if len(explicit)==2 and re.fullmatch(r'\s*(?:부터|~|–|—|-)\s*',text[explicit[0][2]:explicit[1][1]]):
        range_days=(date.fromisoformat(explicit[1][0])-date.fromisoformat(explicit[0][0])).days+1
        if range_days<1:raise ValueError('날짜 범위의 종료일이 시작일보다 앞섭니다.')
    return explicit,remainder,incomplete,range_days


def validate_fields(fields, regions, *, max_days=30):
    if not isinstance(fields, dict) or fields.keys() - ALLOWED:
        raise ValueError('해석한 조건에 지원하지 않는 항목이 있습니다.')
    result = {k: deepcopy(v) for k, v in fields.items() if v is not None}
    names = {r['code']: r['name'] for r in regions}
    if 'region' in result:
        if result['region'] not in names:
            raise ValueError('해석한 지역을 보유 지역 목록에서 확인할 수 없습니다.')
        result['region_name'] = names[result['region']]
    else:
        result.pop('region_name', None)
    for key in PERCENT_KEYS:
        if key in result and (type(result[key]) not in (float, int) or not math.isfinite(result[key]) or not 0 <= result[key] <= 100):
            raise ValueError('비율은 0~100%의 유한한 숫자여야 합니다.')
    for key, lo, hi in [('days', 1, max_days), ('daily_start_hour', 0, 23), ('daily_end_hour', 1, 24)]:
        if key in result and (type(result[key]) is not int or not lo <= result[key] <= hi):
            raise ValueError(f'{key}: {lo}~{hi} 범위의 정수가 필요합니다.')
    if 'start' in result:
        if not isinstance(result['start'], str) or date.fromisoformat(result['start']).isoformat() != result['start']:
            raise ValueError('시행 시작일을 YYYY-MM-DD로 입력해 주세요.')
    if 'target_group' in result and (not isinstance(result['target_group'], str) or not 1 <= len(result['target_group'].strip()) <= 200):
        raise ValueError('대상 차량군을 확인해 주세요.')
    return result


def _local(text, regions, *, calendar_text=None):
    fields, warnings = {}, []
    normalized = _normal(text)
    def short_mentioned(region):
        short = region['name'].split()[-1]
        # '남구' inside '강남구' is not a second place. Accept Korean case
        # particles after the complete name, and a word boundary before it.
        return bool(re.search(r'(?<![가-힣])' + re.escape(short) +
                              r'(?=에서|에|와|과|의|를|을|으로|로|[\s,·/]|$)', text))
    matches = [r for r in regions if _normal(r['name']) in normalized]
    if matches:
        full_shorts = {_normal(r['name'].split()[-1]) for r in matches}
        matches += [r for r in regions if short_mentioned(r)
                    and _normal(r['name'].split()[-1]) not in full_shorts]
    else:
        matches = [r for r in regions if short_mentioned(r)]
    if len(matches) == 1:
        fields.update(region=matches[0]['code'], region_name=matches[0]['name'])
    elif len(matches) > 1:
        warnings.append('지역이 여러 곳이거나 이름이 모호합니다. 한 시군구를 직접 선택해 주세요.')
    dates,duration_text,incomplete,range_days=_calendar(text if calendar_text is None else calendar_text)
    if incomplete:warnings.append(DATE_UNRESOLVED)
    days = re.search(r'(?<![\d-])(\d+)\s*일(?!\s*(?:부터|까지|에))(?:\s*간)?', duration_text)
    if days:
        fields['days'] = int(days[1])
    else:
        for word, count in [('하루', 1), ('이틀', 2), ('사흘', 3), ('나흘', 4), ('닷새', 5), ('일주일', 7)]:
            if word in duration_text:
                fields['days'] = count
                break
    if dates:
        fields['start'] = dates[0][0]
        if range_days is not None:
            if 'days' in fields and fields['days']!=range_days:raise ValueError('날짜 범위와 명시한 시행 일수가 다릅니다. 조건을 확인해 주세요.')
            fields['days']=range_days
        elif len(dates)>1:warnings.append('여러 날짜 중 첫 날짜를 시작일 후보로 읽었습니다. 비교할 한 기간을 직접 확인해 주세요.')
    for key, label in PERCENT_LABELS.items():
        found = re.search(label + r'\s*(?:을|를|은|는|이|가|:)?\s*([-+]?\d+(?:\.\d+)?)\s*%', text)
        if found:
            fields[key] = float(found[1])
    hours = re.search(r'(\d{1,2})\s*시\s*(?:부터|~)\s*(\d{1,2})\s*시', text)
    if hours:
        fields.update(daily_start_hour=int(hours[1]), daily_end_hour=int(hours[2]))
    target = re.search(r'대상\s*차량군\s*[:：]\s*([^,;\n]{1,200})', text)
    if target:
        fields['target_group'] = target[1].strip()
    elif '전체 차량' in text or '차량 전체' in text:
        fields['target_group'] = '지역 내 도로 차량 전체'
    elif '화물차' in text:
        fields['target_group'] = '화물차'
    kind = ('proposal' if re.search(UNSUPPORTED, normalized, re.I) else 'vehicle_restriction'
            if re.search(r'(?:차량|운행|통행|2부제)', text) and re.search(r'규제|제한|금지|2부제', text) else 'unknown')
    return fields, kind, warnings


def _previous_goal(previous):
    value=(previous or {}).get('question_goal')
    return value if value in ('scenario','historical_review') else default_question_goal((previous or {}).get('policy_text',''))


def _context(text,fields,kind,previous,mode):
    if mode not in ('auto','new','followup'):raise ValueError('질문 방식은 자동·새 질문·이전 조건 수정 중 선택하세요.')
    if mode=='followup' and not previous:raise ValueError('이어 쓸 이전 질문이 없습니다. 새 질문으로 시작하세요.')
    goal=default_question_goal(text);prior_goal=_previous_goal(previous)
    compatible=bool(previous and (previous.get('policy_kind')=='vehicle_restriction' or prior_goal=='historical_review'))
    if mode=='new':return 'new','selected_new',goal
    if not previous:return 'new','no_previous',goal
    if kind=='proposal' and goal!='historical_review':return 'new','different_mechanism',goal
    if mode=='followup':
        return ('followup','selected_followup',goal if goal=='historical_review' else prior_goal) if compatible else ('new','incompatible_previous',goal)
    if goal=='historical_review':return 'new','new_historical_question',goal
    if re.search(r'새\s*질문|처음부터|별도\s*(?:질문|분석)|다시\s*시작',text):return 'new','explicit_new_question',goal
    edits=bool(re.search(r'바꾸|변경|수정|같은\s*조건|이전\s*조건|이면',text))
    if compatible and fields and (kind=='unknown' or kind=='vehicle_restriction' and edits):
        return 'followup','parameter_edit',prior_goal
    return 'new','independent_question',goal


def interpret(text, regions, previous=None, *, use_llm=False,context_mode='auto',llm_config=None):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
        raise ValueError('질문을 1~4,000자로 입력해 주세요.')
    from .policy_dates import schedule_text
    from .vehicle_policy_intake import explicit_restriction

    vehicle_context = explicit_restriction(text) or (context_mode!='new' and (previous or {}).get('policy_kind')=='vehicle_restriction')
    calendar_text,conflicting_start=schedule_text(text,scenario=vehicle_context and default_question_goal(text)!='historical_review')
    fields, kind, warnings = _local(text, regions,calendar_text=calendar_text)
    if conflicting_start:
        fields.pop('start',None)
        warnings.append('자료 날짜와 시행 시작일의 역할을 구분해 알려주세요.')
    local_fields=deepcopy(fields)
    resolved,reason,goal=_context(text,fields,kind,previous,context_mode)
    prior={}
    if resolved=='followup':
        prior=validate_fields(previous.get('fields',{}),regions,max_days=366 if _previous_goal(previous)=='historical_review' else 30)
        if goal=='historical_review':prior={key:value for key,value in prior.items() if key in TEMPORAL}
    interpreter = 'local'
    if use_llm:
        from .provider import extract
        try:
            arguments=(text,regions,dict(previous,fields=deepcopy(prior)) if resolved=='followup' else None)
            response = extract(*arguments,config=llm_config) if llm_config is not None else extract(*arguments)
            extra = validate_fields(response['fields'], regions,max_days=366 if goal=='historical_review' else 30)
            if calendar_text!=text and extra.get('start')!=local_fields.get('start'):
                extra.pop('start',None)
            if calendar_text!=text and extra.get('days')!=local_fields.get('days'):
                extra.pop('days',None)
            if DATE_UNRESOLVED in warnings or goal=='historical_review':
                for key in ('start','days'):
                    if key not in local_fields:extra.pop(key,None)
            if resolved=='followup':extra={key:value for key,value in extra.items() if key in local_fields}
            # Explicit local slots take precedence; language classification can
            # never override a detected unsupported/compound mechanism.
            fields = {**extra, **fields}
            if kind != 'proposal':
                kind = response['policy_kind']
            interpreter = 'openai'
        except (ValueError, OSError, KeyError, TypeError):
            warnings.append('LLM 해석을 완료하지 못해 로컬 문장 해석으로 전환했습니다. 조건을 직접 확인해 주세요.')
    if resolved=='followup' and kind=='proposal' and goal!='historical_review':
        resolved='new';reason='different_mechanism';prior={}
    if goal=='historical_review':fields={key:value for key,value in fields.items() if key in TEMPORAL}
    fields = validate_fields(fields, regions,max_days=366 if goal=='historical_review' else 30)
    explicit=deepcopy(fields);discarded=[];scope_changed=False
    if resolved=='followup':
        if kind=='unknown' and goal=='scenario':kind=previous['policy_kind']
        if DATE_UNRESOLVED in warnings:
            for key in ('start','days'):
                if key not in fields:prior.pop(key,None)
        if conflicting_start:prior.pop('start',None)
        ambiguous=any('지역이 여러 곳' in message for message in warnings)
        old_region=prior.get('region');new_region=fields.get('region',old_region)
        old_target=prior.get('target_group');new_target=fields.get('target_group',old_target)
        scope_changed=bool(ambiguous or old_region and new_region!=old_region or old_target and new_target!=old_target)
        if scope_changed:
            keys=PERCENT_KEYS|({'target_group'} if ambiguous or new_region!=old_region else set())
            for key in keys:
                if key not in explicit and key in prior:discarded.append(key);prior.pop(key)
        if ambiguous:
            for key in ('region','region_name'):prior.pop(key,None);fields.pop(key,None)
        inherited={key:deepcopy(value) for key,value in prior.items() if key not in fields}
        fields={**prior,**fields}
        if not explicit:warnings.append('문장에서 지원하는 수정 조건을 읽지 못했습니다. 이어 쓴 조건을 직접 확인하세요.')
    else:inherited={}
    if any('지역이 여러 곳' in message for message in warnings):
        fields.pop('region',None);fields.pop('region_name',None)
    if kind != 'vehicle_restriction' or goal=='historical_review':
        # Unsupported new policies retain their text, never an old vehicle plan.
        fields = {k: v for k, v in fields.items() if k in TEMPORAL}
        inherited={key:value for key,value in inherited.items() if key in TEMPORAL}
    context=dict(version=1,requested_mode=context_mode,resolved_mode=resolved,reason=reason,question_goal=goal,
        previous_goal=_previous_goal(previous) if previous else None,inherited_fields=deepcopy(inherited),
        explicit_fields=sorted(explicit),scope_changed=scope_changed,calendar_unresolved=DATE_UNRESOLVED in warnings,
        discarded_inherited_fields=sorted(discarded))
    required = ['region', 'start', 'days'] if goal=='historical_review' else ['region', 'start', 'days', 'target_group', 'target_share', 'restriction', 'compliance']
    return dict(fields=fields, policy_kind=kind, policy_text=text, warnings=warnings,
                interpreter=interpreter, unresolved=[key for key in required if key not in fields],question_goal=goal,context=context)
