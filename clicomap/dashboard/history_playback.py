"""Self-contained, synchronized daily replay inside the past-evidence dialog."""
from .evidence_notes import caption as evidence_caption
import json
from pathlib import Path
import geopandas as gpd
import pandas as pd
import streamlit as st

from clicomap.data_access.event_replay import nearby_regions, prepare_event_replay
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.replay_copollutants import load_copollutants, MANIFEST
from clicomap.data_access.replay_predictions import load_prediction_replay, DATA as PREDICTIONS, MANIFEST as PREDICTION_MANIFEST, REPOSITORY
from clicomap.data_access.replay_revision import load_event_revision, revisions as revision_dependencies
from clicomap.data_access.v4_replay import revisions as v4_dependencies
from clicomap.utils.file_revision import file_revision
from . import theme

TEMPLATE = Path(__file__).parent/'assets/history_playback.html'
EXTRA_EVENTS = Path(__file__).resolve().parents[2]/'data/policy_reliability/2026-10-13/events.json'


@st.cache_data(max_entries=8, show_spinner=False)
def _load(obs_revision, weather_revision, boundary_revision, context_revision, gas_revisions, prediction_revisions, revision_revisions, region, event_json,v4_dependencies=()):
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
    copollutants, gas_source, gas_status = None, None, ''
    try:
        copollutants, gas_source = load_copollutants(Path(obs_revision[0]).parents[1], codes,
                                                  day-pd.Timedelta(days=7), day+pd.Timedelta(days=7))
    except OSError:
        gas_status = '다른 오염물질 원장·출처 기록이 없어 해당 변수는 선택할 수 없습니다.'
    except (ValueError, KeyError):
        gas_status = '다른 오염물질의 출처·품질 기록을 확인하지 못해 해당 변수는 표시하지 않습니다.'
    predictions, prediction_source, prediction_status = None, None, ''
    try:
        predictions, prediction_source = load_prediction_replay(Path(obs_revision[0]).parents[1], codes,
            day-pd.Timedelta(days=7), day+pd.Timedelta(days=7))
    except OSError:
        prediction_status = '모델 추정 원장·출처 기록이 없어 실측만 표시합니다.'
    except (ValueError, KeyError):
        prediction_status = '모델 추정의 출처·시간 분리 기록을 확인하지 못해 실측만 표시합니다.'
    revisions, revision_source, revision_status = None, None, ''
    try:
        revisions, revision_source = load_event_revision(Path(obs_revision[0]).parents[1],codes,
            day-pd.Timedelta(days=7),day+pd.Timedelta(days=7))
    except OSError:
        revision_status = '보완 분석 원장이 없어 기존 모형과 실측을 표시합니다. 원장은 저장소의 데이터 준비 안내에서 복원할 수 있습니다.'
    except (ValueError,KeyError):
        revision_status = '보완 분석의 출처·시간 분리 기록을 확인하지 못해 기존 모형과 실측을 표시합니다.'
    v4_replay=None;v4_status=None
    if day.year>=2024:
        try:
            from clicomap.data_access.v4_replay import load_window
            v4_frame,v4_meta=load_window(Path(obs_revision[0]).parents[1],codes,day-pd.Timedelta(days=7),day+pd.Timedelta(days=7))
            if not v4_frame.empty:v4_replay=(v4_frame,v4_meta)
        except FileNotFoundError:
            v4_status = 'v4 재현 원장이 없습니다. 저장소의 데이터 준비 안내에서 복원할 수 있습니다.'
        except (OSError, ValueError, KeyError):
            v4_status = 'v4 출처·시간 분리 검증에 실패했습니다. 이전 모형 자료를 표시합니다.'
    payload,daily=prepare_event_replay(observed,weather,geo,region,event,context,copollutants=copollutants,predictions=predictions,revisions=revisions,v4_replay=v4_replay)
    if v4_replay:
        prediction_source=revision_source=v4_replay[1];payload['model_protocol']='v4_matched'
        prediction_source['ledger_sha256']=prediction_source['outputs']['predictions.parquet']['sha256']
    payload['v4_status']=v4_status
    payload['revision_source'],payload['revision_status'] = revision_source,revision_status
    payload['prediction_source'], payload['prediction_status'] = prediction_source, prediction_status
    payload['copollutant_source'], payload['copollutant_status'] = gas_source, gas_status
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
            file_revision(EXTRA_EVENTS),tuple(file_revision(p) for p in (
                paths.processed/'model_improvement/intraday_historic_lagged.parquet',
                paths.processed/'model_improvement/intraday_quality.json', MANIFEST)),
            tuple(file_revision(p) for p in (PREDICTIONS, PREDICTION_MANIFEST,
                REPOSITORY/'scripts/research/build_event_prediction_replay.py',
                REPOSITORY/'clicomap/research_validation/policy_reliability.py',
                REPOSITORY/'clicomap/research_validation/normal_context.py',
                REPOSITORY/'clicomap/data/static/emergency_events.json')),
            revision_dependencies(paths.data_root),
            region,json.dumps(event,ensure_ascii=False,sort_keys=True),
            v4_dependencies(paths.data_root))
        if result is None:
            st.info('관측·지역 경계 자료가 없어 동기 재생을 준비하지 못했습니다.')
            return
        payload,daily=result
        if payload.get('v4_status'):st.warning(payload['v4_status'])
        prediction_source, prediction_status = payload['prediction_source'], payload['prediction_status']
        html=playback_html(payload)
        q=payload['quality']
        summary, menu = st.columns([4, 1], vertical_alignment='center')
        summary.caption(f'{len(payload["regions"])}개 지역 × {len(payload["frames"])}일 · '
                        f'유효 농도 {q["observed_valid_days"]}/{q["expected_region_days"]}건 · '
                        f'기상 4종 {q["weather_valid_days"]}/{q["expected_region_days"]}건 · 결측 유지')
        with menu, st.popover('자료·출처·저장'):
            st.download_button('실측·모델 비교 재생 (HTML)', html,
                file_name=f'clicomap-history-{region}-{event["date"]}.html', mime='text/html', key='pw_history_movie_html')
            st.download_button('날짜별 관측·변수·모델 비교 (CSV)',daily.to_csv(index=False).encode('utf-8-sig'),
                file_name=f'clicomap-history-{region}-{event["date"]}.csv',mime='text/csv',key='pw_history_movie_csv')
            evidence_caption('기상 출처: '+(' / '.join(payload['weather_sources']) or '미확인·자료 없음'))
            evidence_caption('기상은 비보간·24시간·유효 품질조건만 표시합니다. 재분석 자료는 당시 실시간 예보와 구분합니다.')
            evidence_caption('CSV는 화면의 변수 선택과 관계없이 모든 변수·주변 지역을 포함합니다. NO₂·O₃는 ppb, CO는 ppm입니다.')
            if payload['copollutant_source']:
                evidence_caption('다른 오염물질: AirKorea 도시대기 · 해당 물질 18시간 이상 측정소의 일평균을 시군구 등가 평균. 물질별 참여 측정소는 다를 수 있습니다. 당시 실시간 이용 가능성을 검증한 자료는 아닙니다.')
                with st.expander('오염물질 관측일·품질·출처 해시'):
                    st.json(payload['copollutant_source'], expanded=False)
            else:
                evidence_caption(payload['copollutant_status'])
            if payload.get('model_protocol')=='v4_matched':
                evidence_caption('- 기준은 동결 v4 자체, 보완은 이전 개발연도에서 선택한 학습 구조입니다.\n\n'
                    '- 입력에 당일 확정 기상이 포함됩니다. 회고 재현이며 당시 발행한 하루 앞 예보가 아닙니다.\n\n'
                    '- 기준 범위는 과거 절대잔차, 보완 범위는 과거 조건별 잔차입니다. 같은 보정 방식끼리의 대조도 아래 표에서 제공합니다.\n\n'
                    '- 시차 입력 후보는 최종 채택하지 않았습니다. 고농도·급등일의 실제 범위 포함률은 90% 목표에 미달합니다.')
            elif prediction_source:
                evidence_caption('모델: 기존 정책 신뢰성 연구에서 평가연도 전에 선택한 지역별 하루 앞 추정 모형을 과거에 재현했습니다. 최종확정 관측·재분석을 사용하며 당시 실제 발행한 예보가 아닙니다.')
                evidence_caption('차이는 실측 − 모델입니다. 잔차에는 외부 요인·모델 오차가 함께 남으므로 정책효과로 해석하지 않습니다. 화면 변수 선택은 모델 입력을 바꾸지 않습니다.')
                with st.expander('모델 입력·연도별 시간 분리·출처 해시'):
                    evidence_caption('출처 JSON의 연도별 bias는 기존 연구의 모델 − 실측입니다. 이 재생 화면의 평균 차이는 실측 − 모델이며, 표시한 15일만 집계합니다.')
                    st.json(prediction_source, expanded=False)
            else:
                evidence_caption(prediction_status)
            if payload.get('revision_source') and payload.get('model_protocol')!='v4_matched':
                evidence_caption('보완 모형은 전날 시간대별 농도·가스·고정 주변 관측·시차 기상을 추가한 후보입니다. 지역별 평가연도 이전 상반기 오차로 기존 모형을 포함해 선택하고, 이후 하반기로 범위를 보정했습니다.')
                evidence_caption('개선 전후는 같은 날짜로 비교합니다. 이미 검토한 과거 자료의 재평가이며, 미사용 미래자료 검증·정책 인과효과 검증은 아닙니다.')
            elif not payload.get('revision_source'):
                evidence_caption(payload.get('revision_status','보완 분석 원장 미연결'))
            evidence_caption('풍향은 일평균 u/v 벡터로 계산합니다. 평균벡터가 0.1m/s 미만이면 방향을 표시하지 않으며, 무풍 판정은 아닙니다.')
            st.markdown('[풍향 계산 기준 · ECMWF](https://confluence.ecmwf.int/pages/viewpage.action?pageId=133262398)')
            evidence_caption('추가 회고 보도의 날짜는 별도 표시하며, 목록에 없다는 이유로 미시행이라고 판단하지 않습니다. 정책 인과효과·실시간 예보는 제공하지 않습니다.')
            with st.expander('원본 파일 식별 기록'):
                for source in payload['source_files']:
                    evidence_caption(f'{source["name"]} · 파일 크기 {source["bytes"]} · 수정기록 {source["modified_ns"]}')
        if hasattr(st, 'iframe'):
            st.iframe(html, height='content', tab_index=0)
        else:
            # requirements still permit Streamlit versions before st.iframe.
            from streamlit.components.v1 import html as embedded_html
            embedded_html(html,height=625,scrolling=True,tab_index=0)
        if payload.get('model_protocol')=='v4_matched':
            from .v4_revision import render_analysis
            render_analysis(region,payload['revision_source'],event['date'])
        elif payload.get('revision_source'):
            from .pm_revision import render_analysis
            render_analysis(region,payload['revision_source'],event['date'])
    except (OSError,ValueError,KeyError) as exc:
        st.info(f'관측·기상 동기 재생 자료를 확인할 수 없습니다: {exc}')
