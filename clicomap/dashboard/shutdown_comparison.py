"""Compare the two 2018 shutdown evaluations in the same view."""

from statistics import fmean

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.data_access import boryeong_shutdown, samcheonpo_shutdown

from .result_overview import _draw, result_header
from .side_panel import docked, select


COMPARE_VIEW = 'cw_shutdown_compare_view'
DETAIL = 'cw_shutdown_compare_detail'
METHODS = (
    ('without', '미시행 추정', '#a26943', 'dash'),
    ('fixed', '고정 보정 추정', '#716596', 'dot'),
    ('wind_adjusted', '풍향 보정 추정', '#16796a', 'solid'),
    ('observed', '실제 관측', '#253747', 'solid'),
)
ERROR_FIELDS = {'보정 전': 'without', '고정 보정': 'fixed', '풍향 보정': 'wind_adjusted'}
ALL_DATES = '지점별 유효일'
SHARED_DATES = '두 지점 공통일'
DISPATCH_DATES = '공통일 중 삼천포 5분 출력 완전'
HISTORICAL = '1–2월·7–9월 기준'
PRE_POLICY = '시행 전 1–2월 기준'


def _holdout(rows, dates):
    return [row for row in rows if dates[0] <= row['date'] <= dates[1]]


def _number(value):
    return None if value in ('', None) else float(value)


def _evaluation_dates(cases, dispatch):
    valid = [{row['date'] for row in rows if all(row[field] not in ('', None)
                                                for field in ('observed', *ERROR_FIELDS.values()))}
             for _, _, _, rows in cases]
    shared = valid[0] & valid[1]
    samples = {ALL_DATES: valid, SHARED_DATES: [shared, shared]}
    if dispatch:
        audit, records = dispatch
        complete = {day for day in shared if day in records and all(
            int(records[day][f'unit_{unit}_slots']) == audit['slots_per_day'] for unit in (1, 2))}
        samples[DISPATCH_DATES] = [complete, complete]
    return {label: dates for label, dates in samples.items() if all(dates)}


def _figure(cases, dates_by_site):
    chart = make_subplots(rows=1, cols=2, shared_yaxes=True, horizontal_spacing=.08,
                          subplot_titles=[receptor for _, receptor, _, _ in cases])
    for column, ((_, _, _, rows), dates) in enumerate(zip(cases, dates_by_site, strict=True), start=1):
        for key, label, color, dash in METHODS:
            chart.add_trace(go.Scatter(x=[day['date'] for day in rows],
                                       y=[_number(day[key]) if day['date'] in dates else None for day in rows],
                                       name=label, legendgroup=key, showlegend=column == 1,
                                       connectgaps=False, mode='lines+markers', marker=dict(size=3),
                                       line=dict(color=color, dash=dash, width=1.8),
                                       hovertemplate='%{y:.2f} µg/m³<extra>%{fullData.name}</extra>'), row=1, col=column)
    chart.update_xaxes(tickformat='%-m월 %-d일', tickvals=['2018-05-01', '2018-06-01', '2018-06-30'])
    chart.update_yaxes(rangemode='tozero')
    chart.update_yaxes(title='PM₂.₅ (µg/m³)', row=1, col=1)
    chart.update_layout(hovermode='x unified')
    return chart


def _mae_table(cases, dates_by_site):
    values = []
    for (name, receptor, _, rows), dates in zip(cases, dates_by_site, strict=True):
        sample = [row for row in rows if row['date'] in dates]
        mae = {label: fmean(abs(float(row[field]) - float(row['observed'])) for row in sample)
               for label, field in ERROR_FIELDS.items()}
        values.append({'발전소': name, '농도 관측 지점': receptor, '검증일': len(sample), **mae,
                       '풍향 보정−보정 전': mae['풍향 보정'] - mae['보정 전']})
    formats = {key: st.column_config.NumberColumn(format='%.2f')
               for key in ('보정 전', '고정 보정', '풍향 보정', '풍향 보정−보정 전')}
    st.dataframe(values, hide_index=True, width='stretch', height=107, column_config=formats, key='cw_shutdown_mae')


