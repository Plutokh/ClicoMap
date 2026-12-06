"""Reproduce provider route suggestions seen during the frozen-question audit."""
from itertools import permutations

import pytest

from clicomap.assistant import building_hvac_question, industrial_capture_question, provider, shore_berth_question, sweeping_service_question
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import bind_calculation_source, calculation_source, result_revision
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, applied_ai_inputs, provider_retry
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources
from test_building_hvac import BRANCH, FINANCE, LOAD, START, ask as ask_hvac
from test_industrial_capture import DESIGN, INPUTS, ask as ask_capture
from test_shore_berth_conversation import DELAY, ask as ask_shore
from test_sweeping_service import ANNUAL, COSTS, ask as ask_sweeping


REGIONS = [
    dict(code='41190',name='경기도 부천시'), dict(code='44210',name='충청남도 서산시'),
    dict(code='44800',name='충청남도 홍성군'), dict(code='47190',name='경상북도 구미시'),
    dict(code='29200',name='광주광역시 광산구'), dict(code='46820',name='전라남도 해남군'),
    dict(code='26530',name='부산광역시 사상구'), dict(code='46170',name='전라남도 나주시'),
]


def ask(text, state=None, *, live=True):
    catalogue = resources()
    catalogue['regions'] = [*catalogue['regions'], *REGIONS]
    return respond(state or new_state(),text,catalogue,use_llm=live,config=object(),today='2026-11-12')


def stub(monkeypatch, route, *updates):
    proposals = [dict(key=key,value=value,quote=quote) for key,value,quote in updates]
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route=route,updates=proposals))


POLICY_EDITS = [
    (industrial_capture_question,'build',ask_capture,lambda: ask_capture(DESIGN,INPUTS),'기준 후드 포집률 82%.','base_capture',82),
    (sweeping_service_question,'build',ask_sweeping,lambda: ask_sweeping(COSTS,ask_sweeping(ANNUAL)),'연간 실제 운행주 46주.','weeks',46),
    (shore_berth_question,'build',ask_shore,lambda: ask_shore(DELAY),'해제시간 2시간으로 바꿔 주세요.','release',2),
    (building_hvac_question,'assess',ask_hvac,lambda: ask_hvac(START,BRANCH,LOAD,FINANCE),'지열 초기비 7억원.','ground_capex',700_000_000),
]
POLICY_EDITS_IDS = ['industrial-capture','road-sweeping','shore-power','building-heating']


@pytest.mark.parametrize('handler,calculator,evaluate,prepare,wording,field,value',POLICY_EDITS,ids=POLICY_EDITS_IDS)
def test_policy_calculator_receives_only_confirmed_edits(monkeypatch,handler,calculator,evaluate,prepare,wording,field,value):
    previous = prepare()
    calculate = getattr(handler,calculator)
    events = []

    def track_calculation(fields,*args,**kwargs):
        events.append(('calculate',fields[field]))
        return calculate(fields,*args,**kwargs)

    def check_source(_instructions,payload,_schema,**_kwargs):
        events.append(('verify',next(row['value'] for row in payload['source_inputs'] if row['key']==field)))
        return {'input_ids':[row['id'] for row in payload['source_inputs']] if allow else []}

    monkeypatch.setattr(handler,calculator,track_calculation)
    monkeypatch.setattr(provider,'request_json',check_source)
    options = dict(state=previous,use_llm=True,config=object())
    allow = False
    held = evaluate(wording,**options)
    assert held['extraction']['interpreter']=='llm_rejected'
    assert held['fields']==previous['fields'] and held['result']==previous['result']
    assert events and set(events)=={('verify',value)}
    assert provider_retry(held) is None
    assert calculation_source(held)==calculation_source(previous)

    events.clear()
    allow = True
    changed = evaluate(wording,**options)
    assert events==[('verify',value),('calculate',value)]
    assert changed['extraction']['interpreter']=='compatible_llm' and changed['fields'][field]==value
    source=calculation_source(changed)
    assert source['seal']==changed['result']['seal']
    assert any(row['key']==field and row['value']==value and row['quote'] in wording for row in source['confirmed_inputs'])


