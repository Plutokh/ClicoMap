"""Collect scoped travel evidence and compare alternative-level vehicle trip totals."""

from copy import deepcopy
import re

from .conversation_state import archive_result
from clicomap.planning.transit_demand import (ACTIVITY_INPUTS, ALTERNATIVES, COST_INPUTS, PERIODS, SHIFT_INPUTS,
                                             activity_distances, assess, budget_comparison, positive_threshold_actions,
                                             required_emission_keys, trip_fields, validate_amount)

from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, resolve
from .source_selection import select
from .transit_extension_intake import (
    ACTION, AMOUNT, EXHAUST, SHIFT, SPECIES, cost_items, emission_items, shift_items, single_pending_input,
)


KIND = 'transit_demand'
EXPAND = r'버스.{0,12}(?:증차|증편)|(?:버스\s*)?배차\s*간격.{0,6}(?:줄|단축)'
DISCOUNT = r'환승\s*(?:요금\s*)?할인'
TITLE = '버스 증차와 환승 할인 · 승용차 대체 통행'
TABLE = '시간대별 대체 차량통행(건)'
METHOD = '대안별 차량통행 대체 합계 = 같은 기간의 중복 없는 시간대별 대체 건수의 합. 합계를 직접 제시하면 해당 합계로 비교합니다.'
BAND = re.compile(r'(?P<commute>(?:평일\s*)?(?:출퇴근(?:\s*시간대)?|첨두))|(?P<other>평일\s*(?:그\s*외|기타|비첨두)|비첨두)|(?P<weekend>주말)|(?P<total>평가\s*기간\s*합계|전체|합계)')
TRIP_ROLE = re.compile(r'(?:승용차|자가용).{0,24}(?:대체|전환|줄인|줄어든)|(?:대체|전환|줄인|줄어든).{0,18}(?:승용차|자가용)')
RIDERS = re.compile(r'태그|승차\s*(?:건|횟수)|탑승|사람\s*통행|인\s*통행|\d\s*(?:명|인회)|이용객')
TRIP_VALUE = re.compile(rf'(?<![\w.,-])(?P<amount>{AMOUNT})\s*건(?!당|물|설)')
BARE_VALUE = re.compile(rf'^\s*(?:은|는|이|가|의|[:=])?\s*(?P<amount>{AMOUNT})\s*건(?=$|\s|[,.;·]|으로|로|입니|예요|이에요)')
RATE = re.compile(r'하루|일평균|일일|[일주월]\s*당|월\s*평균|평균\s*/\s*[일주월]|건\s*/\s*[일주월]')
YEAR_RATE = re.compile(r'연간|연평균|매년|년\s*당|건\s*/\s*년')
PARTIAL_BAND = re.compile(r'평일|평상일|주중|공휴일|토요일|일요일|심야|오전|오후|출근|퇴근')
EVIDENCE = re.compile(r'승차\s*태그.{0,36}(?:그대로\s*확인|전환.{0,12}(?:확인|알|근거))|'
                      r'(?:보유|공개)\s*(?:버스\s*)?운행\s*(?:자료|기록|이력|표본)|2007번.{0,18}(?:운행|자료|표본|이력)')
BUDGET_TABLE = '같은 재원 기준의 대안별 지출'


