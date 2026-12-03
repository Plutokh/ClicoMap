import json
from copy import deepcopy
from itertools import product

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.planning.shared_stack import assess
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


RESOURCES={'regions':[{'name':'울산광역시 울주군','code':'31710'},{'name':'울산광역시 남구','code':'31140'}]}
PREFIX='울산 울주군입니다. 방지시설과 연료 전환이 같은 배출원을 일부 건드립니다. '
OPEN=PREFIX+'두 조치를 같이 했을 때 단독 효과를 더하지 않는 계산을 적용해주세요.'
SAME='원료 처리량은 기준과 대안이 같아요.'
DATA=('PM10 기준 배출량 1톤, 평가 기간 30일. 공통 대상 60%, 방지시설만 10%, 연료 전환만 20%. '
      '방지시설 감축률 60%, 연료 전환 감축률 40%.')
ORDER=PREFIX+'처리 순서에 따라 계산값이 달라지는 과정을 보여주세요.'
REVERSE='연료 전환 먼저 보여 주세요.'
CONDITIONAL='연료 전환 후 방지시설 감축률 50%, 방지시설 후 연료 전환 감축률 30%.'
RESTRICT=PREFIX+'설비당 용량이 줄어 두 조치 중 하나만 동시에 운영할 수 있으면요?'
ONE='평가기간 동안 한 조치만 선택해 주세요.'
ALTERNATE='교대로 가동합니다. 방지시설 기준 배출 비중 50%, 연료 전환 기준 배출 비중 40%.'
TIME='교대로 운영합니다. 방지시설 가동시간 비중 50%, 연료 전환 가동시간 비중 40%.'
UNIFORM='기준 배출량은 시간에 고르게 발생합니다.'
EVIDENCE=PREFIX+'원래 배출량의 상한을 어떤 근거로 확인할 수 있나요?'
UPPER='기준 배출량 상한 1.2톤, 상한 근거: 운영 원장.'


