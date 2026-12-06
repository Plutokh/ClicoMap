from copy import deepcopy
import json
from math import exp, log

import pytest

from clicomap.assistant.conversation import respond, exports
from clicomap.assistant import regional_iam_conversation as intake
from clicomap.assistant.conversation_models import validate_result

R={'regions':[{'code':'11680','name':'서울특별시 강남구'}]}


def ask(s,text,**kwargs):return respond(s,text,R,today='2026-10-30',**kwargs)


@pytest.mark.parametrize('name',list(intake.REGIONS.values()))
def test_public_case_routes_and_replays_every_receptor(name):
    s=ask(None,name+' 공개 연간 사례의 건강편익과 농도 변화를 보여줘')
    result=s['result'];assert result and result['kind']=='regional_iam'
    assert result['metrics'][0]['value']>0
    assert result['tables']['선택 권역의 공개 사례 계산']
    validate_result(result)
    assert json.loads(exports(result)['json'])==result
    assert '실제 회피 사망 관측치가 아니' in result['summary']


@pytest.mark.parametrize('question',[
    '서울 공개 연간 사례 건강편익', '수도권 공개 사례를 이틀로 계산',
    '수도권 공개 사례로 3년 건강편익', '수도권 공개 사례에서 어린이 건강편익',
    '수도권 공개 사례 전체 주민 건강편익', '수도권 공개 사례 40세 이상 건강편익',
    '제주 공개 사례의 건강편익', '수도권 공개 사례 O3 건강편익',
    '수도권 공개 연간 사례에 예산 5억원 적용해서 건강편익',
    '수도권 공개 연간 사례에서 감축률 10%의 최대 건강편익'])
def test_incompatible_scope_needs_explicit_selection(question):
    s=ask(None,question)
    assert not s['result'] and '권역' in s['clarification']['prompt']
    s=ask(s,'수도권 공개 사례')
    assert s['result'] and '65세 이상' in s['result']['summary']
    assert question in s['result']['document']['question']


def test_new_project_clarifies_without_turning_budget_into_health():
    text='서울 강남구에서 5억원으로 이틀간 차량 규제하면 건강편익은?'
    s=ask(None,text);assert s['clarification']['choices']==[intake.PUBLIC,intake.PROJECT]
    s=ask(s,intake.PROJECT);assert '대상' in s['clarification']['prompt']
    s=ask(s,'전체 주민')
    assert s['result']['metrics']==[]
    assert '5억원' in str(s['result']['inputs']) and '이틀' in str(s['result']['inputs'])
    assert '확정 계산하지 않았' in s['result']['summary']
    assert len(s['result']['tables']['이번 질문에 필요한 연결'])==4


@pytest.mark.parametrize('question',[
    '서울 강남구에서 차량 NOx 감축을 두 배로 하면 오존 효과가 비례할까요?',
    '서울 강남구의 산업 VOC와 차량 NOx를 줄일 때 O₃ 농도는 어떻게 달라져요?',
])
def test_ozone_question_keeps_the_endpoint_after_a_period_reply(question):
    pending=ask(None,question)
    assert pending['fields']['iam_request']['region']==['서울특별시 강남구']
    assert '오존' in pending['clarification']['prompt'] and '기간' in pending['clarification']['prompt']
    result=validate_result(ask(pending,'2027년 여름입니다.')['result'])
    assert result['document']['context']['outcome_focus']=='ozone'
    assert not result['metrics'] and result['document']['scope_pending']
    assert any('오존 모의' in row['현재상태'] for row in result['tables']['이번 질문에 필요한 연결'])


def test_ozone_only_as_a_constraint_or_exclusion_does_not_route_to_an_ozone_assessment():
    assert not intake.requests_assessment('오존이 증가하지 않는 조건에서 NOx를 최대한 감축해줘.')
    assert not intake.requests_assessment('오존은 제외하고 다른 정책의 NOx 배출량을 비교해줘.')


