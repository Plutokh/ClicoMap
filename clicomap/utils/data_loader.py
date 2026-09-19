"""데이터 로딩 + 캐싱 유틸리티."""

from pathlib import Path

import geopandas as gpd
import pandas as pd
import streamlit as st
import yaml
from .file_revision import file_revision as _file_revision

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"

_HISTORICAL_PARQUET = DATA_DIR / "historical" / "pm25_sgg_2015_2024.parquet"
_CAPSS_PARQUET = DATA_DIR / "capss" / "emissions_sgg_2023.parquet"
_DAILY_OBSERVED = DATA_DIR / "processed" / "pm25_sgg_daily.parquet"
_ANNUAL_METHOD = 'available_observation_days_v1'


def load_sgg_geojson() -> gpd.GeoDataFrame:
    """시군구 GeoJSON 로딩."""
    return _load_sgg_geojson(_file_revision(DATA_DIR / 'static' / 'sgg.geojson'))


@st.cache_data(max_entries=2, show_spinner=False)
def _load_sgg_geojson(revision):
    return gpd.read_file(revision[0])


def aggregate_observed_annual(daily, geo):
    """Average available valid days, retaining coverage and regions with no observations."""
    daily = daily.copy()
    daily['date'] = pd.to_datetime(daily.date)
    if daily.date.isna().any():
        raise ValueError('Observation dates must be present')
    daily['pm25'] = pd.to_numeric(daily.pm25, errors='coerce').replace([float('inf'), -float('inf')], float('nan'))
    daily.loc[daily.pm25 < 0, 'pm25'] = float('nan')
    daily['sgg_code'] = daily.sgg_code.astype(str).str.strip().str.replace(r'\.0$', '', regex=True).str.zfill(5)
    if daily.duplicated(['sgg_code', 'date']).any():
        raise ValueError('Duplicate region/day observations cannot be counted as extra valid days')
    daily['year'] = daily.date.dt.year
    annual = daily.groupby(['sgg_code', 'year']).agg(
        pm25=('pm25', 'mean'), valid_days=('pm25', 'count'), total_days=('date', 'count')).reset_index()
    years = sorted(daily.year.dropna().astype(int).unique())
    full = pd.MultiIndex.from_product([geo.sgg_code.astype(str), years], names=['sgg_code', 'year']).to_frame(index=False)
    annual = full.merge(annual, on=['sgg_code', 'year'], how='left', validate='one_to_one')
    annual[['valid_days', 'total_days']] = annual[['valid_days', 'total_days']].fillna(0).astype(int)
    annual['expected_days'] = annual.year.map({year: 366 if pd.Timestamp(int(year), 12, 31).is_leap_year else 365
                                             for year in years})
    annual['coverage'] = annual.valid_days / annual.expected_days
    annual['is_real'] = annual.pm25.notna()
    annual['data_source'] = 'observed_daily'
    annual['value_status'] = '관측 연평균'
    partial = annual.valid_days.gt(0) & annual.coverage.lt(.75)
    annual.loc[partial, 'value_status'] = [
        f'관측 연평균 · 유효일 75% 미만 ({days}/{expected}일, {coverage:.1%})'
        for days, expected, coverage in annual.loc[partial, ['valid_days', 'expected_days', 'coverage']].itertuples(index=False, name=None)]
    annual.loc[annual.valid_days.eq(0), 'value_status'] = '관측값 없음'
    labels = geo[['sgg_code', 'sido_name', 'sgg_short_name']].copy()
    labels['sgg_name'] = labels.sido_name + ' ' + labels.sgg_short_name
    labels['sido'] = labels.sido_name
    return annual.merge(labels[['sgg_code', 'sgg_name', 'sido']], on='sgg_code', validate='many_to_one')


def load_pm25_historical() -> pd.DataFrame:
    return _load_pm25_historical(_file_revision(_DAILY_OBSERVED), _file_revision(_HISTORICAL_PARQUET),
                                _file_revision(DATA_DIR / 'static' / 'sgg.geojson'), _ANNUAL_METHOD)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _load_pm25_historical(daily_revision, legacy_revision, boundary_revision, annual_method) -> pd.DataFrame:
    """
    PM2.5 historical 데이터. 유효 관측일 평균을 사용하며 75% 미만도 표시한다.
    annual_method는 집계 방식 변경 시 기존 캐시를 갱신하는 키다.

    우선순위:
      1. data/processed/pm25_sgg_daily.parquet (관측만, 결측 유지)
      2. data/historical/pm25_sgg_2015_2024.parquet (실측 + 보정 Mock)
      3. Mock 생성 (parquet 없을 때)

    Columns: sgg_code, sgg_name, sido, year, pm25, is_real(optional)
    """
    if _DAILY_OBSERVED.exists():
        daily = pd.read_parquet(_DAILY_OBSERVED, columns=['sgg_code', 'date', 'pm25'])
        return aggregate_observed_annual(daily, load_sgg_geojson())
    if _HISTORICAL_PARQUET.exists():
        return pd.read_parquet(_HISTORICAL_PARQUET)
    from clicomap.mock.variable_values import generate_pm25_historical
    return generate_pm25_historical()