def send(state,text,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-18',**kwargs)


def run(*turns,**kwargs):
    state=None
    for text in turns:
        state=send(state,text,**kwargs)
    return state


def work(state):
    return state['result']['document']['work']


@pytest.mark.parametrize(('question','message'),[(OPEN,'공통 대상의 배출'),(ORDER,'두 순서의 총감축'),
                                                 (RESTRICT,'교대로 가동할까요'),(EVIDENCE,'입경 자료가 필요합니다')])
def test_original_questions_produce_relevant_grounding_and_prompts(question,message):
    state=send(None,question)
    assert state['route']=='shared_stack' and state['fields']['region']=='31710'
    assert message in state['messages'][-1]['content'] and state['clarification']
    assert not state['result']


def test_overlap_math_and_explicit_post_treatment_efficiency():
    state=run(OPEN,SAME,DATA,ORDER)
    row=work(state)
    assert row['standalone']=={'a':420,'b':320}
    assert row['segments']=={'shared':600,'a':100,'b':200,'unaffected':100}
    assert row['joint']['ab']['attributed']=={'a':420,'b':176}
    assert row['joint']['ba']['attributed']=={'a':276,'b':320}
    assert row['applied']==596 and row['remaining']==404 and row['joint']['ab']['difference_from_sum']==144
    assert '총감축은 같고' in state['messages'][-1]['content']
    assert work(send(state,REVERSE))['order']=='ba'
    state=send(state,CONDITIONAL)
    assert work(state)['joint']['ab']['removed']==572 and work(state)['joint']['ba']['removed']==560
    assert '12kg' in state['result']['summary']
    assert 'a_eff' in state['fields'] and state['fields']['a_eff']==60
    inputs,steps,results=('\n'.join(row.expression for row in column) for column in record(state['result'],shared_order='ba'))
    assert '연료 전환 → 방지시설 · 50% · 후속 입력' in inputs
    assert '600 × (1 − 0.4) = 360 kg' in steps and '100 × 0.6 + 360 × 0.5 = 240 kg' in steps
    assert '320 + 240 = 560 kg' in steps and '560kg' in results
    state=send(state,'후속 감축률은 두 조치 모두 단독률과 같아요.')
    assert work(state)['joint']['ab']['removed']==work(state)['joint']['ba']['removed']==596


def test_exclusive_and_timed_operations_have_distinct_results():
    state=run(OPEN,SAME,DATA,RESTRICT)
    assert work(state)['operation']=='unresolved' and work(state)['applied'] is None
    assert len(state['result']['tables']['운영별 감축 비교'])==2
    state=send(state,ONE)
    assert work(state)['applied']==420 and work(state)['remaining']==580
    assert 'max(420, 320) = 420 kg' in '\n'.join(row.expression for row in record(state['result'])[1])
    state=send(state,ALTERNATE)
    assert work(state)['applied']==338 and work(state)['remaining']==662
    assert '420 × 0.5 + 320 × 0.4 = 338 kg' in '\n'.join(row.expression for row in record(state['result'])[1])
    pending=send(state,TIME)
    assert work(pending)['applied'] is None and '시간에 고르게' in pending['clarification']['prompt']
    accepted=send(pending,UNIFORM)
    assert work(accepted)['applied']==338
    corrected=send(accepted,'기준 배출량은 시간에 고르게 발생하지 않습니다.')
    assert work(corrected)['applied'] is None


def test_only_certified_upper_bound_is_not_converted_into_current_mass():
    ceiling=DATA.replace('기준 배출량 1톤','기준 배출량 상한 1.2톤')
    state=run(OPEN,SAME,ceiling,EVIDENCE)
    assert work(state)['cap_only'] and work(state)['applied']==pytest.approx(715.2)
    assert '감축 상한' in state['result']['summary'] and '허가 문서' in state['messages'][-1]['content']
    assert 'baseline' not in state['fields']
    edited=send(state,'기준 배출량 1.3톤으로 적용해주세요.')
    assert edited['fields']==state['fields'] and edited['result'] is None
    assert '상한보다 큽니다' in edited['clarification']['prompt']
    updated=send(state,'기준 배출량 1톤, 기준 배출량 근거: 현장 TMS 원장.')
    assert work(updated)['cap_only'] is False and work(updated)['applied']==596
    assert next(item for item in updated['result']['inputs'] if item['label']=='기준 배출량')['basis']=='사용자 제시 · 원문 미검증'


def test_equivalent_inclusive_spatial_shares_and_boundary_resets():
    data=DATA.replace('방지시설만 10%, 연료 전환만 20%','방지시설 대상 비중 70%, 연료 전환 대상 비중 80%')
    state=run(OPEN,SAME,data,UPPER)
    assert work(state)['applied']==596
    assert send(state,'방지시설 대상 비중 50%.')['result'] is None
    assert send(state,'공통 대상 100%.')['result'] is None
    period_change=send(state,'평가 기간 45일로 바꿔요.')
    assert not {'upper','baseline','upper_source'}.intersection(period_change['fields']) and period_change['result'] is None
    species_change=send(state,'NOx')
    assert species_change['fields']['species']=='NOx' and 'a_eff' not in species_change['fields'] and not species_change['result']
    throughput=send(state,'원료 처리량은 기준과 대안이 같지 않아요.')
    assert throughput['fields']['same_throughput'] is False and throughput['result'] is None


def test_period_scoped_mass_reply_finishes_the_same_analysis_after_a_duration_change():
    initial = run(OPEN,SAME,DATA)
    pending = send(initial,'연료 전환 감축률은 30%로, 평가 기간은 60일로 바꿔줘.')
    assert pending['result'] is None and '적용 전 배출량' in pending['clarification']['prompt']
    done = send(pending,'PM10 기준 배출량은 60일 전체 2.4톤입니다.')
    assert done['fields'] == {**pending['fields'],'baseline':2400}
    assert work(done)['applied'] == pytest.approx(1324.8)
    conflicting = send(done,'기준 배출량은 90일 합계 3.6톤, 평가 기간 60일입니다.')
    assert conflicting['fields'] == done['fields'] and conflicting['clarification']


def test_overlap_inequality_and_conservation_over_all_small_combinations():
    before=run(OPEN,SAME,DATA)['fields']
    for shared,a,b in product((0,25,75,100),(0,0.2,1),(0,0.5,1)):
        left=(100-shared)/2
        row=assess({**before,'shared':shared,'a_only':left,'b_only':left,'a_eff':100*a,'b_eff':100*b})
        e,d=row['joint'].values()
        assert e['removed']==pytest.approx(d['removed'])
        assert e['removed']+e['remaining']==pytest.approx(1000)
        assert e['difference_from_sum']==pytest.approx(10*shared*a*b)


def test_serialized_report_and_rejected_provider_edits_are_audited(monkeypatch):
    omit=False

    def response(prompt,payload,schema,**kwargs):
        rows=payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in rows)
        return {'input_ids':[row['id'] for row in (rows[:-1] if omit else rows)]}

    monkeypatch.setattr(provider,'request_json',response)
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    options=dict(use_llm=True,config=config)
    state=run(OPEN,SAME,DATA,**options)
    assert applied_ai_inputs(state)==9
    export=exports(state['result'])
    assert '기준 배출의 네 갈래' in export['csv'].decode('utf-8-sig') and 'EPA' in export['html']
    validate_result(json.loads(export['json']))
    bad=deepcopy(state['result'])
    bad['document']['work']['applied']=1
    with pytest.raises(ValueError):
        validate_result(bad)
    omit=True
    withheld=send(state,'방지시설 감축률 55%.',**options)
    assert withheld['extraction']['interpreter']=='llm_rejected' and withheld['fields']==state['fields']
    assert not withheld['result']
