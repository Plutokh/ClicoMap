from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


RESOURCES={'regions':[{'name':'전라북도 전주시완산구','code':'45111'},
                      {'name':'전라북도 전주시덕진구','code':'45113'}]}
PREFIX='전북 전주시입니다. 노면 청소와 저공해차 지원을 같은 5년 경제성 표에 넣으려 합니다. '
OPEN=PREFIX+'서로 다른 저감 지표를 가진 사업을 비용 대비 성과로 비교하는 방법이 있나요?'
SCOPE='지자체 부담만 먼저 보고 싶어요.'
COST=('2026년 불변가격, 실질 할인율 0%. 노면 청소 초기 지출 500만원, 연간 지출 300만원. '
      '저공해차 지원 초기 지출 400만원, 연간 지출 200만원.')
MASS='직접 배출을 우선하세요. 노면 청소 연간 직접 PM10 감축 200kg, 저공해차 지원 기간 누적 NOx 감축 0.5톤.'
EXPOSURE=PREFIX+'직접 PM10이 아니라 주민 노출을 우선하면 계산할 자료가 달라지나요?'
EXPOSURE_INPUT=('노면 청소 PM2.5 연평균 노출 농도 감소 0.3µg/m³, 평가 인구 1만명. '
                '저공해차 지원 PM2.5 연평균 노출 농도 감소 0.5µg/m³, 평가 인구 1만명.')
AGREE='같은 기준선과 평가 경계로 비교해 주세요.'
DENY='같은 기준선과 평가 경계가 아닙니다.'
TRANSFER=PREFIX+'다른 시의 효과 단가를 적용할 때 어느 부분을 검증해야 하나요?'
UNKNOWN='자료가 없는 편익을 0으로 채우지 말고 표시해주세요.'
ZERO='저공해차 지원 편익 현재가치 0원.'