def _wind_table(cases):
    st.markdown('### 상풍·하풍 관측과 검증')
    values = []
    for name, _, report, _ in cases:
        for source, label in (('isd', 'NOAA 실측'), ('era5', 'ERA5 재분석')):
            for role, direction in (('target_downwind', '하풍'), ('target_upwind', '상풍')):
                entry = report['pairs'][source][role]
                held = entry['holdout']
                mae = held['mae']
                values.append({'발전소': name, '풍향': label, '평가 지점': direction, '동시 관측일': held['matched_days'],
                               '동시 시각': held['matched_slots'], '보정에 쓴 날': entry['early_days'] if role == 'target_downwind' else None,
                               '관측 농도차': held['mean_target_minus_reference'],
                               '보정 전 MAE': mae['without'], '보정 후 MAE': mae['adjusted'] if role == 'target_downwind' else None})
    formats = {key: st.column_config.NumberColumn(format='%.2f') for key in ('관측 농도차', '보정 전 MAE', '보정 후 MAE')}
    st.dataframe(values, hide_index=True, width='stretch', height=246, column_config=formats, key='cw_shutdown_pairs')
    st.caption('삼천포는 통영 무전동(굴뚝 동남동, 30.1 km)과 하동읍(서북서, 36.9 km)을 비교했습니다. 두 지점이 '
               '굴뚝 기준 상풍·하풍에 동시에 놓이는 시각만 짝지었습니다. NOAA는 3시간 간격 실측, ERA5는 시간별 격자 재분석입니다.')
    st.caption('관측 농도차와 MAE의 단위는 µg/m³입니다. 농도차는 평가 지점에서 맞은편 지점을 뺀 값입니다.')
    st.caption('하풍 보정에는 기준·보정 기간에 각각 7일 이상이 필요합니다. 상풍 비교는 참고 관측이며 하풍 보정식을 적용하지 않습니다.')


def _paired_figure(paired, dates, source, selected):
    chart = go.Figure()
    for role, label, color in (('target_downwind', '통영 하풍', '#16796a'),
                               ('target_upwind', '통영 상풍', '#416586')):
        matched = [row for row in paired if row['wind_source'] == source and
                   row['exposure'] == role and row['date'] in dates]
        chart.add_trace(go.Scatter(
            x=[row['date'] for row in matched],
            y=[float(row['observed']) - float(row['upstream_or_reverse_site']) for row in matched],
            customdata=[int(row['slots']) for row in matched],
            name=label, mode='markers', marker=dict(size=7, color=color),
            hovertemplate='%{y:+.2f} µg/m³ · %{customdata}개 동시 관측<extra>%{fullData.name}</extra>',
        ))
    chart.update_xaxes(type='date', range=[dates[0], dates[-1]], tickformat='%-m월 %-d일')
    chart.update_yaxes(title='통영−하동 (µg/m³)', zeroline=True)
    chart.update_layout(shapes=[dict(type='line', xref='x', x0=selected, x1=selected, yref='paper', y0=0, y1=1,
                                     line=dict(color='#616d73', dash='dot', width=1))])
    return chart


