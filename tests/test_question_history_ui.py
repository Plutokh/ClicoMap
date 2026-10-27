from datetime import date
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import question_history as ui
    dates=pd.date_range('2023-01-01','2025-01-14');n=len(dates)
    obs=pd.DataFrame(dict(sgg_code=['11680']*n,date=dates,pm25=[10.]*n,quality_flag=['observed']*n,
        is_real=[True]*n,is_interpolated=[False]*n,timezone=['Asia/Seoul']*n,source_sha256=['a'*64]*n))
    event=dict(id='synthetic',title='합성 휴일 공고',date='2025-01-02',start_hour=6,end_hour=21,sido_prefixes=['11'],
        vehicle_note='휴일 차량 제한 미시행',industry_note='사업장 조정 공고',scope_note='합성 서울',source_url='https://example.test',source_sha256='b'*64)
    def load(*args):
        result=dict(observed=obs,weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측만 사용'})
        if len(args)>4 and args[4] is not None:
            from planning_support import synthetic_history_context
            result['selected_case']=dict(event)
            result['source']['policy_case_catalog']=dict(evidence_stage='official_announcement_not_verified_execution',coverage_note='합성 검수 목록')
            result['weather']=pd.DataFrame(dict(sgg_code=['11680']*7,date=pd.date_range('2024-12-30',periods=7),
                timezone=['Asia/Seoul']*7,quality_flag=['reanalysis']*7,is_interpolated=[False]*7,valid_hours=[24]*7,
                wind_speed_mean_ms=[1.]*7,pblh_m=[100.]*7,precipitation_mm=[0.]*7,temperature_2m_c=[-3.]*7,
                source=['합성 기상']*7,source_sha256=['c'*64]*7,aggregation=['polygon']*7))
            context=synthetic_history_context(event['id'],'11680',event['date']);result['policy_context']=context
            result['source']['policy_context']=dict(evidence_stage=context['evidence_stage'],**context['source_version'])
        return result
    monkeypatch.setattr(ui,'_load',load)
    monkeypatch.setattr(ui,'_cases',lambda *a:dict(events=[event],coverage_note='합성 목록이며 전체 이력 아님'))
    monkeypatch.setattr(ui,'revisions',lambda *a:())
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
q=st.text_input('질문',value='강남구 차량규제')
r=render(q,{'fields':{'region':'11680','days':2}},[{'code':'11680','name':'서울 강남구'}])
st.session_state['tested_history']=r
"""
    return AppTest.from_string(script,default_timeout=30).run()


def test_explicit_date_compare_reports_and_stale(app):
    assert not app.exception and app.date_input(key='qh_start').value is None
    app.button(key='qh_calculate').click().run();assert app.error
    app.date_input(key='qh_start').set_value(date(2025,1,1))
    app.button(key='qh_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['tested_history']['windows'][0]['valid_days']==2
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='qh_days').set_value(3).run()
    assert app.session_state['tested_history'] is None and not app.get('download_button')
    assert any('변경' in w.value for w in app.warning)


def test_future_and_new_question_do_not_reuse_old_context(app):
    app.date_input(key='qh_start').set_value(date(2026,1,1));app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_history']['windows'][0]['valid_days']==0
    app.text_input[0].set_value('강남구 실내정화 정책').run()
    assert not app.exception and app.session_state['tested_history'] is None
    assert app.date_input(key='qh_start').value is None and not app.get('download_button')


def test_source_revision_invalidates_context(app,monkeypatch):
    from clicomap.dashboard import question_history as ui
    app.date_input(key='qh_start').set_value(date(2025,1,1));app.button(key='qh_calculate').click().run()
    monkeypatch.setattr(ui,'revisions',lambda *a:('changed',))
    app.run();assert not app.get('download_button') and app.session_state['tested_history'] is None


def test_downloads_use_current_payload_identity_without_rerunning(app):
    from clicomap.reporting.question_history import download_artifacts
    from streamlit.runtime.memory_media_file_storage import _calculate_file_id
    app.date_input(key='qh_start').set_value(date(2025,1,1))
    app.button(key='qh_calculate').click().run()
    record=app.session_state['tested_history']
    files={file['format']:file for file in download_artifacts(record)['files']}
    initial_urls={}
    for button in app.get('download_button'):
        file=files[button.key.removeprefix('qh_')]
        expected=_calculate_file_id(file['data'],file['mime'],file['file_name'])
        assert button.proto.ignore_rerun and expected in button.proto.url
        initial_urls[button.key]=button.proto.url
    assert any(record['content_hash'][:12] in item.value for item in app.caption)
    app.selectbox(key='qh_plot_window').select('prior-2024').run()
    assert app.session_state['tested_history']==record
    assert {b.key:b.proto.url for b in app.get('download_button')}==initial_urls
    app.number_input(key='qh_days').set_value(3).run()
    assert not app.get('download_button')
    app.button(key='qh_calculate').click().run()
    assert not app.exception
    changed=app.session_state['tested_history']
    assert changed['content_hash']!=record['content_hash']
    assert all(b.proto.url!=initial_urls[b.key] for b in app.get('download_button'))


def test_answer_targets_are_saved_and_changes_invalidate_old_observation_downloads(app):
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
targets=st.multiselect('테스트 답변항목',['observations','health'],default=['observations','health'],key='test_targets')
st.session_state['tested_history']=render('합성 과거 관측',{'fields':{'region':'11680','days':2}},
    [{'code':'11680','name':'합성 서울 강남구'}],review=True,requested_targets=targets)
"""
    checked=AppTest.from_string(script,default_timeout=30).run()
    checked.date_input(key='qh_start').set_value(date(2025,1,1));checked.button(key='qh_calculate').click().run()
    assert not checked.exception
    assert [row['status'] for row in checked.session_state['tested_history']['answer_scope']['items']]==['available','missing']
    checked.multiselect(key='test_targets').set_value(['health']).run()
    assert not checked.exception and not checked.get('download_button') and checked.session_state['tested_history'] is None
    checked.button(key='qh_calculate').click().run()
    assert checked.session_state['tested_history']['request']['requested_targets']==['health']
    checked.multiselect(key='test_targets').set_value([]).run()
    assert checked.button(key='qh_calculate').disabled and not checked.get('download_button')


def test_language_context_is_copied_to_history_and_a_trace_change_invalidates_download(app):
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
origin=st.text_input('합성 문장 출발일',value='2025-01-01')
intake={'fields':{'region':'11680','days':2},'context':{'version':1,'resolved_mode':'followup',
    'question_goal':'historical_review','inherited_fields':{'start':origin}}}
st.session_state['tested_history']=render('합성 후속 관측',intake,[{'code':'11680','name':'합성 서울'}],review=True)
"""
    checked=AppTest.from_string(script,default_timeout=30).run()
    checked.date_input(key='qh_start').set_value(date(2025,1,1));checked.button(key='qh_calculate').click().run()
    assert not checked.exception
    doc=checked.session_state['tested_history']
    assert doc['source_snapshot']['question_context']['inherited_fields']['start']=='2025-01-01'
    from clicomap.reporting.question_history import html_report
    assert '질문 맥락과 조건의 출발점' in html_report(doc)
    checked.text_input[0].set_value('2024-01-01').run()
    assert checked.session_state['tested_history'] is None and not checked.get('download_button')
    assert doc['source_snapshot']['question_context']['inherited_fields']['start']=='2025-01-01'


def test_timeline_view_is_presentation_only_and_new_result_resets_selection(app):
    app.date_input(key='qh_start').set_value(date(2025,1,1));app.button(key='qh_calculate').click().run()
    assert not app.exception and app.selectbox(key='qh_plot_window').value=='requested'
    before=app.session_state['tested_history']['content_hash']
    app.selectbox(key='qh_plot_window').select('prior-2024').run()
    assert not app.exception and app.session_state['tested_history']['content_hash']==before
    assert app.session_state['tested_history']['request']['start']=='2025-01-01'
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='qh_days').set_value(3).run()
    assert not app.get('download_button')
    app.button(key='qh_calculate').click().run()
    assert not app.exception and app.selectbox(key='qh_plot_window').value=='requested'


def test_case_copy_is_explicit_and_does_not_set_policy_inputs(app):
    assert app.selectbox(key='qh_case_choice').value is None and app.date_input(key='qh_start').value is None
    app.session_state['as_start']=date(2026,11,2);app.session_state['as_days']=2
    app.selectbox(key='qh_case_choice').select('synthetic').run()
    assert app.date_input(key='qh_start').value is None
    app.button(key='qh_use_case').click().run()
    assert not app.exception and app.date_input(key='qh_start').value==date(2024,12,26)
    assert app.number_input(key='qh_days').value==15
    assert app.session_state['as_start']==date(2026,11,2) and app.session_state['as_days']==2
    app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_history']['request']['event_id']=='synthetic'
    assert app.session_state['tested_history']['policy_case_comparison']['causal_policy_effect'] is None
    app.number_input(key='qh_days').set_value(14).run()
    assert not app.get('download_button')
    app.button(key='qh_calculate').click().run()
    assert not app.exception and 'event_id' not in app.session_state['tested_history']['request']


def test_matching_manual_dates_do_not_silently_attach_case(app):
    app.date_input(key='qh_start').set_value(date(2024,12,26));app.number_input(key='qh_days').set_value(15)
    app.button(key='qh_calculate').click().run()
    assert not app.exception and 'policy_case_comparison' not in app.session_state['tested_history']


def test_case_source_failure_leaves_plain_observation_query_available(app,monkeypatch):
    from clicomap.dashboard import question_history as ui
    def unavailable(*args):raise ValueError('합성 출처 불일치')
    monkeypatch.setattr(ui,'_cases',unavailable)
    app.date_input(key='qh_start').set_value(date(2025,1,1));app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_history'] is not None
    assert 'policy_case_comparison' not in app.session_state['tested_history']


def test_case_weather_and_day_zero_follow_selected_view_without_changing_record(app):
    app.selectbox(key='qh_case_choice').select('synthetic').run()
    app.button(key='qh_use_case').click().run();app.button(key='qh_calculate').click().run()
    assert not app.exception
    doc=app.session_state['tested_history'];before=doc['content_hash']
    assert doc['policy_case_comparison']['weather_comparison']['after_minus_before_full_mean']['precipitation_mm']==0.
    table=next(frame.value for frame in app.dataframe if '근거구성' in frame.value.columns)
    assert len(table)==12 and set(table['근거구성'])=={'재분석 3일','재분석 1일'}
    assert any('공고일=0 · 2025-01-02' in item.value for item in app.markdown)
    app.selectbox(key='qh_plot_window').select('prior-2023').run()
    assert not app.exception and app.session_state['tested_history']['content_hash']==before
    assert not any('공고일=0 · 2025-01-02' in item.value for item in app.markdown)
    assert {'qh_html','qh_csv','qh_json'}<={button.key for button in app.get('download_button')}


def test_government_context_is_province_scoped_and_previous_day_is_not_control(app):
    app.selectbox(key='qh_case_choice').select('synthetic').run()
    app.button(key='qh_use_case').click().run();app.button(key='qh_calculate').click().run()
    assert not app.exception
    assert any('비처리 대조기간' in warning.value for warning in app.warning)
    report=next(frame.value for frame in app.dataframe if '보고값' in frame.value.columns)
    assert '미확인(원문 –)' in set(report['보고값']) and '14,449' in set(report['보고값'])
    assert app.session_state['tested_history']['policy_case_comparison']['causal_policy_effect'] is None
    app.number_input(key='qh_days').set_value(14).run()
    assert not app.get('download_button')


def test_narrative_context_has_plan_labels_without_quantitative_report(app,monkeypatch):
    from clicomap.dashboard import question_history as ui
    from planning_support import synthetic_narrative_history_context
    previous=ui._load
    def narrative(*args):
        result=previous(*args)
        if result.get('selected_case'):
            event=result['selected_case'];context=synthetic_narrative_history_context(event['id'],'11680',event['date'])
            result['policy_context']=context
            result['source']['policy_context']=dict(evidence_stage=context['evidence_stage'],**context['source_version'])
        return result
    monkeypatch.setattr(ui,'_load',narrative)
    app.selectbox(key='qh_case_choice').select('synthetic').run()
    app.button(key='qh_use_case').click().run();app.button(key='qh_calculate').click().run()
    assert not app.exception and any('비처리 대조기간' in warning.value for warning in app.warning)
    rows=next(frame.value for frame in app.dataframe if '근거단계' in frame.value.columns)
    assert set(rows['근거단계'])=={'시의 현장점검 보고','다음날 시행 계획'}
    assert not any('보고값' in frame.value.columns or '행합빼기발표' in frame.value.columns for frame in app.dataframe)
    assert any('첨부 내용 미검수' in caption.value for caption in app.caption)
    assert {'qh_html','qh_csv','qh_json'}<={button.key for button in app.get('download_button')}
    app.number_input(key='qh_days').set_value(14).run()
    assert not app.get('download_button') and app.session_state['tested_history'] is None


def test_real_traffic_context_is_frozen_without_requiring_pm_on_same_day(app,monkeypatch):
    from copy import deepcopy
    from clicomap.dashboard import question_history as ui
    from clicomap.data_access.traffic_history import load_traffic
    previous=ui._load;traffic=load_traffic('11680')
    def load(*args):
        data=previous(*args);data['traffic_data']=deepcopy(traffic)
        data['source']['traffic_history']=deepcopy(traffic['source_version'])
        return data
    monkeypatch.setattr(ui,'_load',load)
    app.date_input(key='qh_start').set_value(date(2025,1,15))
    app.number_input(key='qh_days').set_value(3)
    app.button(key='qh_calculate').click().run()
    assert not app.exception
    record=app.session_state['tested_history']
    assert record['windows'][0]['valid_days']==0
    assert record['traffic_context']['windows'][0]['valid_days']>0
    assert any('고정 지점·방향' in item.value for item in app.markdown)
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='qh_days').set_value(4).run()
    assert not app.exception and app.session_state['tested_history'] is None and not app.get('download_button')
