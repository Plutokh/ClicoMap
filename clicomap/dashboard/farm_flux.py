"""Public barn visit replay and explicit conditional flux comparison."""
import pandas as pd
import streamlit as st

from clicomap.data_access.farm_flux import load_farm_flux
from clicomap.planning.farm_flux import assess, example_request, POLLUTANTS, EVIDENCE
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.farm_flux import summary, result_rows, html_report, csv_report

MODES = ['공개 측정회차 재계산', '같은 기간의 조건 비교', '액비순환 실증 조건 검토']


def _references(data):
    with st.expander('국내39회 관측과 다른 사료·계절 실험의 매칭 한계'):
        st.write('전남 장성 양돈장:2020-05~2021-10 자돈20회·육성비육19회,각6시간 이상 주간 측정의 회차 평균입니다. 실제 시간별 원시값과 회차별 정확한 시간은 미확보입니다.')
        st.dataframe([dict(구분=o['group_label'], 날짜=o['date'], 두수=o['animals'], 일령=o['age_days'],
            **{'환기 m³/h':o['ventilation_m3_h'], '실내 °C':o['indoor_temperature_c'], '외기 °C':o['outdoor_temperature_c']},
            원문검토=' · '.join(o['quality_flags']) or '별도 태그 없음') for o in data['records']['observations']],
            hide_index=True, width='stretch')
        st.write('저단백 사료의 국내 농도 실험은 환기량·질량 감축·같은 사업 실제 비용이 없습니다. 다른2016년 사료비 산정과 강제로 결합하지 않습니다.')
        st.json(data['records']['intervention_references'], expanded=False)
        st.caption('지하채널 돈사의 계절별 관측은 다른 사육군입니다. 설치 전후의 정책 대조군이 아닙니다.')
        st.json(data['records']['seasonal_reference'], expanded=False)
        for source in data['manifest']['sources']:
            st.markdown('['+source['title']+']('+source['url']+')')