def test_project_evidence_opens_observations_without_public_health_totals_first():
    from streamlit.testing.v1 import AppTest

    state=ask(None,'서울 강남구에서 5억원으로 이틀간 차량 규제하면 건강편익은?')
    state=ask(ask(state,intake.PROJECT),'전체 주민')
    app=AppTest.from_string(
        'import streamlit as st\nfrom clicomap.dashboard.regional_iam import render\n'
        'render(st.session_state.project, compact=True)',default_timeout=45)
    app.session_state['project']=state
    app.run()
    assert not app.exception and not app.metric
    assert app.tabs[0].label=='과거 관측'
    assert any(tab.label=='공개 연구 건강·편익' for tab in app.tabs)
    assert any('권역 단위' in caption.value for caption in app.caption)


def test_project_followup_retains_previous_conditions():
    old=dict(messages=[],fields={'region':'11680','years':3},route='pathway',clarification=None,result=None,revision=0,history=[],question='서울 강남구에서 3년간 보일러 지원',interpreter='local')
    s=ask(old,'주민 건강편익도 알고 싶어')
    s=ask(s,intake.PROJECT)
    assert '대상' in s['clarification']['prompt']
    s=ask(s,'65세 이상')
    assert '서울' in str(s['result']['inputs']) and '3년' in str(s['result']['inputs'])
    assert old['fields']=={'region':'11680','years':3}


def test_generic_scope_words_are_not_regions_and_pig_farming_is_not_money(monkeypatch):
    text = '서울 강남구 양돈 사업에서 주민이 마시는 초미세먼지 농도를 보고 싶어요.'
    state = ask(None, text)
    expected = state['fields']['iam_request']['region']
    assert '돈' not in state['fields']['iam_request']['outcome']
    from clicomap.assistant import provider
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: {
        'spans': [{'kind': 'region', 'quote': '지역별'}],
    })
    state = ask(state, '지역별 인구는 실제 집계치로 쓰고 싶어요.', use_llm=True, config=object())
    assert state['fields']['iam_request']['region'] == expected


def test_concentration_only_does_not_ask_unnecessary_health_population():
    s=ask(None,'내년 서울 신규 정책의 대기농도 예측과 과거 관측을 비교해줘')
    assert s['result'] and not s['result']['metrics']
    assert '내년' in str(s['result']['inputs'])


def test_policy_to_resident_pm25_and_health_evidence_use_concentration_scope():
    state=ask(None,'서울 강남구에서 보일러 교체로 줄인 질소산화물이 주민이 마시는 초미세먼지로 얼마나 이어지나요?')
    revised=ask(state,'일단 농도까지 보고 건강은 자료가 있는지 알려주세요.')
    context=revised['fields']['iam_request']
    assert revised['route']=='regional_iam' and context['mode']=='project'
    assert context['region']==state['fields']['iam_request']['region'] and context['implementation']
    assert context['outcome_focus']=='concentration' and context['health_evidence_only']
    assert '공개 역학계수' in revised['clarification']['prompt'] and '기간' in revised['clarification']['prompt']
    completed=ask(revised,'사업과 농도 비교 기간은 올해 12월부터 3개월입니다.')
    result=validate_result(completed['result'])
    assert result['document']['context']['period']==['올해 12월부터 3개월']
    assert not result['metrics'] and '농도 변화의 근거' in result['title']
    assert '정책 적용·미적용' in result['summary'] and '공개 역학계수' in result['summary']


