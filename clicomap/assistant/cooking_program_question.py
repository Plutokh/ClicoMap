"""Follow one restaurant-aid case from funding scope to an auditable calculation."""

from copy import deepcopy
import re

from clicomap.data_access.cooking import load_cooking
from clicomap.planning.cooking_program import DAYS, GROUPS, INPUTS
from clicomap.planning.cooking_program_notices import NOTICES, ROUND_LABELS, notice_for, scope_options
from clicomap.reporting.cooking_program import KIND, build, shown

from .conversation_state import archive_result, result_revision
from .cooking_program_intake import (BARE_VALUE, CHARCOAL, DUCT_ONLY, DUCT_QUESTION, DUCT_STUDY, FOLLOWUP, FUNDING_REPLY,
                                     MEAT_TYPES, NOTICE_ROUND, NOTICE_SCOPE, NOTICE_YEAR, OTHER_METHOD, OTHER_SCOPE,
                                     REPLAY, extract, numeric_reply, starts)
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


_NEW = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책|지역)')
REFERENCE_PROMPT = '국내 숯불 직화구이 배출계수 적용'
_NEEDS_RATE = re.compile(r'(?:발생률|배출계수|발생\s*원단위).{0,18}(?:모르|없)|(?:참고값|대용값).{0,8}(?:가능|쓸|써|적용)')
_DUCT_FOLLOWUP = re.compile(r'원육|조리량|구이량|집진|점포당\s*연간|배출\s*비교')
_NOTICE_PLACES = {place for place, _, _ in NOTICES}
_NOTICE_YEAR_ONLY = re.compile(r'(?:(?:공고\s*)?연도(?:만|는|를)?\s*)?20\d{2}\s*년\s*(?:기준\s*)?'
                               r'(?:(?:으)?로\s*)?(?:바꿔\s*(?:줘|주세요)?|다시\s*봐\s*줘|이에요|입니다|이요)?[.!?]?')


def _question(fields, work, focus):
    def ask(key, extra=''):
        label, unit = INPUTS[key]
        return key, f'{label}({unit})을 알려주세요.' + (f' {extra}' if extra else '')

    cost = work['cost']
    if focus=='조리시간과 감축' and fields.get('effect_requested'):
        if work['sites'] is None:
            count = fields.get('eligible')
            message = f'검토 대상 {shown(count)}곳 중 배출 비교에 적용할 점포 수를 알려주세요.' if count is not None else '배출 비교 점포 수(곳)를 알려주세요.'
            return 'effect_sites', message
        if 'pollutant' not in fields:
            return 'pollutant', '비교할 물질을 PM2.5 또는 PM10 중 하나로 알려주세요.'
        for group in GROUPS:
            for day in DAYS:
                key = f'{group}_{day}_hours'
                if key not in fields:
                    return ask(key, '같은 1년 기준의 점포당 조리시간입니다.')
        for day in DAYS:
            if day+'_rate' not in fields and any(fields[f'{group}_{day}_hours'] for group in GROUPS):
                return ask(day+'_rate')
        for key in ('capture_pct','delivery_pct','old_pct','new_pct'):
            if key not in fields:
                return ask(key, '장치가 없으면 0%입니다.' if key=='old_pct' else '')
    if focus=='덕트 질량과 감축' and fields.get('duct_study'):
        reference = work['duct_reference']
        if fields.get('duct_site_only'):
            return None, '현장 질량은 같은 기간·조리 방식에서 장치 입·출구 농도와 유량, 가동시간을 확인해 주세요.'
        if reference is None:
            if fields.get('cooking_method') == 'other':
                return None, '현재 조리 방식에 맞는 같은 경계의 배출계수나 덕트 질량 계측이 필요합니다.'
            if fields.get('cooking_method') != 'charcoal' or 'meat_kind' not in fields:
                return None, '조리 방식과 한 가지 원육 유형을 알려주세요. 예를 들어 숯불 직화, 돼지 생구이입니다.'
            if 'site_annual_meat_kg' in fields and work['duct_sites'] is None:
                return ask('effect_sites')
            return ask('annual_meat_kg', '점포당 연간 조리량과 배출 비교 점포 수로도 계산할 수 있습니다.')
        if fields.get('duct_reduction_requested') and all(row['change'] is None for row in reference['rows']):
            if 'pollutant' not in fields:
                return 'pollutant', '집진 전 질량을 계산했습니다. 제거율이 적용되는 물질(PM2.5 또는 PM10)을 알려주세요.'
            for key in ('old_pct','new_pct'):
                if key not in fields:
                    return ask(key)
    if focus=='농도 근거':
        for pair in (('duct_in','duct_out'),('street_base','street_after')):
            missing=[key for key in pair if key not in fields]
            if len(missing)==1:
                return ask(missing[0], '앞서 입력한 값과 같은 측정 조건을 적용합니다.')
        if not fields.get('split_requested'):
            return None, None
    if focus not in ('지원 예산','농도 근거'):
        return None, None
    capacity = fields.get('capacity_requested') or 'budget' in fields
    if capacity:
        if fields.get('scope') in (None,'unknown') and 'budget' in fields:
            return 'scope', '이 예산이 전체 공공지원금인지 구비만인지 알려주세요.'
        if not cost.get('notice'):
            if 'budget' not in fields:
                basis = '구비' if fields.get('scope')=='district' else '전체 공공지원'
                return 'budget', f'검토할 {basis} 예산(원)을 알려주세요.'
            if 'eligible' not in fields:
                return ask('eligible')
        if fields.get('scope')=='district' and not cost['district']:
            return ask('unit_district')
    if cost['grant'] is None and (fields.get('split_requested') or capacity and fields.get('scope')=='public'):
        if cost['installation'] is not None:
            return ask('rate_pct','점포당 공공지원금이 정해져 있다면 그 금액을 알려주셔도 됩니다.')
        if cost['rate'] is not None:
            return ask('unit_install')
        prompt = '곳당 공공지원금 또는 설치 단가와 보조율을 알려주세요.'
        if fields.get('region_name','').startswith('서울') and 'rule' not in fields:
            prompt += ' 예비 비교는 “2026년 서울시 공고 기준에 전기집진+촉매 문헌 단가 적용”이라고 답해 주세요.'
        return 'unit_grant', prompt
    if fields.get('split_requested') and cost['filter_y'] is None:
        if 'filter_each' in fields:
            return ask('filter_times')
        if 'filter_times' in fields:
            return ask('filter_each')
        return 'filter_y', '점주가 내는 점포당 연간 필터비(원)를 알려주세요. 월 비용 또는 1회 교체비와 연간 교체 횟수를 알려주셔도 됩니다.'
    return None, None


