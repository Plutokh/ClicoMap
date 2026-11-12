"""Summaries beside the active calculation, using the recorded result and sources."""
from html import escape

import streamlit as st


DETAILS = (
    ('evidence', '조건·근거'),
    ('health', '대기·건강'),
    ('outlook', '농도 전망'),
    ('validation', '모형 검증'),
)
TARGET = dict(evidence='조건·근거', health='대기·건강', outlook='내일 농도', validation='모형 검증')


def open_view(view, *, from_sector=False):
    st.session_state['cw_next_view'] = view
    st.session_state['cw_assurance_focus'] = from_sector and view == '모형 검증'


def navigation(view, has_result):
    with st.container(key='cw_mode_nav', horizontal=True, vertical_alignment='center'):
        st.button('대화', key='cw_nav_chat', type='primary' if view == '대화' else 'tertiary', on_click=open_view, args=('대화',))
        if has_result or view == '결과':
            st.button('분석 전체' if view not in ('대화', '결과') else '분석', key='cw_nav_analysis',
                      type='primary' if view == '결과' else 'tertiary', on_click=open_view, args=('결과',))
        if view not in ('대화', '결과'):
            title = {TARGET[key]: label for key, label in DETAILS}.get(view, view)
            st.html(f'<span class="cw-location">{escape(title)}</span>')
        if view != '결과' or not has_result:
            with st.popover('자료 둘러보기', icon=':material/grid_view:'):
                for key, label in DETAILS[1:]:
                    st.button(label, key='cw_browse_'+key, on_click=open_view, args=(TARGET[key],), width='stretch')


def result_region(state):
    result = state.get('result') or {}
    doc = result.get('document', {})
    fields = state.get('fields', {})
    return fields.get('region') or (doc.get('request') or {}).get('region') or doc.get('region') or (state.get('forecast_context') or {}).get('region')


@st.cache_data(ttl=900, show_spinner=False)
def _latest_outlooks(data_root):
    from clicomap.data_access.paths import DataPaths
    from clicomap.data_access.pm_outlook import load_outlook

    paths = DataPaths.from_environment()
    if str(paths.data_root) != data_root:
        return {}
    try:
        forecasts, _, _ = load_outlook(paths)
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    latest = forecasts.sort_values('date').groupby('region', as_index=False).tail(1)
    return {str(r.region): (r.date.strftime('%Y-%m-%d'), r.center, r.hybrid_lower, r.hybrid_upper)
            for r in latest.itertuples()}


def _outlook(result, region):
    if result['kind'] == 'forecast':
        doc = result['document']
        day = doc['target_date']
        values = doc['forecast']
        return f"{values['center']:.1f} µg/m³", f"{day} 과거 전망 · {values['lower']:.1f}–{values['upper']:.1f}"
    if region:
        from clicomap.data_access.paths import DataPaths

        record = _latest_outlooks(str(DataPaths.from_environment().data_root)).get(region)
        if record:
            day, center, lower, upper = record
            return f'{center:.1f} µg/m³', f'{day} 과거 전망 · {lower:.1f}–{upper:.1f}'
    return '과거 전망 자료', '보유 날짜와 지역의 예측·관측 대조'


def _validation(result, review):
    doc = result['document']
    if result['kind'] == 'forecast_review':
        focus = doc.get('focus') or {}
        score = next((row for row in doc.get('focus_scores', []) if row['model'] == focus.get('reference')), {})
        if score.get('mae') is not None:
            return f"평균 오차 {score['mae']:.2f} µg/m³", f"같은 날짜 실제 관측 {score['n']:,}건과 비교"
    if result['kind']=='road_observation':
        return f"공개 관측 {result['metrics'][0]['value']}건", '같은 구간·방향에서 측정한 PM10'
    if result['kind']=='road_cleaning_study':
        count = len(result['tables']['도로별 청소 전후 측정'])
        return f'청소 전후 {count}구간', '이동측정 PM10 · 대조 구간 미확보'
    if result['kind']=='road_hourly_case':
        return '공개 시간 관측', '비교 측정소 6곳 · 대조 구간 미확인'
    if result['kind']=='exhaust_balance':
        if result['document']['source_snapshot']['sources']:
            return '평창 4계절 자료', '공표 관측·배출계수와 적용 범위'
        return '전후 물질수지', '같은 기준의 농도·유량·가동시간'
    months = (review or {}).get('observations', {}).get('monthly', [])
    recent = next((row for row in reversed(months) if row['pm25'] is not None), None)
    if recent:
        return f"과거 관측 {recent['pm25']:.1f} µg/m³", f"{recent['month']} · 유효 {recent['valid_days']}/{recent['expected_days']}일"
    if result['kind'] in ('incinerator_reference', 'industry_reference'):
        return '공개 사례 대조', '원문 수치와 계산 적용 범위'
    return '계산 기록 재현', '같은 입력으로 계산을 다시 대조'


def _health(result):
    if result['kind'] == 'regional_iam':
        metric = next((m for m in result['metrics'] if m.get('value') is not None), None)
        if metric:
            return f"{metric['value']:,.3g} {metric['unit']}".strip(), metric['label']
    stages = {stage['stage']: stage['status'] for stage in result.get('stages', [])}
    if stages.get('concentration') in ('partial', 'conditional_complete'):
        return '조건부 농도 영향', '노출·건강 계산의 적용 범위 확인'
    return '공개 대기·건강 사례', '이 사업의 농도·노출은 별도 근거 필요'


def summaries(result, state, review=None):
    inputs = sum(row.get('value') is not None for row in result.get('inputs', ()))
    notes = {
        'evidence': (f'입력·근거 {inputs}개' if inputs else '사용한 자료 확인', '조건, 출처와 가정'),
        'validation': _validation(result, review),
    }
    if result['kind'] not in ('voc', 'road_hourly_case', 'exhaust_balance'):
        notes.update(health=_health(result), outlook=_outlook(result, result_region(state)))
    return notes


def render(result, state, review=None):
    notes = summaries(result, state, review)
    with st.container(key='cw_sectors'):
        for key, title in DETAILS:
            if key not in notes:
                continue
            value, detail = notes[key]
            with st.container(key='cw_sector_'+key):
                st.button(title+' 상세 열기', key='cw_sector_open_'+key, on_click=open_view, args=(TARGET[key],),
                          kwargs={'from_sector': True}, width='stretch')
                st.html(f'<div class="cw-sector-copy"><span>{escape(title)}</span><strong>{escape(value)}</strong>'
                        f'<small>{escape(detail)}</small><span class="cw-sector-arrow" aria-hidden="true">↗</span></div>')
