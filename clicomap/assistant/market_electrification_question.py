"""Continue a market electrification question with only verified scenario inputs."""

from copy import deepcopy
import re

from clicomap.planning.market_electrification import SPECS, compare
from clicomap.reporting.market_electrification import KIND, build

from .conversation_state import archive_result, result_revision
from .market_electrification_intake import (FOLLOWUP, PARTICLE, REPLAY, RESET, extract, looks_numeric,
                                             opening, short_reply)
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


def _next(fields, work):
    focus = fields['focus']

    def ask(key, note=''):
        title,unit,_ = SPECS[key]
        return key, f'{title}({unit})을 알려주세요.'+(' '+note if note else ''), []

    if focus=='ledger':
        if 'ledger_fuel' not in fields:
            return 'ledger_fuel','이 장부에 기록한 연료가 LPG인지 숯인지 알려주세요.',['LPG','숯']
        for key in ('purchases','opening','closing','returns','other'):
            if key not in fields:
                return ask(key,'해당 항목이 없으면 0kg으로 확인합니다.' if key in ('returns','other') else '')
        return None, None, []
    for key in ('sites','days'):
        if key not in fields:
            return ask(key)
    if focus=='days' and 'earlier_days' not in fields:
        return ask('earlier_days')
    if focus in ('cost','days'):
        for key in ('wire_quote','rental','load'):
            if key not in fields:
                return ask(key)
        if 'rental_includes_charge' not in fields:
            return ('rental_includes_charge','임차료에 배터리를 충전할 전기비도 들어 있나요?',
                    ['임차료에 충전비 포함','충전비 별도'])
        if not fields['rental_includes_charge'] and 'efficiency' not in fields:
            return ask('efficiency')
        if 'rate' not in fields:
            if 'wire_rate' not in fields and (fields['rental_includes_charge'] or 'battery_rate' in fields):
                return ask('wire_rate')
            if 'wire_rate' in fields and 'battery_rate' not in fields and not fields['rental_includes_charge']:
                return ask('battery_rate')
            if 'wire_rate' not in fields and 'battery_rate' not in fields:
                return ask('rate','인입과 충전의 단가가 다르면 각각 입력할 수 있습니다.')
        if 'fees' not in fields:
            return ('fees','월 기본요금도 비교에 포함할까요?',['월 기본요금 포함','월 기본요금 별도'])
        if fields['fees']=='include':
            for arm in ('wire','battery'):
                if arm=='battery' and fields.get('rental_includes_charge'):
                    continue
                for key in (arm+'_monthly',arm+'_months'):
                    if key not in fields:
                        return ask(key,'계약 개월 수는 개장일과 별도로 확인합니다.' if key.endswith('_months') else '')
        if focus=='cost' or not fields.get('needs_emissions'):
            return None, None, []
    if 'pollutant' not in fields:
        return 'pollutant','비교할 배출물질을 하나 알려주세요.',['PM2.5','PM10','NOx','CO2']
    for fuel in ('lpg','charcoal'):
        if fuel not in fields:
            return ask(fuel)
        if fields[fuel] and fuel+'_factor' not in fields:
            return ask(fuel+'_factor',f'같은 {fields["pollutant"]}에 적용할 연소 계수입니다.')
    for key in ('replaced','load','efficiency','grid_factor'):
        if key not in fields:
            note = '전기 인입과 배터리 충전의 소비단 경계를 일치시킵니다.' if key=='grid_factor' else ''
            return ask(key,note)
    return None, None, []


