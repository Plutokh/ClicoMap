"""Ground operating days separately from the calendar duration of a policy."""

from copy import deepcopy
from math import isfinite
import re

from clicomap.planning.annual_activity import assess

from . import manure_basis_intake as manure
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, number_value
from .input_dependencies import merge_inputs
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select

KIND='annual_activity'
FARM=re.compile(r'분뇨|축산\s*폐수|가축\s*폐수')
DAILY=r'하루|하루당|일일|1\s*일당|일평균|가동일당'
RATE=rf'(?P<rate>{MONEY_NUM})\s*(?P<unit>kg|㎏|톤|t(?![a-z]))'
DAILY_INPUTS=re.compile(rf'(?:{DAILY})\s*(?:처리량\s*)?(?:은|는|이|가|:)?\s*(?:(?:{manure.BASIS})\s*(?:기준\s*)?)?'
                        rf'{RATE}|{RATE.replace("?P<rate>","?P<rr>").replace("?P<unit>","?P<uu>")}\s*/\s*일',re.I)
ANNUAL=r'연간|연\s*(?=\d|(?:실제\s*)?가동)|1년\s*(?:동안|에)|한\s*해\s*(?:동안|에)'
MAINTENANCE=re.compile(r'정비일|정비\s*기간|휴무일|휴무|미가동|반입이\s*없')
EXCLUDED=re.compile(r'빠져|빼고|뺀|제외|미포함|반영했')
DAY=rf'(?P<value>{MONEY_NUM})\s*일(?!당|자)'
ATTACH=r'\s*(?:(?:는|은|이|가|을|를|:|：)\s*)?'
RUN_DAYS=r'(?:실제(?:로)?\s*)?(?:가동\s*일\s*(?:수)?|(?:가동|조업|운영|처리)(?:한|할|하는)\s*날)'
DAY_END=r'(?=\s*(?:처리|가동|운영|입니다|이에요|이요|예요|이고|이며|로|[,.;!?]|$))'
POLICY_WINDOW=r'(?:시행|정책|시범\s*사업)\s*기간'
POLICY_RUN=(rf'(?:{POLICY_WINDOW}\s*{RUN_DAYS}{ATTACH}'
            rf'|(?:{POLICY_WINDOW}\s*(?:중|내|에)|그\s*중|그\s*기간\s*(?:중|에|내))\s*'
            rf'(?:{RUN_DAYS}{ATTACH}|실제로\s*)?){DAY}{DAY_END}')
PERIOD=rf'(?:(?:(?:정책\s*)?시행|정책|시범\s*사업)\s*기간{ATTACH}{DAY}'\
       rf'|(?:시범\s*사업|시범\s*운영|정책(?:\s*시행)?){ATTACH}{DAY.replace("?P<value>","?P<after>")}\s*(?:간|동안|시행|실시)'\
       rf'|{DAY.replace("?P<value>","?P<before>")}\s*(?:동안\s*)?(?:정책을?\s*시행|시범\s*운영))'
ANNUAL_RUN=rf'(?:(?:올해|지난해|작년)\s*(?={RUN_DAYS})|{ANNUAL})\s*(?:(?:순\s*)?{RUN_DAYS}{ATTACH})?{DAY}{DAY_END}'
LABELS={'daily_throughput_kg':'가동일당 처리량','annual_operating_days':'연간 실제 가동일수',
        'policy_duration_days':'정책 시행기간','policy_operating_days':'정책 기간 내 실제 가동일수',
        'maintenance_excluded':'연간 일수에 정비일 제외 반영','region_name':'지역'}


