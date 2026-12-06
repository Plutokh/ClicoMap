from copy import deepcopy
import csv
from datetime import date,timedelta
import io
import json

import pytest

from clicomap.assistant.conversation import exports,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.planning.documents import fingerprint
from portfolio_support import resources


BASE=('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과 때만 차량 운행제한을 시행하면 '
      '대응 일정과 비용을 비교해줘. 하루 지연, 예측 상한 기준, 예산 5억원, 일당 2천만원.')


def ask(state,text,**kwargs):return respond(state,text,resources(),today='2026-11-08',**kwargs)


NAMED_REPLAY = ('시작은 2026-02-01, 종료는 2026-03-31. 차량 운행제한은 평일에만 시행. '
                'PM2.5 45µg/m³ 초과 기준.')
BAD_REPLAY_END = ('시작은 2026년 2월 1일, 끝은 2026년 2월 31일. 차량 운행제한은 평일에만. '
                  'PM2.5 45µg/m³ 초과 기준.')
CANCEL_REPLAY_PERIOD = '기간 변경은 취소하고 농도 기준만 PM2.5 50µg/m³ 초과로 바꿔줘.'
REPLAY_END_AND_COSTS = '3월 31일이고, 농도 기준은 PM2.5 50µg/m³ 초과, 일당은 1천만원, 예산은 3억원으로 바꿔줘.'
CORRECTED_REPLAY_END = '평가 종료일은 2026년 3월 30일이 아니라 2026년 3월 31일로요. 일당 1천만원.'


@pytest.mark.parametrize('wording',[NAMED_REPLAY,
    '시작은 2월, 끝은 3월로 바꾸고 평일에만 시행해줘. PM2.5 45µg/m³ 초과 기준.',
    '평가 종료는 2026년 3월 31일, 시작은 2026년 2월 1일. 차량 운행제한은 평일에만. PM2.5 45µg/m³ 초과 기준.'])
