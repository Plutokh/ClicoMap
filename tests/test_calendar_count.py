from copy import deepcopy
from datetime import date, timedelta

import pytest
import pandas as pd

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.calendar_count import count_days
from clicomap.planning.documents import fingerprint
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports


QUESTION = ('서울 강남구에서 차량 제한을 2027년 1월 11일부터 2월 15일까지 평일에만 하면 '
            '시행일수가 며칠이에요?')


def ask(text,state=None,**options):
    return respond(state,text,{'regions':[]},today='2026-11-24',**options)


COUNT_REVERSED_ROLES = ('서울 강남구 차량 규제의 달력 기간은 2028년 2월 29일 종료, 2027년 11월 1일 시작. '
                        '평일만 시행하면 시행일수는?')
COUNT_WITH_CORRECTION = ('서울 강남구 차량 규제는 2027년 11월 5일이 아니라 2027년 11월 1일에 시작하고, '
                         '다음 해 2월 29일에 종료해요. 평일만 적용하면 시행일수는?')


def test_short_day_count_checks_reverse_date_roles_before_handoff(monkeypatch):
    from clicomap.assistant import calendar_count_question,provider

    handed_off = []
    original_build = calendar_count_question.build

    def calculate(fields,question):
        handed_off.append(fields)
        return original_build(fields,question)

    monkeypatch.setattr(calendar_count_question,'build',calculate)
    options = dict(config=object(),use_llm=True)
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    rejected = ask(COUNT_REVERSED_ROLES,**options)
    assert not rejected.get('result') and not handed_off
    assert rejected['extraction']['interpreter']=='llm_rejected'

    monkeypatch.setattr(provider,'request_json',lambda _i,p,_s,**_kw:{'input_ids':[r['id'] for r in p['source_inputs']]})
    state = ask(COUNT_REVERSED_ROLES,**options)
    assert state['route']=='calendar_count' and not state['clarification']
    fields = state['fields']
    assert handed_off==[fields]
    assert (fields['start'],fields['end'],fields['weekdays'])==('2027-11-01','2028-02-29',list(range(5)))
    assert '87일' in state['messages'][-1]['content']


def test_day_count_uses_only_the_replacement_date():
    state = ask(COUNT_WITH_CORRECTION)
    assert state['route']=='calendar_count' and not state['clarification']
    assert state['fields']['start']=='2027-11-01' and state['fields']['end']=='2028-02-29'


def test_calendar_counts_an_anchored_end_year_without_an_emissions_model():
    state = ask(QUESTION)
    assert state['route']=='calendar_count' and not state['clarification']
    output = validate_result(state['result'])
    assert [metric['value'] for metric in output['metrics']]==[26,36,10]
    assert output['document']['work']['end']=='2027-02-15'
    assert output['adapter_request']['fields']['end_year_basis']=='같은 범위에서 시작일의 연도를 적용함'
    assert '공휴일은 별도로 제외하지 않았습니다' in output['summary']
    inputs,formulas,values=build(output)
    assert all(row.label==formula.label==value.label for row,formula,value in zip(inputs,formulas,values,strict=True))
    assert formulas[1].expression=='6 + 5 + 5 + 5 + 5 = 26일'
    assert values[1].expression=='26일'
    assert '요일별 계산' in exports(output)['html'] and '36 − 26 = 10일' in exports(output)['html']
    altered=deepcopy(output);altered['metrics'][0]['value']=999
    altered.pop('seal');altered['seal']=fingerprint(altered)
    with pytest.raises(ValueError,match='재계산'):
        validate_result(altered)


def test_new_week_rule_reuses_dates_and_archives_previous_count():
    first=ask(QUESTION)
    weekend=ask('주말만으로 바꿔줘.',first)
    daily=ask('매일로 바꿔줘.',weekend)
    assert [state['result']['metrics'][0]['value'] for state in (first,weekend,daily)]==[26,10,36]
    assert {state['fields']['end'] for state in (first,weekend,daily)}=={'2027-02-15'}
    assert daily['history'][-1]['result']==weekend['result']


