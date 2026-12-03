from math import exp

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build as record_for
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'46170','name':'전라남도 나주시'}, {'code':'46110','name':'전라남도 목포시'}]
INTRO = '전남 나주시입니다. 농촌 장작난로를 펠릿 보일러 또는 전기 난방기로 바꾸려 합니다. '
COST = INTRO+'가구당 연료비와 동네 야간 PM2.5를 함께 고려한 비교 범위를 잡아주세요.'
RETAIN = INTRO+'기존 난로를 추운 날만 계속 쓰면 감축에 어떤 영향이 있나요?'
COUNT = INTRO+'장작 구입량이 없고 난로 수만 있는 상태에서 실제 저감량을 확인할 수 있나요?'
INDOOR = INTRO+'집 안 노출 감소와 마을 전체 배출 감소를 별도로 보여주세요.'
WIRING = '전기 배선 증설비도 사업비에 포함해주세요.'
CAPEX = '가구당 전기 난방기 설치비 250만원, 별도 전기 배선 증설비 70만원.'
THERMAL = ('가구당 기준 장작 사용량 1200kg, 장작 순발열량 15MJ/kg, 장작난로 순발열량 기준 효율 70%. '
           '펠릿 보일러 순발열량 기준 효율 85%, 전기 난방 유효 COP 2.4. 국내 실험계수 적용, 주거용 펠릿 품질 하한 적용.')
PRICE = '장작 단가 200원/kg, 펠릿 단가 450원/kg, 추가 전력 유효단가 170원/kWh, 펠릿 보일러 보조전력 40kWh.'
OBS = '빛가람동 2024년 12월 야간 관측을 보여줘.'
COLD = '장작 보조 사용 일수 20일, 추운 날 하루 장작 가동시간 5시간, 추운 날 시간당 장작 투입량 1.5kg/시간.'
RATE = '가구당 기준 장작 가동시간 400시간, 장작 시간당 투입량 3kg/시간. 국내 실험계수 적용.'
ROOM = ('실내 체적 90m³, 동일한 실내 비교 시간 8시간, 공통 초기 실내 PM2.5 25µg/m³, 공통 외기 PM2.5 20µg/m³, '
        '공통 환기율 0.5회/시간, 공통 외기 입자 통과율 80%, 공통 입자 침착률 0.3회/시간, '
        '기준 실내 PM2.5 발생률 1800µg/시간, 대안 실내 PM2.5 발생률 180µg/시간.')
INDOOR_ALT = '실내 비교 대안은 전기 난방입니다.'


def walk(*turns,state=None,**options):
    for turn in turns:
        state=respond(state,turn,{'regions':REGIONS},today='2026-11-22',**options)
    return state


def work(state):
    return state['result']['document']['work']


def verify(state):
    result=state['result']
    validate_result(result)
    assert method_for(result)=='wood_heating'
    inputs,steps,outputs=record_for(result)
    assert inputs and len(steps)==len(outputs)==len(result['metrics'])
    return result,steps


def test_cost_and_wiring_independent_from_observed_city_nights():
    start=walk(COST,WIRING)
    assert start['fields']['include_wiring'] and work(start)['project']=={}
    state=walk(CAPEX,THERMAL,PRICE,state=start)
    assert work(state)['project']=={'electric':3_200_000}
    assert work(state)['heat']==3500
    assert work(state)['arms']['pellet']['mass']==pytest.approx(3500*3.6/(16.5*.85))
    z=work(state)['arms']['electric']
    assert z['power']==pytest.approx(3500/2.4) and z['savings']==pytest.approx(240000-3500/2.4*170)
    result,steps=verify(state)
    assert steps[0].expression=='2,500,000 + 700,000 = 3,200,000 원'
    assert '기준 가구당 유효 난방열' not in [m['label'] for m in result['metrics']]
    assert '목재제품 품질기준' in exports(result)['html']
    observed=walk(OBS,state=state)
    report,trace=verify(observed)
    assert trace[0].expression=='4,083 ÷ 223 = 18.309417 µg/m³'
    assert len(report['metrics'])==1 and report['metrics'][0]['value']==pytest.approx(4083/223)
    assert not any(i['label']=='가구당 기준 장작 사용량' for i in report['inputs'])
    assert '같은 난방열의 연료·비용·배출' not in report['tables']
    assert sum(i['결측 시간'] for i in report['tables']['빛가람동의 밤별 관측'])==17
    change=walk('전남 목포시로 바꿔 주세요.',state=observed)
    assert not change['fields'].get('observations') and work(change)['wood'] is None


