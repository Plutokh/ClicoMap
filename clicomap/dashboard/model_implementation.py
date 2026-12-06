"""Trace the active policy calculation or inspect the deployed model pipeline."""

import json
from html import escape
from math import isclose, isfinite

import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.reporting.calculation_record import build as calculation_record
from clicomap.reporting.model_implementation import (
    FORMULA_READINGS, METHODS, forecast_observation_features, forecast_review_pairs, method_for, result_functions, source_excerpt,
    voc_intermediate,
)
from clicomap.reporting.worked_model import EquationValue, substitutions
from clicomap.reporting.concentration_comparison import SOURCE_URL, published_pair
from clicomap.reporting.portfolio_selection import explain as explain_selection
from clicomap.reporting.pathway_selection import explain_pathway
from clicomap.reporting.pathway_audit import comparable_budget
from . import model_implementation_charts as charts
from . import model_daily_comparison as daily_pm25


_STAGES = ('1 · 입력 변환', '2 · 함수와 모델 통합', '3 · 출력과 검증')
_FORECAST_UNIT_BY_FIELD = {
    'wind_speed_mean_ms_lag_1': 'm/s', 'u10_ms_lag_1': 'm/s', 'v10_ms_lag_1': 'm/s',
    'pblh_m_lag_1': 'm', 'precipitation_mm_lag_1': 'mm',
    'temperature_2m_c_lag_1': '°C', 'dewpoint_temperature_2m_c_lag_1': '°C',
}


@st.cache_data(ttl=900, show_spinner=False)
def _outlook(paths):
    from clicomap.data_access.pm_outlook import load_outlook

    return load_outlook(paths)


@st.cache_data(ttl=900, show_spinner=False)
def _point_traces(parent_digest):
    from .adopted_high_events_view import load_evidence

    try:
        _, traces = load_evidence(parent_digest)
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return traces


@st.cache_resource(ttl=900, show_spinner=False)
def _forecast_traces(paths, source_files, selection_digest):
    from clicomap.data_access.forecast_implementation import load_traces

    try:
        return load_traces(paths, source_files, selection_digest)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _forecast_case(result, regions, controls):
    """Use the verified forecast ledger for intermediate quantiles and demo inputs."""
    from clicomap.data_access.forecast_implementation import trace_for
    from clicomap.reporting.forecast_outlook import from_tables

    paths = DataPaths.from_environment()
    tables = _outlook(paths)
    frame, _, evaluation = tables
    traces = _point_traces(evaluation['files']['forecast_days.parquet'])
    source = _forecast_traces(paths, evaluation['files'], evaluation.get('inputs', {}).get('selection_sha256'))
    if result is None:
        names = {r['code']: r['name'] for r in regions}
        codes = sorted(frame.region.unique())
        if not codes:
            raise ValueError('보관 전망 원장에 지역이 없습니다.')
        region_ui, day_ui = controls
        example = next((code for _, code in traces if code in codes), codes[0])
        region = region_ui.selectbox('지역', codes, index=codes.index(example),
                                     format_func=lambda code: names.get(code, code), key='cw_model_forecast_region')
        dates = sorted(frame.loc[frame.region.eq(region), 'date'].dt.strftime('%Y-%m-%d').unique())
        verified_end = evaluation['protocol']['evaluation_end']
        example_day = next((day for day in dates if (day, region) in traces), verified_end if verified_end in dates else dates[-1])
        day = day_ui.selectbox('보관 전망 대상일', dates, index=dates.index(example_day),
                               key='cw_model_forecast_day_'+region)
        result = from_tables(*tables, region, names.get(region, region), day, '보관 전망 원장의 계산 과정 검토')
    else:
        doc = result['document']
        replay = from_tables(*tables, doc['region'], doc['region_name'], doc['target_date'],
                             result['adapter_request']['question'])
        if replay != result:
            raise ValueError('계산 기록과 보관 전망 원장이 일치하지 않습니다.')
    doc = result['document']
    record = frame.loc[frame.region.eq(doc['region']) & frame.date.eq(doc['target_date'])].iloc[0]
    reconstructed = (max(0., record.center + record.q05 - record.q50), record.center + record.q95 - record.q50)
    if not all(isclose(value, doc['forecast'][key], rel_tol=1e-9, abs_tol=1e-9)
               for key, value in zip(('lower', 'upper'), reconstructed)):
        raise ValueError('보관한 분위수에서 재조립한 범위와 출력이 일치하지 않습니다.')
    trace = None
    if source is not None:
        try:
            trace = trace_for(source, doc['region'], doc['target_date'], center=record.center, upper=record.hybrid_upper)
        except (ValueError, TypeError, KeyError):
            pass
    if trace is None:
        trace = traces.get((doc['target_date'], doc['region']))
    if trace and not isclose(trace['center'], doc['forecast']['center'], rel_tol=1e-9, abs_tol=1e-9):
        trace = None
    return result, record, evaluation, trace


def _table(rows):
    if rows:
        st.dataframe(rows, hide_index=True, width='stretch', row_height=27)


def _pairs(values):
    _table([{'변수': key, '값': value} for key, value in values.items()])


def _fields(values):
    return [{'변수': key, '값': json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)}
            for key, value in values.items()]


def _inputs(result, forecast_record, forecast_trace):
    adapter = result['adapter_request']
    if result['inputs']:
        _table([{'입력': row['label'], '값': '미확보' if row.get('value') is None else str(row['value']),
                 '단위': row.get('unit', ''), '근거': row.get('basis', ''), '출처': row.get('source', '')}
                for row in result['inputs']])
    if forecast_record is not None:
        if forecast_trace and forecast_trace['features']:
            with st.expander('실제 특성 입력 · 결측 채움 전후'):
                _table([{'변수': name, '단위': 'µg/m³' if name.startswith('pm_') else _FORECAST_UNIT_BY_FIELD.get(name, '무차원'),
                         '변환 직후': value, '결측 채움 후': forecast_trace['filled_features'].get(name, value)}
                        for name, value in forecast_trace['features'].items()])
        else:
            st.markdown('**보관 관측으로 확인 가능한 입력**')
            _table(forecast_observation_features(result['document']))
            st.caption('이 날짜·지역의 전체 특성 및 결측 처리 원장을 불러오지 못했습니다.')
    with st.expander('질문 원문 · 어댑터 입력 · 계산 요청'):
        if adapter.get('question'):
            st.text(adapter['question'])
        _table(_fields(adapter.get('fields', {})))
        request = result['document'].get('request')
        if request:
            st.caption('모델 함수에 전달한 정규화 요청')
            st.json(request, expanded=1)


def _regional_rows(document):
    selected = document['context'].get('selected_region')
    assessment = document.get('assessment')
    if not assessment:
        return []
    request = assessment['request']
    return [{'권역': row['region'], '인구 (명)': row['population'], '비교 기저 사망 (명/년)': row['reference_expected_deaths'],
             '위험비 (10 µg/m³당)': request['risk']['central'], '정책−기준 농도 (µg/m³)': row['delta_pm25_ug_m3'],
             '조건부 회피 사망 (명/년)': row['avoided_deaths']['central']}
            for row in assessment['rows'] if selected == 'ALL' or row['region'] == selected]


def _concentration_review(scope, chooser_key, *, document=None, planning=False):
    from clicomap.data_access.regional_iam import load_regional_iam

    if planning:
        st.markdown('**현재 실행안 · 배출량에서 농도로**')
        st.caption('계산 경로의 배출 감축량(kg)을 정책 적용·미적용 농도(µg/m³)로 비교하려면 '
                   '같은 지역·기간·물질에서 배출과 기상 조건을 맞춘 두 대기모의가 필요합니다. '
                   '아래는 두 조건을 갖춘 별도의 공개 사례입니다.')
    try:
        evidence = document['evidence'] if document else load_regional_iam()[0]
        published_pair(evidence, 'ALL')
    except (OSError, ValueError, KeyError, TypeError):
        st.info('이 환경에서는 공개 대기모의 자료를 확인할 수 없습니다.')
        return

    with st.container(key='cw_model_concentration_'+scope):
        st.markdown('#### 정책 적용·미적용 PM₂.₅ 농도')
        st.caption('공개 CAMx 비교 · 같은 2022년 기상 · 2019 기준 배출과 2022 저감 반영 배출의 연평균 모의')
        plot, interpretation = st.columns([1.35, 1], gap='medium')
        region_labels = {'ALL': '전국', **{row['id']: row['name'] for row in evidence['regions']}}
        initial = document['context'].get('selected_region') if document else None
        region = interpretation.selectbox('농도를 볼 권역', tuple(region_labels), format_func=region_labels.__getitem__,
                                          index=tuple(region_labels).index(initial or 'ALL'), key='cw_pair_region_'+scope)
        weighting = interpretation.radio('농도 집계', ('면적 가중', '인구 가중'), horizontal=True, key='cw_pair_weights_'+scope)
        name, baseline, policy, delta, absolute = published_pair(evidence, region, population_weighted=weighting == '인구 가중')
        with plot:
            charts.concentration_pair(baseline, policy, absolute=absolute, key='cw_pair_plot_'+scope)
        with interpretation:
            st.markdown(f'**{name} · 적용 시 {abs(delta):.1f} µg/m³ {"감소" if delta <= 0 else "증가"}**')
            st.latex(r'\Delta C = C_{\mathrm{POLICY}} - C_{\mathrm{BASE}}')
            if absolute:
                st.caption(f'기준 {baseline:.1f} · 적용 약 {policy:.1f} µg/m³. 적용값은 논문 §3.2에 보고된 기준 농도와 변화량으로 계산했습니다.')
            else:
                st.caption('공개된 변화량을 기준점 0과 함께 표시했습니다. 0은 기준과의 차이이며, 절대 농도는 이 자료에 없습니다.')
        st.caption(f'[논문 §2.2·§3.2 및 그림 3·6]({SOURCE_URL}) · 국내 여러 배출원이 함께 변한 사례')
        yearly, daily, _ = st.columns([1, 1, 2], gap='small')
        yearly.button('충남 산업 감축률 바꿔 보기', on_click=st.session_state.__setitem__,
                      args=(chooser_key, METHODS['response_curve'].title), key='cw_pair_open_curve_'+scope)
        daily.button('실제 정책의 농도 비교 보기', on_click=st.session_state.__setitem__,
                     args=(chooser_key, daily_pm25.DAILY_POLICY_TITLE), key='cw_pair_open_daily_'+scope)


def _ridge_substitution(trace, key):
    features = trace.get('standardization')
    if not features:
        return
    with st.expander('실제 입력 하나를 식에 대입'):
        feature = st.selectbox('Ridge 특성', tuple(features), key='cw_model_ridge_feature_'+key)
        row = features[feature]
        raw = trace['features'][feature]
        st.caption(f"결측에 학습 중앙값 {row['used']:.6g} 적용" if raw is None else f'변환 후 입력 {raw:.6g}')
        st.latex(rf"\begin{{aligned}}z&=\frac{{{row['used']:.6g}-({row['mean']:.6g})}}{{{row['scale']:.6g}}}"
                 rf"\\&\approx{row['z']:.6g}"
                 rf"\\[3pt]\beta z&={row['coefficient']:.6g}\cdot({row['z']:.6g})"
                 rf"\\&\approx{trace['contributions'][feature]:.6g}\;\mu\mathrm{{g}}/\mathrm{{m}}^3\end{{aligned}}")
        st.caption(f"Ridge 벌점 α = {trace['alpha']:g}. 위의 βz가 이 특성이 중심값에 더하는 농도입니다.")