@pytest.mark.parametrize('handler,calculator,evaluate,prepare,wording,field,value',POLICY_EDITS,ids=POLICY_EDITS_IDS)
def test_specialized_policy_can_retry_the_original_edit_after_timeout(monkeypatch,handler,calculator,evaluate,prepare,wording,field,value):
    from clicomap.dashboard.conversation_history import snapshot

    previous = prepare()
    calculate = getattr(handler,calculator)
    calls = []

    def track_calculation(fields,*args,**kwargs):
        calls.append(('calculate',fields[field]))
        return calculate(fields,*args,**kwargs)

    def check_source(_instructions,payload,_schema,**_kwargs):
        calls.append(('verify',payload['question']))
        if not ready:
            raise provider.ProviderError('timeout')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(handler,calculator,track_calculation)
    monkeypatch.setattr(provider,'request_json',check_source)
    options = dict(use_llm=True,config=object())
    ready = False
    held = evaluate(wording,state=previous,**options)
    assert calls==[('verify',wording)]
    assert held['fields']==previous['fields'] and held['result']==previous['result']
    assert held['clarification']==previous['clarification'] and provider_retry(held)['question']==wording
    saved = snapshot(held,{},held['messages'])['state']
    ready = True
    changed = evaluate(PROVIDER_RETRY_ACTION,state=saved,**options)
    assert calls==[('verify',wording),('verify',wording),('calculate',value)]
    assert changed['fields'][field]==value and provider_retry(changed) is None
    assert changed['extraction']['retried_question']==wording
    assert changed['extraction']['interpreter']=='compatible_llm'


def test_rate_limited_opening_offers_retry_and_new_edit_discards_the_old_action(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from test_sweeping_service import REGIONS as SWEEP_REGIONS

    calls = []

    def check_source(_instructions,payload,_schema,**_kwargs):
        calls.append(payload['question'])
        if len(calls)==1:
            raise provider.ProviderError('http_rate_limit')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',check_source)
    options = dict(use_llm=True,config=object())
    waiting = ask_sweeping(ANNUAL,**options)
    assert calls==[ANNUAL] and provider_retry(waiting)['question']==ANNUAL
    assert waiting['fields']=={} and waiting['result'] is None
    assert '잠시 뒤' in waiting['messages'][-1]['content']
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.conversation_workspace import _chat_actions\n'
                              '_chat_actions(st.session_state["state"],st.session_state["regions"])',default_timeout=30)
    app.session_state['state'] = waiting
    app.session_state['regions'] = SWEEP_REGIONS
    app.run()
    assert not app.exception and any(button.label==PROVIDER_RETRY_ACTION for button in app.button)

    alternate = ANNUAL.replace('3일만','4일만')
    changed = ask_sweeping(alternate,waiting,**options)
    assert calls==[ANNUAL,alternate] and changed['fields']['after_days']==4 and provider_retry(changed) is None
    ignored = ask_sweeping(PROVIDER_RETRY_ACTION+'？',changed,**options)
    assert calls==[ANNUAL,alternate] and ignored['fields']==changed['fields'] and ignored['result']==changed['result']
    assert '다시 확인할 입력이 없어요' in ignored['messages'][-1]['content']


def test_a_newer_failed_edit_replaces_the_previous_retry_request(monkeypatch):
    previous = ask_sweeping(COSTS,ask_sweeping(ANNUAL))
    wording = ['연간 실제 운행주 46주.','연간 실제 운행주 44주.']
    calls = []

    def check_source(_instructions,payload,_schema,**_kwargs):
        calls.append(payload['question'])
        if len(calls)<=2:
            raise provider.ProviderError('http_rate_limit')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',check_source)
    options = dict(use_llm=True,config=object())
    held = previous
    for question in wording:
        held = ask_sweeping(question,held,**options)
        assert provider_retry(held)['question']==question
        assert held['fields']==previous['fields'] and held['result']==previous['result']
    changed = ask_sweeping(PROVIDER_RETRY_ACTION,held,**options)
    assert calls==[*wording,wording[-1]] and changed['fields']['weeks']==44
    assert not provider_retry(changed)


