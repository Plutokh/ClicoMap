"""The displayed calendar plan, portable reports and reopened history are identical."""
from copy import deepcopy
import json
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.interpretation import create as trace
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.municipal_brief import create,validate,exports as brief_exports
from clicomap.planning.documents import fingerprint
from calendar_support import resources
from municipal_support import context

QUESTION='서울 강남구에서2026-11-01부터6개월간 LNG 보일러100대를 교체하는 효과를 계산해줘. 가스단가1200원/m³'


def calculation():
    r=resources();s=respond(new_state(),QUESTION,r,today='2026-10-29')
    s=respond(s,CONFIRM,r,today='2026-10-29');assert s['result'],s['clarification']
    return s,r


def test_calendar_exports_and_frozen_analysis_reopen_the_same_quantities_costs_and_source_snapshot(tmp_path):
    s,r=calculation();result=s['result'];review=create(result,context(),trace(result,s['extraction']))
    bundle=brief_exports(review)
    assert validate(review)==review and json.loads(bundle['json'])==review
    assert '月별' not in bundle['html'] and '월별 대당 활동량' in bundle['html']
    assert all(x in bundle['html'] for x in ('keei_2026_10','과거 PM2.5 관측','연료량·변동비'))
    assert '질문해석·계산전달' in bundle['csv'].decode('utf-8-sig')
    assert json.loads(exports(result)['json'])==result
    path=tmp_path/'history.sqlite3';owner,thread=new_id(),new_id();store=HistoryStore(path)
    store.save(owner,thread,s,{str(s['revision']):review},s['messages'])
    later=respond(s,'기간을3개월로 바꿔줘',r,today='2026-10-29')
    store.save(owner,thread,later,{str(s['revision']):review},later['messages'])
    item=next(a for a in HistoryStore(path).analyses(owner) if a['revision']==s['revision'])
    loaded=HistoryStore(path).load(owner,item['id'],analysis=True)
    assert loaded['state']['route']=='portfolio' and loaded['state']['result']==result
    assert brief_exports(loaded['reviews'][str(s['revision'])])==bundle
    altered=deepcopy(result);altered['summary']='검증되지 않은 다른 요약';altered.pop('seal');altered['seal']=fingerprint(altered)
    with pytest.raises(ValueError):validate_result(altered)


def test_calendar_board_presents_fuel_cost_and_separate_observations_with_downloads(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(QUESTION).run();assert not app.exception
    next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    result=app.session_state['cw_state']['result'];assert result['kind']=='calendar'
    assert len(app.get('download_button'))==3
    assert {'cw_calendar_past_chart','cw_calendar_energy_chart'}<={c.key for c in app.get('plotly_chart')}
    assert app.tabs[0].label=='계산 과정'
    assert {'9종 공동 물질','연료·변동비','과거 관측','근거·가정'}<={t.label for t in app.tabs}
    assert any(widget.label=='확인할 월' for widget in app.selectbox)
    assert any(len(t.value)==9 and '물질' in t.value.columns for t in app.dataframe)
    assert any('모델에전달' in t.value.columns for t in app.dataframe)
    assert all(m.label!='공공지원 예산 상한' for m in app.metric)  # No invented budget.
    assert result['document']['request']['gas_price_krw_m3']==1200
    app.chat_input(key='cw_message').set_value('기간을3개월로 바꿔줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['request']['end']=='2027-01-31'
