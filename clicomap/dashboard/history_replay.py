"""A floating observed-history panel for inspecting periodicity and high days."""
from .evidence_notes import caption as evidence_caption
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.history_replay import prepare_history
from clicomap.data_access.policy_history import quality_checked_observations
from clicomap.data_access.event_replay import quality_checked_weather
from clicomap.data_access.decision_context import WEATHER_FACTORS
from clicomap.utils.file_revision import file_revision
from . import theme

UNITS = {'wind_speed_mean_ms': 'm/s', 'pblh_m': 'm', 'precipitation_mm': 'mm', 'temperature_2m_c': '°C'}


@st.cache_data(max_entries=6, show_spinner=False)
def _load(observation_revision, weather_revision, region):
    if observation_revision[1] is None:
        return None
    daily = quality_checked_observations(pd.read_parquet(observation_revision[0], filters=[('sgg_code', '==', region)]))
    weather = (pd.read_parquet(weather_revision[0],
        filters=[('sgg_code', '==', region)]) if weather_revision[1] is not None else pd.DataFrame())
    weather = quality_checked_weather(weather)
    return prepare_history(daily, weather, region)


def _observations(region, event=None):
    paths = DataPaths.from_environment()
    observation_revision = file_revision(paths.processed / 'pm25_sgg_daily.parquet')
    weather_revision = file_revision(paths.processed / 'weather_sgg_daily.parquet')
    try:
        history = _load(observation_revision, weather_revision, region)
    except (OSError, ValueError, KeyError) as exc:
        st.info(f'과거 자료를 확인할 수 없습니다: {exc}')
        return
    if history is None or history['daily'].empty or history['daily'].pm25.notna().sum() == 0:
        st.info('이 지역의 과거 관측 자료가 없습니다.')
        return
    daily = history['daily']
    valid = daily.loc[daily.pm25.notna()]
    evidence_caption(f'보유 관측 {daily.date.min():%Y-%m-%d}~{daily.date.max():%Y-%m-%d} · '
               'AirKorea 관측 일평균 PM2.5와 같은 날짜의 기상 자료')
    minimum, maximum = daily.date.min().date(), daily.date.max().date()
    event_day = pd.Timestamp(event['date']).date() if event else None
    key, context_key = f'pw_replay_day_{region}', f'_pw_replay_case_{region}'
    context = event['id'] if event else None
    if key not in st.session_state or st.session_state.get(context_key) != context:
        st.session_state[key] = min(max(event_day, minimum), maximum) if event_day else valid.date.iloc[-1].date()
    elif st.session_state[key] is not None and not minimum <= st.session_state[key] <= maximum:
        st.session_state[key] = min(max(st.session_state[key], minimum), maximum)
    st.session_state[context_key] = context
    day_input, back = st.columns([3, 1])
    if event_day:
        evidence_caption(f'선택한 사례의 시행일: {event_day:%Y-%m-%d} · 자유롭게 다른 날짜도 살펴볼 수 있습니다.')
        with back:
            if st.button('시행일로 돌아가기', key=f'pw_replay_event_day_{region}', disabled=not minimum <= event_day <= maximum):
                st.session_state[key] = event_day
    with day_input:
        selected = st.date_input('살펴볼 과거 날짜', min_value=minimum, max_value=maximum, key=key)
    if selected is None:
        st.info('살펴볼 날짜를 입력해 주세요. 보유 관측 범위 안에서 선택할 수 있습니다.')
        return
    field_options = [f for f in WEATHER_FACTORS if f in daily and daily[f].notna().any()]
    field = st.selectbox('농도와 함께 볼 기상 변수', field_options,
        format_func=lambda f: f'{WEATHER_FACTORS[f]} ({UNITS[f]})', key=f'pw_replay_weather_{region}') if field_options else None
    day = pd.Timestamp(selected)
    window = daily.loc[daily.date.between(day-pd.Timedelta(days=30), day+pd.Timedelta(days=7))]
    fig = make_subplots(specs=[[{'secondary_y': True}]])
    fig.add_trace(go.Scatter(x=window.date, y=window.pm25, name='관측 PM2.5', mode='lines+markers', connectgaps=False), secondary_y=False)
    fig.update_yaxes(title_text='관측 PM2.5 (µg/m³)', secondary_y=False)
    if field:
        fig.add_trace(go.Scatter(x=window.date, y=window[field], name=WEATHER_FACTORS[field], connectgaps=False), secondary_y=True)
        fig.update_yaxes(title_text=f'{WEATHER_FACTORS[field]} ({UNITS[field]})', secondary_y=True)
    fig.add_vline(x=day.value/1e6, line_dash='dot')
    st.plotly_chart(theme.style_fig(fig), width='stretch')
    row = daily.loc[daily.date.eq(day)].iloc[0]
    st.write(f'선택일 관측 PM2.5: {row.pm25:.2f} µg/m³' if pd.notna(row.pm25) else '선택일 관측 PM2.5: 자료 없음')
    if pd.notna(row.high_day):
        st.info('같은 달의 관측 분포에서 상대적으로 높은 날입니다. 당시 기상·배출·외부 유입을 추가 확인하세요.' if row.high_day
                else '같은 달의 관측 분포에서 높은 날 기준을 넘지 않았습니다.')
    else:
        evidence_caption('선택일 결측 또는 같은 달의 유효일 30일 미만으로 높은 날 판단을 보류합니다.')
    evidence_caption('높은 날 기준: 같은 달의 보유 관측 Q3 + 1.5×IQR. 탐색용 기준이며 측정 오류나 발생 원인을 뜻하지 않습니다.')
    if field_options:
        comparisons = []
        for f in field_options:
            median = daily.loc[daily.month.eq(day.month), f].median()
            comparisons.append({'기상 변수': f'{WEATHER_FACTORS[f]} ({UNITS[f]})', '선택일': row[f], '같은 달 보유자료 중앙값': median})
        st.dataframe(pd.DataFrame(comparisons), hide_index=True, width='stretch')
    with st.expander('월·요일별 관측 패턴과 자료량'):
        st.dataframe(history['monthly'].rename(columns={'month': '월', 'pm25': '관측 평균 (µg/m³)', 'valid_days': '유효일', 'expected_days': '달력 일수'}), hide_index=True)
        weekday = history['weekday'].copy()
        weekday['weekday'] = weekday.weekday.map(dict(enumerate(['월','화','수','목','금','토','일'])))
        st.dataframe(weekday.rename(columns={'weekday': '요일', 'pm25': '관측 평균 (µg/m³)', 'valid_days': '유효일', 'expected_days': '달력 일수'}), hide_index=True)
        evidence_caption('보유기간의 기술 통계입니다. 장기 추세·계절·요일의 원인 효과를 분리하지 않았으며 자료량 차이를 함께 확인하세요.')
    evidence_caption('예측 모델을 이 관측에 피팅하거나 독립 평가하지 않았습니다. 같은 날의 X/Y를 나란히 보여주는 탐색 화면이며 원인 기여도·정책 효과·모델 우수성의 증거로 사용하지 않습니다.')
    with st.expander('관측·기상 자료의 원본 기록'):
        evidence_caption(f'관측 파일 기록: {observation_revision[1:]} · 기상 파일 기록: {weather_revision[1:]}')


