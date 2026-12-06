"""Maintain the horizon and equipment context through cost revisions."""

from copy import deepcopy
import re

from clicomap.planning.asset_lifecycle import evaluate, update_inputs
from clicomap.reporting.asset_lifecycle import KIND, build

from .asset_lifecycle_intake import FOLLOWUP, OTHER, extract, starts, starts_fixed
from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


def _merge(previous,changes):
    combined=update_inputs(previous,changes)
    if 'pollutant' in changes and previous.get('pollutant') and changes['pollutant']!=previous['pollutant']:
        for prefix in ('','a_','b_'):
            key=prefix+'annual_effect'
            if key not in changes:
                combined.pop(key,None)
    return combined


def _prompts(fields,options,missing):
    prompts=[]
    if missing:
        labels={}
        for plan,items in missing.items():
            for label in items:
                labels.setdefault(label,[]).append(plan)
        listed=[' · '.join(plans)+' '+label if len(plans)<len(missing) else label for label,plans in labels.items()]
        prompts.append('계산할 조건을 알려주세요. '+', '.join(listed)+'.')
    if fields.get('residual_requested') and 'residual' not in fields and not ('a_residual' in fields and 'b_residual' in fields):
        prompts.append('민감도는 “A안 잔존가치 …원, B안 잔존가치 …원”으로 비교합니다.')
    if fields.get('effect_requested') and options and not any(r['cumulative_effect'] is not None for r in options.values()):
        prompts.append('가동 중 감축량도 보려면 물질과 연간 감축량(kg)을 알려주세요.')
    return '\n\n'.join(prompts) or None


def try_respond(previous,text,regions,*,config=None):
    previous=previous or {}
    ongoing=previous.get('route')==KIND and not OTHER.search(text)
    at_start=starts(text)
    if not (ongoing or at_start):
        return None
    region,issue=resolve(text,regions)
    city = city_label(text,regions) if not region and (starts_fixed(text) or previous.get('fields',{}).get('fixed_cashflow')) else None
    if not (at_start or FOLLOWUP.search(text) or city or region and is_region_reply(text,region,regions)):
        return None
    from .conversation import new_state

    snapshot=deepcopy(previous or new_state())
    archive_result(snapshot)
    retained=snapshot.get('fields',{}) if ongoing else {}
    area = {}
    quote = None
    if city:
        name,quote = city
        area = dict(region='city:'+name,region_name=name)
    elif region:
        name = next(row['name'] for row in regions if row['code']==region)
        area = dict(region=region,region_name=name)
        quote = next((part for part in reversed(name.split()) if part in text),None)
    changed=bool(area and retained.get('region') and area['region']!=retained['region'])
    state=new_state()
    state.update(route=KIND,fields=deepcopy(retained),revision=snapshot['revision']+1,history=snapshot['history'],
                 question=((snapshot['question']+'\n' if retained and not changed else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='같은 기간·불변가격에 비용 지급과 회수 시점을 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if issue and not city:
        return reply(str(issue),str(issue))
    try:
        proposals=extract(text)
        if quote:
            proposals['region_name']=dict(key='region_name',label='대상 지역',value=area['region_name'],quote=quote)
        updates={key:row['value'] for key,row in proposals.items()}
        retained={} if changed else retained
        if retained.get('domain') in ('cooking','heating') and updates.get('domain')=='equipment':
            updates.pop('domain',None)
            proposals.pop('domain',None)
        if retained.get('domain') in ('cooking','heating') and 'domain' in updates and retained['domain']!=updates['domain']:
            retained={key:value for key,value in retained.items() if key in ('region','region_name')}
        if 'perspective' in updates and updates['perspective']!=retained.get('perspective','equipment'):
            # Monetary inputs explicitly scoped to one payer cannot be silently reused as another payer's cashflows.
            retained={key:value for key,value in retained.items() if key.removeprefix('a_').removeprefix('b_') not in
                      ('initial','replacement','replacement_same','annual_om','annual_other_om','annual_filter','filter_cost','demolition','residual','annual_savings','annual_cash_basis','city_flows')}
        if (updates.get('perspective',retained.get('perspective'))=='city' and 'annual_savings' in updates
                and 'annual_savings' not in retained and 'city_flows' not in updates):
            retained.pop('city_flows',None)
        fields=_merge(retained,updates)
        fields.update(area)
        chosen=select(text,list(proposals.values()),'서로 다른 평가 기간과 장비 수명, 같은 불변가격 기준, A안·B안, 최초 비용·연간 운영·절감·교체·철거·회수를 구분하세요. '
                      '시비를 묻는 말과 입력 금액이 실제로 시비 범위에 들어간다는 확인을 구분하세요.',
                      config) if config is not None and proposals else []
        options,missing=evaluate(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 변경 조건을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.','적용할 항목과 단위를 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))
    state['fields']=fields
    if chosen:
        values={row['key']:row['value'] for row in chosen}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문에서 확인한 비용 항목·시점·단위') for row in chosen])
    prompt=_prompts(fields,options,missing)
    answer=[]
    if options:
        result=build(fields,state['question'],prompt,work=(options,missing))
        state['result']=result
        answer.append(result['summary'])
    if 'filter_evidence' in proposals:
        answer.append('비슷한 부하에서 실제 필터 교체 날짜와 지출이 남은 정비기록을 우선합니다. 업체 설명은 기록이 부족할 때 가정으로 쓰고 주기 차이를 비교할 수 있습니다.')
    if 'asset_evidence' in proposals:
        answer.append('유사 연식·상태 장비의 실제 거래가격에서 예상 수수료를 뺀 금액으로 회수액을 추정합니다. 회계 장부가는 장비 원가와 감가상각을 설명하는 참고값입니다.')
    if 'effect_requested' in proposals and re.search(r'주민\s*편익',text):
        answer.append('주민편익은 배출 감소와 다른 항목입니다. 주변 농도 변화, 노출 인구와 체류시간, 편익 근거를 별도로 확인합니다.')
    if not answer:
        answer.append('설치 시점의 지출과 매년 말 운영비·절감액을 나눠 계산합니다.' if fields.get('fixed_cashflow') else
                      '설치·운영·교체·철거는 지출로, 마지막 회수액은 비용에서 차감해 같은 평가기간으로 비교합니다.')
        if fields.get('fixed_cashflow') and re.search(r'명목\s*(?:현금|금액|비용)',text):
            answer.append('같은 기준연도의 금액으로 미할인 합계와 현재가치를 비교합니다. 물가 상승을 포함한 명목 현금은 별도 가격 가정이 필요합니다.')
    if prompt:
        answer.append(prompt)
    return reply('\n\n'.join(answer),prompt)
