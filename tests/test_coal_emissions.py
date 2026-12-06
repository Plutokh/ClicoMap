import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.coal_emissions import PERIOD, STACK_BASIS, TOTAL_BASIS
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'51230','name':'강원특별자치도 삼척시'}, {'code':'51170','name':'강원특별자치도 동해시'}]
INTRO = '강원 삼척시입니다. 석탄 하역 시간과 발전소 굴뚝 운전 자료를 따로 볼 수 있습니다. '
COMPARISON = INTRO+'항만 하역을 줄이는 안과 발전 출력을 낮추는 안에서 저감되는 먼지 성분이 어떻게 다른가요?'
WIND = INTRO+'바람이 동풍인 날 하역을 멈추면 항만 인접 지역의 노출 효과가 달라지나요?'
OBSERVATIONS = INTRO+'한 달 관측으로 하역 중단 효과와 굴뚝 저감 효과를 나누려면 무엇을 더 봐야 하나요?'
METRIC = INTRO+'하역 먼지와 굴뚝 질량을 한 표로 제시할 때 공통 지표를 정해주세요.'
OPEN = ('가상 시설 노출 낙하 이송입니다. 하역 PM10, 기준 이송량은 하역 기준 이송량 10,000톤, 하역 대안 이송량 4,000톤. '
        '하역 지점 평균 풍속 2.2m/s, 석탄 수분 2%.')
STACK = ('굴뚝 PM10, 굴뚝 기준 농도 8mg/Sm³, 굴뚝 기준 유량 2,000Sm³/min, 굴뚝 기준 가동시간 10시간. '
         '굴뚝 대안 농도 5mg/Sm³, 굴뚝 대안 유량 100,000Sm³/h, 굴뚝 대안 가동시간 10시간.')
DIRECT = ('하역 PM10, 하역 기준 먼지 배출량 20kg, 하역 대안 먼지 배출량 3kg. '
          '굴뚝 총먼지, 굴뚝 기준 먼지 배출량 0.05톤, 굴뚝 대안 먼지 배출량 20kg.')


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)


def test_corpus_questions_reach_the_corresponding_record_and_followup():
    a = ask(COMPARISON)
    assert a['result']['kind']=='coal_emissions'
    assert a['pending_recheck']['keys']==['facility']
    assert '별도 사업장' in a['result']['summary']
    assert '집진기' in a['messages'][-1]['content']
    follow = ask('아파트 쪽으로 부는 날을 우선 보고 싶어요.',a)
    assert follow['fields']['intent']=='wind' and follow['pending_recheck']['keys']==['receptor_bearing']
    b = ask(WIND)
    assert b['fields']['wind_from']==90 and b['pending_recheck']['keys']==['receptor_bearing']
    c = ask(OBSERVATIONS)
    assert c['fields']['intent']=='observations' and '둘 다 유지' in c['result']['summary']
    d = ask(METRIC)
    assert d['fields']['intent']=='metric' and '같은 입경·평가기간' in d['result']['summary']
    for state in (a,follow,b,c,d):
        assert state['result']['document']['scope_pending']
        assert all(build(state['result']))
        assert method_for(state['result'])=='coal_emissions'


def test_open_handling_and_stack_use_distinct_formulas_and_one_comparison_basis():
    state = ask(OPEN,ask(COMPARISON))
    assert state['result']['metrics'][0]['value']==pytest.approx(3.36)
    assert '미세분 시험범위 확인' in state['result']['metrics'][0]['basis']
    state = ask(STACK,state)
    assert state['pending_recheck']['keys']==['stack_basis']
    state = ask(STACK_BASIS,state)
    assert state['pending_recheck']['keys']==['same_period']
    result = ask(PERIOD,state)['result']
    observed = {m['label']:m['value'] for m in result['metrics']}
    assert observed==pytest.approx({'하역 PM10 배출 변화':3.36,'굴뚝 PM10 배출 변화':4.6,'하역−굴뚝 PM10 감축 차이':-1.24})
    applied,equations,outputs = build(result)
    assert any('2,000Sm³/min × 60 → 120,000Sm³/h' in row.expression for row in applied)
    assert any('(8 × 120,000 × 10 − 5 × 100,000 × 10) ÷ 1,000,000 = 4.6 kg'==row.expression for row in equations)
    assert any('− 4.6 = -1.24 kg' in row.expression for row in equations)
    assert len(outputs)==3 and validate_result(json.loads(exports(result)['json']))==result
    assert 'AP-42' in exports(result)['html']


