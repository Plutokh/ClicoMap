"""Question → applicability and heat-service conditions → result and downloads."""
import streamlit as st

from clicomap.assistant.boiler import suggested_loads
from clicomap.data_access.boiler_load import load_boiler_load
from clicomap.planning.boiler_load import assess
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.boiler_load import html_report, csv_report, summary, comparison_rows


def render(question):
    st.subheader('2. 보일러 조건 확인')
    try:
        data = load_boiler_load()
    except (OSError, ValueError, KeyError) as exc:
        st.error('보일러 부하 자료를 확인하지 못했습니다: '+str(exc)); return
    st.info('현재 확보한 부하별 자료는2015년 LB-800(LNG, 10t/h) 검사사본의6점입니다. 질문의 현장에 자동 적용하지 않습니다.')
    st.caption('실제 부하53.4~103.5%만 지원 · 인접점 구간 보간 · 검증된 일반 비선형 연소모델 아님')
    if st.session_state.get('bl_question') != question:
        for k in list(st.session_state):
            if k.startswith('bl_'):
                del st.session_state[k]
        st.session_state['bl_question'] = question
        st.session_state['bl_record'] = None
        a,b = suggested_loads(question)
        if a is not None:
            st.session_state['bl_reference_load'] = a
            st.session_state['bl_alternative_load'] = b
    selected = st.selectbox('검사자료 적용 방법', ['검사사례 재현 (LB-800, 2015년)', '다른 현장의 대용 자료로 검토'],
        index=None, placeholder='현장과 자료의 관계를 먼저 선택하세요', key='bl_profile_use')
    site = st.text_input('현장·기종과 적용범위 설명', key='bl_site_note', max_chars=2000)
    basis_label = st.radio('비교 기준', ['같은 운전시간', '같은 열공급량 (효율 가정 필요)'],
        index=1 if '같은 열' in question else 0, key='bl_basis')
    a,b = st.columns(2)
    reference_load = a.number_input('기준 실제 부하 %', value=None, key='bl_reference_load')
    alternative_load = b.number_input('대안 실제 부하 %', value=None, key='bl_alternative_load')
    hours = a.number_input('기준 운전시간 h', min_value=0., value=None, key='bl_reference_hours')
    period = b.number_input('분석기간 전체 시간 h', min_value=0., value=None, key='bl_period_hours', help='대안 필요 운전시간도 이 기간 안에 들어와야 합니다.')
    eq = basis_label.startswith('같은 열공급량')
    e1 = e2 = lhv = None; enote = lnote = ''
    if eq:
        st.warning('실제 효율곡선은 미확보입니다. 아래 두 효율은 저위발열량 기준의 사용자 가정이며, 부하율을 효율로 사용하지 않습니다.')
        c,d = st.columns(2)
        e1 = c.number_input('기준 유효 열효율 가정 % (LHV)', min_value=0., max_value=100., value=None, key='bl_eta_ref')
        e2 = d.number_input('대안 유효 열효율 가정 % (LHV)', min_value=0., max_value=100., value=None, key='bl_eta_alt')
        enote = st.text_input('부하별 효율 근거·가정', key='bl_efficiency_note', max_chars=2000)
        lhv = st.number_input('LNG 저위발열량 가정 MJ/Nm³', min_value=0., value=None, key='bl_lhv')
        lnote = st.text_input('발열량·체적 표준상태 일치 근거·가정', key='bl_lhv_note', max_chars=2000,
            help='검사사본의 Nm³ 온도·압력 기준은 미확보입니다. 같은 연료와 체적상태를 가정한다면 그 사실을 적으세요.')
    else:
        st.caption('같은 시간의 연료 사용량을 비교합니다. 두 조건의 실제 열공급량이 같다는 뜻은 아닙니다.')
    price = st.number_input('동일 LNG 단가 가정 원/Nm³ (선택)', min_value=0., value=None, key='bl_price')
    pnote = st.text_input('단가 가격시점·세금·적용 가정 (단가 입력 시 필수)', key='bl_price_note', max_chars=2000)
    confirmed = st.checkbox('검사사본의 적용범위·보간과 운전·효율·가격 가정을 확인했습니다', key='bl_confirmed')
    request = dict(question=question, profile_use={'검사사례 재현 (LB-800, 2015년)':'historical_test','다른 현장의 대용 자료로 검토':'other_site_proxy'}.get(selected),
        site_note=site, reference_load=reference_load, alternative_load=alternative_load, reference_hours=hours,
        period_hours=period, basis='equal_useful_heat' if eq else 'equal_hours',
        reference_efficiency=None if e1 is None else e1/100, alternative_efficiency=None if e2 is None else e2/100,
        efficiency_note=enote, lhv_mj_nm3=lhv, lhv_note=lnote, gas_price_krw_nm3=price, price_note=pnote, confirmed=confirmed)
    if st.button('보일러 조건으로 계산하기', key='bl_calculate'):
        try:
            st.session_state['bl_record'] = assess(data, request)
        except (ValueError, TypeError, KeyError) as exc:
            st.session_state['bl_record'] = None
            st.error(str(exc))
    doc = st.session_state.get('bl_record')
    if doc:
        if fingerprint(request) != fingerprint(doc['request']) or data['versions'] != doc['data_versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 보고서를 받을 수 있습니다.'); return
        st.subheader('3. 보일러 비교 요약과 보고서')
        st.write(summary(doc))
        st.dataframe(comparison_rows(doc), hide_index=True, width='stretch')
        st.caption('기준 응답: '+doc['reference']['status']+' · 대안 응답: '+doc['alternative']['status'])
        st.warning('NOx 농도 차이는 감축 중량이 아닙니다. 설치비·증분운영비·PM2.5·건강편익·전체 순편익은 미산출입니다.')
        with st.expander('확보한 측정점·모델·부족한 자료'):
            st.dataframe(data['records']['profile']['points'], hide_index=True, width='stretch')
            for note in doc['limitations']:
                st.write('• '+note)
            st.dataframe(doc['missing_inputs'], hide_index=True, width='stretch')
        a,b,c = st.columns(3)
        a.download_button('보일러 보고서 HTML', html_report(doc), 'boiler-load-report.html', 'text/html', key='bl_html')
        b.download_button('보일러 계산 CSV', csv_report(doc), 'boiler-load-results.csv', 'text/csv', key='bl_csv')
        c.download_button('보일러 계산 JSON', dumps(doc), 'boiler-load-result.json', 'application/json', key='bl_json')