def _calendar_rows(rows):
    return [{'월': f"{row['year']}-{row['month']:02d}", '달력 일수': row['calendar_days'], '가동 일수': row['active_days'],
             '전국 월별 비중 적용 (m³/대)': row['seasonal_reference_gas_m3'],
             '일별 균등 (m³/대)': row['uniform_reference_gas_m3'], '주행거리 (km/대)': row['reference_vkt_km']}
            for row in rows]


def _replay_case(result, control):
    from clicomap.reporting.forecast_comparison_record import default_scenario_index, scenario, scenario_label

    replay = result['document']['policy_replay']
    scenarios = replay['scenarios']

    def label(index):
        return scenario_label(scenarios[index])

    initial = default_scenario_index(result['document'])
    index = control.selectbox('대응 시나리오', range(len(scenarios)), index=initial, format_func=label, key='cw_model_replay_'+result['seal'][:12])
    return scenario(result['document'], index)


def _scenario_controls(doc, run, identity, region_control, date_control):
    from .forecast_record_selection import from_widget, prepare
    from clicomap.reporting.forecast_comparison_record import select

    controls = run['scenario_controls']
    if not controls:
        return run
    selected = dict(run['scenario_selection'])
    main = next((field for field in ('case', 'edge_side', 'method', 'group', 'point', 'action', 'horizon') if field in controls), 'model')
    stage = next((field for field in controls if field.startswith('cash_stage_') or field == 'sample'
                  or field in ('action', 'point') and main != field), None)
    stage_control = None
    if stage:
        region_control, stage_control = region_control.columns([1, 1])
    model_control = None
    if 'model' in controls and main != 'model':
        model_control = date_control
    names = {'case': '계산 기록의 공지일 후보', 'edge_side': '계산 기록의 경계 예산',
             'method': '계산 기록의 비교 방식', 'model': '계산 기록의 예보',
             'group': '계산 기록의 시행 조건', 'action': '계산 기록의 조치'}
    names.update(run.get('scenario_labels', {}))
    for field, column in ((main, region_control), ('model', model_control), (stage, stage_control)):
        if column is None:
            continue
        labels = controls[field]
        values = list(labels)
        key = f'cw_model_scenario_{identity}_{field}'
        prepare(identity, field, key, values)
        selected[field] = column.selectbox(names[field], values, index=values.index(selected[field]),
            format_func=labels.__getitem__, label_visibility='collapsed', key=key,
            on_change=from_widget, args=(identity, field, key))
    if selected != run['scenario_selection']:
        run = select(doc, run, **selected)
    return run


def _intermediates(result, forecast_record, forecast_trace, replay_rows):
    doc, kind = result['document'], result['kind']
    if forecast_record is not None:
        if forecast_trace:
            _ridge_substitution(forecast_trace, result['seal'][:12])
        st.markdown('##### 보관 원장의 실제 중간값 · µg/m³')
        _pairs({'중심 예측': float(forecast_record.center), 'Timestral q05': float(forecast_record.q05),
                'Timestral q50': float(forecast_record.q50), 'Timestral q95': float(forecast_record.q95),
                'q05−q50': float(forecast_record.q05-forecast_record.q50),
                'q95−q50': float(forecast_record.q95-forecast_record.q50)})
        if forecast_trace:
            from .adopted_high_events_view import render_trace

            with st.expander('특성별 중심 예측 기여 · '+forecast_trace['method']):
                render_trace(forecast_trace)
        return
    if kind == 'voc' and doc['request']['mode'] == 'material_scenario':
        _table(voc_intermediate(doc))
        return
    if kind == 'regional_iam':
        rows = _regional_rows(doc)
        if rows:
            _table(rows)
            with st.expander('공개 화학모형의 공동 감축 입력 · t'):
                _pairs(doc['evidence']['chemistry']['emission_reduction_tonnes'])
        else:
            st.info('이 정책에 대응하는 대기모형 응답을 확보하면 농도·노출·건강 단계로 이어집니다.')
        return
    units = doc.get('unit_response', {})
    records = {
        '날짜별 조치·집행 원장': replay_rows,
        '질문 조건에서 채점한 예측·관측 쌍': forecast_review_pairs(doc) if kind == 'forecast_review' else None,
        '자료 시점별 점수': doc.get('clock_scores') if kind == 'forecast_review' else None,
        '월별 가동일·대당 활동량': _calendar_rows(units.get('monthly_unit_activity', ())),
        '물질별 배출 원장': doc.get('species_ledger'),
        '단위별 가동·주행량': units.get('yearly_unit_activity'),
        '차량 계수 적용 결과': units.get('bus_detail'),
        '보일러 계수 적용 결과': units.get('boiler_detail'),
        '월별 원장': doc.get('monthly'),
        '재원별 원장': doc.get('fund_ledger'),
        '부하 구간별 공급·연료': doc.get('segments') if kind == 'shore' else None,
        '구간별 농도·적분': doc.get('rows') if kind == 'indoor' else None,
    }
    if kind == 'forecast_review' and not records['질문 조건에서 채점한 예측·관측 쌍']:
        st.caption('선택한 자료 시점·모형·관측 조건에 맞는 채점 대상일이 없습니다.')
    records = {name: rows for name, rows in records.items() if isinstance(rows, list) and rows}
    if not records:
        records = {name: rows for name, rows in result.get('tables', {}).items() if isinstance(rows, list) and rows}
    if records:
        name = st.selectbox('중간 원장', tuple(records), key='cw_model_intermediate_'+result['seal'][:12])
        rows = records[name]
        if len(rows) > 50:
            page = st.number_input('페이지 · 50행씩', 1, (len(rows)+49)//50,
                                   key=f"cw_model_intermediate_page_{result['seal'][:12]}_{tuple(records).index(name)}")
            rows = rows[(page-1)*50:page*50]
        _table(rows)
    else:
        st.caption('이 기록에 저장된 입력과 최종 결과를 확인할 수 있습니다. 구간별 중간 원장은 이 계산에 포함되지 않았습니다.')


def _outputs(result, evaluation):
    if result['metrics']:
        _table([{'출력': row['label'], '값': row['value'], '단위': row['unit'], '근거': row['basis']}
                for row in result['metrics']])
    if result.get('stages'):
        _table(result['stages'])
    if evaluation is not None:
        start = evaluation['protocol']['evaluation_start']
        end = evaluation['protocol']['evaluation_end']
        with st.expander(f'검증 구간 성능 · {start} ~ {end}'):
            score = evaluation['by_period']['all']['hybrid']
            _pairs({'고농도 관측 포함률': score['high_coverage'], '전체 관측 포함률': score['coverage'],
                    '평균 구간 점수': score['interval_score']})
    with st.expander('적용 범위와 기록 식별값'):
        for limit in result['limitations']:
            st.write(limit)
        st.code(result['seal'], language=None)


def _source(functions, stage_index, scope_key):
    if not functions:
        return
    refs = tuple(dict.fromkeys(functions))
    ref = st.selectbox('Python 함수 또는 클래스', refs, format_func=lambda ref: ref[1],
                       key=f'cw_model_source_{scope_key}_{stage_index}') if len(refs) > 1 else refs[0]
    try:
        start, code = source_excerpt(*ref)
    except (OSError, StopIteration, SyntaxError, ValueError):
        st.info('이 실행 환경에서 해당 소스 파일을 읽을 수 없습니다.')
        return
    st.caption(f'{ref[0]}:{start} · {ref[1]}')
    st.code(code, language='python', line_numbers=True, height=210)


def _research_curve():
    from .planning_data import load_curve

    try:
        curve = load_curve()
    except (OSError, ValueError, KeyError, TypeError):
        curve = None
    if curve is None:
        st.info('이 실행 환경에 응답곡선 자료가 없습니다. 식과 구현 코드는 열 수 있습니다.')
        return None
    bundle = curve.bundle
    knots = [100*value for value in bundle['construction_reductions']]
    a, b, c = st.columns(3, gap='small')
    reference = a.number_input('기준 감축률 (%)', min_value=0., max_value=knots[-1], value=0., step=1.)
    alternative = b.number_input('대안 감축률 (%)', min_value=0., max_value=knots[-1], value=min(15., knots[-1]), step=1.)
    receptor = c.selectbox('수용 권역', range(len(bundle['receptor_names'])),
                            index=bundle['receptor_ids'].index(bundle['source_region_id']),
                            format_func=lambda i: bundle['receptor_names'][i])
    row = curve.compare(reference/100, alternative/100)['results'][receptor]
    levels = bundle.get('baseline_concentrations_ug_m3', [])
    if len(levels) == len(bundle['receptor_ids']) and isfinite(levels[receptor]) and levels[receptor] >= 0:
        plot, interpretation = st.columns([1.35, 1], gap='medium')
        base = levels[receptor]
        first = base + row['reference_delta_from_inventory_ug_m3']
        second = base + row['alternative_delta_from_inventory_ug_m3']
        labels = ('미적용 · 감축 0%' if reference == 0 else f'기준안 · 감축 {reference:g}%', f'대안 · 감축 {alternative:g}%')
        with plot:
            charts.concentration_pair(first, second, absolute=True, labels=labels, decimals=3, key='cw_model_industrial_pair')
        with interpretation:
            st.markdown(f'**{row["receptor_name"]} · {first:.3f} → {second:.3f} µg/m³**')
            st.latex(r'C(r)=C(0)+G(r)\qquad \Delta C=C(r_1)-C(r_0)')
            st.caption(f'대안−기준 {row["delta_ug_m3"]:+.3f} µg/m³ (반올림 전 값 사용). '
                       f'보류 감축률의 최대 보간 오차 {row["max_heldout_interpolation_error_ug_m3"]:.3f} µg/m³ (같은 축약모형 기준).')
            charts.research_curve(knots, bundle['delta_ug_m3'][receptor], reference, alternative, row,
                                  key='cw_model_industrial_response')
    st.caption('충남 산업부문의 여러 물질을 함께 조정한 대표 4개월 평균입니다. '
               '2015년 배출목록·2017년 기상. [LassoCMAQ 원 연구](https://doi.org/10.1371/journal.pone.0347073)')
    return knots, bundle['delta_ug_m3'][receptor], reference, alternative, row


def _curve_values(case, index):
    knots, responses, reference, alternative, row = case
    if index == 0:
        _pairs({'기준 분율': reference/100, '대안 분율': alternative/100})
    elif index == 1:
        slopes = [None, *((y1-y0)/(x1-x0) for x0, x1, y0, y1 in zip(knots, knots[1:], responses, responses[1:]))]
        _table([{'모사 감축률 (%)': x, '재고 대비 농도 차이 (µg/m³)': y, '직전 구간 기울기 (µg/m³/%p)': slope}
                for x, y, slope in zip(knots, responses, slopes)])
    else:
        _pairs({'기준안 농도 응답 (µg/m³)': row['reference_delta_from_inventory_ug_m3'],
                '대안 농도 응답 (µg/m³)': row['alternative_delta_from_inventory_ug_m3'],
                '대안−기준 농도 변화 (µg/m³)': row['delta_ug_m3'],
                '보류 모사 최대 보간 오차 (µg/m³)': row['max_heldout_interpolation_error_ug_m3']})


