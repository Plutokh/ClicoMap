from copy import deepcopy

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest


def test_year_only_initial_event_question_and_history_restore_all_conditions(tmp_path):
    from clicomap.assistant.conversation import respond
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    data=resources();state=respond(None,'울산 남구2025년 PM2.5 고농도 미탐은?',data,today='2026-11-05')
    assert state['result']['document']['display_intent']=='decision'
    state=respond(state,'관측농도40이상인 날의 상한 기준으로 볼게',data,today='2026-11-05')
    state=respond(state,'관측자료가 하루 지연되면?',data,today='2026-11-05');first=deepcopy(state['result'])
    state=respond(state,'2026년1월부터4월까지는?',data,today='2026-11-05')
    owner,thread=new_id(),new_id();store=HistoryStore(tmp_path/'regional.sqlite3');store.save(owner,thread,state,{},state['messages'])
    saved=next(store.load(owner,r['id'],analysis=True) for r in store.analyses(owner) if store.load(owner,r['id'],analysis=True)['state']['result']['seal']==first['seal'])
    old=saved['state'];assert old['forecast_context']['review_regional_mode']
    assert old['forecast_context']['review_decision']['threshold']==40 and old['forecast_context']['input_clock']['horizon']==2
    out=respond(old,'2026년3월만 볼게',data,today='2026-11-05')['result']['document']
    assert out['region']=='31140' and out['input_clock']['horizon']==2 and out['decision']['operator']=='ge' and out['decision']['rule']=='upper'


def test_cached_exports_replay_regional_data_and_reject_a_resealed_fake(monkeypatch):
    from clicomap.reporting.regional_forecast import build
    from clicomap.planning.forecast_input_clock import DEFAULT
    from clicomap.dashboard import verified_export_cache as cache
    from clicomap.assistant import conversation
    from clicomap.planning.documents import fingerprint
    cache._cached.clear();out=build('31140','2026-03-01','2026-03-31','미탐',input_clock=DEFAULT,display_intent='decision')
    original=conversation.exports;calls=[]
    def tracked(r):calls.append(r['seal']);return original(r)
    monkeypatch.setattr(conversation,'exports',tracked)
    assert cache.forecast_bundle(out)==cache.forecast_bundle(deepcopy(out)) and len(calls)==1
    bad=deepcopy(out);bad['document']['daily'][0]['alert_upper']=not bad['document']['daily'][0]['alert_upper'];bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError):cache.forecast_bundle(bad)
    cache._cached.clear()


def test_regional_graphs_keep_gaps_and_do_not_invent_a_weather_second_horizon():
    from clicomap.dashboard.regional_forecast_answer import series_figure
    row=dict(region='31140',horizon=1,lower=10.,upper=30.,predicted=20.,observed=21.)
    f=pd.DataFrame([dict(row,date=d) for d in pd.to_datetime(['2025-01-01','2025-01-03'])])
    graph=series_figure(f);assert len(graph.data)==4 and len(graph.data[0].x)==3 and pd.isna(graph.data[0].y[1])
    with pytest.raises(ValueError):series_figure(pd.concat([f,f.assign(region='26440')]))
    assert series_figure(f.iloc[[0]]).layout.xaxis.type=='category'


def test_actual_compact_workspace_uses_purpose_tabs_and_has_downloads(monkeypatch,tmp_path):
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    owner=new_id();store=HistoryStore(tmp_path/'regional-ui.sqlite3')
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True));monkeypatch.setattr(ui,'HistoryStore',lambda *a:store)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()
    app.chat_input(key='cw_message').set_value('울산 남구2026년1월부터4월까지 PM2.5 고농도 급상승일의 미탐은?').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    d=app.session_state['cw_state']['result']['document'];assert d['display_intent']=='decision' and d['region']=='31140'
    assert [t.label for t in app.tabs]==['모델·자료 시점','질문 조건','미탐·오탐','예측·관측','근거·계산시간']
    assert len(app.dataframe[0].value)==5 and len(app.chat_input)==1 and len(app.get('download_button'))==3
    app.chat_input(key='cw_message').set_value('상한 기준으로 볼게').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['decision']['rule']=='upper'
    app.chat_input(key='cw_message').set_value('오탐 날짜도 보여줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['decision']['view']=='false_alarms'
    app.chat_input(key='cw_message').set_value('오차와 계산시간을 같이 비교해줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['display_intent']=='tradeoff'
    comparison=app.dataframe[0].value
    assert {'평균절대오차', '범위 포함', '진입일 미탐 / 실제 진입', '오탐', '1건 추론(ms)'} <= set(comparison.columns)
    assert (comparison['1건 추론(ms)']=='미측정').sum()==1
