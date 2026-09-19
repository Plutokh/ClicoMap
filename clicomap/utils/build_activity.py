"""
활동변수 실측 스냅샷 → 시군구별 parquet (일회성).

⚠️ 단년 스냅샷(현재 기준)이라 패널 회귀용은 아님. 시뮬레이션의 지역 공간분포
   (local_factor)를 Mock(RNG) → 실측으로 교체하는 용도.

입력 (프로젝트 루트):
    202605_..._주민등록인구및세대현황_월간.csv          (인구, 시군구, cp949)
    행정구역별_산림_면적_및_축적_...csv                  (산림율·국토면적, 시군구, cp949)
    25-2 산업단지현황조사_..._최종.xlsx                  (산단 면적, 단지→시군구 집계)

출력:
    data/activity/activity_sgg.parquet
        [sgg_code, pop_density, forest_area, industrial_area]  (실측, 매칭된 것만)

반영 불가(시도 단위라 제외): 차량·도로·건축 착공
"""

import re
import sys
from pathlib import Path

import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).parent.parent
if __package__ in (None, ''):
    sys.path.insert(0, str(PROJECT_ROOT.parent))
ROOT = PROJECT_ROOT.parent

from clicomap.mock.sgg_list import SGG_LIST  # noqa: E402

POP_CSV = ROOT / "202605_202605_주민등록인구및세대현황_월간.csv"
FOREST_CSV = ROOT / "행정구역별_산림_면적_및_축적_20260603222813.csv"
IND_XLSX = ROOT / "25-2 산업단지현황조사_2025년 2분기(게시용)_최종.xlsx"
OUT_PATH = PROJECT_ROOT / "data" / "activity" / "activity_sgg.parquet"

SHORT = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구",
    "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
    "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기",
    "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남",
    "전라북도": "전북", "전북특별자치도": "전북", "전라남도": "전남",
    "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주",
}


def _num(x) -> float:
    """'136,518' → 136518.0, 결측 → NaN"""
    try:
        return float(str(x).replace(",", "").strip())
    except (ValueError, AttributeError):
        return float("nan")


def build() -> pd.DataFrame:
    our = pd.DataFrame(SGG_LIST, columns=["sgg_code", "sgg_name", "sido"])
    name2code = dict(zip(our["sgg_name"], our["sgg_code"]))
    codes = set(our["sgg_code"])

    # ── 인구: 행정구역 "서울특별시 종로구 (1111000000)" → 코드 앞 5자리 ──
    pop = pd.read_csv(POP_CSV, encoding="cp949")
    pop_col = [c for c in pop.columns if "총인구" in c][0]
    pop["code5"] = pop["행정구역"].str.extract(r"\((\d{10})\)")[0].str[:5]
    pop["population"] = pop[pop_col].map(_num)
    pop = pop.dropna(subset=["code5"])
    pop = pop[pop["code5"].isin(codes)][["code5", "population"]]
    pop = pop.rename(columns={"code5": "sgg_code"})

    # ── 산림: 행정구역(1)+행정구역(2) → 산림율·국토면적 ──
    fo = pd.read_csv(FOREST_CSV, encoding="cp949")
    cols = list(fo.columns)
    # 첫 데이터 행이 라벨(국토면적/산림면적/임목축적/산림율/평균임목축적)
    fo = fo[(fo["행정구역(2)"] != "계") & (fo["행정구역(2)"] != "행정구역(2)")].copy()
    fo["name"] = fo["행정구역(1)"].map(SHORT) + " " + fo["행정구역(2)"]
    fo["land_area"] = fo[cols[2]].map(_num)     # 국토면적
    fo["forest_pct"] = fo[cols[5]].map(_num)    # 산림율
    fo["sgg_code"] = fo["name"].map(name2code)
    fo = fo.dropna(subset=["sgg_code"])[["sgg_code", "land_area", "forest_pct"]]

    # ── 산단: 단지별 → (시도,시군) 집계 (중복단지 제거) ──
    ind = pd.read_excel(IND_XLSX, sheet_name="전국산업단지현황", header=None)
    # 헤더 행(유형/시도/시군/단지명/...) 찾기
    hdr = ind.index[ind[1] == "시도"][0]
    ind = ind.iloc[hdr + 1:].copy()
    ind.columns = ["유형", "시도", "시군", "단지명", "조성상태",
                   "지정면적", "관리면적", "산업시설구역"] + list(ind.columns[8:])
    ind = ind[["시도", "시군", "단지명", "지정면적", "관리면적", "산업시설구역"]].dropna(subset=["시도", "시군"])
    ind["지정면적"] = ind["지정면적"].map(_num)
    # 상위/하위 동일수치 중복 제거
    ind = ind.drop_duplicates(subset=["시도", "시군", "지정면적", "관리면적", "산업시설구역"])
    ind["name"] = ind["시도"].astype(str).str.strip() + " " + ind["시군"].astype(str).str.strip()
    ind_agg = ind.groupby("name")["지정면적"].sum().reset_index()
    ind_agg["sgg_code"] = ind_agg["name"].map(name2code)
    ind_agg = ind_agg.dropna(subset=["sgg_code"])[["sgg_code", "지정면적"]]

    # ── 병합 + 파생 ──
    df = our[["sgg_code"]].merge(pop, on="sgg_code", how="left") \
        .merge(fo, on="sgg_code", how="left") \
        .merge(ind_agg, on="sgg_code", how="left")
    df["지정면적"] = df["지정면적"].fillna(0.0)  # 산단 없는 시군구 = 0

    # 인구밀도 = 인구 / 국토면적(ha)
    df["pop_density"] = df["population"] / df["land_area"]
    df["forest_area"] = df["forest_pct"]
    # 산단 면적률(%) = 산단 지정면적(천㎡→ha ×0.1) / 국토면적(ha) ×100
    df["industrial_area"] = (df["지정면적"] * 0.1) / df["land_area"] * 100

    out = df[["sgg_code", "pop_density", "forest_area", "industrial_area"]].copy()
    # 실측 커버리지(보간 전) — 미매칭 시군구는 '실측 중앙값'으로 보간해
    # 컬럼 내 스케일을 일관되게 유지(Mock과 섞으면 local_factor 왜곡).
    cov = {}
    for c in ["pop_density", "forest_area", "industrial_area"]:
        cov[c] = int(out[c].notna().sum())
        out[c] = out[c].fillna(out[c].median())

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(OUT_PATH, index=False)
    print(f"[build_activity] → {OUT_PATH}")
    print(f"  실측 커버리지 (/250, 나머지는 실측 중앙값 보간): {cov}")
    return out


if __name__ == "__main__":
    build()