def _preview(result, forecast_trace, curve_case, index, replay_rows):
    if curve_case:
        knots, responses, reference, alternative, row = curve_case
        if index == 0:
            st.caption(f'기준 {reference:g}% → {reference/100:g} · 대안 {alternative:g}% → {alternative/100:g}')
        elif index == 1:
            charts.research_curve(knots, responses, reference, alternative, row)
        else:
            st.caption(f"대안−기준 {row['delta_ug_m3']:+.5f} µg/m³")
            st.caption(f"보류 모사 최대 보간 오차 {row['max_heldout_interpolation_error_ug_m3']:.5f} µg/m³")
    elif result:
        doc, kind = result['document'], result['kind']
        if kind == 'forecast':
            charts.forecast(result, forecast_trace, index)
        elif kind == 'voc' and doc['request']['mode'] == 'material_scenario':
            charts.voc(doc, index)
        elif kind == 'regional_iam' and doc.get('assessment'):
            charts.health(doc, _regional_rows(doc), index)
        elif kind == 'calendar' and index == 1 and doc['unit_response'].get('monthly_unit_activity'):
            charts.calendar_activity(doc)
        elif replay_rows and index == 1:
            charts.replay_budget(replay_rows)
        elif kind in ('road_hourly_case', 'road_cleaning_study') and index == 1:
            charts.road_comparison(result)
        elif kind == 'sasang_road_review' and index == 1 and len(doc['days']) > 1:
            from .sasang_road_result import plot

            plot(doc, 'sasang_road_model_plot')
        elif kind == 'jeju_dust_review' and index == 1 and len(doc['days']) > 1:
            from .jeju_dust_result import plot

            plot(doc, 'jeju_dust_model_plot')
        elif kind == 'gangneung_fire_review' and index == 1:
            from .gangneung_fire_result import plot

            plot(doc, 'gangneung_fire_model_plot')
        elif index == 0:
            for item in result['inputs'][:3]:
                if item['value'] is not None and not isinstance(item['value'], (dict, list)):
                    st.caption(f"{item['label']} · {item['value']} {item['unit']}".strip())
        elif index == 2:
            for item in result['metrics'][:3]:
                if item['value'] is not None:
                    value = item['value']
                    if type(value) is int:
                        rendered = f'{value:,}'
                    elif type(value) is float:
                        rendered = f'{value:,.0f}' if item['unit'] in ('원', '원/톤', '원/일', '원/곳') else f'{value:,.5g}'
                    else:
                        rendered = str(value)
                    st.caption(f"{item['label']} · {rendered} {item['unit']}".strip())


def _worked_values(rows, *, show_analysis=True):
    entries = []
    for row in rows:
        value = f'<small>분석 화면 · {escape(row.analysis_value)}</small>' if show_analysis and row.analysis_value else ''
        entries.append(f'<div><dt>{escape(row.label)}</dt><dd>{escape(row.expression)}</dd>{value}</div>')
    st.html('<dl class="cw-worked-values">' + ''.join(entries) + '</dl>')


def _record_summary(columns, headings=('실제 적용값', '숫자를 대입한 식', '분석 화면 결과'), *, compact=False):
    from clicomap.reporting.process_brief import proof_markup

    st.html(proof_markup(columns, headings, compact=compact))


def _relative_rows(edits, adapter):
    """Show input arithmetic only alongside the result that used it."""
    applied = adapter.get('fields', {})
    question = adapter.get('question', '')
    rows = []
    for edit in edits:
        unit = edit.get('unit')
        action = edit['operation']
        if not unit or action not in ('scale','offset','points','set'):
            continue
        if applied.get(edit['key'])!=edit['after'] or edit['quote'] not in question:
            continue
        after = f"{edit['after']:,.12g} {unit}"
        label = edit['label']+(' 입력' if action=='set' and edit.get('before') is None else ' 수정')
        if action=='set':
            if conversion:=edit.get('unit_conversion'):
                basis = conversion.get('basis_quote')
                amount,factor = float(conversion['input_value']),float(conversion['factor'])
                if (basis and basis not in question) or not isclose(amount*factor,edit['after'],rel_tol=1e-12):
                    continue
                original = f"{amount:,.12g} {conversion['input_unit']}"
                multiplier = f'{factor:,.12g}' + ('개월/년' if basis else '')
                source = f'사용자 입력 {original} · {edit["quote"]}'
                if basis:
                    source += f' · 적용 기간 “{basis}”'
                if 'basis_revision' in conversion:
                    if not conversion.get('reuse_quote') or conversion['reuse_quote'] not in question:
                        continue
                    source += f' · 계산 기록 #{conversion["basis_revision"]}의 적용 기간 유지'
                rows.append((EquationValue(label,source),EquationValue(label,f'{original} × {multiplier} = {after}'),
                             EquationValue(label,f'{after} · 계산에 적용')))
                continue
            carried = edit.get('amount_quote')
            if carried and carried not in question:
                continue
            source = '앞선 수치에 단위 정정' if carried else '사용자 입력'
            detail = '단위 정정' if carried else '입력값 대입'
            rows.append((EquationValue(label,f'{source} {after} · {edit["quote"]}'),
                         EquationValue(label,f'{after} · {detail}'),
                         EquationValue(label,f'{after} · 계산에 적용')))
            continue
        number = float(edit['operand'])
        before = f"{edit['before']:,.12g} {unit}"
        if action=='scale':
            operation = f'× {number:,.12g}'
        else:
            sign = '−' if number<0 else '+'
            operation = f"{sign} {abs(number):,.12g} {'%p' if action=='points' else unit}"
        origin = {'confirmed':'확정한 값','deferred':'보류한 값'}.get(edit.get('base_kind'),'기준')
        if edit.get('base_field'):
            origin += ' · '+edit['base_field']
        basis = f'{origin} {before}'
        if amount_quote := edit.get('base_amount_quote'):
            corrected_unit = edit.get('base_quote')
            if amount_quote not in question or not corrected_unit or corrected_unit not in question:
                continue
            basis += f' · 원래 입력 “{amount_quote}” · 단위 정정 “{corrected_unit}”'
        elif edit.get('base_kind')=='deferred' and (base_quote := edit.get('base_quote')):
            if base_quote not in question:
                continue
            basis += f' · 기준 원문 “{base_quote}”'
        quote = edit['quote']
        if action=='scale' and (first_request:=edit.get('amount_quote')):
            if first_request not in question:
                continue
            quote = f'배율 확인 “{quote}”'
        rows.append((EquationValue(label,f'{basis} · {quote}'),
                     EquationValue(label,f'{before} {operation} = {after}'),
                     EquationValue(label,f'{after} · 계산에 적용')))
    return rows


def _applied_input_rows(state, regions, adapter, extraction):
    if not (state and state.get('input_questions')):
        return []
    from clicomap.assistant.grounded_reply import extraction_question

    message = extraction_question(extraction)
    if not message or message not in adapter.get('question',''):
        return []
    from clicomap.assistant.structured_retry import checklist

    accepted = extraction.get('applied_fields', {})
    fields = adapter.get('fields', {})
    unbound = any(not issue['fields'] for issue in state['input_questions'])
    rows = []
    for spec,value,status in checklist(state,regions):
        if status=='재확인 필요' or type(value) not in (int,float):
            continue
        if spec.key not in accepted or value!=accepted[spec.key]:
            continue
        used = value==fields.get(spec.key)
        if not (used or unbound):
            continue
        shown = f'{value:,.12g}'
        rows.append((EquationValue(spec.label,f'{shown} · {status}'),
                     EquationValue(spec.label,f'{shown} · 입력값 사용' if used else '대입 보류'),
                     EquationValue(spec.label,'입력 확정' if used else '입력표 반영 · 계산 대기')))
    return rows


def _record_view_summary(result, columns):
    if result and result['kind']=='comparison':
        from clicomap.reporting.calculation_record import vehicle_calendar_summary

        return vehicle_calendar_summary(result,columns)
    if result and result['kind']=='traffic_compliance':
        from clicomap.reporting.traffic_compliance import summary_columns

        return summary_columns(result,columns)
    if result and result['kind']=='shore_load':
        reference = result['document'].get('ship_reference')
        if reference and (reference['sulfur_pct'] is not None or any(row['pollutant']=='VOC' for row in reference['rows'])):
            from clicomap.reporting.calculation_record import shore_vessel_summary

            return shore_vessel_summary(result, columns)
    return columns


