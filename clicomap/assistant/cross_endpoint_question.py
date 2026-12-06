"""Confirm the fiscal basis and keep incompatible endpoints separate in dialogue."""

from copy import deepcopy
import re

from clicomap.planning.cross_endpoint import BASE_LABELS, FOCUSES, POLICIES, SCOPES, evaluate, update
from clicomap.reporting.cross_endpoint import KIND, build, shown, unit_for

from .conversation_state import archive_result
from .cross_endpoint_intake import FOLLOWUP, NEW, extract, label, starts
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


def _missing(fields,work):
    questions=[]
    if 'scope' not in fields:
        questions.append('지자체 부담, 전체 공공 부담, 사업 전체 지출 중 어떤 범위로 볼까요?')
    context=[name for key,(name,_) in BASE_LABELS.items() if key not in fields]
    if context:
        questions.append('다음 공통 기준을 알려주세요. '+', '.join(context)+'.')
    uncosted=[row['title'] for row in work['rows'].values() if not row['cost']
              and 'pv' not in row['values'] and not {'initial','annual'} <= row['values'].keys()]
    if uncosted:
        questions.append(' · '.join(uncosted)+'의 초기·연간 지출 또는 같은 기준의 비용 현재가치를 알려주세요.')
    focus=work['focus']
    if focus!='cost':
        gaps=[row['title'] for row in work['rows'].values() if row['metrics'][focus] is None]
        if gaps:
            target='물질별 연간 직접 감축량 또는 기간 누적 감축량(kg)' if focus=='mass' else '같은 물질의 연평균 노출 농도 차(µg/m³)와 평가 인구'
            questions.append(' · '.join(gaps)+'에 필요한 입력은 '+target+'입니다.')
        elif work['order'] is None and '같은 기준선' in work['condition']:
            questions.append('물질별 기준선과 평가 경계가 공통인지 확인해 주세요.')
    return '\n\n'.join(questions) or None


def _outcomes(work):
    focus=work['focus']
    if focus=='cost':
        return ''
    lines=[]
    for row in work['rows'].values():
        amount, ratio=row['metrics'][focus],row['ratios'][focus]
        if amount is None:
            continue
        unit=unit_for(row,focus)
        line=f"- **{row['title']}** · {shown(amount, 3)} {unit}"
        if ratio is not None:
            line+=f' · {shown(ratio, 2)}원 / {unit}'
        lines.append(line)
    return '\n'.join([f"**{FOCUSES[focus]}**", *lines]) if lines else ''


def try_respond(previous,text,regions,*,config=None):
    previous=previous or {}
    active=previous.get('route')==KIND and not NEW.search(text)
    begins=starts(text)
    if not (active or begins):
        return None
    region,problem=resolve(text,regions)
    city=city_label(text,regions) if not region else None
    if not (begins or FOLLOWUP.search(text) or city or region and is_region_reply(text,region,regions)):
        return None
    from .conversation import new_state

    snapshot=deepcopy(previous or new_state())
    archive_result(snapshot)
    old=snapshot.get('fields',{}) if active else {}
    state=new_state()
    state.update(route=KIND,fields=deepcopy(old),revision=snapshot['revision']+1,history=snapshot['history'],
                 question=((snapshot['question']+'\n' if old else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='기간·가격·비용 부담 범위를 맞추고 성과 단위를 각각 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if problem and not city:
        return reply(str(problem),str(problem))
    try:
        items=extract(text)
        geo={}
        if city:
            area,quote=city
            geo=dict(region='city:'+area,region_name=area,geo='assumed_city')
        elif region:
            area=next(row['name'] for row in regions if row['code']==region)
            quote=next((part for part in reversed(area.split()) if part in text),None)
            geo=dict(region=region,region_name=area,geo='district')
        if geo and quote:
            items['region_name']=dict(key='region_name',label='평가 지역',value=geo['region_name'],quote=quote)
        changed=bool(old.get('region') and geo.get('region') and old['region']!=geo['region'])
        existing={} if changed else old
        if raw:=items.pop('same_boundary',None):
            focus=(items.get('focus') or {}).get('value',existing.get('focus','mass'))
            if focus=='cost':
                raise ValueError('공통 경계를 확인할 성과를 직접 배출 또는 주민 노출 중에서 먼저 골라 주세요.')
            key=focus+'_boundary'
            items[key]={**raw,'key':key,'label':label(key)}
        updates={key:row['value'] for key,row in items.items()}
        fields=update(existing,{**updates,**geo})
        selected=select(text,list(items.values()),'공공비용 관점과 기준년, 정책별 지출과 성과 지표, 직접 배출과 주민 노출의 단위를 구분하세요.',
                        config) if config is not None and items else []
        work=evaluate(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 변경 조건을 확인하지 못했습니다. 어느 정책의 조건인지 다시 알려주세요.','적용할 정책, 항목과 단위를 확인해 주세요.')
    except ValueError as error:
        return reply(str(error),str(error))

    state['fields']=fields
    if changed:
        state['question']=text
    if selected:
        values={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문에서 확인한 비용 범위·성과 단위') for row in selected])
    prompt=_missing(fields,work)
    result=build(fields,state['question'],prompt,work=work)
    answers=[]
    if changed or city and not old.get('region'):
        answers.append(f"{fields['region_name']}의 입력 시나리오로 비교합니다.")
    if result['metrics']:
        state['result']=result
        answers.append(result['summary'])
        if outcomes:=_outcomes(work):
            answers.append(outcomes)
    elif fields.get('scope'):
        answers.append(f"{SCOPES[fields['scope']]} 비용부터 정리합니다.")
    else:
        answers.append('같은 기간의 비용을 비교하고 직접 배출과 주민 노출은 각각의 단위로 확인합니다.')
    if 'focus' in updates and work['focus']=='exposure' and any(row['metrics']['exposure'] is None for row in work['rows'].values()):
        answers.append('노출을 보려면 정책 전후의 동일 물질 농도, 적용 인구와 기간이 필요합니다. 배출 질량만으로 농도 변화를 계산하지 않습니다.')
    if 'transfer_review' in updates:
        answers.append('타 도시 단가는 가격연도와 부담 범위부터 맞춥니다. 청소 빈도·도로와 교통 조건, 차량 구성, 기준 배출·노출 인구를 현지 자료와 대조해 주세요.')
    if 'missing_benefits' in updates:
        answers.append('편익 미확보는 별도로 표시합니다. 근거가 확인된 0원은 0원으로 기록합니다.')
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers),prompt)