def _samcheonpo_day(spec, report, rows, paired, dispatch, stack, replay):
    st.markdown('### 삼천포 날짜별 증거와 대입식')
    periods = {'5–6월 별도 검증': spec['applied_holdout'], '3–4월 보정': spec['applied_fit']}
    period = st.segmented_control('삼천포 날짜별 조회 기간', list(periods), default=next(iter(periods)),
                                  required=True, key='cw_shutdown_day_period')
    by_date = {row['date']: row for row in _holdout(rows, periods[period])}
    dates = list(by_date)
    selected = st.selectbox('삼천포 날짜', dates, key='cw_shutdown_compare_day')
    day = by_date[selected]
    prediction = replay[0][selected] if replay else day
    beta = replay[1] if replay else report['daily']['wind_full_exposure_shift']
    month = next(row for row in report['operation']['monthly'] if row['month'] == selected[:7])
    st.write(f"**정부 시행 일정** · {selected} 가동중단 기간에 포함")
    st.write(f"**발전 실적 · 월 단위** · {month['month']} 1호기 {month['unit_1_mwh']:,} MWh · "
             f"2호기 {month['unit_2_mwh']:,} MWh · 3–6호기 합계 {month['units_3_to_6_mwh']:,} MWh")
    st.caption('선택일의 호기별 일일 발전량과 굴뚝 질량은 미확보입니다. '
               '농도 추정에는 비교 지역 농도와 기상을 사용했습니다.')
    if stack:
        st.markdown(f"**남동발전 굴뚝 월평균 농도 · {month['month']}**")
        st.dataframe([{'호기 묶음': entry['unit_group'], 'SOₓ (ppm)': entry['sox_ppm'],
                       'NOₓ (ppm)': entry['nox_ppm'], '먼지 (mg/Sm³)': entry['dust_mg_sm3']}
                      for entry in stack['rows'] if entry['month'] == month['month']],
                     hide_index=True, width='stretch', height=107, key='cw_shutdown_monthly_stack')
        st.caption('호기 묶음의 월평균입니다. 1·2호기만의 배출이나 일별 배출 질량을 계산할 유량·가동시간은 없습니다.')
        st.markdown(f"[남동발전 월별 굴뚝 원장]({stack['source_url']})")
    if dispatch and selected in dispatch[1]:
        audit, ledger = dispatch
        records = ledger[selected]
        parts = [f"{unit['code']} 최대 {float(records[f'unit_{i}_maximum_mw']):g} MW "
                 f"({records[f'unit_{i}_slots']}/{audit['slots_per_day']}개 시각)"
                 for i, unit in enumerate(audit['units'], start=1)]
        complete = all(int(records[f'unit_{i}_slots']) == audit['slots_per_day'] for i in (1, 2))
        coverage = '시각 완전' if complete else '누락 시각 있음'
        st.caption('**전력거래소 5분 송전단 출력 · 호기 추정 연결** · ' + ' / '.join(parts) + f' · {coverage}')
    observed = f"{float(day['observed']):.2f} µg/m³" if day['observed'] else '일평균에 필요한 관측 부족'
    st.write(f"**통영 무전동 실제 관측** · {observed} · 유효 시간 {day['observation_hours']}/24")
    if _number(prediction['wind_adjusted']) is not None:
        st.caption(f'농도 대입식 · {PRE_POLICY if replay else HISTORICAL}')
        without, adjusted = (float(prediction[key]) for key in ('without', 'wind_adjusted'))
        st.code(f"풍향 보정 = max(0, {without:.2f} + ({beta:+.3f}) × "
                f"{day['aligned_hours']}/{day['wind_hours']}) = {adjusted:.2f} µg/m³", language=None)
    else:
        st.caption('비교 지역 관측 또는 풍향 입력이 부족해 이 날짜의 풍향 보정값이 없습니다.')
    rows_at_date = [row for row in paired if row['date'] == selected]
    if rows_at_date:
        labels = {'isd': 'NOAA 실측', 'era5': 'ERA5 재분석'}
        st.dataframe([{'풍향': labels[row['wind_source']],
                       '통영 위치': '하풍' if row['exposure'] == 'target_downwind' else '상풍',
                       '동시 시각 수': int(row['slots']), '통영 (µg/m³)': round(float(row['observed']), 2),
                       '하동 (µg/m³)': round(float(row['upstream_or_reverse_site']), 2)} for row in rows_at_date],
                     hide_index=True, width='stretch', key='cw_shutdown_day_pairs')
    else:
        st.caption('선택한 날은 두 측정소의 상풍·하풍 동시 관측 기준을 충족하지 못했습니다.')
    winds = {'NOAA 통영 실측': 'isd', 'ERA5 지상풍 재분석': 'era5'}
    wind = st.segmented_control('동시 관측을 분류한 바람', list(winds), default=next(iter(winds)),
                                required=True, key='cw_shutdown_day_wind')
    _draw(_paired_figure(paired, dates, winds[wind], selected), 'cw_shutdown_day_pairs_chart', height=196)
    st.caption('점은 같은 시각에 관측한 PM₂.₅ 차이입니다. 세로 점선은 선택일이며, 점이 없는 날은 '
               '동시 관측 기준을 충족하지 못했습니다. 농도차에는 두 지점의 지역 배경과 다른 배출원이 함께 반영됩니다.')


