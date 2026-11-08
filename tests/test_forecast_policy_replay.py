from copy import deepcopy
import csv
from datetime import date,timedelta
import io
import json

import pytest

from clicomap.assistant.conversation import exports,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.planning.documents import fingerprint
from portfolio_support import resources


BASE=('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과 때만 차량 운행제한을 시행하면 '
      '대응 일정과 비용을 비교해줘. 하루 지연, 예측 상한 기준, 예산 5억원, 일당 2천만원.')


def ask(state,text,**kwargs):return respond(state,text,resources(),today='2026-11-08',**kwargs)


def test_replay_matches_independent_schedule_and_never_reads_observations_for_dispatch(monkeypatch):
    def provider(*args,**kwargs):raise AssertionError('Replay is a local calculation')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',provider)
    state=ask(None,BASE,use_llm=True,config=object())
    assert state['result'] is not None,state['clarification']
    result=state['result'];doc=result['document'];replay=doc['policy_replay']
    assert doc['input_clock']['horizon']==2 and doc['display_intent']=='policy_replay'
    assert replay['request']=={'action':'traffic','budget_krw':500_000_000,'daily_cost_krw':20_000_000,'rules':['upper']}
    timestral=next(r for r in replay['scenarios'] if r['model']=='timestral_pm')
    assert (timestral['trigger_days'],timestral['response_days'],timestral['spent_krw'])==(58,25,500_000_000)
    assert (timestral['events_served'],timestral['events_missed_by_rule'],timestral['events_missed_by_budget'])==(2,5,6)
    for row in replay['scenarios']:
        days=[d for d in replay['daily'] if d['model']==row['model'] and d['rule']==row['rule']]
        intended=sorted(d['date'] for d in days if d['forecast']>35)[:25]
        assert intended==[d['date'] for d in days if d['responded']]
        assert len(days)==120 and row['spent_krw']==sum(d['spent_krw'] for d in days)
        assert all(date.fromisoformat(d['date'])-date.fromisoformat(d['latest_observation_date'])==timedelta(days=2) for d in days)
    bundle=exports(result)
    assert len(list(csv.DictReader(io.StringIO(bundle['csv'].decode('utf-8-sig')))))==480
    assert json.loads(bundle['json'])==result and '날짜별 대응·예산' in bundle['html']
    forged=deepcopy(result);forged['document']['policy_replay']['daily'][0]['responded']=True
    forged.pop('seal');forged['seal']=fingerprint(forged)
    with pytest.raises(ValueError):validate_result(forged)


def test_conversation_preserves_separate_inputs_after_cost_edits_and_mixed_clarification():
    initial=ask(None,BASE)
    reduced=ask(initial,'예산을 1억원으로 바꿔줘')
    assert reduced['result'] is not None,reduced['clarification']
    d=reduced['result']['document'];replay=d['policy_replay']
    assert (d['region'],d['start'],d['end'],d['input_clock']['horizon'])==('31140','2026-01-01','2026-04-30',2)
    assert replay['request']['budget_krw']==100_000_000 and replay['request']['daily_cost_krw']==20_000_000
    assert all(row['response_days']<=5 for row in replay['scenarios'])
    ambiguous=ask(reduced,'예산 1억원~2억원 사이로, 일당 1천만원')
    assert not ambiguous['result'] and '범위' in ambiguous['clarification']['prompt']
    resolved=ask(ambiguous,'예산 2억원')
    assert resolved['result'] is not None,resolved['clarification']
    assert resolved['result']['document']['policy_replay']['request']['daily_cost_krw']==10_000_000
    switched=ask(resolved,'사업장 가동조정으로 바꿔줘')
    assert not switched['result'] and '하루 운영비' in switched['clarification']['prompt']
    assert switched['forecast_context']['replay_fields']['budget_krw']==200_000_000


def test_unsupported_threshold_and_extra_schedule_require_confirmation():
    s=ask(None,BASE.replace('예측 상한 기준','고농도 확률 80%가 넘으면'))
    assert not s['result']
    s=ask(s,'PM2.5 35µg/m³ 초과, 확률 말고 예측 상한 기준')
    assert s['result'] is not None,s['clarification']
    weekly=ask(s,'격주로 시행하는 걸로 바꿔줘')
    assert not weekly['result'] and '단일 조치를 하루 단위로만 비교' in weekly['clarification']['choices']
    retry=ask(weekly,'예산 2억원')
    assert not retry['result']
    selected=ask(retry,'단일 조치를 하루 단위로만 비교')
    assert selected['result'] is not None,selected['clarification']
    assert selected['result']['document']['policy_replay']['request']['budget_krw']==200_000_000


def test_trigger_and_effect_constraints_are_confirmed_separately():
    s=ask(None,BASE+' 당일 관측 농도가 35를 초과한 날만 시행하고 SOx는 증가하지 않게 해줘.')
    assert s['result'] is None and '예측값으로 대응하고 관측값으로 채점' in s['clarification']['choices']
    s=ask(s,'예측값으로 대응하고 관측값으로 채점')
    assert s['result'] is None and '효과 제약을 빼고 일정과 비용만 비교' in s['clarification']['choices']
    s=ask(s,'예산 2억원')
    assert s['result'] is None
    s=ask(s,'효과 제약을 빼고 일정과 비용만 비교')
    assert s['result'] is not None,s['clarification']
    assert s['result']['document']['policy_causal_effect_validated'] is False


def test_model_and_period_edits_do_not_replace_ineligible_conditions():
    s=ask(None,BASE)
    s=ask(s,'기존 기상 예측만 비교해줘')
    assert s['result'] is None and '전날 관측' in s['clarification']['prompt']
    s=ask(s,'Timestral만 비교해줘')
    assert [row['model'] for row in s['result']['document']['policy_replay']['scenarios']]==['timestral_pm']
    s=ask(s,'내년에는 예산 3억원으로 바꿔줘')
    assert s['result'] is None and '연도와 월' in s['clarification']['prompt']


def test_history_can_continue_from_reconstructed_schedule():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    state=ask(None,BASE);old=state['result']
    state=ask(state,'예산 1억원')
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,state,{},state['messages'])
    older=next(item for item in store.analyses(owner) if item['revision']==1)
    record=store.load(owner,older['id'],analysis=True)['state']
    assert record['result']==old
    edited=ask(record,'점예측과 예측 상한 비교')
    assert edited['result'] is not None,edited['clarification']
    assert len(edited['result']['document']['policy_replay']['scenarios'])==8


def test_result_view_shows_schedule_and_both_reasons_for_missed_days(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(BASE).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert {'대응 비교','날짜별 일정','근거·가정'}<={tab.label for tab in app.tabs}
    assert {'규칙 미탐','예산으로 놓침','가정 비용(원)'}<=set(app.dataframe[0].value.columns)
    assert len(app.get('download_button'))==3