def _inputs(text, fields, consumed=(), *, strict=False):
    items={}
    def put(key,value,quote):
        if key in items and items[key]['value']!=value:
            raise ValueError(LABELS[key]+'에 여러 값이 있습니다. 적용할 값 하나를 알려주세요.')
        items[key]=dict(key=key,value=value,quote=quote,label=LABELS[key])

    for m in DAILY_INPUTS.finditer(text):
        if strict and manure.BOUNDED.match(text[m.end():]):
            raise ValueError('가동일당 처리량은 범위와 목표를 구분해 적용값 하나를 알려주세요.')
        rate,unit=(m['rate'],m['unit']) if m['rate'] else (m['rr'],m['uu'])
        number=number_value(rate)*(1000 if unit.lower() in ('t','톤') else 1)
        if not 0<=number<=1e9:raise ValueError('하루 실제 처리량을 0 이상의 kg 또는 톤으로 알려주세요.')
        put('daily_throughput_kg',number,m[0])
    for pattern,key in ((POLICY_RUN,'policy_operating_days'),(PERIOD,'policy_duration_days'),(ANNUAL_RUN,'annual_operating_days')):
        for m in re.finditer(pattern,text):
            if key=='annual_operating_days' and any(a<=m.start() and m.end()<=b for a,b in consumed):
                continue
            amount=number_value(next(value for value in m.groupdict().values() if value is not None))
            if not isfinite(amount) or not amount.is_integer() or not (1 if key=='policy_duration_days' else 0)<=amount<=366:
                raise ValueError(LABELS[key]+'를 유효한 정수 일수로 알려주세요.')
            put(key,int(amount),m[0])
    if MAINTENANCE.search(text) and EXCLUDED.search(text) and not re.search(r'제외하지|미포함이?\s*아니|빠지지|빼지|포함(?:한|돼|되어|했)',text):
        quoted=re.search(r'(?<!\d)(\d{1,3})\s*일\s*(?:의\s*)?(?:계산|집계|산정|가동일|기준|에서|에는)',text)
        known=items.get('annual_operating_days',{}).get('value',fields.get('annual_operating_days'))
        if quoted and known is not None and int(quoted[1])!=known:
            raise ValueError(f'현재 저장한 연간 가동일은 {known}일입니다. 정비일을 제외한 연간 실제 가동일수를 하나로 알려주세요.')
        put('maintenance_excluded',True,text)
    if not items and (short:=re.fullmatch(r'\s*(\d{1,3})\s*일\s*(?:입니다|이에요|이요|예요|이었습니다|가동합니다)?[.!]?\s*',text)):
        if 'policy_duration_days' in fields and 'policy_operating_days' not in fields:
            put('policy_operating_days',int(short[1]),short[0])
        elif ('daily_throughput_kg' in fields or 'alternative_days' in fields) and 'annual_operating_days' not in fields and 'policy_duration_days' not in fields:
            put('annual_operating_days',int(short[1]),short[0])
    return list(items.values())


