"""Question to explicit vessel/scope/electricity confirmation and portable report."""
import streamlit as st

from clicomap.assistant.shore_power import suggested_year
from clicomap.data_access.shore_power import load_shore_power
from clicomap.planning.documents import dumps, fingerprint
from clicomap.planning.shore_power import assess
from clicomap.reporting.shore_power import comparison_rows, csv_report, html_report, summary

METHODS = {'none': '공개 기록만 검토', 'low_load_test': '130kW·80L/h 보고 저부하점 전용',
           'rated_sfoc': '정격 SFOC 186g/kWh축 전용', 'part_load_curve': '제조사 부분부하 연비곡선 전용'}


def render(question, *, observations_only=False):
    st.subheader('2. 육상전력 현장·기간·비교 조건 확인')
    try:
        data = load_shore_power()
    except (OSError, ValueError, KeyError) as exc:
        st.error('육상전력 근거를 불러오지 못했습니다: ' + str(exc))
        return
    if st.session_state.get('sp_question') != question:
        for key in list(st.session_state):
            if key.startswith('sp_'):
                del st.session_state[key]
        st.session_state['sp_question'] = question
        st.session_state['sp_record'] = None
        st.session_state['sp_year'] = suggested_year(question)
    st.info('확보한 현장은 탐사선 나라호 한 척입니다. 2019~2023년 전력 사용량·전기요금의 발표 집계와 발전기 비교 가정을 구분합니다.')
    with st.expander('이전 연도 관측·요금 기록과 출처', expanded=True):
        records = [dict(연도=x['year'], 육상전력_kWh=x['shore_kwh'], 발표_전기요금_원=x['electricity_krw'],
                        경유_연평균_원_L=x['mgo_krw_l']) for x in data['case']['records']]
        st.dataframe(records, hide_index=True, width='stretch')
        st.line_chart(records, x='연도', y='육상전력_kWh')
        st.caption('같은 선박의 연간 집계입니다. 정박일수·전력 수요·운전·요금 변화를 통제한 전후 정책효과나 다른 항만의 시계열이 아닙니다. 월별 원시값은 연결하지 않았습니다.')
        st.link_button('국내 현장 원문과 표4 확인', 'https://english.ksfme.or.kr/_PR/view/?aidx=40918&bidx=3699')
    if observations_only:
        use = 'published_case'
        st.caption('과거 검토 목적에서는 나라호의 공개 연간 기록만 확인합니다. 반사실 발전기 비교는 위에서 계획·가정 비교를 선택해야 합니다.')
    else:
        use = st.selectbox('이번에 검토할 적용 범위', ['published_case', 'other_site_proxy'], index=None,
            format_func=lambda v: {'published_case': '나라호 공개 연간 기록 검토', 'other_site_proxy': '다른 선박·현장의 자체 전력 수요 가정'}[v], key='sp_use')
    year = st.selectbox('공개 근거 연도 (다른 현장은 참고 연도)', [x['year'] for x in data['case']['records']], index=None, key='sp_year')
    if use is None or year is None:
        if st.session_state.get('sp_record'):
            st.warning('적용 범위 또는 근거 연도가 변경되었습니다. 다시 확인해야 보고서를 받을 수 있습니다.')
        st.caption('적용 범위와 공개 근거 연도를 선택해 주세요. 질문의 지역·기간을 나라호 연간 값으로 자동 환산하지 않습니다.')
        return
    site_note = st.text_area('대상 선박·현장·기간과 공개 자료의 적용 범위', max_chars=4000, key='sp_site_note',
        placeholder='예: 나라호 2023년 공개 집계만 검토 / 인천의 별도 선박 2일 수요는 사용자 입력 가정')
    energy = period = shore_cost = shore_year = None
    shore_note = ''
    if use == 'other_site_proxy':
        st.warning('다른 현장에는 자체 수요를 입력합니다. 나라호 연간 전력·전기요금을 이틀 또는 항만 전체로 나누어 쓰지 않습니다.')
        a, b = st.columns(2)
        energy = a.number_input('자체 분석기간 전체 전력 수요 kWh', min_value=0., value=None, key='sp_energy')
        period = b.number_input('자체 분석기간 전체 시간 h', min_value=0., value=None, key='sp_period')
        with st.expander('다른 현장의 대응 전기비 가정 (선택)'):
            shore_cost = st.number_input('자체 전력 수요에 대응하는 전기비 원', min_value=0., value=None, key='sp_shore_cost')
            if shore_cost is not None:
                shore_year = st.number_input('자체 전기비 가격연도', min_value=1, max_value=9999, value=None, step=1, key='sp_shore_year')
                shore_note = st.text_input('자체 전기비의 기간·세금·접속요금 범위·근거', max_chars=4000, key='sp_shore_note')
    method = 'none' if observations_only else st.selectbox('발전기를 계속 썼을 경우의 비교 방식', list(METHODS), format_func=METHODS.get, key='sp_method')
    eta = density = power = grid = user_price = price_year = None
    segments = []
    price_basis = 'none'
    grid_note = price_note = ''
    if method != 'none':
        st.caption('동일한 전력량을 공급하는 조건부 비교입니다. 실제 발전기 지출이나 검증된 정책 감축량이 아닙니다.')
        st.caption('원문 사양표의900rpm과 정격연비 설명의720rpm이 다릅니다. 이를 임의로 고치거나 정격연비·제조사 곡선을 동일 정박 장치의 실측 성능으로 확정하지 않습니다.')
        a, b = st.columns(2)
        eta = a.number_input('축→전기 효율 가정 (0 초과~1)', min_value=0., max_value=1., value=None, key='sp_eta')
        density = b.number_input('연료 밀도 가정 kg/L (체적 온도 일치)', min_value=0., value=None, format='%.4f', key='sp_density')
        st.caption('기존 검토의 효율0.9는 가정입니다. 원문의 밀도0.8504kg/L는15℃ 값이며 실제 소비 체적의 온도 일치가 필요합니다.')
        if method == 'low_load_test':
            st.caption('전력량÷130kW전기×80L/h. 연료 L에 효율을 다시 나누지 않습니다. 효율은 별도 NOx 축출력 환산에만 적용합니다.')
        elif method == 'rated_sfoc':
            st.caption('전력량÷효율×정격186g/kWh축. 실제 정박 연비·운전시간·기간 내 공급능력은 검증되지 않습니다.')
        else:
            st.warning('제조사 H17/28 곡선은 나라호 정박 발전기와 동일 기종·장치인지 미확인입니다. 정격축출력을 직접 입력해야 하며 25~100% 범위에서만 계산합니다.')
            power = st.number_input('가정 발전기 정격축출력 kW (전기출력과 구분)', min_value=0., value=None, key='sp_power')
            count = st.number_input('부하 구간 수', min_value=1, max_value=24, value=1, step=1, key='sp_count')
            for i in range(count):
                a, b = st.columns(2)
                load = a.number_input(f'{i+1}구간 부하율 %', min_value=25., max_value=100., value=None, key=f'sp_load_{i}')
                share = b.number_input(f'{i+1}구간 전력량 비중 %', min_value=0., max_value=100., value=None, key=f'sp_share_{i}')
                segments.append(dict(load_fraction=None if load is None else load/100,
                                     energy_share=None if share is None else share/100))
            st.caption('전력량 비중 합계는100%입니다. 구간 시간=구간 전력량÷(정격축출력×부하율×효율). 시간 비중을 그대로 입력하지 마세요. 필요 시간이 분석기간을 넘으면 계산을 막습니다.')
        price_basis = st.selectbox('발전기 연료 단가 근거', ['none', 'published_mgo_average', 'user'],
            format_func=lambda v: {'none': '단가 미확보 · 연료비 미산출', 'published_mgo_average': '선택한 출처 연도의 발표 경유 평균단가 전용', 'user': '사용자 단가 가정'}[v], key='sp_price_basis')
        if price_basis == 'user':
            a, b = st.columns(2)
            user_price = a.number_input('연료 단가 가정 원/L', min_value=0., value=None, key='sp_price')
            price_year = b.number_input('연료 단가 가격연도', min_value=1, max_value=9999, value=None, step=1, key='sp_price_year')
            price_note = st.text_input('연료단가의 가격시점·세금·적용 근거', max_chars=4000, key='sp_price_note')
        st.caption('연료비와 전기비의 가격연도가 같을 때만 차이를 계산합니다. 공개 평균단가는 가상의 발전기 지출 계산에 쓰는 값입니다.')
        with st.expander('전력 공급 과정의 NOx 계수 (선택)'):
            grid = st.number_input('소비단 전력 NOx 계수 가정 kg/kWh', min_value=0., value=None, format='%.6f', key='sp_grid')
            if grid is not None:
                grid_note = st.text_area('전력계수의 연도·발전/소비 경계·손실·전용 근거', max_chars=4000, key='sp_grid_note')
            st.caption('미입력은0이 아닙니다. 공급 전력 배출과 NOx 순대체량을 미산출로 둡니다. NOx를 PM2.5나 건강편익으로 바꾸지 않습니다.')
    proxy = False
    if method != 'none' or use == 'other_site_proxy':
        proxy = st.checkbox('다른 현장·연료·부하의 자료 전용과 운전·가격 가정을 확인했습니다', key='sp_proxy')
    confirmed = st.checkbox('나라호 공개 기록과 이번 적용 범위·가정·미확보 항목을 구분했습니다', key='sp_confirmed')
    request = dict(question=question, profile_use=use, site_note=site_note, year=year,
        electricity_kwh=energy, period_hours=period, fuel_method=method, generator_efficiency=eta,
        fuel_density_kg_l=density, price_basis=price_basis, fuel_price_krw_l=user_price,
        price_year=price_year, price_note=price_note, shore_cost_krw=shore_cost,
        shore_price_year=shore_year, shore_cost_note=shore_note, rated_shaft_kw=power,
        load_segments=segments, grid_nox_kg_kwh=grid, grid_note=grid_note,
        confirmed=confirmed, proxy_confirmed=proxy)
    if st.button('선택한 육상전력 조건으로 기록·계산하기', key='sp_calculate'):
        try:
            st.session_state['sp_record'] = assess(data, request)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            st.session_state['sp_record'] = None
            st.error(str(exc))
    doc = st.session_state.get('sp_record')
    if not doc:
        return
    if fingerprint(doc['request']) != fingerprint(request) or doc['source_snapshot']['versions'] != data['versions']:
        st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 육상전력 보고서를 받을 수 있습니다.')
        return
    st.subheader('3. 육상전력 요약과 보고서')
    st.write(summary(doc))
    st.dataframe(comparison_rows(doc), hide_index=True, width='stretch')
    with st.expander('계산 방법·조건별 근거·미확보 입력'):
        st.write(doc['formula'])
        if doc['segments']:
            st.dataframe(doc['segments'], hide_index=True, width='stretch')
        for note in doc['limitations'] + doc['missing_inputs']:
            st.write('• ' + note)
    a, b, c = st.columns(3)
    a.download_button('육상전력 HTML 보고서', html_report(doc), 'shore-power-report.html', 'text/html', key='sp_html')
    b.download_button('육상전력 CSV 결과', csv_report(doc), 'shore-power-results.csv', 'text/csv', key='sp_csv')
    c.download_button('육상전력 JSON 기록', dumps(doc)+'\n', 'shore-power-result.json', 'application/json', key='sp_json')