def _chronology_detail(report):
    st.markdown('### 시행 전 자료만 쓴 재검증')
    st.caption('1–2월 관측으로 기준식 적합 · 3–4월 오차로 보정 · 5–6월 평가. '
               '두 지점 모두 평가일마다 기준식 입력 중 하나 이상이 1–2월 범위를 벗어났습니다.')
    values = []
    paired = []
    for key, label in (('boryeong', '보령'), ('samcheonpo', '삼천포')):
        row = report['cases'][key]
        holdout = row['holdout']
        mae = holdout['mae']
        values.append({'발전소': label, '기준 적합일': row['baseline_observation_days'], '평가일': holdout['days'],
                       '보정 전': mae['without'], '고정 보정': mae['fixed'], '풍향 보정': mae['wind_adjusted']})
        for source, weather in (('isd', 'NOAA 실측'), ('era5', 'ERA5 재분석')):
            item = row['downwind'][source]
            paired.append({'발전소': label, '자료': weather, '기준일': item['baseline_days'],
                           '보정일': item['calibration_days'], '평가일': item['holdout_days'],
                           '보정 전': item['mae']['without'], '풍향 보정': item['mae']['adjusted']})
    formats = {key: st.column_config.NumberColumn(format='%.2f') for key in ('보정 전', '고정 보정', '풍향 보정')}
    st.dataframe(values, hide_index=True, width='stretch', height=107, column_config=formats, key='cw_shutdown_chronology')
    st.markdown('**하풍 동시 관측일 오차**')
    st.dataframe(paired, hide_index=True, width='stretch', height=177,
                 column_config={key: formats[key] for key in ('보정 전', '풍향 보정')}, key='cw_shutdown_chronology_pairs')
    st.caption('오차 단위는 µg/m³입니다. 하풍 기준일 또는 보정일이 7일 미만이면 비교 오차를 비워 둡니다. '
               '기준 기간에 따라 오차 개선 방향이 달라져 가동중단의 순효과 판단을 보류했습니다.')


