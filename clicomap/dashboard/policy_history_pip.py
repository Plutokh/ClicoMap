"""Official cases and observational context in the shared evidence dialog."""
from .evidence_notes import caption as evidence_caption
import pandas as pd
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.policy_history import load_catalog, events_for_region, event_window, quality_checked_observations
from clicomap.data_access.history_replay import prepare_history
from clicomap.data_access.event_replay import quality_checked_weather
from clicomap.utils.file_revision import file_revision


@st.cache_data(max_entries=6, show_spinner=False)
def _load(observation_revision, weather_revision, region):
    if observation_revision[1] is None:
        return None
    daily = quality_checked_observations(pd.read_parquet(observation_revision[0], filters=[('sgg_code', '==', region)]))
    weather = (pd.read_parquet(weather_revision[0], filters=[('sgg_code', '==', region)])
               if weather_revision[1] is not None else pd.DataFrame())
    return prepare_history(daily, quality_checked_weather(weather), region)


def render_events(region, names=None):
    """Return the selected case so observation exploration starts on the same date."""
    try:
        catalog = load_catalog()
        events = sorted(events_for_region(catalog, region), key=lambda e: e['date'], reverse=True)
        if not events:
            st.info('이 지역에 연결한 검수 공고가 없습니다. 미시행을 뜻하지 않습니다.')
            evidence_caption('전체 관측 탭에서 농도와 기상을 살펴볼 수 있습니다.')
            with st.expander('공고 자료의 범위'):
                evidence_caption(catalog['coverage_note'])
            return None
        paths = DataPaths.from_environment()
        obs = file_revision(paths.processed / 'pm25_sgg_daily.parquet')
        weather = file_revision(paths.processed / 'weather_sgg_daily.parquet')
        history = _load(obs, weather, region)
        key = f'pw_history_event_{region}'
        options = [e['id'] for e in events]
        if st.session_state.get(key) not in options:
            usable = [e for e in events if history is not None and
                      event_window(history, e)['difference_after_minus_before'] is not None]
            st.session_state[key] = (usable or events)[0]['id']
        choice, source = st.columns([4, 1], vertical_alignment='bottom')
        with choice:
            selected = st.selectbox('살펴볼 실제 발령 사례', options,
                format_func=lambda x: next(e['title'] for e in events if e['id'] == x), key=key)
        event = next(e for e in events if e['id'] == selected)
        with source:
            st.link_button('공식 공고', event['source_url'])
        evidence_caption(f'{event["date"]} {event["start_hour"]:02}:00~{event["end_hour"]:02}:00 시행 공고 · '
                   '아래는 24시간 관측 일평균 · 정책 인과효과 미산출')
        from .history_playback import render as render_playback
        render_playback(region, event)
        with st.expander('전후 3일 관측 요약·기상·자료 공백'):
            if history is None or history['daily'].empty:
                st.info('관측 자료가 없어 농도 변화는 미산출입니다.')
            else:
                result = event_window(history, event)
                summary = pd.DataFrame(result['summary']).rename(columns={
                    'period':'기간', 'valid_days':'유효일', 'expected_days':'필요일', 'pm25_mean':'관측 평균 (µg/m³)'})
                st.dataframe(summary, hide_index=True, width='stretch',
                    column_config={'관측 평균 (µg/m³)':st.column_config.NumberColumn(format='%.1f')})
                difference = result['difference_after_minus_before']
                evidence_caption('직후−직전 관측 차이: ' + ('자료 부족' if difference is None else f'{difference:+.1f} µg/m³'))
                frame = result['window']
                fields = [f for f in ('wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c') if f in frame]
                st.dataframe(frame[['date','pm25',*fields]].rename(columns={
                    'date':'날짜', 'pm25':'PM2.5 (µg/m³)', 'wind_speed_mean_ms':'풍속 (m/s)',
                    'pblh_m':'대기 혼합 높이 (m)', 'precipitation_mm':'강수량 (mm/일)',
                    'temperature_2m_c':'기온 (°C)'}), hide_index=True, width='stretch')
            evidence_caption('기상·외부 유입·조치 선정의 영향을 분리하지 않아 정책 감축 효과로 해석할 수 없습니다. 공고의 6~21시 관측 평균도 아닙니다.')
        with st.expander('공고 시행 범위·이행 정보·원본 기록'):
            st.write(event['vehicle_note'])
            st.write(event['industry_note'])
            evidence_caption(event['scope_note'])
            evidence_caption(catalog['coverage_note'])
            evidence_caption('공고 원본 SHA256: ' + event['source_sha256'])
        return event
    except (OSError, ValueError, KeyError) as exc:
        st.info(f'과거 근거 자료를 확인할 수 없습니다: {exc}')
        return None