def build(fields,question):
    from .conversation_models import _envelope,_input,_metric
    if 'daily_throughput_kg' not in fields and {'alternative_days','annual_operating_days'}<=fields.keys():
        from clicomap.reporting.manure_activity import build_ratio

        return build_ratio(fields,question)

    answer=assess(fields)
    daily=fields['daily_throughput_kg']; days=fields['annual_operating_days']
    annual=answer['annual_kg']
    span=fields.get('policy_duration_days'); live=fields.get('policy_operating_days')
    inputs=[_input(LABELS[k],fields[k],unit) for k,unit in (('region_name',''),('daily_throughput_kg','kg/가동일'),
             ('annual_operating_days','일/년'),('policy_duration_days','일'),('policy_operating_days','일')) if k in fields]
    if fields.get('maintenance_excluded'):
        inputs.append(_input(LABELS['maintenance_excluded'],'이미 반영','','사용자 확인 · 추가 차감 0일'))
    metrics=[_metric('연간 처리량',annual,'kg/년')]
    rows=[{'기간':'연간','실제 가동일':days,'처리량(kg)':annual}]
    def fmt(value):return f'{value:,.5f}'.rstrip('0').rstrip('.')
    summary=f'하루 {fmt(daily)}kg을 연간 {days:,}일 처리하면 연간 {fmt(annual)}kg({fmt(annual/1000)}톤)입니다.'
    if fields.get('maintenance_excluded'):summary+=' 정비일은 연간 가동일수에 이미 반영됐으므로 추가 차감은 0일입니다.'
    if live is not None:
        metrics.append(_metric('정책 기간 처리량',answer['policy_kg'],'kg'))
        rows.append({'기간':'정책 기간','실제 가동일':live,'처리량(kg)':answer['policy_kg']})
        summary+=f" 정책 기간에 실제 {live}일 가동하면 {fmt(answer['policy_kg'])}kg입니다."
    method='하루 처리량(kg/가동일) × 같은 범위의 실제 가동일수'
    document = {'method':method,'source_snapshot':{'sources':[]},'values':answer}
    limitations = ['사용자가 제시한 가동일당 처리량과 가동일로 계산한 처리 질량입니다. 배출량 계산에는 동일 공정의 물질별 배출계수가 필요합니다.',
                   '시행기간에 처리하지 않은 날은 실제 가동일수에서 한 번만 제외합니다. 날짜를 연간 평균으로 안분하지 않습니다.']
    tables = {'기간별 처리량':rows}
    if fields.get('manure_review'):
        from clicomap.reporting.manure_activity import extension

        extra = extension(fields,annual)
        document.update(manure=extra['result'], source_snapshot={'sources':extra['sources']},
                        method=method+' → 수분 기준 환산 → 같은 분모의 NH₃ 공정 계수 곱셈')
        inputs += extra['inputs']
        metrics += extra['metrics']
        summary += extra['summary']
        tables['질량 기준별 처리량과 NH₃'] = extra['table']
        limitations.extend([
            '이 계산에는 NH₃ 질량 계수를 사용합니다. NH₃-N이나 총암모니아성질소(TAN) 계수에는 별도 환산과 공정 경계 확인이 필요합니다.',
            '새로 가동하는 날의 원료·저장시간·공정이 바뀌면 처리량에 따라 배출이 비례한다는 가정이 달라집니다.',
        ])
    return _envelope(KIND,'연간 가동일 기준 분뇨 처리량',summary,metrics,rows,inputs,
                     document,limitations,adapter_request={'fields':fields,'question':question},tables=tables)


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'])!=result:raise ValueError('가동일 계산 기록과 입력이 다릅니다.')


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    previous=previous or {}
    active=previous.get('route')==KIND and not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
    mass_request=re.search(r'총\s*(?:(?:처리|반입)\s*)?량|(?:연간|1년|한\s*해)\s*(?:분뇨\s*)?(?:총\s*)?(?:처리량|반입량)',text)
    daily_number=DAILY_INPUTS.search(text)
    extended = bool(manure.EXTENSION.search(text))
    extended_opening = extended and bool(FARM.search(text) or manure.PROFILE_REQUEST.search(text)) and bool(
        re.search(r'처리량|반입량|연간|비례|수분\s*기준|슬러리',text))
    opening=FARM.search(text) and re.search(r'처리|반입',text) and (
        mass_request or daily_number and (re.search(ANNUAL,text) or re.search(ANNUAL_RUN,text)))
    if not (opening or extended_opening or active and (extended or re.search(r'가동|처리|반입|연간|\d\s*일|정비|휴무|시행기간',text)
                                                        or manure.PROFILE_APPLY.search(text) or manure.OBSERVED_ONLY.search(text)
                                                        or manure.PROFILE_REQUEST.search(text) or manure.PROFILE_SKIP.search(text))):
        return None
    old=deepcopy(previous or new_state());archive_result(old)
    fields=deepcopy(old['fields']) if active else {}
    state=new_state()
    state.update(route=KIND,fields=fields,revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(note='',prompt=None,choices=()):
        reason = ('실제 가동일수와 처리·배출 원단위의 기준을 맞춥니다.' if state['fields'].get('manure_review')
                  else '실제 가동일수와 정책 시행기간은 계산에서 다른 역할입니다.')
        if prompt:state['clarification']=dict(prompt=prompt,choices=list(choices),reason=reason)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    def preserve():
        if active and previous.get('result'):
            state['result'] = previous['result']
            state['result_revision'] = result_revision(previous)

    expand = extended or fields.get('manure_review') or bool(manure.PROFILE_APPLY.search(text) or manure.PROFILE_REQUEST.search(text))
    try:
        additional,spans = manure.candidates(text) if expand else ({},[])
        items = _inputs(text,fields,spans,strict=expand)
        verified = {item['key']:item for item in items}
        for key,row in additional.items():
            if key in verified and verified[key]['value']!=row['value']:
                raise ValueError('기준과 대안의 가동일을 구분해 각 하나를 알려주세요.')
            verified[key] = row
        items = list(verified.values())
        region,issue=resolve(text,regions)
        if issue:
            preserve()
            return reply(prompt=str(issue))
        if region:
            name=next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region_name',value=name,quote=text,label=LABELS['region_name']))
        updates={row['key']:row['value'] for row in items}
        regional_change = fields.get('region_name') and updates.get('region_name') not in (None,fields['region_name'])
        proposed=merge_inputs({} if regional_change else fields,updates,{
            'annual_operating_days':('maintenance_excluded',), 'policy_duration_days':('policy_operating_days',),
        })
        if expand:
            from clicomap.planning.manure_basis import assess as assess_basis

            proposed['manure_review'] = True
            if 'alternative_days' in proposed and re.search(
                    r'(?:공정|수분|배출계수|일\s*처리량)(?:은|는|이|가|도)?\s*(?:서로\s*)?(?:달라|다릅|달랐|바뀌)',text):
                raise ValueError('가동일과 공정 조건이 함께 바뀌면 각 안의 처리량·수분·계수를 따로 확인해야 합니다. 일수 비례로 계산할 수 없습니다.')
            if manure.PROFILE_SKIP.search(text):
                for key in ('moisture_profile','pig_slurry','moisture_pct','moisture_input','nh3_factor'):
                    if key not in updates:
                        proposed.pop(key,None)
            elif manure.PROFILE_REQUEST.search(text) or 'moisture_profile' in updates:
                proposed['pig_slurry'] = True
            if 'moisture_pct' in updates or proposed.get('observed_only') or proposed.get('mass_basis')=='dry':
                if 'moisture_profile' in updates:
                    raise ValueError('공개 슬러리값을 적용하려면 습중량 기준이고 현장 수분값이 없는 예비 검토인지 확인해 주세요.')
                proposed.pop('moisture_profile',None)
        instructions = '분뇨 처리량의 단위와 연간 실제 가동일, 정책 시행 일수, 정책 기간 내 가동일, 정비일 제외 확인을 구분하세요.'
        if expand:
            instructions += ' 기준·대안의 연간 실제 가동일, 습중량·건조중량 분모, 수분함량 및 NH₃ 배출·감축 계수를 각각 확인하세요.'
        selected=select(text,items,instructions,config) if items and config else []
        if expand:
            assess_basis(proposed,None)
        if {'daily_throughput_kg','annual_operating_days'}<=proposed.keys():
            assess(proposed)
    except ProviderError as error:
        preserve()
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,read_only=True,
                                 ai_updates={},applied_fields={})
        return reply(str(error),'이번 변경을 다시 입력해 주세요. 기존 확인 조건은 유지했습니다.')
    except ValueError as error:
        preserve()
        return reply(prompt=str(error))
    state['fields']=proposed
    if selected:
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                 proposals=[dict(key=x['label'],value=x['value'],quote=x['quote'],status='accepted',reason='원문에서 처리량·기간 역할을 확인') for x in selected])
    missing=[LABELS[key] for key in ('daily_throughput_kg','annual_operating_days') if key not in proposed]
    if proposed.get('manure_review'):
        return _manure_reply(state,proposed,missing,reply)
    if missing:return reply(prompt='분뇨 처리량 계산에 필요한 값을 알려주세요. '+', '.join(missing)+'입니다.')
    state['result']=result=build(proposed,state['question'])
    prompt=None
    if 'policy_duration_days' in proposed and 'policy_operating_days' not in proposed:
        prompt=f"시행기간 {proposed['policy_duration_days']}일 중 실제로 처리하는 날은 며칠인가요?"
    return reply(result['summary'],prompt)