def send(state,text,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-18',**kwargs)


def run(*turns,**kwargs):
    state=None
    for text in turns:
        state=send(state,text,**kwargs)
    return state


def work(state):
    return state['result']['document']['comparison']


@pytest.mark.parametrize(('question','topic'),[(OPEN,'비용을 비교'),(EXPOSURE,'적용 인구'),
                                             (TRANSFER,'차량 구성'),(PREFIX+UNKNOWN,'미확보는 별도')])
def test_original_questions_use_city_scope_without_selecting_a_ward(question,topic):
    state=send(None,question)
    assert state['route']=='cross_endpoint'
    assert state['fields']['region_name']=='전북특별자치도 전주시'
    assert state['fields']['geo']=='assumed_city' and state['fields']['years']==5
    assert not any(key.endswith('population') for key in state['fields'])
    assert topic in state['messages'][-1]['content']
    assert '완산구' not in state['messages'][-1]['content']


def test_cost_mass_and_exposure_use_separate_units_and_confirmed_boundary():
    state=run(OPEN,SCOPE,COST,MASS,AGREE)
    data=work(state)
    a,b=data['rows'].values()
    assert data['order'] is None and '평가 물질이 달라' in data['condition']
    assert (a['cost']['value'],b['cost']['value'])==(20_000_000,14_000_000)
    assert (a['metrics']['mass'],b['metrics']['mass'])==(1_000,500)
    assert (a['ratios']['mass'],b['ratios']['mass'])==(20_000,28_000)
    state=send(state,EXPOSURE)
    state=send(state,EXPOSURE_INPUT)
    data=work(state)
    assert data['order'] is None and '기준선과 평가 경계' in state['clarification']['prompt']
    state=send(state,AGREE)
    data=work(state)
    a,b=data['rows'].values()
    assert data['order']=='vehicle'
    assert (a['metrics']['exposure'],b['metrics']['exposure'])==(15_000,25_000)
    assert (a['ratios']['exposure'],b['ratios']['exposure'])==pytest.approx((1333.3333333,560))
    reply=state['messages'][-1]['content']
    assert '25,000 명·µg/m³·년 PM2.5' in reply and '560원 /' in reply and '1,333.33원 /' in reply
    assert state['fields']['mass_boundary'] and state['fields']['exposure_boundary']
    inputs,equations,outputs=('\n'.join(row.expression for row in col) for col in record(state['result']))
    assert '지자체 부담' in inputs and '0.3µg/m³' in inputs and '공통 기준선·평가 경계 · 사용자 확인' in inputs
    assert '5,000,000 + 3,000,000 × 5 = 20,000,000 원' in equations
    assert '0.3 × 10,000 × 5 = 15,000 명·µg/m³·년 PM2.5' in equations
    assert '25,000 명·µg/m³·년 PM2.5 · 단가 560 원/' in outputs
    denied=send(state,DENY)
    assert denied['fields']['exposure_boundary'] is False and work(denied)['order'] is None
    assert '기준선 또는 평가 경계가 달라' in work(denied)['condition']
    changed=send(state,'저공해차 지원 평가 인구 2만명.')
    assert work(changed)['order'] is None and 'exposure_boundary' not in changed['fields']


def test_missing_and_explicit_zero_benefit_differ_in_table_and_record():
    state=run(OPEN,SCOPE,COST,UNKNOWN,ZERO)
    a,b=state['result']['tables']['화폐 편익의 확인 상태']
    assert a['편익 현재가치(원)'] is None and a['근거']=='자료 미확보'
    assert b['편익 현재가치(원)']==0 and '사용자 입력' in b['근거']
    applied,_,out=record(state['result'])
    assert any(row.label=='저공해차 지원 편익 현재가치' and row.expression=='0원 · 직접 입력' for row in applied)
    assert any('노면 청소 자료 미확보 · 저공해차 지원 0원' in row.expression for row in out)


def test_horizon_recalculates_annual_inputs_and_cost_scope_drops_old_costs():
    state=run(OPEN,SCOPE,COST,MASS,'비교 기간 10년.')
    a,b=work(state)['rows'].values()
    assert (a['metrics']['mass'],b['metrics']['mass'])==(2_000,None)
    assert (a['cost']['value'],b['cost']['value'])==(35_000_000,24_000_000)
    updated=send(state,'전체 공공 부담으로 바꿔주세요.')
    assert updated['fields']['scope']=='public' and updated['fields']['years']==10
    assert not any(key.endswith(('_initial','_annual')) for key in updated['fields'])


def test_direct_cost_requires_and_tracks_the_shared_price_and_discount_frame():
    state=run(OPEN,SCOPE,'노면 청소 비용 현재가치 1500만원, 저공해차 지원 비용 현재가치 1200만원.')
    assert not state['result']
    state=send(state,'2026년 불변가격, 실질 할인율 4.5%.')
    assert work(state)['cost_gap']==-3_000_000
    assert not send(state,'실질 할인율 5%로 바꿔주세요.')['result']


def test_seal_exports_and_tamper_detection():
    result=run(OPEN,SCOPE,COST)['result']
    validate_result(result)
    reports=exports(result)
    assert '화폐 편익의 확인 상태' in reports['csv'].decode('utf-8-sig')
    assert 'WHO' in reports['html']
    bad=deepcopy(result)
    bad['tables']['공통 기준의 비용'][0]['비용 현재가치(원)']=1
    with pytest.raises(ValueError):
        validate_result(bad)


def test_incomplete_provider_acceptance_does_not_apply_partial_source_inputs(monkeypatch):
    omit=False

    def provider_reply(prompt,payload,schema,**kwargs):
        rows=payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in rows)
        return {'input_ids':[row['id'] for row in (rows[:-1] if omit else rows)]}

    monkeypatch.setattr(provider,'request_json',provider_reply)
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    settings=dict(use_llm=True,config=config)
    state=run(OPEN,SCOPE,COST,**settings)
    assert applied_ai_inputs(state)==6
    omit=True
    after=send(state,MASS,**settings)
    assert after['fields']==state['fields'] and not after['result']
    assert after['extraction']['interpreter']=='llm_rejected'
