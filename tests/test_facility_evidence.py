import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calculation_record import build
from clicomap.reporting.facility_evidence import IDENTITY_TABLE, MONTH_TABLE


REGIONS = [{'code':'31140','name':'울산광역시 남구'},{'code':'29170','name':'광주광역시 북구'}]
OPENING = '울산 남구입니다. 업체 설명 자료와 지자체 관측 자료의 수치가 다릅니다. 설비 설계 기준과 현장 실측을 구분해 각각 계산할 수 있나요?'
SCOPE = ('비교 기간 2026년 1월부터 3월. 두 자료의 공통 시설 시험공장, 두 자료의 공통 배출구 A-1. '
         '공정·측정 기준은 같습니다. 물질 NOx.')
MEASURED = '2026년 1월 실측: 전 배출량 160kg, 후 배출량 100kg, 전 처리량 120톤, 후 처리량 100톤.'
DESIGN = '설계 감축계수 0.4~0.7kg/톤, 설계 적용 처리량 80~150톤/월.'
ESTIMATE = ('2026년 2월 추정 적용 처리량 100톤, 2026년 3월 추정 적용 처리량 120톤. '
            '설계계수로 나머지 달을 추정해주세요.')


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**options)


def journey():
    state = None
    for turn in (OPENING,SCOPE,MEASURED,DESIGN,ESTIMATE):
        state = ask(turn,state)
    return state


def test_monthly_measured_and_modeled_change_remain_separately_reproducible():
    first = ask(OPENING)
    assert first['route']=='facility_evidence' and not first['result']['metrics']
    detail = ask('실측이 없는 달은 별도로 표시해주세요.',first)
    assert detail['fields']['intent']=='missing'
    assert not detail['fields']['estimate']
    planned = ask(SCOPE,detail)
    measured = ask(MEASURED,planned)
    rows = measured['result']['tables'][MONTH_TABLE]
    assert [row['검토 구분'] for row in rows]==['전후 실측 입력','실측 없음','실측 없음']
    assert rows[0]['전 배출원단위(kg/톤)']==pytest.approx(4/3)
    assert rows[0]['후 배출원단위(kg/톤)']==1 and rows[0]['처리량 대조']=='전후 다름'
    result = journey()['result']
    work = result['document']['work']
    assert work['actual']==60 and work['conditional']==[88,154] and work['combined']==[148,214]
    assert [row['실측 변화(kg, 전−후)'] for row in result['tables'][MONTH_TABLE]]==[60,None,None]
    assert [row['설계 추정(kg)'] for row in result['tables'][MONTH_TABLE]]==[None,'40~70','48~84']
    equations = [row.expression for row in build(result)[1]]
    assert equations==['160 − 100 = 60 kg','220 × (0.4~0.7) = 88~154 kg','60 + (88~154) = 148~214 kg']
    saved = exports(result)
    assert validate_result(json.loads(saved['json']))==result
    assert '한국환경공단 CleanSYS' in saved['html'] and '설계 추정(kg)' in saved['csv'].decode('utf-8-sig')


def test_facility_mismatch_and_outside_range_block_only_the_unverified_estimate():
    base = journey()
    different = ask('설계 배출구 B-2. 두 출처의 시설과 처리량 조건이 같은지 확인해 주세요.',base)
    result = different['result']
    assert result['document']['work']['actual']==60
    assert result['document']['work']['conditional'] is None
    assert result['tables'][IDENTITY_TABLE][1]['대조']=='입력한 조건 불일치'
    outside = ask('2026년 3월 추정 적용 처리량 160톤.',base)['result']
    assert outside['document']['work']['conditional']==[40,70]
    assert outside['document']['work']['combined'] is None
    assert outside['tables'][MONTH_TABLE][-1]['검토 구분']=='설계 처리량 범위 밖'
    partial = ask('2026년 3월 실측: 전 배출량 0kg.',base)['result']
    assert partial['tables'][MONTH_TABLE][-1]['전 배출량(kg)']==0
    assert partial['tables'][MONTH_TABLE][-1]['설계 추정(kg)'] is None
    assert '후 배출량' in ask('실측만 보여주세요.',ask('2026년 3월 실측: 전 배출량 0kg.',base))['result']['summary']


def test_followups_keep_the_range_and_change_only_the_requested_month():
    base = journey()
    february = ask('2월만',base)
    assert february['fields']['window']==['2026-02','2026-02']
    assert february['result']['document']['work']['conditional']==[40,70]
    assert february['result']['document']['work']['actual'] is None
    zero = ask('2026년 1월 실측: 전 배출량 0kg, 후 배출량 0kg.',base)['result']
    assert zero['document']['work']['actual']==0
    assert zero['document']['work']['observed_months']==1
    moved = ask('광주 북구',base)
    assert not moved['fields']['measured'] and moved['fields']['region']=='광주광역시 북구'
    assert moved['result']['document']['work']['combined'] is None


def test_rejected_provider_selection_keeps_verified_monthly_inputs(monkeypatch):
    from clicomap.assistant import provider

    verified = journey()

    def incomplete(*_args,**_options):
        return {'input_ids':[]}

    monkeypatch.setattr(provider,'request_json',incomplete)
    after = ask('2026년 3월 추정 적용 처리량 160톤.',verified,use_llm=True,config=object())
    assert after['extraction']['interpreter']=='llm_rejected'
    assert after['fields']==verified['fields']
    assert after['result']==verified['result']
    assert after['result_revision']==verified['result_revision']


def test_first_result_shows_measurement_design_and_substitution(monkeypatch):
    from clicomap.dashboard import conversation_workspace as workspace

    monkeypatch.setattr(workspace,'_resources',lambda:({'regions':REGIONS},[]))
    monkeypatch.setattr(workspace,'_settings',lambda:(None,False))
    monkeypatch.setattr(workspace,'browser_profile',lambda:None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=35).run()
    for turn in (OPENING,SCOPE,MEASURED,DESIGN,ESTIMATE):
        app.chat_input(key='cw_message').set_value(turn).run()
        assert not app.exception
    assert any(metric.value=='148~214 kg' for metric in app.metric)
    next(button for button in app.button if button.label=='모형 구현').click().run()
    assert not app.exception
    proof = next(item.value for item in app.get('html') if 'cw-calculation-record' in item.value)
    assert '160 − 100 = 60 kg' in proof and '220 × (0.4~0.7) = 88~154 kg' in proof
