import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build


RESOURCES = {'regions':[{'code':'46130','name':'전라남도 여수시'},{'code':'46230','name':'전라남도 광양시'}]}
INTRO = '전남 여수시입니다. 유조선이 부두에 평균 14시간 머무는데 전력 접속 준비에 2시간 걸립니다. '
COST = INTRO+'예인선 전동화와 유조선 육상전력 중 처음 3년 비용을 비교해 주세요.'
DELAY = INTRO+'접속 준비가 1시간으로 줄면 감축량이 얼마나 늘 수 있나요?'
REFERENCE = INTRO+'선박별 연료 사용이 공개되지 않을 때 접안 종류별 대용값을 쓰는 범위를 알려주세요.'
CAPACITY = INTRO+'비용 한도에서 유지보수까지 가능한 선석 수와 누락 자료를 보고 싶어요.'
CALLS = '연간 120회는 해당 부두 한 곳의 횟수예요.'
EFFECT = ('해제시간 1시간, 대체 전기부하 450kW, 선내 전기 생산 NOx 계수 8g/kWh, '
          '소비단 전력 NOx 계수 1.5kg/MWh, 연간 육상전력 이용 횟수 90회입니다.')
COST_INPUT = ('항만 운영자 부담 기준입니다. 가격 기준 2026년. 육상전력 초기비 5억원, 육상전력 연간 순운영비 7천만원, '
              '예인선 전동화 초기비 8억원, 예인선 전동화 연간 순운영비 4천만원입니다.')
CAPACITY_INPUT = ('공공 지출 기준. 평가기간 3년, 가격 기준 2026년, 총예산 10억원, 공통비 합계 1억원, '
                  '선석당 설치비 2억원, 선석당 연간 유지비 3천만원, 적격 선석 10곳입니다.')


