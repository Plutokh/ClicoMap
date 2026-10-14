"""Self-contained, synchronized daily replay inside the past-evidence dialog."""
import json
from pathlib import Path
import geopandas as gpd
import pandas as pd
import streamlit as st

from clicomap.data_access.event_replay import nearby_regions, prepare_event_replay
from clicomap.data_access.paths import DataPaths
from clicomap.utils.file_revision import file_revision
from . import theme

TEMPLATE = Path(__file__).parent/'assets/history_playback.html'
EXTRA_EVENTS = Path(__file__).resolve().parents[2]/'data/policy_reliability/2026-10-13/events.json'


@st.cache_data(max_entries=8, show_spinner=False)
def _load(obs_revision, weather_revision, boundary_revision, context_revision, region, event_json):
    if obs_revision[1] is None or boundary_revision[1] is None:
        return None
    event=json.loads(event_json)
    geo=gpd.read_file(boundary_revision[0])
    codes=nearby_regions(geo,region).sgg_code.tolist()
    day=pd.Timestamp(event['date'])
    filters=[('sgg_code','in',codes),('date','>=',day-pd.Timedelta(days=7)),('date','<=',day+pd.Timedelta(days=7))]
    observed=pd.read_parquet(obs_revision[0],filters=filters)
    weather=pd.read_parquet(weather_revision[0],filters=filters) if weather_revision[1] is not None else pd.DataFrame()
    context=json.loads(Path(context_revision[0]).read_text(encoding='utf-8'))['events'] if context_revision[1] is not None else []
    payload,daily=prepare_event_replay(observed,weather,geo,region,event,context)
    payload['source_files']=[dict(name=Path(r[0]).name,bytes=r[1],modified_ns=r[2] if len(r)>2 else None)
        for r in (obs_revision,weather_revision,boundary_revision)]
    return payload,daily


def playback_html(payload, palette=None):
    colors=palette or theme.palette()
    css=';'.join(f'--{key}:{colors[value]}' for key,value in [('surface','surface'),('text','text'),
        ('muted','text_muted'),('border','border'),('accent','accent'),('alt','surface_alt')])
    css+=';--onaccent:'+('#08141e' if colors.get('plotly_template')=='plotly_dark' else '#ffffff')
    # A JSON script block must not be terminable by region/source text.
    data=json.dumps(payload,ensure_ascii=False,allow_nan=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    return TEMPLATE.read_text(encoding='utf-8-sig').replace('__THEME__',css).replace('__PAYLOAD__',data)


def render(region,event):
    paths=DataPaths.from_environment()
    try:
        result=_load(file_revision(paths.processed/'pm25_sgg_daily.parquet'),
            file_revision(paths.processed/'weather_sgg_daily.parquet'),file_revision(paths.boundary),
            file_revision(EXTRA_EVENTS),region,json.dumps(event,ensure_ascii=False,sort_keys=True))
        if result is None:
            st.info('관측·지역 경계 자료가 없어 동기 재생을 준비하지 못했습니다.')
            return
        payload,daily=result
        html=playback_html(payload)
        q=payload['quality']
        summary, menu = st.columns([4, 1], vertical_alignment='center')
        summary.caption(f'{len(payload["regions"])}개 지역 × {len(payload["frames"])}일 · '
                        f'유효 농도 {q["observed_valid_days"]}/{q["expected_region_days"]}건 · '
                        f'기상 4종 {q["weather_valid_days"]}/{q["expected_region_days"]}건 · 결측 유지')
        with menu, st.popover('자료·출처·저장'):
            st.download_button('관측 재생 화면 (HTML)', html,
                file_name=f'clicomap-history-{region}-{event["date"]}.html', mime='text/html', key='pw_history_movie_html')
            st.download_button('날짜별 관측·기상 (CSV)',daily.to_csv(index=False).encode('utf-8-sig'),
                file_name=f'clicomap-history-{region}-{event["date"]}.csv',mime='text/csv',key='pw_history_movie_csv')
            st.caption('기상 출처: '+(' / '.join(payload['weather_sources']) or '미확인·자료 없음'))
            st.caption('기상은 비보간·24시간·유효 품질조건만 표시합니다. 재분석 자료는 당시 실시간 예보와 구분합니다.')
            st.caption('풍향은 일평균 u/v 벡터로 계산합니다. 평균벡터가 0.1m/s 미만이면 방향을 표시하지 않으며, 무풍 판정은 아닙니다.')
            st.markdown('[풍향 계산 기준 · ECMWF](https://confluence.ecmwf.int/pages/viewpage.action?pageId=133262398)')
            st.caption('추가 회고 보도의 날짜는 별도 표시하며, 목록에 없다는 이유로 미시행이라고 판단하지 않습니다. 정책 인과효과·새 예측은 제공하지 않습니다.')
            with st.expander('원본 파일 식별 기록'):
                for source in payload['source_files']:
                    st.caption(f'{source["name"]} · 파일 크기 {source["bytes"]} · 수정기록 {source["modified_ns"]}')
        if hasattr(st, 'iframe'):
            st.iframe(html, height='content', tab_index=0)
        else:
            # requirements still permit Streamlit versions before st.iframe.
            from streamlit.components.v1 import html as embedded_html
            embedded_html(html,height=625,scrolling=True,tab_index=0)
    except (OSError,ValueError,KeyError) as exc:
        st.info(f'관측·기상 동기 재생 자료를 확인할 수 없습니다: {exc}')
