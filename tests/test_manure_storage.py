from copy import deepcopy
import math

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.manure_storage_intake import extract
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.planning.manure_storage import GAS_PER_N, assess, cycle
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


REGIONS = {'regions':[{'name':'충청남도 홍성군','code':'44800'}]}
START = '충남 홍성군입니다. 돈사 12곳의 저장조 용량과 분뇨 반출 주기가 다릅니다. '
RANK = START+'같은 비용으로 저장조 덮개를 먼저 달 곳을 어떻게 고르나요?'
INTERVAL = START+'반출 주기가 2주에서 1주로 줄어들면 덮개 효과가 얼마나 변해요?'
EVIDENCE = START+'돼지 두수만 가지고 저장단계 암모니아를 계산할 때 무엇이 부족하나요?'
STAGES = START+'축사 내부, 저장조, 외부 운반에서 발생하는 배출을 따로 보고 싶어요.'
HYD = '균등 유입, 매 주기 전량 반출입니다.'
COVERED = '여섯 곳은 기존에 임시 덮개를 씁니다.'
FA = ('농가 A: 저장조 유입 TAN 800kg-N/년, 기준 반출 간격 14일, 유효 저장용량 70m³, 하루 분뇨 유입량 4m³/일, '
      '무덮개 일 손실률 4%/일, 현재 덮개 상대 손실계수 100%, 신규 덮개 상대 손실계수 35%')
FB = ('농가 B: 저장조 유입 TAN 1000kg-N/년, 기준 반출 간격 14일, 유효 저장용량 70m³, 하루 분뇨 유입량 4m³/일, '
      '무덮개 일 손실률 4%/일, 현재 덮개 상대 손실계수 65%, 신규 덮개 상대 손실계수 35%')
NUMBERS = ('저장조 유입 TAN 800kg-N/년, 무덮개 일 손실률 4%/일, 현재 덮개 상대 손실계수 65%, '
           '신규 덮개 상대 손실계수 35%, 유효 저장용량 70m³, 하루 분뇨 유입량 4m³/일.')
PROCESS = ('축사 단계 유입 TAN 1000kg-N/년, 축사 TAN의 암모니아 손실 비율 20%, 기준 반출 간격 14일, '
           '무덮개 일 손실률 4%/일, 현재 덮개 상대 손실계수 65%, 운반 TAN의 암모니아 손실 비율 5%.')
COVER_TOTAL = '홍성군 돼지 농가 30곳에 분뇨 덮개를 씌우면 암모니아가 몇 톤 줄어요?'


def send(*questions, config=None):
    state = None
    for question in questions:
        state = respond(state,question,REGIONS,today='2026-11-23',config=config,use_llm=config is not None)
    return state


@pytest.mark.parametrize(('question','mode','pending'),[
    (RANK,'rank','hydraulic'),(INTERVAL,'interval','hydraulic'),
    (EVIDENCE,'evidence',None),(STAGES,'stages','barn_tan'),
])
def test_original_questions_start_site_specific_evaluation(question, mode, pending):
    s = send(question)
    assert (s['route'],s['fields']['mode'],s['fields']['region'],s['fields']['farms']) == ('manure_storage',mode,'44800',12)
    assert (s.get('clarification') or {}).get('field') == pending


def test_applied_count_is_visible_alongside_the_sealed_input_record():
    result = send(RANK)['result']
    left,formula,analysis = (column[0] for column in record(result))
    assert left.expression=='사용자 입력 12 곳'
    assert formula.expression=='입력 12 = 12 곳' and formula.analysis_value==analysis.expression=='12 곳'
    validate_result(result)


def test_cover_question_keeps_the_farm_denominator_when_asked_about_volume():
    partial = send(COVER_TOTAL)
    assert partial['route']=='manure_storage' and partial['fields']['farms']==30
    assert partial['fields']['mode']=='cover' and partial['result']['document']['scope_pending']
    refined = send(COVER_TOTAL,'돼지 마릿수가 아니라 농가별 저장조 용량으로 계산할 수 있어요?')
    assert refined['result']['seal']==partial['result']['seal']
    assert refined['fields']==partial['fields']
    assert '저장조 유입 TAN' in refined['messages'][-1]['content']
    assert all(record(refined['result']))


def test_cover_sum_uses_each_farms_before_after_values_and_excludes_incomplete_scope(monkeypatch):
    def confirm(_instructions,payload,_schema,**_kwargs):
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    q=COVER_TOTAL.replace('30곳','2곳')
    partial=send(q,HYD,FA,config=object())
    assert partial['result']['document']['trace']['total'] is None
    assert partial['result']['document']['trace']['sites'][0]['reduction']>0
    both=send(q,HYD,FA,FB,config=object())
    result=both['result']
    validate_result(result)
    work=result['document']['trace']
    expected = sum(cycle(tan,14,4,current)['nh3'] - cycle(tan,14,4,35)['nh3']
                   for tan,current in [(800,100),(1000,65)])
    assert work['complete'] and work['total']==pytest.approx(expected)
    assert result['metrics'][0]['label']=='대상 농가 전체 순감축'
    assert '대상 농가 전체 순감축' in exports(result)['html']
    revised=send(q,HYD,FA,FB,'농가 B: 유효 저장용량 40m³',config=object())
    assert revised['fields']['sites']['A']==both['fields']['sites']['A']
    assert revised['result']['document']['trace']['total'] is None


