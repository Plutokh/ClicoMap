"""
airkorea.xlsx → pm25_sgg_2015_2024.parquet 변환 스크립트
(일회성 실행 — 데이터 갱신 시 재실행)

처리 흐름:
  1. 모든 시트 로딩 (시트명 = 연월, 예: "2024년 1월")
  2. 컬럼 위치 기반 파싱 (한글 인코딩 무관):
       col0 = 지역(시도+시군구), col4 = 측정일시, col10 = PM2.5
  3. 시군구별 연간 평균 집계
  4. SGG_LIST와 매핑 (지역명 정규화 후)
  5. 미매핑 시군구는 Mock 데이터로 보완
  6. 실측 연도가 있는 시군구: Mock 2015-이전 연도를 실측 비율로 보정

사용법:
    cd clicomap
    python utils/build_historical.py
"""

import re
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).parent.parent
if __package__ in (None, ''):
    sys.path.insert(0, str(PROJECT_ROOT.parent))

from clicomap.utils.airkorea_api import SIDO_SHORT  # shared 시도명 정규화 dict

XLSX_PATH = PROJECT_ROOT / "data" / "historical" / "airkorea.xlsx"
OUTPUT_PATH = PROJECT_ROOT / "data" / "historical" / "pm25_sgg_2015_2024.parquet"


def normalize_region(raw: str) -> str:
    """'서울특별시 중구' → '서울 중구' 형식으로 정규화."""
    s = str(raw).strip()
    for full, short in SIDO_SHORT.items():
        if s.startswith(full):
            s = short + s[len(full):]
            break
    return re.sub(r"\s+", " ", s).strip()


def load_xlsx() -> pd.DataFrame:
    """
    모든 시트를 읽어 하나의 DataFrame으로 통합.
    컬럼은 위치 기반으로 접근 (한글 인코딩 무관).
    """
    xl = pd.ExcelFile(XLSX_PATH, engine="openpyxl")
    frames = []
    for sheet in xl.sheet_names:
        try:
            df = xl.parse(sheet, dtype=str)
        except Exception as e:
            print(f"  시트 '{sheet}' 파싱 오류: {e}")
            continue
        if df.shape[1] < 11:
            print(f"  시트 '{sheet}' 컬럼 부족 ({df.shape[1]}개) — 건너뜀")
            continue
        # col0=지역, col4=측정일시(YYYYMMDDhh), col10=PM2.5
        tmp = df.iloc[:, [0, 4, 10]].copy()
        tmp.columns = ["region_raw", "datetime_str", "pm25_str"]
        frames.append(tmp)

    if not frames:
        raise ValueError(f"읽을 수 있는 시트가 없습니다: {XLSX_PATH}")

    return pd.concat(frames, ignore_index=True)


def _build_parent_map(sgg_list: list) -> dict[str, list[str]]:
    """
    시 단위 지역명 → 구 단위 시군구 목록 매핑 구성.
    예: "경기 성남시" → ["경기 성남시 수정구", "경기 성남시 중원구", "경기 성남시 분당구"]
    """
    parent_map: dict[str, list[str]] = {}
    for row in sgg_list:
        sgg_name = row[1]  # e.g., "경기 성남시 분당구"
        parts = sgg_name.split()
        if len(parts) >= 3:
            parent = " ".join(parts[:2])  # "경기 성남시"
            parent_map.setdefault(parent, []).append(sgg_name)
    return parent_map


def _expand_to_children(
    annual: pd.DataFrame,
    parent_map: dict[str, list[str]],
    sgg_name_to_code: dict,
    sgg_name_to_sido: dict,
) -> pd.DataFrame:
    """
    시 단위 측정값을 하위 구 단위로 복제·확장.
    예: "경기 성남시 2024 pm25=20" → 3개 구에 동일값 부여.
    """
    rows = []
    for _, row in annual.iterrows():
        region = row["sgg_name"]
        children = parent_map.get(region, [])
        if not children:
            continue
        for child in children:
            rows.append({
                "sgg_code": sgg_name_to_code[child],
                "sgg_name": child,
                "sido": sgg_name_to_sido[child],
                "year": row["year"],
                "pm25_real": row["pm25_real"],
            })
    return pd.DataFrame(rows) if rows else pd.DataFrame()


