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


def calculation(question=QUESTION):
    r=resources();s=respond(new_state(),question,r,today='2026-10-29')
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
    key='cw_calendar_process_'+result['seal']
    assert [w.options for w in app.selectbox if w.label=='활동 조건']==[['월별 비중','일별 균등']]
    plot=next(c for c in app.get('plotly_chart') if c.key==key+'_chart')
    lines=json.loads(plot.proto.spec)['data']
    assert [line['name'] for line in lines]==['기준 배출','실행안 배출']
    doc=result['document']
    selected=next(row for row in doc['candidates'] if row['id']==doc['display_plan_id'])
    reduction=selected['scenario_effects_kg']['national_monthly__speed_20']['NOx']
    assert sum(lines[0]['y'])-sum(lines[1]['y'])==pytest.approx(reduction)
    app.segmented_control(key=key+'_step').set_value('예산·실행량').run()
    assert not app.exception and any('지원예약액 6,000만원' in c.value for c in app.caption)
    app.segmented_control(key=key+'_step').set_value('준비·활동량').run()
    activity=next(w for w in app.selectbox if w.label=='활동 항목')
    activity.set_value('보일러 가스').run()
    assert any(c.key==key+'_'+selected['id']+'_activity_chart' for c in app.get('plotly_chart'))
    app.segmented_control(key=key+'_step').set_value('농도·건강').run()
    assert not app.exception and any('대기화학 계산이 필요' in c.value for c in app.caption)
    assert not any(c.key==key+'_chart' for c in app.get('plotly_chart'))
    app.chat_input(key='cw_message').set_value('기간을3개월로 바꿔줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['request']['end']=='2027-01-31'
    app.button(key='cw_nav_chat').click().run()
    answers=[m.value for m in app.markdown if '**적용 변수**' in m.value]
    assert len(answers)==2
    for answer,end in zip(answers,('2027-04-30','2027-01-31')):
        assert f'| **평가기간** | 2026-11-01 ~ {end} |' in answer
        assert '| **보일러 공공지원금** | 대당 600,000원' in answer
        assert '| **보일러 가스 변동단가** | 1,200원/m³' in answer


def test_public_tariff_fills_unpriced_reference_without_modifying_the_calculation():
    from clicomap.reporting.calendar_policy import energy, public_rate_sources
    from clicomap.reporting.public_heating_rates import available, cost_range

    state,_=calculation(QUESTION.split('. 가스단가')[0])
    result=state['result']
    doc=result['document']
    plan=next(p for p in doc['candidates'] if p['id']==doc['display_plan_id'])
    assert doc['request']['gas_price_krw_m3'] is None
    assert not any(v['variable_cost_reduction_krw'] is not None for v in plan['energy_by_shape'].values())
    assert len(public_rate_sources(doc))==3
    rows=[row for row in energy(doc) if row['대안']==plan['name']]
    assert all('22.5268원/MJ' in row['비용범위'] for row in rows)
    assert cost_range(100)==pytest.approx([92359.88,100018.992])
    assert not available(doc['request'] | {'region':'11650'})
    assert not available(doc['request'] | {'start':'2026-10-31'})
    assert not available(doc['request'] | {'gas_price_krw_m3':1200})
    packet=exports(result)
    assert '공시단가 고정 가정 변동비' in packet['csv'].decode('utf-8-sig')
    assert '코원에너지서비스 서울 주택용 난방 요금표' in packet['html']
    assert json.loads(packet['json'])==result
