import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build as calculation_record
from clicomap.reporting.model_implementation import method_for


REGIONS=[dict(code='44150',name='충청남도 공주시'),dict(code='30110',name='대전광역시 동구')]
START='충남 공주시입니다. 시립도서관의 노후 냉난방을 지열과 공기열 중 하나로 바꿉니다. 두 설비가 같은 냉난방을 제공할 때 10년 비용과 전력 사용 차이를 비교해주세요.'
BRANCH='웅진도서관 일반자료실로 해주세요.'
SUNDAY='일요일 휴관은 유지합니다.'
LOAD=('연간 유효 난방열 100MWh. 연간 유효 냉방열 60MWh. 지열 난방 SPF 4배. '
      '지열 냉방 SPF 5배. 공기열 난방 SPF 3배. 공기열 냉방 SPF 4배.')
FINANCE=('지열 초기비 2억원. 공기열 초기비 1억8천만원. 지열 연간 비전력 비용 600만원. '
         '공기열 연간 비전력 비용 400만원. 비용 기준연도 2026년. 예타 할인율 적용. 단일 전력량 요율 160원/kWh.')
SENSITIVITY='지열 초기비가 25% 오르고 전기 요금이 시간대별이면 결론이 달라질까요?'
RATES=('경부하 전력량 요율 80원/kWh, 기타 시간대 전력량 요율 220원/kWh, '
       '지열의 경부하 전력 비중 70%, 공기열의 경부하 전력 비중 30%.')
EXTEND=('이용시간 연장 영향도 따로 보여줘. 추가 연간 난방시간 100시간, 추가 연간 냉방시간 50시간, '
        '연장 중 평균 유효 난방부하 35kW, 연장 중 평균 유효 냉방부하 24kW. '
        '기존 전기설비 난방 SPF 2.5배, 기존 전기설비 냉방 SPF 3배.')
VERIFY='준공 이후에는 계량 자료로 어떻게 검증해요?'


def ask(*messages,state=None,**options):
    for message in messages:
        state=respond(state,message,{'regions':REGIONS},today='2026-11-22',**options)
    return state


def work(state):
    r=validate_result(state['result'])
    assert method_for(r)=='building_hvac'
    values,equations,results=calculation_record(r)
    assert len(equations)==len(results) and values
    if r['metrics']:
        assert all(line.expression.endswith(display.expression) for line,display in zip(equations,results))
    return r['document']['work']


def test_schedule_does_not_infer_demand_and_responds_to_calendar_change():
    state=ask(START,SUNDAY,BRANCH)
    assert state['fields']['years']==10
    assert work(state)['schedule']['hours']==61
    assert state['clarification']['field']=='heat'
    assert work(state)['systems']=={}
    state=ask(LOAD,FINANCE,state=state)
    assert work(state)['scenario']['ground']['energy']==37000
    assert any(x['label'].startswith('10년 누적 전력 차이') and x['value']==pytest.approx(113333.333333)
               for x in state['result']['metrics'])
    reopened=ask('일요일 개관으로 바꿔 주세요.',state=state)
    assert work(reopened)['schedule']['hours']==70
    assert work(reopened)['scenario']=={}
    assert reopened['fields']['ground_capex']==2e8 and 'heat' not in reopened['fields']


def test_time_of_use_uses_metered_energy_share_and_preserves_comparison():
    state=ask(START,BRANCH,LOAD,FINANCE,SENSITIVITY)
    assert state['clarification']['field']=='offpeak'
    assert work(state)['scenario']['ground']['pv'] is None
    state=ask(RATES,state=state)
    ledgers=work(state)
    assert ledgers['scenario']['ground']['bill']==pytest.approx(4514000)
    assert ledgers['scenario']['ground']['capex']==2.5e8
    assert ledgers['comparison']['ground']['pv']==pytest.approx(294319600.671153)
    assert ledgers['scenario']['ground']['pv']==pytest.approx(333194318.914136)
    assert {x[0].key:x[2] for x in checklist(state,REGIONS)}['discount'].startswith('공개 참고')
    assert '대안별 냉난방·비용' in exports(state['result'])['html']


def test_extension_and_measurement_are_separate():
    state=ask(START,LOAD,EXTEND)
    ext=work(state)['extension']['ground']
    assert ext['equipment']==-23000 and ext['added']==1115 and ext['extended']==38115
    a=ask(VERIFY,'동일 범위 지열 연간 냉난방 계량전력 38MWh.',state=state)
    proof=work(a)
    assert proof['meter']['ground']['residual']==-1000
    assert [row['actual'] for row in proof['published']['rows'] if row['heldout']]==pytest.approx([327.9,214.2])
    assert proof['published']['errors']['design']==pytest.approx(91.744117647)
    assert proof['published']['errors']['adjusted']==pytest.approx(19.495444)


def test_public_costs_stay_out_of_target_model_and_reference_can_be_overridden():
    state=ask(START,'공주교육지원청 공개 설치비 자료 보여줘.','BEMS 지열 냉방 시스템 COP 적용.')
    assert 'ground_capex' not in state['fields'] and 'air_capex' not in state['fields']
    assert set(state['result']['tables'])=={'공개 설치비 · 공사 범위 대조'}
    assert work(state)['effective']['ground_cool']==4.2 and 'ground_heat' not in work(state)['effective']
    chosen=ask('지열 냉방 시스템 환산효율 5배.',state=state)
    assert work(chosen)['effective']['ground_cool']==5 and 'cooling_ref' not in chosen['fields']


def test_provider_rejection_does_not_change_prior_inputs_or_seal(monkeypatch):
    def reject(*_args,**_opts):
        raise provider.ProviderError('schema_mismatch')
    config=object()
    before=ask(START,BRANCH,LOAD,FINANCE)
    monkeypatch.setattr(provider,'request_json',reject)
    held=ask('지열 초기비 7억원.',state=before,use_llm=True,config=config)
    assert held['interpreter']=='llm_rejected'
    assert held['fields']['ground_capex']==before['fields']['ground_capex']
    assert held['result']['seal']==before['result']['seal']