def _trip_items(text, *, continuation, years):
    """Parse values only in named alternative clauses and retain the literal spans."""
    action_matches = list(ACTION.finditer(text))
    rider_context=bool(RIDERS.search(text))
    items = {}
    for pos, action in enumerate(action_matches):
        end = action_matches[pos+1].start() if pos+1 < len(action_matches) else len(text)
        block = text[action.end():end]
        bands = list(BAND.finditer(block))
        block_prefix=block[:bands[0].start()] if bands else ''
        claim_by_band = [(band.lastgroup, band.end(), bands[i+1].start() if i+1 < len(bands) else len(block))
                         for i, band in enumerate(bands)] or [('total', 0, len(block))]
        for band, numeric_start, stop in claim_by_band:
            clause = block[numeric_start:stop]
            scoped_clause=block_prefix+clause
            if RIDERS.search(scoped_clause):
                continue
            explicit_role=TRIP_ROLE.search(scoped_clause)
            if band=='total' and PARTIAL_BAND.search(scoped_clause):
                continue
            if (continuation or explicit_role) and TRIP_VALUE.search(clause) and (RATE.search(scoped_clause) or years!=1 and YEAR_RATE.search(scoped_clause)):
                raise ValueError('일·월·연간 평균 대신, 선택한 평가기간 전체에 해당하는 차량통행 건수를 알려주세요.')
            matches = list(TRIP_VALUE.finditer(clause)) if explicit_role else []
            if not matches and continuation and not rider_context and (bare := BARE_VALUE.match(clause)):
                if len(list(TRIP_VALUE.finditer(clause)))>1:
                    raise ValueError('같은 대안·시간대에 건수가 두 개 이상 있습니다. 적용할 값을 하나만 알려주세요.')
                suffix=clause[bare.end():].lstrip()
                if not suffix or re.match(r'[,.;·!?]|으로|로|입니다|이에요|예요|이며|이고|으로\s*변경', suffix):
                    matches=[bare]
            if not matches:
                continue
            values = {number_value(match['amount']) for match in matches}
            if len(values)!=1:
                raise ValueError('같은 대안·시간대에 건수가 두 개 이상 있습니다. 적용할 값을 하나만 알려주세요.')
            value=values.pop()
            if not 0 <= value <= 10**11 or int(value)!=value:
                raise ValueError('승용차 대체 차량통행 건수는 0 이상의 정수로 알려주세요.')
            key=f'trip_{action.lastgroup}_{band}'
            if key in items and items[key]['value']!=value:
                raise ValueError('같은 대안·시간대의 건수가 서로 다릅니다. 적용할 값을 하나만 알려주세요.')
            quote=text[action.start():action.end()+numeric_start+matches[-1].end()]
            items[key]=dict(key=key,value=int(value),quote=quote,
                            label=f"{ALTERNATIVES[action.lastgroup]} · {PERIODS.get(band, '평가기간 합계')}")
    return list(items.values())


