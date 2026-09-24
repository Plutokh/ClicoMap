"""
에어코리아 OpenAPI 클라이언트

사용 API (일일 500회 제한):
  getCtprvnRltmMesureDnsty  : 시도별 실시간 측정정보 (17 calls/refresh, 1시간 캐시)
  getMinuDustFrcstDspth     : 대기질 예보통보 조회   (1 call/refresh, 6시간 캐시)
  getMinuDustWeekFrcstDspth : 초미세먼지 주간예보    (1 call/refresh, 6시간 캐시)
  getMsrstnAcctoRltmMesureDnsty : 측정소별 실시간    (필요 시)

API 키 설정 방법:
  1. .streamlit/secrets.toml 에:
       AIRKOREA_API_KEY = "발급받은_인코딩키"
  2. 또는 환경변수:
       set AIRKOREA_API_KEY=발급받은_인코딩키
"""

import os
from pathlib import Path
import tomllib
import urllib.parse
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

BASE_URL = "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc"

SIDO_LIST = [
    "서울", "부산", "대구", "인천", "광주", "대전", "울산",
    "세종", "경기", "강원", "충북", "충남", "전북", "전남",
    "경북", "경남", "제주",
]

# 시도별 실측 평균 PM2.5 → sgg 보정에 사용
SIDO_SHORT = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구",
    "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
    "울산광역시": "울산", "세종특별자치시": "세종", "세종시": "세종",
    "경기도": "경기", "강원도": "강원", "강원특별자치도": "강원",
    "충청북도": "충북", "충청남도": "충남",
    "전라북도": "전북", "전북특별자치도": "전북",
    "전라남도": "전남", "경상북도": "경북", "경상남도": "경남",
    "제주특별자치도": "제주",
}


LOCAL_SECRETS = Path(__file__).resolve().parents[2] / '.streamlit' / 'secrets.toml'


def _local_api_key():
    # New Streamlit versions also load script-directory secrets. Explicitly
    # prefer the documented project-root file over an obsolete nested file.
    try:
        value = tomllib.loads(LOCAL_SECRETS.read_text(encoding='utf-8-sig')).get('AIRKOREA_API_KEY', '')
        return value.strip() if isinstance(value, str) else ''
    except (OSError, ValueError):
        return ''


def get_api_key() -> str:
    """현재 세션 → 프로젝트 루트 파일 → Streamlit secrets → 환경변수."""
    key = ""
    try:
        key = st.session_state.get("airkorea_api_key", "")
    except Exception:
        pass
    if not key:
        key = _local_api_key()
    if not key:
        try:
            key = st.secrets.get("AIRKOREA_API_KEY", "")
        except Exception:
            pass
    if not key:
        key = os.environ.get("AIRKOREA_API_KEY", "")
    return urllib.parse.unquote(key.strip()) if isinstance(key, str) else ""


def is_api_configured() -> bool:
    """API 키 설정 여부."""
    return bool(get_api_key())


def _request(endpoint: str, extra_params: dict) -> list[dict]:
    """공통 API GET 요청. 실패 시 빈 리스트 반환."""
    key = get_api_key()
    if not key:
        return []
    params = {
        "serviceKey": key,
        "returnType": "json",
        "numOfRows": "200",
        "pageNo": "1",
    }
    params.update(extra_params)
    try:
        resp = requests.get(
            f"{BASE_URL}/{endpoint}",
            params=params,
            timeout=10,
        )
        resp.raise_for_status()
        body = resp.json().get("response", {}).get("body", {})
        items = body.get("items", [])
        return items if isinstance(items, list) else []
    except Exception:
        return []