def test_enclosed_terminal_does_not_borrow_an_open_transfer_factor_or_compare_sizes():
    state = ask('삼척블루파워입니다.',ask(COMPARISON))
    state = ask(OPEN.replace('가상 시설 ','').replace('노출 낙하 이송','밀폐 하역'),state)
    assert not state['result']['metrics'] and 'handling_before_mass' in state['pending_recheck']['keys']
    result = ask(DIRECT,state)['result']
    assert [m['value'] for m in result['metrics']]==[17,30]
    assert '입경이 달라' in result['summary'] and '삼척블루파워' in exports(result)['html']
    moved = ask('강원 동해시입니다.',state)
    assert 'facility' not in moved['fields'] and not moved['result']['metrics']


def test_wind_is_a_direction_screen_not_an_exposure_calculation():
    state = ask(WIND)
    down = ask('아파트는 하역장 기준 서쪽이에요.',state)
    assert down['result']['metrics'][0]['value']==0
    assert '하풍 검토 구간' in down['result']['metrics'][0]['basis']
    assert '점 농도' not in down['result']['metrics'][0]['label']
    assert (build(down['result'])[1][0].expression
            =='각도차 [(90 + 180) mod 360, 270] = 0 도')
    outside = ask('주거지 방위 0도로 바꿔주세요.',down)
    assert outside['result']['metrics'][0]['value']==90 and '구간 밖' in outside['result']['summary']
    calm = ask('주거지 검토 시간의 풍속 0m/s입니다.',outside)
    assert not calm['result']['metrics'] and '풍속이 0' in calm['clarification']['prompt']
    wrong = ask('굴뚝 기준 주거지 방위 90도입니다.',outside)
    assert wrong['result']==outside['result'] and '하역장에서 주거지' in wrong['clarification']['prompt']


def test_scope_requires_supported_moisture_and_stack_basis():
    state = ask(OPEN.replace('석탄 수분 2%','석탄 수분 6%'),ask(COMPARISON))
    assert not state['result']['metrics'] and '시험범위를 벗어' in state['clarification']['prompt']
    state = ask(STACK.replace('100,000Sm³/h','100,000Nm³/h'),state)
    issue = ask(STACK_BASIS,state)
    assert issue['result']==state['result'] and '체적 기준' in issue['clarification']['prompt']


