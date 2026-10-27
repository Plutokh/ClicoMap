"""Explicit historical context before policy-specific calculations; no model retraining."""
from datetime import date,timedelta
import streamlit as st
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.question_history import load_history,revisions,load_policy_cases,case_revisions
from clicomap.planning.question_history import assess
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import summary,review_answer,window_rows,model_rows,weather_rows,chart_svg,model_chart_svg,model_daily_rows,download_artifacts


@st.cache_data(max_entries=8,show_spinner=False)
def _load(root,output,revision,region,event_id=None,speed_link_id=None,bus_route_name=None,operator_id=None,ghcnh_reference=False):
    extra={}
    if bus_route_name is not None:extra['bus_route_name']=bus_route_name
    if operator_id is not None:extra['operator_id']=operator_id
    if ghcnh_reference:extra['ghcnh_reference']=True
    return load_history(region,DataPaths(root,output),event_id,speed_link_id,**extra)


@st.cache_data(max_entries=16,show_spinner=False)
def _cases(revision,region):
    return load_policy_cases(region)


def _use_case(event,region):
    st.session_state.update(qh_start=date.fromisoformat(event['date'])-timedelta(days=7),qh_days=15,
        qh_active_case_id=event['id'],qh_active_case_region=region,qh_record=None)


def _clear_case():
    st.session_state['qh_active_case_id']=None;st.session_state['qh_active_case_region']=None


def _case_inputs(region):
    if not region:return {}
    with st.expander('실제 공고 사례로 관측 기간 정하기'):
        try:catalog=_cases(case_revisions(),region)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            st.info('공고 원본을 검증하지 못해 사례 선택은 제공하지 않습니다. 임의 기간 관측 조회는 계속할 수 있습니다: '+str(exc));return {}
        events={e['id']:e for e in catalog['events']}
        st.caption(catalog['coverage_note'])
        if not events:
            st.info('이 지역에 연결한 검증 공고가 없습니다. 미시행을 뜻하지 않습니다.');return {}
        if st.session_state.get('qh_case_choice') not in events:st.session_state['qh_case_choice']=None
        selected=st.selectbox('관측과 함께 검토할 실제 공고',list(events),index=None,
            format_func=lambda key:events[key]['title'],key='qh_case_choice')
        event=events.get(selected)
        if event:
            st.write(event['vehicle_note']);st.write(event['industry_note']);st.caption(event['scope_note'])
            st.caption(f"{event['date']} {event['start_hour']:02}:00부터 {event['end_hour']:02}:00까지의 공고입니다. 실제 이행 강도는 미확보입니다. 기본 PM 비교는24시간 일평균이며 공고 시간대 원문의 확보 여부는 결과에서 따로 확인합니다.")
            st.link_button('선택한 사례의 공식 공고',event['source_url'])
            st.caption('원본 SHA256 '+event['source_sha256'])
        st.button('이 사례의 전후15일을 비교 조건에 넣기',disabled=event is None,
            on_click=_use_case,args=(event,region),key='qh_use_case')
        st.caption('선택만으로 조회하지 않습니다. 버튼은 과거 관측 입력만 바꾸며 아래 정책 계산의 조건·강도·비용은 자동 설정하지 않습니다.')
        return events