def _close():
    st.session_state['_past_evidence_open'] = False


@st.dialog('과거 근거 살펴보기', width='large', on_dismiss=_close)
def _dialog(region, names=None, project_kind='short_term'):
    if project_kind=='long_term':
        from .long_term_history import render as render_long_history
        render_long_history(region,names)
    else:
        evidence_caption((names or {}).get(region, region))
        policies, observations, dynamics = st.tabs(['시행 전후', '전체 관측', '관계·검증'],
            key='pw_short_history_tab',on_change='rerun')
        event=st.session_state.get('_pw_short_history_event_'+region)
        with policies:
            from .policy_history_pip import render_events
            event = render_events(region, names)
            if event:st.session_state['_pw_short_history_event_'+region]=event
        with observations:
            _observations(region, event)
        if dynamics.open:
            with dynamics:
                from .input_dynamics import render as render_dynamics
                render_dynamics(region)
    if st.button('과거 근거 닫기', key='pw_past_evidence_close'):
        _close()
        # Dialog widgets rerun only their fragment. Closing needs the whole app
        # to stop invoking this dialog; changing the flag alone leaves it visible.
        st.rerun(scope='app')


def open_panel():
    st.session_state['_past_evidence_open'] = True


def render(region, names=None, project_kind='short_term'):
    help_text=('연도별 보급·시설 지원 실적과 실제 지출, 농도·기상 맥락을 확인합니다.' if project_kind=='long_term'
        else '실제 시행 사례의 농도·기상·주변 관측과 분석 근거를 함께 확인합니다.')
    if st.button('과거 근거 살펴보기', key='pw_history_replay_open', help=help_text):
        st.session_state['_past_evidence_open'] = True
    if st.session_state.get('_past_evidence_open'):
        _dialog(region, names,project_kind)
