from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.forecast_conversation import LATEST,MODELS,RESUME
from clicomap.reporting.forecast_outlook import build_result
from portfolio_support import resources

TODAY='2026-11-04'


def ask(state,text):return respond(state,text,resources(),today=TODAY)


def test_tomorrow_region_reply_and_explicit_archive_choice():
    s=ask(None,'내일 초미세먼지는 얼마나 나빠질까?')
    assert not s['result'] and '어느 시도' in s['clarification']['prompt']
    s=ask(s,'서울 강남구야')
    assert not s['result'] and s['forecast_context']['target_date']=='2026-11-05'
    assert '2026-01-01~2026-05-01' in s['clarification']['prompt']
    s=ask(s,LATEST)
    result=s['result'];validate_result(result)
    assert result['kind']=='forecast' and result['document']['target_date']=='2026-04-30'
    assert result['document']['forecast']['observed']==pytest.approx(15.875)
    assert result['document']['live_forecast'] is False
    assert '과거 재현' in result['summary']
    bundle=exports(result)
    assert json.loads(bundle['json'])==result and '과거 재현' in bundle['html']


def test_target_issue_ambiguous_invalid_dates_and_region_recheck():
    a=ask(None,'서울 강남구 2026년 4월 30일 PM2.5 예측과 실제 관측을 비교해줘')
    b=ask(None,'서울 강남구 2026-04-29 기준 내일 농도와 범위를 보여줘')
    assert a['result']['document']==b['result']['document']
    history=a['result']['document']['history']
    assert max(x['date'] for x in history)=='2026-04-29'
    conflict=ask(None,'서울 강남구 2026년 4월 30일 내일 농도와 범위는?')
    assert not conflict['result'] and '기준일인가요' in conflict['clarification']['prompt']
    fixed=ask(conflict,'2026-04-30 대상일')
    assert fixed['result']['document']==a['result']['document']
    invalid=ask(fixed,'2026-02-30')
    assert not invalid['result'] and '달력에 없는' in invalid['clarification']['prompt']
    assert ask(invalid,'부산 중구')['forecast_context'].get('region') is None


def test_forecast_never_changes_policy_schedule_and_restores_pending_confirmation():
    s=ask(None,'서울 강남구에서 공공지원금 예산 5억원으로 향후 3년간 NOx 감축 정책 조합을 비교해줘')
    original=deepcopy(s)
    s=ask(s,'그럼 내일 초미세먼지 농도는?')
    assert s['route']=='forecast' and s['fields']=={}
    assert s['forecast_policy']['fields']==original['fields']
    assert s['forecast_policy']['clarification']==original['clarification']
    s=ask(s,'울산 남구')
    assert s['forecast_context']['region']=='31140'
    s=ask(s,RESUME)
    assert s['fields']==original['fields'] and s['route']==original['route']
    assert s['clarification']['choices']==original['clarification']['choices']
    assert original['clarification']['prompt'] in s['clarification']['prompt']
    s=ask(s,'예산만 3억원으로 바꿔줘')
    assert s['fields']['region']=='11680' and s['fields']['start']=='2026-11-04'
    assert s['fields']['budget_million']==300 and s['fields']['years']==3


def test_policy_followup_restores_without_forecast_date_leak_and_archives_forecast():
    s=ask(None,'서울 강남구에서 예산 5억원으로 향후 3년간 NOx 정책 조합을 비교해줘')
    s=ask(s,'2026-04-30 강남구 PM2.5 예측과 실제 관측은?')
    assert s['result']['kind']=='forecast'
    s=ask(s,'예산 3억원으로 변경해줘')
    assert s['route']=='portfolio' and s['fields']['start']=='2026-11-04'
    assert s['fields']['budget_million']==300
    assert any(x['result']['kind']=='forecast' for x in s['history'])


