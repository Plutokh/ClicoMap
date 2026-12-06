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


def test_forecast_method_table_joins_archived_error_and_miss_rate_on_the_same_days():
    from statistics import mean

    from clicomap.assistant.conversation import respond
    from clicomap.dashboard.regional_forecast_answer import SHORT, decision_rows
    from clicomap.reporting.regional_forecast import validate_result

    resources = {'regions': [{'code': '26440', 'name': '부산광역시 강서구'}]}
    state = respond(None, '부산 강서구입니다. 하루 앞 예보 두 가지를 지자체 브리핑에서 비교합니다. '
                    '동일 지역, 날짜, 관측으로 평균오차와 미탐률을 한 표에 보여주세요.', resources, today='2026-12-05')
    assert state['result'] is None and '기간' in state['clarification']['prompt']
    state = respond(state, '2025년 2월, 최신 관측 유지와 선형 회귀를 비교해 주세요.', resources, today='2026-12-05')
    doc = validate_result(state['result'])['document']
    assert (doc['region'], doc['start'], doc['end']) == ('26440', '2025-02-01', '2025-02-28')
    rows = decision_rows(doc)
    assert [row['방법'] for row in rows] == [SHORT['persistence'], SHORT['ridge_pm']]
    for shown in rows:
        method = next(key for key, name in SHORT.items() if name == shown['방법'])
        days = [row for row in doc['daily'] if row['model'] == method and row['horizon'] == 1]
        events = [row for row in days if row['observed'] > 35]
        misses = sum(row['predicted'] <= 35 for row in events)
        assert len(days) == 28 and len(events) == 2
        assert shown['평균절대오차 (µg/m³)'] == f"{mean(abs(row['predicted'] - row['observed']) for row in days):.2f}"
        assert shown['미탐률'] == f'{misses / len(events):.1%}'
        assert shown['미탐 / 실제 조건'] == f'{misses}/{len(events)}'


def test_miss_rate_has_no_numeric_default_when_there_is_no_event():
    from clicomap.dashboard.regional_forecast_answer import decision_metric_cells

    assert decision_metric_cells(5.2, {'events': 0, 'fn': 0}) == {
        '평균절대오차 (µg/m³)': '5.20', '미탐률': '기준 충족 관측 없음',
    }


def test_briefing_questions_reach_audited_input_data_and_runtime_scope(monkeypatch):
    import csv
    import io

    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.reporting.regional_forecast import exports, validate_result

    resources = {'regions': [{'code': '26440', 'name': '부산광역시 강서구'}]}
    confirmations = []

    def select(_instructions, payload, _schema, **_kwargs):
        rows = payload['source_inputs']
        confirmations.append({row['key']: row['value'] for row in rows})
        return {'input_ids': [row['id'] for row in rows]}

    monkeypatch.setattr(provider,'request_json',select)
    config = provider.Connection('https://provider.invalid','test','test')
    briefing = '부산 강서구입니다. 하루 앞 예보 두 가지를 지자체 브리핑에서 비교합니다. '

    def turn(state, text):
        return respond(state,text,resources,today='2026-12-06',use_llm=True,config=config)

    pending = turn(None,briefing+'누락 처리와 기준값이 바뀌었는지 검산할 수 있도록 원자료를 알려주세요.')
    assert pending['route'] == 'forecast' and pending['result'] is None
    assert '누락은 제외' in pending['messages'][-1]['content'] and '비교할 기간' in pending['clarification']['prompt']
    assert confirmations[0] == {'region':'26440','review_data_audit':True}
    checked = turn(pending,'2025년 2월로 볼게요.')
    report = validate_result(checked['result'])
    assert report['document']['data_audit'] and report['document']['pairs'] == 28
    assert report['document']['region'] == '26440'
    assert confirmations[1] == {'review_window':['2025-02-01','2025-02-28']}
    assert 'raw-quantiles.parquet' in report['summary'] and '이전 기준의 변경 여부' in report['summary']
    assert '제외 0지역·일' in report['summary']
    output = exports(report)
    data = list(csv.DictReader(io.StringIO(output['csv'].decode('utf-8-sig'))))
    assert {'latest_observation_date','region','observed','predicted','training_p80'} <= data[0].keys()
    assert len({row['date'] for row in data}) == 28

    def show(saved):
        from clicomap.dashboard.regional_forecast_answer import render
        render(saved)

    app = AppTest.from_function(show,args=(report,),default_timeout=45).run()
    assert not app.exception and any('결과 표 CSV' in item.value for item in app.caption)
    tabs, = app.get('tab_container')
    assert tabs[tabs.proto.tab_container.default_tab_index].label == '근거·계산시간'

    runtime = turn(None,briefing+'추론 시간과 전체 사용자 응답 시간을 구분해주세요.')
    assert runtime['result'] is None and runtime['extraction']['read_only']
    assert 'CPU' in runtime['messages'][-1]['content']
    assert '전체 구간을 측정한 기록은 현재 제공하지 않습니다' in runtime['messages'][-1]['content']
    assert not runtime['clarification']
    unchanged = turn(checked,'추론 시간과 전체 응답 시간에는 어떤 차이가 있어요?')
    assert unchanged['result'] == report and unchanged['forecast_context'] == checked['forecast_context']
    assert len(confirmations) == 2