@pytest.mark.parametrize('opening',[True,False],ids=['initial_question','change_after_calculation'])
def test_transient_failure_survives_read_only_turns_and_history_restore(monkeypatch,opening):
    from clicomap.dashboard.conversation_history import snapshot

    word = ANNUAL if opening else '연간 실제 운행주 46주.'
    baseline = new_state() if opening else ask_sweeping(COSTS,ask_sweeping(ANNUAL))
    calls = []

    def confirm(_instructions,payload,_schema,**_kwargs):
        calls.append(payload['question'])
        if len(calls)==1:
            raise provider.ProviderError('http_unavailable')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    held = ask_sweeping(word,baseline,**options)
    assert provider_retry(held)['failure_code']=='http_unavailable'
    for message in ('고마워요.','내일 부산에 비가 오나요?')*10:
        held = ask_sweeping(message,held,**options)
        assert provider_retry(held)['question']==word
        assert held['fields']==baseline['fields'] and held['result']==baseline['result']
        assert applied_ai_inputs(held)==0
    assert len(held['messages'])==40 and not any(turn['content']==word for turn in held['messages'])
    assert calls==[word]
    loaded = snapshot(held,{},held['messages'])['state']
    final = ask_sweeping(PROVIDER_RETRY_ACTION,loaded,**options)
    assert calls==[word,word] and provider_retry(final) is None
    assert final['extraction']['interpreter']=='compatible_llm' and final['extraction']['retried_question']==word
    assert final['result']['adapter_request']['fields']['after_days' if opening else 'weeks']==(3 if opening else 46)


def test_a_carried_retry_cannot_override_a_later_intent(monkeypatch):
    initial = ask_sweeping(COSTS,ask_sweeping(ANNUAL))
    options = dict(use_llm=True,config=object())
    calls = []

    def confirm(_instructions,payload,_schema,**_kwargs):
        calls.append(payload['question'])
        if len(calls)==1:
            raise provider.ProviderError('connection')
        if len(calls)==2 and calls[0]==calls[1]:
            raise provider.ProviderError('timeout')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    obsolete = '연간 실제 운행주 46주.'
    newer = '연간 실제 운행주 44주.'
    failed = ask_sweeping(obsolete,initial,**options)
    waiting = ask_sweeping('감사합니다.',failed,**options)
    changed = ask_sweeping(newer,waiting,**options)
    attempted = ask_sweeping(PROVIDER_RETRY_ACTION,changed,**options)
    assert calls==[obsolete,obsolete,newer]
    assert provider_retry(attempted) is None and attempted['fields']==changed['fields']
    assert attempted['result']['adapter_request']['fields']['weeks']==44


def test_candidate_proof_must_match_model_value_and_user_wording():
    from copy import deepcopy

    baseline=ask_sweeping(COSTS,ask_sweeping(ANNUAL))
    previous=new_state()
    values={'weeks':46,'day_cost':400_000,'before_days':5}
    candidates=[dict(key='weeks',label='운행주',value=46,quote='46주'),
                dict(key='day_cost',label='변동비',value=400_000,quote='40만원'),
                dict(key='before_days',label='기준 주간 가동일',value=5,quote='평일 5일')]
    current={**baseline,'extraction':dict(message='46주와 평일 5일',interpreter='compatible_llm',
                                         applied_fields=values,ai_updates=values),
             'messages':[dict(role='user',content='46주와 평일 5일'),dict(role='assistant',content='40만원입니다.') ]}
    recorded=bind_calculation_source(previous,current,candidates)
    source=calculation_source(recorded)
    assert source['confirmed_inputs']==[candidates[2]]
    modified=deepcopy(recorded)
    modified['calculation_input']['confirmed_inputs'][0]['quote']='임의로 수정한 원문'
    assert calculation_source(modified) is None


def test_saved_specialist_record_shows_its_own_confirmed_value_and_quote(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    def confirm(_instructions,payload,_schema,**_kwargs):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options=dict(use_llm=True,config=object())
    base=ask_sweeping(COSTS,ask_sweeping(ANNUAL),**options)
    first=ask_sweeping('연간 실제 운행주 46주.',base,**options)
    held=ask_sweeping('고마워요.',first,**options)
    second=ask_sweeping('연간 실제 운행주 44주.',held,**options)
    store=HistoryStore()
    owner, thread=new_id(),new_id()
    store.save(owner,thread,second,{},second['messages'])
    old=next(item for item in store.analyses(owner) if item['revision']==result_revision(first))
    restored=store.load(owner,old['id'],analysis=True)['state']
    assert calculation_source(restored)==calculation_source(first)
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                            'render(st.session_state["state"],archived=True,result_panel=True)')
    app.session_state['state']=restored
    app.run()
    assert not app.exception
    condition=next(part.proto.body for part in app.get('html') if '사용자 원문' in part.proto.body)
    assert '46주' in condition and '44주' not in condition
    assert f'계산 기록 #{result_revision(base)}' in condition and '40만원' in condition
    assert any('36,800,000' in part.proto.body for part in app.get('html'))


