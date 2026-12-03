from copy import deepcopy
import json
from statistics import mean

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access.forecast_reply_archive import load, verify_local_sources
from clicomap.planning.forecast_reply_audit import assess
from clicomap.reporting.calculation_record import build
from clicomap.reporting.forecast_reply_audit import TABS


REGIONS = [
    {'code':'26440','name':'부산광역시 강서구'},
    {'code':'11680','name':'서울특별시 강남구'},
]
OPENING = '부산 강서구입니다. 다른 AI 서비스의 대기질 예측과 비교합니다. 두 답변이 같은 지역·대상일·단위를 사용했는지 봐주세요.'
PROOF = '오차와 근거 출처, 모형을 실행했는지를 각각 표시해주세요.'
TIME = '실제 관측 원장과 양쪽 답변의 답변 시각도 확인해주세요.'


def ask(text, state=None, **options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**options)


def test_matching_preserves_explicit_zero_and_skips_missing_answers():
    rows = {'a':{'observed':0},'b':{'observed':25},'c':{'observed':40}}
    methods = {'external':{'a':0,'b':None,'c':38},'local':{'a':9,'b':12,'c':None},
               'never_replied':dict.fromkeys(rows)}
    compared = assess(rows,methods,35)
    assert compared['common']==['a']
    assert compared['answered']=={'external':2,'local':2,'never_replied':0}
    assert set(compared['scores'])=={'external','local'}
    assert compared['scores']['external']['mae']==0
    assert compared['scores']['local']['mae']==9
    assert assess(rows,{'unsubmitted':dict.fromkeys(rows),'local':methods['local']},35)['scores']=={}


def test_busan_scores_are_matched_to_both_archived_replies_and_actuals():
    evidence = load()
    verify_local_sources(evidence)
    answers = evidence['replies']['chatgpt_web']['predictions']
    actual = {k:v for k,v in evidence['truth']['cases'].items() if v['region']=='26440'}
    state = ask(OPENING)
    result = ask(PROOF,state)['result']
    assert result['kind']=='forecast_reply_audit'
    assert result['document']['common']==list(actual)==['PM-05','PM-06','PM-07','PM-08']
    actual_mae = mean(abs(answers[k]-v['observed']) for k,v in actual.items())
    local_mae = mean(abs(v['local']['timestral_pm']-v['observed']) for v in actual.values())
    assert [m['value'] for m in result['metrics']]==pytest.approx([4,actual_mae,local_mae])
    assert all(row['단위']=='µg/m³' for row in result['tables'][TABS['alignment']])
    assert '23.382882 ÷ 4 ≈ 5.85 µg/m³'==build(result)[1][1].expression
    exported = exports(result)
    assert validate_result(json.loads(exported['json']))==result
    assert 'paired-forecasts.parquet' in exported['html'] and 'PM-05' in exported['html']
    unsafe = deepcopy(evidence)
    unsafe['truth']['cases']['PM-05']['observed'] = 0
    with pytest.raises(ValueError,match='채점에 사용한 관측'):
        verify_local_sources(unsafe)


def test_followups_keep_region_separate_from_clocks_and_unsubmitted_comparators():
    state = ask('대상일 2026년 2월만 비교할게요.',ask(OPENING))
    assert state['result']['document']['common']==['PM-06']
    receipt = ask(TIME+' 2026년 11월에 받은 답변인가요?',state)
    result = receipt['result']
    assert result['document']['common']==['PM-06']
    assert '2026-11-11 10:01:04 KST' in result['summary']
    assert '문항별 실행 시각 미기록' in build(result)[2][-1].expression
    assert '내부 모형 버전·도구 실행은 미확인' in result['tables'][TABS['timing']][1]['자료·확인 범위']
    missing = ask('답변을 생성하지 않은 비교 대상은 결과에 넣지 말고 Claude 답변이 있는지도 알려주세요.',receipt)
    assert 'Claude 답변은 보관되어 있지 않습니다' in missing['result']['summary']
    assert set(missing['result']['document']['scores'])=={'chatgpt_web','timestral_pm'}
    other = ask('서울 강남구',missing)['result']
    assert other['metrics'][0]['value']==0 and len(other['metrics'])==1
    assert not other['tables'][TABS['alignment']]


def test_reply_first_result_and_current_calculation_record(monkeypatch):
    from clicomap.dashboard import conversation_workspace as workspace

    monkeypatch.setattr(workspace,'_resources',lambda:({'regions':REGIONS},[]))
    monkeypatch.setattr(workspace,'_settings',lambda:(None,False))
    monkeypatch.setattr(workspace,'browser_profile',lambda:None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=35).run()
    app.chat_input(key='cw_message').set_value(OPENING).run()
    assert not app.exception
    assert any(metric.value=='5.85 µg/m³' for metric in app.metric)
    next(button for button in app.button if button.label=='모형 구현').click().run()
    assert not app.exception
    proof = next(item.value for item in app.get('html') if 'cw-calculation-record' in item.value)
    assert 'PM-05' in proof and '23.382882 ÷ 4 ≈ 5.85 µg/m³' in proof