def test_named_month_bounds_hold_the_result_until_the_required_dates_are_known(monkeypatch):
    from clicomap.assistant import provider

    calls = []

    def confirm(_prompt,payload,_schema,**_options):
        calls.append({row['key'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    original = ask(QUESTION)
    held = ask('시작은 11월, 끝은 다음 해 2월로 바꿔줘.',original,**options)
    assert held['result']==original['result'] and held['fields']==original['fields']
    assert held['pending_recheck']['keys']==['start_day'] and '11월 며칠' in held['clarification']['prompt']
    end_pending = ask('11월 1일이요.',held,**options)
    assert end_pending['result']==original['result'] and end_pending['pending_recheck']['keys']==['end_day']
    assert '2월 며칠' in end_pending['clarification']['prompt']
    invalid = ask('30일이요.',end_pending,**options)
    assert invalid['result']==original['result'] and invalid['pending_recheck']['keys']==['end_day']
    final = ask('29일이요.',invalid,**options)
    assert calls==[{'month_start','month_end'},{'start'},{'partial_end'}]
    assert final['extraction']['interpreter']=='compatible_llm' and not final['clarification']
    assert final['fields']['weekdays']==original['fields']['weekdays']
    assert final['fields']['start']=='2027-11-01' and final['fields']['end']=='2028-02-29'
    assert final['result']['metrics'][0]['value']==87
    assert final['history'][-1]['result']==original['result']


def test_explicit_date_roles_are_independent_of_order_and_evidence_dates():
    original = ask(QUESTION)
    edited = ask('끝은 다음 해 2월 10일, 시작은 2028년 11월 6일. 관측일은 2026-05-01.',original)
    assert edited['fields']['start']=='2028-11-06' and edited['fields']['end']=='2029-02-10'
    assert edited['fields']['weekdays']==original['fields']['weekdays']
    assert edited['result']['metrics'][0]['value']==70


@pytest.mark.parametrize(('opening','key','reply','end','count'),[
    ('2027년 12월 20일부터 1월 5일까지 평일만 시행하면 며칠이에요?','end_year','다음 해예요.','2028-01-05',13),
    ('1월 11일부터 2월 15일까지 평일만 시행할 때 며칠인가요?','start_year','2027년이에요.','2027-02-15',26),
])
def test_only_missing_year_is_requested_and_verifies_short_reply(monkeypatch,opening,key,reply,end,count):
    from clicomap.assistant import provider

    calls=[]
    def fake(_prompt,payload,_schema,**_options):
        calls.append(payload)
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',fake)
    config=object()
    pending=ask(opening,use_llm=True,config=config)
    assert not pending['result'] and pending['pending_recheck']['keys']==[key]
    assert pending['fields']['weekdays']==[0,1,2,3,4]
    final=ask(reply,pending,use_llm=True,config=config)
    assert len(calls)==2 and calls[-1]['question']==reply
    assert final['interpreter']=='compatible_llm' and not final['clarification']
    assert final['result']['document']['work']['end']==end
    assert final['result']['metrics'][0]['value']==count


def test_holiday_request_asks_for_dates_and_subtracts_only_matching_days():
    pending=ask(QUESTION+' 공휴일은 빼줘.')
    assert pending['pending_recheck']['keys']==['excluded'] and not pending['result']
    final=ask('제외일: 2027-01-13, 2027-01-17, 2027-01-13.',pending)
    assert final['result']['metrics'][0]['value']==25
    assert sum(final['result']['document']['work']['removed'])==1
    assert final['fields']['excluded']==['2027-01-13','2027-01-17']
    assert '지정한 날짜 중 적용 요일에 해당하는 1일' in final['result']['summary']
    assert build(final['result'])[0][1].expression=='평일(월~금) · 제외 2027-01-13'


@pytest.mark.parametrize(('text','active'),[
    ('2027-01-16부터 2027-01-17까지 평일에만 시행하면 며칠인가요?',0),
    ('2028년 2월 29일부터 3월 6일까지 월·수·금요일만 시행하면 며칠일까요?',3),
    ('2027-01-11~2027-02-15 월요일부터 금요일까지 시행일수를 계산해줘.',26),
    ('2027년 1월 11일부터 한 달 동안 평일 시행일수를 계산해줘.',23),
])
def test_calendar_counts_requested_weeks_without_changing_the_window(text,active):
    state=ask(text)
    assert state['result']['metrics'][0]['value']==active


def test_calendar_does_not_guess_a_rule_or_consume_an_effect_question():
    constrained=ask('2027-01-11부터 2027-02-15까지 격주 평일에만 시행하면 며칠인가요?')
    assert constrained['route']=='calendar_count' and not constrained['result']
    assert '주차나 시간대' in constrained['clarification']['prompt']
    effect=ask('2027-01-11부터 2027-01-14까지 차량 제한을 평일에만 하면 시행일수가 며칠이고 NOx 감축량은 얼마인가요?')
    assert effect['route']!='calendar_count'


def test_seven_day_arithmetic_matches_independent_dates_across_leap_day_and_years():
    for first,last in [('2027-12-20','2028-03-07'),('2026-01-11','2028-03-07'),('2028-02-29','2028-02-29')]:
        start,end=map(date.fromisoformat,(first,last))
        dates=[start+timedelta(days=day) for day in range((end-start).days+1)]
        for weekdays in ([0,1,2,3,4],[1,3],[5,6],list(range(7))):
            excluded={start,end}
            expected=[day for day in dates if day.weekday() in weekdays and day not in excluded]
            work=count_days(first,end=last,weekdays=weekdays,excluded=[day.isoformat() for day in excluded])
            assert work['total']==len(dates) and work['active']==len(expected)


LINKED = ('그 일정으로 준수율 40%와 80%의 NOx 감축 차이도 계산해줘. '
          '2부제, 대상 비중 60%, 면제율 20%, 순주행 감소율 75%.')
SHORT = QUESTION.replace('2월 15일','1월 15일')


@pytest.fixture
def with_road_inventory():
    sources = {
        'regions':[{'code':'11680','name':'서울특별시 강남구'},
                   {'code':'11710','name':'서울특별시 송파구'}],
        'capss':pd.DataFrame([dict(sgg_code=code,year=2023,sector='도로이동오염원',nox_tpy=nox)
                              for code,nox in [('11680',365.0),('11710',730.0)]]),
    }

    def evaluate(text, state=None, **options):
        return respond(state,text,sources,today='2026-11-24',**options)

    return evaluate,sources['regions']


@pytest.mark.parametrize(('text','days','active','kg'),[
    (SHORT,5,5,360), (QUESTION,36,26,1872),
])
def test_calendar_transfers_region_and_inclusive_days_to_compliance(with_road_inventory,text,days,active,kg):
    evaluate,regions = with_road_inventory
    first = evaluate(text)
    state = evaluate(LINKED,first)
    assert state['route']=='traffic_compliance' and state['clarification'] is None
    assert state['fields']['days']==days and state['fields']['start']=='2027-01-11'
    validate_result(state['result'])
    work = state['result']['document']['work']
    assert work['delta']==pytest.approx(kg) and len(work['schedule']['active_dates'])==active
    assert state['fields']['region']=='11680' and state['history'][-1]['result']==first['result']
    assert {field.key:status for field,_,status in checklist(state,regions)}['days']=='이전 대화에서 이어받은 조건'
    applied,formulas,outputs = build(state['result'])
    assert any(f'실제 시행 {active}일' in row.expression for row in applied)
    assert f'{active}/365' in formulas[-1].expression and outputs[0].expression==f'{kg:,} kg'


def test_new_region_and_supported_week_override_only_their_calendar_values(with_road_inventory):
    evaluate,regions = with_road_inventory
    first = evaluate(SHORT)
    state = evaluate('서울 송파구에서 '+LINKED,first)
    assert state['fields']['region']=='11710' and state['fields']['days']==5
    assert state['result']['document']['work']['delta']==pytest.approx(720)
    assert {field.key:status for field,_,status in checklist(state,regions)}['region']=='사용자 입력'
    included = evaluate('매일 시행',state)
    assert included['fields']['traffic_week']=='all' and 'traffic_week' not in included['carried_calendar']


def test_calendar_exceptions_are_applied_to_both_compliance_scenarios(with_road_inventory):
    evaluate,_ = with_road_inventory
    first = evaluate(SHORT+' 제외일은 2027-01-13.')
    assert first['result']['metrics'][0]['value']==4
    state = evaluate(LINKED,first)
    assert not state['clarification']
    work = state['result']['document']['work']
    assert work['delta']==pytest.approx(288)
    assert work['schedule']['active_dates']==['2027-01-11','2027-01-12','2027-01-14','2027-01-15']
    assert state['fields']['days']==5 and state['fields']['region']=='11680'
    validate_result(state['result'])
    assert any('제외 2027-01-13' in line.expression for line in build(state['result'])[0])
    final = evaluate('평일만 시행',state)
    assert final['clarification'] is None
    assert final['result']['document']['work']['delta']==pytest.approx(288)


def test_nominal_limit_is_not_an_effect_and_confirmed_rate_resumes(with_road_inventory):
    evaluate,_ = with_road_inventory
    first = evaluate(SHORT)
    state = evaluate('그 일정으로 NOx 감축량도 계산해줘. 제한율 20%, 준수율 80%, 비용은 700만원이야.',first)
    assert state['result']==first['result'] and state['fields']==first['fields']
    assert '순감축률과 다른 조건' in state['clarification']['prompt']
    assert '전체 집행비인지 일 운영비인지' in state['clarification']['prompt']
    final = evaluate('NOx 순감축률 20%, 초기비 700만원, 일 운영비 0원, 일 절감액 0원으로 계산해줘.',state)
    assert final['route']=='comparison' and final['clarification'] is None
    assert final['fields']['days']==5 and final['fields']['region']=='11680'
    assert [metric['value'] for metric in final['result']['metrics']]==pytest.approx([1,7])
    assert final['history'][-1]['result']==first['result']


def test_transfer_does_not_pin_an_earlier_region_after_explicit_reset(with_road_inventory):
    evaluate,_ = with_road_inventory
    first = evaluate(SHORT)
    reset = evaluate('새 질문. 서울 송파구 차량 운행규제 준수율 40%와 80%의 NOx 감축량을 비교해줘.',first)
    assert reset['fields']['region']=='11710' and 'start' not in reset['fields']
    unrelated = evaluate('점심 메뉴 추천해줘.',first)
    assert unrelated['result']==first['result'] and unrelated['calendar_scope']==first['calendar_scope']
    draft = evaluate('그 일정으로 NOx 감축량도 봐줘. 초기비 700만원.',first)
    assert draft['calendar_effect_draft']['investment']==7
    new_calendar = evaluate('새 질문. '+SHORT.replace('강남구','송파구'),draft)
    assert 'calendar_effect_draft' not in new_calendar
    assert new_calendar['calendar_scope']['region']=='11710'


def test_calendar_effect_ai_extracts_missing_costs_in_the_receiving_scope(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create, validate as validate_trace

    evaluate,_ = with_road_inventory
    first = evaluate(SHORT)
    costs = '그 일정으로 NOx 순감축률 20%, 초기비 700만원, 일 운영비 0원, 일 절감액 0원으로 계산해줘.'
    items = dict(nox_pct=(20,'NOx 순감축률 20%'),investment=(7,'초기비 700만원'),
                 operating=(0,'일 운영비 0원'),savings=(0,'일 절감액 0원'))
    calls = []

    def generate(instructions,payload,schema,**options):
        calls.append(payload)
        assert payload['question']==costs and payload['previous_conditions']['days']==5
        assert schema['properties']['route']['enum']==['comparison',None]
        allowed = schema['properties']['updates']['items']['properties']['key']['enum']
        assert 'portfolio_goal' not in allowed and 'objective' not in allowed
        keys = ('nox_pct',) if len(calls)==1 else ('investment','operating','savings')
        return dict(route='comparison',updates=[dict(key=key,value=items[key][0],quote=items[key][1]) for key in keys])

    monkeypatch.setattr(provider,'request_json',generate)
    config = provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')
    final = evaluate(costs,first,use_llm=True,config=config)
    assert len(calls)==2
    assert {row['key'] for row in calls[-1]['previous_validation']}=={'investment','operating','savings'}
    assert final['extraction']['ai_updates']=={key:value for key,(value,_) in items.items()}
    assert not final['clarification']
    assert [metric['value'] for metric in final['result']['metrics']]==pytest.approx([1,7])
    trace = create(final['result'],final['extraction'])
    validate_trace(trace,final['result'])


def test_reopen_calendar_and_handoff_keeps_confirmed_conditions(with_road_inventory):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    evaluate,_ = with_road_inventory
    store = HistoryStore()
    owner,thread = new_id(),new_id()
    before = evaluate(SHORT)
    store.save(owner,thread,before,{},before['messages'])
    restored = store.load(owner,thread)['state']
    assert restored['calendar_scope']==before['calendar_scope']
    final = evaluate(LINKED,restored)
    store.save(owner,thread,final,{},final['messages'])
    records = store.analyses(owner)
    latest = next(record for record in records if record['revision']==final['revision'])
    loaded = store.load(owner,latest['id'],analysis=True)['state']
    assert loaded['carried_calendar']==final['carried_calendar']
    assert loaded['result']==final['result']


CROSS_YEAR = SHORT.replace('2027년 1월 11일부터 1월 15일까지','2027년 12월 20일부터 1월 5일까지')
LONG_EFFECT = ('그 일정으로 NOx 순감축률 20%, 초기비 700만원, '
               '일 운영비 10만원, 일 절감액 2만원으로 계산해줘.')


def test_saved_effect_resumes_after_short_year_answer(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import turn_extraction
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    evaluate,_ = with_road_inventory
    store = HistoryStore()
    owner,thread = new_id(),new_id()
    seen = []

    def approve(_prompt,payload,_schema,**options):
        seen.append(payload['question'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts = dict(config=object(),use_llm=True)
    before = evaluate(CROSS_YEAR,**opts)
    held = evaluate(LINKED,before,**opts)
    assert seen==[CROSS_YEAR] and held['pending_recheck']['keys']==['end_year']
    store.save(owner,thread,held,{},held['messages'])
    resumed = evaluate('다음 해예요.',store.load(owner,thread)['state'],**opts)
    assert seen==[CROSS_YEAR,'다음 해예요.',LINKED]
    assert resumed['route']=='traffic_compliance' and not resumed['clarification']
    assert 'calendar_pending_effect' not in resumed
    assert [row['content'] for row in resumed['messages'] if row['role']=='user']==[CROSS_YEAR,LINKED,'다음 해예요.']
    assert turn_extraction(resumed)['message']==LINKED
    work = resumed['result']['document']['work']
    assert work['calendar']=={'365':10,'366':3}
    assert work['delta']==pytest.approx(365*(10/365+3/366)*.072*1000)
    assert resumed['history'][-1]['result']['metrics'][0]['value']==13
    assert resumed['history'][-1]['revision']<resumed['revision']


def test_effect_retry_keeps_the_resolved_year_and_only_rechecks_effect(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.calendar_handoff import RETRY

    evaluate,_ = with_road_inventory
    seen = []

    def approve(_prompt,payload,_schema,**options):
        q = payload['question']
        seen.append(q)
        if q==LINKED and seen.count(q)==1:
            raise provider.ProviderError('timeout')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts = dict(config=object(),use_llm=True)
    pending = evaluate(LINKED,evaluate(CROSS_YEAR,**opts),**opts)
    ready = evaluate('2028년이에요.',pending,**opts)
    assert ready['result']['document']['work']['end']=='2028-01-05'
    assert ready['clarification']['choices']==[RETRY]
    assert ready['calendar_pending_effect']['retry']
    final = evaluate(RETRY,ready,**opts)
    assert seen==[CROSS_YEAR,'2028년이에요.',LINKED,LINKED]
    assert final['result']['kind']=='traffic_compliance'
    assert final['history'][-1]['result']==ready['result']


def test_cancelling_or_starting_a_new_calendar_clears_the_saved_effect(with_road_inventory):
    evaluate,_ = with_road_inventory
    held = evaluate(LINKED,evaluate(CROSS_YEAR))
    cancelled = evaluate('감축 계산은 취소해줘.',held)
    assert 'calendar_pending_effect' not in cancelled
    assert evaluate('다음 해예요.',cancelled)['result']['kind']=='calendar_count'
    fresh = evaluate('새 질문. '+SHORT,held)
    assert 'calendar_pending_effect' not in fresh
    assert fresh['result']['kind']=='calendar_count'


def test_explicit_vehicle_schedule_over_thirty_days_applies_the_active_day_cost(with_road_inventory):
    evaluate,_ = with_road_inventory
    state = evaluate(LONG_EFFECT,evaluate(QUESTION))
    assert state['result']['kind']=='comparison'
    candidate = state['result']['document']['request']['candidates'][-1]
    assert state['fields']['days']==36 and candidate['active_days']==26
    assert [m['value'] for m in state['result']['metrics']]==pytest.approx([5.2,9.08])
    validate_result(state['result'])
    columns = build(state['result'])
    assert any('26/365' in line.expression for line in columns[1])
    assert any('26 × (0.1 − 0.02)' in line.expression for line in columns[1])
    edit = evaluate('시행 기간은 40일 동안으로 바꿔줘.',state)
    assert edit['fields']['days']==40 and edit['result']['kind']=='comparison'


def test_extended_limit_requires_vehicle_calendar_and_does_not_shorten_longer_requests(with_road_inventory):
    from clicomap.assistant.conversation_parse import validate

    evaluate,regions = with_road_inventory
    with pytest.raises(ValueError,match='1~30일'):
        validate(dict(group='short',policy='industrial_operation',days=36),regions)
    dated = dict(group='short',policy='vehicle_restriction',start='2027-01-11',traffic_week='weekdays')
    validate(dict(days=366),regions,day_scope=dated)
    with pytest.raises(ValueError,match='1~366일'):
        validate(dict(days=367),regions,day_scope=dated)

    calendar = evaluate(QUESTION.replace('2월 15일까지','2028년 2월 15일까지'))
    assert calendar['result']['document']['work']['total']==401
    held = evaluate(LONG_EFFECT,calendar)
    assert held['result'] is None and 'days' not in held['fields']
    assert '401일' in held['messages'][-1]['content'] and '366일까지' in held['messages'][-1]['content']


@pytest.mark.parametrize('utterance',[
    LINKED+' 종료일은 2028년 1월 5일이에요.',
    '종료일은 2028년 1월 5일로 하고 '+LINKED,
    '다음 해예요. '+LINKED,
])
def test_combined_end_date_and_effect_use_distinct_source_spans(with_road_inventory,monkeypatch,utterance):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import turn_extraction

    evaluate,_ = with_road_inventory
    calls = []

    def approve(_prompt,payload,_schema,**options):
        calls.append(payload['question'])
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts = dict(config=object(),use_llm=True)
    before = evaluate(CROSS_YEAR,**opts)
    state = evaluate(utterance,before,**opts)
    assert not state['clarification'] and 'calendar_pending_effect' not in state
    assert len(calls)==3 and calls[0]==CROSS_YEAR
    assert all(clause in utterance for clause in calls[1:]) and '준수율' not in calls[1]
    assert '준수율' in calls[2]
    assert [row['content'] for row in state['messages'] if row['role']=='user']==[CROSS_YEAR,utterance]
    assert turn_extraction(state)['message']==calls[2]
    assert state['result']['document']['work']['schedule']['end']=='2028-01-05'


def test_custom_weekdays_and_exclusions_apply_to_emissions_and_daily_cost(with_road_inventory):
    evaluate,_ = with_road_inventory
    ask = QUESTION.replace('평일에만','월·수·금요일에만')
    before = evaluate(ask+' 제외일은 2027-01-13, 2027-01-16.')
    assert before['result']['metrics'][0]['value']==15
    state = evaluate(LONG_EFFECT,before)
    request = state['result']['document']['request']
    dates = request['candidates'][-1]['active_dates']
    assert len(dates)==15 and all(day not in dates for day in ('2027-01-13','2027-01-16'))
    assert [m['value'] for m in state['result']['metrics']]==pytest.approx([3,8.2])
    validate_result(state['result'])
    applied, equations, _ = build(state['result'])
    assert any('월·수·금요일 · 제외 2027-01-13, 2027-01-16' in line.expression for line in applied)
    assert any('15 × (0.1 − 0.02)' in line.expression for line in equations)


def test_schedule_with_zero_operating_days_keeps_supplied_policy_inputs(with_road_inventory):
    evaluate,_ = with_road_inventory
    old = evaluate(SHORT.replace('평일에만','주말에만'))
    pending = evaluate(LINKED,old)
    assert pending['pending_recheck']['keys']==['traffic_week']
    assert '시행일이 없습니다' in pending['clarification']['prompt'] and 'rates' in pending['fields']
    resumed = evaluate('평일만 시행',pending)
    assert resumed['result']['document']['work']['delta']==pytest.approx(360)


def test_date_between_effect_fields_cannot_move_the_start_of_the_approved_period(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import turn_extraction

    evaluate,_ = with_road_inventory
    text = LINKED.replace('2부제,','종료일은 2028년 1월 5일이고 2부제,')
    seen = []

    def approve(_prompt,payload,_schema,**options):
        seen.append(payload['question'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    state = evaluate(text,evaluate(CROSS_YEAR),config=object(),use_llm=True)
    assert len(seen)==2 and '종료일은' in seen[0] and '종료일은' not in seen[1]
    assert not state['clarification'] and state['fields']['start']=='2027-12-20'
    assert state['result']['document']['work']['schedule']['end']=='2028-01-05'
    extraction = turn_extraction(state)
    assert extraction['message']==text
    assert all(row['quote'] in text for row in extraction['proposals'])


def test_exception_changes_keep_the_window_and_update_the_same_calculation(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create, validate as validate_trace

    evaluate,_ = with_road_inventory
    old = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    assert old['fields']['start']=='2027-01-11'
    monkeypatch.setattr(provider,'request_json',lambda _i,p,_s,**k:{'input_ids':[r['id'] for r in p['source_inputs']]})
    revised = evaluate('제외일을 2027년 1월 14일로 바꿔줘.',old,config=object(),use_llm=True)
    assert revised['fields']['start']==old['fields']['start']
    assert revised['fields']['traffic_calendar']['excluded']==['2027-01-14']
    validate_trace(create(revised['result'],revised['extraction']),revised['result'])
    invalid = evaluate('제외일을 2028년 1월 14일로 바꿔줘.',revised)
    assert invalid['result']==revised['result'] and invalid['fields']==revised['fields']
    for sentence in ('제외일은 2027-01-15이고 일 운영비를 20만원으로 바꿔줘.',
                     '하루 운영비를 20만원으로 바꿔줘. 제외일은 2027-01-15.'):
        changed = evaluate(sentence,revised,config=object(),use_llm=True)
        assert changed['fields']['traffic_calendar']['excluded']==['2027-01-15'], changed['messages'][-1]['content']
        assert changed['fields']['start']==revised['fields']['start'] and changed['fields']['operating']==.2
        assert changed['history'][-1]['result']==revised['result']
        assert [m['value'] for m in changed['result']['metrics']]==pytest.approx([5,11.5])
        assert set(changed['extraction']['ai_updates'])=={'traffic_calendar','operating'}
        validate_trace(create(changed['result'],changed['extraction']),changed['result'])
    unsupported = evaluate('시작일 2027-01-12. 제외일은 2027-01-15. 지역도 바꿔줘.',revised)
    assert unsupported['result']==revised['result'] and '기존 계산은 유지' in unsupported['messages'][-1]['content']
    cleared = evaluate('제외일은 없애줘.',revised)
    assert cleared['fields']['traffic_calendar']['excluded']==[]
    assert cleared['fields']['start']==old['fields']['start']
    assert [m['value'] for m in cleared['result']['metrics']]==pytest.approx([5.2,9.08])


def test_combined_calendar_change_waits_for_only_the_unconfirmed_field(with_road_inventory,monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create, validate
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    evaluate,regions = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    seen = []

    def approve(_prompt,payload,_schema,**options):
        seen.append((payload['question'],[row['key'] for row in payload['source_inputs']]))
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    settings = dict(config=object(),use_llm=True)
    partial = '제외일은 2027-01-14이고 운영비는 20만원으로 바꿔줘.'
    held = evaluate(partial,previous,**settings)
    assert held['fields']==previous['fields'] and held['result']==previous['result']
    assert held['traffic_calendar_pending_edit']['missing']==['operating']
    assert '운영비가 시행하는 날 하루 기준인지' in held['clarification']['prompt']
    app = AppTest.from_string(
        'import streamlit as st\nfrom clicomap.dashboard.conversation_workspace import _chat_actions\n'
        '_chat_actions(st.session_state["state"], st.session_state["regions"])\n'
        'st.chat_input("답변 입력")\n')
    app.session_state['state'] = held
    app.session_state['regions'] = regions
    app.run()
    assert not app.exception and not app.chat_input[0].disabled
    assert any(c.value==held['clarification']['reason'] for c in app.caption)

    store = HistoryStore()
    owner,thread = new_id(),new_id()
    store.save(owner,thread,held,{},held['messages'])
    restored = store.load(owner,thread)['state']
    for unbound in ('월 기준이에요.','20만원입니다.','하루 기준은 아니에요.'):
        still_pending = evaluate(unbound,restored,**settings)
        assert still_pending['result']==previous['result'] and still_pending['fields']==previous['fields']
        assert still_pending['traffic_calendar_pending_edit']==held['traffic_calendar_pending_edit']
        assert still_pending['clarification']==held['clarification']
    cancelled = evaluate('변경 취소',restored,**settings)
    assert cancelled['result']==previous['result'] and not cancelled.get('traffic_calendar_pending_edit')
    current = '일당 운영비는 20만원이에요.'
    final = evaluate(current,restored,**settings)
    assert seen==[(partial,['traffic_calendar']),(current,['operating'])]
    assert final['fields']['traffic_calendar']['excluded']==['2027-01-14'] and final['fields']['operating']==.2
    assert final['fields']['start']==previous['fields']['start'] and not final.get('traffic_calendar_pending_edit')
    assert [m['value'] for m in final['result']['metrics']]==pytest.approx([5,11.5])
    trace = validate(create(final['result'],final['extraction']),final['result'])
    assert [step['message'] for step in trace['steps']]==[partial,current]
    assert [list(step['ai_updates']) for step in trace['steps']]==[['traffic_calendar'],['operating']]

    for response,expected in (('하루 기준이에요.',.2),('일당 25만원으로요.',.25)):
        revised = evaluate(response,restored,**settings)
        assert seen[-1]==(response,['operating'])
        assert revised['fields']['operating']==expected
        assert revised['fields']['start']==previous['fields']['start']
        assert revised['fields']['traffic_calendar']['excluded']==['2027-01-14']
        assert revised['history'][-1]['result']==previous['result']
        assert revised['result']['metrics'][1]['value']==pytest.approx(7+25*(expected-.02))
        patched = validate(create(revised['result'],revised['extraction']),revised['result'])
        assert patched['proposals'][0]['quote']==response
        binding = patched['cost_bindings']['operating']
        assert binding['field_message']==partial and binding['field_quote'] in partial
        assert binding['reply_quote']==response
        assert [item['message'] for item in patched['steps']]==[partial,response]
        origin = next(row for row in patched['rows'] if row['항목']=='반복 운영비')
        assert origin['계산단위']=='백만원/일' and all(text in origin['입력근거'] for text in (binding['field_quote'],response))


def test_named_cost_reply_recomputes_without_reusing_another_field(with_road_inventory):
    from clicomap.assistant.interpretation import create, validate
    from clicomap.planning.documents import fingerprint

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    two_costs = evaluate('운영비는 20만원, 절감액은 3만원으로 변경해줘.',previous)
    held = evaluate('하루 기준이에요.',two_costs)
    assert held['result']==previous['result']
    assert set(held['traffic_calendar_pending_edit']['missing'])=={'operating','savings'}
    settled = evaluate('일 운영비는 20만원이에요.',held)
    assert settled['result']==previous['result']
    revised = evaluate('하루 기준이에요.',settled)
    assert revised['fields']['operating']==.2 and revised['fields']['savings']==.03
    trace = create(revised['result'],revised['extraction'])
    validate(trace,revised['result'])
    assert trace['cost_bindings']['savings']['field_quote'].startswith('절감액')
    trace['steps'][0]['message']='초기비는 3만원이에요.'
    trace.pop('seal')
    trace['seal']=fingerprint(trace)
    with pytest.raises(ValueError,match='두 발화의 원문'):
        validate(trace,revised['result'])


@pytest.mark.parametrize(('wording','first','last','days','active','off','source_keys'),[
    ('시행 시작일을 2027-01-12로 바꾸고 제외일은 2027-01-14로 해줘.',
     '2027-01-12','2027-02-15',35,24,'2027-01-14',{'start','traffic_calendar'}),
    ('종료일을 2027-02-12로 바꾸고 제외일은 2027-01-14로 해줘.',
     '2027-01-11','2027-02-12',33,24,'2027-01-14',{'calendar_end','traffic_calendar'}),
    ('시작일은 2027-01-12, 종료일은 2027-02-12, 제외일은 2027-01-14로 바꿔줘.',
     '2027-01-12','2027-02-12',32,23,'2027-01-14',{'start','calendar_end','traffic_calendar'}),
    ('시작일은 2027-01-14로 바꾸고 기존 기간 36일은 유지해줘. 제외일은 2027-01-20.',
     '2027-01-14','2027-02-18',36,25,'2027-01-20',{'start','traffic_period','traffic_calendar'}),
])
def test_revise_calendar_bounds_and_exceptions_together(with_road_inventory,monkeypatch,
        wording,first,last,days,active,off,source_keys):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    original = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    monkeypatch.setattr(provider,'request_json',lambda _i,p,_s,**k:{'input_ids':[r['id'] for r in p['source_inputs']]})
    revised = evaluate(wording,original,config=object(),use_llm=True)
    assert revised['result']['seal']!=original['result']['seal'],revised['messages'][-1]['content']
    assert revised['fields']['start']==first and revised['fields']['days']==days
    assert revised['fields']['traffic_calendar']['excluded']==[off]
    assert [m['value'] for m in revised['result']['metrics']]==pytest.approx([active*.2,7+active*.08])
    assert revised['history'][-1]['result']==original['result']
    trace = validate(create(revised['result'],revised['extraction']),revised['result'])
    assert trace['window_edit']['end']==last and set(trace['ai_updates'])==source_keys
    assert applied_ai_inputs(revised)==len(source_keys)
    assert any(row['항목']=='시행 종료일' and row['계산전달값']==last for row in trace['rows'])
    assert f'{first} ~ {last} · 달력 {days}일 · 실제 시행 {active}일' in build(revised['result'])[0][0].expression


def test_partial_or_conflicting_calendar_edits_hold_the_confirmed_result(with_road_inventory):
    from clicomap.assistant.interpretation import create,validate
    from clicomap.planning.documents import fingerprint

    evaluate,_ = with_road_inventory
    old = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    for wording,reason in (
        ('종료일은 2027-01-10, 제외일은 2027-01-14로 바꿔줘.','종료일이 시작일보다 앞섭니다'),
        ('종료일은 2027-02-12, 기간 20일, 제외일은 2027-01-14.','시작일부터 20일이면'),
        ('시작일 2027-01-12. 기존 기간 30일은 유지해줘. 제외일은 2027-01-14.','기존 달력 기간은 36일'),
    ):
        refused = evaluate(wording,old)
        assert refused['result']==old['result'] and refused['fields']==old['fields']
        assert reason in refused['messages'][-1]['content']
        assert refused['traffic_calendar_pending_edit']['fields']['traffic_calendar']['excluded']==['2027-01-14']
    conflicting = evaluate('종료일은 2027-02-12, 기간 20일, 제외일은 2027-01-14.',old)
    assert conflicting['traffic_calendar_pending_edit']['missing']==['window_choice']
    corrected = evaluate('기간은 20일로 해줘.',conflicting)
    assert corrected['fields']['days']==20 and corrected['fields']['traffic_calendar']['excluded']==['2027-01-14']
    validate(create(corrected['result'],corrected['extraction']),corrected['result'])
    partial = evaluate('종료일은 2월 12일, 제외일은 2027-01-14로 바꿔줘.',old)
    assert partial['result']==old['result']
    assert partial['traffic_calendar_pending_edit']['missing']==['calendar_end']
    fixed = evaluate('2027-02-12예요.',partial)
    assert [m['value'] for m in fixed['result']['metrics']]==pytest.approx([4.8,8.92])
    trace = create(fixed['result'],fixed['extraction'])
    validate(trace,fixed['result'])
    trace['window_edit']['controls']['calendar_end']='2027-02-11'
    trace.pop('seal')
    trace['seal']=fingerprint(trace)
    with pytest.raises(ValueError,match='실제 계산 일정'):
        validate(trace,fixed['result'])

    outside = evaluate('시작일은 2027-01-12, 종료일은 2027-02-12, 제외일은 2027-02-16.',old)
    assert outside['result']==old['result'] and outside['traffic_calendar_pending_edit']['missing']==['traffic_calendar']
    assert '2027-02-16' in outside['clarification']['prompt']
    corrected = evaluate('제외일은 2027-01-14예요.',outside)
    assert corrected['fields']['start']=='2027-01-12' and corrected['fields']['days']==32
    assert [m['value'] for m in corrected['result']['metrics']]==pytest.approx([4.6,8.84])
    validate(create(corrected['result'],corrected['extraction']),corrected['result'])

    move = evaluate('시작일은 2027-01-18로 바꾸고 제외일은 그대로 유지해줘.',old)
    assert move['result']==old['result'] and '2027-01-13' in move['clarification']['prompt']
    cleared = evaluate('제외일은 없애줘.',move)
    assert cleared['fields']['start']=='2027-01-18' and cleared['fields']['traffic_calendar']['excluded']==[]
    validate(create(cleared['result'],cleared['extraction']),cleared['result'])


def test_change_dated_compliance_on_a_calendar_without_exceptions(with_road_inventory):
    evaluate,_ = with_road_inventory
    original = evaluate(LINKED,evaluate(QUESTION))
    assert original['route']=='traffic_compliance' and original['fields']['traffic_week']=='weekdays'
    revised = evaluate('종료일은 2027-02-12, 제외일은 2027-01-14로 바꿔줘.',original)
    assert revised['route']=='traffic_compliance' and revised['fields']['traffic_calendar']['excluded']==['2027-01-14']
    assert '2027-01-14' not in revised['result']['document']['work']['schedule']['active_dates']
    assert len(revised['result']['document']['work']['schedule']['active_dates'])==24
    assert revised['result']['document']['work']['schedule']['end']=='2027-02-12'
    validate_result(revised['result'])


def test_compliance_cross_year_edit_aligns_each_scenario_in_current_record(with_road_inventory):
    from clicomap.dashboard.model_implementation import _current_record_view
    from clicomap.reporting.process_brief import proof_markup

    evaluate,regions = with_road_inventory
    original = evaluate(LINKED,evaluate(QUESTION+' 제외일: 2027-01-13.'))
    revised = evaluate('끝은 다음 해 2월 29일, 시작은 2027-11-01, 제외일은 없애줘.',original)
    assert revised['route']=='traffic_compliance' and not revised['clarification']
    result = revised['result']
    validate_result(result)
    assert [m['value'] for m in result['metrics']]==pytest.approx([365*(45/365+42/366)*p for p in (72,72,144)])
    current = _current_record_view(result,build(result),revised,regions)[0]
    markup = proof_markup(current)
    assert 'data-aligned' in markup and '45/365 + 42/366' in markup
    assert '실제 시행 87일' in markup and [row.label for row in current[2]]==[m['label'] for m in result['metrics']]


COMPOUND_TRAFFIC = '그럼 시작은 2027년 11월 1일, 끝은 다음 해 2월 29일, 제외일은 없애고 일 운영비는 25만원으로 바꿔줘.'
PARTIAL_TRAFFIC = '시작은 11월, 끝은 다음 해 2월, 제외일은 없애고 운영비는 25만원으로 바꿔줘.'
CANCEL_TRAFFIC_PERIOD = '기간 변경은 취소하고 일 운영비만 25만원으로 바꿔줘.'
DATE_AND_COST_REPLY = '1일이고, 일 운영비는 27만원으로 바꿔줘.'
DATES_AND_COST_REPLY = '1일요. 끝은 다음 해 2월 29일, 하루 운영비는 27만원이에요.'
DATES_BEFORE_ROLES = (
    '2027년 11월 1일 시작이고, 2028년 2월 29일 종료예요. 일 운영비는 27만원이에요.',
    '11월 1일 시행 시작이고, 다음 해 2월 29일 종료로 하고 일 운영비는 27만원이에요.',
    '2028-02-29 종료, 2027-11-01 시작, 제외일은 없애고 일 운영비는 27만원.',
)
CORRECTED_TRAFFIC_START = (
    '2027년 11월부터가 아니고 2027년 11월 1일 시작하고, 다음 해 2월 29일 종료. 제외일은 없애고 일 운영비 27만원.',
    '시작일은 2027-11-05 말고 2027-11-01로 바꿔줘. 다음 해 2월 29일 종료, 제외일은 없애고 일 운영비 27만원.',
    '11월 초 말고 2027년 11월 1일 시작, 다음 해 2월 29일 종료. 제외일은 없애고 일 운영비 27만원.',
)
CORRECTED_TRAFFIC_END = '종료일은 2027-02-14이 아니라 2027-02-12로 바꿔줘. 일 운영비 27만원.'


@pytest.mark.parametrize('wording',[COMPOUND_TRAFFIC,
    '이어서 종료는 이듬해 2월 29일, 시작일은 2027-11-01, 제외일은 없어. 일 운영비는 25만원으로 수정해줘.'])
def test_relative_end_and_costs_are_applied_as_one_verified_change(with_road_inventory,monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create,validate
    from clicomap.dashboard.model_implementation import _current_record_view
    from clicomap.reporting.process_brief import proof_markup

    evaluate,regions = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    queries = []

    def confirm(_instructions,payload,_schema,**_options):
        queries.append(payload)
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    final = evaluate(wording,previous,use_llm=True,config=object())
    assert not final['clarification'] and final['extraction']['interpreter']=='compatible_llm'
    assert len(queries)==1
    assert set(row['key'] for row in queries[0]['source_inputs'])=={'start','calendar_end','traffic_calendar','operating'}
    assert all(row['quote'] in wording for row in queries[0]['source_inputs'])
    assert final['history'][-1]['result']==previous['result']
    assert final['fields']['traffic_calendar']==dict(weekdays=list(range(5)),excluded=[])
    assert final['fields']['operating']==.25
    result = validate_result(final['result'])
    trace = validate(create(result,final['extraction']),result)
    assert (trace['window_edit']['start'],trace['window_edit']['end'],trace['window_edit']['days'])==('2027-11-01','2028-02-29',121)
    assert [m['value'] for m in result['metrics']]==pytest.approx([365*(45/365+42/366)*.2,27.01])
    first_view = _current_record_view(result,build(result),final,regions)[0]
    markup = proof_markup(first_view)
    assert 'data-aligned' in markup
    assert '365 × (45/365 + 42/366) × 20 ÷ 100' in markup
    assert '700 + 87 × (25 − 2)' in markup and '2,701 만원' in markup


def test_month_and_cost_drafts_survive_short_answers_and_history(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create,validate
    from clicomap.dashboard.conversation_history import snapshot

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    monkeypatch.setattr(provider,'request_json',lambda _i,p,_s,**k:{'input_ids':[row['id'] for row in p['source_inputs']]})
    settings = dict(use_llm=True,config=object())
    start = evaluate(PARTIAL_TRAFFIC,previous,**settings)
    assert start['result']==previous['result'] and start['fields']==previous['fields']
    assert '11월 며칠에 시작' in start['clarification']['prompt']
    start = snapshot(start,{},start['messages'])['state']
    end = evaluate('1일이요.',start,**settings)
    assert end['result']==previous['result'] and '2월 며칠에 종료' in end['clarification']['prompt']
    held = evaluate('30일이요.',end,**settings)
    assert held['result']==previous['result'] and held['traffic_calendar_pending_edit']==end['traffic_calendar_pending_edit']
    cost = evaluate('2월 29일이요.',held,**settings)
    assert cost['result']==previous['result'] and cost['fields']==previous['fields']
    assert '운영비가 시행하는 날 하루 기준인지' in cost['clarification']['prompt']
    final = evaluate('하루 기준이에요.',cost,**settings)
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['fields']['start']=='2027-11-01' and final['fields']['days']==121 and final['fields']['operating']==.25
    trace = validate(create(final['result'],final['extraction']),final['result'])
    assert trace['window_edit']['end']=='2028-02-29'
    assert [item['message'] for item in trace['steps']]==[PARTIAL_TRAFFIC,'1일이요.','2월 29일이요.','하루 기준이에요.']
    assert trace['rows'][-1]['계산전달값']=='2028-02-29'


@pytest.mark.parametrize('question',[CANCEL_TRAFFIC_PERIOD,'시행 기간은 그대로 두고 일 운영비만 25만원으로 바꿔줘.'])
def test_cancel_pending_period_applies_only_new_cost_before_calculation(with_road_inventory,monkeypatch,question):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation_models import MODELS
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    pending = evaluate(PARTIAL_TRAFFIC,previous)
    assert pending['traffic_calendar_pending_edit']['missing']==['start','calendar_end','operating']
    initial_engine = MODELS['comparison']
    handoffs = []
    verified = []

    def engine(fields,*args,**kwargs):
        assert verified, '원문 확인 전에 계산기로 전달했습니다.'
        handoffs.append(dict(fields))
        return initial_engine(fields,*args,**kwargs)

    monkeypatch.setitem(MODELS,'comparison',engine)
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    options = dict(use_llm=True,config=object())
    rejected = evaluate(question,pending,**options)
    assert rejected['result']==previous['result'] and not handoffs
    assert rejected['extraction']['interpreter']=='llm_rejected'

    def accept(_i,payload,_s,**_kwargs):
        verified.extend(payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    changed = evaluate(question,pending,**options)
    expected = {**previous['fields'],'operating':.25}
    assert changed['fields']==expected and not changed['clarification']
    assert handoffs and all(fields==expected for fields in handoffs)
    assert not changed.get('traffic_calendar_pending_edit')
    assert {row['key'] for row in verified}=={'operating'} and verified[0]['quote'] in question
    trace = validate(create(changed['result'],changed['extraction']),changed['result'])
    assert not trace.get('window_edit') and set(trace['ai_updates'])=={'operating'}


def test_cancel_only_interval_keeps_separately_supplied_exclusion_and_cost(with_road_inventory):
    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    pending = evaluate('시작은 11월, 끝은 다음 해 2월, 제외일은 2027-01-14, 일 운영비는 25만원으로 바꿔줘.',previous)
    held = evaluate('기간 변경은 취소하지 말고 25만원으로 계산해줘.',pending)
    assert held['result']==previous['result']
    changed = evaluate('기간 변경은 취소해줘.',pending)
    assert changed['fields']['start']==previous['fields']['start'] and changed['fields']['days']==previous['fields']['days']
    assert changed['fields']['traffic_calendar']['excluded']==['2027-01-14'] and changed['fields']['operating']==.25


@pytest.mark.parametrize('wording,needs_end',[(DATE_AND_COST_REPLY,True),(DATES_AND_COST_REPLY,False)])
def test_pending_date_and_named_edits_share_one_turn(with_road_inventory,monkeypatch,wording,needs_end):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    original = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    pending = evaluate(PARTIAL_TRAFFIC,original)
    seen = []

    def confirm(_i,payload,_s,**_kw):
        seen.append(payload['source_inputs'])
        return {'input_ids':[row['id'] for row in seen[-1]]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    held = evaluate('1일요. 시작일은 2027-11-05, 일 운영비는 27만원이에요.',pending,**options)
    assert held['result']==original['result'] and not seen
    assert held['traffic_calendar_pending_edit']==pending['traffic_calendar_pending_edit']
    assert '두 번' in held['messages'][-1]['content']
    result = evaluate(wording,pending,**options)
    keys = {'start','operating'} if needs_end else {'start','calendar_end','operating'}
    assert {row['key'] for row in seen[0]}==keys
    assert all(row['quote'] in wording for row in seen[0])
    assert {row['key'] for row in seen[0] if row.get('field_context')}=={'start'}
    if needs_end:
        assert result['result']==original['result'] and result['clarification']['prompt']=='2월 며칠에 종료하나요?'
        assert result['traffic_calendar_pending_edit']['fields']['operating']==.27
        result = evaluate('2월 29일이요.',result,**options)
        assert {row['key'] for row in seen[1]}=={'calendar_end'}
    assert result['clarification'] is None
    assert (result['fields']['start'],result['fields']['days'],result['fields']['operating'])==('2027-11-01',121,.27)
    trace = validate(create(result['result'],result['extraction']),result['result'])
    assert trace['window_edit']['end']=='2028-02-29'
    assert trace['input_fields']['operating']==.27


@pytest.mark.parametrize('wording',DATES_BEFORE_ROLES)
def test_dates_before_their_roles_keep_the_correct_inputs(with_road_inventory,monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    original = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    has_explicit_exclusions = '제외일' in wording
    previous = original if has_explicit_exclusions else evaluate(PARTIAL_TRAFFIC,original)
    verified = {}

    def confirm(_i,payload,_s,**_kw):
        verified.update({row['key']:row for row in payload['source_inputs']})
        assert all(row['quote'] in wording for row in verified.values())
        return {'input_ids':[row['id'] for row in verified.values()]}

    monkeypatch.setattr(provider,'request_json',confirm)
    changed = evaluate(wording,previous,use_llm=True,config=object())
    assert not changed['clarification']
    assert set(verified)==({'start','calendar_end','operating','traffic_calendar'} if has_explicit_exclusions
                           else {'start','calendar_end','operating'})
    assert '시작' in verified['start']['quote'] and '종료' in verified['calendar_end']['quote']
    assert changed['fields']['traffic_calendar']=={'weekdays':list(range(5)), 'excluded':[]}
    assert changed['fields']['operating']==.27 and changed['fields']['savings']==original['fields']['savings']
    trace = validate(create(changed['result'],changed['extraction']),changed['result'])
    assert (trace['window_edit']['start'],trace['window_edit']['end'],trace['window_edit']['days'])==('2027-11-01','2028-02-29',121)


def test_date_before_role_preserves_day_and_asks_only_for_missing_year(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    original = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    monkeypatch.setattr(provider,'request_json',lambda _i,p,_s,**kw:{'input_ids':[row['id'] for row in p['source_inputs']]})
    options = dict(config=object(),use_llm=True)
    held = evaluate('11월 1일 시작, 다음 해 2월 29일 종료, 제외일은 없애고 일 운영비 27만원.',original,**options)
    assert held['result']==original['result'] and held['clarification']['prompt']=='시작일 11월 1일은 몇 년인가요?'
    assert held['traffic_calendar_pending_edit']['missing']==['start']
    changed = evaluate('2027년이에요.',held,**options)
    assert not changed['clarification'] and changed['fields']['operating']==.27
    trace = validate(create(changed['result'],changed['extraction']),changed['result'])
    assert trace['window_edit']['start']=='2027-11-01' and trace['window_edit']['end']=='2028-02-29'
    assert trace['window_reply_source']['field_quote'].startswith('11월 1일 시작')


def test_retry_keeps_the_literal_source_in_the_portable_calendar_trace(with_road_inventory,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry, turn_extraction
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    original = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    draft = evaluate(PARTIAL_TRAFFIC,original)
    wording = DATES_BEFORE_ROLES[0]
    options = dict(config=object(),use_llm=True)

    def timeout(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',timeout)
    held = evaluate(wording,draft,**options)
    assert provider_retry(held)['question']==wording and held['result']==draft['result']
    assert held['traffic_calendar_pending_edit']==draft['traffic_calendar_pending_edit']
    monkeypatch.setattr(provider,'request_json',lambda _i,p,_s,**kw:{'input_ids':[row['id'] for row in p['source_inputs']]})
    finished = evaluate(PROVIDER_RETRY_ACTION,held,**options)
    extraction = turn_extraction(finished)
    assert extraction['interpreter']=='compatible_llm' and extraction['message']==wording
    assert finished['messages'][-2]['content']==PROVIDER_RETRY_ACTION
    result = finished['result']
    trace = validate(create(result,extraction),result)
    assert trace['message']==wording and trace['window_edit']['end']=='2028-02-29'

    legacy = {**extraction,'message':PROVIDER_RETRY_ACTION}
    legacy.pop('retry_action')
    assert validate(create(result,legacy),result)==trace


@pytest.mark.parametrize('wording',CORRECTED_TRAFFIC_START)
def test_corrected_start_keeps_other_named_values_and_binds_the_final_date(with_road_inventory,monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    rows = {}

    def select(_i,payload,_s,**_kw):
        rows.update({row['key']:row for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',select)
    changed = evaluate(wording,previous,use_llm=True,config=object())
    assert not changed['clarification'] and changed['fields']['operating']==.27
    assert set(rows)=={'start','calendar_end','traffic_calendar','operating'}
    assert rows['start']['value']=='2027-11-01' and rows['start']['quote'] in wording
    trace = validate(create(changed['result'],changed['extraction']),changed['result'])
    assert (trace['window_edit']['start'],trace['window_edit']['end'])==('2027-11-01','2028-02-29')
    assert changed['fields']['traffic_calendar']=={'weekdays':list(range(5)),'excluded':[]}


def test_corrected_end_can_be_used_without_respecifying_start(with_road_inventory):
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    changed = evaluate(CORRECTED_TRAFFIC_END,previous)
    assert changed['fields']['operating']==.27 and changed['fields']['traffic_calendar']==previous['fields']['traffic_calendar']
    trace = validate(create(changed['result'],changed['extraction']),changed['result'])
    assert (trace['window_edit']['start'],trace['window_edit']['end'])==('2027-01-11','2027-02-12')


@pytest.mark.parametrize('wording,piece',[
    ('시작일은 2027-01-10 말고 2027-01-20 종료로요. 일 운영비 27만원.','시작일인지 종료일인지'),
    ('종료일은 2027-02-14 말고 2027-02-12 또는 2027-02-13으로 바꿔줘.','종료일 후보가 여러 개'),
])
def test_a_correction_with_inconsistent_roles_or_multiple_choices_leaves_previous_inputs(with_road_inventory,monkeypatch,wording,piece):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation_models import MODELS

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))

    def unexpected(*args,**kwargs):
        pytest.fail('날짜를 확인하기 전에 입력을 전달했습니다.')

    monkeypatch.setattr(provider,'request_json',unexpected)
    monkeypatch.setitem(MODELS,'comparison',unexpected)
    held = evaluate(wording,previous,use_llm=True,config=object())
    assert piece in held['clarification']['prompt']
    assert held['fields']==previous['fields'] and held['result']==previous['result']


def test_cancelled_period_is_not_asked_again_while_cost_unit_needs_clarification(with_road_inventory):
    from clicomap.assistant.interpretation import create,validate

    evaluate,_ = with_road_inventory
    previous = evaluate(LONG_EFFECT,evaluate(QUESTION+' 제외일은 2027-01-13.'))
    pending = evaluate(PARTIAL_TRAFFIC,previous)
    cost = evaluate('기간 변경은 취소하고 운영비만 25만원으로 바꿔줘.',pending)
    assert cost['result']==previous['result'] and cost['traffic_calendar_pending_edit']['missing']==['operating']
    assert '하루 기준인지' in cost['clarification']['prompt']
    state = evaluate('하루 기준이에요.',cost)
    assert state['fields']=={**previous['fields'],'operating':.25} and not state['clarification']
    validate(create(state['result'],state['extraction']),state['result'])