def _current_record_view(result, columns, state=None, regions=()):
    """Return the first panel and its complete evidence using the same saved inputs."""
    from clicomap.assistant.dialogue_updates import RELATIVE_REPLAY_ROUTES, cost_period_edits
    from clicomap.assistant.grounded_reply import turn_extraction
    from clicomap.reporting.process_brief import compact_current_columns

    adapter = (result or {}).get('adapter_request') or {}
    extraction = turn_extraction(state) if state else {}
    edits = extraction.get('contextual_edits') or ([extraction['contextual_edit']] if extraction.get('contextual_edit') else [])
    first_view = _record_view_summary(result, columns)
    forecast_context = (state or {}).get('forecast_context') or {}
    if result and result['document'].get('policy_replay') and not (
            forecast_context.get('replay_choice') or forecast_context.get('replay_comparison') or forecast_context.get('replay_clock')):
        from clicomap.reporting.calculation_record import replay_calendar_summary

        first_view = replay_calendar_summary(result,columns)
    if result and result['kind']=='coal_emissions':
        from clicomap.reporting.coal_emissions import current_columns

        first_view = current_columns(result,columns)
    elif result and result['kind']=='backup_power':
        from clicomap.reporting.backup_power import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='coating_oxidizer':
        from clicomap.reporting.coating_oxidizer_record import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='solvent_balance':
        from clicomap.reporting.solvent_balance_record import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='cooking_program':
        from clicomap.reporting.cooking_program_record import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='market_electrification':
        from clicomap.reporting.market_electrification import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='laundry_voc':
        first_view = tuple(column[:4] for column in columns)
    elif result and result['kind'] in ('manure_storage','compost_control'):
        first_view = tuple(column[:4] for column in columns)
    elif result and result['kind']=='cooking_ventilation':
        from clicomap.reporting.cooking_ventilation import first_columns

        first_view = first_columns(result,columns)
    elif result and result['kind']=='alley_policy':
        from clicomap.reporting.alley_policy import first_columns

        first_view = first_columns(result,columns)
    elif result and result['kind']=='stockpile_control':
        from clicomap.reporting.stockpile_control import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='shipyard_dust':
        from clicomap.reporting.shipyard_dust import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='port_truck_queue':
        from clicomap.reporting.port_truck_queue import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='port_ice_load':
        from clicomap.reporting.port_ice_load import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='wheelwash':
        from clicomap.reporting.wheelwash import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='construction_dust':
        from clicomap.reporting.construction_dust import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='earthwork_support':
        from clicomap.reporting.earthwork_support import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='playground_exposure':
        from clicomap.reporting.playground_exposure import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='corridor_restriction':
        from clicomap.reporting.corridor_restriction import summary_columns
        first_view = summary_columns(result,columns)
    elif result and result['kind']=='carfree':
        from clicomap.reporting.carfree import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='school_idling':
        from clicomap.reporting.school_idling import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='flood_cleanup':
        from clicomap.reporting.flood_cleanup import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='road_link_review':
        from clicomap.reporting.road_link_review import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='sweeping_trial':
        from clicomap.reporting.sweeping_trial import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='sweeping_service':
        from clicomap.reporting.sweeping_service import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='boiler_rollout':
        from clicomap.reporting.boiler_rollout import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='burner_priority':
        from clicomap.reporting.burner_priority import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='vapor_recovery':
        from clicomap.reporting.vapor_recovery import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='industrial_capture':
        from clicomap.reporting.industrial_capture import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='furnace_trial':
        from clicomap.reporting.furnace_trial import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='industrial_waste_heat':
        from clicomap.reporting.industrial_waste_heat import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='waste_heat':
        from clicomap.reporting.waste_heat import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='waste_diversion':
        from clicomap.reporting.waste_diversion import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='maintenance_review':
        from clicomap.reporting.maintenance_review import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='recycled_aggregate':
        from clicomap.reporting.recycled_aggregate import summary_columns

        first_view = summary_columns(result,columns)
    elif result and result['kind']=='joint_targets':
        from clicomap.reporting.joint_targets_record import summary_columns

        current=(state or {}).get('result') or {}
        amendments=extraction.get('candidate_amendments',()) if current.get('seal')==result['seal'] else ()
        first_view = summary_columns(result,columns,amendments)
    references = [EquationValue(edit['label'], f"{edit['after']:,.12g} · 계산 기록 #{edit['source_revision']}에서 가져옴")
                  for edit in edits if 'source_revision' in edit]
    detail_title = '전체 계산 기록'
    if result and result['kind'] in (
            'coating_oxidizer','solvent_balance','cooking_program','market_electrification','laundry_voc',
            'cooking_ventilation','alley_policy','manure_storage','compost_control',*RELATIVE_REPLAY_ROUTES):
        shown = {edit['key'] for edit in edits}
        current = (state or {}).get('result') or {}
        saved_periods = [edit for edit in cost_period_edits(state) if edit['key'] not in shown] if (
            current.get('seal')==result['seal']) else []
        steps = _relative_rows([*edits,*saved_periods],adapter) + _applied_input_rows(state,regions,adapter,extraction)
        if steps:
            first_steps = steps[:4]
            max_results = max(2,5-len(first_steps))
            if result['kind']=='port_ice_load' and any(
                    edit['key'] in ('start','end','peak_energy','quiet_energy','ice_tonnes','ice_rate') for edit in edits):
                annual = '연간 공통 전력량'
                first_view = (first_view[0], *(
                    [item for item in whole if item.label==annual]
                    + [item for item in compact if item.label!=annual]
                    for whole,compact in zip(columns[1:],first_view[1:],strict=True)))
            if len(first_steps)>=2 and result['kind']=='compost_control' and adapter['fields'].get('mode')=='wastewater':
                if max_results==2:
                    first_view = tuple([row for row in column if row.label!='처리장 월 총비용']
                                       for column in first_view)
                first_view = tuple(column[-max_results:] for column in first_view)
            first_view = tuple([*rows,*column[:max_results]] for rows,column in
                               zip(zip(*first_steps,strict=True),first_view,strict=True))
            columns = tuple([*proof,*column] for proof,column in zip(zip(*steps,strict=True),columns,strict=True))
        detail_title = '전체 대안과 물질별 대입식' if result['kind']=='coating_oxidizer' else '전체 대안과 항목별 대입식'
    else:
        first_view = ([*first_view[0],*references],first_view[1],first_view[2])
        if result and result['kind']=='joint_targets':
            detail_title = '전체 대안과 항목별 대입식'
    if result:
        from clicomap.reporting.report_input_record import annotate, citations

        columns=(annotate(result,columns[0]),*columns[1:])
        first_view=(annotate(result,first_view[0]),*first_view[1:])
        references.extend(citations(result))
    return compact_current_columns(first_view), columns, references, detail_title


def _record_status(state, result, columns, wait_prompt):
    clarification = (state or {}).get('clarification') or (state or {}).get('pending_recheck') or {}
    prompt = wait_prompt or clarification.get('prompt')
    if state and not result and not prompt:
        prompt = ((state.get('scope_guidance') or {}).get('prompt') or
                  next((item['content'] for item in reversed(state.get('messages',())) if item['role']=='assistant'),None))
    if wait_prompt or (state and not result):
        status = '조건 확인 중' if prompt else '입력 검토 중'
    elif result or columns:
        required = prompt and (state or {}).get('purpose_kind')!='next'
        status = '일부 결과 저장 · 추가 조건 확인 중' if required else '계산 기록 확인 가능'
    else:
        status = '모형 안내'
    return status,prompt


def _calculation_overview(state, regions, result, columns, wait_prompt):
    status,prompt = _record_status(state,result,columns,wait_prompt)
    st.caption('진행 상태 · '+status)
    if columns and not wait_prompt:
        preview,_,_,_ = _current_record_view(result,columns,state,regions)
        _record_summary(preview,compact=True)
    elif columns and wait_prompt:
        _record_summary(columns)
    elif result and not wait_prompt:
        st.text(result['summary'])
    if prompt and (result or wait_prompt):
        st.caption(prompt)


def _show_confirmed_inputs(state, result):
    from clicomap.assistant.conversation_state import calculation_source
    from .answer_presentation import is_voc_material_result, voc_material_label

    source = calculation_source(state or {},result)
    if rows := (source or {}).get('confirmed_inputs'):
        values = []
        for row in rows:
            value = row['value']
            if type(value) in (int,float):
                shown = f'{value:,.12g}'
            elif isinstance(value,dict) and isinstance(value.get('name'),str):
                shown = value['name']
            elif type(value) is bool:
                shown = '적용' if value else '해제'
            else:
                shown = '미지정' if value is None else str(value)
            origin = row.get('source_revision')
            label = voc_material_label(row['label']) if is_voc_material_result(result) else row['label']
            values.append((label,shown,row['quote'],f'계산 기록 #{origin}' if origin is not None else '이 계산'))
        with st.expander('원문으로 확인한 적용 조건'):
            st.html(_selection_table(('계산 입력','적용값','사용자 원문','확인 기록'),values))


def _architecture(*, state=None, regions=(), result=None, columns=None, method=None, wait_prompt=None,
                  question=None, input_policy=None, walkthrough=None):
    from clicomap.assistant.grounded_reply import applied_ai_inputs, turn_extraction
    from .policy_workbench import context_facts

    adapter = (result or {}).get('adapter_request') or {}
    question = question or adapter.get('question')
    status,prompt = _record_status(state,result,columns,wait_prompt)
    summary = columns or ((), (), ())
    record_available = bool(columns and not wait_prompt)
    if record_available:
        summary = _record_view_summary(result, columns)
    facts = list(context_facts(state, regions)) if state else []
    extraction = turn_extraction(state) if state else {}
    edits = extraction.get('contextual_edits') or ([extraction['contextual_edit']] if extraction.get('contextual_edit') else [])
    check_rows = [(row['label'], str(row['value']), row.get('unit', '') or '',
                   row.get('basis', '') or '', row.get('source', '') or '')
                  for row in (result or {}).get('inputs', ()) if row.get('value') is not None]
    if question:
        question_note = question
    elif columns:
        question_note = '저장된 두 분석을 선택한 비교입니다.'
    else:
        question_note = '정책 질문에서 지역, 기간, 비교 기준을 확인합니다.'
    interpreter = extraction.get('interpreter')
    binding_draft = (state or {}).get('input_disambiguation') or {}
    if binding_draft.get('refinement')=='suggested_field':
        intake = '요청한 값을 보관했고, 적용할 입력 항목을 확인하고 있습니다.'
    elif interpreter == 'compatible_llm':
        found = applied_ai_inputs(state)
        intake = ('원문 대조를 통과한 AI 입력을 반영했습니다.' if found else
                  'AI 응답을 확인했고, 반영할 값은 원문에서 직접 확인했습니다.')
    elif interpreter in ('local_fallback', 'llm_rejected'):
        intake = '이번 입력의 AI 제안을 확정하지 못했습니다. 원문에서 확인한 값만 반영합니다.'
    else:
        intake = '질문에서 지역·기간·단위·비교 기준을 구조화합니다.' if not state else '문장에서 확인한 값을 정리했습니다.'

    with st.container(key='cw_model_walkthrough'):
        st.caption('진행 상태 · ' + status)
        with st.container(key='cw_walkthrough_question'):
            st.markdown('### 사용자 질문')
            st.text(question_note)
            if adapter.get('question') and adapter['question'] != question:
                with st.expander('기록에 남은 전체 계산 요청'):
                    st.text(adapter['question'])
        with st.container(key='cw_walkthrough_intake'):
            st.markdown('### 입력 구조화')
            st.caption(intake + ' LLM은 이 단계에만 사용합니다.')
            if binding_draft.get('refinement')=='suggested_field':
                st.text(binding_draft['operations'][binding_draft['index']]['quote'])
            for item in extraction.get('candidate_amendments',()):
                if binding:=item.get('binding'):
                    detail='AI 제안 · 사용자 확인' if binding['ai_suggested'] else '사용자 확인'
                    st.text(f'“{binding["reference"]}” → {item["label"]} · {detail}')
            if scope_changes:=extraction.get('scope_changes'):
                from clicomap.assistant.joint_targets_intake import decision_label
                from clicomap.reporting.joint_targets import n

                for item in scope_changes:
                    if item['value'] is None:
                        value='최소 목표 해제' if item.get('slot','').startswith('target:') else '공통 조건으로 복귀'
                    elif item.get('slot')=='copy':
                        value=f'{item["value"]}번 안의 적용 조건 복사'
                    elif item.get('slot')=='remove':
                        value='현재 비교에만 적용 · 이전 기록 보관'
                    elif item.get('slot')=='restore':
                        value=' · '.join((f'계산 기록 #{item["source_revision"]}',f'제외 전 {item["value"]}번 안',*item.get('details',())))
                    else:
                        value=decision_label(item['value']) if item.get('slot')=='decision' else n(item['value'])
                    reference=' · 대상 확인 “'+item['scope_quote']+'”' if 'scope_quote' in item else ''
                    if 'value_quote' in item:
                        reference+=' · 값 확인 “'+item['value_quote']+'”'
                    st.caption(f'{item["label"]} · {value}{reference}')
            recovered = set(extraction.get('recovered_inputs',()))
            for edit in edits:
                before = '미입력' if edit['before'] is None else f"{edit['before']:,.12g}"
                after = '미입력 (해제)' if edit['after'] is None else f"{edit['after']:,.12g}"
                if edit.get('before_unit'):
                    before += ' '+edit['before_unit']
                origin = f" · 계산 기록 #{edit['source_revision']}" if 'source_revision' in edit else ''
                if edit['key'] in recovered:
                    origin += ' · AI가 원문에서 찾은 항목'
                if confirmed_label:=edit.get('field_quote'):
                    origin += f' · 항목 확인 “{confirmed_label}”'
                st.caption(f"{edit['label']}  {before} → {after}{origin}")
            if summary[0]:
                _worked_values(summary[0])
            elif facts:
                _worked_values([EquationValue(label, value) for label, value in facts])
            elif check_rows:
                _worked_values([EquationValue(label, f'{value} {unit}'.strip())
                                for label, value, unit, _, _ in check_rows])
            elif state:
                st.caption('이번 질문에서 반영된 계산 조건이 없습니다.')
        with st.container(key='cw_walkthrough_check'):
            st.markdown('### 검증·조건 확정')
            if prompt:
                st.text(prompt)
            if result and extraction.get('applied_fields')==adapter.get('fields') and (window:=extraction.get('window_edit')):
                st.caption(
                    f"이전 시행 기간 {window['base_start']} ~ {window['base_end']} → "
                    f"이번 시행 기간 {window['start']} ~ {window['end']} · 양끝 포함 {window['days']}일")
            if result and extraction.get('applied_fields')==adapter.get('fields') and extraction.get('cost_bindings'):
                from clicomap.assistant.traffic_calendar_edit import COST_LABELS

                bindings = [(COST_LABELS[key], binding['field_quote'], binding['reply_quote'])
                            for key,binding in extraction['cost_bindings'].items()]
                st.html(_selection_table(('확정한 비용', '앞선 입력', '후속 답변'), bindings))
            if check_rows and not wait_prompt:
                st.html(_selection_table(('입력', '값', '단위', '근거', '출처'), check_rows))
            elif facts:
                _worked_values([EquationValue(label, value) for label, value in facts])
            elif not prompt:
                st.caption('조건을 원문과 대조하고 단위·기본값·자료 출처를 확인합니다.')
            if result and not wait_prompt:
                _show_confirmed_inputs(state,result)
            if input_policy:
                st.markdown('#### 입력 처리 기준')
                input_policy()
        with st.container(key='cw_walkthrough_compute'):
            st.markdown('### 모델 계산')
            if walkthrough:
                walkthrough()
            elif summary[1] and not wait_prompt:
                _worked_values(summary[1])
            elif result and not wait_prompt:
                st.caption('이 기록에는 별도로 대조할 수 있는 대입식이 없습니다.')
            elif state or wait_prompt:
                st.caption('계산 대기 중입니다. 조건을 확인한 뒤 모델에 전달합니다.')
            elif method:
                st.caption(method.stages[1].description)
                if method.stages[1].equation:
                    st.latex(method.stages[1].equation)
            else:
                st.caption('확정된 입력으로 함수·제약을 평가합니다.')
        with st.container(key='cw_walkthrough_result'):
            st.markdown('### 결과·계산 기록')
            if record_available:
                _,full, references,_ = _current_record_view(result, columns, state, regions)
                _record_summary(full)
                for reference in references:
                    st.caption(reference.label+' · '+reference.expression)
                if prompt:
                    st.caption(prompt)
            elif summary[2] and not wait_prompt:
                _worked_values(summary[2])
            elif result and not wait_prompt:
                st.text(result['summary'])
            elif state or wait_prompt:
                st.caption('현재 검토 조건으로 계산하면 결과와 근거가 여기에 표시됩니다.')
            else:
                st.caption('저장한 분석을 선택하면 결과와 계산 기록을 확인할 수 있습니다.')