def test_local_edit_keeps_only_the_previously_confirmed_inputs_it_still_uses(monkeypatch):
    def confirm(_instructions,payload,_schema,**_kwargs):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options=dict(use_llm=True,config=object())
    prefix=(ANNUAL+' 참고 설명.'*600)[:3990]
    original=ask_sweeping(COSTS,ask_sweeping(prefix),**options)
    changed=ask_sweeping('연간 실제 운행주 46주.',original,**options)
    rows={row['key']:row for row in calculation_source(changed)['confirmed_inputs']}
    assert rows['day_cost']['value']==400_000 and rows['day_cost']['source_revision']==result_revision(original)
    assert rows['weeks']['value']==46 and 'source_revision' not in rows['weeks']
    local=ask_sweeping('차량군 하루 변동비 50만원.',changed)
    assert len(local['question'])==4000
    assert calculation_source(local)['confirmed_inputs']==[dict(rows['weeks'],source_revision=result_revision(changed))]
    assert local['result']['document']['work']['saved']==46_000_000


@pytest.mark.parametrize('new_question',[f'새 질문. {ANNUAL} {COSTS}',ANNUAL.replace('전주시','군산시')+' '+COSTS])
def test_same_numbers_do_not_keep_a_previous_scopes_proof(monkeypatch,new_question):
    monkeypatch.setattr(provider,'request_json',lambda _i,payload,_s,**_opts:{'input_ids':[row['id'] for row in payload['source_inputs']]})
    before=ask_sweeping(COSTS,ask_sweeping(ANNUAL),use_llm=True,config=object())
    assert len(calculation_source(before)['confirmed_inputs'])==2
    after=ask_sweeping(new_question,before)
    assert after['result']['adapter_request']['fields']['day_cost']==400_000
    assert calculation_source(after) is None


def test_a_changed_reporting_period_invalidates_only_the_associated_amount_source(monkeypatch):
    import test_industrial_load as industry

    monkeypatch.setattr(provider,'request_json',lambda _i,payload,_s,**_opts:{'input_ids':[row['id'] for row in payload['source_inputs']]})
    start=industry.ask('기준 무처리 배출량 연간 1톤, 변경 무처리 배출량 연간 1,100kg입니다.',industry.compare(),
                       use_llm=True,config=object())
    same_place=industry.ask('변경 무처리 배출량 집계 기간 월간으로 바꿔주세요.',start)
    assert same_place['fields']['mass_after']==1100 and same_place['fields']['mass_after_period']=='monthly'
    rows={row['key']:row for row in calculation_source(same_place)['confirmed_inputs']}
    assert set(rows)=={'mass_before','mass_before_period'}


@pytest.mark.parametrize('index,second',[
    (0,('개선 후드 포집률 91%.','alt_capture',91)),
    (1,('차량군 하루 변동비 50만원.','day_cost',500_000)),
    (2,('대체 전기부하 460kW로 변경해 주세요.','displaced_kw',460)),
    (3,('공기열 초기비 2억원.','air_capex',200_000_000)),
],ids=POLICY_EDITS_IDS)
def test_independent_edits_commute_and_only_confirmed_values_reach_the_model(monkeypatch,index,second):
    _,_,evaluate,prepare,wording,field,value = POLICY_EDITS[index]
    baseline = prepare()
    edits = ((wording,field,value),second)
    expected = dict(baseline['fields'])
    options = dict(use_llm=True,config=object())

    def confirm(_prompt,payload,_schema,**kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in reversed(payload['source_inputs'])]}

    monkeypatch.setattr(provider,'request_json',confirm)
    for sequence in permutations(edits):
        state = baseline
        current = expected.copy()
        for request,key,next_value in sequence:
            state = evaluate(request,state=state,**options)
            current[key] = next_value
            assert state['fields']==current
            assert state['extraction']['interpreter']=='compatible_llm'
            assert state['result']['adapter_request']['fields'][key]==next_value
        assert {key:state['fields'][key] for _,key,_ in edits}=={key:val for _,key,val in edits}
        rows={row['key']:row for row in calculation_source(state)['confirmed_inputs']}
        assert {key:rows[key]['value'] for _,key,_ in edits}=={key:val for _,key,val in edits}
        assert rows[sequence[0][1]]['source_revision']<result_revision(state)


