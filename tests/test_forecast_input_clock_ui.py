import json
from copy import deepcopy

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.reporting.forecast_input_clock import build
from clicomap.planning.forecast_input_clock import DEFAULT


def test_clock_result_and_history_keep_selected_horizon_after_reopening(tmp_path):
    from clicomap.assistant.conversation import new_state,respond
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    data=resources();state=respond(None,'서울 강남구2025년 관측자료가 하루 지연될 때 선형 회귀의 PM2.5 예측 오차는?',data,today='2026-11-05')
    first=deepcopy(state['result']);state=respond(state,'2026년1월부터4월까지는?',data,today='2026-11-05')
    owner,thread=new_id(),new_id();store=HistoryStore(tmp_path/'clock.sqlite3');store.save(owner,thread,state,{},state['messages'])
    record=next(row for row in store.analyses(owner) if '과거 예측' in row['title'] and store.load(owner,row['id'],analysis=True)['state']['result']['seal']==first['seal'])
    restored=store.load(owner,record['id'],analysis=True)['state']
    assert restored['forecast_context']['input_clock']['horizon']==2
    result=respond(restored,'2026년1월부터4월까지는?',data,today='2026-11-05')['result']
    assert result['document']['input_clock']['horizon']==2 and result['document']['focus']['reference']=='ridge_pm'


def test_verified_clock_exports_cache_once_and_reject_a_resealed_false_score(monkeypatch):
    from clicomap.dashboard import verified_export_cache as cache
    from clicomap.assistant import conversation
    from clicomap.planning.documents import fingerprint
    cache._cached.clear();result=build('11680','2026-05-02','2026-05-02','PM2.5 오차',input_clock=DEFAULT)
    original=conversation.exports;calls=[]
    def tracked(r):calls.append(r['seal']);return original(r)
    monkeypatch.setattr(conversation,'exports',tracked)
    one=cache.forecast_bundle(result);assert one==cache.forecast_bundle(deepcopy(result)) and len(calls)==1
    bad=deepcopy(result);bad['document']['reference_comparison']['difference']['mae']=0
    bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError):cache.forecast_bundle(bad)
    cache._cached.clear()


def test_graph_keeps_calendar_gaps_and_does_not_join_regions():
    from clicomap.dashboard.forecast_input_clock_answer import series_figure
    row=dict(region='11680',date=pd.Timestamp('2026-05-01'),lower=10.,upper=30.,predicted=20.,observed=21.)
    f=pd.DataFrame([dict(row,horizon=h,date=t) for h in (1,2) for t in pd.to_datetime(['2026-05-01','2026-05-03'])])
    fig=series_figure(f)
    assert len(fig.data[0].x)==3 and pd.isna(fig.data[0].y[1])
    with pytest.raises(ValueError):series_figure(pd.concat([f,f.assign(region='11110')]))
    single=series_figure(f.loc[f.date.eq(pd.Timestamp('2026-05-01'))]);assert single.layout.xaxis.type=='category'


def test_clock_conversation_reaches_compact_result_and_exports_without_real_llm(monkeypatch,tmp_path):
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    owner=new_id();store=HistoryStore(tmp_path/'clock-ui.sqlite3')
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True));monkeypatch.setattr(ui,'HistoryStore',lambda *a:store)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()
    app.chat_input(key='cw_message').set_value('서울 강남구2026년5월2일 관측자료가 하루 지연될 때 Timestral PM 단독 PM2.5 예측 오차는?').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['result']['document']['input_clock']['horizon']==2
    assert [t.label for t in app.tabs]==['입력 시점 비교','질문 기준·고농도','예측·관측','근거·계산시간']
    assert len(app.dataframe[0].value)==4 and len(app.get('download_button'))==3 and len(app.chat_input)==1
    app.chat_input(key='cw_message').set_value('지연 없이 비교해줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['input_clock']['horizon']==1
    app.segmented_control(key='cw_view').set_value('모형 검증').run()
    assert not app.exception
    current=next(tab for tab in app.tabs if tab.label=='이번 질문 검토')
    assert '동결 예측4종' in str(current.dataframe[0].value)


def test_compute_cost_question_changes_purpose_without_losing_region_clock_or_reference():
    from clicomap.assistant.conversation import respond,exports
    from scripts.research.audit_question_flows import resources
    data=resources();s=respond(None,'서울 강남구2025년 관측자료가 하루 지연될 때 비선형 회귀 PM2.5 예측 오차는?',data,today='2026-11-05')
    s=respond(s,'계산시간도 알려줘',data,today='2026-11-05');out=s['result'];d=out['document']
    assert d['display_intent']=='compute_cost' and d['input_clock']['horizon']==2 and d['focus']['reference']=='boosted_pm'
    measured=next(r for r in d['cost']['records'] if r['model']=='boosted_pm' and r['horizon']==2)
    assert out['metrics'][0]['value']==measured['single_median_ms'] and '금전적 운영비가 아닙니다' in out['summary']
    assert json.loads(exports(out)['json'])==out
    s=respond(s,'관측농도35이상인 날 포함률은?',data,today='2026-11-05')
    assert s['result']['document']['display_intent']=='accuracy' and s['result']['document']['input_clock']['horizon']==2