def _input_policy(result, forecast_record, forecast_trace, evaluation):
    from clicomap.reporting.model_input_policy import rows as policy_rows

    rows=policy_rows(result,forecast_record=forecast_record,forecast_trace=forecast_trace,evaluation=evaluation)
    if not rows:
        st.caption('이 기록에서 확인할 수 있는 조건은 계산 기록의 실제 적용값에 표시됩니다.')
        return
    titles=''.join('<th scope="col">'+escape(key)+'</th>' for key in rows[0])
    body=''.join('<tr>'+''.join('<td>'+escape(str(item))+'</td>' for item in row.values())+'</tr>' for row in rows)
    st.html('<div class="cw-input-policy" tabindex="0" role="region" aria-label="입력 처리 기준">'
            '<table><thead><tr>'+titles+'</tr></thead><tbody>'+body+'</tbody></table></div>')


def _draft_record(state, regions, question):
    from clicomap.assistant.policy_explanations import CARDS
    from .policy_workbench import context_facts

    clarification = state.get('clarification') or {}
    scope_draft = state.get('input_disambiguation') or {}
    shore_scope = scope_draft.get('refinement')=='scope'
    if (shore_scope or state.get('input_questions')) and clarification.get('prompt'):
        from clicomap.assistant.grounded_reply import turn_extraction
        from clicomap.assistant.structured_retry import checklist

        shown = ('ship_nox','grid_nox') if shore_scope else (turn_extraction(state).get('applied_fields') or {})
        facts = [EquationValue(spec.label,f'{value:,.12g} · {status}') for spec,value,status in checklist(state,regions)
                 if spec.key in shown and isinstance(value,(int,float)) and status!='재확인 필요'][:4]
        if not facts:
            facts = [EquationValue(label, value) for label,value in context_facts(state,regions)[:3]]
        if not facts:
            facts = [EquationValue('입력표','확인한 항목은 대화의 입력표에 표시합니다.')]
        pending = [EquationValue('수치 계산 보류',clarification['prompt'])]
        outcome = ('NOx 순감축 확인 중','배출계수의 적용 기준을 확정한 뒤 이 조건으로 계산합니다.') if shore_scope else (
            '계산 조건 확인 중','보류한 항목을 확정하면 이 조건으로 계산합니다.')
        output = [EquationValue(*outcome)]
        _record_summary((facts,pending,output))
        return
    guidance = state.get('scope_guidance') or {}
    explanation = CARDS.get((state.get('explanation') or {}).get('card'), {})
    facts = [EquationValue(label, value) for label, value in context_facts(state, regions)[:5]]
    if not facts:
        facts = [EquationValue('질문', question[:168]+('…' if len(question) > 168 else ''))]
    required = clarification.get('prompt') or explanation.get('action') or guidance.get('prompt')
    pending = [EquationValue('이어갈 조건', required)] if required else [EquationValue('계산 전', '검토할 정책이나 계산 조건을 이어서 입력해 주세요.')]
    scope = explanation.get('boundary') or clarification.get('reason') or '확인한 조건을 바탕으로 검토 중입니다.'
    _record_summary((facts, pending, [EquationValue('현재 답변의 범위', scope)]),
                    headings=('지금까지 확인한 조건', '계산 전에 확인할 내용', '현재 답변'))


def _selection_table(headers, rows):
    head = ''.join(f'<th scope="col">{escape(label)}</th>' for label in headers)
    body = ''.join('<tr>' + f'<th scope="row">{escape(row[0])}</th>'
                   + ''.join(f'<td>{escape(value)}</td>' for value in row[1:]) + '</tr>' for row in rows)
    return f'<div class="cw-selection-table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _selection_view(trace):
    from clicomap.reporting.calendar_policy import SHAPES
    from clicomap.reporting.fiscal_ledger import LABELS
    from clicomap.reporting.policy_portfolio import number

    def money(amount):
        return number(amount / 10000) + '만원'

    pollutant = trace['primary']
    facts = [('총 공공지원 한도', money(trace['budget'])), ('분석 · 지원예약액', money(trace['cost'])),
             ('분석 · 예산 잔액', money(trace['remaining'])), ('분석 · 최소 경우 '+pollutant,
                                                         number(trace['total_kg'] / 1000)+'t')]
    totals = ''.join(f'<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>' for label, value in facts)
    case = trace['case']
    conditions = [f"차량 {case['speed_kmh']:g} km/h"] if 'speed_kmh' in case else []
    if 'activity_shape' in case:
        conditions.append(SHAPES[case['activity_shape']])
    case_text = ' · '.join(conditions)
    rows = []
    constraints = []
    short_labels = {'bus_pm_nox': '경유버스 저감장치', 'lng_boiler': '친환경 보일러'}
    for row in trace['rows']:
        quantity = row['quantity']
        effect = (f"{quantity:,} × {number(row['unit_kg'])} ≈ {number(row['contribution_kg'])} kg"
                  if row['unit_kg'] is not None else '미선택 · 효과 근거 부족')
        rows.append((row['name'], f'{quantity:,}대', f"{quantity:,} × {money(row['unit_cost'])} = {money(row['cost'])}", effect))
        reasons = trace['constraints'][row['id']]
        cap = row['cap']
        bound = f'{quantity:,} / {cap:,}대' if cap is not None else f'{quantity:,}대 / 미입력'
        constraints.append((short_labels.get(row['id'], row['name']), bound, ' · '.join(reasons) or '추가 1대의 한도 여유'))
    for fund in trace['resources']:
        constraints.append((LABELS[fund['id']], money(fund['amount'])+' / '+money(fund['limit']),
                            '목적별 잔액 '+money(fund['limit']-fund['amount'])))
    for species, target, minimum in trace['goals']:
        constraints.append((species+' 최소 목표', '≥ '+number(target)+' kg', '최소 경우 '+number(minimum)+' kg'))

    comparisons = []
    for row in trace['alternatives']:
        score = row['score_kg']
        difference = row['difference_kg']
        reason = ('효과 근거 필요' if row['feasible'] is None or difference is None else
                  '입력 제약 미충족' if not row['feasible'] else
                  f'{number(difference)} kg 적음' if difference > 1e-7 else
                  f'{number(-difference)} kg 많음' if difference < -1e-7 else
                  '같은 감축 · 지원예약액 더 큼' if row['cost'] > trace['cost'] else '같은 감축·지원예약액')
        comparisons.append((row['name'], money(row['cost']), '근거 필요' if score is None else number(score)+' kg', reason))
    comparisons.extend((label, '—', '—', reason) for label, reason in trace['failed'])

    allocations = _selection_table(('정책', '적용 물량', '대수 × 지원단가', pollutant+' 순감축 · 대수 × 대당 kg'), rows)
    comparisons_html = (_selection_table(('대안', '지원예약액', '최소 경우 '+pollutant, '선택안과 차이'), comparisons)
                        if comparisons else '<p>이 기록에는 추가 비교안이 없습니다.</p>')
    constraints_html = _selection_table(('정책·제약', '사용 / 한도', '추가 1대·목표 판정'), constraints)
    rule = f"{trace['case_count']}개 경우 중 최소 {pollutant} 순감축량이 가장 큰 정수 조합을 선택합니다. 동률이면 지원액이 적은 안을 우선합니다."
    scope = ('복합 실행 허용' if trace['allow_mix'] else '한 가지 정책만 허용')
    st.html(f'''<section class="cw-model-selection">
      <dl class="cw-selection-totals">{totals}</dl>
      <div class="cw-selection-layout">
        <section><h4>정책별 예산 배분과 감축 기여</h4>
          <p>{escape(case_text)} · 선택안 감축 합계가 가장 작은 공통 경우</p>{allocations}
          <p>대당 감축량 × 실행 대수의 합계 <strong>{escape(number(trace['total_kg']))} kg</strong></p>
        </section>
        <section><h4>선택을 제한한 조건</h4><p>{escape(scope)}</p>{constraints_html}</section>
      </div>
      <section><h4>다른 실행안과 비교</h4><p>{escape(rule)}</p>{comparisons_html}</section>
    </section>''')