def test_cold_retention_is_a_separate_activity_and_has_a_full_switch_comparator():
    pending=walk(RETAIN,THERMAL)
    assert work(pending)['retained'] is None and work(pending)['arms']=={}
    state=walk(COLD,state=pending)
    assert state['fields']['wood_kg']==1200 and 'feed' not in state['fields'] and 'base_hours' not in state['fields']
    assert work(state)['retained']==150
    assert work(state)['full']['electric']['site']==pytest.approx(4.992)
    assert work(state)['arms']['electric']['site']==pytest.approx(4.368)
    assert '전기 난방 가구당 현장 감축 감소 0.624kg' in state['result']['summary']
    verify(state)
    grid=walk('전력 소비단 PM2.5 배출계수 0.05g/kWh.',state=state)
    assert work(grid)['arms']['electric']['net']==pytest.approx(4.368-(3062.5/2.4)*.05/1000)
    assert work(grid)['arms']['pellet']['net'] is None
    with_aux=walk('펠릿 보일러 보조전력 40kWh.',state=grid)
    assert work(with_aux)['arms']['pellet']['grid']==pytest.approx(.002)
    assert work(with_aux)['full']['pellet']['grid'] is None
    invalid=walk('추운 날 남기는 장작 1500kg.',state=state)
    assert invalid['fields']==state['fields'] and '기준 사용량을 넘습니다' in invalid['clarification']['prompt']


def test_stove_count_is_not_used_as_fuel_or_adopters_and_activity_can_follow():
    state=walk(COUNT,'장작난로 수 80대.')
    assert work(state)['wood'] is None and not state['result']['metrics']
    assert state['fields']['stoves']==80 and 'households' not in state['fields']
    direct=walk('1.2톤이요.',state=state)
    assert direct['fields']['wood_kg']==1200 and 'households' not in direct['fields']
    modeled=walk(RATE,state=state)
    assert work(modeled)['wood']==1200 and work(modeled)['baseline']==pytest.approx(4.992)
    assert [m['label'] for m in modeled['result']['metrics']][:2]==['전기 난방 가구당 현장 PM2.5 감축','가구당 기준 장작량 환산']
    verify(modeled)
    assert '동일한 난방열' in modeled['clarification']['prompt']


def test_indoor_exponential_uses_only_explicit_room_data_and_keeps_village_separate():
    indoor = walk(INDOOR,INDOOR_ALT,ROOM)
    z=work(indoor)['indoor']
    expected=22.5*(1-(1-exp(-6.4))/6.4)
    assert z['reduction']==pytest.approx(expected) and z['integral']==pytest.approx(expected*8)
    assert work(indoor)['baseline'] is None
    state=walk(THERMAL,'동일 조건 적용 전환 가구 20가구.',state=indoor)
    result,_=verify(state)
    assert [m['unit'] for m in result['metrics']]==['µg/m³','kg','µg·h/m³']
    assert result['metrics'][1]['value']==pytest.approx(4.992*20)
    assert work(state)['indoor']==z and '실내 입자 동역학' in exports(result)['html']
    other=walk('실내 비교 대안을 펠릿 보일러로 바꿔 주세요.',state=state)
    assert other['fields']['indoor_alt']=='pellet' and work(other)['indoor'] is None
    assert '대안 실내 PM2.5 발생률' in other['clarification']['prompt']