def ask(text,state=None,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-22',**kwargs)


def test_ulsan_usage_uses_exact_annual_activity_and_reports_mismatched_total():
    first = ask('울산항 매암부두에서 육상전력 이용 실적 알려줘')
    assert first['pending_recheck']['keys']==['use_year']
    observed = ask('2023년이요',first)
    assert observed['result']['metrics'][0]['value']==727_000
    assert '727 × 1,000 = 727,000kWh' in build(observed['result'])[1][0].expression
    saved = exports(observed['result'])
    assert '울산항만공사' in saved['html']
    assert validate_result(json.loads(saved['json']))==observed['result']
    total = ask('같은 해 울산항 전체는?',observed)
    assert total['fields']['use_year']==2023
    usage = total['result']['document']['results']['usage']
    assert usage['affected'] and usage['kwh']==1_732_000 and usage['row_sum_kwh']==1_752_000
    assert '1,752,000 − 1,732,000 = 20,000kWh' in build(total['result'])[1][1].expression
    missing = ask('일반부두는 2018년 어떤가요?',total)
    assert not missing['result']['metrics'] and missing['result']['document']['scope_pending']
    future = ask('2025년은?',observed)
    assert '2025년' in future['result']['summary'] and not future['result']['metrics']
    month = ask('2023년 1월만 알려줘',observed)
    assert '부두별 연간 총사용량' in month['clarification']['prompt']


def test_cost_holds_for_shared_boundary_then_keeps_each_annual_cost():
    first = ask(COST)
    assert first['route']=='shore_berth' and first['fields']['years']==3
    assert first['pending_recheck']['keys']==['perspective']
    annual = ask(CALLS,first)
    assert annual['fields']['berth_calls']==120 and 'amp_calls' not in annual['fields']
    assert '120 회' in build(annual['result'])[0][0].expression
    assert annual['result']['document']['results']=={'timing':{'mode':'upper_bound','before':12}}
    checked = ask(COST_INPUT,annual)['result']
    assert checked['document']['results']['cost']==dict(shore=710_000_000,tug=920_000_000,difference=-210_000_000)
    assert '예인선은 항만 운항 서비스' in checked['summary']
    inputs,equations,outputs = build(checked)
    assert '3 년' in inputs[1].expression and '2026 년' in inputs[1].expression
    assert equations[0].expression=='500,000,000 + 3 × 70,000,000 = 710,000,000 원'
    assert [value.expression for value in outputs]==['710,000,000 원','920,000,000 원','-210,000,000 원']
    saved = exports(checked)
    assert '2026-48호' in saved['html'] and '운영·관리 공고' in saved['html']
    validate_result(json.loads(saved['json']))


def test_change_of_payer_or_price_basis_requires_new_cost_values():
    full = ask(COST_INPUT,ask(COST))
    changed = ask('공공 지출 기준으로 바꿔줘.',full)
    assert changed['fields']['perspective']=='public' and changed['fields']['years']==3
    assert 'cost' not in changed['result']['document']['results']
    assert changed['history'][-1]['result']==full['result']
    changed = ask('가격 기준 2027년으로 바꿔줘.',full)
    assert changed['fields']['price_year']==2027 and 'shore_initial' not in changed['fields']


def test_prepare_time_uses_truncated_windows_and_independent_annual_eligible_visits():
    first = ask(DELAY)
    assert first['fields']['setup']==2 and first['fields']['alternative']==1
    assert first['pending_recheck']['keys']==['release']
    assert first['result']['document']['results']=={'timing':dict(mode='upper_bound',before=12,after=13,difference=1)}
    annual = ask(CALLS,first)
    result = ask(EFFECT,annual)
    calculations = result['result']['document']['results']
    assert calculations['timing']==dict(mode='scenario',before=11,after=12,difference=1)
    assert calculations['effect']==pytest.approx(dict(energy=450,onsite=3.6,grid=.675,net=2.925))
    assert calculations['annual']==pytest.approx(dict(energy=40_500,onsite=324,grid=60.75,net=263.25))
    _,equations,outputs = build(result['result'])
    assert 'max(0, 14 − 2 − 1) = 11' in equations[0].expression
    assert any('450 × (8 − 1.5) ÷ 1,000 = 2.925' in row.expression for row in equations)
    assert any(row.expression=='263.25 kg/년' for row in outputs)
    edit = ask('개선 후 접속 준비시간 1.5시간으로 바꿔줘.',result)
    assert edit['fields']['setup']==2 and edit['fields']['amp_calls']==90
    assert edit['result']['document']['results']['annual']['net']==pytest.approx(131.625)
    blocked = ask('해제시간 13시간입니다.',result)
    assert blocked['result']['document']['results']['annual']['net']==0
    refused = ask('연간 육상전력 이용 횟수 121회.',result)
    assert refused['result']==result['result'] and '전체 접안 횟수 이하' in refused['clarification']['prompt']


@pytest.mark.parametrize('statement',[
    '기준 실제 연결시간 9시간, 개선 후 실제 연결시간 11시간입니다.',
    '기존에는 실제 9시간 연결했고 개선 후에는 실제 11시간 연결했습니다.',
])
def test_measured_connection_uses_user_hours_without_repeated_deductions(statement):
    scenario = ask(EFFECT,ask(CALLS,ask(DELAY)))
    measured = ask(statement,scenario)
    report = measured['result']
    assert report['document']['results']['timing']==dict(mode='measured',before=9,after=11,difference=2)
    assert report['document']['results']['annual']==pytest.approx(dict(energy=81_000,onsite=648,grid=121.5,net=526.5))
    assert measured['fields']['release']==1 and measured['fields']['amp_calls']==90
    assert measured['history'][-1]['result']==scenario['result']
    inputs,equations,outputs = build(report)
    assert inputs[0].label=='사용자 제공 실제 시간' and '9 시간/회' in inputs[0].expression
    assert equations[0].expression=='11 − 9 = 2 시간/회'
    assert any(row.expression=='526.5 kg/년' for row in outputs)
    validate_result(json.loads(exports(report)['json']))


def test_one_measured_side_prompts_for_the_other_and_accepts_a_short_reply_or_form():
    scenario = ask(EFFECT,ask(DELAY))
    partial = ask('기준 실제 연결시간은 9시간입니다.',scenario)
    assert partial['pending_recheck']['keys']==['after_connected']
    assert partial['result']['document']['results']=={'timing':dict(mode='measured',before=9)}
    chosen = ask('10시간 30분이에요.',partial)
    assert chosen['fields']['after_connected']==10.5
    assert chosen['result']['document']['results']['annual']['net']==pytest.approx(394.875)
    rows = checklist(partial,RESOURCES['regions'])
    via_form = ask(to_question(rows,{'after_connected':10.5}),partial)
    assert via_form['result']['metrics']==chosen['result']['metrics']
    invalid = ask('개선 후 실제 연결시간 15시간입니다.',chosen)
    assert invalid['result']==chosen['result'] and '평균 접안시간 이하' in invalid['clarification']['prompt']


def test_minutes_and_counterfactual_return_to_preparation_model():
    scenario = ask(EFFECT,ask(CALLS,ask(DELAY)))
    measured = ask('기준 실제 연결시간 9시간, 개선 후 실제 연결시간 11시간입니다.',scenario)
    original = ask('실제 연결시간 대신 준비시간 시나리오로 다시 계산해줘.',measured)
    assert original['result']['metrics']==scenario['result']['metrics']
    altered = ask('준비를 45분으로 줄이면 감축량이 얼마나 달라져?',measured)
    assert altered['fields']['alternative']==.75
    assert not {'before_connected','after_connected'}&altered['fields'].keys()
    assert altered['result']['document']['results']['annual']['net']==pytest.approx(329.0625)
    equations = build(altered['result'])[1]
    assert 'max(0, 14 − 0.75 − 1) = 12.25' in equations[0].expression


def test_reference_scope_has_operating_mode_and_tanker_boiler_boundary():
    found = ask(REFERENCE)
    assert not found['clarification'] and found['fields']['intent']=='reference'
    output = found['result']
    assert '연료·엔진 형식·부하 구간' in output['summary'] and '증기구동식' in output['summary']
    assert not {'effect','annual'}&output['document']['results'].keys()
    assert 'P1016C86.TXT' in exports(output)['html']


def test_capacity_charges_shared_cost_first_and_keeps_integer_and_eligibility_limits():
    opened = ask(CAPACITY)
    assert 'capacity' not in opened['result']['document']['results']
    complete = ask(CAPACITY_INPUT,opened)
    assert complete['result']['document']['results']['capacity']==dict(per_berth=290_000_000,count=3,spent=970_000_000)
    _,equations,outputs = build(complete['result'])
    assert '⌊(1,000,000,000 − 100,000,000) ÷ 290,000,000⌋' in equations[1].expression
    assert any(row.expression=='3 곳' for row in outputs)
    capped = ask('적격 선석 2곳입니다.',complete)
    assert capped['result']['document']['results']['capacity']['count']==2
    too_low = ask('총예산 5천만원입니다.',capped)
    assert too_low['result']['document']['results']['capacity']==dict(per_berth=290_000_000,count=0,spent=None)
    wrong = ask('연간 예산 4억원입니다.',complete)
    assert wrong['result']==complete['result'] and '연간이나 월간 금액과 구분' in wrong['clarification']['prompt']
    free = ask(CAPACITY_INPUT.replace('2억원','0원').replace('3천만원','0원').replace(', 적격 선석 10곳',''),opened)
    assert free['pending_recheck']['keys']==['eligible']
    assert free['result']['document']['results']['capacity']['count'] is None


def test_structured_recheck_changes_the_same_fields_and_failed_ai_preserves_snapshot(monkeypatch):
    def choose(instructions,payload,schema,**options):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    config = dict(use_llm=True,config=object())
    monkeypatch.setattr(provider,'request_json',choose)
    start = ask(DELAY,**config)
    assert start['extraction']['applied_fields']['alternative']==1
    rows = checklist(start,RESOURCES['regions'])
    fields = dict(release=1,displaced_kw=450,ship_factor=8,grid_factor=1.5,amp_calls=90)
    ready = ask(to_question(rows,fields),start,**config)
    assert ready['extraction']['applied_fields']==fields
    assert ready['result']['document']['results']['annual']['net']==pytest.approx(263.25)
    def fail(*args,**kwargs):
        raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',fail)
    rejected = ask('해제시간 2시간으로 바꿔 주세요.',ready,**config)
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['fields']==ready['fields'] and rejected['result']==ready['result']
