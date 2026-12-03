"""Keep the region, the two budgets, and commissioning edits in one dialogue."""

from copy import deepcopy

from clicomap.planning.annual_budget import HORIZON, OPERATING, REFERENCE, assess, label, update
from clicomap.reporting.annual_budget import KIND, build, descriptions, n

from .annual_budget_intake import NEW, extract, follows, starts
from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route')==KIND and not NEW.search(text)
    opening = starts(text)
    if not (active or opening):
        return None
    region, problem = resolve(text,regions)
    city = city_label(text,regions) if not region else None
    if not (opening or follows(text) or city or region and is_region_reply(text,region,regions)):
        return None

    from .conversation import new_state

    old = deepcopy(previous or new_state())
    archive_result(old)
    confirmed = old['fields'] if active else {}
    state = new_state()
    state.update(route=KIND,fields=deepcopy(confirmed),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if confirmed else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(content, prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='두 비용 한도와 가동시점, 같은 물질의 첫해 감축을 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if problem and not city:
        return reply(str(problem),str(problem))
    try:
        items = extract(text)
        area = {}
        if city:
            name, quote = city
            area = dict(region='city:'+name,region_name=name,geo='input_city')
        elif region:
            name=next(row['name'] for row in regions if row['code']==region)
            quote=next((part for part in reversed(name.split()) if part in text),None)
            area = dict(region=region,region_name=name,geo='district')
        if area and quote:
            items['region_name']=dict(key='region_name',label=label('region_name'),value=name,quote=quote)
        if not items:
            raise ValueError('어느 사업의 비용이나 가동 조건을 바꿀까요? 후보 이름과 금액·기간을 같이 알려주세요.')
        changes = {key:row['value'] for key,row in items.items() if key not in ('split_context','region_name')}
        moved = bool(confirmed.get('region') and area and area['region']!=confirmed['region'])
        fields = update({} if moved else confirmed, {**changes,**area})
        selected = select(text,list(items.values()),
                          '초기비 한도와 연간 가동비 한도, 첫해 실제 운영비와 12개월 정상 운영비, 후보별 가동·효과 지연과 물질 목표를 구분하세요.',
                          config) if config is not None else []
        work = assess(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 이번 입력을 확인하지 못했습니다. 변경 전 계산은 기록에서 다시 볼 수 있습니다.',
                     '적용할 한도나 후보·가동 시점을 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))
    state['fields']=fields
    if moved:
        state['question']=text
    if selected:
        values={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='비용 구분·사업·가동월·물질을 원문에서 확인') for row in selected])
    answers=[]
    prompts=list(work['questions'])
    if work['plans']:
        state['result']=build(fields,state['question'],work=work)
        answers.append(state['result']['summary'])
    elif 'opex_limit' in changes:
        amount=n(fields['opex_limit'])
        answer=f'운영비 한도 **{amount}원**을 기록했습니다.'
        if 'basis' in fields:
            answer+=f' {OPERATING[fields["basis"]]} 기준입니다.'
        answers.append(answer)
    elif opening and not confirmed:
        area_name=fields.get('region_name')
        answers.append((area_name+'의 ' if area_name else '')+'후보별 초기비와 운영비를 나눠 첫해 계획을 비교합니다.')
    if changes.get('intent')=='evidence':
        answers.append('아래 공개자료는 규모와 지원 조건을 확인하는 데 쓸 수 있습니다. 개별 설치 단가, 운영비, 직접 감축량에는 확인된 현장 입력이 필요합니다.\n\n'+descriptions(fields))
    if changes.get('intent')=='diagnosis' and work['plans']:
        if work['diagnosis']:
            options=[]
            for key, plan in work['diagnosis'].items():
                note='완화 후에도 미달'
                if plan:
                    note='목표 충족 · 초기비 '+n(plan['capex'])+'원 · 운영비 한도 적용액 '+n(plan['cap12']/HORIZON)+'원'
                options.append('- '+REFERENCE[key]+' · '+note)
            answers.append('한도와 일정을 각각 바꿔 본 결과입니다.\n\n'+'\n'.join(options))
        elif work['targets']:
            answers.append('현재 안이 모든 목표를 충족하므로 제약을 완화할 필요가 없습니다.')
        else:
            prompts.append('미달 조건을 찾으려면 물질별 첫해 최소 감축 목표를 알려주세요.')
    if fields.get('intent')=='delay' and work['case']=='reference' and not any('지연된 공장' in q for q in prompts):
        prompts.insert(0,'기준 가동 시작은 유지하고, 늦어지는 후보와 추가 지연 개월을 알려주세요.')
    prompt='\n\n'.join(prompts) or None
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers) or '초기비와 운영비 한도를 각각 확인합니다.',prompt)