def test_factory_and_ship_resident_concentration_keeps_the_requested_outcome():
    from streamlit.testing.v1 import AppTest

    resources={'regions':[{'code':'28200','name':'인천광역시 남동구'}]}
    text='인천 남동구에서 공장 먼지와 선박의 황산화물을 함께 줄이면 주민이 마시는 초미세먼지가 얼마나 달라질까요?'
    state=respond(None,text,resources,today='2026-12-02')
    assert state['route']=='regional_iam' and not state['result']
    assert state['fields']['iam_request']['outcome_focus']=='concentration'
    assert all(term in state['clarification']['prompt'] for term in ('µg/m³','머무는','기간'))
    state=respond(state,'정책 시행과 평가 기간은 2027년 1월부터 3개월입니다.',resources,today='2026-12-02')
    assert state['result']['kind']=='regional_iam' and not state['result']['metrics']
    app=AppTest.from_string(
        'import streamlit as st\nfrom clicomap.dashboard.compact_regional_iam import render_result\n'
        'from clicomap.dashboard.conversation_workspace import _condition_input_table\n'
        'render_result(st.session_state.result)\n_condition_input_table(st.session_state.result)',
        default_timeout=45)
    app.session_state['result']=state['result']
    app.run()
    assert not app.exception and [tab.label for tab in app.tabs]==['필요 자료','계산 범위']
    assert any('2027년 1월부터 3개월' in node.proto.body for node in app.get('html'))


def test_provider_recovers_omitted_outcome_choices(monkeypatch):
    from clicomap.assistant import provider

    first=ask(None,'서울 강남구에서 보일러 교체로 줄인 질소산화물이 주민이 마시는 초미세먼지로 얼마나 이어지나요?')
    calls=[]

    def confirm(_,payload,__,**kwargs):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']] if len(calls)>1 else []}

    monkeypatch.setattr(provider,'request_json',confirm)
    state=ask(first,'일단 농도까지 보고 건강은 자료가 있는지 알려주세요.',use_llm=True,config=object())
    assert {row['key'] for row in calls[0]['source_inputs']}=={'concentration','health_evidence'}
    assert 'validation_feedback' in calls[1] and state['extraction']['interpreter']=='compatible_llm'
    assert state['fields']['iam_request']['health_evidence_only']


def test_negation_and_changed_scope_never_reuse_stale_numbers():
    s=ask(None,'수도권 공개 사례 건강편익');old=s['result']
    s=ask(s,'어린이로 바꿔줘')
    assert not s['result'] and s['history'][-1]['result']==old
    s=ask(s,'공개 사례 말고 새 사업으로')
    assert s['fields']['iam_request']['mode']=='project' and not s['result']
    s=ask(s,'새 질문 실내 정화 모델')
    assert s['route']!='regional_iam' and 'iam_request' not in s['fields']


def test_ai_extracts_only_quotes_and_one_call(monkeypatch):
    from clicomap.assistant import provider
    calls=[]
    def fake(instructions,payload,schema,**kwargs):
        calls.append(payload)
        assert '계산 숫자' in instructions and '대기모형 실험' in instructions
        return {'spans':[{'kind':'region','quote':'수도권'},{'kind':'outcome','quote':'건강편익'}]}
    monkeypatch.setattr(provider,'request_json',fake)
    s=ask(None,'수도권 공개 연간 사례 건강편익',use_llm=True,config=object())
    assert s['result'] and s['interpreter']=='compatible_llm' and len(calls)==1
    assert len(s['extraction']['proposals'])==2
    assert s['result']==ask(None,'수도권 공개 연간 사례 건강편익')['result']


@pytest.mark.parametrize('bad',[
    {'spans':[{'kind':'region','quote':'존재하지 않는 지역'}]},
    {'spans':[{'kind':'effect','quote':'수도권'}]},
    {'spans':[{'kind':'region','quote':'수도권','value':100}]},
    {'spans':[{'kind':'region','quote':'수도권'}]*2}])
def test_bad_ai_cannot_inject_numbers_or_expand_scope(monkeypatch,bad):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:bad)
    s=ask(None,'수도권 공개 연간 사례 건강편익',use_llm=True,config=object())
    assert s['interpreter']=='local_fallback' and s['result']
    assert s['result']['metrics'][0]['value']==pytest.approx(43.186335498533516)


def test_timeout_falls_back_and_choices_do_not_call_llm(monkeypatch):
    from clicomap.assistant import provider
    calls=[]
    def timeout(*a,**kw):calls.append(True);raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',timeout)
    s=ask(None,'주민 건강편익을 알고 싶어',use_llm=True,config=object())
    assert s['interpreter']=='local_fallback'
    s=ask(s,intake.PUBLIC,use_llm=True,config=object())
    s=ask(s,'수도권 공개 사례',use_llm=True,config=object())
    assert len(calls)==1 and s['result']