@pytest.mark.parametrize(('route','text','topic'),[
    ('portfolio','부천시에서 대기배출 5종 사업장 30곳 중 오래된 10곳부터 방지시설 보조금을 주고 싶어요.','사업장·산업공정'),
    ('portfolio','광주 광산구에서 어린이집 주변 공사장과 산업단지 중 주민이 실제로 느낄 효과가 큰 곳에 돈을 쓰고 싶어요.','공사장·도로 먼지'),
    ('comparison','구미시 도금 공장에서 기존 집진시설 수리와 통째로 교체 중 5년 운영비까지 보면 뭐가 유리해요?','사업장·산업공정'),
])
def test_a_guessed_calculation_route_cannot_replace_the_named_policy(monkeypatch, route, text, topic):
    stub(monkeypatch,route)
    state = ask(text)
    assert state['route'] not in ('portfolio','comparison')
    assert state['result'] is None
    assert topic in state['messages'][-1]['content']
    assert any(p['key']=='route' and p['value']==route and p['status']=='ignored' for p in state['extraction']['proposals'])


def test_sector_and_region_survive_a_model_suggestion_on_followup(monkeypatch):
    state = ask('홍성군 돼지 농가 30곳에 분뇨 덮개를 씌우면 암모니아가 몇 톤 줄어요?',live=False)
    stub(monkeypatch,'portfolio')
    followup = ask('돼지 마릿수가 아니라 농가별 저장조 용량으로 계산할 수 있어요?',state)
    assert followup['route'] == 'manure_storage'
    assert followup['fields']['region'] == '44800' and followup['fields']['farms']==30
    assert followup['fields']['mode'] == 'cover'
    assert '저장조 용량' in followup['messages'][-1]['content']
    assert '보일러' not in followup['messages'][-1]['content']
    assert followup['result']['document']['scope_pending']
    assert [(row['label'],row['value']) for row in followup['result']['metrics']]==[('대상 농가 수',30)]


def test_bounding_a_route_does_not_discard_grounded_conditions(monkeypatch):
    stub(monkeypatch,'portfolio',('region','서산시','충남 서산시'))
    state = ask('충남 서산시에서 도장 공장 8곳에 산화장치를 달면 어떤 물질이 줄고 가스 사용은 얼마나 늘까요?')
    assert state['fields']['region'] == '44210'
    assert state['extraction']['ai_updates'] == {}
    assert state['extraction']['local_updates']['region'] == '44210'
    assert state['route'] == 'coating_oxidizer' and state['interpreter'] == 'llm_rejected'

    def select_inputs(_prompt, payload, _schema, **_kwargs):
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',select_inputs)
    state = ask('충남 서산시에서 도장 공장 8곳에 산화장치를 달면 어떤 물질이 줄고 가스 사용은 얼마나 늘까요?')
    assert state['fields']['region'] == '44210'
    assert state['extraction']['ai_updates']['region_name'] == '충청남도 서산시'
    assert 'NOx·CO' in state['messages'][-1]['content']
    assert '가스 계량값' in state['clarification']['prompt']


def test_real_minimum_cost_flow_can_use_the_supported_portfolio(monkeypatch):
    stub(monkeypatch,'portfolio',('portfolio_goal','NOx','NOx'))
    state = ask('서울 강남구에서 3년 동안 NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘')
    assert state['route'] == 'portfolio'
    assert state['fields']['nox_minimum_tonnes'] == .1
    assert state['clarification']['choices']
    done = ask(CONFIRM,state,live=False)
    assert done['result']['kind'] == 'requirements'
    assert done['result']['document']['request']['minimum_tonnes'] == {'NOx':.1}
    assert done['result']['document']['request']['budget_krw'] is None