def _manure_reply(state,fields,missing,reply):
    factor = fields.get('nh3_factor')
    has_pair = {'annual_operating_days','alternative_days'}<=fields.keys()
    if not missing or has_pair:
        state['result'] = build(fields,state['question'])
    note = state['result']['summary'] if state.get('result') else ''
    if missing:
        if has_pair:
            return reply(note,'연간 질량과 NH₃ 총량도 보려면 하루 실제 처리량을 알려주세요.')
        if 'alternative_days' in fields:
            return reply('하루 처리량·수분·공정과 배출계수가 같으면 연간 배출은 실제 가동일수에 비례합니다.',
                         '기준의 연간 실제 가동일은 며칠인가요?')
        return reply('건조물 기준 계수라면 반입 계근표의 습중량과 같은 원료의 수분·총고형물 시험성적을 맞춰야 합니다.',
                     '하루 실제 처리량과 연간 가동일수, 처리량이 습중량인지 건조중량인지 알려주세요.')
    if 'mass_basis' not in fields:
        return reply(note,'반입 처리량의 기준은 습중량인가요, 건조중량인가요?',
                     ('습중량 기준입니다','건조중량 기준입니다'))
    if fields['mass_basis']=='wet' and not {'moisture_pct','moisture_profile'}.intersection(fields) and (
        factor is None or factor['basis']=='dry'):
        choices = tuple(manure.CHOICES.values()) if fields.get('pig_slurry') and not fields.get('observed_only') else ()
        return reply(note,'건조물량을 구하려면 같은 반입 원료의 습중량 기준 수분함량 또는 총고형물(%)을 알려주세요.',choices)
    if factor is None:
        return reply(note,'연간 NH₃까지 계산하려면 해당 처리 공정의 배출계수 또는 감축계수를 kg/습톤 또는 kg/건조톤 단위로 알려주세요.')
    if not any(row['nh3_kg'] is not None for row in state['result']['document']['manure']['rows']):
        return reply(note,'계수의 분모를 맞추려면 같은 원료의 습중량 기준 수분함량(%)을 알려주세요.')
    if 'policy_duration_days' in fields and 'policy_operating_days' not in fields:
        return reply(note,f"시행기간 {fields['policy_duration_days']}일 중 실제로 처리하는 날은 며칠인가요?")
    return reply(note)