def test_threshold_policy_followup_keeps_original_condition_instead_of_fixed_period_run():
    text='내일 고농도일 확률이 80%가 넘으면 울산 남구에서 예산 5억원으로 차량 운행제한과 사업장 가동조정을 이틀 시행하고 싶어'
    s=ask(None,text)
    assert not s['result'] and s['forecast_context']['original_question']==text
    s=ask(s,'관측 농도가 35를 넘는 날만 하고 예산은 3억원으로 줄일게')
    assert not s['result'] and s['forecast_context']['original_question']==text
    assert s['forecast_context']['followups']==['관측 농도가 35를 넘는 날만 하고 예산은 3억원으로 줄일게']
    assert '발령 조건을 무시' in s['clarification']['prompt']
    s=ask(s,'새 질문 서울 강남구에서 예산 2억원으로 3년간 NOx 정책 조합을 비교해줘')
    assert s['route']=='portfolio' and 'forecast_context' not in s
    assert s['fields']['budget_million']==200


@pytest.mark.parametrize('condition',['미세먼지 농도가 35 이상이면','PM2.5 농도가 35를 초과하면','미세먼지가 나쁜 날만'])
def test_conditional_action_paraphrases_do_not_drop_the_trigger(condition):
    text='서울 강남구 '+condition+' 대중교통에 예산 5억원을 지원하고 싶어'
    s=ask(None,text)
    assert not s['result'] and s['forecast_context']['topic']=='conditional'
    assert s['forecast_context']['original_question']==text


def test_model_questions_stay_out_of_health_intake_and_do_not_call_provider(monkeypatch):
    def fail(*args,**kwargs):raise AssertionError('No provider call needed')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',fail)
    s=respond(None,'미세조정하면 고농도 과소예측이 나아져?',resources(),today=TODAY,use_llm=True,config=object())
    assert s['route']=='forecast' and s['forecast_context']['topic']=='models'
    assert '구간 점수' in s['clarification']['prompt']
    assert ask(None,'보일러 지원으로 서울 강남구 주민의 건강편익과 농도 개선을 예측해줘')['route']=='regional_iam'


def test_completed_policy_stays_available_after_many_forecast_results():
    from clicomap.assistant.capacity_intake import REFERENCE
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from fiscal_support import resources as fiscal_resources

    r=fiscal_resources()
    def turn(s,text):return respond(s,text,r,today=TODAY)
    s=turn(None,'서울 강남구 보일러 교체 예산 5천만원이면 몇 가구를 지원하나요?')
    s=turn(s,REFERENCE);original=deepcopy(s['result']);revision=s['revision']
    for day in range(1,13):
        s=turn(s,f'서울 강남구 2026-04-{day:02} PM2.5 예상 범위는?')
        assert s['result']['kind']=='forecast'
    assert len(s['history'])==10 and any(h['revision']==revision for h in s['history'])
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,s,{},s['messages'])
    forecast=next(row for row in store.analyses(owner) if row['revision']==s['revision'])
    reopened=store.load(owner,forecast['id'],analysis=True)['state']
    restored=turn(reopened,RESUME)
    assert restored['result']==original and restored['result_revision']==revision
    assert restored['revision']>reopened['revision'] and restored['clarification'] is None
    store.save(owner,thread,restored,{},restored['messages'])
    assert len([row for row in store.analyses(owner) if row['title']==original['title']])==1
    changed=turn(restored,'예산 1억원으로 바꿔줘')
    assert changed['result']['document']['conditional_quantity_upper']==166
    assert 'result_revision' not in changed
    assert any(h['revision']==revision and h['result']==original for h in changed['history'])
    directly_changed=turn(turn(s,RESUME),'예산 1억원으로 바꿔줘')
    assert any(h['revision']==revision and h['result']==original for h in directly_changed['history'])


