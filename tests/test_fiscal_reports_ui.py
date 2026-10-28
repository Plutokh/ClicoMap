"""The question, fund ledger, exports and reopened history use one sealed result."""
from copy import deepcopy
import json
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.interpretation import create as trace
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.municipal_brief import create,exports as brief_exports,validate
from clicomap.planning.documents import fingerprint
from fiscal_support import resources,selected
from municipal_support import context

QUESTION='서울 강남구에서3년간 공공지원 예산5천만원으로 NOx를 줄일 정책 조합을 찾아줘. 차량 전용3천만원, 보일러 전용2천만원이고 서로 전용할 수 없어.'


def calculation(q=QUESTION):
    r=resources();s=respond(new_state(),q,r,today='2026-10-29')
    s=respond(s,CONFIRM,r,today='2026-10-29');assert s['result'],s['clarification']
    return s,r


def test_funds_exports_input_trace_and_reopened_analysis_keep_the_same_fiscal_boundaries(tmp_path):
    s,r=calculation();result=s['result'];review=create(result,context(),trace(result,s['extraction']))
    bundle=brief_exports(review);assert validate(review)==review and json.loads(bundle['json'])==review
    assert '목적별 재원 한도' in bundle['html'] and '35575000' in bundle['html']
    assert '목적별 재원' in bundle['csv'].decode('utf-8-sig')
    assert json.loads(exports(result)['json'])==result
    owner,thread=new_id(),new_id();path=tmp_path/'history.sqlite3';store=HistoryStore(path)
    store.save(owner,thread,s,{str(s['revision']):review},s['messages'])
    later=respond(s,'예산6천만원',r,today='2026-10-29');store.save(owner,thread,later,{str(s['revision']):review},later['messages'])
    saved=next(row for row in HistoryStore(path).analyses(owner) if row['revision']==s['revision'])
    loaded=HistoryStore(path).load(owner,saved['id'],analysis=True)
    assert loaded['state']['result']['seal']==result['seal'] and loaded['state']['fields']['vehicle_fund_krw']==30_000_000
    assert brief_exports(loaded['reviews'][str(s['revision'])])==bundle
    altered=deepcopy(result);altered['summary']='임의로 재원을 전용한 추천';altered.pop('seal');altered['seal']=fingerprint(altered)
    from clicomap.assistant.conversation_models import validate_result
    with pytest.raises(ValueError):validate_result(altered)


def test_fiscal_board_exposes_per_fund_use_and_downloads_with_the_same_history_context(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(QUESTION).run();next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    result=app.session_state['cw_state']['result'];assert selected(result['document'])['quantities']==[1,33]
    assert len(app.get('download_button'))==3
    frames=[table.value for table in app.dataframe if '재원' in table.value.columns]
    assert frames and set(frames[0]['재원'])=={'차량 전용 재원','보일러 전용 재원'}
    assert {int(v.replace(',','')) for v in frames[0]['한도_원']}=={30_000_000,20_000_000}
    assert any('목적별 재원' in item.value for item in app.markdown)


def test_target_shortfall_report_is_never_labelled_a_minimum_required_support_result():
    q='서울 강남구에서6개월간 차량 전용 예산3천만원과 보일러 전용 예산2천만원, 총예산100만원으로 NOx 최소1톤을 가장 적은 공공지원금으로 달성해줘.'
    s,_=calculation(q);doc=s['result']['document']
    assert doc['best_id'] is None and doc['diagnostic_plan_id']==doc['display_plan_id']
    assert '목표가 미달한 참고안' in s['result']['summary']
    from clicomap.reporting.calendar_policy import targets
    assert targets(doc)[0]['부족량_t']>0 and '목표 달성안이나 최소 필요 지원금으로 표시하지 않습니다' in s['result']['summary']