def test_checklist_source_choice_and_provider_rejection_do_not_override_explicit_values(monkeypatch):
    start=walk(COST)
    form=checklist(start,REGIONS)
    edit=to_question(form,dict(experiment='적용',pellet_lhv_ref='적용'))
    current=walk(edit,state=start)
    fields={f.key:(v,s) for f,v,s in checklist(current,REGIONS)}
    assert fields['wood_factor'][0]==4.16 and '공개' in fields['wood_factor'][1]
    assert fields['pellet_lhv'][0]==16.5 and '공개' in fields['pellet_lhv'][1]

    def reject(prompt,payload,schema,**options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        raise provider.ProviderError('output_format')

    monkeypatch.setattr(provider,'request_json',reject)
    failed=walk('펠릿 순발열량 17MJ/kg.',state=current,use_llm=True,config=object())
    assert failed['extraction']['interpreter']=='llm_rejected' and failed['fields']==current['fields']


def test_missing_fuel_inputs_use_matching_published_bases_and_keep_user_overrides():
    base=walk(COST,'가구당 장작 사용량 1200kg, 장작 습량 기준 함수율 20%, 장작난로 순발열량 기준 효율 70%.')
    assert base['fields']['wood_lhv']==pytest.approx(14.5114)
    assert work(base)['heat']==pytest.approx(1200*14.5114*.7/3.6)
    rows=base['result']['tables']['숫자를 대입한 식']
    assert any('18.75 × (1 − 20%) − 0.02443 × 20 = 14.5114' in r['대입식'] for r in rows)
    assert '부록 5 식 및 부록 10 표 1 장작' in exports(base['result'])['html']

    menu=to_question(checklist(base,REGIONS),{'pellet_model_ref':'적용'})
    model=walk(menu,'주거용 펠릿 품질 하한 적용.',state=base)
    assert work(model)['project']['pellet']==5_407_000
    assert work(model)['arms']['pellet']['mass'] is None
    assert '총발열량(MJ/kg)' in model['clarification']['prompt']
    assert {f.key:s for f,_,s in checklist(model,REGIONS)}['pellet_capex'].startswith('공개 참고')
    measured=walk('펠릿 총발열량 18.8MJ/kg. 국내 공동 물질 계수 적용.',state=model)
    mass=work(base)['heat']*3.6/(18.8*.842)
    assert work(measured)['arms']['pellet']['mass']==pytest.approx(mass)
    table=measured['result']['tables']['물질별 현장 직접 배출 · 국내 시험 대용']
    assert {row['물질'] for row in table}=={'PM10','CO','NO','SO₂','TVOC','NH₃','BC'}
    assert table[4]['직접 감소(kg/가구)']==pytest.approx((1200*1.58-mass*13.67)/1000)
    assert any('18.8 × 84.2%' in row['대입식'] for row in measured['result']['tables']['숫자를 대입한 식'])
    assert not any(row['물질']=='NOx' for row in table)
    verify(measured)

    changed=walk('장작 습량 기준 함수율 25%.',state=measured)
    assert changed['fields']['wood_lhv']==pytest.approx(13.45175)
    measured_lhv=walk('장작 순발열량 15MJ/kg. 펠릿 보일러 설치비 520만원.',state=changed)
    kept=walk('K-2DE 등록 참고값 해제. 장작 습량 기준 함수율 30%.',state=measured_lhv)
    assert kept['fields']['wood_lhv']==15 and not kept['fields'].get('wood_lhv_ref')
    assert work(kept)['project']['pellet']==5_200_000 and work(kept)['arms']['pellet']['mass'] is None
    assert not kept['fields'].get('pellet_capex_ref')


def test_reference_price_and_fuel_activity_remain_separate():
    empty=walk(COST,'K-2DE 등록 보급가 적용. 국내 공동 물질 계수 적용.')
    assert work(empty)['project']['pellet']==5_407_000 and work(empty)['wood'] is None
    assert all(row['직접 감소(kg/가구)'] is None
               for row in empty['result']['tables']['물질별 현장 직접 배출 · 국내 시험 대용'])
    released=walk('K-2DE 등록 참고값은 적용하지 마세요.',state=empty)
    assert not work(released)['project']
    basis=walk(COST,'장작 건량 기준 함수율 20%.')
    assert 'wood_lhv' not in basis['fields']
    grade=walk('장작 A2 함수율 상한 적용.',state=basis)
    assert grade['fields']['wood_moisture_wet']==25 and grade['fields']['wood_lhv']==pytest.approx(13.45175)
    assert '공개 대용' in {f.key:s for f,_,s in checklist(grade,REGIONS)}['wood_moisture_wet']
    field=walk('장작 습량 기준 함수율 17%.',state=grade)
    field=walk('장작 A1 함수율 상한 적용.',state=field)
    assert field['fields']['wood_moisture_wet']==17 and not field['fields'].get('wood_grade')
