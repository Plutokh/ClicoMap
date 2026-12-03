import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.data_access.household_gas_tariffs import load_household_gas_tariffs
from clicomap.reporting.calculation_record import build as trace
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'43150','name':'충청북도 제천시'}, {'code':'43130','name':'충청북도 충주시'}]
INTRO = '충북 제천시입니다. 도심 다세대 주택에서 도시가스 연결과 개별 단열을 함께 검토합니다. '
COST = INTRO+'공동 가스 배관 설치와 40가구 단열의 고정비와 반복비를 비교해주세요.'
SPLIT = INTRO+'연결 대상이 40가구에서 28가구로 줄어들면 한 가구 비용이 얼마나 달라져요?'
VACANCY = INTRO+'난방 수요가 낮은 빈집을 설치 대상과 기준량에서 구분할 수 있나요?'
SUPPORT = INTRO+'시 지원과 입주자 자부담, 연료비 절감을 각각 보고 싶어요.'
PIPE = '공용 배관 고정비 8400만원.'
QUOTE = '공용 배관 고정비 8400만원, 가구당 가스 인입 개별 공사비 90만원.'
HEAT = '거주 가구당 연간 유효 난방열 6000kWh/년, 빈집 가구당 연간 유효 난방열 500kWh/년, 단열 후 난방열 감소율 20%.'
COUNT = '신규 연결 가구 40가구, 단열 시공 가구 40가구.'
OWNERS = '단열 대상 중 공실 8가구.'


def walk(*questions,state=None,**options):
    data={'regions':REGIONS,'household_gas_tariffs':load_household_gas_tariffs()}
    for question in questions:
        state=respond(state,question,data,today='2026-11-22',**options)
    return state


def check(state):
    result=validate_result(state['result'])
    assert method_for(result)=='gas_connection'
    inputs, steps, outputs=trace(result)
    assert inputs and len(steps)==len(outputs)
    if result['metrics']:
        assert len(steps)==len(result['metrics'])
        assert all(step.expression.endswith(out.expression) for step,out in zip(steps,outputs,strict=True))
    return result['document']['work'],steps


def test_fixed_and_recurring_costs_keep_buildings_out_of_the_divisor():
    state=walk(COST,'건물 두 동은 기존 가스 연결이 되어 있습니다.')
    assert state['fields']['connected_buildings']==2 and state['fields']['insulated']==40
    assert state['clarification']['field']=='homes' and not state['result']['metrics']
    state=walk('28가구요.',QUOTE,'가구당 단열 공사비 180만원.',
               '공용 배관 연간 유지관리비 60만원, 가구당 단열 연간 유지관리비 2만원.',state=state)
    work,steps=check(state)
    assert work['connection']==109_200_000 and work['insulation']==72_000_000 and work['ins_opex']==800_000
    assert steps[2].expression=='40 × 20,000 − 600,000 = 200,000 원/년'
    assert not state['clarification']


def test_cost_redistribution_requires_a_shared_route_or_new_quote():
    original=walk(SPLIT,PIPE)
    assert original['fields']['homes']==40 and original['fields']['revised_homes']==28
    assert check(original)[0]['alt_split'] is None
    state=walk('같은 배관 구간 유지.',state=original)
    work,steps=check(state)
    assert work['split']==2_100_000 and work['alt_split']==3_000_000
    assert steps[2].expression=='3,000,000 − 2,100,000 = 900,000 원/가구'
    requoted=walk('변경안 공용 배관 고정비 7000만원.',state=state)
    assert check(requoted)[1][2].expression=='2,500,000 − 2,100,000 = 400,000 원/가구'
    revised=walk('35가구로 다시 계산해줘.',state=requoted)
    assert revised['fields']['homes']==40 and revised['fields']['revised_homes']==35
    assert check(revised)[0]['alt_split']==2_000_000
    same=walk('배관은 그대로 유지.',state=revised)
    assert check(same)[0]['alt_split']==2_400_000 and 'revised_shared' not in same['fields']


