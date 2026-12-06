"""One financial record reaches source trace, downloads, and reopened history."""
from copy import deepcopy
import csv,io,json
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.interpretation import create as trace
from clicomap.assistant.capacity_intake import REFERENCE
from clicomap.assistant.conversation_models import validate_result
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.municipal_brief import create,exports as review_exports,validate
from clicomap.planning.documents import fingerprint
from fiscal_support import resources
from municipal_support import context

QUESTION='서울 강남구 보일러 지원계획100가구, 신청40가구이고 예산5천만원으로 몇 가구를 지원할 수 있나요?'


def calculation(question=QUESTION):
    r=resources();s=respond(new_state(),question,r,today='2026-10-29')
    s=respond(s,REFERENCE,r,today='2026-10-29');assert s['result'],s['clarification']
    return s,r


def test_replay_report_trace_and_history_keep_financial_and_application_roles(tmp_path):
    s,r=calculation();result=s['result'];review=create(result,context(),trace(result,s['extraction']))
    bundle=review_exports(review);assert validate(review)==review and json.loads(bundle['json'])==review
    assert '49,800,000' in bundle['html'] and '10,000,000' in bundle['html']
    assert '신청 가구 수' in bundle['html'] and '지원 적격 상한' in bundle['html'] and '과거 관측' in bundle['html']
    assert '지원 물량' in bundle['csv'].decode('utf-8-sig')
    assert json.loads(exports(result)['json'])==result
    csv_rows=list(csv.reader(io.StringIO(exports(result)['csv'].decode('utf-8-sig'))))
    assert all(row[2]!='' for row in csv_rows[1:])
    rows=review['interpretation']['rows'];assert any(x['항목']=='보일러 지원 신청 가구 수' and x['계산전달값']==40 for x in rows)
    store=HistoryStore(tmp_path/'capacity.sqlite3');owner,thread=new_id(),new_id()
    store.save(owner,thread,s,{str(s['revision']):review},s['messages'])
    restored=store.load(owner,thread);assert restored['state']==s and restored['reviews'][str(s['revision'])]==review
    assert validate_result(restored['state']['result'])==result


def test_report_escapes_question_and_rehashed_display_tampering_is_rejected():
    s,r=calculation(QUESTION+" <script>alert('x')</script>");result=s['result'];html=exports(result)['html']
    assert '<script>' not in html and '&lt;script&gt;' in html
    changed=deepcopy(result);changed['metrics'][0]['value']+=1;changed.pop('seal');changed['seal']=fingerprint(changed)
    with pytest.raises(ValueError):validate_result(changed)


def test_earlier_reconstructed_capacity_analysis_preserves_region_and_budget_on_followup(tmp_path):
    s,r=calculation('서울 강남구 보일러 지원에5천만원이면 몇 가구를 지원할 수 있나요?')
    earlier_seal=s['result']['seal']
    s=respond(s,'신청40가구이고 계획100가구예요',r,today='2026-10-29')
    store=HistoryStore(tmp_path/'earlier-capacity.sqlite3');owner,thread=new_id(),new_id()
    # Save only the later state, exercising reconstruction from state.history.
    store.save(owner,thread,s,{},s['messages'])
    analyses=[store.load(owner,row['id'],analysis=True)['state'] for row in store.analyses(owner)]
    restored=next(state for state in analyses if state['result']['seal']==earlier_seal)
    assert restored['route']=='portfolio'
    updated=respond(restored,'지원 단가를50만원으로 바꾸면 몇 가구를 지원하나요?',r,today='2026-10-29')
    assert updated['result'],updated['clarification']
    request=updated['result']['document']['request']
    assert request['region']=='11680' and request['budget_krw']==50_000_000
    assert request['applicant_quantity'] is None and request['requested_quantity'] is None
    assert updated['result']['document']['conditional_quantity_upper']==100


def test_real_chat_auto_results_downloads_and_reopen_count_record(monkeypatch,tmp_path):
    owner=new_id();path=tmp_path/'capacity-history.sqlite3'
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda location=None:HistoryStore(path) if location else HistoryStore())
    a=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    a.session_state['llm_api_key']='synthetic-only'
    a.chat_input(key='cw_message').set_value(QUESTION).run()
    next(b for b in a.button if b.label==REFERENCE).click().run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    result=deepcopy(a.session_state['cw_state']['result']);assert result['kind']=='capacity'
    assert a.metric[0].value=='83가구분' and not a.get('download_button')
    assert any(m.label=='당초 계획 부족액' and m.value=='10,000,000원' for m in a.metric)
    assert any('당초100가구계획은유지' in c.value.replace(' ','') for c in a.caption)
    a.button(key='cw_result_details').click().run()
    assert {'신청·적격·계획','과거 관측','근거·가정'}<={t.label for t in a.tabs}
    a.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert {b.key for b in a.get('download_button')}=={'cw_html','cw_csv','cw_json'}
    thread=a.session_state['cw_thread_id'];a.button(key='cw_new').click().run()
    assert not a.session_state['cw_state']['messages'] and a.session_state['llm_api_key']=='synthetic-only'
    a.button(key='cw_recent_'+thread).click().run();a.button(key='cw_show_result').click().run()
    assert not a.exception and a.session_state['cw_state']['result']==result
    assert a.metric[0].value=='83가구분'



def test_result_screen_returns_from_forecast_to_the_same_policy_record(monkeypatch):
    from clicomap.assistant.forecast_conversation import RESUME

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value('서울 강남구 보일러 지원에 예산5천만원이면 몇 가구를 지원할 수 있나요?').run()
    next(b for b in app.button if b.label==REFERENCE).click().run()
    initial=deepcopy(app.session_state['cw_state']);revision=str(initial['revision'])
    review=deepcopy(app.session_state['cw_reviews'][revision])
    app.chat_input(key='cw_message').set_value('서울 강남구 2026-04-30 PM2.5 예상 범위는?').run()
    assert app.session_state['cw_state']['result']['kind']=='forecast' and app.session_state['cw_view']=='결과'
    assert app.button(key='cw_forecast_resume').label==RESUME
    app.button(key='cw_forecast_resume').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['result']==initial['result']
    assert app.session_state['cw_reviews']=={revision:review}
    assert app.metric[0].value=='83가구분'
    app.button(key='cw_result_details').click().run()
    app.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert len(app.get('download_button'))==3
    app.chat_input(key='cw_message').set_value('예산 1억원으로 바꿔줘').run()
    assert not app.exception and app.metric[0].value=='166가구분'