def _merged(old, updates):
    merged = {**old,**updates}
    if old.get('scope') in ('public','district') and updates.get('scope') in ('public','district') and old['scope']!=updates['scope']:
        if 'budget' not in updates:
            if 'budget' in old:
                merged['capacity_requested'] = True
            merged.pop('budget',None)
    if 'pollutant' in old and 'pollutant' in updates and old['pollutant'] != updates['pollutant']:
        for key in ('weekday_rate','weekend_rate','capture_pct','delivery_pct','old_pct','new_pct',
                    'duct_in','duct_out','street_base','street_after'):
            if key not in updates:
                merged.pop(key,None)
    if updates.get('duct_all_particles'):
        for key in ('duct_all_particles','pollutant','old_pct','new_pct'):
            merged.pop(key,None)
    if 'duct_study' in updates:
        merged.pop('duct_site_only',None)
    for key, alternative in (('annual_meat_kg','site_annual_meat_kg'), ('site_annual_meat_kg','annual_meat_kg')):
        if key in updates and alternative not in updates:
            merged.pop(alternative,None)
    if merged.get('duct_study') and any(key in old and key in updates and old[key] != updates[key]
                                       for key in ('meat_kind','cooking_method')):
        for key in ('old_pct','new_pct'):
            if key not in updates:
                merged.pop(key,None)
    if 'unit_install' in updates and 'reference' not in updates:
        merged.pop('reference',None)
    if 'reference' in updates and 'unit_install' not in updates:
        merged.pop('unit_install',None)
    explicit = {'unit_grant','rate_pct','max_krw'}.intersection(updates)
    if 'rule' in updates and not explicit:
        for key in ('unit_grant','rate_pct','max_krw','program_year','program_round'):
            merged.pop(key,None)
    if 'program_round' in updates and not explicit:
        for key in ('rule','unit_grant','rate_pct','max_krw'):
            merged.pop(key,None)
    if explicit and 'rule' not in updates:
        merged['rule']='custom'
        for key in ('program_year','program_round'):
            merged.pop(key,None)
        if 'unit_grant' in explicit and len(explicit)==1:
            merged.pop('rate_pct',None)
            merged.pop('max_krw',None)
        elif 'unit_grant' not in explicit:
            merged.pop('unit_grant',None)
    if 'filter_y' in updates and not {'filter_each','filter_times'}.intersection(updates):
        merged.pop('filter_each',None)
        merged.pop('filter_times',None)
    elif {'filter_each','filter_times'}.intersection(updates) and 'filter_y' not in updates:
        merged.pop('filter_y',None)
    return merged