def _detail(cases, spec, fact, report, daily, pairs, dispatch, chronology, stack, replay):
    _wind_table(cases)
    _samcheonpo_day(spec, report, daily, pairs, dispatch, stack, replay)
    if chronology:
        _chronology_detail(chronology)
    st.markdown('### 보정식의 자료와 확인 범위')
    st.caption('두 발전소 모두 1–2월과 7–9월의 비교 지역 농도와 기상으로 기준을 적합했습니다. '
               '3–4월의 오차로 보정값을 정하고 5–6월에 검증했습니다. 이 비교는 과거 시점을 재구성한 결과입니다.')
    evidence = fact['government_maximum_impact_grid']
    st.caption(f"정부 모의에서는 {evidence['label']}에서 평균 {evidence['mean_reduction']:.1f} µg/m³ 감소를 추정했습니다. "
               '정부 모의와 통영 관측의 위치가 다릅니다. 배출 감축 집계는 두 호기의 4개월 합계입니다.')
    st.caption('남동발전의 일별 발전·굴뚝 조회에서 3–6월 자료행을 확인하지 못했습니다. '
               '여러 굴뚝의 배출과 해안 수송을 분리하려면 호기별 굴뚝 농도·유량 기록이 필요합니다.')
    st.caption('환경부의 2018년 공개 배출통계는 연간 집계입니다.')
    st.markdown('[환경부 2018년 굴뚝 연간 배출 집계](https://mcee.go.kr/home/web/board/read.do?boardId=966675&boardMasterId=939)')
    st.caption('남동발전의 주변 농도·현장 기상 일별 원장도 2018년 3–6월 조회에서는 비어 있었습니다. '
               '같은 방식으로 조회한 2021년 4월에는 세 원장 모두 자료가 있습니다.')
    st.markdown('[발전소 주변 농도 원장](https://www.koenergy.kr/kosep/gv/nf/dt/nfdt17/main.do?menuCd=FN0912020202) · '
                '[발전소 기상 원장](https://www.koenergy.kr/kosep/gv/nf/dt/nfdt18/main.do?menuCd=FN0912020203)')
    st.caption('기상청 삼천포 AWS 907의 공개 미리보기에서도 2018년 3–6월 풍향·풍속을 확인했습니다. '
               '월별 조회의 첫 10개 시각만 확인했으며, 상풍·하풍 검증은 NOAA 실측과 ERA5를 사용했습니다.')
    st.markdown('[기상청 삼천포 AWS 시간 자료 조회](https://data.kma.go.kr/data/grnd/selectAwsRltmList.do?pgmNo=56)')
    if dispatch:
        audit, _ = dispatch
        proxy = audit['holdout']
        mae, downwind = proxy['daily_mae'], proxy['era5_downwind_mae']
        st.markdown('### 전력 출력으로 검증일 다시 확인')
        st.caption(f"2–4월 월 발전량과 대조해 5분 원장의 두 익명 코드를 연결하고 5–7월 패턴을 확인했습니다. "
                   f"3–6월 {audit['policy_days']}일의 모든 제공 시각에서 두 코드의 출력이 0 MW였고, "
                   f"그중 {audit['complete_policy_days']}일은 두 코드 모두 하루 {audit['slots_per_day']}개 시각이 있습니다. "
                   "호기 연결은 월별 패턴을 사용한 추정입니다.")
        st.caption(f"5분 출력이 모두 있는 날만 남겨도 5–6월 농도 검증 {proxy['daily_days']}일의 "
                   f"MAE는 {mae['without']:.2f} → {mae['wind_adjusted']:.2f} µg/m³였습니다. "
                   f"ERA5로 분류한 하풍 동시 관측 {proxy['era5_downwind_days']}일도 "
                   f"{downwind['without']:.2f} → {downwind['adjusted']:.2f} µg/m³였습니다. "
                   "기존 보정식을 고정한 채 검증 날짜만 다시 골랐습니다.")
        st.markdown(f"[전력거래소 5분 상태추정 원장]({audit['sources']['archive']}) · "
                    f"[전력거래소 4자리 호기 코드표]({audit['sources']['numeric_codes']})")
    for reference in fact['source_notices']:
        st.markdown(f"[{reference['title']}]({reference['url']})")
    st.markdown(f"[에어코리아 확정자료]({spec['sources']['air']}) · [NOAA 통영 바람]({spec['sources']['isd']}) · "
                f"[삼천포 인근 ERA5 바람]({spec['sources']['era5']})")


