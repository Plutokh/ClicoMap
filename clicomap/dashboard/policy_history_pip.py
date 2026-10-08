"""Closable past-policy companion panel; no causal effect or future prediction claim."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.policy_history import load_catalog, events_for_region, event_window, quality_checked_observations
from clicomap.data_access.history_replay import prepare_history
from clicomap.utils.file_revision import file_revision
from . import theme


@st.cache_data(max_entries=6, show_spinner=False)
def _load(observation_revision, weather_revision, region):
    if observation_revision[1] is None:
        return None
    daily = pd.read_parquet(observation_revision[0], filters=[('sgg_code', '==', region)])
    daily = quality_checked_observations(daily)
    weather = (pd.read_parquet(weather_revision[0], filters=[('sgg_code', '==', region)])
               if weather_revision[1] is not None else pd.DataFrame())
    if not weather.empty and 'quality_flag' in weather:
        fields = [f for f in ('wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c') if f in weather]
        weather.loc[~weather.quality_flag.isin(['reanalysis','asos_idw']), fields] = None
    return prepare_history(daily, weather, region)


def _close():
    st.session_state['history_pip_open'] = False


def render(draft, names):
    if draft.get('project_kind') != 'short_term':
        return
    if st.button('과거 저감조치·관측을 작은 창으로 보기', key='pw_policy_history_open'):
        st.session_state['history_pip_open'] = True
    if not st.session_state.get('history_pip_open'):
        return
    p = theme.palette()
    st.html(f'''<style>.st-key-policy_history_pip{{position:fixed;right:18px;bottom:18px;width:410px;max-height:72vh;overflow-y:auto;z-index:40;background:{p['surface']};color:{p['text']};border:1px solid {p['border']};box-shadow:0 8px 30px rgba(0,0,0,.22);padding:16px;border-radius:14px}}@media(max-width:900px){{.st-key-policy_history_pip{{position:relative;right:auto;bottom:auto;width:100%;max-height:none}}}}</style>''')
    with st.container(border=True, key='policy_history_pip'):
        a, b = st.columns([4, 1])
        a.markdown('**과거 조치와 관측**')
        b.button('닫기', on_click=_close, key='pw_policy_history_close')
        region = draft['region']
        st.caption(names.get(region, region) + ' · 현재 계획 지역의 과거 관측')
        try:
            catalog = load_catalog()
            events = events_for_region(catalog, region)
            if not events:
                st.info('이 지역에 연결한 검수 공고가 없습니다. 미시행을 뜻하지 않습니다.')
                st.caption(catalog['coverage_note'])
                return
            key = f'pw_history_event_{region}'
            selected = st.selectbox('살펴볼 실제 발령 사례', [e['id'] for e in events],
                format_func=lambda x: next(e['title'] for e in events if e['id'] == x), key=key)
            event = next(e for e in events if e['id'] == selected)
            st.caption(f'{event["date"]} {event["start_hour"]:02}:00~{event["end_hour"]:02}:00 · 발령 공고')
            with st.expander('실제 공고의 차량·사업장 시행 차이'):
                st.write(event['vehicle_note'])
                st.write(event['industry_note'])
                st.caption(event['scope_note'])
            paths = DataPaths.from_environment()
            obs = file_revision(paths.processed / 'pm25_sgg_daily.parquet')
            weather = file_revision(paths.processed / 'weather_sgg_daily.parquet')
            history = _load(obs, weather, region)
            if history is None or history['daily'].empty:
                st.info('관측 자료가 없어 농도 변화는 미산출입니다.')
            else:
                result = event_window(history, event)
                frame = result['window']
                fig = go.Figure(go.Scatter(x=frame.date, y=frame.pm25, name='관측 PM2.5', mode='lines+markers', connectgaps=False))
                day = pd.Timestamp(event['date'])
                fig.add_vrect(x0=day, x1=day+pd.Timedelta(days=1), fillcolor='#d97706', opacity=.18, line_width=0)
                fig.update_layout(height=230, margin=dict(l=8,r=8,t=12,b=8), yaxis_title='관측 PM2.5 (µg/m³)', showlegend=False)
                st.plotly_chart(theme.style_fig(fig), width='stretch', key='pw_history_pip_chart')
                st.dataframe(pd.DataFrame(result['summary']).rename(columns={'period':'기간','valid_days':'유효일','expected_days':'필요일','pm25_mean':'관측 평균 (µg/m³)'}), hide_index=True, width='stretch')
                diff = result['difference_after_minus_before']
                st.caption('직후−직전 관측 차이: ' + ('자료 부족' if diff is None else f'{diff:+.2f} µg/m³'))
                with st.expander('함께 변한 기상·결측 확인'):
                    fields = [f for f in ('wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c') if f in frame]
                    st.dataframe(frame[['date','pm25',*fields]], hide_index=True, width='stretch')
            st.caption('유효한 실제 관측만 표시하며 보간값은 제외합니다. 일평균 관측의 변화입니다. 기상·외부 유입·조치 선정의 영향을 분리하지 않아 정책 감축 효과로 해석할 수 없습니다. 공고의 6~21시 관측 평균도 아닙니다.')
            st.link_button('공식 시행 공고 확인', event['source_url'])
            with st.expander('자료 범위와 출처 기록'):
                st.caption(catalog['coverage_note'])
                st.caption('공고 원본 SHA256: ' + event['source_sha256'])
                st.caption(f'관측 파일 기록: {obs[1:]} · 기상 파일 기록: {weather[1:]}')
        except (OSError, ValueError, KeyError) as exc:
            st.info(f'과거 근거 자료를 확인할 수 없습니다: {exc}')