def load_bau_prediction() -> pd.DataFrame:
    """BAU 예측 (2025–2030). 항상 Mock (실모델 미확보)."""
    hist = load_pm25_historical()
    baseline_2024 = hist[hist["year"] == 2024].copy()
    return _bau_from_baseline(baseline_2024)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _bau_from_baseline(baseline):
    from clicomap.mock.variable_values import generate_bau_prediction
    return generate_bau_prediction(baseline_2024=baseline)


@st.cache_data(ttl=24 * 3600)
def load_capss_emissions() -> pd.DataFrame | None:
    """시군구별 CAPSS 2023 실측 배출량 (NOx·SOx·NH3·PM2.5). 없으면 None.

    Columns: sgg_code, sgg_name, nox_emission, sox_emission, nh3_emission, pm25_emission
    빌드: python utils/build_capss.py
    """
    if _CAPSS_PARQUET.exists():
        return pd.read_parquet(_CAPSS_PARQUET)
    return None


@st.cache_data(ttl=24 * 3600)
def load_variable_values() -> pd.DataFrame:
    """시군구별 변수 현재값 (11개 변수). 배출 3종은 CAPSS 실측, 나머지는 Mock."""
    from clicomap.mock.variable_values import generate_variable_values
    return generate_variable_values()


@st.cache_data(ttl=24 * 3600)
def load_thresholds() -> dict:
    """PM2.5 기준선 (WHO, 한국)."""
    with open(CONFIG_DIR / "thresholds.yaml", "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


@st.cache_data(ttl=24 * 3600)
def load_shap_values() -> pd.DataFrame:
    """SHAP 값 (Mock)."""
    from clicomap.mock.model_outputs import generate_shap_values
    return generate_shap_values()


@st.cache_data(ttl=24 * 3600)
def load_meta_weights() -> pd.DataFrame:
    """메타가중치 (Mock)."""
    from clicomap.mock.model_outputs import generate_meta_weights
    return generate_meta_weights()


@st.cache_data(ttl=24 * 3600)
def load_model_metrics() -> pd.DataFrame:
    """5개 모델 성능 메트릭 (Mock)."""
    from clicomap.mock.model_outputs import generate_model_metrics
    return generate_model_metrics()


@st.cache_data(ttl=24 * 3600)
def load_validation_results() -> dict:
    """검증 가설 1·2·3 결과 (Mock)."""
    from clicomap.mock.model_outputs import get_validation_results
    return get_validation_results()


@st.cache_data(ttl=24 * 3600)
def load_vif_results() -> pd.DataFrame:
    """VIF 다중공선성 진단 (Mock)."""
    from clicomap.mock.model_outputs import get_vif_results
    return get_vif_results()


# ─── 실시간 API 데이터 ──────────────────────────────────────────────

def load_realtime_pm25() -> pd.DataFrame | None:
    """전국 실시간 PM2.5. API 미설정·오류 시 None. (캐시는 airkorea_api 레이어에 있음)"""
    from clicomap.utils.airkorea_api import fetch_national_realtime
    df = fetch_national_realtime()
    return df if not df.empty else None


def load_sido_realtime_avg() -> dict[str, float]:
    """시도별 실시간 평균 PM2.5 dict. API 미설정 시 {}."""
    from clicomap.utils.airkorea_api import get_sido_avg_pm25
    return get_sido_avg_pm25()


def load_pm25_forecast() -> pd.DataFrame | None:
    """PM2.5 예보. API 미설정·오류 시 None. (캐시는 airkorea_api 레이어에 있음)"""
    from clicomap.utils.airkorea_api import fetch_pm25_daily_forecast
    df = fetch_pm25_daily_forecast()
    return df if not df.empty else None


def load_pm25_weekly_forecast() -> pd.DataFrame | None:
    """초미세먼지 주간예보. API 미설정·오류 시 None."""
    from clicomap.utils.airkorea_api import fetch_pm25_weekly_forecast
    df = fetch_pm25_weekly_forecast()
    return df if not df.empty else None


# ─── 상태 확인 ──────────────────────────────────────────────────────

def is_using_real_data() -> bool:
    """True only for the new observed-only daily pipeline, not the hybrid mock file."""
    return _DAILY_OBSERVED.exists()


def get_data_status() -> dict:
    """
    데이터 소스 현황 요약.
    Returns: {"historical_real": bool, "api_configured": bool}
    """
    from clicomap.utils.airkorea_api import is_api_configured
    return {
        "historical_real": _DAILY_OBSERVED.exists(),
        "historical_mixed": _HISTORICAL_PARQUET.exists() and not _DAILY_OBSERVED.exists(),
        "forecast_mock": True,
        "api_configured": is_api_configured(),
    }