def test_place_only_reply_to_new_health_assessment_does_not_call_llm(monkeypatch):
    from clicomap.assistant import provider

    state = ask(None, '신규 정책의 주민 건강편익을 확인하려면 무엇이 필요한가요?')
    assert '어느 지역' in state['clarification']['prompt']
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: pytest.fail('A complete region reply must not call AI'))
    state = ask(state, '강남구요', use_llm=True, config=object())
    assert state['interpreter'] == 'local'
    assert state['fields']['iam_request']['region'] == ['강남구요']
    assert '기간' in state['clarification']['prompt']


def test_result_and_history_are_reproducible_and_tamper_detected(tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    s=ask(None,'수도권 공개 연간 사례 건강편익');original=deepcopy(s['result'])
    s=ask(s,'호남 공개 사례')
    store=HistoryStore(tmp_path/'history.sqlite3');owner,thread=new_id(),new_id()
    store.save(owner,thread,s,{},s['messages'])
    assert len(store.analyses(owner))==2
    old=next(x for x in store.analyses(owner) if x['revision']==1)
    loaded=store.load(owner,old['id'],analysis=True)
    assert loaded['state']['result']==original
    assert exports(loaded['state']['result'])==exports(original)
    broken=deepcopy(original);broken['metrics'][0]['value']=999
    from clicomap.planning.documents import fingerprint
    broken.pop('seal');broken['seal']=fingerprint(broken)
    with pytest.raises(ValueError):validate_result(broken)


def test_escaped_report_and_missing_material(monkeypatch):
    s=ask(None,'수도권 공개 사례 건강편익 <script>alert(1)</script>')
    html=exports(s['result'])['html']
    assert '<script>alert' not in html and '&lt;script&gt;' in html
    from clicomap.data_access import regional_iam
    monkeypatch.setattr(regional_iam,'load_regional_iam',lambda:(_ for _ in ()).throw(ValueError('source changed')))
    s=ask(None,'수도권 공개 사례 건강편익')
    assert not s['result'] and '버전' in s['clarification']['prompt']


HEALTH_OPEN='수도권 공개 연간 사례의 건강편익과 농도 변화를 보여줘'
HEALTH_VALUE='사망위험 가치를 10억원/명으로 바꿔줘.'
HEALTH_RISK='위험비를 1.04로 바꿔줘.'
HEALTH_GAIN='연평균 PM2.5가 1.5µg/m³ 줄면 어떻게 돼?'
HEALTH_LOSS='연평균 PM2.5가 1µg/m³ 증가한다고 가정해줘.'
HEALTH_RESET='원래 값으로 돌아가자.'


@pytest.mark.parametrize(('question','key','value','delta','hr','vsl'),[
    (HEALTH_VALUE,'valuation',1000,-2,1.023,1000),
    (HEALTH_RISK,'risk',1.04,-2,1.04,842.5591128071599),
    (HEALTH_GAIN,'exposure',-1.5,-1.5,1.023,842.5591128071599),
    (HEALTH_LOSS,'exposure',1,1,1.023,842.5591128071599),
])
def test_health_sensitivity_has_one_changed_input_and_reports_engine_values(question,key,value,delta,hr,vsl):
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.model_input_policy import rows

    opening=ask(None,HEALTH_OPEN);before=deepcopy(opening['result'])
    state=ask(opening,question);result=state['result'];doc=result['document'];comparison=doc['sensitivity']
    assert comparison['input']['key']==key and comparison['input']['value']==value
    assert comparison['input']['quote'] in question
    assert doc['assessment']==before['document']['assessment']
    case=comparison['assessment']; row=next(r for r in case['rows'] if r['region']=='SMA')
    assert row['delta_pm25_ug_m3']==delta and case['request']['risk']['central']==hr
    assert row['population']==4_500_000 and row['reference_expected_deaths']==9517.5
    expected=4_500_000*211.5/100_000*(1-exp(log(hr)/10*delta))
    assert comparison['scenario']['deaths']==pytest.approx(expected)
    assert comparison['scenario']['benefit']==pytest.approx(expected*vsl/100)
    if key=='valuation':
        assert comparison['difference']['deaths']==0
    assert any(row['처리 방식']=='사용자 가정 · 민감도' for row in rows(result))
    applied,steps,shown=build(result)
    assert applied[0].label.startswith('변경 · ') and any('2024' in step.label for step in steps)
    assert len(shown)==2 and all('→' in entry.label for entry in shown)
    validate_result(json.loads(exports(result)['json']))


def test_second_health_sensitivity_compares_to_public_and_reset_removes_the_assumption():
    start=ask(None,HEALTH_OPEN)
    risk=ask(start,HEALTH_RISK)
    money=ask(risk,HEALTH_VALUE)
    assert money['result']['document']['sensitivity']['difference']['deaths']==0
    assert money['history'][-1]['result']==risk['result']
    returned=ask(money,HEALTH_RESET)
    assert 'sensitivity' not in returned['result']['document'] and returned['result']['metrics']==start['result']['metrics']


@pytest.mark.parametrize(('question','wording'),[
    ('위험비를 1.04~1.06으로 바꿔줘.','값과 단위를 하나'),
    ('위험비를 1.04와 1.06으로 바꿔줘.','값과 단위를 하나'),
    ('PM2.5 농도가 1.5µg/m³ 하락한다고 가정해서 건강편익을 계산','연평균'),
    ('연평균 PM2.5 농도를 1.5µg/m³로 바꿔줘.','오르는지 내려가는지'),
    ('위험비를 5µg/m³당 1.04로 바꿔줘.','10µg/m³당'),
    ('위험비 1.04배가 아니라고 했어요.','적용할지'),
    ('사망위험 가치를 10억원/가구로 바꿔줘.','1명'),
    ('2025년 가격으로 사망위험 가치를 10억원/명으로 바꿔줘.','2024년 가격'),
    ('이틀 동안 연평균 PM2.5가 0.5µg/m³ 줄면?','연간·65세 이상'),
    ('서울 강남구에서 위험비를 1.04로 바꿔줘.','5개 권역'),
])
def test_sensitivity_rejects_ambiguous_scope_units_and_alternatives(question,wording):
    state=ask(ask(None,HEALTH_OPEN),question)
    assert state['result'] is None and wording in state['clarification']['prompt']


def test_sensitivity_keeps_a_quoted_assumption_while_asking_for_its_receptor(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    state=ask(None,'5개 권역 합계 공개 연간 사례의 건강편익')
    held=ask(state,HEALTH_GAIN)
    assert held['result'] is None and '단일 권역' in held['clarification']['prompt']
    calls=[]
    def fake(_instructions,payload,schema,**opts):
        calls.append(payload)
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        assert set(payload) <= {'question','source_inputs','validation_feedback'}
        return dict(input_ids=[item['id'] for item in payload['source_inputs']])
    monkeypatch.setattr(provider,'request_json',fake)
    after=ask(held,'호남권',use_llm=True,config=object())
    assert len(calls)==1 and applied_ai_inputs(after)==2 and 'ai_reply' not in after
    assert after['result']['document']['context']['selected_region']=='HN'
    assert after['result']['document']['sensitivity']['input']['value']==-1.5


def test_unconfirmed_sensitivity_never_runs_with_local_values(monkeypatch):
    from clicomap.assistant import provider
    def fail(*args,**opts):
        raise provider.ProviderError('timeout')
    opening=ask(None,HEALTH_OPEN)
    monkeypatch.setattr(provider,'request_json',fail)
    state=ask(opening,HEALTH_RISK,use_llm=True,config=object())
    assert state['result'] is None and state['extraction']['interpreter']=='llm_rejected'
    assert state['history'][-1]['result']==opening['result']