# ─── 시도별 실시간 측정정보 ────────────────────────────────────────

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_sido_realtime(sido_name: str) -> pd.DataFrame:
    """
    시도별 실시간 PM2.5 조회 (1시간 캐시).
    Returns: DataFrame [stationName, sido, pm25Value, pm10Value, no2Value, dataTime]
    """
    items = _request("getCtprvnRltmMesureDnsty", {
        "sidoName": sido_name,
        "ver": "1.0",
    })
    if not items:
        return pd.DataFrame()
    df = pd.DataFrame(items)
    df["sido"] = sido_name
    return df


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_national_realtime() -> pd.DataFrame:
    """
    전국 시도별 실시간 PM2.5 집계 (17 API calls, 1시간 캐시).

    Returns:
        DataFrame [stationName, sido, pm25_num, dataTime]
        빈 DataFrame: API 미설정 또는 오류
    """
    if not is_api_configured():
        return pd.DataFrame()

    frames = []
    for sido in SIDO_LIST:
        df = fetch_sido_realtime(sido)
        if not df.empty:
            frames.append(df)

    if not frames:
        return pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True)

    # PM2.5 값 숫자 변환 ("-" 또는 빈값 → NaN)
    pm_col = next((c for c in combined.columns if "pm25" in c.lower()), None)
    if pm_col is None:
        return pd.DataFrame()

    combined["pm25_num"] = pd.to_numeric(combined[pm_col], errors="coerce")
    return combined[combined["pm25_num"].notna()].copy()


def get_national_avg_pm25() -> float | None:
    """전국 실시간 평균 PM2.5. API 미설정이거나 오류면 None."""
    df = fetch_national_realtime()
    if df.empty or "pm25_num" not in df.columns:
        return None
    return round(float(df["pm25_num"].mean()), 1)


def get_sido_avg_pm25() -> dict[str, float]:
    """
    시도별 실시간 평균 PM2.5 dict.
    Returns: {"서울": 22.3, "경기": 24.1, ...}  (API 미설정 시 {})
    """
    df = fetch_national_realtime()
    if df.empty or "pm25_num" not in df.columns:
        return {}
    sido_col = next((c for c in ("sidoName", "sido") if c in df.columns), None)
    if sido_col is None:
        return {}
    return {
        SIDO_SHORT.get(k, k): v
        for k, v in df.groupby(sido_col)["pm25_num"].mean().round(1).items()
    }


# ─── PM2.5 예보 ────────────────────────────────────────────────────

@st.cache_data(ttl=21600, show_spinner=False)
def fetch_pm25_daily_forecast(today: str = datetime.now().strftime("%Y-%m-%d")) -> pd.DataFrame:
    """
    대기질 예보통보 조회 (6시간 캐시).
    today를 캐시 키에 포함시켜 날짜 변경 시 자동 갱신.
    """
    items = _request("getMinuDustFrcstDspth", {
        "searchDate": today,
        "informCode": "PM25",
        "numOfRows": "5",
    })
    return pd.DataFrame(items) if items else pd.DataFrame()


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_pm25_weekly_forecast() -> pd.DataFrame:
    """
    초미세먼지 주간예보 조회 (6시간 캐시).
    Returns: DataFrame with weekly forecast
    """
    items = _request("getMinuDustWeekFrcstDspth", {"numOfRows": "5"})
    return pd.DataFrame(items) if items else pd.DataFrame()


def get_forecast_summary() -> str | None:
    """
    오늘~내일 PM2.5 예보 요약 문자열.
    예: "오늘 수도권 나쁨, 내일 전국 보통"
    """
    df = fetch_pm25_daily_forecast()
    if df.empty or "informGrade" not in df.columns:
        return None
    # 가장 최근 예보
    latest = df.iloc[0]
    data_str = latest.get("informData", "")
    grade_str = latest.get("informGrade", "")
    if data_str and grade_str:
        return f"예보({data_str}): {grade_str[:60]}{'...' if len(grade_str) > 60 else ''}"
    return None


# ─── 측정소별 실시간 (필요 시 사용) ────────────────────────────────

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_station_realtime(station_name: str, data_term: str = "DAILY") -> pd.DataFrame:
    """
    특정 측정소 실시간 데이터 조회.

    Args:
        station_name: 측정소명 (e.g., "강남구")
        data_term: "DAILY" | "MONTH" | "3MONTH"
    """
    items = _request("getMsrstnAcctoRltmMesureDnsty", {
        "stationName": station_name,
        "dataTerm": data_term,
        "ver": "1.4",
    })
    return pd.DataFrame(items) if items else pd.DataFrame()