def render(question):
    st.subheader('2. 돈사 배출 수지 조건 확인')
    try:
        data = load_farm_flux()
    except (OSError, ValueError, KeyError) as exc:
        st.error('돈사 관측 근거를 확인하지 못했습니다: '+str(exc)); return
    if st.session_state.get('ff_question') != question:
        for k in list(st.session_state):
            if k.startswith('ff_'):
                del st.session_state[k]
        st.session_state['ff_question'] = question
    _references(data)
    st.info('유량×유입·배기 농도 차의 수지를 계산합니다. 사료나 설비 변경의 농도·휘산률을 자동 예측하지 않습니다.')
    mode = st.radio('돈사 수지 분석 방식', MODES, horizontal=True, key='ff_mode')
    if mode==MODES[2]:
        from .farm_interventions import render as render_interventions
        render_interventions(question)
        return
    if mode == MODES[1] and st.button('가상 수지 예시 채우기', key='ff_example'):
        ex = example_request(question)
        st.session_state['ff_pollutant'] = ex['pollutant']
        st.session_state['ff_rows'] = ex['rows']; st.session_state['ff_site_note'] = ex['site_note']
        st.session_state['ff_revision'] = st.session_state.get('ff_revision', 0)+1
        st.session_state['ff_confirmed'] = False; st.session_state['ff_record'] = None
    pollutant = st.selectbox('계산할 배출 물질', list(POLLUTANTS), key='ff_pollutant')
    unit = 'ppm (부피분율)' if pollutant == 'NH3' else 'µg/m³ (직접 입자)'
    st.caption('농도 단위: '+unit+' · TSP·PM10·PM2.5는 중첩 분획이므로 서로 더하지 않습니다.')
    if mode == MODES[0]:
        groups = {'piglet':'자돈', 'growing-finishing':'육성·비육돈'}
        group = st.selectbox('공개 관측 사육군', list(groups), format_func=groups.get, key='ff_group')
        choices = {o['id']:o for o in data['records']['observations'] if o['group'] == group}
        oid = st.selectbox('재계산할 측정회차', list(choices), index=None,
                           format_func=lambda k:choices[k]['date'], key='ff_observation_'+group)
        if oid:
            o = choices[oid]; c = o['concentrations'][pollutant]
            st.write(f"공개 관측: {o['group_label']} {o['date']} · Table{o['locator']['table']} · 보충PDF{o['locator']['pdf_page']}쪽")
            conditions = [dict(항목=label, 값='미확보' if value is None else str(value), 단위=u, 근거=status)
                for label, value, u, status in [
                    ('두수',o['animals'],'두','공개 회차 보고값'),
                    ('배기 유량',o['ventilation_m3_h'],'m³/h','공개 회차 평균'),
                    ('배기 농도',c['outlet'],unit,'공개 회차 평균;n/a는 미확보'),
                    ('외기 농도',c['background'],unit,'외기 언덕 측정;실제 유입의 대용'),
                    ('실내 온도',o['indoor_temperature_c'],'°C','공개 회차 평균'),
                    ('외기 온도',o['outdoor_temperature_c'],'°C','공개 회차 평균'),
                    ('환산 압력',100.4436 if pollutant=='NH3' else '해당 없음','kPa',
                     'NH3 원문 고도 기반 적용;시각별 실측 아님' if pollutant=='NH3' else '직접 PM 질량농도에는 사용하지 않음'),
                    ('정확한 측정시간',o['exact_measurement_hours'],'h','논문은 각6h 이상만 제시')]]
            st.dataframe(conditions, hide_index=True, width='stretch')
            st.json(o, expanded=False)
            for flag in o['quality_flags']:
                if '배기 ' in flag:
                    st.warning('원문 분획 검토: '+flag)
                else:
                    st.caption('원문 표시값 검토: '+flag)
        basis = None
        if pollutant == 'NH3':
            basis = st.selectbox('NH3 환산 온도 기준', ['indoor', 'outdoor'], index=None,
                format_func=lambda k:{'indoor':'실내 온도를 배기유량의 기준으로 가정', 'outdoor':'외기 온도를 유량의 기준으로 가정'}[k], key='ff_basis')
            st.warning('원문은 환산식T의 위치를 명확히 지정하지 않았습니다. 온도를 선택해 재계산하고 원문 공표EF는 따로 보존합니다. 압력100.4436kPa도 원문 고도 기반 적용값이며 시각별 실측이 아닙니다.')
        with st.expander('회차 평균을 다른 기간에 적용 (선택·가정)'):
            hours = st.number_input('평균을 전용할 시나리오 시간 h', min_value=0., value=None, key='ff_hours')
            period_note = st.text_area('기간·운전 지속 전용 가정', max_chars=4000, key='ff_period_note')
            st.caption('비워 두면 kg/h만 계산합니다. 논문의 최소6시간을 회차의 정확한 관측시간으로 채우지 않습니다.')
        request = dict(mode='public', question=question, observation_id=oid, pollutant=pollutant,
                       temperature_basis=basis, hours=hours, period_note=period_note)
    else:
        site = st.text_area('같은 대상·기간·유량/농도 기준과 근거', max_chars=4000, key='ff_site_note')
        if 'ff_rows' not in st.session_state:
            sample = example_request(question)['rows'][0]
            st.session_state['ff_rows'] = [{k:('구간1' if k=='label' else '가정' if k=='evidence' else '' if k=='note' else None) for k in sample}]
        columns = dict(label=st.column_config.TextColumn('구간 이름'), hours=st.column_config.NumberColumn('시간 h', min_value=0.),
                       evidence=st.column_config.SelectboxColumn('행 근거 구분', options=list(EVIDENCE)), note=st.column_config.TextColumn('행 근거·가정'))
        for prefix, label in [('base','기준'), ('policy','대안')]:
            for k, title in [('flow','유량 m³/h'), ('inlet','유입 농도'), ('outlet','배기 농도'), ('temperature','온도 °C'), ('pressure','압력 kPa')]:
                columns[prefix+'_'+k] = st.column_config.NumberColumn(label+' '+title, min_value=-50. if k=='temperature' else 0.)
        edited = st.data_editor(pd.DataFrame(st.session_state['ff_rows']), num_rows='dynamic', hide_index=True,
            key='ff_editor_'+str(st.session_state.get('ff_revision',0)), column_config=columns, width='stretch',
            column_order=['label','hours','base_flow','policy_flow','base_outlet','policy_outlet','base_inlet','policy_inlet',
                          'base_temperature','policy_temperature','base_pressure','policy_pressure','evidence','note'])
        st.caption('표를 가로로 이동해 유입 농도·온도·압력·근거를 입력하세요. 농도와 유량은 동시 구간의 같은 체적·수분 기준이어야 합니다. 한 행에 가정이 섞이면 행 근거를 가정으로 두고 항목별 출처를 적으세요. NH3는 온도·압력이 필수입니다.')
        rows = edited.astype(object).where(pd.notna(edited),None).to_dict('records')
        st.session_state['ff_snapshot_rows']=rows
        with st.expander('같은 기간·범위의 비용 시나리오 (선택)'):
            a,b = st.columns(2)
            base_cost = a.number_input('기준 입력 비용 원', min_value=0., value=None, key='ff_base_cost')
            policy_cost = b.number_input('대안 입력 비용 원', min_value=0., value=None, key='ff_policy_cost')
            cost_note = st.text_area('비용 시점·포함 항목·금액 근거', max_chars=4000, key='ff_cost_note')
            st.caption('사료·전력·약제·정비 등 동일한 범위를 입력하세요. 입력 금액은 지급 검증을 거친 실제 사업비가 아닙니다. 다른 실험의 과거 사료비를 자동 입력하지 않습니다.')
        request = dict(mode='comparison', question=question, site_note=site, pollutant=pollutant, rows=rows,
                       base_cost_krw=base_cost, policy_cost_krw=policy_cost, cost_note=cost_note)
    request['confirmed'] = st.checkbox('같은 기준의 수지·자료 결측·관측/가정·정책 인과효과의 경계를 확인했습니다', key='ff_confirmed')
    if st.button('돈사 배출 수지 계산하기', key='ff_calculate'):
        try:
            st.session_state['ff_record'] = assess(data, request)
        except (ValueError, TypeError, KeyError) as exc:
            st.session_state['ff_record'] = None; st.error(str(exc))
    doc = st.session_state.get('ff_record')
    if not doc:
        return
    if fingerprint(doc['request']) != fingerprint(request) or doc['data_versions'] != data['versions']:
        st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 돈사 보고서를 받을 수 있습니다.'); return
    st.subheader('3. 돈사 배출 수지 요약과 보고서')
    st.write(summary(doc)); st.dataframe(result_rows(doc), hide_index=True, width='stretch')
    st.warning('배출속도 또는 명시한 기간 수지입니다. 정책의 인과 감축·2차PM·건강편익·실제 전체비용은 미산출입니다. 자료 있는 시간의 소계는 전체기간 총량이 아닙니다.')
    with st.expander('구간별 결과·한계·근거'):
        st.dataframe(doc['rows'], hide_index=True, width='stretch'); st.write(doc['method'])
        for note in doc['limitations']:
            st.caption(note)
    a,b,c = st.columns(3)
    a.download_button('돈사 수지 보고서 HTML', html_report(doc), 'farm-flux-report.html', 'text/html', key='ff_html')
    b.download_button('돈사 수지 계산 CSV', csv_report(doc), 'farm-flux-results.csv', 'text/csv', key='ff_csv')
    c.download_button('돈사 수지 계산 JSON', dumps(doc), 'farm-flux-result.json', 'application/json', key='ff_json')