def _pathway_selection_view(trace):
    from clicomap.reporting.policy_portfolio import number

    public = trace.get('reference')
    road_operations = trace.get('road_operations')
    local = trace.get('local_review')

    def money(value):
        return f'{value:,.0f}원' if public else number(value / 10000)+'만원'

    species = trace['primary']
    scope = '공공지원 지출' if trace['scope'] == 'public_support' else '사업비 지출'
    display_spend = money(trace['spend']) if public else f"{trace['spend']/1e8:,.2f}억원"
    effect_label = '분석 · '+species+(' 누적 대용 추정' if public else ' 누적 최소')
    facts = [('평가기간 가용 예산', money(trace['budget'])), ('분석 · '+scope, display_spend),
             ('기말 예산 잔액', money(trace['cash'])), (effect_label, f"{trace['total']:,.2f} kg")]
    totals = ''.join(f'<div><dt>{escape(key)}</dt><dd>{escape(value)}</dd></div>' for key, value in facts)
    short_names = {'road_rental': '분진흡입차 임차', 'road_extra': '기존 차량 추가 운행'}
    allocations, limits, timeline = [], [], []
    for row in trace['rows']:
        unit = row['unit']
        name = short_names.get(row['id'], row['name'])
        road_plan = road_operations and road_operations['candidates'].get(row['id'])
        cost = (f'{money(row["operation"])} · 일 {money(road_plan["day_krw"])} 참고' if road_plan else
                f'{money(row["installation"])} + {money(row["operation"])} = {money(row["cost"])}')
        allocations.append((name, f"{row['quantity']:,}{unit}", cost,
                            f"{row['contribution_kg']:,.2f} kg"))
        limits.append((name, f"{row['quantity']:,} / {row['cap']:,}{unit}", row['reason']))
        issued = ', '.join(f'{month} {amount:,}{unit}' for month, amount in row['orders'][:4])
        extra = max(0, len(row['orders'])-4)
        if extra:
            issued += f' 외 {extra}개월'
        timing = f"{row['lead']}개월"
        if public and row['first_effect']:
            timing += f" · {row['first_effect']} 효과 시작"
        if road_plan and row['quantity']:
            timing = f'{row["quantity"] * road_plan["km_per_day"]:,.1f}km 추정'
        if not road_plan or issued:
            timeline.append((name, issued or '신규 발주 없음', timing, row['basis']))
    if public:
        road = trace['screened']
        allocations.append((road['name'], '보류', f"구매비 {money(road['capex_krw'])}", '합계에서 제외'))
        limits.append((road['name'], '전체 운영비 미확보', road['reason']))
    if local:
        allocations.extend((('기존 차량 추가 운행', '보류', '차량별 추가 비용 미확인', '조건부 대안'),
                            ('분진흡입차 단축 임차', '보류', '남구 단축 견적 미확인', '조건부 대안')))
        limits.extend((('기존 차량 추가 운행', '미확인', '운행일지·추가 배차 여력'),
                       ('분진흡입차 단축 임차', '미확인', '최소 발주 일수와 단가')))
    for pollutant, target, value in trace['goals']:
        limits.append((pollutant+' 목표', f'≥ {number(target)} kg', f'{number(value)} kg · 최소 경우'))
    money_note = f"설치·운영 합계 {money(trace['spend'])}" + (f" · 누적 불용 {money(trace['expired'])}" if trace['expired'] else '')
    case_note = ('입력한 단일 효과 가정' if trace['cases'] == 1 else
                 f"{trace['cases']}개 경우 중 선택안 합계가 가장 작은 공통 경우 · {trace['case']}")
    basis = ('비용·감축량은 사용자 시나리오 가정' if trace['declared'] else '후보별 효과 근거는 아래 일정과 함께 표시')
    if public:
        case_note = ' / '.join(f'{label} → {kg:,.2f} kg' for label, kg in trace['applied_cases'])
        basis = '타 업종 입경비를 적용한 두 경우 · 현장 PM10 감축 실측 미확보'
    if road_operations:
        upper = max(kg for _, kg in trace['applied_cases'])
        case_note = f'네 가지 대용 시나리오 · {trace["total"]:,.2f}–{upper:,.2f} kg'
        basis = '표 기여는 감축 합계가 가장 작은 경우'
    if local:
        case_note = f'산업 집진 두 입경비 가정 · {trace["total"]:,.2f}–{upper:,.2f} kg'
        basis = '도로 확대 효과는 조건부 대안에서 확인'
    schedule = f"{trace['region']} · {trace['start']}~{trace['end']} · 월별 예산·물량 조건에서 {species} 누적 순감축 최대화"
    constraint_note = '선택한 일정에 물량이나 작업일을 추가할 때' if road_operations else ('산업 추가 발주와 도로 신규 구매의 제약' if public else '선택한 일정을 유지하면서 한 단위를 더 발주할 때')
    schedule_headers = ('정책', '월별 집행', '설치 준비·추가거리', '감축량 근거') if road_operations else ('정책', '발주 월·물량', '설치 준비', '감축량 근거')
    st.html(f'''<section class="cw-model-selection">
      <dl class="cw-selection-totals">{totals}</dl>
      <div class="cw-selection-layout">
        <section><h4>정책별 예산 배분과 감축 기여</h4>
          <p>{escape(case_note)} · {escape(basis)}</p>
          {_selection_table(('정책', '집행량', '설치·운영비', species+' 기여'), allocations)}
          <p>{escape(money_note)} · <strong>{trace['total']:,.2f} kg</strong></p>
        </section>
        <section><h4>선택을 제한한 조건</h4><p>{escape(constraint_note)}</p>
          {_selection_table(('정책·제약', '사용 / 한도', '판정'), limits)}</section>
      </div>
      <section><h4>{'선택된 집행 일정' if road_operations else '선택된 발주 일정'}</h4><p>{escape(schedule)}</p>
        {_selection_table(schedule_headers, timeline)}</section>
    </section>''')
    if public:
        from urllib.parse import urlsplit

        with st.popover('적용값·출처·남은 가정', width='content'):
            with st.container(height=358, border=False, key='cw_model_source_list'):
                groups = []

                def note(title, detail):
                    groups.append(f'<li><h4>{escape(title)}</h4><p>{escape(detail)}</p></li>')

                if local:
                    comparison = trace.get('local_comparison', {})
                    if trial := comparison.get('trace'):
                        parts = {row['id']: row for row in trial['rows']}
                        extra = parts['road_extra']['quantity']
                        rental = parts['road_rental']['quantity']
                        upper_trial = max(kg for _, kg in trial['applied_cases'])
                        note('추가 배차·단축 발주를 가정한 조합',
                             f'산업 {parts["industry_control"]["quantity"]}개소 · 기존 차량 {extra}일 · 임차 {rental}일. '
                             f'지출 {money(trial["spend"])} · 추정 PM10 {trial["total"]:,.2f}–{upper_trial:,.2f}kg. '
                             '실제 남구 배차와 단축 계약 성립은 확인이 필요합니다.')
                    if day := comparison.get('one_day_rental'):
                        note('임차 1일을 포함한 참고안',
                             f'산업 {day["industry_order_month"]} 발주 · 합계 {money(day["cost"])} · '
                             f'감축 추정의 작은 결과 {day["low_kg"]:.2f}kg. 울산항 계약의 일 평균 단가를 전용한 경우입니다.')
                    if package := comparison.get('package'):
                        if package.get('order_month'):
                            package_text = f'산업 {package["order_month"]} 발주 일정이면 합계 {money(package["spend"])}.'
                        elif not package['fits_installation']:
                            package_text = f'산업 설치비와 계약비 합계 {money(package["pre_op_floor"])}부터 예산 초과.'
                        else:
                            package_text = '산업 설치비와 계약비 합계는 예산 범위입니다. 집행 월·운영비는 추가 확인이 필요합니다.'
                        note('서울 중구 지급액을 전용한 예산 점검',
                             f'{money(package["paid_krw"])} 규모의 계약을 한 번 넣은 금액 참고안. {package_text} '
                             '실제 작업일·km가 없어 도로 PM10은 계산하지 않았습니다.')
                elif road_operations:
                    available = max(0, trace['budget'] - trace['industry_commitment'])
                    rental = road_operations['candidates']['road_rental']
                    after_industry = min(rental['max_days'], int(available) // rental['day_krw'])
                    note('산업 일정을 그대로 두고 도로 대안을 검토',
                         f'산업 지출 차감 후 총예산 {money(available)}. 울산항 {road_operations["contract_workdays"]}일 계약 '
                         f'전체는 {money(road_operations["contract_krw"])}이며, 같은 일 단가로 단축 계약이 가능하면 임차 {after_industry:,.0f}일을 검토할 수 있습니다. '
                         '임차와 기존 차량 중 한 방식에 남은 예산을 배정한 총액 기준입니다.')
                    if short_rental := trace['one_day_rental']:
                        note('산업과 임차 1일을 함께 넣은 참고안',
                             f'산업 {short_rental["industry_order_month"]} 발주 · 임차 {short_rental["rental_month"]} 1일 · '
                             f'지출 {money(short_rental["cost"])} · 직접 PM10 최소 경우 {short_rental["low_kg"]:,.2f}kg. 단축 계약이 가능하다는 가정입니다.')
                    for pid, entry in road_operations['candidates'].items():
                        note(short_names[pid], f'{entry["km_per_day"]:.2f}km/일 · 직접 PM10 추정 {entry["low_kg_per_day"]:.2f}–{entry["high_kg_per_day"]:.2f}kg/일')
                for entry in public['entries']:
                    links = [f'<a href="{escape(source["url"], quote=True)}" target="_blank" rel="noopener">{escape(source["label"])}</a>'
                             for source in entry['sources']
                             if urlsplit(source['url']).scheme == 'https']
                    title = escape(entry['policy'] + ' · ' + entry['item'])
                    citations = '<small>'+' · '.join(links)+'</small>' if links else ''
                    groups.append(f'<li><h4>{title}</h4><p>{escape(entry["value"])} · {escape(entry["classification"])}</p>'
                                  f'<small>{escape(entry["use"])}</small>{citations}</li>')
                st.html('<ul class="cw-reference-list">'+''.join(groups)+'</ul>')


def _pathway_review(trace, result, history, chooser_key):
    audit = trace['audit']
    scope = result['seal'][:12]
    comparison = comparable_budget(result['document'], history)
    rows = audit['rows']
    path_tab, assumptions_tab, concentration_tab = st.tabs(('계산 경로', '가정·제약', '정책 전후 농도'))
    with path_tab:
        with st.container(key='cw_pathway_review'):
            if comparison:
                impact = (f'현재 예산에서 최대 {comparison["gap"]:,.0f}원 부족' if comparison['gap'] > .01
                          else '현재 예산에서도 월말 잔액이 0원 이상')
                st.caption(f'이전 {comparison["budget"]:,.0f}원안의 일정을 재적용하면 {impact}. '
                           f'같은 효과 가정에서 예산을 바꿔 다시 고르면 최소 감축량 {comparison["prior_kg"]:,.2f} → {trace["total"]:,.2f}kg.')
            plot, equations = st.columns([1.75, 1], gap='medium')
            with plot:
                charts.pathway_timeline(audit, trace['primary'], 'cw_audit_timeline_'+scope, comparison)
                st.caption('음영은 효과 가정별 누적 감축값의 최솟값과 최댓값 사이입니다.')
            with equations:
                st.markdown('#### 기록 속 숫자로 검산')
                if example := audit['example']:
                    st.markdown(f'**{example["policy"]} · {example["order"]} 발주 → {example["month"]} 감축**')
                    st.latex(r'E_t=q\,(b_t\times f_t)')
                    basis = (f"월 입력 {example['base']:,.3f}kg/단위" if example['explicit'] else
                             f"연 {example['annual']:,.3f}kg × 월 비중 {example['weight']:.2%} = 월 {example['base']:,.3f}kg/단위")
                    st.caption(f'{basis}. {example["quantity"]:,}단위 × {example["base"]:,.3f}kg × 가동·성능 계수 '
                               f'{example["factor"]:.4g} ≈ **{example["contribution"]:,.3f}kg**.')
                    st.caption(f'설치 준비 {example["lead"]}개월 · 효과 지연 {example["lag"]}개월. '
                               '가동률·상승·저하·활동 한도가 월별 계수에 반영됩니다.')
                else:
                    st.caption('이 계획에는 월별 감축에 기여한 신규 발주분이 없습니다. 그래프에는 기존 설치분까지 포함합니다.')
                st.markdown('**월말 잔액**')
                st.latex(r'B_t=B_{t-1}+G_t-C_t-X_t')
                last = rows[-1]
                prior = rows[-2] if len(rows) > 1 else {'cash': 0., 'expired': 0.}
                expiry = last['expired']-prior['expired']
                st.caption(f'{last["month"]} · 전월 잔액 {prior["cash"]:,.0f} + 교부 {last["budget"]:,.0f} '
                           f'− 지출 {last["spend"]:,.0f} − 불용 {expiry:,.0f} = **{last["cash"]:,.0f}원**.')
        st.caption(f'월별 지출·잔액·누적 감축량을 저장된 결과와 대조했습니다. 가장 작은 월말 잔액 {audit["min_cash"]:,.0f}원.')
    with assumptions_tab:
        decisions, scenario_panel = st.columns([1.65, 1], gap='medium')
        with decisions:
            _pathway_selection_view(trace)
        with scenario_panel:
            st.markdown('#### 같은 실행안에 가정을 바꿔 적용')
            charts.pathway_scenarios(audit['scenarios'], 'cw_audit_scenarios_'+scope)
            case_rows = [(f'가정 {i} · {row["label"]}', f'{row["kg"]:,.2f} kg') for i, row in enumerate(audit['scenarios'], 1)]
            with st.expander('가정별 값과 단위'):
                st.html(_selection_table(('적용 가정', '누적 감축'), case_rows))
            st.latex(r'q^{*}=\arg\max_{q\in\mathcal{F}}\min_{c\in\mathcal{C}}\sum_t E_{c,t}(q)')
            st.caption(f'예산·물량 제약을 지키는 조합에서 가정별 누적 감축 중 가장 작은 값이 최대가 되도록 선택합니다. '
                       f'선택안의 평가값은 {trace["total"]:,.2f}kg입니다.')
            st.caption('정해진 월별 계수에서 효과는 물량에 비례합니다. 발주 단위가 정수이고 시점·예산 제약이 있어 가능한 조합은 단계적으로 달라집니다.')
    with concentration_tab:
        _concentration_review('pathway_'+scope, chooser_key, planning=True)


def _inspect(index, method_id, stage, result, curve_case, forecast_record, forecast_trace, evaluation, replay_rows, *, comparison_columns=None, comparison_run=None):
    functions = stage.functions if stage else ()
    if result and index == 1 and method_id not in ('forecast_advance', 'forecast_weight', 'forecast_switch', 'forecast_day',
                                                  'forecast_frontier', 'forecast_clock', 'forecast_operation', 'forecast_skill', 'forecast_episode'):
        functions = (*result_functions(result), *functions)
    if result:
        if comparison_columns and index != 1:
            _worked_values(comparison_columns[index])
        elif index == 0:
            _inputs(result, forecast_record, forecast_trace)
        elif index == 2:
            _outputs(result, evaluation)
        elif comparison_run and comparison_run.get('detail_tables'):
            for name,rows in comparison_run['detail_tables'].items():
                if rows:
                    st.markdown(f'**{escape(name)}**')
                    _table(rows)
            if comparison_run.get('cash_columns'):
                st.caption('예약·운영에 적용한 원래 조건')
                _worked_values(comparison_run['cash_columns'][0])
        elif comparison_run and comparison_run.get('service_rows'):
            st.caption('선택한 비교의 시행·예약·취소 원장')
            _table(comparison_run['service_rows'])
            st.caption('날짜별 지급·가용액·예약·환급 대기')
            _table(comparison_run['daily'])
        else:
            _intermediates(result, forecast_record, forecast_trace, replay_rows)
    elif curve_case:
        _curve_values(curve_case, index)
    if functions:
        with st.expander('구현 코드'):
            _source(functions, index, method_id)


def _model_steps(method_id, method, result, worked, curve_case, forecast_record, forecast_trace, evaluation, replay_rows,
                 comparison_columns, forecast_run):
    if method is None:
        st.caption('이 계산은 보관한 입력·출력과 원장을 표시합니다. 함수별 해설은 아직 연결하지 않았습니다.')
    for index,label in enumerate(_STAGES):
        with st.container(key=f'cw_walkthrough_step_{index}'):
            st.markdown(f'#### {label}')
            stage = method.stages[index] if method else None
            if stage:
                st.write(stage.description)
                if stage.equation:
                    st.latex(stage.equation)
                    st.caption(FORMULA_READINGS[method_id][index])
            if worked:
                _worked_values(worked[index])
            if index==1 and forecast_run and forecast_run.get('chart'):
                charts.current_comparison(forecast_run['chart'])
            elif not worked or index==1:
                _preview(result, forecast_trace, curve_case, index, replay_rows)
            _inspect(index, method_id, stage, result, curve_case, forecast_record, forecast_trace, evaluation, replay_rows,
                     comparison_columns=comparison_columns, comparison_run=forecast_run)


def _model_drawer(render_contents):
    from .side_panel import docked

    with docked('모형 설명', 'cw_model_details_panel'):
        render_contents()


def render_result_panel(state, regions, *, archived=False, embedded=False):
    from contextlib import nullcontext
    from .side_panel import docked
    from .policy_workbench import guide_followup_complete, guide_step

    panel = nullcontext() if embedded else docked('계산 과정', 'cw_calculation_panel')
    with panel, st.container(key='cw_result_calculation'):
        complete = guide_followup_complete(state)
        guide_step('calculation','계산 확인','대입식의 숫자를 이 결과와 비교해 보세요.' if complete else
                   '계산을 살펴본 뒤 대화에서 바꿀 조건을 이어서 물어보세요.',complete=complete)
        render(state, regions, archived=archived, result_panel=True)


def _result_steps(state, regions, result, columns, method_id, method, wait_prompt):
    if wait_prompt:
        st.info(wait_prompt)
        return
    if result['kind']=='calendar':
        from .calendar_process_view import render_selected_calculation

        render_selected_calculation(result)
    equations = ()
    if columns:
        _, full, references, _ = _current_record_view(result, columns, state, regions)
        equations = full[1]
        if equations:
            from dataclasses import replace
            from .answer_presentation import is_voc_material_result, voc_material_label

            air_delta = None
            material = is_voc_material_result(result)
            if material:
                air_delta = next((row for row in equations if row.label=='공기방출 VOC 기준−대안'), None)
                equations = [replace(row, label=voc_material_label(row.label))
                             for row in equations if row is not air_delta]
            st.markdown('### 이 결과에 대입한 숫자')
            if air_delta:
                from clicomap.reporting.voc import display

                values = result['document']['result']
                before = display(values['base_conditional_air_voc_kg'])
                after = display(values['policy_conditional_air_voc_kg'])
                expression = f'기존 {before} kg − 신규 {after} kg ≈ {air_delta.analysis_value}'
                _worked_values([EquationValue(voc_material_label(air_delta.label),expression)],show_analysis=False)
                with st.expander('기존·신규 용제의 대입값과 단위 환산'):
                    _worked_values(equations,show_analysis=False)
            else:
                if result['kind']=='calendar':
                    equations = [
                        replace(row,label=row.label+' · 감축량이 가장 작은 활동 조건')
                        if row.label.endswith('감축 기여 합계') else row
                        for row in equations
                    ]
                _worked_values(equations, show_analysis=False)
            for reference in references:
                label = voc_material_label(reference.label) if material else reference.label
                st.caption(label+' · '+reference.expression)
        else:
            st.caption('이 기록에는 별도로 표시할 숫자 대입식이 없습니다.')
    else:
        st.caption('이 기록에서는 저장된 대입식을 확인할 수 없습니다.')
    _show_confirmed_inputs(state,result)
    if method:
        stage = method.stages[1]
        with st.expander('계산 방법과 기호', expanded=not equations):
            st.write(stage.description)
            if stage.equation:
                st.latex(stage.equation)
                st.caption(FORMULA_READINGS[method_id][1])


def _meeting_page(state, result, columns, revision, toolbar):
    from clicomap.reporting import process_brief
    from clicomap.reporting.emission_review import scope_for

    candidate = None
    if options := process_brief.comparison_candidates(result):
        labels = {row['id']:row['name'] for row in options}
        candidate = options[0]['id']
        if len(options)>1:
            candidate = toolbar.selectbox('회의용 요약 대상',list(labels),format_func=labels.__getitem__,
                                          key=f"cw_brief_candidate_{result['seal'][:12]}")
    scope = scope_for(state,result)
    report = process_brief.create(result,revision,columns,candidate=candidate,
                                  displayed_species=scope['species'] if scope else ())
    st.markdown(f"**{escape(report['title'])}**")
    _record_summary(report['columns'])
    st.caption(report['note'])
    for label,url in report['sources']:
        st.link_button(label,url)
    return report


def render(state, regions=(), *, archived=False, briefing=False, result_panel=False):
    from clicomap.assistant.conversation_state import result_revision
    from clicomap.assistant.turn_scope import policy_part

    if not result_panel:
        st.subheader('회의용 계산 요약' if briefing else '모형 구현')
    if briefing:
        from clicomap.assistant.meeting_brief_question import selected_record

        selected = selected_record(state)
        if selected is None:
            st.caption('요약할 계산을 기록 메뉴에서 열어 주세요.')
            return
        revision, record = selected
        if record is not state.get('result'):
            state = dict(state,result=record,result_revision=revision,forecast_context={})
    current = state.get('result')
    continuing = bool(state.get('fields') or current)
    question = next((item['content'] for item in reversed(state.get('messages', ()))
                     if item['role'] == 'user' and policy_part(item['content'], continuing=continuing)), None)
    question = question or state.get('question')
    record_label = '열어 본 과거 계산 기록' if archived else '현재 계산 기록'
    draft_label = '현재 검토 조건'
    reviewing = not (current or archived) and bool(question)
    options = ([record_label] if current else [draft_label] if reviewing else []) + [
        method.title for key, method in METHODS.items()
        if key not in {'comparison_legacy', 'incinerator_payments', 'incinerator_capital'}]
    options.append(daily_pm25.DAILY_POLICY_TITLE)
    selected_case = st.query_params.get('case')
    default = options.index(daily_pm25.DAILY_POLICY_TITLE) if not current and selected_case in daily_pm25.CASE_LINKS else 0
    scope_key = current['seal'][:12] if current else f"draft_{state.get('revision', 0)}" if reviewing else 'catalog'
    chooser_key = f'cw_model_selection_{scope_key}_{archived}' + ('_brief' if briefing else '')
    if result_panel:
        from .policy_workbench import budget_period_caption

        choice, open_details = record_label, False
        scope_key = 'result_' + scope_key
        origin = '저장된 계산' if archived else '현재 계산'
        st.caption(f"{origin} #{result_revision(state)} · {current['title']}")
        if applied := budget_period_caption(current):
            st.caption(applied)
        with st.container(key='cw_result_calculation_scope'):
            region_control = st.container()
            date_control = st.container()
    else:
        from .side_panel import select

        with st.container(key='cw_model_toolbar'):
            chooser, region_control, date_control, input_control = st.columns([1.35, 1.25, .9, .72], gap='small',vertical_alignment='bottom')
            choice = (record_label if briefing else
                      chooser.selectbox('검토할 계산 또는 모형', options, index=default, key=chooser_key,
                                        label_visibility='collapsed' if current or reviewing else 'visible'))
            details_identity = (scope_key, archived, choice)
            open_details = (not briefing and choice!=daily_pm25.DAILY_POLICY_TITLE
                            and st.session_state.get('cw_model_details_panel')==details_identity)
            if not briefing and choice!=daily_pm25.DAILY_POLICY_TITLE:
                input_control.button('모형 설명 닫기' if open_details else '모형 설명 열기',
                                     key='cw_model_open_details_'+scope_key,width='stretch',
                                     on_click=select,args=('cw_model_details_panel',None if open_details else details_identity))
    if choice == draft_label:
        with st.container(key='cw_model_implementation'):
            _calculation_overview(state,regions,None,None,None)
            _draft_record(state, regions, question)
        if open_details:
            _model_drawer(lambda: _architecture(state=state,regions=regions,question=question))
        return
    if choice == daily_pm25.DAILY_POLICY_TITLE:
        with st.container(key='cw_model_implementation'):
            daily_pm25.render(selected_case)
        return
    result = current if choice == record_label else None
    method_id = method_for(result) if result else next(key for key, method in METHODS.items() if method.title == choice)
    method = METHODS.get(method_id)
    forecast_record = evaluation = forecast_trace = None
    content_key = 'cw_result_calculation_record' if result_panel else 'cw_meeting_brief' if briefing else 'cw_model_implementation'
    with st.container(key=content_key):
        if result and not result_panel:
            model_version = next((result['document'][key] for key in ('model_version', 'model', 'version')
                                  if isinstance(result['document'].get(key), str)), None)
            number = f' #{result_revision(state)}' if 'revision' in state else ''
            title = method.title if method_id == 'pump_power' else result['title']
            st.caption(f"{title} · 계산 기록{number} · {result['seal'][:12]}" + (f' · {model_version}' if model_version else ''))
        if method_id == 'forecast':
            try:
                result, forecast_record, evaluation, forecast_trace = _forecast_case(result, regions, (region_control, date_control))
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                st.info('보관 전망 자료를 대조할 수 없습니다. 모형 설명에서 예측 구현을 확인할 수 있습니다.')
                if result is not None:
                    return
        elif result:
            from clicomap.assistant.conversation_models import validate_result

            try:
                validate_result(result)
            except (OSError, ValueError, KeyError, TypeError):
                st.warning('입력과 계산 기록을 대조할 수 없어 수치를 표시하지 않습니다.')
                return
        selection = pathway_selection = worked = None
        forecast_run = comparison_columns = None
        joint_plan = None
        shared_order = None
        power_case = None
        firm_case = None
        annual_case = None
        boundary_case = None
        asset_case = None
        neighbor_group = None
        if result and method_id=='neighbor_pm':
            from clicomap.reporting.neighbor_pm_record import options as neighbor_options

            labels=neighbor_options(result)
            neighbor_group=region_control.selectbox('대입식을 볼 측정소',list(labels),format_func=labels.__getitem__,
                key='cw_model_neighbor_pm_group_'+scope_key,label_visibility='collapsed')
        if result and method_id=='shared_asset':
            from clicomap.reporting.shared_asset_record import default_case, options as asset_options

            labels=asset_options(result)
            choices=list(labels)
            asset_case=region_control.selectbox('대입식을 볼 장비 운영안',choices,index=choices.index(default_case(result)),
                format_func=labels.__getitem__,key='cw_model_shared_asset_case_'+scope_key,label_visibility='collapsed')
        if result and method_id=='boundary_traffic':
            from clicomap.reporting.boundary_traffic_record import default_case, options as corridor_options

            labels=corridor_options(result)
            choices=list(labels)
            boundary_case=region_control.selectbox('대입식을 볼 통행 조건',choices,index=choices.index(default_case(result)),
                format_func=labels.__getitem__,key='cw_model_boundary_case_'+scope_key,label_visibility='collapsed')
        if result and method_id=='annual_budget':
            from clicomap.planning.annual_budget import CASES

            work=result['document']['work']
            options=list(work['plans'])
            annual_case=region_control.selectbox('대입식을 볼 가동 일정',options,index=options.index(work['case']),
                format_func=CASES.__getitem__,key='cw_model_annual_case_'+scope_key,label_visibility='collapsed')
        if result and method_id == 'firm_allocation':
            from clicomap.planning.firm_allocation import PLANS

            work=result['document']['work']
            cases=[case for case in PLANS if case in work['plans']]
            firm_case=region_control.selectbox('대입식을 볼 지원 방안',cases,index=cases.index(work['primary']),
                format_func=PLANS.__getitem__,key='cw_model_firm_case_'+scope_key,label_visibility='collapsed')
        if result and method_id == 'shared_power' and 'changed' in result['document']['work']['plans']:
            from clicomap.planning.shared_power import SCENARIOS

            power_case = region_control.selectbox('대입식을 볼 전력량 단가',list(SCENARIOS),index=1,format_func=SCENARIOS.__getitem__,
                key='cw_model_power_case_'+scope_key,label_visibility='collapsed')
        if result and method_id == 'shared_stack' and result['document']['work']['operation'] == 'joint':
            from clicomap.planning.shared_stack import ORDERS

            options = list(ORDERS)
            shared_order = region_control.selectbox('대입식을 볼 적용 순서', options,
                index=options.index(result['document']['work']['order']),format_func=ORDERS.__getitem__,
                key='cw_model_shared_order_'+scope_key,label_visibility='collapsed')
        if result and method_id == 'joint_targets' and result['document']['work']['plans']:
            plans = result['document']['work']['plans']
            options = [plan['label'] for plan in plans]
            first = (0 if result['adapter_request']['fields'].get('decision') else
                     next((index for index, plan in enumerate(plans) if plan['feasible']), 0))
            joint_plan = region_control.selectbox('대입식을 볼 조합', options, index=first, key='cw_model_joint_plan_'+scope_key,
                                                  label_visibility='collapsed')
        if result and method_id == 'forecast_policy_replay':
            from clicomap.reporting.forecast_comparison_record import resolve
            from clicomap.planning.documents import fingerprint
            from .forecast_record_selection import read, identity as record_identity
            from .forecast_action_rule_view import _resolve_view

            context = state.get('forecast_context') or {}
            replay_choice = context.get('replay_choice') or {}
            identity = record_identity(result['seal'], replay_choice)
            forecast_run = resolve(result['document'], context, action_resolver=_resolve_view, selection=read(identity))
            if forecast_run and ('scenario_source' in forecast_run or 'weight_source' in forecast_run or 'detail_source' in forecast_run):
                forecast_run = _scenario_controls(result['document'], forecast_run, identity, region_control, date_control)
                method_id = forecast_run.get('method_id', 'forecast_advance')
                method = METHODS[method_id]
            elif forecast_run and 'advance_source' in forecast_run:
                from clicomap.reporting.forecast_advance_record import options as advance_options, select

                source = forecast_run['advance_source']['report']
                labels = advance_options(source)
                methods = list(labels)
                selected = region_control.selectbox('예약·환급 비교 방식', methods,
                    index=methods.index(forecast_run['advance_method']), format_func=labels.__getitem__,
                    key=f"cw_model_advance_method_{scope_key}_{state.get('revision', 0)}", label_visibility='collapsed')
                if selected != forecast_run['advance_method']:
                    forecast_run = select(result['document'], forecast_run, selected)
                method_id = 'forecast_advance'
                method = METHODS[method_id]
            if forecast_run and 'prompt' not in forecast_run:
                if 'advance_source' not in forecast_run:
                    region_control.caption(forecast_run['label'])
            elif forecast_run is None:
                forecast_run = _replay_case(result, region_control)
        if method and not result_panel:
            st.caption(method.scope)
        columns = None
        if current and result is not None and choice == record_label:
            try:
                selection = explain_selection(result)
                if result['kind'] == 'pathway':
                    pathway_selection = explain_pathway(result['document'])
                if not (selection or pathway_selection):
                    worked = substitutions(result)
                columns = calculation_record(result, worked=worked, selection=selection,
                                             pathway=pathway_selection, forecast_record=forecast_record,
                                             forecast_trace=forecast_trace, forecast_run=forecast_run,
                                             joint_plan=joint_plan,shared_order=shared_order,power_case=power_case,firm_case=firm_case,
                                             annual_case=annual_case,boundary_case=boundary_case,asset_case=asset_case,neighbor_group=neighbor_group)
                from clicomap.reporting.emission_review import columns as emission_columns, scope_for as emission_scope

                if scope := emission_scope(state, result):
                    columns = emission_columns(result, scope)
                if forecast_run:
                    comparison_columns = worked = columns
            except (ValueError, KeyError, TypeError, StopIteration):
                st.caption('이 계산 기록에서는 저장된 분석 값과 식을 대조할 수 없습니다.')
        wait_prompt = forecast_run.get('prompt') if forecast_run else None
        if result_panel:
            _result_steps(state, regions, result, columns, method_id, method, wait_prompt)
            return
        if briefing:
            if columns and not wait_prompt:
                from clicomap.reporting.process_brief import html

                report = _meeting_page(state,result,columns,revision,chooser)
                input_control.download_button('인쇄용 HTML 저장',html(report),f"meeting-{result['seal'][:12]}.html",
                                              'text/html',key='cw_meeting_download',width='stretch',on_click='ignore')
            else:
                st.caption(wait_prompt or '이 기록에서 대조 가능한 적용값과 대입식을 찾지 못했습니다.')
            return
        attached = current is not None and result is current
        active_state = state if attached else None
        _calculation_overview(active_state,regions,result,columns,wait_prompt)
        if wait_prompt:
            if open_details:
                _model_drawer(lambda: _architecture(state=active_state,regions=regions,result=result,columns=columns,
                                                    method=method,wait_prompt=wait_prompt,question=question if attached else None))
            return
        curve_case = _research_curve() if method_id == 'response_curve' else None
        replay_rows = None
        if result and method_id in ('forecast_policy_replay', 'forecast_advance'):
            replay_rows = forecast_run['daily']
        if method_id in ('forecast', 'forecast_review', 'forecast_review_clock', 'forecast_policy_replay', 'forecast_advance'):
            yearly, daily, _ = st.columns([1, 1, 2], gap='small')
            yearly.button('정책 전후 농도 비교 보기', on_click=st.session_state.__setitem__,
                          args=(chooser_key, METHODS['regional_iam'].title), key='cw_model_open_policy_concentration')
            daily.button('실제 정책의 농도 비교 보기', on_click=st.session_state.__setitem__,
                         args=(chooser_key, daily_pm25.DAILY_POLICY_TITLE), key='cw_model_forecast_open_daily')
        if method_id == 'regional_iam':
            document = result['document'] if result and result['document'].get('assessment') else None
            if document:
                with st.expander('공개 대기모의와 연구 범위'):
                    _concentration_review(scope_key, chooser_key, document=document)
            else:
                _concentration_review(scope_key, chooser_key)
        if selection:
            _selection_view(selection)
        elif pathway_selection:
            _pathway_review(pathway_selection, result, state.get('history', ()), chooser_key)
        if open_details:
            def walkthrough():
                _model_steps(method_id,method,result,worked,curve_case,forecast_record,forecast_trace,evaluation,
                             replay_rows,comparison_columns,forecast_run)

            policy = (lambda: _input_policy(result,forecast_record,forecast_trace,evaluation)) if result else None
            _model_drawer(lambda: _architecture(state=active_state,regions=regions,result=result,columns=columns,
                                                method=method,question=question if attached else None,
                                                input_policy=policy,walkthrough=walkthrough))