def build(fields, question):
    if fields.get('transit_mode')=='evidence':
        from clicomap.reporting.transit_evidence import build as build_evidence

        return build_evidence(fields,question)
    if fields.get('transit_mode') in ('shift','emission'):
        from .transit_extension_results import build as build_extension

        return build_extension(fields,question)
    from .conversation_models import _envelope, _input, _metric

    totals, rows=assess(fields)
    bus, fare=totals['bus'], totals['fare']
    comparison=('두 대안의 입력 건수가 같습니다.' if bus==fare else
                f"{'버스 증차' if bus>fare else '환승 할인'} 쪽이 {abs(bus-fare):,}건 더 많습니다.")
    context = f"{fields['region_name']}의 {fields['years']}년"
    counts = f'승용차 대체 통행은 버스 증차 {bus:,}건, 환승 할인 {fare:,}건입니다.'
    summary = f'{context} 입력을 합산하면, {counts} {comparison}'
    inputs=[_input('지역',fields['region_name']),_input('평가 기간',fields['years'],'년')]
    if 'budget_krw' in fields:
        inputs.append(_input('제시 예산',fields['budget_krw'],'원',source='질문에 제시한 평가 맥락 · 대안별 실제 지출 미입력'))
    inputs += [_input(f'{action} · {band}',fields[key],'건',source='사용자가 제시한 대체 차량통행 건수 · 출처 미확인')
               for key,(action,band) in trip_fields(fields.get('periods')).items()]
    metrics=[_metric(action+' 대체 통행',totals[name],'건') for name,action in ALTERNATIVES.items()]
    metrics.append(_metric('차이 · 증차 − 할인',bus-fare,'건'))
    tables = {TABLE:rows}
    document = {'method':METHOD,'source_snapshot':{'sources':[]},'totals':totals}
    notes = ['각 대안은 같은 평가 기간·범위의 사용자 제시 차량 통행 건수에 근거합니다.',
             '승차 태그와 이용객 수는 별도 지표입니다. 대안의 지출과 배출은 각각 실제 비용, 대체 차량·추가 버스 주행거리와 배출계수가 필요합니다.']
    if budget:=budget_comparison(fields,totals):
        document['budget'] = budget
        tables[BUDGET_TABLE] = [
            {'대안':row['action'],'입력 지출(원)':row['cost'],'한도 잔액(원)':row['remaining'],
             '대체 1건당 지출(원)':row['unit_cost'],
             '예산 판정':'한도 이내' if row['feasible'] is True else '한도 초과' if row['feasible'] is False else '확인 필요'}
            for row in budget['rows'].values()
        ]
        for key,row in budget['rows'].items():
            if row['cost'] is not None:
                inputs.append(_input(COST_INPUTS['cost_'+key],row['cost'],'원',basis='사용자 입력 · 같은 기간·재원 범위 가정'))
            if row['remaining'] is not None:
                metrics.append(_metric(row['action']+' · 예산 잔액',row['remaining'],'원'))
        if budget['status']=='none':
            decision = '두 대안 모두 제시한 예산 한도를 초과합니다.'
        elif budget['status']=='eligible':
            best = '·'.join(ALTERNATIVES[key] for key in budget['best'])
            decision = f'입력한 지출에서 예산 한도를 충족하는 대안 중 {best}의 대체 통행이 가장 많습니다.'
        else:
            decision = '예산 한도와 대안별 지출이 모두 확인되면 예산 내 순위를 표시합니다.'
        summary = f'{decision} {context} {counts}'
        notes.append('지출과 대체 통행은 같은 평가기간의 같은 재원 범위를 가정합니다. 예산에 맞추기 위해 입력한 지출과 통행을 비례 조정하지 않습니다.')
    return _envelope(KIND,TITLE,summary,metrics,rows,inputs,
                     document,notes,adapter_request={'fields':fields,'question':question},tables=tables)


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('저장된 대중교통 비교 결과와 입력을 대조할 수 없습니다.')


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    expand,discount=re.search(EXPAND,text),re.search(DISCOUNT,text)
    evidence = EVIDENCE.search(text)
    opening = expand and discount or discount and SHIFT.search(text) or evidence and '성남' in text
    active = previous.get('route') == KIND and not re.search(r'새\s*질문|처음부터|다른\s*정책', text)
    if not (opening or active):
        return None
    place, issue = resolve(text, regions)
    city = city_label(text, regions)
    short=single_pending_input(text,previous['fields']) if active and previous.get('clarification') else None
    if not (opening or active and (place or city or short or evidence or SHIFT.search(text) or EXHAUST.search(text) or
                                   previous['fields'].get('transit_mode')=='emission' and SPECIES.search(text) or
                                   re.search(r'통행|출퇴근|주말|평일|예산|기간|태그|환승|할인|증차|승용차|지출|사업비', text))):
        return None

    from .conversation import new_state

    old = deepcopy(previous or new_state())
    archive_result(old)
    fields = deepcopy(old['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, fields=fields, revision=old['revision']+1, history=old['history'],
                 question=(((old['question']+'\n추가 조건: ') if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(prompt=None, note=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=[],reason='같은 기간과 지역의 입력을 맞춥니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    if issue and not city:
        return reply(str(issue))
    name = city[0] if city else next((row['name'] for row in regions if row['code']==place), None)
    replace_place=bool(name and fields.get('region_name') not in (None,name))
    base={} if replace_place else fields
    items = []

    def item(key, value, quote, label):
        items.append(dict(key=key,value=value,quote=quote,label=label))

    year = re.search(r'(?<![\d.])([1-9]|[1-4]\d)\s*년\s*(?=동안|간|에서|으로|평가|입니다|이에요|\d|예산|[,.;]|$)',text)
    if year:
        item('years',int(year[1]),year[0],'평가 기간(년)')
    money = re.search(rf'(?:예산\s*(?:은|는|:)?\s*|(?<=년)\s*)({MONEY_NUM})\s*(원|억)(?=\s|[.?!]|에서|으로|이에요|입니다|$)',text)
    if money:
        amount = number_value(money[1])*(100_000_000 if money[2]=='억' else 1)
        if not 0 <= amount <= 1e13:
            return reply('평가에 사용할 예산을 0원 이상으로 알려주세요.')
        item('budget_krw',amount,money[0],'비교에 제시한 예산')
    if split := re.search(r'(?:출퇴근.{0,15}주말|주말.{0,15}출퇴근|평일.{0,15}주말).{0,10}(?:구분|나눠|분리)|시간대별(?:로)?\s*(?:구분|비교)',text):
        item('periods',list(PERIODS.values()),split[0],'통행 구분')
    if combine := re.search(r'통행\s*구분\s*없이|평가\s*기간\s*합계로\s*비교',text):
        if any(row['key']=='periods' for row in items):
            return reply('시간대별로 비교할지 평가기간 합계로 비교할지 하나를 골라주세요.')
        item('periods',[],combine[0],'통행 구분')
    if name:
        item('region_name',name,city[1] if city else text,'검토 지역')
    previous_mode=fields.get('transit_mode')
    shift,exhaust=SHIFT.search(text),EXHAUST.search(text)
    if shift and exhaust:
        return reply('이용자 구성에 따른 승용차 전환 추정과 차량 배출 수지를 한 단계씩 계산할 수 있습니다. 먼저 볼 항목을 골라 주세요.')
    if shift:
        item('transit_mode','shift',shift[0],'환승 할인 전환 추정')
    elif exhaust:
        item('transit_mode','emission',exhaust[0],'배기관 배출 수지')
    elif evidence and '성남시' in (name or base.get('region_name','')):
        item('transit_mode','evidence',evidence[0],'공개 운행 기록과 전환 추정의 경계')
    elif reset:=re.search(r'대체\s*통행\s*(?:건수\s*)?비교로\s*돌아',text):
        item('transit_mode','counts',reset[0],'대체 차량통행 비교')
    mode=next((row['value'] for row in items if row['key']=='transit_mode'),previous_mode)
    years=int(year[1]) if year else base.get('years')
    try:
        if short:
            short['value']=number_value(short['value'])
            validate_amount(short['key'],short['value'])
            items.append(short)
        if mode=='shift':
            items.extend(shift_items(text,years=years))
        elif mode=='emission':
            items.extend(emission_items(text,base,years=years))
        items.extend(cost_items(text,years))
        trips = (_trip_items(text,continuation=active and mode!='emission',years=years)
                 if mode not in ('shift','evidence') and (mode!='emission' or TRIP_ROLE.search(text)) else [])
    except ValueError as error:
        return reply(str(error))
    split_trips=[row for row in trips if not row['key'].endswith('_total')]
    if split_trips and len(split_trips)!=len(trips):
        return reply('평가기간 합계와 시간대별 건수를 함께 입력했습니다. 비교할 한 가지 범위를 골라주세요.')
    explicit_periods=next((row for row in items if row['key']=='periods'),None)
    if split_trips and explicit_periods is None and not base.get('periods'):
        item('periods',list(PERIODS.values()),split_trips[0]['quote'],'통행 구분')
    periods=next((row['value'] for row in items if row['key']=='periods'),base.get('periods'))
    if trips and any(row['key'] not in trip_fields(periods) for row in trips):
        return reply('선택한 기간 구분에 맞는 건수를 알려주세요. 시간대별 비교에는 평일 출퇴근·평일 그 외·주말 건수가 필요합니다.')
    items.extend(trips)
    try:
        selected = select(text,items,'대중교통 정책의 지역·기간과 이번에 입력한 통행, 이전 수단 또는 배출 관련 조건을 원문에서 확인하세요.',config) if items and config is not None else []
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('이번 변경을 다시 입력하거나 입력 체크리스트에서 값을 직접 적용해 주세요.',str(error))
    updates = {row['key']:row['value'] for row in items}
    keep_evidence=bool(re.search(r'(?:나머지|기존)\s*(?:조건|수치|값)(?:은|는|을)?\s*그대로\s*유지',text))
    changed_year='years' in updates and 'years' in fields and fields['years']!=updates['years']
    changed_budget='budget_krw' in updates and 'budget_krw' in fields and fields['budget_krw']!=updates['budget_krw']
    changed_scope=replace_place or changed_year or changed_budget and not keep_evidence
    changed_bands=bool(periods)!=bool(fields.get('periods'))
    previous_counts=any(key.startswith(('trip_','shift_','emission_','cost_')) for key in fields)
    if changed_scope:
        scopes=('trip_','shift_','emission_','cost_')
        fields={key:value for key,value in base.items() if not key.startswith(scopes) or key in ('emission_species','emission_alternative')}
        state['fields']=fields
    elif changed_bands:
        fields={key:value for key,value in fields.items() if not key.startswith('trip_')}
        state['fields']=fields
    if 'emission_species' in updates and updates['emission_species']!=fields.get('emission_species'):
        for key in list(fields):
            if key.startswith('emission_') and key.endswith('_factor'):
                del fields[key]
    if replace_place:
        state['question']=text
    if 'shift_car_share' in updates:
        fields.pop('shift_car_share_range',None)
    elif 'shift_car_share_range' in updates:
        fields.pop('shift_car_share',None)
    for action in ALTERNATIVES:
        prefix=f'emission_{action}_'
        for derived,parts in (('car_km',('car_trip_km',)),('bus_km',('bus_runs','bus_run_km'))):
            if prefix+derived not in updates and any(prefix+part in updates for part in parts):
                fields.pop(prefix+derived,None)
    fields.update(updates)
    if selected:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                   proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                                   reason='평가 범위와 원문을 확인') for row in selected])
    if fields.get('transit_mode')=='evidence':
        if '성남시' in fields.get('region_name',''):
            try:
                state['result'] = result = build(fields,state['question'])
            except (OSError,ValueError):
                return reply('성남 버스 운행 표본을 읽을 수 없습니다. 노선별 운행 기록이나 전환 조사 자료가 있으면 입력해 주세요.')
            return reply(note=result['summary'])
        fields.pop('transit_mode',None)
        mode = None
    scope = ' · '.join(filter(None,(fields.get('region_name'),f"{fields['years']}년" if 'years' in fields else None,
                                   f"제시 예산 {fields['budget_krw']:,.0f}원" if 'budget_krw' in fields else None)))
    summary = ('검토 범위는 '+scope+'입니다. ' if scope else '')+'버스 증차와 환승 할인으로 줄어드는 승용차 통행을 비교합니다.'
    if fields.get('periods'):
        summary += ' 평일 출퇴근·평일 그 외·주말로 나눠 같은 통행을 두 번 세지 않습니다.'
    if re.search(r'태그|기존\s*대중교통|절반',text):
        summary += ' 승차 태그는 이용을 보여줍니다. 이전 이동수단 조사나 표본 대조로 승용차에서 바뀐 통행을 구분합니다.'
    if changed_scope and previous_counts:
        summary += ' 바뀐 범위의 통행·배출 입력을 다시 확인합니다.'
    if missing := [label for key,label in (('region_name','공통 대상 지역'),('years','공통 평가 기간(년)')) if key not in fields]:
        received = ' 기존 대중교통 비중은 50%로 받았습니다.' if mode=='shift' and fields.get('shift_existing')==50 else ''
        return reply('이 계산에 적용할 '+'·'.join(missing)+'을 알려주세요.',summary+received)
    if mode=='shift':
        summary = scope+'의 환승 할인 이용 인통행을 이전 이동수단별로 나눠 승용차 대체 차량통행을 추정합니다.'
        if 'shift_existing' in fields:
            summary += f" 기존 대중교통 이용 비중은 {fields['shift_existing']:g}%입니다."
        missing=[key for key in SHIFT_INPUTS if key not in fields]
        if missing==['shift_car_share']:
            state['result']=result=build(fields,state['question'])
            return reply('범위를 좁히려면 나머지 중 승용차 전환 비중을 알려주세요. 예를 들어 “60%” 또는 “나머지 중 승용차 전환 비중 30~60%”입니다.',result['summary'])
        if missing:
            return reply('같은 기간 기준으로 '+', '.join(f'{SHIFT_INPUTS[key][0]}({SHIFT_INPUTS[key][1]})' for key in missing)+'을 알려주세요.',summary)
    elif mode=='emission':
        summary = scope+'에서 줄어든 승용차 배출과 추가 버스 배출을 따로 계산합니다.'
        if 'emission_species' not in fields:
            return reply('먼저 평가할 물질을 알려주세요. 예를 들어 NOx, PM2.5 또는 PM10을 선택할 수 있습니다.',summary)
        try:
            effective,_ = activity_distances(fields)
        except ValueError as error:
            state['fields'] = deepcopy(old['fields']) if active else {}
            state['extraction'] = {}
            state['interpreter'] = new_state()['interpreter']
            return reply(str(error))
        if missing := [(action,label+'('+unit+')') for key,(action,label,unit) in required_emission_keys(effective).items() if key not in effective]:
            first=missing[0][0]
            if positive_threshold_actions(effective):
                state['result']=build(fields,state['question'])
                summary=state['result']['summary']
            return reply(f"{first}의 "+', '.join(label for action,label in missing if action==first)+'을 알려주세요.',summary)
    else:
        wanted=trip_fields(fields.get('periods'))
        missing=[f'{action} {band}' for key,(action,band) in wanted.items() if key not in fields]
        if missing:
            return reply('승용차에서 전환한 통행 건수를 차량 기준으로 알려주세요. 필요한 항목은 '+', '.join(missing)+'입니다.',summary)
    state['result']=result=build(fields,state['question'])
    budget = result['document'].get('budget')
    if budget and budget['status']=='missing':
        return reply('같은 재원 기준의 예산 한도와 두 대안의 지출 중 빠진 값을 알려주세요.',result['summary'])
    return reply(note=result['summary'])
