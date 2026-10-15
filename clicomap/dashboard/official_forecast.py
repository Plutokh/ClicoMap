"""Selected-region official forecast context for short-term A/B planning."""
from .evidence_notes import caption as evidence_caption
from datetime import datetime, timedelta
from hashlib import sha256

import pandas as pd
import streamlit as st

from clicomap.planning.drafts import evaluation_window
from clicomap.utils.airkorea_api import get_api_key, SIDO_SHORT
from clicomap.utils.airkorea_forecast import (
    KST, ERRORS, fetch_daily_bulletins, forecast_areas, select_forecasts, period_coverage,
)


@st.cache_data(ttl=1800, max_entries=32, show_spinner=False)
def _fetch(day, credential_id, _api_key):
    # Excluding the raw key from Streamlit hashing keeps it out of cache metadata.
    result = fetch_daily_bulletins(day, _api_key)
    if result['status'] == 'empty':
        yesterday = (datetime.fromisoformat(day).date() - timedelta(days=1)).isoformat()
        result = fetch_daily_bulletins(yesterday, _api_key)
    return result


@st.fragment(run_every=300)
def _forecast_card(sido, city, start, end, region=None):
    st.markdown('#### 공식 PM2.5 예보와 대응기간')
    evidence_caption(f'{sido} {city} 선택 · 예보 권역: {" · ".join(forecast_areas(sido))} · 발표 시각은 한국시간(KST)')
    if len(forecast_areas(sido)) > 1:
        evidence_caption('이 시도는 공식 예보 권역이 나뉩니다. 두 권역을 함께 표시하므로 해당 지역의 권역을 확인해 주세요.')
    st.link_button('에어코리아 공식 예보 원문', 'https://www.airkorea.or.kr/web/dustForecast?pMENU_NO=113')
    key = get_api_key()
    context = dict(region=region, start=start, end=end, sido=sido,
                   areas=list(forecast_areas(sido)), checked_at=datetime.now(KST).isoformat(),
                   status='missing_key', items=[])
    st.session_state['airkorea_live_forecast'] = context
    if not key:
        st.info(ERRORS['missing_key'])
        return
    now = datetime.now(KST)
    today = now.date().isoformat()
    identity = sha256(key.encode()).hexdigest()
    if st.button('공식 예보 새로고침', key='official_forecast_refresh'):
        _fetch.clear(today, identity, _api_key=key)
    with st.spinner('선택 지역의 공식 예보를 확인하고 있습니다…'):
        result = _fetch(today, identity, _api_key=key)
    context.update(status=result['status'], checked_at=datetime.now(KST).isoformat())
    if result['status'] != 'ok':
        st.warning(ERRORS.get(result['status'], ERRORS['response']))
        return
    forecasts = select_forecasts(result['items'], sido, now)
    context['items'] = forecasts
    by_day = {item['date']: item for item in forecasts}
    statuses = {'no_grade': '지역 등급 미제공', 'invalid_time': '발표 시각 확인 필요',
                'conflict': '동일 발표 자료 불일치', 'stale': '이전 예보 · 24시간 이상 경과'}
    for offset, column in enumerate(st.columns(3)):
        day = (now.date() + timedelta(days=offset)).isoformat()
        item = by_day.get(day)
        with column:
            st.markdown(f'**{("오늘", "내일", "모레")[offset]} · {day}**')
            if item is None:
                st.write('예보 미제공')
                continue
            if item['status'] != 'ok':
                evidence_caption(statuses[item['status']])
            if item['status'] in ('ok', 'no_grade', 'stale'):
                for area, grade in item['grades'].items():
                    st.metric(f'{area} · 일평균 등급', grade or '미제공')
            if item['issued_at']:
                stamp = datetime.fromisoformat(item['issued_at'])
                evidence_caption(f'{stamp:%m-%d %H:%M} 발표 (KST)')
    coverage = period_coverage(forecasts, start, end)
    available = sum(row['available'] for row in coverage)
    st.write(f'**평가기간 {start} ~ {end} · 공식 예보 확인 {available}/{len(coverage)}일**')
    if available < len(coverage):
        st.info('예보가 없는 날짜까지 대책을 설정할 수 있습니다. 해당 날짜의 농도 전망은 미제공이며, 최신 발표 후 다시 확인하세요.')
    with st.expander('평가기간의 날짜별 예보 확인', expanded=False):
        st.dataframe(pd.DataFrame([{'평가일': row['date'],
            '공식 예보': '제공' if row['available'] else '미제공 또는 확인 필요'} for row in coverage]),
            hide_index=True, width='stretch')
    with st.expander('예보 요인·개황 원문', expanded=False):
        for item in forecasts:
            if item['status'] not in ('ok', 'no_grade', 'stale'):
                continue
            stamp = datetime.fromisoformat(item['issued_at'])
            st.markdown(f'**{item["date"]} 대상 · {stamp:%m-%d %H:%M} 발표**')
            st.text(item['overall'] or '예보 개황 미제공')
            st.text(item['cause'] or '예보 요인 미제공')
        evidence_caption('발표문 원문은 전국 상황을 포함합니다. 선택 지역만의 원인 기여도 분석은 아닙니다.')
    evidence_caption('출처: 한국환경공단 에어코리아 · 30분간 재사용하며 열린 화면에서 자동 확인합니다. '
               '비교하기·다시 계산을 누르면 이 관측·예보를 계산 기록에 고정하고 계획 파일과 보고서에 함께 저장합니다.')
    st.info('공식 예보는 A/B 대책을 반영해 다시 계산한 농도가 아닙니다. 아래에서 같은 기간의 배출 저감량과 직접비용을 비교하세요.')


def render_official_forecast(draft, geo):
    selected = geo.loc[geo.sgg_code.eq(draft['region'])]
    if selected.empty:
        return
    row = selected.iloc[0]
    sido = SIDO_SHORT.get(row.sido_name)
    if not sido:
        st.info('선택 지역의 공식 예보 권역을 확인할 수 없습니다.')
        return
    start, end = evaluation_window(draft)
    _forecast_card(sido, row.sgg_short_name, start, end, draft['region'])