def test_labelled_window_weekdays_and_threshold_share_one_verified_recalculation(monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.dashboard.model_implementation import _current_record_view
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.process_brief import proof_markup

    initial = ask(None,BASE+' Timestral만.')
    calls = []

    def confirm(_prompt,payload,_schema,**_kwargs):
        calls.append(payload)
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    state = ask(initial,wording,use_llm=True,config=object())
    assert not state['clarification'] and len(calls)==1
    assert applied_ai_inputs(state)==4
    result = state['result']
    validate_result(result)
    doc = result['document']
    assert (doc['start'],doc['end'])==('2026-02-01','2026-03-31')
    assert (doc['decision']['threshold'],doc['decision']['operator'])==(45,'gt')
    assert doc['policy_replay']['request']['availability']['traffic']['weekdays']==list(range(5))
    assert state['history'][-1]['result']==initial['result']
    assert doc['policy_replay']['request']['budget_krw']==500_000_000
    markup = proof_markup(_current_record_view(result,build(result),state)[0])
    assert 'data-aligned' in markup and 'PM2.5 45 µg/m³ 초과' in markup
    assert '2026-02-01~2026-03-31' in markup and '월·화·수·목·금' in markup


@pytest.mark.parametrize('answer',['3월 31일이에요.','그럼 2026년 2월부터 3월까지로 볼게요.',
                                    '보관 예보의 차량 운행제한은 그대로 두고 3월 31일을 종료일로 볼게요.'])
@pytest.mark.parametrize('intervening_turns',[0,20])
def test_invalid_named_end_keeps_prior_result_and_reuses_grounded_sibling_inputs(monkeypatch,answer,intervening_turns):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.reporting import regional_forecast

    initial = ask(None,BASE+' Timestral만.')
    calls = []
    def confirm(_prompt,payload,_schema,**_kwargs):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    original_build = regional_forecast.build
    handed_off = []

    def record_build(region,start,end,question,**inputs):
        if 'focus' not in inputs:  # Saved-result verification replays with a stored focus.
            handed_off.append((region,start,end,inputs['decision']['threshold'],inputs['policy_replay'].get('availability')))
        return original_build(region,start,end,question,**inputs)

    monkeypatch.setattr(regional_forecast,'build',record_build)
    options = dict(use_llm=True,config=object())
    held = ask(initial,BAD_REPLAY_END,**options)
    assert held['result']==initial['result'] and not calls and not handed_off
    assert '평가 종료일' in held['clarification']['prompt']
    for _ in range(intervening_turns):
        held = ask(held,'고마워요.')
    if intervening_turns:
        assert not any(turn['content']==BAD_REPLAY_END for turn in held['messages'])
    held = snapshot(held,{},held['messages'])['state']
    detour = ask(held,'휴가 일정은 3월 31일이에요.',**options)
    assert detour['result']==initial['result'] and not calls and not handed_off
    fixed = ask(detour,answer,**options)
    assert len(calls)==1 and not fixed['clarification'] and applied_ai_inputs(fixed)==4
    assert '2월 31일' not in calls[0]['question']
    assert fixed['result']['document']['start']=='2026-02-01'
    assert fixed['result']['document']['end']=='2026-03-31'
    assert fixed['result']['document']['decision']['threshold']==45
    assert 'replay_window_draft' not in fixed['forecast_context']
    assert handed_off==[('31140','2026-02-01','2026-03-31',45,{'traffic':{'weekdays':list(range(5))}})]


def test_named_replay_provider_rejection_never_applies_the_combined_requests(monkeypatch):
    from clicomap.assistant import provider

    state = ask(None,BASE+' Timestral만.')
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    rejected = ask(state,NAMED_REPLAY,use_llm=True,config=object())
    assert rejected['result']==state['result']
    assert rejected['forecast_context']['replay_fields']==state['forecast_context']['replay_fields']
    assert rejected['extraction']['interpreter']=='llm_rejected' and not rejected['extraction']['applied_fields']


def test_replay_date_correction_leaves_the_other_bound_and_carries_daily_cost(monkeypatch):
    from clicomap.assistant import provider

    old = ask(None,BASE+' Timestral만.')
    calls = []

    def verify(_i,packet,_s,**_kw):
        calls.append({row['key']:row for row in packet['source_inputs']})
        return {'input_ids':[row['id'] for row in calls[-1].values()]}

    monkeypatch.setattr(provider,'request_json',verify)
    options = dict(use_llm=True,config=object())
    held = ask(old,'평가 시작일은 2026년 2월 1일 말고 2026년 3월 31일 종료예요.',**options)
    assert held['result']==old['result'] and not calls
    assert '시작일인지 종료일인지' in held['clarification']['prompt']
    changed = ask(held,CORRECTED_REPLAY_END,**options)
    assert not changed['clarification'] and len(calls)==1
    assert set(calls[0])=={'replay_end','daily_cost_krw'}
    assert calls[0]['replay_end']['value']=='2026-03-31' and calls[0]['replay_end']['quote'] in CORRECTED_REPLAY_END
    doc = changed['result']['document']
    assert (doc['start'],doc['end'])==('2026-01-01','2026-03-31')
    assert doc['policy_replay']['request']['daily_cost_krw']==10_000_000


@pytest.mark.parametrize('wording',[REPLAY_END_AND_COSTS,
    '3월 31일 평가 종료예요. 농도 기준은 PM2.5 50µg/m³ 초과, 일당은 1천만원, 총예산은 3억원.',
    '3월 31일이에요. PM2.5 50µg/m³ 초과 기준에 일당 1천만원으로 바꾸고 총예산 3억원으로 해줘.'])
def test_pending_end_and_named_updates_are_all_verified_before_handoff(monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.reporting import regional_forecast

    original = ask(None,BASE+' Timestral만.')
    held = ask(original,BAD_REPLAY_END)
    previous_build = regional_forecast.build
    handed_off = []

    def build(region,start,end,question,**inputs):
        handed_off.append((region,start,end,inputs['decision']['threshold'],inputs['policy_replay']))
        return previous_build(region,start,end,question,**inputs)

    monkeypatch.setattr(regional_forecast,'build',build)
    def omit_cost(_i,payload,_s,**_kw):
        return {'input_ids':[row['id'] for row in payload['source_inputs'] if row['key']!='daily_cost_krw']}

    monkeypatch.setattr(provider,'request_json',omit_cost)
    options = dict(use_llm=True,config=object())
    rejected = ask(held,wording,**options)
    assert rejected['result']==original['result'] and not handed_off
    assert rejected['extraction']['interpreter']=='llm_rejected'
    seen = {}

    def confirm(_i,payload,_s,**_kw):
        seen.update({row['key']:row for row in payload['source_inputs']})
        assert all(row['quote'] in payload['question'] for row in seen.values())
        return {'input_ids':[row['id'] for row in seen.values()]}

    monkeypatch.setattr(provider,'request_json',confirm)
    result = ask(held,wording,**options)
    assert not result['clarification'] and len(handed_off)==1
    region,start,end,threshold,request = handed_off[0]
    assert (region,start,end,threshold)==('31140','2026-02-01','2026-03-31',50)
    assert request['availability']['traffic']['weekdays']==list(range(5))
    assert request['actions'][0]['daily_cost_krw']==10_000_000 and request['budget_krw']==300_000_000
    assert set(seen)=={'replay_start','replay_end','weekdays_traffic','threshold','daily_cost_krw','budget_krw'}
    assert seen['daily_cost_krw']['value']==10_000_000 and seen['budget_krw']['value']==300_000_000


def test_cancel_pending_replay_period_recovers_confirmed_inputs_before_handoff(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.reporting import regional_forecast

    original = ask(None,BASE+' Timestral만.')
    held = ask(original,BAD_REPLAY_END)
    call = []
    previous_builder = regional_forecast.build

    def build(region,start,end,question,**inputs):
        call.append((region,start,end,inputs['decision']['threshold'],inputs['policy_replay']))
        return previous_builder(region,start,end,question,**inputs)

    monkeypatch.setattr(regional_forecast,'build',build)
    cancelled = ask(held,'기간 변경은 취소할게요.')
    assert cancelled['result']==original['result'] and not call and not cancelled['clarification']
    assert 'replay_window_draft' not in cancelled['forecast_context']

    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    settings = dict(use_llm=True,config=object())
    rejected = ask(held,CANCEL_REPLAY_PERIOD,**settings)
    assert rejected['result']==original['result'] and not call
    assert rejected['extraction']['interpreter']=='llm_rejected'

    def accept(_i,payload,_s,**_kwargs):
        assert [row['key'] for row in payload['source_inputs']]==['threshold']
        assert payload['source_inputs'][0]['quote'] in CANCEL_REPLAY_PERIOD
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    state = ask(held,CANCEL_REPLAY_PERIOD,**settings)
    expected = original['result']['document']['policy_replay']['request']
    assert call==[('31140','2026-01-01','2026-04-30',50,expected)]
    assert state['extraction']['applied_fields']=={'threshold':{'threshold':50,'operator':'gt'}}
    assert not state['clarification'] and not state['forecast_context'].get('replay_window_draft')


@pytest.mark.parametrize(('question','route','expected'),[
    ('울산 남구에서 2천만원으로 가정용 저NOx 보일러를 몇 대 지원할 수 있어?',
     'specialist',{'specialist_kind':'boiler','region':'31140','budget_million':20.0}),
    ('울산 남구 도로 흙먼지 저감으로 도로 청소에 1억원을 쓰면 목표 감축에 얼마나 가까워져?',
     'specialist',{'specialist_kind':'road_dust','region':'31140','budget_million':100.0}),
    ('서울 강남구에서 5등급 차량 운행제한을 2026년 3월 1일부터 5일간 하면 NOx 배출이 얼마나 줄어?',
     'comparison',{'policy':'vehicle_restriction','region':'11680','start':'2026-03-01','days':5}),
])
def test_new_policy_scope_does_not_inherit_unconfirmed_replay_inputs(question,route,expected):
    # Explicitly changing the subject must also discard a previously suspended policy's inputs.
    earlier = ask(None,'서울 강남구 사업장 가동조정에 예산 3억원, 정책 기간은 2일로 볼게요.')
    initial = ask(earlier,BASE+' Timestral만.')
    held = ask(initial,BAD_REPLAY_END)
    assert held['forecast_context']['replay_window_draft'] and initial.get('forecast_policy')
    changed = ask(held,question)
    fresh = ask(None,question)
    assert changed['route']==fresh['route']==route
    assert {key:changed['fields'].get(key) for key in expected}==expected
    assert changed['fields']==fresh['fields'] and 'forecast_context' not in changed
    assert changed['history'][-1]['result']==initial['result']


@pytest.mark.parametrize(('question','independent'),[
    ('VOC 감축량도 계산해줘.',False),
    ('같은 분석에서 차량 운행제한의 NOx 감축을 5일간 계산할 수 있어?',False),
    ('예측 상한을 보고 시행하는 도로 살수 비용도 비교해줘.',False),
    ('울산 남구 가정용 보일러를 교체하면 NOx 배출량이 얼마나 줄지 예측해줘.',True),
    ('여수 사업장 가동조정을 5일간 하면 NOx 배출이 얼마나 줄어?',True),
])
def test_replay_pivot_requires_a_named_policy_and_a_distinct_requested_outcome(question,independent):
    from clicomap.assistant.forecast_policy_replay import independent_policy_request

    assert independent_policy_request(question) is independent


def test_replay_calendar_edit_shows_the_exact_applied_case_in_the_model_panel(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=80).run()
    app.chat_input(key='cw_message').set_value(BASE+' Timestral만.').run()
    app.chat_input(key='cw_message').set_value(NAMED_REPLAY).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert 'data-aligned' in record and '2026-02-01~2026-03-31' in record
    assert '5일 × 20,000,000원 = 100,000,000원' in record and '2일 · 전체 시행 5일' in record


@pytest.mark.parametrize('question,followup', [
    ('울산 남구에서 차량 제한을 하루 기준과 연속 이틀 기준으로 각각 검토합니다. 2025년 12월 두 규칙의 실행일과 비용을 비교할 수 있나요?',
     '조치 하루 비용은 1천만원입니다.'),
    ('울산 남구입니다. 예보를 보고 조치비 일부를 미리 지불합니다. 2025년 12월에 이틀 전에 예약하고 하루 전에 취소할 수 있을 때 실제 지출이 얼마인가요?',
     '예약금은 500만원이고 시행비에 포함됩니다.'),
    ('서울 강남구입니다. 2026년 초 고농도 기간에 2일 연속 같은 조치를 할 수 없습니다. 한 날이라도 쉬어야 하면 고농도일 대응을 어떻게 비교하나요?',
     '하루 조치 비용은 750만원으로 봅니다.'),
])
def test_operating_constraints_keep_the_archived_forecast_context(question, followup):
    initial = ask(None, question)
    assert initial['route'] == 'forecast' and initial['forecast_context']['topic'] == 'policy_replay'
    state = ask(initial, followup)
    assert state['route'] == 'forecast' and state['forecast_context']['topic'] == 'policy_replay'
    assert not state['result']
    assert not state['forecast_context']['replay_fields'].get('budget_krw')


def test_daily_cost_followup_keeps_the_archived_warning_scope():
    state = ask(None, '울산 남구입니다. 겨울 고농도 예보에 공장 가동을 줄이는 규칙을 검토합니다. '
                      '2025년 1~2월에 PM2.5가 50µg/m³를 넘는다고 예상한 날만 조치하면 놓치는 날은 몇 번이었나요?')
    assert state['result']['document']['display_intent'] == 'decision'
    assert state['result']['document']['decision']['rule'] == 'point'
    edit = ask(state, '공장 가동조정은 하루 2천만원으로 보겠습니다.')
    draft = edit['forecast_context']['replay_fields']
    assert draft['region'] == '31140' and draft['window'] == ['2025-01-01', '2025-02-28']
    assert draft['threshold'] == {'threshold': 50, 'operator': 'gt'}
    assert draft['rules'] == ['point']
    assert draft['action_costs'] == {'industry': 20_000_000}
    assert '예산 상한' in edit['clarification']['prompt']
    state = ask(edit, '예산 2억원으로 볼게요.')
    assert state['result']['document']['policy_replay']['request']['daily_cost_krw'] == 20_000_000


def test_per_alert_budget_keeps_the_archived_window_and_does_not_become_the_campaign_budget():
    from clicomap.dashboard.policy_workbench import context_facts
    from clicomap.reporting.calculation_record import _replay

    opening = '서울 강남구입니다. 보관된 하루 앞 예측으로 단기 대응 규칙을 사후 검토합니다. 2026년 1월과 2월에 35µg/m³ 초과 예보에 대응한 날을 날짜별로 보여주세요.'
    state = ask(None, opening)
    assert state['route'] == 'forecast'
    state = ask(state, '예산은 발령일마다 800만원입니다.')
    draft = state['forecast_context']['replay_fields']
    assert 'region' not in draft and draft['window'] == ['2026-01-01', '2026-02-28']
    assert draft['threshold'] == {'threshold': 35, 'operator': 'gt'}
    assert draft['per_alert_budget_krw'] == 8_000_000
    assert 'budget_krw' not in draft and not draft['action_costs']
    assert '8,000,000원' in state['messages'][-1]['content']
    assert '강남구' in state['messages'][-1]['content']
    state = ask(state, '울산 남구로 바꿔주세요. 점예측 기준, 전날 관측까지 사용할게. 전체 예산 1억원, 차량 운행제한 일당 2천만원.')
    replay = state['result']['document']['policy_replay']
    assert replay['request']['per_alert_budget_krw'] == 8_000_000
    assert replay['request']['daily_cost_krw'] == 20_000_000
    assert any(day['reason'] == 'daily_limit' for day in replay['daily'])
    assert all(row['spent_krw'] == row['response_days'] == row['events_missed_by_budget'] == 0
               for row in replay['scenarios'])
    visible = dict(context_facts(state, resources()['regions']))
    assert visible['발령일별 예산 한도'] == '8,000,000 원' and visible['전체 예산'] == '100,000,000 원'
    assert visible['평가 기간'] == '2026-01-01 ~ 2026-02-28'
    _, equations, _ = _replay(state['result'])
    assert any(line.expression == '8,000,000 − 0 = 8,000,000원 < 20,000,000원' for line in equations)
    ambiguous = ask(state, '발령일별 예산을 1천만원에서 2천만원 사이로 볼게요.')
    assert '범위' in ambiguous['clarification']['prompt']
    state = ask(ambiguous, '일별 예산 한도는 최대 2천만원으로 바꿔줘.')
    updated = state['result']['document']['policy_replay']
    assert updated['request'] == {**replay['request'], 'per_alert_budget_krw': 20_000_000}
    assert any(row['response_days'] > 0 for row in updated['scenarios'])
    assert all(row['events_missed_by_daily_limit'] == 0 for row in updated['scenarios'])
    state = ask(state, '일별 예산 한도를 제외하고 비교')
    request = state['result']['document']['policy_replay']['request']
    assert request['budget_krw'] == 100_000_000 and 'per_alert_budget_krw' not in request


def test_groq_evidence_for_natural_daily_cap_can_only_change_that_cap(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    original = ask(None, BASE)
    prior = original['result']['document']['policy_replay']['request']
    wording = '그럼 발령될 때마다 아무리 많이 써도 2천만원까지만 잡아줘.'

    def extract(_, payload, schema, **kwargs):
        assert payload['question'] == wording and 'per_alert_budget_krw' in schema['properties']['field']['enum']
        return {'field': 'per_alert_budget_krw', 'quote': '2천만원'}

    monkeypatch.setattr(provider, 'request_json', extract)
    update = ask(original, wording, use_llm=True, config=config)
    assert applied_ai_inputs(update) == 1
    assert update['messages'][-2]['content'] == wording
    assert update['result']['document']['policy_replay']['request'] == {**prior, 'per_alert_budget_krw': 20_000_000}

    def contradict(_, payload, schema, **kwargs):
        if 'lead' in schema['properties']:
            return {'lead': 'metric_0'}
        return {'field': 'per_alert_budget_krw', 'quote': '200만원'}

    monkeypatch.setattr(provider, 'request_json', contradict)
    checked = ask(original, wording, use_llm=True, config=config)
    assert applied_ai_inputs(checked) == 0
    assert checked['extraction']['failure_code'] == 'grounding_mismatch'
    assert checked['result'] is None and '원문과 대조' in checked['clarification']['prompt']
    assert 'per_alert_budget_krw' not in checked['forecast_context']['replay_fields']


def test_joint_replay_first_record_shows_requested_plan_even_when_a_solo_plan_covers_more_days():
    from clicomap.reporting.calculation_record import _replay
    from clicomap.reporting.regional_forecast import replay_reference_case

    state = ask(None, '울산 남구 2026년 1월부터 2월까지 보관 예측으로 PM2.5 35µg/m³ 초과 때의 대응 일정을 비교해줘. '
                '전날 관측까지 사용, 예측 상한 기준, Timestral만. 차량 운행제한 일당 2천만원, 사업장 가동조정 일당 2천5백만원, '
                '전체 예산 1억8천만원, 일별 예산 한도 4천5백만원. 같은 날 여러 조치 시행. 차량 운행제한 우선.')
    replay = state['result']['document']['policy_replay']
    joint = replay_reference_case(replay)
    assert joint['plan_id'] == 'joint' and joint['same_day_actions'] == 4
    assert max(row['events_served'] for row in replay['scenarios']) > joint['events_served'] == 0
    inputs, equations, outputs = _replay(state['result'])
    assert '조합' in inputs[1].expression
    assert equations[1].expression == '4일 × 20,000,000원 + 4일 × 25,000,000원 = 180,000,000원'
    assert next(item.expression for item in outputs if item.label == '대응일') == '4일'


def test_replay_matches_independent_schedule_and_never_reads_observations_for_dispatch(monkeypatch):
    def provider(*args,**kwargs):raise AssertionError('Replay is a local calculation')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',provider)
    state=ask(None,BASE,use_llm=True,config=object())
    assert state['result'] is not None,state['clarification']
    result=state['result'];doc=result['document'];replay=doc['policy_replay']
    assert doc['input_clock']['horizon']==2 and doc['display_intent']=='policy_replay'
    assert replay['request']=={'action':'traffic','budget_krw':500_000_000,'daily_cost_krw':20_000_000,'rules':['upper']}
    timestral=next(r for r in replay['scenarios'] if r['model']=='timestral_pm')
    assert (timestral['trigger_days'],timestral['response_days'],timestral['spent_krw'])==(58,25,500_000_000)
    assert (timestral['events_served'],timestral['events_missed_by_rule'],timestral['events_missed_by_budget'])==(2,5,6)
    for row in replay['scenarios']:
        days=[d for d in replay['daily'] if d['model']==row['model'] and d['rule']==row['rule']]
        intended=sorted(d['date'] for d in days if d['forecast']>35)[:25]
        assert intended==[d['date'] for d in days if d['responded']]
        assert len(days)==120 and row['spent_krw']==sum(d['spent_krw'] for d in days)
        assert all(date.fromisoformat(d['date'])-date.fromisoformat(d['latest_observation_date'])==timedelta(days=2) for d in days)
    bundle=exports(result)
    assert len(list(csv.DictReader(io.StringIO(bundle['csv'].decode('utf-8-sig')))))==480
    assert json.loads(bundle['json'])==result and '날짜별 대응·예산' in bundle['html']
    forged=deepcopy(result);forged['document']['policy_replay']['daily'][0]['responded']=True
    forged.pop('seal');forged['seal']=fingerprint(forged)
    with pytest.raises(ValueError):validate_result(forged)


def test_conversation_preserves_separate_inputs_after_cost_edits_and_mixed_clarification():
    initial=ask(None,BASE)
    reduced=ask(initial,'예산을 1억원으로 바꿔줘')
    assert reduced['result'] is not None,reduced['clarification']
    d=reduced['result']['document'];replay=d['policy_replay']
    assert (d['region'],d['start'],d['end'],d['input_clock']['horizon'])==('31140','2026-01-01','2026-04-30',2)
    assert replay['request']['budget_krw']==100_000_000 and replay['request']['daily_cost_krw']==20_000_000
    assert all(row['response_days']<=5 for row in replay['scenarios'])
    ambiguous=ask(reduced,'예산 1억원~2억원 사이로, 일당 1천만원')
    assert not ambiguous['result'] and '범위' in ambiguous['clarification']['prompt']
    resolved=ask(ambiguous,'예산 2억원')
    assert resolved['result'] is not None,resolved['clarification']
    assert resolved['result']['document']['policy_replay']['request']['daily_cost_krw']==10_000_000
    switched=ask(resolved,'사업장 가동조정으로 바꿔줘')
    assert not switched['result'] and '하루 운영비' in switched['clarification']['prompt']
    assert switched['forecast_context']['replay_fields']['budget_krw']==200_000_000


def test_unsupported_threshold_and_extra_schedule_require_confirmation():
    s=ask(None,BASE.replace('예측 상한 기준','고농도 확률 80%가 넘으면'))
    assert not s['result']
    s=ask(s,'PM2.5 35µg/m³ 초과, 확률 말고 예측 상한 기준')
    assert s['result'] is not None,s['clarification']
    weekly=ask(s,'격주로 시행하는 걸로 바꿔줘')
    assert not weekly['result'] and '단일 조치를 하루 단위로만 비교' in weekly['clarification']['choices']
    retry=ask(weekly,'예산 2억원')
    assert not retry['result']
    selected=ask(retry,'단일 조치를 하루 단위로만 비교')
    assert selected['result'] is not None,selected['clarification']
    assert selected['result']['document']['policy_replay']['request']['budget_krw']==200_000_000


def test_trigger_and_effect_constraints_are_confirmed_separately():
    s=ask(None,BASE+' 당일 관측 농도가 35를 초과한 날만 시행하고 SOx는 증가하지 않게 해줘.')
    assert s['result'] is None and '예측값으로 대응하고 관측값으로 채점' in s['clarification']['choices']
    s=ask(s,'예측값으로 대응하고 관측값으로 채점')
    assert s['result'] is None and '효과 제약을 빼고 일정과 비용만 비교' in s['clarification']['choices']
    s=ask(s,'예산 2억원')
    assert s['result'] is None
    s=ask(s,'효과 제약을 빼고 일정과 비용만 비교')
    assert s['result'] is not None,s['clarification']
    assert s['result']['document']['policy_causal_effect_validated'] is False


def test_model_and_period_edits_do_not_replace_ineligible_conditions():
    s=ask(None,BASE)
    s=ask(s,'기존 기상 예측만 비교해줘')
    assert s['result'] is None and '전날 관측' in s['clarification']['prompt']
    s=ask(s,'Timestral만 비교해줘')
    assert [row['model'] for row in s['result']['document']['policy_replay']['scenarios']]==['timestral_pm']
    s=ask(s,'내년에는 예산 3억원으로 바꿔줘')
    assert s['result'] is None and '연도와 월' in s['clarification']['prompt']


def test_history_can_continue_from_reconstructed_schedule():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    state=ask(None,BASE);old=state['result']
    state=ask(state,'예산 1억원')
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,state,{},state['messages'])
    older=next(item for item in store.analyses(owner) if item['revision']==1)
    record=store.load(owner,older['id'],analysis=True)['state']
    assert record['result']==old
    edited=ask(record,'점예측과 예측 상한 비교')
    assert edited['result'] is not None,edited['clarification']
    assert len(edited['result']['document']['policy_replay']['scenarios'])==8


def test_result_view_shows_schedule_and_both_reasons_for_missed_days(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(BASE).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert {'대응 비교','날짜별 일정','근거·가정'}<={tab.label for tab in app.tabs}
    assert {'규칙 미탐','예산으로 놓침','가정 비용(원)'}<=set(app.dataframe[0].value.columns)
    assert len(app.get('download_button'))==3