def test_contextual_quote_edits_and_clear_recalculate_only_confirmed_inputs(monkeypatch):
    state=walk(SPLIT,PIPE,'같은 배관 구간 유지.','변경안 공용 배관 고정비 7000만원.')
    def decide(prompt,payload,schema,**options):
        assert all(r['quote'] in payload['question'] for r in payload['source_inputs'])
        return {'input_ids':[r['id'] for r in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',decide)
    halved=walk('그거 절반으로 줄여줘.',state=state,use_llm=True,config=object())
    assert halved['interpreter']=='compatible_llm' and check(halved)[0]['alt_split']==1_250_000
    assert halved['fields']['shared']==84_000_000 and halved['fields']['revised_shared']==35_000_000
    cleared=walk('변경안 공용 배관 고정비 빼고 계산해줘.',state=halved,use_llm=True,config=object())
    assert cleared['interpreter']=='compatible_llm' and check(cleared)[0]['alt_split'] is None
    assert cleared['clarification']['field']=='revised_shared'

    def reject(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',reject)
    failed=walk('그거 절반으로 줄여줘.',state=state,use_llm=True,config=object())
    assert failed['interpreter']=='llm_rejected' and failed['result']==state['result'] and failed['fields']==state['fields']


def test_vacancy_can_be_insulated_without_assuming_zero_heating():
    state=walk(VACANCY,'단열 시공 가구 40가구, 단열 대상 중 공실 8가구.',
               '거주 가구당 연간 유효 난방열 6000kWh/년.')
    assert state['clarification']['field']=='vacant_heat' and check(state)[0]['heat'] is None
    result=walk('500kWh/년이요.','단열 후 난방열 감소율 20%.',state=state)
    work,steps=check(result)
    assert work['heat']==196000 and work['reduced']==39200
    assert steps[1].expression=='32 × 6,000 + 8 × 500 = 196,000 kWh/년'
    zero=walk('빈집 가구당 연간 유효 난방열 0kWh/년.',state=result)
    assert check(zero)[0]['heat']==192000 and zero['fields']['insulated']==40


def test_support_cap_payment_and_fuel_cost_are_independently_reproducible(monkeypatch):
    start=walk(SUPPORT,COUNT,QUOTE,'제천 조례 상한 적용. 조례 적용 가정 가구 수 30가구, 적격 가구당 추가 시설분담금 200만원.')
    base=check(start)[0]
    assert base['ceiling']==30_000_000 and base['house_min']==90_000_000 and base['house'] is None
    funded=walk('가스 연결 확정 시 지원 총액 2400만원.',OWNERS,HEAT,
                '기존 난방 효율 80%, 기존 난방 연료 사용량 단가 145원/kWh.',state=start)
    assert check(funded)[0]['gas'] is None and funded['clarification']['field']=='same_homes'
    form=checklist(funded,REGIONS)
    question=to_question(form,{'same_homes':'적용','gas_eta':92,'use_gas_rate':'적용'})

    def approved(prompt,payload,schema,**options):
        assert all(r['quote'] in payload['question'] for r in payload['source_inputs'])
        return {'input_ids':[r['id'] for r in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approved)
    current=walk(question,state=funded,use_llm=True,config=object())
    work,steps=check(current)
    assert current['interpreter']=='compatible_llm' and work['house']==96_000_000 and work['house_min'] is None
    assert work['gas']==pytest.approx(196000*3.6*23.2208/.92)
    assert work['both']==pytest.approx((196000-39200)*3.6*23.2208/.92)
    assert '23.2208' in steps[2].expression and '공급 검토' in exports(current['result'])['html']
    assert '공개 참고' in {f.key:s for f,_,s in checklist(current,REGIONS)}['gas_price']
    manual=walk('가스 연료 사용량 단가 25원/MJ.',state=current)
    assert 'gas_reference' not in manual['fields'] and check(manual)[0]['both']>work['both']
    with pytest.raises(ValueError,match='일치'):
        validate_result({**manual['result'],'summary':'다른 값'})