def test_ranking_uses_current_cover_and_preserves_other_farm_inputs():
    s = send(RANK,COVERED,HYD,FA+';\n'+FB)
    result = s['result']
    work = result['document']['trace']
    assert s['fields']['covered'] == 6
    assert work['ranked'] == ['A','B'] and not work['complete']
    assert '입력 확인이 끝난 농가만' in result['summary']
    assert len(exports(result)) == 3
    assert record(result)[1][0].expression.startswith('800 × [F(')
    s = send(RANK,COVERED,HYD,FA+';\n'+FB,'농가 A: 현재 덮개 상대 손실계수 70%')
    assert s['fields']['sites']['A']['current'] == 70
    assert s['fields']['sites']['B']['current'] == 65
    assert s['result']['document']['trace']['ranked'] == ['B','A']
    assert context_facts(s,REGIONS['regions'])


def test_model_matches_independent_uniform_residence_midpoint_quadrature():
    for days in (1,7,14,365):
        for rate in (0,1e-6,4,95):
            for cover in (0,35,65,100):
                parcels = 24_000
                k = -math.log1p(-rate/100)*cover/100
                loss = sum(-math.expm1(-k*days*(i+.5)/parcels) for i in range(parcels))/parcels
                result = cycle(800,days,rate,cover)
                assert result['nh3'] == pytest.approx(800*loss*GAS_PER_N,abs=2e-4)
                assert result['emitted_n'] + result['remaining_n'] == pytest.approx(800)


def test_week_conversion_and_relative_followup_preserve_baseline_and_replay():
    s = send(INTERVAL,HYD,NUMBERS)
    r = s['result']
    change = r['document']['trace']['delta']
    assert (s['fields']['days_a'],s['fields']['days_b']) == (14,7)
    assert change == pytest.approx(-31.1481997,abs=.00001)
    s = send(INTERVAL,HYD,NUMBERS,'반출 주기를 10일로 바꿔 줘.','대안 반출 간격을 2일 늘려줘.')
    assert (s['fields']['days_a'],s['fields']['days_b']) == (14,12)
    assert s['fields']['tan'] == 800
    assert s['result']['document']['trace']['delta'] > change
    validate_result(s['result'])
    for left,formula,value in zip(*record(s['result']),strict=True):
        assert left.label == formula.label == value.label
        assert formula.analysis_value == value.expression


def test_capacity_blocks_one_alternative_and_retained_volume_blocks_cycle_model():
    s = send(INTERVAL,HYD,NUMBERS,'유효 저장용량 40m³.')
    work = s['result']['document']['trace']
    assert work['arms']['days_a']['fits'] is False and work['arms']['days_b']['fits'] is True
    assert work['delta'] is None
    s = send(INTERVAL,HYD,NUMBERS,'반출 후 잔량이 남습니다.')
    work = s['result']['document']['trace']
    assert all('reduction' not in arm for arm in work['arms'].values())
    assert s['clarification']['field']=='hydraulic'


def test_stage_inflow_is_conserved_and_an_unreconciled_transfer_never_has_a_total():
    s = send(STAGES,HYD,PROCESS)
    work = s['result']['document']['trace']
    assert work['storage']['tan'] == 800
    assert work['haul']['tan'] == work['storage']['remaining_n']
    assert work['total'] == pytest.approx((1000-work['haul']['remaining_n'])*GAS_PER_N)
    assert len(record(s['result'])[0]) == 4
    s = send(STAGES,HYD,PROCESS,'저장조 유입 TAN 780kg-N/년.')
    work = s['result']['document']['trace']
    assert work['transfer_gap'] == 20
    assert 'total' not in work


def test_count_alone_shows_evidence_with_no_emissions_or_fake_coefficient():
    r = send('돼지 저장조에서 돼지 두수만 가지고 암모니아를 계산하려면 무엇이 필요한가요?')['result']
    assert not r['metrics']
    assert '저장조 투입' in [row['검토'] for row in r['tables']['필요한 자료']]
    assert len(exports(r)) == 3


def test_llm_confirmation_is_source_bound_and_an_invalid_selection_keeps_prior_state(monkeypatch):
    config = object()
    bad = False
    def fake(prompt,payload,schema,**kwargs):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[] if bad else [item['id'] for item in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',fake)
    state = send(RANK,COVERED,HYD,FA+';\n'+FB,config=config)
    assert state['interpreter'] == 'compatible_llm'
    assert state['extraction']['applied_fields']['sites.A.current'] == 100
    bad = True
    rejected = respond(state,'농가 A: 현재 덮개 상대 손실계수 70%',REGIONS,
                       today='2026-11-23',config=config,use_llm=True)
    assert rejected['interpreter'] == 'llm_rejected'
    assert not rejected['extraction']['applied_fields']
    assert rejected['fields'] == state['fields'] and rejected['result'] == state['result']


def test_invalid_input_cannot_corrupt_storage_and_wrong_scope_cannot_supply_a_factor():
    with pytest.raises(ValueError):
        assess(dict(mode='interval',days_a=6.5))
    assert 'loss_rate' not in extract('무덮개 일 손실률 4%/년.',None,{'mode':'interval'})
    prior = send(INTERVAL,HYD,NUMBERS)
    s = send(INTERVAL,HYD,NUMBERS,'지원 기간을 2주에서 1주로 바꾸면?')
    assert s.get('fields',{}).get('days_b') in (7,None)
    assert not s.get('extraction',{}).get('applied_fields',{}).get('days_a')
    forged = deepcopy(prior['result'])
    forged['metrics'][0]['value'] = 0
    with pytest.raises(ValueError):
        validate_result(forged)
