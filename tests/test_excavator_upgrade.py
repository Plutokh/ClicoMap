"""Check excavator activity, reference factors, costs and matched observations."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.excavator_upgrade import CAPSS_CHOICE, GRANT_CHOICES, LOAD_CHOICE, MATCHED_CHOICE, PRICE_ONLY, assess
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'41590','name':'경기도 화성시'}]
INTRO = '경기 화성시입니다. 대형 굴착기 엔진 교체와 저공해 연료 사용을 검토합니다. '
COMPARE = INTRO+'노후 굴착기 12대의 엔진 교체와 유류 보조의 연간 감축량을 비교해주세요.'
SPRING = '봄철 작업은 업체가 따로 기록합니다.'
SPRING_HOURS = '봄철 대당 가동시간 300시간입니다.'
OTHER_HOURS = '봄철 이외 대당 가동시간 700시간입니다.'
ENGINES = '기존 엔진 Tier-1, 교체 엔진 Tier-4, 기존 엔진 정격출력 150kW, 교체 엔진 정격출력 150kW.'
FUEL = '대체 연료는 HVO입니다. 연료안 기존 연간 연료량 200,000L, 연료안 변경 후 연간 연료량 195,000L, 기존 연료 배출계수 41.904g/L, 대체 연료 배출계수 35g/L.'
PAYBACK = INTRO+'작업이 주 6일에서 주 4일로 줄면 회수기간이 얼마나 길어지나요?'
COST = '연간 작업 주수 45주, 대당 순초기비 1,200만원, 대당 작업일당 연료비 절감 50,000원/일, 대당 연간 추가 고정비 300만원/년.'
INSPECT = INTRO+'장비 검사자료로 현장에서 실제 배출한 먼지량을 검증할 수 있나요?'
MEASUREMENTS = '대상 물질 NOx, 기존 연간 배기관 실측 질량 8,000kg, 교체 후 연간 배기관 실측 질량 160kg.'
ENERGY = INTRO+'가동 시간, 엔진 출력, 배출계수를 입력부터 결과까지 연결해 보여주세요.'
SUPPORT = '화성시 굴착기 엔진 교체 공개 지원 단가 있나요?'


def ask(*texts,state=None,**kwargs):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)
        assert state['route']=='excavator_upgrade'
    return state


def work(state):
    return state['result']['document']['work']


@pytest.mark.parametrize('wording',[
    '해마다 고정으로 나가는 추가 관리 돈을 300만원/년으로 맞춰줘.',
    '장비마다 해마다 계속 내는 돈은 300만원/년이에요.',
    '장비마다 해마다 계속 내는 돈은 300만원이에요.',
])
def test_confirmed_field_binding_fills_the_open_annual_fixed_cost(monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(PAYBACK,COST.rsplit(',',1)[0]+'.')
    assert initial['pending_recheck']['keys']==['fixed'] and 'fixed' not in initial['fields']
    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append(payload)
        clause, = payload['clauses']
        [field] = clause['fields']
        assert clause['quote']==wording and field['field']=='fixed'
        assert field['current_value'] is None and field['waiting_for_value'] and field['unit']=='원/년'
        return {clause['id']:'fixed'}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(wording,state=initial,use_llm=True,config=object())
    assert len(calls)==1 and not final.get('pending_recheck')
    assert final['fields']=={**initial['fields'],'fixed':3_000_000}
    assert final['extraction']['interpreter']=='compatible_llm' and final['extraction']['applied_fields']=={'fixed':3_000_000}
    assert final['history'][-1]['result']==initial['result']
    validated = validate_result(final['result'])
    [first_input] = _relative_rows(final['extraction']['contextual_edits'],validated['adapter_request'])
    assert '대당 연간 추가 고정비' in first_input[0].label and first_input[0].label.endswith('입력')
    assert first_input[1].expression=='3,000,000 원/년 · 입력값 대입'
    assert any(metric['value']==2 for metric in validated['metrics'])


def test_the_open_fixed_cost_holds_when_the_model_selects_an_unrelated_field(monkeypatch):
    from clicomap.assistant import provider

    initial = ask(PAYBACK,COST.rsplit(',',1)[0]+'.')
    wording = '해마다 나가는 관리 비용은 300만원/년이에요.'

    def model(_prompt,payload,_schema,**_options):
        if 'clauses' in payload:
            return {payload['clauses'][0]['id']:'saving'}
        [input_row] = payload['source_inputs']
        assert input_row['key']=='fixed' and input_row['value']==3_000_000
        assert input_row['field_quote']=='대당 연간 추가 고정비'
        return {'input_ids':[input_row['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    held = ask(wording,state=initial,use_llm=True,config=object())
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert '입력 항목의 이름만' in held['clarification']['prompt'] and '300만원' in held['clarification']['prompt']
    final = ask('대당 연간 추가 고정비',state=held,use_llm=True,config=object())
    assert final['extraction']['interpreter']=='compatible_llm' and final['extraction']['applied_fields']=={'fixed':3_000_000}


@pytest.mark.parametrize(('months_reply','months','annual'),[
    ('여덟 달만 내요.',8,2_000_000),
    ('연중 매달 납부해요.',12,3_000_000),
    ('0개월이요.',0,0),
])
def test_monthly_cost_waits_for_months_then_applies_the_annual_amount(monkeypatch,months_reply,months,annual):
    from clicomap.assistant import provider
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(PAYBACK,COST.rsplit(',',1)[0]+'.')
    wording = '장비를 관리하는 데 한 달에 25만원이에요.'
    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append(payload)
        if 'clauses' in payload:
            [clause] = payload['clauses']
            [field] = clause['fields']
            assert (field['field'],field['input_unit'],field['unit'],field['needs_cost_months'])==('fixed','원/월','원/년',True)
            return {clause['id']:'fixed'}
        [row] = payload['source_inputs']
        assert row['quote']==wording and row['value']==annual
        assert wording in payload['question'] and months_reply in payload['question']
        assert row['unit_conversion']=={'input_unit':'원/월','input_value':'250000.0','factor':str(months),'basis_quote':months_reply}
        return {'input_ids':[row['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    held = ask(wording,state=initial,use_llm=True,config=object())
    assert held['input_disambiguation']['refinement']=='cost_months'
    assert held['input_disambiguation']['result_seal']==initial['result']['seal']
    assert '월 250,000원' in held['clarification']['prompt'] and '몇 개월분' in held['clarification']['prompt']
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    invalid = ask('13개월이에요.',state=held,use_llm=True,config=object())
    assert len(calls)==1 and invalid['fields']==initial['fields'] and invalid['input_disambiguation']['refinement']=='cost_months'
    restored = snapshot(invalid,{},invalid['messages'])['state']
    final = ask(months_reply,state=restored,use_llm=True,config=object())
    assert len(calls)==2 and final['fields']=={**initial['fields'],'fixed':annual}
    assert final['extraction']['interpreter']=='compatible_llm' and final['extraction']['applied_fields']=={'fixed':annual}
    result = validate_result(final['result'])
    [record] = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert months_reply in record[0].expression
    assert record[1].expression==f'250,000 원/월 × {months}개월/년 = {annual:,} 원/년'


def test_cost_months_reply_can_change_work_weeks_in_the_same_turn(monkeypatch):
    from clicomap.assistant import provider

    initial = ask(PAYBACK,COST)
    wording = '대당 연간 추가 고정비를 25만원/월로 바꿔줘.'
    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append(payload)
        rows = {row['key']:row for row in payload['source_inputs']}
        assert rows['fixed']['unit_conversion']['basis_quote']=='6개월분만요'
        assert rows['fixed']['existing_value']==3_000_000
        assert rows['weeks']['value']==40 and rows['weeks']['existing_value']==45
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    waiting = ask(wording,state=initial,use_llm=True,config=object())
    assert waiting['fields']==initial['fields'] and not calls
    final = ask('6개월분만요. 연간 작업 주수 40주입니다.',state=waiting,use_llm=True,config=object())
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['extraction']['applied_fields']=={'fixed':1_500_000,'weeks':40}
    assert any(metric['value']==pytest.approx(12/6.5) for metric in validate_result(final['result'])['metrics'])


@pytest.mark.parametrize('wording',[
    '장비 관리비는 월 25만원이에요. 한 해에 8개월만 내요.',
    '한 해에 8개월만 내요. 장비 관리비는 월 25만원이에요.',
    '장비 관리비는 월 25만원이고 한 해에 8개월만 내요.',
])
def test_monthly_cost_and_annual_coverage_apply_in_one_turn(monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(PAYBACK,COST.rsplit(',',1)[0]+'.')
    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append(payload)
        [clause] = payload['clauses']
        [field] = clause['fields']
        assert clause['quote'] in wording and '월 25만원' in clause['quote']
        assert clause['basis_quote'] in wording and '8개월' in clause['basis_quote']
        assert (field['field'],field['input_unit'],field['unit'],field['needs_cost_months'])==('fixed','원/월','원/년',False)
        return {clause['id']:'fixed'}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(wording,state=initial,use_llm=True,config=object())
    assert len(calls)==1 and not final.get('clarification')
    assert final['fields']=={**initial['fields'],'fixed':2_000_000}
    assert final['extraction']['interpreter']=='compatible_llm'
    result = validate_result(final['result'])
    [record] = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert calls[0]['clauses'][0]['basis_quote'] in record[0].expression
    assert record[1].expression=='250,000 원/월 × 8개월/년 = 2,000,000 원/년'
    assert any(metric['value']==pytest.approx(12/7) for metric in result['metrics'])


@pytest.mark.parametrize('other_period',['한 해에 10개월만 내요.','한 해에 13개월만 내요.'])
def test_conflicting_inline_cost_periods_hold_the_rate_and_ask_only_for_months(monkeypatch,other_period):
    from clicomap.assistant import provider

    initial = ask(PAYBACK,COST.rsplit(',',1)[0]+'.')
    wording = '장비 관리비는 월 25만원이에요. 한 해에 8개월만 내요. '+other_period

    def model(_prompt,payload,_schema,**_options):
        if 'clauses' in payload:
            [clause] = payload['clauses']
            assert 'basis_quote' not in clause and clause['fields'][0]['needs_cost_months']
            assert payload['question']==clause['quote'] and clause['quote'] in wording
            return {clause['id']:'fixed'}
        [source] = payload['source_inputs']
        assert source['value']==2_250_000 and source['unit_conversion']['basis_quote']=='9개월이에요.'
        return {'input_ids':[source['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    held = ask(wording,state=initial,use_llm=True,config=object())
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['input_disambiguation']['refinement']=='cost_months'
    assert held['input_disambiguation']['fields']==['fixed']
    assert '월 250,000원' in held['clarification']['prompt'] and '몇 개월분' in held['clarification']['prompt']
    final = ask('9개월이에요.',state=held,use_llm=True,config=object())
    assert final['fields']=={**initial['fields'],'fixed':2_250_000}
    assert final['extraction']['interpreter']=='compatible_llm'


def test_inline_cost_coverage_preserves_companion_weeks(monkeypatch):
    from clicomap.assistant import provider

    initial = ask(PAYBACK,COST)
    wording = '대당 연간 추가 고정비를 25만원/월로 바꿔줘. 한 해에 6개월만 내요. 연간 작업 주수 40주입니다.'

    def model(_prompt,payload,_schema,**_options):
        rows = {row['key']:row for row in payload['source_inputs']}
        assert rows['fixed']['unit_conversion']['basis_quote'] in wording
        assert rows['fixed']['unit_conversion']['factor']=='6' and rows['weeks']['value']==40
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(wording,state=initial,use_llm=True,config=object())
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['extraction']['applied_fields']=={'fixed':1_500_000,'weeks':40}
    assert any(metric['value']==pytest.approx(12/6.5) for metric in validate_result(final['result'])['metrics'])


@pytest.mark.parametrize('wording',[
    '장비 관리비는 월 25만원이에요. 8개월이에요.',
    '장비 관리비는 월 25만원이에요. 연료비는 월 40만원이에요. 한 해에 8개월만 내요.',
    '전체 장비 관리비는 25만원/월이에요. 한 해에 8개월만 내요.',
])
def test_unscoped_period_does_not_change_existing_analysis(monkeypatch,wording):
    from clicomap.assistant import provider

    def model(_prompt,payload,_schema,**_options):
        assert 'clauses' not in payload and 'source_inputs' not in payload
        return {'route':None,'updates':[]}

    monkeypatch.setattr(provider,'request_json',model)
    initial = ask(PAYBACK,COST.rsplit(',',1)[0]+'.')
    held = ask(wording,state=initial,use_llm=True,config=object())
    assert held['fields']==initial['fields'] and held['result']==initial['result']


@pytest.mark.parametrize('wording',[
    '대당 연간 추가 고정비는 적용 개월 수를 그대로 두고 월액만 30만원/월로 바꿔줘.',
    '대당 연간 추가 고정비를 30만원/월로 바꿔줘. 적용 개월 수는 그대로 유지해줘.',
    '납부 개월 수 그대로 두고 월액만 30만원으로 바꿔줘.',
])
def test_monthly_amount_changes_using_the_same_recorded_payment_period(monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.dashboard.model_implementation import _relative_rows

    calls = []

    def model(_prompt,payload,_schema,**_options):
        [row] = payload['source_inputs']
        calls.append(row)
        return {'input_ids':[row['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    initial = ask('대당 연간 추가 고정비를 25만원/월로 바꿔줘. 한 해에 8개월만 내요.',
                  state=ask(PAYBACK,COST),use_llm=True,config=object())
    assert initial['fields']['fixed']==2_000_000
    paused = ask('고마워요.',state=initial,use_llm=True,config=object())
    assert paused['result']==initial['result'] and paused['extraction']['read_only']
    stored = snapshot(paused,{},paused['messages'])['state']
    assert stored['cost_period_record']['seal']==initial['result']['seal']
    final = ask(wording,state=stored,use_llm=True,config=object())
    assert len(calls)==2 and final.get('clarification') is None
    assert final['fields']=={**initial['fields'],'fixed':2_400_000}
    assert final['extraction']['interpreter']=='compatible_llm'
    conversion = calls[-1]['unit_conversion']
    assert conversion['basis_revision']==initial['revision'] and conversion['reuse_quote'] in wording
    assert conversion['basis_quote']=='한 해에 8개월만 내요.'
    result = validate_result(final['result'])
    [record] = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert f'계산 기록 #{initial["revision"]}의 적용 기간 유지' in record[0].expression
    assert record[1].expression=='300,000 원/월 × 8개월/년 = 2,400,000 원/년'
    assert any(metric['value']==pytest.approx(12/6.6) for metric in result['metrics'])
    assert calls[-1]['quote'] in wording


def test_keep_months_without_a_validated_basis_only_asks_for_coverage(monkeypatch):
    from clicomap.assistant import provider

    monkeypatch.setattr(provider,'request_json',lambda *_a,**_kw: pytest.fail('개월 수 확정 전에 호출됨'))
    initial = ask(PAYBACK,COST)
    held = ask('대당 연간 추가 고정비를 30만원/월로 바꿔줘. 개월 수는 그대로 유지해줘.',
               state=initial,use_llm=True,config=object())
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['input_disambiguation']['refinement']=='cost_months'
    assert '월 300,000원' in held['clarification']['prompt']


def test_cost_period_follows_unchanged_field_and_expires_after_annual_override(monkeypatch):
    from clicomap.assistant import provider

    monkeypatch.setattr(provider,'request_json',lambda _p,payload,_s,**_kw: {
        'input_ids':[row['id'] for row in payload['source_inputs']]})
    first = ask('대당 연간 추가 고정비를 25만원/월로 바꿔줘. 한 해에 8개월만 내요.',
                state=ask(PAYBACK,COST),use_llm=True,config=object())
    other_field = ask('연간 작업 주수만 20% 낮춰줘.',state=first)
    assert other_field['fields']['weeks']==36
    wording = '적용 개월 수는 그대로 두고 월액만 30만원으로 바꿔줘.'
    changed = ask(wording,state=other_field)
    assert changed['fields']['fixed']==2_400_000 and changed['fields']['weeks']==36
    assert changed['extraction']['contextual_edit']['unit_conversion']['basis_revision']==first['revision']
    replaced = ask('대당 연간 추가 고정비를 240만원/년으로 바꿔줘.',state=changed)
    assert replaced['fields']['fixed']==2_400_000 and 'cost_period_record' not in replaced
    held = ask(wording,state=replaced)
    assert held['fields']==replaced['fields'] and held['result']==replaced['result']
    assert held['input_disambiguation']['refinement']=='cost_months'


def test_ai_rejection_preserves_the_monthly_edit_for_retry(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.dashboard.conversation_history import snapshot

    def accept(_prompt,payload,_schema,**_options):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    first = ask('대당 연간 추가 고정비를 25만원/월로 바꿔줘. 한 해에 8개월만 내요.',
                state=ask(PAYBACK,COST),use_llm=True,config=object())
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_options: {'input_ids':[]})
    held = ask('적용 개월 수는 그대로 두고 월액만 30만원으로 바꿔줘.',
               state=first,use_llm=True,config=object())
    assert held['fields']==first['fields'] and held['result']==first['result']
    assert held['input_disambiguation']['refinement']=='retry'
    stored = snapshot(held,{},held['messages'])['state']
    monkeypatch.setattr(provider,'request_json',accept)
    final = ask('확인한 조건으로 다시 계산해줘',state=stored,use_llm=True,config=object())
    assert final['fields']['fixed']==2_400_000
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['extraction']['contextual_edit']['unit_conversion']['basis_revision']==first['revision']


def engine_case():
    state = ask(COMPARE,SPRING,SPRING_HOURS)
    assert work(state)['hours'] is None
    assert set(state['pending_recheck']['keys'])=={'hours','other_hours'}
    return ask(OTHER_HOURS,'NOx',ENGINES,CAPSS_CHOICE,LOAD_CHOICE,state=state)


def test_engine_and_fuel_are_compared_after_same_annual_scope_is_confirmed():
    state = engine_case()
    assert work(state)['hours']==1000
    assert work(state)['engine_saved']==pytest.approx(8215.776)
    assert 'fuel_name' in state['pending_recheck']['keys']
    result = ask(FUEL,state=state)['result']
    assert result['adapter_request']['fields']['fuel_name']=='HVO'
    assert result['document']['work']['fuel_saved']==pytest.approx(1555.8)
    assert [r['value'] for r in result['metrics']][:2]==pytest.approx([8215.776,1555.8])
    assert '8,380.8 − 165.024' in build(result)[1][0].expression
    assert validate_result(json.loads(exports(result)['json']))==result
    source_rows = {s.key:(v,status) for s,v,status in checklist(state,REGIONS)}
    assert source_rows['old_coefficient']==(9.7,'CAPSS 출력·규제 단계·대상 물질 계수')
    assert source_rows['new_load']==(48,'CAPSS 대표 부하율 대용값')
    misaligned = ask('기존 연료 배출계수 40g/L.',state=ask(FUEL,state=state))
    assert '기존 배출 추정이 방법에 따라 다릅니다' in misaligned['result']['summary']
    assert '직접 감축량이 더 큽니다' not in misaligned['result']['summary']
    price_only = ask(PRICE_ONLY,state=ask(FUEL,state=state))
    assert work(price_only)['fuel_saved']==0 and work(price_only)['engine_saved']==work(state)['engine_saved']
    assert '유류비 보조안 연간 직접 NOx 감축 0 kg/년' in price_only['result']['summary']
    changed = ask('대체 연료는 바이오디젤 B20입니다.',state=ask(FUEL,state=state))
    assert 'fuel_new_factor' not in changed['fields'] and 'fuel_after' not in changed['fields']
    assert work(changed)['engine_saved']==work(state)['engine_saved']


def test_pm25_warranty_sulfur_and_measured_shaft_take_their_own_paths():
    state = ask(ENERGY,'비교 대상 굴착기 12대, 공통 대당 연간 가동시간 1,000시간, 대상 물질 PM2.5.',ENGINES,CAPSS_CHOICE,LOAD_CHOICE)
    assert work(state)['old']['reference']['base']==.2944 and work(state)['old']['coefficient'] is None
    assert state['pending_recheck']['keys']==['old_warranty']
    final=ask('기존 엔진 보증기간 초과 15년, 교체 엔진 보증기간 초과 0년.',state=state)
    assert work(final)['old']['coefficient']==.42688
    assert work(final)['new']['coefficient']==.0092 and work(final)['engine_saved']==pytest.approx(360.87552)
    assert '864,000 × 0.42688 ÷ 1,000' in build(final['result'])[1][2].expression
    changed=ask('기존 엔진 실측 평균 축출력 80kW.',state=final)
    assert work(changed)['old']['energy']==960000 and not work(changed)['old']['load_reference']
    sulfur=ask('대상 물질 SOx.',state=changed)
    assert sulfur['pending_recheck']['keys']==['old_sulfur']
    sulfur=ask('기존 연료 황함량 0.001%, 교체 엔진 연료 황함량 0.0005%.',state=sulfur)
    assert work(sulfur)['old']['coefficient']==.00508 and work(sulfur)['new']['coefficient']==.00254
    assert assess(dict(sulfur['fields'],old_rated=130))['old']['reference']['low']==130


def test_schedule_edit_and_fixed_cost_can_change_whether_investment_is_recovered():
    state=ask(PAYBACK,COST)
    assert work(state)['payback']['before']['days']==270
    assert work(state)['payback']['after']['days']==180
    assert [r['value'] for r in state['result']['metrics']][:3]==pytest.approx([12/10.5,2,2-12/10.5])
    moved=ask('주 5일로 바꿔줘.',state=state)
    assert work(moved)['payback']['before']==work(state)['payback']['before']
    assert work(moved)['payback']['after']['period']==pytest.approx(12/8.25)
    infeasible=ask('대당 연간 추가 고정비 1,200만원/년.',state=moved)
    assert work(infeasible)['payback']['after']['period'] is None
    assert '변경 일정에서는 연간 순절감이 0원 이하' in infeasible['result']['summary']
    covered=ask('대당 순초기비 0원.',state=infeasible)
    assert work(covered)['payback']['after']['period']==0 and '순초기비가 0원' in covered['result']['summary']


def test_inspection_and_subsidy_do_not_create_measured_emissions_or_private_savings():
    supported = ask(SUPPORT)
    assert set(supported['clarification']['choices'])=={v[0] for v in GRANT_CHOICES.values()}
    supported = ask(GRANT_CHOICES['ed22'][0],'비교 대상 굴착기 12대.',state=supported)
    assert work(supported)['grant']==172_764_000 and work(supported)['payback']['before']['period'] is None
    assert '12 × 14,397,000 = 172,764,000 원' in build(supported['result'])[1][0].expression
    state=ask(INSPECT,MEASUREMENTS,state=engine_case())
    assert work(state)['observed'] is None
    state=ask(MATCHED_CHOICE,state=state)
    assert [r['value'] for r in state['result']['metrics']]==pytest.approx([7840,375.776])
    assert '8,000 − 160 = 7,840 kg/년' in build(state['result'])[1][0].expression


def test_provider_source_check_holds_previous_calculation_on_rejection(monkeypatch):
    from clicomap.assistant import provider

    def accept(_,payload,_schema,**_kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    state=ask(PAYBACK,COST,use_llm=True,config=object())
    assert state['extraction']['interpreter']=='compatible_llm'
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kwargs:{'input_ids':['input_999']})
    stopped=ask('주 5일로 바꿔줘.',state=state,use_llm=True,config=object())
    assert stopped['result']==state['result'] and stopped['fields']==state['fields']
    assert stopped['extraction']['interpreter']=='llm_rejected'
