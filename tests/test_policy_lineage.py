import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calculation_record import build
from clicomap.reporting.policy_lineage import IDENTITY_TABLE, REFRESH_TABLE, TRANSFER_TABLE


RESOURCES = {'regions':[{'code':'41570','name':'경기도 김포시'},{'code':'41480','name':'경기도 파주시'}]}
INTRO = '경기 김포시입니다. 가정의 연료 사용 변화와 대기 모델의 지역 농도 변화가 함께 보고되었습니다. '
OPENING = INTRO+'두 값이 같은 정책의 결과인지 확인할 때 계산 흐름에서 무엇을 볼까요?'
SCOPE = ('공통 사업 ID P7, 공통 미시행 ID B0, 공통 시행 ID T1, 공통 기간 2027-01-01~2027-12-31, '
         '연료 자료 버전 F3, 대기 연료 입력 버전 F3.')
VALUES = ('미시행 LNG 사용량 1,000 Nm³, 시행 LNG 사용량 800 Nm³, 공통 NOx 배출계수 1.5 g/Nm³, '
          '미시행 PM2.5 농도 20 µg/m³, 시행 PM2.5 농도 19.7 µg/m³.')


def ask(text,state=None,**options):
    return respond(state,text,RESOURCES,today='2026-11-21',**options)


def test_matches_declarations_without_certifying_a_causal_effect():
    state = ask(OPENING)
    assert [row['상태'] for row in state['result']['tables'][IDENTITY_TABLE]][:-1]==['확인 필요']*5
    projected = ask('사업 시행 전에 작성한 예상값입니다.',state)
    assert '사업 시행 전 전망' in projected['result']['summary']
    matching = ask(SCOPE,projected)
    assert matching['result']['document']['work']['matched']==5
    numeric = ask(VALUES,matching)
    result = numeric['result']
    assert {key:result['document']['work'][key] for key in ('fuel_delta','direct_kg','air_delta')}==pytest.approx(
        {'fuel_delta':200,'direct_kg':.3,'air_delta':.3})
    assert [row.expression for row in build(result)[1]]==['1,000 − 800 = 200 Nm³','20 − 19.7 = 0.3 µg/m³','200 × 1.5 ÷ 1,000 = 0.3 kg']
    changed = ask('연료 자료 버전을 F4로.',numeric)['result']
    assert changed['document']['work']['checks'][-1]['fuel']=='F4'
    assert changed['document']['work']['mismatched']==1
    assert changed['document']['work']['direct_kg'] is None
    assert changed['document']['work']['air_delta']==pytest.approx(.3)
    assert '같은 정책 결과로 묶기 전에' in changed['summary']
    assert validate_result(json.loads(exports(result)['json']))==result


def test_refresh_uses_dependency_branches_and_retains_previous_context():
    state = ask(INTRO+'하나의 입력이 더 최근 자료로 바뀌면 어떤 결과만 다시 계산해야 하나요?')
    assert '어떤 입력이 갱신됐나요' in state['result']['summary']
    price = ask('가스 단가만 바뀌었어요.',state)
    work = price['result']['document']['work']
    assert work['affected']==['cost','economics'] and len(work['potential'])==7
    fixed = ask('실행안은 고정입니다.',price)
    assert fixed['result']['document']['work']['potential']==['cost','economics']
    changed = ask('실행안도 다시 최적화해 주세요.',fixed)
    assert len(changed['result']['document']['work']['affected'])==7
    weather = ask('기상 자료만 바뀌었어요.',changed)
    assert weather['result']['document']['work']['affected']==['concentration','exposure','health','economics']
    assert weather['fields']['region']=='경기도 김포시'
    assert build(weather['result'])[1][0].expression=='7개 중 4개 단계'
    assert len(weather['result']['tables'][REFRESH_TABLE])==7
    assert ask('인구 자료요.',state)['result']['document']['work']['affected']==['exposure','health','economics']


def test_distinct_report_types_zero_handling_and_export():
    state = ask(OPENING)
    state = ask('연료 자료는 시행 후 관측, 대기 자료는 시행 전 전망.',state)
    assert state['fields']['phase']=={'fuel':'observed','air':'projected'}
    state = ask(VALUES.replace('800 Nm³','0 Nm³'),state)
    assert state['result']['document']['work']['fuel_delta']==1000
    transfer = ask('외부 연구의 효과 범위를 우리 지역에 쓸 때 적합성을 확인할 근거를 알려주세요.',state)
    assert '기상과 지역 경계' in [row['검토_항목'] for row in transfer['result']['tables'][TRANSFER_TABLE]]
    result = ask('조건, 자료의 성격과 판단 경계를 함께 내려받고 싶어요.',transfer)['result']
    bundles = exports(result)
    assert '외부 연구 적용 조건' in bundles['html'] and '자료의 성격' in bundles['csv'].decode('utf-8-sig')
    assert '판단 경계' in bundles['csv'].decode('utf-8-sig')
    assert '1,000 × 1.5 ÷ 1,000 = 1.5 kg' in bundles['html']


def test_invalid_changes_do_not_replace_the_saved_result(monkeypatch):
    from clicomap.assistant.policy_lineage_question import parse

    state = ask(SCOPE,ask(OPENING))
    previous = ask(VALUES,state)
    assert parse('연료 사업 ID가 무엇인지 알려주세요.',previous['fields'],None)==(previous['fields'],[])
    changed = ask('공통 기간 2027-12-31~2027-01-01',previous)
    assert changed['result']==previous['result']
    assert changed['clarification'] and changed['fields']==previous['fields']
    def invalid_response(*args,**kwargs):
        return {'input_ids':['fictitious']}
    monkeypatch.setattr(provider,'request_json',invalid_response)
    held = ask('가스 단가만 바뀌었어요.',previous,use_llm=True,config=object())
    assert held['extraction']['interpreter']=='llm_rejected' and held['result']==previous['result']


def test_review_board_shows_intent_specific_first_table():
    def render():
        from streamlit import session_state
        from clicomap.dashboard.conversation_workspace import _result
        _result(session_state['example'])

    app = AppTest.from_function(render,default_timeout=30)
    app.session_state['example'] = ask(INTRO+'하나의 입력이 더 최근 자료로 바뀌면 어떤 결과만 다시 계산해야 하나요?')['result']
    app.run()
    assert not app.exception and app.tabs[0].label==REFRESH_TABLE
    assert len(app.get('download_button'))==3