def test_structured_scope_and_provider_rejection_preserve_exact_inputs(monkeypatch):
    preferred = ask(COMPARISON)
    typed = to_question(checklist(preferred,REGIONS),{'facility':'blue'})
    assert ask(typed,preferred)['fields']['facility']=='blue'

    def request(_,payload,schema,**options):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',request)
    state = ask(WIND,use_llm=True,config=object())
    good = ask('주거지 방위 270도입니다.',state,use_llm=True,config=object())
    assert good['result']['metrics'][0]['value']==0
    assert good['extraction']['interpreter']=='compatible_llm'

    def bad(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',bad)
    rejected = ask('바람이 불어오는 방위 230도입니다.',good,use_llm=True,config=object())
    assert rejected['fields']==good['fields'] and rejected['result']==good['result']
    assert rejected['extraction']['interpreter']=='llm_rejected'


def test_stack_hours_edit_preserves_measurement_basis_and_can_withdraw_it():
    state = ask(STACK_BASIS,ask(STACK,ask(OPEN,ask(COMPARISON))))
    shorter = ask('굴뚝 대안 가동시간 8시간으로 바꿔줘.',state)
    assert shorter['fields']['stack_basis'] is True
    assert shorter['result']['metrics'][1]['value']==pytest.approx(5.6)
    changed = ask('굴뚝 농도와 유량 기준이 다릅니다.',shorter)
    assert changed['pending_recheck']['keys']==['stack_basis']
    assert len(changed['result']['metrics'])==1
    mixed = ask(STACK.replace('8mg/Sm³','8mg/Sm³(산소보정 후)').replace('2,000Sm³/min','2,000Sm³/min(산소보정 전)'),ask(OPEN,ask(COMPARISON)))
    blocked = ask(STACK_BASIS,mixed)
    assert '산소보정 전 값과 보정 후 값' in blocked['clarification']['prompt']
    assert len(blocked['result']['metrics'])==1


def test_total_dust_ranking_requires_same_collection_and_reporting_scope():
    paired = ask(DIRECT.replace('하역 PM10','하역 총먼지'),ask(COMPARISON))
    same_period = ask(PERIOD,paired)
    assert same_period['pending_recheck']['keys']==['same_total']
    assert len(same_period['result']['metrics'])==2
    same_total = ask(TOTAL_BASIS,same_period)
    assert same_total['result']['metrics'][-1]['value']==-13
    assert '굴뚝 감축량이 13kg 더 큽니다' in same_total['result']['summary']


def test_published_stack_history_applies_only_to_matching_plant_and_period():
    q = '삼척빛드림본부 2024년 12월과 2025년 12월 굴뚝 배출 실적을 비교해줘.'
    s = ask(q)
    result = s['result']
    assert {m['label']:m['value'] for m in result['metrics'] if '실적 차이' in m['label']}=={
        '총먼지 실적 차이':-2155,'NOx 실적 차이':-2554,'SOx 실적 차이':7118}
    assert len(result['tables']['공표 호기·월 원장'])==8
    assert method_for(result)=='stack_history'
    assert build(result)[1][2].expression=='3,382 − 5,537 = -2,155 kg'
    assert '71' in exports(result)['html'] and validate_result(json.loads(exports(result)['json']))==result
    ambiguous = ask('11월로 바꿔줘.',s)
    assert ambiguous['result']==result
    assert '비교 기간 중 어느 쪽' in ask('2025년 11월로 바꿔줘.',s)['clarification']['prompt']
    revised = ask('비교 기간 2025년 11월로 바꿔줘.',s)
    assert revised['fields']['history_compare']=='2025-11' and revised['fields']['history_base']=='2024-12'
    mismatch = ask(q.replace('2025년 12월','2025년'))
    assert not mismatch['result']['metrics'] and mismatch['pending_recheck']['keys']==['history_compare']
    assert not ask(q.replace('삼척빛드림본부','삼척블루파워'))['result']['metrics']
    assert not ask(q.replace('2024년 12월','2017년 7월'))['result']['metrics']
    assert not ask(q.replace('배출 실적','배출 실적 PM2.5'))['result']['metrics']


def test_published_stack_history_scenario_separates_assumptions_and_ambiguous_zeros():
    q = '하동빛드림본부 2025년 공개 굴뚝 배출 실적 기준으로 총먼지 순감축률 10%면 몇 kg이야?'
    s = ask(q)
    assert [m['value'] for m in s['result']['metrics']]==[173541,17354.1]
    assert build(s['result'])[1][-1].expression=='173,541 × 10 ÷ 100 = 17,354.1 kg'
    changed = ask('순감축률 5%로 바꿔줘.',s)
    assert [m['value'] for m in changed['result']['metrics']]==[173541,8677.05]
    actual_only = ask('실적만 보여줘.',changed)
    assert [m['value'] for m in actual_only['result']['metrics']]==[173541]
    other = ask('남제주빛드림본부(기력) 2025년 공개 굴뚝 배출 실적을 보여줘.')
    assert [m['value'] for m in other['result']['metrics']]==[12101,65414,65058]
    uncertain = ask(q.replace('하동빛드림본부 2025년','삼척빛드림본부 2025년 2월').replace('총먼지','NOx'))
    assert len(uncertain['result']['metrics'])==1
    assert '사유 미확인 0 1행' in uncertain['result']['metrics'][0]['basis']
    assert '시나리오 기준량을 보류' in uncertain['result']['summary']
    draft = ask('삼척빛드림본부 굴뚝 배출 실적 보여줘.')
    typed = to_question(checklist(draft,REGIONS),{'history_base':'2025년 12월'})
    assert ask(typed,draft)['result']['metrics'][0]['value']==3382


def test_public_generation_intensity_matches_facility_year_and_never_spreads_an_annual_value():
    state = ask('삼척빛드림본부 2024년과 2025년 굴뚝 배출 실적에서 총먼지를 발전량당으로 비교해줘.')
    result = state['result']
    by_label = {m['label']: m['value'] for m in result['metrics']}
    assert by_label['2024년 총먼지 배출 원단위']==pytest.approx(43802/3176)
    assert by_label['2025년 총먼지 배출 원단위']==pytest.approx(45785/3988)
    applied,formulas,outputs = build(result)
    assert '3,988GWh' in applied[2].expression
    assert '45,785 ÷ 3,988' in formulas[1].expression and 'kg/GWh' in outputs[0].expression
    assert '사업보고서' in exports(result)['html'] and validate_result(json.loads(exports(result)['json']))==result
    month = ask('삼척빛드림본부 2025년 12월 굴뚝 배출 실적에서 총먼지를 발전량으로 나눠줘.')
    assert month['result']['metrics'][0]['value']==3382
    assert '같은 시설의 연간 발전량' in month['result']['summary']
    assert not month['result']['document'].get('history_production')
    unsupported = ask('이산화질소로 봐줘.',state)
    assert not unsupported['result']['metrics'] and 'NO₂' in unsupported['clarification']['prompt']
    exposure = ask('삼척시에서 석탄 하역 먼지하고 굴뚝 배출 중 주민 민원에 더 관련 있는 쪽을 볼 수 있나요?')
    assert exposure['fields']['intent']=='observations' and not exposure['result']['metrics']
