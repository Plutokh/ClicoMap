"""Monthly plant-emission research results and guarded plan inputs."""
from __future__ import annotations
from .evidence_notes import caption as evidence_caption

from datetime import datetime
import json
import os
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from clicomap.emissions_forecast.data import load_inputs
from clicomap.emissions_forecast.service import DEFAULT_RUN, load_bundle, readiness, plan_preview
from clicomap.research_validation.operations import UNITS


def render():
    st.subheader('월 배출량 예측 · 연구 검토')
    evidence_caption('태안 호기별 NOx·SOx / 매월 1일 발행, 다음 달 총량 / 발전량 MWh, 배출량 톤')
    try:
        bundle = load_bundle(os.environ.get('CLICOMAP_FORECAST_RUN', str(DEFAULT_RUN)))
        x, p, _ = load_inputs()
    except (ValueError, OSError, KeyError, TypeError) as exc:
        st.warning('검증된 실험 결과를 먼저 생성해야 합니다.')
        st.code('python scripts/research/develop_emission_forecast.py --output tmp/forecast-development/2026-10-01-v2')
        evidence_caption(str(exc))
        return
    current = datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m')
    state = readiness(x, p, current)
    st.warning('현재 시점의 운영 예측은 보류 상태입니다. ' + ' · '.join(state['reasons']))
    evidence_caption(f"원본 보유 기간 {bundle['summary']['source']['actual_period']} · 공개 지연 4개월은 검증되지 않은 가정입니다.")
    comparisons = pd.DataFrame(bundle['summary']['comparisons'])
    labels = {'selected_forecast':'발전량까지 예측', 'actual_generation_diagnostic':'실제 발전량 입력 진단',
              'recent_generation_baseline':'최근 발전량 기준', 'uniform_mass_baseline':'균등 배출 기준'}
    table = comparisons[['pollutant','role','rows','wape_pct','bias_pct']].copy()
    table['role'] = table.role.map(labels)
    table.columns = ['물질','비교','평가 행','WAPE (%)','편향 (%)']
    st.markdown('**2024-01~2025-06 과거 진단**')
    st.dataframe(table, hide_index=True, width='stretch')
    evidence_caption('이미 열람한 기간의 진단입니다. 실제 발전량 입력 결과는 사전 예측 성능으로 해석할 수 없습니다. WAPE는 절대오차 합을 실제 배출량 합으로 나눈 값입니다.')
    with st.expander('사용 승인 조건과 미충족 항목'):
        st.write('프로젝트 제안 기준: 시범 WAPE ≤25%, 정식 ≤20%, 절대 편향 ≤5%, 두 기준모델 대비 MAE ≥15% 개선, 평가 가능 비율 ≥90%. 독립 검증·공개 시점·구간 검증도 필요합니다.')
        st.json(bundle['summary']['gates'])
    st.divider()
    st.markdown('**가정한 발전 계획으로 과거 월 배출량 계산**')
    research = st.checkbox('과거 시점의 연구용 계산 사용', key='ef_research')
    evidence_caption('실제 과거 계획의 존재를 확인하는 기능은 아닙니다. 정지·시동 배출량과 정책 인과효과는 지원하지 않습니다.')
    left, right = st.columns(2)
    issued = left.text_input('발행 월 (YYYY-MM)', value=current, key='ef_issued')
    unit = right.selectbox('태안 발전 호기', list(UNITS.values()), key='ef_unit')
    generation = left.number_input('가정한 다음 달 발전량 (MWh)', min_value=0., value=0., step=1000., key='ef_generation')
    plan_date = right.text_input('가정한 계획 수립일 (YYYY-MM-DD)', value=f'{current}-01', key='ef_plan_date')
    request = dict(issued=issued, unit=unit, generation_mwh=generation, plan_date=plan_date, research=research)
    fingerprint = json.dumps([request, bundle['manifest_sha256']], ensure_ascii=False, sort_keys=True)
    if st.button('입력 검토 및 계산', key='ef_calculate'):
        try:
            result = plan_preview(x, p, bundle, **request)
        except (ValueError, TypeError) as exc:
            result = dict(status='blocked', rows=[], reasons=[str(exc)])
        st.session_state['ef_snapshot'] = dict(fingerprint=fingerprint, result=result)
    snapshot = st.session_state.get('ef_snapshot')
    if not snapshot:
        return
    if snapshot['fingerprint'] != fingerprint:
        st.info('입력 또는 자료가 바뀌었습니다. 다시 계산하면 결과와 다운로드를 갱신합니다.')
        return
    result = snapshot['result']
    if result['status'] == 'blocked':
        st.error('계산 보류: ' + ' · '.join(result['reasons']))
        return
    st.info(f"{result['target_month']} 가정 계획의 조건부 계산 · 연구용 · 운영 미승인")
    display = pd.DataFrame(result['rows'])[['pollutant','estimated_t','lower_t','upper_t']]
    display.columns = ['물질','조건부 배출량 (톤)','구간 하한 (톤)','구간 상한 (톤)']
    st.dataframe(display, hide_index=True, width='stretch')
    for note in result['notes']:
        evidence_caption(note)
    st.download_button('계산 조건과 결과 JSON', json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
        file_name=f"taean-research-{result['target_month']}.json", mime='application/json', key='ef_download')
