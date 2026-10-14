"""Live observation card and local/session credential onboarding."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import unquote

import streamlit as st

from clicomap.utils.airkorea_api import get_api_key, SIDO_SHORT
from clicomap.utils.airkorea_current import (
    KST, ERRORS, fetch_city_observations, select_city_observation, baseline_from_observation,
)

STATS_PAGE = 'https://www.data.go.kr/data/15073855/openapi.do'
FORECAST_PAGE = 'https://www.data.go.kr/data/15073861/openapi.do'


@st.cache_data(ttl=600, max_entries=64, show_spinner=False)
def _fetch(sido, credential_id, _api_key):
    # Separate caches across credential changes without storing keys in results.
    return fetch_city_observations(sido, _api_key)


def _connect():
    key = unquote(st.session_state.get('airkorea_key_entry', '').strip())
    if key:
        st.session_state['airkorea_api_key'] = key
        st.session_state['airkorea_key_entry'] = ''
        st.session_state.pop('airkorea_live_observation', None)
        st.session_state.pop('airkorea_live_forecast', None)


def _use_saved_key():
    st.session_state.pop('airkorea_api_key', None)
    st.session_state['airkorea_key_entry'] = ''
    st.session_state.pop('airkorea_live_observation', None)
    st.session_state.pop('airkorea_live_forecast', None)


def render_setup():
    configured = bool(get_api_key())
    with st.expander('에어코리아 API 연결·인증키 발급 안내', expanded=not configured):
        st.write('**1. 활용신청 → 2. 인증키 복사 → 3. 아래에 연결**')
        st.link_button('현재 농도 API 무료 활용신청', STATS_PAGE)
        evidence_caption('신청할 서비스: 한국환경공단_에어코리아_대기오염통계 현황. '
                   '공공데이터포털에서 로그인·활용신청 후 마이페이지의 승인된 API 상세에서 일반 인증키를 복사하세요.')
        with st.form('airkorea_connect_form'):
            st.text_input('공공데이터포털 인증키', type='password', key='airkorea_key_entry',
                          help='일반 인증키 Decoding을 권장합니다. Encoding 키도 사용할 수 있습니다.')
            st.form_submit_button('이 세션에 연결', on_click=_connect)
        evidence_caption('키는 현재 브라우저 세션에서만 사용하며 계획 JSON·보고서·Git에 저장하지 않습니다. '
                   '브라우저 세션이 끝나면 다시 연결하세요.')
        if st.session_state.get('airkorea_api_key'):
            st.button('세션 키 해제 · 저장된 인증키 사용', key='airkorea_use_saved', on_click=_use_saved_key,
                      help='이 세션에서 입력한 키를 해제하고 secrets.toml 또는 환경변수의 키로 돌아갑니다.')
        if configured:
            evidence_caption('인증키가 등록되어 있습니다. 실제 승인 여부는 아래 조회 결과에서 확인합니다.')
        st.markdown('**계속 연결해 두려면** 프로젝트 루트의 `.streamlit/secrets.toml`에 아래 한 줄을 넣고 앱을 재시작하세요.')
        st.code('AIRKOREA_API_KEY = "발급받은_일반_인증키"', language='toml')
        evidence_caption('secrets.toml은 Git 추적에서 제외됩니다. 기존 파일이 있으면 다른 설정을 유지하고 이 항목만 추가하세요.')
        st.link_button('공식 예보도 함께 사용할 때: 대기오염정보 API 활용신청', FORECAST_PAGE)
        evidence_caption('현재 농도와 예보는 별도 서비스이므로 각각 활용승인이 필요합니다. 같은 인증키를 사용합니다.')


@st.fragment(run_every=60)
def _observation_card(region, sido, city):
    st.markdown('#### 최신 관측 농도')
    key = get_api_key()
    st.session_state['airkorea_live_observation'] = dict(
        region=region, sido=sido, city=city, status='missing_key',
        checked_at=datetime.now(KST).isoformat())
    if not key:
        st.info(ERRORS['missing_key'])
        return
    identity = sha256(key.encode()).hexdigest()
    if st.button('현재 농도 새로고침', key='airkorea_refresh'):
        _fetch.clear(sido, identity, _api_key=key)
    with st.spinner('선택 지역의 최신 관측을 확인하고 있습니다…'):
        result = _fetch(sido, identity, _api_key=key)
    now = datetime.now(KST)
    observation = (select_city_observation(result['items'], sido, city, now)
                   if result['status'] == 'ok' else {'status': result['status']})
    # Persist only the current attempt. A displayed last-success fallback must
    # never become a successful current observation in a new calculation.
    st.session_state['airkorea_live_observation'] = dict(
        observation, region=region, city=city, sido=sido, checked_at=now.isoformat())
    cache_id = (region, sido, city, identity)
    last = st.session_state.setdefault('airkorea_last_observations', {})
    fresh_result = observation['status'] == 'ok'
    if fresh_result:
        last[cache_id] = observation
    else:
        messages = {
            **ERRORS,
            'no_region': f'{sido} {city}에 대응하는 관측값이 없습니다. 다른 지역의 값으로 채우지 않습니다.',
            'invalid_time': '관측 시각을 확인할 수 없어 최신 농도로 사용할 수 없습니다.',
            'invalid_value': '최신 관측이 결측·점검 상태이거나 값이 유효하지 않습니다.',
        }
        st.warning(messages.get(observation['status'], ERRORS['response']))
        observation = last.get(cache_id)
        if observation is None:
            evidence_caption('자료가 없어도 대책 구성은 계속할 수 있습니다. 필요하면 아래에서 농도를 직접 기록하세요.')
            return
    stamp = datetime.fromisoformat(observation['observed_at'])
    stale = now - stamp >= timedelta(hours=3)
    title = 'PM2.5 · 마지막 성공 관측 (참고)' if not fresh_result else 'PM2.5 · 이전 관측 (지연)' if stale else 'PM2.5 · 최신 제공 관측'
    st.metric(title, f"{observation['pm25']:g} µg/m³")
    evidence_caption(f"{observation['sido']} {observation['scope']} · 시군구 평균 · 관측 {stamp:%Y-%m-%d %H:%M} KST")
    if observation['broader']:
        st.info(f"선택한 {city}의 구 단위 값이 없어 상위 지역인 {observation['scope']} 평균을 참고합니다.")
    if stale:
        st.warning('관측 시각이 3시간 이상 지났습니다. 현재 상황 판단에 사용하기 전에 갱신 상태를 확인해 주세요.')
    evidence_caption('출처: 한국환경공단 에어코리아 · 확정 전 실시간 관측자료 · API는 10분간 재사용하며 화면이 열려 있으면 자동 확인합니다.')
    if st.button('이 관측을 계획의 기준 농도로 기록', key='airkorea_record', disabled=stale or not fresh_result):
        st.session_state['airkorea_pending_baseline'] = baseline_from_observation(observation, region)
        st.rerun(scope='app')
    evidence_caption('최신 관측 화면은 자동으로 갱신됩니다. 계획에 기록한 값은 다시 기록하기 전까지 유지됩니다.')


def render_current_conditions(draft, geo):
    # Apply fragment actions before the baseline widgets are instantiated.
    pending = st.session_state.pop('airkorea_pending_baseline', None)
    if pending and pending['region'] == draft['region']:
        support = deepcopy(draft.get('decision_support', {'version': 1}))
        support['baseline'] = pending
        draft['decision_support'] = support
        st.session_state['pw_decision_support'] = deepcopy(support)
        for field in ('pm25', 'date', 'source'):
            st.session_state.pop(f'pw_ds_{field}_{draft["region"]}', None)
        st.success('관측 시각·출처와 함께 계획에 기록했습니다. 저장된 기준 농도에서 확인할 수 있습니다.')
    render_setup()
    selected = geo.loc[geo.sgg_code.eq(draft['region'])]
    if selected.empty:
        st.info('선택 지역을 확인할 수 없습니다.')
        return
    row = selected.iloc[0]
    sido = SIDO_SHORT.get(row.sido_name)
    if not sido:
        st.info('이 지역의 에어코리아 조회 범위를 확인할 수 없습니다.')
        return
    _observation_card(draft['region'], sido, row.sgg_short_name)