def _merged(old, parsed):
    fields = {**old, **{key:item['value'] for key,item in parsed.items()}}
    fields.setdefault('focus','cost')
    if (fields['focus']=='days' and 'days' in parsed and 'earlier_days' not in fields and
            old.get('days') not in (None,fields['days'])):
        fields['earlier_days'] = old['days']
    if 'pollutant' in parsed and old.get('pollutant') not in (None,fields['pollutant']):
        for key in ('lpg_factor','charcoal_factor','grid_factor'):
            if key not in parsed:
                fields.pop(key,None)
    if 'replaced' in parsed and old.get('replaced') not in (None,fields['replaced']) and 'load' not in parsed:
        fields.pop('load',None)
    if 'ledger_fuel' in parsed and old.get('ledger_fuel') not in (None,fields['ledger_fuel']):
        for key in ('purchases','opening','closing','returns','other','ledger_sites'):
            if key not in parsed:
                fields.pop(key,None)
    return fields


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route')==KIND and not RESET.search(text)
    start = opening(text)
    pending = (previous.get('clarification') or {}).get('field') if active else None
    if not start and not active:
        return None
    region, issue = resolve(text,regions)
    region_reply = bool(region and is_region_reply(text,region,regions))
    short = short_reply(text,pending)
    wrong_unit = pending in SPECS and short is None and looks_numeric(text) and not FOLLOWUP.search(text)
    if not (start or FOLLOWUP.search(text) or (active and (text==REPLAY or PARTICLE.fullmatch(text.rstrip('.!')) or
            short is not None or wrong_unit or region_reply or issue))):
        return None
    from .conversation import new_state

    snapshot = deepcopy(previous or new_state())
    old = snapshot['fields'] if active else {}
    changed = bool(region and old.get('region') and region!=old['region'])
    state = new_state()
    state.update(route=KIND,fields=deepcopy(old),revision=snapshot['revision']+1,history=snapshot['history'],
                 question=((snapshot['question']+'\n' if old and not changed else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(content, field=None, prompt=None, choices=(), *, preserve=False):
        if preserve and active and snapshot.get('result'):
            state.update(result=snapshot['result'],result_revision=result_revision(snapshot),question=snapshot['question'])
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='노점 운영·계약·연료 장부를 같은 비교 범위에서 확인합니다.')
            state['view_request'] = '대화'
            if field:
                state['clarification']['field'] = field
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if issue:
        return reply(str(issue),pending,str(issue),preserve=True)
    if wrong_unit:
        prompt = previous['clarification']['prompt']
        return reply('현재 확인 중인 항목의 단위를 확인해 주세요. '+prompt,pending,prompt,preserve=True)
    numeric_keys = []
    try:
        base = {} if changed else old
        parsed = {} if text==REPLAY else extract(text,pending=None if changed else pending,previous=base)
        numeric_keys = [key for key,item in parsed.items() if type(item['value']) in (int,float)]
        if region:
            name = next(row['name'] for row in regions if row['code']==region)
            if quote := next((word for word in reversed(name.split()) if word in text),None):
                parsed['region_name'] = dict(key='region_name',label='검토 지역',value=name,quote=quote)
        fields = _merged(base,parsed)
        if region:
            fields.update(region=region,region_name=name)
        work = compare(fields)
        chosen = select(text,list(parsed.values()),
                        '야시장 노점 전기 인입안과 배터리 임차안입니다. 노점 공급 전력과 충전 소비 전력, '
                        '개장일과 계약 개월, 구매량과 장부 사용량을 구분하고 원문에 있는 후보를 모두 확인하세요.',
                        config) if config is not None and parsed else []
    except ProviderError as error:
        state['interpreter']='llm_rejected'
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,read_only=True,applied_fields={})
        prompt='AI가 이번 조건을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.'
        return reply(prompt,numeric_keys[0] if len(numeric_keys)==1 else pending,prompt,preserve=True)
    except ValueError as error:
        prompt=str(error)
        return reply(prompt,numeric_keys[0] if len(numeric_keys)==1 else pending,prompt,preserve=True)

    archive_result(snapshot)
    state.update(fields=fields,history=snapshot['history'])
    if chosen:
        values = {row['key']:row['value'] for row in chosen}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                reason='원문에서 노점·기간·단위를 확인') for row in chosen])
    field,prompt,choices=_next(fields,work)
    result=build(fields,state['question'],prompt)
    context = {
        'cost':'같은 노점 공급 전력량을 기준으로 인입의 일회 공사비와 배터리 임차료·충전 전기비를 각각 계산합니다.',
        'days':'개장일이 바뀌면 전기 사용량과 일별 임차료가 달라집니다. 공사비와 계약 개월 수는 설정한 값을 적용합니다.',
        'ledger':'구매 영수증은 구매량 자료입니다. 같은 기간의 재고·반품·타용도를 맞추면 대상 노점의 사용량을 집계할 수 있습니다.',
        'emissions':'골목에서는 LPG와 숯 연소 배출을 확인하고, 인입과 배터리 충전의 전기 사용에 따른 발전 부문 배출을 따로 계산합니다. 조리 자체의 매연은 별도입니다.',
    }
    pieces=[]
    if start or 'focus' in parsed or not result['metrics']:
        pieces.append(context[fields['focus']])
    if 'load' in old and 'load' not in fields and 'replaced' in parsed and not changed:
        pieces.append('연료 대체율이 바뀌어 이전 전력량은 재확인합니다. 새 대체율의 노점당 하루 전력량을 알려주세요.')
    if result['metrics']:
        state['result']=result
        pieces.append(result['summary'])
    if prompt:
        pieces.append(prompt)
    return reply('\n\n'.join(pieces),field,prompt,choices)
