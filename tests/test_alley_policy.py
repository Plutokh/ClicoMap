from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.alley_policy_intake import extract
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.planning.alley_policy import INPUTS, calculate
from clicomap.reporting.alley_policy import first_columns
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


REGIONS={'regions':[{'name':'경기도 부천시','code':'41190'}]}
TOPIC='경기 부천시입니다. 인쇄거리의 VOC와 식당 매연이 같은 골목으로 나옵니다. '
BUDGET=TOPIC+'배출 지점 가까이 대응할 때 두 사업에 예산을 어떻게 나누어 볼 수 있나요?'
WIND=TOPIC+'바람이 약한 저녁을 우선하면 주간 중심 계획과 영향이 달라지나요?'
EVIDENCE=TOPIC+'휘발성 물질 측정과 PM2.5 측정으로 각각 무엇을 검증할 수 있나요?'
INDICATORS=TOPIC+'다른 단위의 성과를 한 숫자로 합치지 않고 지표를 비교해주세요.'
CAP='첫해에는 한 골목만 지원할 수 있어요.'
AMOUNTS='첫해 시비 예산 1억2천만원, 인쇄 개선 첫해 비용 4500만원, 조리 개선 첫해 비용 6000만원. 인쇄 직접 VOC 감축 100kg/년, 조리 직접 PM2.5 감축 30kg/년.'
SAME='두 사업을 같은 골목에서 시행합니다.'
DIFFERENT='두 사업을 서로 다른 골목에서 시행합니다.'
WIND_VALUES=('저풍속 비교 기준 1m/s, 주간 풍속 2.1m/s, 저녁 풍속 0.8m/s. '
             '주간 골목 PM2.5 22µg/m³, 주간 배경 PM2.5 18µg/m³, 저녁 골목 PM2.5 34µg/m³, 저녁 배경 PM2.5 21µg/m³.')
WIND_CONFIRM='각 시간대의 골목과 배경 측정이 동시간대입니다.'
MEASURE='표지물질은 톨루엔. 시행 전 VOC 표지물질 50ppb, 시행 후 VOC 표지물질 40ppb, 시행 전 관측 PM2.5 21µg/m³, 시행 후 관측 PM2.5 26µg/m³.'
MEASURE_CONFIRM='전후 같은 지점, 같은 시간대, 같은 측정방법입니다.'


def send(*messages,config=None):
    state=None
    for text in messages:
        state=respond(state,text,REGIONS,today='2026-11-12',use_llm=config is not None,config=config)
    return state


@pytest.mark.parametrize(('question','kind','field'),(
    (BUDGET,'budget','budget'),(WIND,'wind','wind_cut'),
    (EVIDENCE,'evidence','marker'),(INDICATORS,'indicators','print_voc'),
))
def test_original_questions_select_concrete_alley_inputs(question,kind,field):
    s=send(question)
    assert s['route']=='alley_policy'
    assert s['fields']['mode']==kind and s['fields']['region']=='41190'
    assert s['clarification']['field']==field


def test_budget_and_alley_cap_are_separate_constraints_and_show_their_substitution():
    s=send(BUDGET,CAP,AMOUNTS)
    assert s['fields']['site_cap']==1
    assert s['clarification']['field']=='footprint'
    s=send(BUDGET,CAP,AMOUNTS,SAME)
    r=s['result']
    joint=r['document']['trace']['options'][3]
    assert (joint['total'],joint['alleys'],joint['remaining'],joint['unmet'])==(105000000,1,15000000,[])
    assert context_facts(s,REGIONS['regions'])
    assert len(exports(r))==3
    eq=first_columns(r,record(r))[1]
    assert '45,000,000 + 60,000,000 = 105,000,000 원' in [v.expression for v in eq]
    assert 'max(1, 1) = 1 골목' in [v.expression for v in eq]
    s=send(BUDGET,CAP,AMOUNTS,SAME,DIFFERENT)
    assert s['result']['document']['trace']['options'][3]['unmet']==['골목 상한 초과']
    s=send(BUDGET,CAP,AMOUNTS,SAME,'첫해 예산을 1억원으로 바꿔줘.')
    assert s['result']['document']['trace']['options'][3]['unmet']==['예산 초과']
    assert s['fields']['site_cap']==1


def test_scope_change_invalidates_only_the_values_dependent_on_the_cost_basis():
    s=send(BUDGET,CAP,AMOUNTS,SAME,'총사업비 기준으로 바꿔주세요.')
    assert s['clarification']['field']=='budget'
    assert s['fields']['site_cap']==1
    assert s['fields']['print_voc']==100
    assert all(key not in s['fields'] for key in ('budget','print_cost','cook_cost'))