@pytest.mark.parametrize('code,region,month,expected,phrase', [
    ('26440','부산 강서구','2월',0,'누락 제외로 인한 순위 차이는 없습니다.'),
    ('44825','충남 태안군','1월',5,'그 날을 포함했을 때의 순위는 재현할 수 없습니다.'),
])
def test_forecast_ranking_question_keeps_the_common_sample_when_dates_are_missing(code, region, month, expected, phrase):
    from clicomap.assistant.conversation import respond
    from clicomap.reporting.regional_forecast import validate_result

    resources = {'regions':[{'code':code,'name':region}]}
    question = (f'{region}입니다. 하루 앞 예보 두 가지를 지자체 브리핑에서 비교합니다. '
                '한 예보의 결과가 없는 날을 빼면 순위가 얼마나 달라지나요?')
    pending = respond(None,question,resources,today='2026-12-06')
    assert '비교할 기간' in pending['clarification']['prompt']
    ready = respond(pending,f'2025년 {month} 전체를 볼게요.',resources,today='2026-12-06')
    report = validate_result(ready['result'])
    assert report['document']['data_audit'] and report['document']['missing_pairs'] == expected
    assert phrase in report['summary']


def test_forecast_conditions_first_survives_a_missing_period_and_history(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.reporting.regional_forecast import validate_result

    resources = {'regions': [{'code': '26440', 'name': '부산광역시 강서구'}]}
    confirmed = []

    def select(_instructions, payload, _schema, **_kwargs):
        candidates = payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in candidates)
        confirmed.extend((row['key'], row['value']) for row in candidates)
        return {'input_ids': [row['id'] for row in candidates]}

    monkeypatch.setattr(provider, 'request_json', select)
    config = provider.Connection('https://provider.invalid', 'test', 'test')

    def turn(previous, question):
        return respond(previous, question, resources, today='2026-12-05', use_llm=True, config=config)

    state = turn(None, '부산 강서구입니다. 하루 앞 예보 두 가지를 지자체 브리핑에서 비교합니다. '
                       '동일 지역, 날짜, 관측으로 평균오차와 미탐률을 한 표에 보여주세요.')
    assert state['result'] is None and '비교할 기간' in state['clarification']['prompt']
    state = turn(state, '이름 대신 실제 적용 조건을 먼저 표시해주세요.')
    assert state['result'] is None
    assert '조건부터 보여드릴게요' in state['messages'][-1]['content'] and '비교할 기간' in state['clarification']['prompt']
    assert ('review_conditions_first', True) in confirmed
    state = turn(state, '2025년 2월로 볼게요.')
    assert state['result'] is None
    assert '예보 두 가지' in state['clarification']['prompt'] and '비교할 기간' not in state['clarification']['prompt']
    state = turn(state, '최신 관측 유지부터요.')
    assert state['result'] is None and '함께 비교할 예보 한 가지' in state['clarification']['prompt']
    assert ('review_decision_methods', ['persistence']) in confirmed
    state = turn(state, '선형 회귀도 같이요.')
    result = validate_result(state['result'])
    assert ('review_window', ['2025-02-01', '2025-02-28']) in confirmed
    assert ('review_decision_methods', ['ridge_pm']) in confirmed
    summary = result['summary'].split('\n\n')[0]
    assert summary.startswith('적용 조건 · 부산') and '2025-02-01~2025-02-28' in summary
    assert '35µg/m³ 초과' in summary and '점예측' in summary and '28지역·일' in summary
    assert 'Timestral' not in summary

    def show(saved):
        from clicomap.dashboard.regional_forecast_answer import render
        render(saved)

    app = AppTest.from_function(show, args=(result,), default_timeout=45).run()
    assert not app.exception and app.caption[0].value == summary
    table = next(entry.value for entry in app.dataframe if '미탐률' in entry.value.columns)
    assert {'방법', '평균절대오차 (µg/m³)', '미탐률', '미탐 / 실제 조건'} <= set(table.columns)
    assert table['방법'].tolist() == ['최신 관측 유지','PM 선형 회귀']
    back = turn(state, '모델 이름을 먼저 보여줘.')
    assert ('review_conditions_first', False) in confirmed
    assert 'conditions_first' not in validate_result(back['result'])['document']
    assert back['result']['metrics'] == result['metrics'] and back['result']['rows'] == result['rows']
    assert any(item['result']['seal'] == result['seal'] for item in back['history'])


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
    combined = next(table.value for table in app.dataframe if '경보 기준' in table.value.columns
                    and '미탐률' in table.value.columns)
    assert combined['평균절대오차 (µg/m³)'].nunique() == 1
    app.chat_input(key='cw_message').set_value('오탐 날짜도 보여줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['decision']['view']=='false_alarms'
    app.chat_input(key='cw_message').set_value('오차와 계산시간을 같이 비교해줘').run()
    assert not app.exception and app.session_state['cw_state']['result']['document']['display_intent']=='tradeoff'
    comparison=app.dataframe[0].value
    assert {'평균절대오차', '범위 포함', '진입일 미탐 / 실제 진입', '오탐', '1건 추론(ms)'} <= set(comparison.columns)
    assert (comparison['1건 추론(ms)']=='미측정').sum()==1