def render(question,intake,regions,*,review=False,requested_targets=None):
    st.subheader('1-1. 질문의 과거 관측 근거')
    st.caption('지역·기간을 확인해 시계열과 모델 오차를 먼저 살펴볼 수 있습니다. 시설 배출·실내 노출·정책 인과효과와 구분한 지역 대기 PM2.5 배경입니다.')
    if not regions:
        st.info('지역 목록을 불러오지 못해 과거 관측 조회를 준비하지 못했습니다. 개별 정책의 자료 검토는 계속할 수 있습니다.');return None
    if st.session_state.get('qh_question')!=question:
        for key in list(st.session_state):
            if key.startswith('qh_'):del st.session_state[key]
        fields=intake['fields'];st.session_state.update(qh_question=question,qh_record=None,
            qh_region=fields.get('region'),qh_start=date.fromisoformat(fields['start']) if fields.get('start') else None,qh_days=fields.get('days',30))
    names={r['code']:r['name'] for r in regions}
    with st.expander('과거 관측·시계열 비교 조건',expanded=review):
        a,b,c=st.columns(3)
        region=a.selectbox('관측 비교 시군구',list(names),index=None,format_func=names.get,key='qh_region',on_change=_clear_case)
        start=b.date_input('관측 비교 시작일',value=None,min_value=date(2000,1,1),max_value=date(2100,12,31),key='qh_start',on_change=_clear_case)
        days=c.number_input('관측 비교 일수',min_value=1,max_value=366,step=1,key='qh_days',on_change=_clear_case)
        events=_case_inputs(region)
        chosen_event=events.get(st.session_state.get('qh_active_case_id'))
        ghcnh_available=bool(chosen_event and st.session_state.get('qh_active_case_region')==region and
            region.startswith(('11','30')) and days==15 and start==date.fromisoformat(chosen_event['date'])-timedelta(days=7))
        ghcnh_chosen=st.checkbox('후속 지상 보고도 검토하기 · 서울·대전',key='qh_ghcnh_reference',disabled=not ghcnh_available,
            help='실제 공고의 전후15일을 적용한 뒤 선택하세요. GHCNh 원천223을 별도 자료 버전으로 검토하며 기본 ISD나 정책 계산값을 교체하지 않습니다.')
        from .traffic_speed_inputs import history_selector
        speed_link=history_selector(region)
        from .bus_operations import selector as bus_selector
        bus_route,bus_revision=bus_selector(region)
        from .operator_finance import selector as finance_selector
        operator_id,finance_revision=finance_selector(region)
        st.caption('질문에 날짜가 없으면 비워 둡니다. 이전3개 보유연도의 같은 시작 월일·같은 일수와 대조합니다. 미래 관측은 임의로 채우지 않습니다. 아래 정책 계산 조건은 별도로 확인하세요.')
        run=st.button('과거 관측과 모델 대조하기',key='qh_calculate',disabled=requested_targets==[])
    request=dict(question=question,region=region,region_name=names.get(region,''),start=None if start is None else start.isoformat(),days=days)
    if speed_link:request['speed_link_id']=speed_link
    if bus_route:request['bus_route_name']=bus_route
    if operator_id:request['operator_id']=operator_id
    if requested_targets is not None:
        from clicomap.planning.question_requirements import validate_targets
        request['requested_targets']=validate_targets(list(requested_targets)) if requested_targets else []
    active=events.get(st.session_state.get('qh_active_case_id'))
    if (active and st.session_state.get('qh_active_case_region')==region and days==15 and
        start==date.fromisoformat(active['date'])-timedelta(days=7)):
        request['event_id']=active['id']
    if ghcnh_available and ghcnh_chosen:request['ghcnh_reference']=True
    paths=DataPaths.from_environment();revision=revisions(paths)
    if request.get('event_id'):
        from clicomap.data_access.pm_clock_catalog import revisions as pm_clock_revisions
        revision+=pm_clock_revisions()
        from clicomap.data_access.weather_clock import revisions as weather_clock_revisions
        revision+=weather_clock_revisions()
        from clicomap.data_access.surface_reference import revisions as surface_revisions
        revision+=surface_revisions()
    if request.get('ghcnh_reference'):
        from clicomap.data_access.ghcnh_reference import revisions as ghcnh_revisions
        revision+=ghcnh_revisions()
    if request.get('event_id') and region.startswith('11'):
        from clicomap.data_access.traffic_clock import revisions as clock_revisions
        revision+=clock_revisions()
    if bus_route:revision+=bus_revision
    if operator_id:revision+=finance_revision
    if run:
        try:
            if not region or start is None:raise ValueError('관측 비교 지역과 시작일을 먼저 확인하세요.')
            with st.spinner('보유 관측과 대조 원장의 품질·출처를 확인합니다…'):
                args=(str(paths.data_root),str(paths.output_root),revision,region,request.get('event_id'),speed_link)
                extra={}
                if bus_route:extra['bus_route_name']=bus_route
                if operator_id:extra['operator_id']=operator_id
                if request.get('ghcnh_reference'):extra['ghcnh_reference']=True
                material=_load(*args,**extra)
                if intake.get('context'):
                    from copy import deepcopy
                    material={**material,'source':deepcopy(material['source'])}
                    material['source']['question_context']=deepcopy(intake['context'])
                st.session_state['qh_record']=assess(material,request);st.session_state['qh_revision']=revision
        except (OSError,ValueError,TypeError,KeyError) as exc:
            st.session_state['qh_record']=None;st.error('관측 비교를 준비하지 못했습니다: '+str(exc))
    doc=st.session_state.get('qh_record')
    if not doc:return None
    if (doc['request']!=request or st.session_state.get('qh_revision')!=revision or
        doc['source_snapshot'].get('question_context')!=intake.get('context')):
        st.warning('관측 비교 조건 또는 자료가 변경되었습니다. 다시 조회해야 관측 보고서를 받을 수 있습니다.');return None
    st.write(review_answer(doc) if review else summary(doc))
    if 'answer_scope' in doc:
        from .question_requirements import render as render_scope
        render_scope(doc['answer_scope'])
    from .pm_clock import render as render_pm_clock
    render_pm_clock(doc)
    from .weather_clock import render as render_weather_clock
    render_weather_clock(doc)
    from .surface_reference import render as render_surface_reference
    if doc.get('surface_reference_context') or not doc.get('ghcnh_reference_context'):render_surface_reference(doc)
    from .ghcnh_reference import render as render_ghcnh
    render_ghcnh(doc)
    from .traffic_clock import render as render_clock
    render_clock(doc)
    if doc.get('comparability_context'):
        from clicomap.reporting import history_comparability as comparability_report
        context=doc['comparability_context']
        with st.expander('비교 기간의 요일·PM·기상 자료 점검',expanded=False):
            st.write(comparability_report.summary(context));st.dataframe(comparability_report.period_rows(context),hide_index=True,width='stretch')
            st.dataframe(comparability_report.comparison_rows(context),hide_index=True,width='stretch')
            st.caption('기상 평균 차이는 오른쪽−왼쪽입니다. 양쪽 전기간 완비 변수만 산출하며 기상보정이 아닙니다.')
            st.dataframe(comparability_report.label_rows(context),hide_index=True,width='stretch')
            with st.expander('PM과 분리한 기상 행의 출처·해시'):
                st.dataframe(comparability_report.source_rows(context),hide_index=True,width='stretch')
            for note in context['limitations']:st.caption(note)
    from .bus_operations import render as render_bus
    render_bus(doc)
    from .operator_finance import render as render_finance
    render_finance(doc)
    st.markdown(chart_svg(doc),unsafe_allow_html=True)
    if doc.get('policy_case_comparison'):
        from clicomap.reporting.question_history import case_rows,case_weather_rows,case_weather_difference_rows,context_notice,context_activity_rows,context_validation_rows,context_end_description,context_narrative_rows,context_narrative_scope,context_source_note
        case=doc['policy_case_comparison'];event=case['announcement']
        st.write('연결된 공고: '+event['title']);st.write(event['vehicle_note']);st.write(event['industry_note'])
        st.dataframe(case_rows(doc),hide_index=True,width='stretch')
        from clicomap.reporting.question_history import display
        st.caption('직후−직전 완비 관측 평균 차이 (µg/m³): '+display(case['after_minus_before_observed_mean'])+' · 정책의 인과효과가 아닙니다.')
        context=case.get('policy_context')
        if context and context.get('prior_action'):st.warning(context_notice(doc))
        else:st.caption(context_notice(doc))
        if context and context.get('context_kind')=='narrative':
            with st.expander('공식 본문의 현장점검 보고·다음날 계획'):
                st.write(context_narrative_scope(doc))
                st.dataframe(context_narrative_rows(doc),hide_index=True,width='stretch')
                st.caption('공고 당일 5등급 차량 제한: 휴일로 미시행. 정량 집행량·준수율·감축량·비용·건강편익: 미확보.')
                st.caption(context['validation']['capture_note'])
                for note in context['validation']['limitations']+context['limitations']:st.caption(note)
                for source in context['source_version']['verified_sources']:
                    st.link_button(source['id']+' · 공식 출처',source['url'])
                    st.caption(context_source_note(source)+' · 게시일 '+source['publication_date']+' · SHA256 '+source['sha256'])
        elif context:
            with st.expander('집행보고 맥락·지역 범위·원문 검산'):
                report=context['activity_report']
                st.write('보고 지역: '+context['region_name']+' · 시도 수준의 정부 자체보고입니다. 선택 시군구의 실제 활동량으로 나누어 쓰지 않습니다.')
                st.caption(report['start']+'부터 '+report['end']+'까지의 보고 · 게시일 '+report['publication_date'])
                st.dataframe(context_activity_rows(doc),hide_index=True,width='stretch');st.caption(report['footnote_raw'])
                st.caption(context_end_description(doc))
                st.caption('아래는 원문 전체지역 표의 합계 검산이며, 선택 시도의 보고값과 구분합니다.')
                st.dataframe(context_validation_rows(doc),hide_index=True,width='stretch')
                conflict=context['validation']['date_conflict']
                st.caption('원문 배포란 '+conflict['distribution_date_raw']+' / 게시·보도시점 '+conflict['publication_and_release_header_date']+' · 원문 날짜 충돌을 보존합니다.')
                for note in context['validation']['limitations']+context['limitations']:st.caption(note)
                for source in context['source_version']['verified_sources']:
                    st.link_button(source['id']+' · 공식 원문',source['url']);st.caption('게시일 '+source['publication_date']+' · SHA256 '+source['sha256'])
        with st.expander('공고 전후의 기상 배경 확인',expanded=True):
            weather=case.get('weather_comparison')
            if weather:
                st.dataframe(case_weather_rows(doc),hide_index=True,width='stretch')
                st.dataframe(case_weather_difference_rows(doc),hide_index=True,width='stretch')
                for note in weather['limitations']:st.caption(note)
                with st.expander('기상 근거의 종류·행 출처'):
                    st.caption(weather['provenance_note']);st.json(weather['rows'],expanded=False)
            else:st.info('이 기록에는 공고 전후 기상 비교가 없습니다. 새 값을 추정하지 않습니다.')
        for note in case['limitations']:st.caption(note)
    traffic=doc.get('traffic_context')
    with st.expander('동시 도로 활동량 관측 · 고정 지점 비교',expanded=traffic is not None):
        if traffic is None:
            st.info(doc['source_snapshot'].get('traffic_history_status','이 기록에는 교통 활동량 비교가 없습니다. 새 값을 추정하지 않습니다.'))
        else:
            from clicomap.reporting import traffic_history as traffic_report
            st.write(traffic_report.summary(traffic))
            st.dataframe(traffic_report.window_rows(traffic),hide_index=True,width='stretch')
            if traffic.get('case_comparison'):
                st.dataframe(traffic_report.case_rows(traffic),hide_index=True,width='stretch')
                comparison=traffic['case_comparison']
                st.caption('직후−직전 완비 일평균 차이: '+display(comparison['after_minus_before'])+'대/일 · 공고일−전주 같은 요일: '+display(comparison['event_minus_prior_week'])+'대/일. 요일·휴일 보정 또는 정책효과가 아닙니다.')
            st.markdown(traffic_report.chart_svg(traffic),unsafe_allow_html=True)
            with st.expander('같은 날짜의 교통·도시대기 관측과 고정 지점'):
                st.caption('통과 대수와 PM2.5는 측정 경계·단위가 다르며 상관·원인 기여도를 산출하지 않습니다.')
                st.dataframe(traffic_report.daily_rows(traffic,doc['daily']),hide_index=True,width='stretch')
                st.dataframe(traffic_report.station_rows(traffic),hide_index=True,width='stretch')
                st.caption('원문 행·파일·해시는 다운로드 JSON의 traffic_context.source_rows에 보존합니다.')
            for note in traffic['limitations']:st.caption(note)
    if speed_link:
        from clicomap.reporting import traffic_speed as speed_report
        with st.expander('선택 도로의 과거 속도 · 공개 집계와 가정 구분',expanded=True):
            speed=doc.get('speed_context')
            if speed is None:st.info(doc['source_snapshot'].get('traffic_speed_status','선택 속도 원장 미확보. 기존 관측 비교를 유지합니다.'))
            else:
                st.write(speed_report.summary(speed));st.dataframe(speed_report.window_rows(speed),hide_index=True,width='stretch')
                for w in speed['windows']:
                    st.caption(w['start']+'부터 '+w['end']+'까지');st.markdown(speed_report.chart_svg(speed,w['window']),unsafe_allow_html=True)
                with st.expander('원문 시간 열별 속도와 출처'):
                    st.dataframe(speed_report.hourly_rows(speed),hide_index=True,width='stretch');st.json(speed['source_version'],expanded=False)
                for note in speed['limitations']:st.caption(note)
    st.caption('관측 평균·평균 차이 단위 µg/m³. 차이=조회기간−과거. 양쪽 전기간이 완비된 경우에만 차이를 표시하며, 정책효과로 해석하지 않습니다.')
    st.dataframe(window_rows(doc),hide_index=True,width='stretch')
    with st.expander('관측·모델 오차와 적용 범위',expanded=True):
        st.caption(doc['source_snapshot']['model_status']);st.dataframe(model_rows(doc),hide_index=True,width='stretch')
        st.caption('MAE·RMSE·평균잔차 단위 µg/m³. 평균잔차=관측−모델. 과거 표본의 오차가 정책효과 검증·미래 신뢰도 점수는 아닙니다.')
        if st.session_state.get('qh_plot_record_hash')!=doc['content_hash']:
            st.session_state['qh_plot_record_hash']=doc['content_hash'];st.session_state['qh_plot_window']='requested'
        windows={w['id']:w for w in doc['windows']}
        window=st.selectbox('시계열로 대조할 기간',list(windows),key='qh_plot_window',
            format_func=lambda key:('조회기간 · ' if key=='requested' else '과거 같은 시기 · ')+windows[key]['start']+'부터 '+windows[key]['end']+'까지')
        st.markdown(model_chart_svg(doc,window),unsafe_allow_html=True)
        if doc.get('policy_case_comparison'):
            st.caption('공고일=0 기준선과 전후 일수는 선택한 공고의 요청 창에만 표시합니다. 이전 연도에 같은 조치가 시행되었다는 뜻이 아니며, 공고일은 실제 이행 확인 시점과 구분합니다.')
        st.caption('실선은 관측, 긴 점선은 기존 v4, 짧은 점선은 보완 선택모형입니다. 같은 날짜 축이며 빈 구간은 연결하지 않습니다. 기간 선택은 보기만 바꾸며 보고서에는 모든 창이 포함됩니다.')
        with st.expander('선택한 창의 날짜별 농도·잔차'):
            st.dataframe(model_daily_rows(doc,window),hide_index=True,width='stretch')
        for note in doc['limitations']:st.write('• '+note)
        with st.expander('기상·일별 자료·출처'):
            st.dataframe(weather_rows(doc),hide_index=True,width='stretch');st.dataframe(doc['daily'],hide_index=True,width='stretch')
            st.json(doc['source_snapshot'],expanded=False)
    bundle=download_artifacts(doc)
    st.caption(f"다운로드 기록: {bundle['region_name']} · {bundle['start']}부터 {bundle['end']}까지 · 기록 ID {bundle['record_hash'][:12]}")
    for column,file in zip(st.columns(3),bundle['files']):
        column.download_button('관측 근거 '+file['format'].upper(),file['data'],file['file_name'],file['mime'],
                               key='qh_'+file['format'],on_click='ignore')
    st.caption('관측 검토는 독립 첨부자료입니다. 차량 기본 도우미 보고서에는 선택 기록과 정책 요청의 지역·기간 일치 여부를 함께 담습니다. 개별 설비 계산의 감축량에 자동 적용하지 않습니다.')
    return doc
