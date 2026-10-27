"""Explicit vehicle-group analysis within the policy-question journey."""
from datetime import date, timedelta
import json

import streamlit as st

from clicomap.data_access.road_activity import load_bundle, province_proxy, PROFILE_LABELS
from clicomap.planning.documents import dumps, fingerprint
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
from clicomap.reporting import vehicle_cohort_report as report
from clicomap.planning.road_observations import road_reference
from clicomap.dashboard import regional_road_inputs


def render(intake, geo, *, requested_targets=None,historical_context=None):
    st.subheader('차량군별 주행·배출계수 계산')
    st.write('차종·연료·제작연월, 기준/정책 주행거리와 속도 구간을 지정하면 열간 배기관 NOx·PM2.5를 계산합니다.')
    st.caption('소형 승용 MPI/GDI·경유·LPG, 경유 대형버스·CNG 시내버스 일부 계수 지원. 제작연월 2020-12까지, 속도 5~120km/h. 미지원 조건은 계산을 중단합니다.')
    try:
        source,activity,versions=load_bundle()
    except (OSError,ValueError,KeyError) as exc:
        st.error('주행·배출계수 자료를 확인할 수 없습니다: '+str(exc)); return
    with st.expander('새로 확보한 공개자료와 적용 한계'):
        for text in source['application_limits']: st.write('• '+text)
        st.write('주행 통계: 전국·17시도 2023/2024 사업용·비사업용, 규모·연료 차원을 별도 보존했습니다. 연식별 실제 운행량은 미확보입니다.')
        st.write('TOPIS 교통량 2023-11~2024-03, 링크 속도 2023-12를 보존했습니다. 지점 통과 대수와 속도를 구 전체 또는 차량군 VKT로 자동 환산하지 않습니다.')
        st.write('부산·대구·인천 2024 도로 교통량·속도 원문을 추가했습니다. 도로 관측 환산 경로에서 개별 원문을 선택할 수 있으며 연료·제작연월별 실제 도로 주행량은 미확보입니다.')
        st.write('도로 가로축 262개의 시·종점·길이와 대구 검지기 주변 실제 링크 후보를 추가했습니다. 속도 자료는 시·종점까지 일치할 때 길이 원문을 표시하며, 교통량과 같은 링크·시간의 관측으로 확정하지 않습니다.')
        st.write('TS 공개 검사 구성 745개 셀도 보강했습니다. 연료 표는 포털 기준일 2025-12-31(파일 자체 연도 없음), 차령 표는 2024/2022입니다. 검사 표본의 용도·차종·규모별 주변분포이며 지역 도로의 연료×제작연월별 VKT 구성이 아닙니다. 자동 배분비로 사용하지 않습니다.')
    fields=intake.get('fields',{})
    names=dict(zip(geo.sgg_code,geo.sido_name+' '+geo.sgg_short_name))
    regions=list(names)
    region=st.selectbox('적용 시군구',regions,index=regions.index(fields['region']) if fields.get('region') in regions else 0,
                        format_func=names.get,key='vc_region')
    profile=st.selectbox('차종·연료',list(PROFILE_LABELS),index=2,format_func=PROFILE_LABELS.get,key='vc_profile')
    road_mode='도로 관측자료로 조건부 환산'
    basis=st.radio('기준 주행거리 입력 방식',['직접 입력','공식 시도 평균 대용값',road_mode],key='vc_activity_mode',horizontal=True)
    observed=basis==road_mode
    proxy=None
    activity_material=None;activity_confirmed=False
    if not observed:
        a,b=st.columns(2)
        survey_year=a.selectbox('공식 주행 통계연도',[2023,2024,2025],key='vc_survey_year')
        use=b.selectbox('차량 용도',['전체','사업용','비사업용'],key='vc_use')
        if basis=='공식 시도 평균 대용값':
            if survey_year==2025:
                from .vehicle_activity_inputs import render as render_activity
                activity_material,proxy,activity_version,activity_confirmed=render_activity(region,profile,use,activity)
                versions={**versions,'vehicle_activity_2025':activity_version}
            else:proxy=province_proxy(activity,region,survey_year,*profile,use)
    road_selection=None
    if observed:
        road_selection,road_versions=regional_road_inputs.render(region,profile)
        versions={**versions,'regional_roads':road_versions}
    if basis=='공식 시도 평균 대용값':
        if proxy: st.info(f'{proxy["daily_km"]:g} km/대/일 · {proxy["basis"]}')
        else: st.warning('해당 차량군·연료의 적용 가능한 평균이 없습니다. 실제 주행자료를 직접 입력하세요. 기타연료를 CNG로 간주하지 않습니다.')
    source_selection=None
    coverage_source=None
    if requested_targets is not None:
        from clicomap.data_access.cohort_question import source_version
        coverage_source=source_version()
    source_mode='공개 링크 시간대 속도 + 명시적 VKT 가중치'
    speed_basis='직접 속도 입력'
    if not observed:
        speed_basis=st.radio('기준 속도 입력 방식',['직접 속도 입력',source_mode],key='vc_speed_basis')
        if speed_basis==source_mode:
            from . import traffic_speed_inputs
            source_selection,speed_revision=traffic_speed_inputs.cohort_selector(region)
            versions={**versions,'traffic_speed':speed_revision}
    policy_speed_mode='직접 입력'
    if source_selection is not None:
        policy_speed_mode=st.radio('정책 속도 입력 방식',['직접 입력','선택한 시간대 속도에 변화량 가정'],key='vc_source_policy_mode')
    with st.form('vehicle_cohort_conditions'):
        a,b,c=st.columns(3)
        start=a.date_input('시행 시작일',value=date.fromisoformat(fields['start']) if fields.get('start') else None,key='vc_start')
        days=b.number_input('평가 일수',1,1830,value=fields.get('days'),step=1,key='vc_days')
        count=None
        if not observed: count=c.number_input('이 차량군 대수',1,10_000_000,value=None,step=1,key='vc_count')
        else: c.caption('위의 관측 통과대수와 차량군 비중으로 환산합니다.')
        model=st.text_input('제작연월 (YYYY-MM)',placeholder='연식이 바뀌는 월까지 확인해 주세요',key='vc_model')
        a,b=st.columns(2)
        km=policy_km=None
        if not observed:
            km=a.number_input('기준 일평균 주행거리 (km/대/일)',min_value=0.,max_value=2000.,value=None,key='vc_km',
                              disabled=basis=='공식 시도 평균 대용값')
            policy_km=b.number_input('정책 시행 후 일평균 주행거리 (km/대/일)',min_value=0.,max_value=2000.,value=None,key='vc_policy_km')
        policy_total=None
        if observed:
            st.caption('대수×대당 거리 대신 관측 통과량×대표 구간거리×차량군 비중×평가일수를 사용합니다. 선택 시간구간만 평가하며 24시간·시군구 전체로 확대하지 않습니다.')
            policy_total=st.number_input('선택 시간구간 전체 평가기간의 정책 후 총 VKT (차량·km)',min_value=0.,max_value=1e15,value=None,key='vc_policy_total')
        st.caption('정책 주행거리는 준수·우회·대체 운행을 반영한 별도 입력입니다. 차량 규제 비율에서 자동으로 만들지 않습니다.')
        temperature=st.number_input('외기온도 조건 (℃)',-80.,70.,value=None,key='vc_temperature')
        st.write('속도 구간 두 개와 각 구간의 VKT 비중을 입력하세요. 한 구간은 비중 100%로 입력합니다.')
        a,b,c=st.columns(3)
        speed1=speed2=share=None
        if not observed and source_selection is None:
            speed1=a.number_input('기준 속도 1 (km/h)',5.,120.,value=None,key='vc_ref_speed1')
            speed2=b.number_input('기준 속도 2 (km/h)',5.,120.,value=None,key='vc_ref_speed2')
            share=c.number_input('기준 구간 1의 VKT 비중 (%)',0.,100.,value=None,key='vc_ref_share')
        if observed: st.caption('기준 속도는 위에서 선택한 관측 도로 평균 하나를 비중 100%로 전용합니다. 정책 속도는 아래에 별도로 입력하세요.')
        a,b,c=st.columns(3)
        pspeed1=pspeed2=pshare=delta=None
        if policy_speed_mode=='직접 입력':
            pspeed1=a.number_input('정책 속도 1 (km/h)',5.,120.,value=None,key='vc_pol_speed1')
            pspeed2=b.number_input('정책 속도 2 (km/h)',5.,120.,value=None,key='vc_pol_speed2')
            pshare=c.number_input('정책 구간 1의 VKT 비중 (%)',0.,100.,value=None,key='vc_pol_share')
        else:
            delta=a.number_input('모든 양의 VKT 시간 열의 정책 속도 변화 가정 (km/h)',-115.,115.,value=None,key='vc_source_delta')
        st.caption('관측 지점 수·시간 비율을 VKT 비중으로 사용하려면 별도 대표성 근거가 필요합니다. 평균 속도의 계수와 구간별 계수 평균은 다릅니다.')
        a,b=st.columns(2)
        nox=a.number_input('NOx 장치 저감률 (%)',0.,100.,value=0.,key='vc_device_nox')
        pm=b.number_input('PM2.5 장치 저감률 (%)',0.,100.,value=0.,key='vc_device_pm')
        device=st.text_input('장치 저감률 근거 (0이면 장치 미적용 가정 명시)',key='vc_device_note',max_chars=3000)
        note=st.text_area('대수·제작연월·주행·속도 조건의 자료 또는 가정',key='vc_note',max_chars=2000 if observed else 3000)
        confirmed=st.checkbox('실제 관측·지역 평균 대용·정책 가정의 차이와 열간 배기관만의 계산 범위를 확인했습니다.',key='vc_confirmed')
        submitted=st.form_submit_button('차량군 주행·배출계수로 계산',type='primary')
    def bins(first,second,pct):
        if pct is None: raise ValueError('속도별 VKT 비중을 입력해 주세요.')
        parts=[]
        if pct>0: parts.append(dict(speed_kmh=first,vkt_share=pct/100))
        if pct<100: parts.append(dict(speed_kmh=second,vkt_share=1-pct/100))
        return parts
    context=dict(label=names[region]+' · '+PROFILE_LABELS[profile],region=region,start=None if start is None else str(start),days=days,
        count=count,profile=list(profile),model=model,basis=basis,proxy=proxy,km=km,policy_km=policy_km,
        temperature=temperature,speeds=[speed1,speed2,share,pspeed1,pspeed2,pshare],device=[nox,pm,device],note=note,confirmed=confirmed,
        question=intake.get('text',''),road_selection=road_selection,policy_total=policy_total)
    if source_selection is not None:
        context.update(speed_selection=source_selection,speed_basis=speed_basis,policy_speed_mode=policy_speed_mode,policy_speed_delta=delta)
    if not observed and basis=='공식 시도 평균 대용값' and survey_year==2025:
        context['activity_measurement_confirmation']=activity_confirmed
    def record_current(record):
        if not record or fingerprint(context)!=fingerprint(record['context']) or versions!=record['versions']:return False
        if requested_targets is None:return 'answer_scope' not in record
        return (record.get('answer_scope',{}).get('requested_targets')==requested_targets and
            record.get('answer_scope_source')==coverage_source and
            fingerprint(record.get('historical_context'))==fingerprint(historical_context))
    if requested_targets is not None and not submitted and not record_current(st.session_state.get('vc_record')):
        from clicomap.planning.cohort_question import preflight
        from clicomap.planning.cohort_overview import preflight_lines
        from .question_requirements import render as render_scope
        guidance=preflight(context,requested_targets,historical_context)
        for line in preflight_lines(guidance):st.write(line)
        with st.expander('계산 전 요청 항목·입력 확인',expanded=False):
            render_scope(guidance)
    if submitted:
        st.session_state['vc_record']=None
        try:
            ref_km=proxy['daily_km'] if basis=='공식 시도 평균 대용값' and proxy else km
            if not start or days is None or (not observed and (count is None or ref_km is None or policy_km is None)):
                raise ValueError('기간·대수·기준/정책 주행거리를 입력하세요. 대용값이 없으면 직접 입력해야 합니다.')
            if basis=='공식 시도 평균 대용값' and not proxy: raise ValueError('이 조건의 주행 대용값은 미확보입니다.')
            end=start+timedelta(days=int(days)-1)
            if end.year!=start.year: raise ValueError('열화 연도를 구분하기 위해 연도를 넘는 평가는 연도별 차량군으로 나누어 주세요.')
            road=None
            activity_reference=None
            if activity_material is not None:
                from clicomap.planning.vehicle_activity import reference as build_activity
                activity_reference=build_activity(activity_material,region=region,vehicle_type=profile[0],fuel=profile[1],use=use,
                    count=count,evaluation_start=start.isoformat(),evaluation_days=int(days),confirmed=activity_confirmed)
            speed_reference=None
            if source_selection is not None:
                from clicomap.planning.traffic_speed import speed_reference as build_speed
                material,inputs=traffic_speed_inputs.selected_material(source_selection,region,speed_revision)
                if policy_speed_mode!='직접 입력' and delta is None:raise ValueError('정책 속도 변화 가정을 입력하세요.0은 변화 없음 가정입니다.')
                speed_reference=build_speed(material,**inputs,region=region,evaluation_start=start.isoformat(),evaluation_days=int(days),
                    policy_speed_delta=delta if policy_speed_mode!='직접 입력' else None)
            if observed:
                if not road_selection: raise ValueError('선택 지역의 도로 관측자료를 확보하지 못했습니다.')
                if policy_total is None: raise ValueError('정책 후 총 VKT를 별도 입력해 주세요.')
                road=road_reference(**{k:v for k,v in road_selection.items() if k!='status'},region=region,
                                    vehicle_type=profile[0],repetitions=int(days))
            cohort=dict(id='입력 차량군',vehicle_type=profile[0],fuel=profile[1],model_month=model,ambient_temperature_c=temperature,
                reference_total_vkt_km=road['reference_total_vkt_km'] if observed else count*ref_km*days,
                policy_total_vkt_km=policy_total if observed else count*policy_km*days,
                reference_speed_bins=road['reference_speed_bins'] if observed else speed_reference['reference_speed_bins'] if speed_reference else bins(speed1,speed2,share),
                policy_speed_bins=speed_reference['policy_speed_bins'] if speed_reference and speed_reference['policy_speed_bins'] is not None else bins(pspeed1,pspeed2,pshare),
                device_reduction_fraction={'NOx':nox/100,'PM2.5':pm/100},device_basis=device,
                activity_basis=road['activity_basis'] if observed else proxy['basis'] if basis=='공식 시도 평균 대용값' else '사용자 직접 입력: 차량군 실측 여부·범위는 아래 근거와 함께 확인',
                assumption_note=(note+'\n'+road['assumption_note']) if observed else note)
            if observed: cohort['road_observation_provenance']=road['provenance']
            if activity_reference:cohort['activity_reference_provenance']=activity_reference['provenance']
            if speed_reference:
                cohort['speed_profile_provenance']=speed_reference['provenance']
                cohort['assumption_note']+='\n'+speed_reference['assumption_note']
            result=evaluate_cohorts([cohort],source['factors'],inventory_year=start.year,assumptions_confirmed=confirmed)
            if speed_reference:
                from clicomap.planning.traffic_speed import aggregation_sensitivity
                result['speed_aggregation_sensitivity']=aggregation_sensitivity(result,source['factors'])
            used={f for row in result['rows'] for f in row['factor_ids']}
            used.update(f for row in result.get('speed_aggregation_sensitivity',[]) for f in row['mean_speed_factor_ids'])
            record=report.freeze(result,context,versions,[f for f in source['factors'] if f['id'] in used],
                requested_targets=requested_targets,historical_context=historical_context,answer_scope_source=coverage_source)
            st.session_state['vc_record']=record
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as exc: st.error(str(exc))
    record=st.session_state.get('vc_record')
    if record:
        if not record_current(record):
            st.warning('조건·근거가 변경되었습니다. 다시 계산한 뒤 보고서를 받으세요.'); return
        st.subheader('요약과 보고서')
        st.write(report.summary(record))
        if 'answer_scope' in record:
            from .question_requirements import render as render_scope
            with st.expander('요청 항목별 답변·관측 근거',expanded=False):
                render_scope(record['answer_scope'])
                if historical_context is not None:
                    st.caption('선택한 과거 관측 원장 전체와 지역·기간 일치 여부를 차량군 보고서에도 보존했습니다. 도시대기 관측은 차량군 감축량에 자동 적용하지 않습니다.')
        if source_selection is not None:
            from clicomap.reporting.traffic_speed import profile_summary
            for c in record['result']['cohorts']:
                if c.get('speed_profile_provenance'):st.write(profile_summary(c['speed_profile_provenance']))
            st.caption('같은 VKT·차령·장치 조건의 집계 방식 민감도입니다. 시간대별 EF 계산과 평균 속도 하나의 EF 계산을 대조하며 정책효과 검증이 아닙니다.')
            st.dataframe(record['result']['speed_aggregation_sensitivity'],hide_index=True,width='stretch')
        st.dataframe([{'차량군':r['id'],'물질':r['pollutant'],'기준 배출 (kg)':f'{r["reference_kg"]:,.6g}',
            '정책 배출 (kg)':f'{r["policy_kg"]:,.6g}','감축 (kg)':f'{r["reduction_kg"]:,.6g}'}
            for r in record['result']['rows']],hide_index=True,width='stretch')
        with st.expander('계수·열화·가정 근거'):
            for text in record['result']['assumptions']: st.write('• '+text)
            st.dataframe(record['factors'],hide_index=True,width='stretch')
        a,b,c=st.columns(3)
        a.download_button('차량군 보고서 HTML',report.report_html(record),'vehicle-cohort-report.html','text/html',key='vc_html')
        b.download_button('차량군 결과 CSV',report.results_csv(record),'vehicle-cohort-results.csv','text/csv',key='vc_csv')
        c.download_button('차량군 기록 JSON',dumps(record),'vehicle-cohort-result.json','application/json',key='vc_json')