def test_budget_correction_preserves_other_policy_inputs_and_displays_the_constraint():
    original=send(BUDGET,CAP,AMOUNTS,SAME)
    text='첫해 예산 1억2천만원 말고 1억원으로 적용해줘.'
    edited=respond(original,text,REGIONS,today='2026-12-03')
    assert edited['fields']=={**original['fields'],'budget':100_000_000}
    joint=edited['result']['document']['trace']['options'][3]
    assert joint['total']==105_000_000 and joint['unmet']==['예산 초과']
    assert '1억2천만원 말고 1억원' in edited['extraction']['contextual_edits'][0]['quote']


def test_priority_uses_one_endpoint_and_never_assumes_other_emissions():
    s=send(BUDGET,CAP,AMOUNTS,SAME,'인쇄 VOC 감축 우선.')
    r=s['result']
    assert r['document']['trace']['preferred']==1
    assert r['document']['trace']['options'][1]['cook_pm']==0
    assert '우선 시행안 첫해 지출' in r['metrics'][0]['label']
    partial=calculate(dict(mode='budget',scope='city',site_cap=1,footprint='same',budget=100,print_cost=10,cook_cost=20,priority='print'))
    assert partial['preferred'] is None


def test_wind_classification_holds_out_background_difference_until_time_matches():
    s=send(WIND,WIND_VALUES)
    assert s['result']['document']['trace']['difference'] is None
    s=send(WIND,WIND_VALUES,WIND_CONFIRM)
    trace=s['result']['document']['trace']
    assert trace['difference']==9
    assert trace['rows']['day']['low'] is False and trace['rows']['evening']['low'] is True
    steps=first_columns(s['result'],record(s['result']))[1]
    assert '13 − 4 = 9 µg/m³' in [x.expression for x in steps]
    changed=send(WIND,WIND_VALUES,WIND_CONFIRM,'저풍속 기준을 0.5m/s로 바꿔줘.')
    assert changed['result']['document']['trace']['difference']==9
    assert changed['result']['document']['trace']['rows']['evening']['low'] is False


@pytest.mark.parametrize(('boundary','low'), [('미만',False),('이하',True)])
def test_wind_threshold_respects_the_exact_user_inequality(boundary,low):
    s=send(WIND,WIND_VALUES,WIND_CONFIRM,f'저풍속 기준을 0.8m/s {boundary}으로 바꿔줘.')
    assert s['result']['document']['trace']['rows']['evening']['low'] is low
    assert s['result']['document']['trace']['difference']==9


def test_observed_ppb_and_particle_mass_stay_separate_and_the_marker_is_binding():
    s=send(EVIDENCE,MEASURE,MEASURE_CONFIRM)
    result=s['result']
    proof={item['label']:item for item in result['metrics']}
    assert proof['톨루엔 전−후 관측 차']['value']==10 and proof['톨루엔 전−후 관측 차']['unit']=='ppb'
    assert proof['PM2.5 전−후 관측 차']['value']==-5 and proof['PM2.5 전−후 관측 차']['unit']=='µg/m³'
    changed=send(EVIDENCE,MEASURE,MEASURE_CONFIRM,'표지물질은 자일렌.')
    assert changed['result']['document']['trace']['voc']['delta'] is None
    assert changed['result']['document']['trace']['pm']['delta']==-5
    wrong=send(EVIDENCE,MEASURE,'전후 측정 지점이 다릅니다.')
    assert wrong['result']['document']['trace']['pm']['delta'] is None


def test_unit_cost_only_uses_corresponding_denominator():
    s=send(INDICATORS,AMOUNTS)
    assert s['result']['document']['trace']=={
        'print':{'mass':100,'cost':45000000,'cost_per_kg':450000},
        'cook':{'mass':30,'cost':60000000,'cost_per_kg':2000000},
    }
    assert '합계' not in s['result']['summary']


def test_typed_grounding_and_archived_result_validity(monkeypatch):
    for key,(label,unit) in INPUTS.items():
        assert extract(f'{label} 1{unit}')[key]['value']==1
    class Config:
        pass
    def choose(system,payload,schema,**options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',choose)
    s=send(BUDGET,CAP,AMOUNTS,SAME,config=Config())
    assert s['interpreter']=='compatible_llm'
    assert s['extraction']['applied_fields']=={'footprint':'same'}
    validate_result(s['result'])
    fake=deepcopy(s['result'])
    fake['metrics'][0]['value']+=1
    with pytest.raises(ValueError,match='일치'):
        validate_result(fake)