def try_respond(previous,text,regions,*,config=None,today):
    previous=previous or {}
    active=previous.get('route')==KIND and not _NEW.search(text)
    start=starts(text)
    if not start and (not active or OTHER_SCOPE.search(text)):
        return None
    duct_mode = bool((active and previous.get('fields',{}).get('duct_study')) or DUCT_STUDY.search(text))
    ask_reference = active and not duct_mode and _NEEDS_RATE.search(text) and (
        previous.get('fields',{}).get('effect_requested') or re.search(r'발생률|배출계수|발생\s*원단위',text)) and not re.search(
        r'예산|비용|필터비|보조금|설치\s*단가',text)
    region,problem=resolve(text,regions)
    city = city_label(text,regions) if not region else None
    place = next((row['name'] for row in regions if row['code']==region),None)
    location = place or (city[0] if city and city[0] in _NOTICE_PLACES else None)
    prior_fields = previous.get('fields',{}) if active else {}
    pending = (previous.get('clarification') or {}).get('field') if active else None
    funding = active and FUNDING_REPLY.fullmatch(text.strip())
    short = numeric_reply(text,pending) or funding
    unit_unconfirmed = pending in INPUTS and BARE_VALUE.fullmatch(text) and not short
    known_notice_place = (location or prior_fields.get('region_name')) in _NOTICE_PLACES
    changing_notice_year = 'program_year' in prior_fields and _NOTICE_YEAR_ONLY.fullmatch(text)
    notice_mode = not duct_mode and bool(NOTICE_ROUND.search(text) or
                                         known_notice_place and (NOTICE_SCOPE.search(text) or changing_notice_year))
    if city and location and notice_mode:
        problem = None
    if not (start or FOLLOWUP.search(text) or ask_reference or short or unit_unconfirmed or active and text==REPLAY or duct_mode and (
            _DUCT_FOLLOWUP.search(text) or CHARCOAL.search(text) or MEAT_TYPES.search(text) or OTHER_METHOD.search(text)
            or DUCT_ONLY.search(text) or DUCT_QUESTION.search(text) or DUCT_STUDY.search(text))
            or region and is_region_reply(text,region,regions)
            or notice_mode and (city or NOTICE_YEAR.search(text) or NOTICE_ROUND.search(text))):
        return None
    from .conversation import new_state

    snapshot=deepcopy(previous or new_state())
    old=snapshot.get('fields',{}) if active else {}
    changed=bool(location and old.get('region_name') and location!=old['region_name'])
    state=new_state()
    state.update(route=KIND,fields=deepcopy(old),revision=snapshot['revision']+1,history=snapshot['history'],
                 question=((snapshot['question']+'\n' if old and not changed else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None,choices=(),*,field=None,preserve=False):
        if preserve and active and snapshot.get('result'):
            state.update(result=snapshot['result'],result_revision=result_revision(snapshot),question=snapshot['question'])
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=list(choices),reason='장치 예산과 공정 효과, 보행자 농도를 각자의 경계에서 확인합니다.')
            state['view_request']='대화'
            if field:
                state['clarification']['field']=field
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if problem:
        return reply(str(problem),str(problem),preserve=True)
    if unit_unconfirmed:
        prompt=previous['clarification']['prompt']
        return reply('현재 확인하고 있는 항목의 단위를 확인해 주세요. '+prompt,prompt,field=pending,preserve=True)
    numeric_keys=[]
    try:
        confirmed = None if changed else 'scope' if funding else pending
        proposals=({} if text==REPLAY else extract(text,duct_mode=duct_mode,notice_mode=notice_mode,
                                                     confirmed_field=confirmed))
        numeric_keys=[key for key,item in proposals.items() if key in INPUTS and type(item['value']) in (int,float)]
        if location:
            if quote:=next((part for part in reversed(location.split()) if part in text),None):
                proposals['region_name']=dict(key='region_name',label='검토 지역',value=location,quote=quote)
        fields=_merged({} if changed else old,{key:row['value'] for key,row in proposals.items()})
        if region:
            fields.update(region=region,region_name=location)
        public_notice = notice_for(fields)
        if public_notice and public_notice['published'] > today:
            raise ValueError('지정한 공고는 검토 시점 이후에 공개되었습니다. 당시 공고의 지원 조건을 알려주세요.')
        data=load_cooking()
        chosen=select(text,list(proposals.values()),'음식점 집진장치의 대상 점포, 보조금과 점주 비용, 조리 활동과 농도 조건을 각각 확인하세요. '
                      '공개 공고의 기준, 견적 또는 문헌 참고비, 사용자가 명시한 값을 섞지 마세요.',
                      config) if config is not None and proposals else []
        result=build(fields,state['question'],data=data)
    except ProviderError as error:
        state['interpreter']='llm_rejected'
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={},read_only=True)
        return reply('AI가 이번 입력을 확인하지 못했습니다. 변경할 항목과 단위를 다시 알려주세요.',
                     '변경할 항목과 단위를 다시 알려주세요.',field=numeric_keys[0] if len(numeric_keys)==1 else pending,preserve=True)
    except (OSError,ValueError) as error:
        prompt=str(error) if isinstance(error,ValueError) else '조리매연 공개자료를 읽지 못했습니다. 연결 상태를 확인해 주세요.'
        return reply(prompt,prompt,field=numeric_keys[0] if len(numeric_keys)==1 else pending,preserve=True)
    archive_result(snapshot)
    state['history']=snapshot['history']
    state['fields']=fields
    if chosen:
        values={row['key']:row['value'] for row in chosen}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문에서 확인한 항목과 단위') for row in chosen])
    work=result['document']['trace']
    field,prompt=_question(fields,work,result['document']['focus'])
    choices = []
    if notice_mode and not public_notice and 'rule' not in fields and (
            NOTICE_SCOPE.search(text) or 'program_year' in fields or 'program_round' in fields):
        options = scope_options(fields,today)
        if options and not {'program_year','program_round'} <= fields.keys():
            choices = [f'{year}년 {ROUND_LABELS[round_id]} 기준' for year,round_id in options]
            prompt = '이 지역에서 확인한 모집 공고입니다. 적용할 연도와 공고를 골라 주세요.'
            field = None
        elif 'program_year' in fields or 'program_round' in fields:
            prompt = '지정한 지역·연도·회차의 공고 기준을 확보하지 못했습니다. 해당 공고의 지원 단가나 설치비와 보조율을 알려주세요.'
            field = None
    answer=[]
    if 'budget' in old and 'budget' not in fields and not changed:
        answer.append('재원 범위를 바꿨습니다. 새 범위의 예산을 확인합니다.')
    if 'keep_cookers' in proposals:
        answer.append('조리기구는 그대로 두고 집진장치 설치를 비교합니다.')
    if result['metrics']:
        state['result']=build(fields,state['question'],prompt,data=data) if prompt else result
        answer.append(result['summary'])
    if 'observations' in proposals:
        answer.append('덕트 입·출구는 장치 성능을, 보행자 높이는 생활공간 농도를 보여줍니다. 주민 노출을 보려면 같은 시간의 비교 지점·배경농도와 체류정보가 필요합니다.')
    if 'split_requested' in proposals:
        cost=work['cost']
        if cost['grant'] is None or cost['filter_y'] is None:
            answer.append('공공 설치지원금, 점주의 연간 필터비, 주민 노출에 쓰는 측정을 각각 확인합니다.')
        lines=[f'- 점포당 {label} · {shown(cost[key])} {unit}' for key,label,unit in
               (('grant','공공 설치지원금','원'),('owner','순설치 자부담','원'),('filter_y','연간 필터비','원/년')) if cost[key] is not None]
        if lines:
            answer.append('\n'.join(lines))
    if ask_reference:
        details = ('국내 숯불 직화구이 연구의 육종별 PM2.5·PM10 계수로 덕트의 집진 전 질량을 추정할 수 있습니다. '
                   '같은 조리 방식과 연간 원육 사용량을 확인합니다.')
        answer.append(details)
        if prompt is None:
            prompt = '숯불 직화구이 연구 계수로 비교할까요?'
    if not answer and not fields.get('duct_study'):
        answer.append('평일과 주말의 조리시간을 따로 반영해 대상별 감축량을 비교합니다.' if result['document']['focus']=='조리시간과 감축'
                      else '확인된 재원과 점포당 지원액을 기준으로 최대 설치 수를 계산할 수 있습니다.')
    if prompt:
        answer.append(prompt)
    return reply('\n\n'.join(answer),prompt,choices or ([REFERENCE_PROMPT] if ask_reference else []),field=field)