def process() -> pd.DataFrame:
    from clicomap.mock.sgg_list import SGG_LIST
    from clicomap.mock.variable_values import generate_pm25_historical as gen_mock

    print("━" * 50)
    print("1. airkorea.xlsx 로딩...")
    raw = load_xlsx()
    print(f"   총 {len(raw):,}행 (전처리 전)")

    print("2. 파싱 및 정제...")
    raw["region"] = raw["region_raw"].apply(normalize_region)
    raw["year"] = raw["datetime_str"].str[:4]
    raw["pm25"] = pd.to_numeric(raw["pm25_str"], errors="coerce")
    raw = raw.dropna(subset=["pm25"])
    raw = raw[raw["year"].str.match(r"^\d{4}$")]
    raw["year"] = raw["year"].astype(int)
    raw = raw[raw["pm25"] > 0]  # 0 이하 제거 (센서 오류)
    print(f"   유효 {len(raw):,}행, 연도: {sorted(raw['year'].unique())}")

    print("3. 시군구별 연간 평균 집계...")
    annual_real = (
        raw.groupby(["region", "year"])["pm25"]
        .agg(["mean", "count"])
        .reset_index()
        .rename(columns={"region": "sgg_name", "mean": "pm25_real", "count": "n_obs"})
    )
    annual_real["pm25_real"] = annual_real["pm25_real"].round(2)
    # 관측치 부족 (연간 100시간 미만) 제거
    annual_real = annual_real[annual_real["n_obs"] >= 100]

    # ─── SGG 매핑 ─────────────────────────────────────────────────────
    sgg_name_to_code = {row[1]: row[0] for row in SGG_LIST}
    sgg_name_to_sido = {row[1]: row[2] for row in SGG_LIST}
    parent_map = _build_parent_map(SGG_LIST)

    # 1) 직접 매핑 (예: "서울 중구" → 직접 일치)
    annual_real["sgg_code"] = annual_real["sgg_name"].map(sgg_name_to_code)
    annual_real["sido"] = annual_real["sgg_name"].map(sgg_name_to_sido)
    direct_matched = annual_real.dropna(subset=["sgg_code"])

    # 2) 부모 시→구 확장 (예: "경기 성남시" → 성남시 수정구/중원구/분당구)
    unmatched = annual_real[annual_real["sgg_code"].isna()]
    parent_expanded = _expand_to_children(
        unmatched, parent_map, sgg_name_to_code, sgg_name_to_sido
    )

    matched = pd.concat(
        [direct_matched[["sgg_code", "sgg_name", "sido", "year", "pm25_real"]],
         parent_expanded],
        ignore_index=True,
    ).drop_duplicates(subset=["sgg_code", "year"], keep="first")

    still_unmatched = unmatched[~unmatched["sgg_name"].isin(parent_map)]["sgg_name"].unique()
    print(f"   직접 매핑: {direct_matched['sgg_name'].nunique()}개 시군구")
    print(f"   부모→구 확장: {len(parent_expanded)}행")
    print(f"   최종 매핑 시군구: {matched['sgg_code'].nunique()}개")
    if len(still_unmatched) > 0:
        print(f"   미매핑 {len(still_unmatched)}개: {list(still_unmatched[:5])}")

    print("4. Mock 데이터와 병합 (전체 시군구·전체 연도 보완)...")
    mock_all = gen_mock(years=list(range(2015, 2025)))

    # 전체 연도·시군구 기준 DataFrame 생성
    all_sgg_codes = [row[0] for row in SGG_LIST]
    all_years = list(range(2015, 2025))
    result = pd.DataFrame(
        [(c, y) for c in all_sgg_codes for y in all_years],
        columns=["sgg_code", "year"],
    )

    # Mock 데이터 부착
    result = result.merge(
        mock_all[["sgg_code", "year", "pm25", "sgg_name", "sido"]],
        on=["sgg_code", "year"],
        how="left",
    ).rename(columns={"pm25": "pm25_mock"})

    # 실측 데이터 부착
    result = result.merge(
        matched[["sgg_code", "year", "pm25_real"]],
        on=["sgg_code", "year"],
        how="left",
    )

    # 실측 있으면 실측 우선, 없으면 Mock 사용
    result["pm25"] = result["pm25_real"].combine_first(result["pm25_mock"])

    # ─── 실측 연도 기준 Mock 보정 ─────────────────────────────────
    # 실측 데이터가 있는 연도(예: 2024)에서 real/mock 비율을 구해
    # 나머지 연도의 Mock 값에 그 비율을 곱해 보정한다.
    years_with_real = sorted(matched["year"].unique())
    if years_with_real:
        ref_year = max(years_with_real)
        pivot = result[result["year"] == ref_year][
            ["sgg_code", "pm25_real", "pm25_mock"]
        ].copy()
        pivot = pivot.dropna(subset=["pm25_real", "pm25_mock"])
        pivot["scale"] = (pivot["pm25_real"] / pivot["pm25_mock"].clip(lower=0.1)).clip(0.5, 2.0)
        scale_map = pivot.set_index("sgg_code")["scale"].to_dict()

        scale_series = pd.Series(scale_map, name="scale")
        result = result.join(scale_series, on="sgg_code")
        no_real = result["pm25_real"].isna() & result["scale"].notna()
        result.loc[no_real, "pm25"] = (
            result.loc[no_real, "pm25_mock"] * result.loc[no_real, "scale"]
        ).round(2)
        result = result.drop(columns="scale")
        print(f"   실측 기준연도 {ref_year}로 {len(scale_map)}개 시군구 Mock 보정 완료")

    result["pm25"] = result["pm25"].round(2)
    result["is_real"] = result["pm25_real"].notna()

    out = result[["sgg_code", "sgg_name", "sido", "year", "pm25", "is_real"]].copy()
    return out.dropna(subset=["sgg_name"])


def main():
    if not XLSX_PATH.exists():
        print(f"오류: {XLSX_PATH} 파일이 없습니다.")
        sys.exit(1)

    df = process()
    df.to_parquet(OUTPUT_PATH, index=False)

    n_real = int(df["is_real"].sum())
    n_total = len(df)
    years = sorted(df["year"].unique())
    sgg_count = df["sgg_code"].nunique()

    print("━" * 50)
    print(f"[OK] 저장: {OUTPUT_PATH}")
    print(f"  시군구: {sgg_count}개 | 연도: {years[0]}~{years[-1]}")
    print(f"  전체 row: {n_total:,} | 실측: {n_real:,} | Mock 보완: {n_total - n_real:,}")

    latest_year = max(years)
    real_summary = (
        df[(df["year"] == latest_year) & df["is_real"]]
        .groupby("sido")["pm25"].mean().round(1)
        .sort_values(ascending=False)
    )
    if not real_summary.empty:
        print(f"\n시도별 {latest_year}년 실측 평균 PM2.5:")
        for sido, val in real_summary.items():
            print(f"  {sido}: {val}")


if __name__ == "__main__":
    main()