def test_legacy_suspended_result_uses_only_a_matching_frozen_request():
    from clicomap.assistant.capacity_intake import REFERENCE
    from fiscal_support import resources as fiscal_resources

    r=fiscal_resources()
    s=respond(None,'서울 강남구 보일러 교체 예산 5천만원이면 몇 가구를 지원하나요?',r,today=TODAY)
    s=respond(s,REFERENCE,r,today=TODAY);original=deepcopy(s['result'])
    s=respond(s,'서울 강남구 2026-04-30 PM2.5 예상 범위는?',r,today=TODAY)
    wrong_seal=deepcopy(s);wrong_seal['forecast_policy']['result_seal']='bad-seal'
    rejected=respond(wrong_seal,RESUME,r,today=TODAY)
    assert rejected['result'] is None and '저장된 결과' in rejected['clarification']['prompt']
    s['forecast_policy'].pop('result_revision');s['forecast_policy'].pop('result_seal')
    assert respond(s,RESUME,r,today=TODAY)['result']==original
    s['forecast_policy']['fields']['budget_million']=100
    assert respond(s,RESUME,r,today=TODAY)['result'] is None


def test_a_fresh_forecast_asks_for_a_region_instead_of_inheriting_one():
    policy=ask(None,'서울 강남구에서 예산 5억원으로 향후 3년간 NOx 정책 조합을 비교해줘')
    forecast=ask(policy,'새 질문 내일 초미세먼지 농도는?')
    assert forecast['route']=='forecast' and forecast['forecast_context']['region'] is None
    assert '어느 시도' in forecast['clarification']['prompt']
    assert ask(forecast,RESUME)['fields']==policy['fields']


def test_probability_and_requested_interval_are_not_invented_from_90_percent_range():
    s=ask(None,'서울 강남구 2026-04-30 PM2.5 예상 범위는?')
    saved=deepcopy(s['result']['document'])
    s=ask(s,'그럼 고농도일 확률은?')
    assert not s['result'] and s['forecast_context']['topic']=='probability'
    assert '정확한 확률을 계산하지 않습니다' in s['clarification']['prompt']
    s=ask(s,'95% 예측구간으로 바꿔줘')
    assert not s['result'] and '별도 보정' in s['clarification']['prompt']
    s=ask(s,'90% 기준으로 볼게요')
    assert s['result']['document']==saved


def test_resealed_forecast_values_and_target_observation_leak_are_rejected():
    s=ask(None,'서울 강남구 2026-04-30 PM2.5 예측과 실제 관측을 비교해줘')
    forged=deepcopy(s['result']['document']);forged['forecast']['center']+=1
    with pytest.raises(ValueError,match='실제 보유 원장'):
        validate_result(build_result(forged,'서울 강남구 2026-04-30 예측'))
    forged=deepcopy(s['result']['document'])
    forged['history'].append(dict(date='2026-04-30',pm25=15.9))
    with pytest.raises(ValueError,match='목표일 관측'):build_result(forged,'leak')


def test_missing_isolated_data_is_not_replaced_with_repository_archive(monkeypatch,tmp_path):
    monkeypatch.setenv('CLICOMAP_DATA_ROOT',str(tmp_path/'isolated'))
    s=ask(None,'서울 강남구 2026-04-30 PM2.5 예상 범위는?')
    assert not s['result'] and s['forecast_context']['target_date']=='2026-04-30'
    assert '자료를 열지 못했습니다' in s['clarification']['prompt']


def test_saved_forecast_history_retains_policy_context_without_session_credentials():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    s=ask(None,'서울 강남구에서 예산 5억원으로 향후 3년간 NOx 정책 조합을 비교해줘')
    prior=deepcopy(s['fields'])
    s=ask(s,'2026-04-30 강남구 PM2.5 예측과 실제 관측은?')
    s['api_key']='must-not-save'
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,s,{},s['messages'])
    payload=store.load(owner,thread)
    assert payload['state']['forecast_policy']['fields']==prior
    assert 'must-not-save' not in json.dumps(payload)
    assert payload['state']['result']==s['result']
