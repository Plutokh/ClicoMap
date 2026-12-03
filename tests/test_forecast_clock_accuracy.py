from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.forecast_clock_accuracy import build as verify_pair, table
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.model_input_policy import rows


OPEN='전남 여수시입니다. 관측이 늦게 입수되는 날을 따로 가정합니다. 입수 시점이 다른 예측의 오차와 구간 점수를 한 표에서 보고 싶어요.'
MARCH='2026년 3월 한 달, 하루 지연으로 이틀 전 관측까지 사용하는 조건과 전날까지 사용하는 조건을 비교해줘.'
APRIL='2026년 4월만 봐줘.'
FILTER='실제 PM2.5 농도가 35 이상인 날만 봐줘.'
RESOURCES=dict(regions=[dict(code='46130',name='전라남도 여수시'),dict(code='44270',name='충청남도 당진시'),dict(code='11680',name='서울특별시 강남구')])


def run(*turns,**opts):
    state=None
    for utterance in turns:
        state=respond(state,utterance,RESOURCES,today='2026-11-19',**opts)
    return state


def test_horizon_pair_is_held_when_actual_scoring_period_changes():
    prompt=run(OPEN)
    assert prompt['result'] is None and '비교할 기간' in prompt['clarification']['prompt']
    result=run(OPEN,MARCH)['result']
    report=result['document']['clock_accuracy']
    assert report['pairs']==31 and report['dates']==31
    assert report['example']['inputs']==['2026-02-28','2026-02-27']
    assert result['document']['start']=='2026-03-01' and result['document']['end']=='2026-03-31'
    assert method_for(result)=='forecast_clock_accuracy'
    _,equations,outputs=build(result)
    assert [equations[0].expression,equations[2].expression]==['225.9323 ÷ 31 → 260.8358 ÷ 31','23 ÷ 31 × 100 → 24 ÷ 31 × 100']
    assert outputs[0].expression=='7.29 → 8.41 µg/m³'
    assert table(report)[1]['변화 (T−2 − T−1)']=='+5.89'
    assert any(row['처리 방식']=='사후 평가용' for row in rows(result))
    packet=exports(result)
    assert '관측 시점에 따른 예측 성능' in packet['html']
    validate_result(json.loads(packet['json']))
    later=run(OPEN,MARCH,APRIL)['result']['document']
    assert later['clock_accuracy']['pairs']==30 and later['clock_accuracy']['model']==report['model']
    assert later['input_clock']==result['document']['input_clock']


def test_focus_and_missing_scope_have_their_own_outputs():
    hit=run(OPEN,'2026년 3월','과소예측 비율도 보여줘.')['result']
    assert table(hit['document']['clock_accuracy'])[0]['지표']=='과소예측 비율 (%)'
    empty=run(OPEN,'2026년 3월','실제 관측이 200 이상인 날만 봐줘.')['result']
    assert empty['document']['clock_accuracy']['pairs']==0
    assert table(empty['document']['clock_accuracy'])[0]['전날까지 (T−1)']=='해당 관측 없음'
    assert '평균과 포함률 계산 보류' in build(empty)[1][0].expression
    unsupported=run(OPEN,MARCH,'기존 기상 선택으로만 비교해줘.')
    assert unsupported['result'] is None and '전날까지의 원장만' in unsupported['clarification']['prompt']
    invalid=run(OPEN,'2026년 3월 한 달, 이틀 지연과 전날 관측을 비교해 줘.')
    assert invalid['result'] is None and '그보다 오래된 자료' in invalid['clarification']['prompt']


def test_report_refuses_different_scoring_observations():
    doc=deepcopy(run(OPEN,MARCH)['result']['document'])
    row=next(row for row in doc['daily'] if row['horizon']==2 and row['model']==doc['focus']['reference'])
    row['observed']+=1
    with pytest.raises(ValueError,match='평가 관측'):
        verify_pair(doc)


def test_groq_approval_only_receives_question_inputs(monkeypatch):
    from clicomap.assistant import source_selection

    seen=[]
    def select(question, candidates, instructions, config):
        assert all(row['quote'] in question for row in candidates)
        seen.append([row['key'] for row in candidates])
        return candidates
    monkeypatch.setattr(source_selection,'select',select)
    state=run(OPEN,MARCH,FILTER,use_llm=True,config=object())
    assert state['result'] and applied_ai_inputs(state)==1 and 'ai_reply' not in state
    assert seen==[['region','clock_comparison'],['review_window','clock_comparison'],['criteria']]