def test_school_area_minimum_share_blocks_unconstrained_ranking(monkeypatch):
    stub(monkeypatch,'portfolio')
    state = ask('광주 광산구입니다. 공장 배출 사업비 중 일부를 취약지역에 따로 배정할 수 있습니다. 전체 감축을 유지하면서 학교 주변에 예산 최소 30%를 보장하는 안을 볼 수 있나요?')
    assert state['result'] is None
    assert state['fields']['unmodeled_conditions'] == 'equity_budget_share'
    assert '지역별 배정액과 총예산의 범위' in state['clarification']['prompt']
    assert not any(key.endswith('_pct') for key in state['fields'])
    revised = ask('주민 수가 적어도 노출 농도가 높은 동네는 포함해주세요.',state)
    assert revised['result'] is None
    assert revised['fields']['unmodeled_conditions'] == 'equity_budget_share'
    assert revised['fields']['region'] == '29200'


def test_unclear_mass_in_guidance_does_not_become_minimum_reduction(monkeypatch):
    text='지원 목표의 PM2.5 10kg이라는 항목을 검토 중이에요.'
    stub(monkeypatch,'portfolio',('pm25_minimum_tonnes',.01,'목표의 PM2.5 10kg'))
    state = ask(text)
    assert state['result'] is None
    assert 'pm25_minimum_tonnes' not in state['fields']
    assert any(p['key']=='pm25_minimum_tonnes' and p['status']=='ignored' for p in state['extraction']['proposals'])


def test_guard_still_allows_supported_suggestion_with_explicit_evidence():
    from clicomap.assistant.portfolio_parse import supports_suggested_route

    assert supports_suggested_route('질소산화물 최소100kg',{'objective':'min_cost','nox_minimum_tonnes':.1})
    assert not supports_suggested_route('질소산화물은 얼마?',{'portfolio_goal':'NOx','view_purpose':'effects'})
    assert not supports_suggested_route('공장 설비 비용',{'execution_scope':'outside_supported_menu','execution_focus':'vehicle'})


@pytest.mark.parametrize(('question','continuation','topic','expected'),[
    ('전남 해남군입니다. 볏짚 파쇄 장비 3대 대여와 마을별 수거인력 지원 중 수확기 감축효과를 비교해주세요.',
     '수거하는 볏짚은 같은 마을에서 나옵니다.','농축산·야외 소각','볏짚'),
    ('경기 하남시입니다. 일부 공사장에만 방진막을 설치했습니다. 공사를 쉬었던 날을 제외하고 비슷한 현장과 먼지 변화를 비교해주세요.',
     '인근 고정 측정소 자료는 둘 다 있습니다.','공사장·도로 먼지','방진막'),
])
def test_ungrounded_comparison_suggestion_keeps_the_named_policy(question,continuation,topic,expected,monkeypatch):
    stub(monkeypatch,'comparison')
    first=ask(question)
    second=ask(continuation,first)
    assert topic in first['scope_guidance']['topics'] and topic in second['scope_guidance']['topics']
    assert expected in first['messages'][-2]['content']
    assert '며칠 동안의 실행과 여러 해의 투자' not in first['clarification']['prompt']
    assert not second['result']
    assert any(row['key']=='route' and row['status']=='ignored' for row in first['extraction']['proposals'])


def test_multiple_motorcycle_pollutants_keep_scope_and_clarify_the_replacement(monkeypatch):
    from clicomap.assistant import provider

    def accept(_,payload,_schema,**_options):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    question='부산 사상구에서 배달 오토바이 300대 전환 지원을 하면 PM2.5만 말고 질소산화물도 얼마나 줄어요?'
    stub(monkeypatch,'portfolio',('portfolio_goal','PM2.5','PM2.5만 말고 질소산화물도'))
    monkeypatch.setattr(provider,'request_json',accept)
    state=ask(question)
    assert state['route']=='delivery_moto'
    assert state['fields']['place']=='부산광역시 사상구'
    assert state['extraction']['interpreter']=='compatible_llm'
    assert 'portfolio_goal' not in state['fields']
    assert state['fields']['pollutants']==['PM2.5','NOx'] and state['fields']['count']==300
    assert '전기 이륜차인가요?' in state['clarification']['prompt']
    assert state['result']['document']['scope_pending']


def test_compost_storage_mentions_do_not_open_dust_controls(monkeypatch):
    stub(monkeypatch,'comparison')
    state=ask('나주시에서 퇴비 야적장에 지붕을 설치하면 축사 전체 암모니아 배출은 얼마 줄까요?')
    assert state['scope_guidance']['topics']==['농축산·야외 소각']
    assert '저장단계 NH₃' in state['messages'][-1]['content']