def render(result, *, from_boryeong=False):
    try:
        _, boryeong_fact, _ = boryeong_shutdown.load()
        _, boryeong, bdaily, _ = boryeong_shutdown.load_wind()
        spec, fact, samcheonpo, daily, pairs = samcheonpo_shutdown.load()
    except (OSError, ValueError, KeyError):
        st.warning('보령·삼천포의 공개 검증 원장을 확인할 수 없습니다.')
        if from_boryeong:
            st.button('보령 결과로 돌아가기', key='cw_shutdown_back_unavailable', on_click=select, args=(COMPARE_VIEW,))
        return
    try:
        dispatch = samcheonpo_shutdown.load_dispatch_audit()
    except (OSError, ValueError, KeyError):
        dispatch = None
    chronology = None
    try:
        chronology = samcheonpo_shutdown.load_chronology(samcheonpo, boryeong, spec)
        replay_series = samcheonpo_shutdown.load_chronology_daily(chronology, spec, boryeong=bdaily, samcheonpo=daily)
    except (OSError, ValueError, KeyError):
        replay_series = None
    try:
        stack = samcheonpo_shutdown.load_monthly_stack()
    except (OSError, ValueError, KeyError):
        stack = None
    span = spec['applied_holdout']
    sam_daily = _holdout(daily, span)
    cases = [('보령', '보령 대천2동', boryeong, _holdout(bdaily, span)),
             ('삼천포', '통영 무전동', samcheonpo, sam_daily)]
    panel_key = (result['seal'], 'comparison')
    chronology_available = replay_series is not None

    def actions():
        if from_boryeong:
            st.button('보령 결과', key='cw_shutdown_back', on_click=select, args=(COMPARE_VIEW,))
        st.button('풍향·근거 상세', key='cw_shutdown_compare_open', on_click=select, args=(DETAIL, panel_key))

    result_header('보령·삼천포화력 가동중단 비교', actions, subtitle='2018년 · 3–4월 보정 · 5–6월 별도 검증')
    replay = None
    with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
        st.markdown('**5–6월 평균 절대오차 (µg/m³)**', width='content')
        baseline = st.segmented_control('미시행 기준식 학습 구간', [HISTORICAL, PRE_POLICY] if chronology_available else [HISTORICAL],
                                       default=HISTORICAL, required=True, label_visibility='collapsed',
                                       key='cw_shutdown_baseline')
    if baseline == PRE_POLICY:
        cases = [(name, receptor, report, _holdout(replay_series[key], span))
                 for (name, receptor, report, _), key in zip(cases, ('boryeong', 'samcheonpo'), strict=True)]
        replay = ({row['date']: row for row in replay_series['samcheonpo']},
                  chronology['cases']['samcheonpo']['wind_full_exposure_shift'])
    samples = _evaluation_dates(cases, dispatch)
    if not samples:
        st.warning('5–6월 두 지점의 오차를 비교할 수 있는 관측과 추정이 부족합니다.')
        return
    mode = st.segmented_control('5–6월 검증 표본', list(samples), default=next(iter(samples)),
                                required=True, label_visibility='collapsed', key='cw_shutdown_date_sample')
    dates = samples[mode]
    _mae_table(cases, dates)
    if replay:
        st.caption('**시행 전 기준으로 재검증** · 5–6월의 모든 평가일에 1–2월 학습 범위를 벗어난 기상·농도 입력이 있었습니다. '
                   '삼천포의 하풍 동시 관측에서는 오차가 그대로였습니다. 가동중단의 순효과는 판단을 보류합니다.')
    else:
        st.caption('**과거 재구성** · 7–9월의 사후 자료를 포함했습니다. 삼천포의 풍향 보정선과 미시행 추정선은 겹칩니다. '
                   '삼천포의 하풍 동시 관측에서는 오차가 그대로였습니다.')
    _draw(_figure(cases, dates), 'cw_shutdown_comparison_chart', height=232)
    be, se = (source['period_emission_reduction_tonnes'] for source in (boryeong_fact, fact))
    st.caption(f"**정부 4개월 배출 감축 산정** · 보령 NOₓ {be['nox']:,} t / SOₓ {be['sox']:,} t · "
               f"삼천포 NOₓ {se['nox']:,} t / SOₓ {se['sox']:,} t")
    operations = '삼천포는 3–6월 1·2호기 월 발전량 0 MWh를 확인했습니다. 두 사례의 호기별 일일 계량과 굴뚝 질량은 미확보입니다.'
    if dispatch and not replay:
        subset = dispatch[0]['holdout']
        operations += (f" 5–6월 중 삼천포 5분 출력 대조가 완전한 {subset['daily_days']}일에서도 "
                       f"풍향 보정 MAE는 {subset['daily_mae']['wind_adjusted']:.2f} µg/m³로 같았습니다.")
    st.caption(operations)
    if stack:
        st.caption('삼천포 굴뚝 월평균 농도는 1–4호기·5–6호기 묶음별로 확인했습니다. 날짜별 상세에서 비교할 수 있습니다.')
    if st.session_state.get(DETAIL) == panel_key:
        with docked('풍향·가동·배출 근거', DETAIL), st.container(key='cw_result_detail_content'):
            _detail(cases, spec, fact, samcheonpo, daily, pairs, dispatch, chronology, stack, replay)
