"""
CAPSS 2023 국가 대기오염물질 배출량 통계 CSV → 시군구별 배출량 parquet (일회성).

입력 (프로젝트 루트):
    기후에너지환경부 국가미세먼지정보센터_국가 대기오염물질 배출량 통계_20231231.csv
출력:
    data/capss/emissions_sgg_2023.parquet
        [sgg_code, sgg_name, nox_emission, sox_emission, nh3_emission, pm25_emission]
    data/capss/sector_composition_2023.json
        대분류별 NOx/SOx/NH3/PM2.5 전국 합 — 결합계수 재근거 근거

시군구 매핑 (CAPSS 230 region ↔ 우리 250 sgg):
    - 시도 풀네임 → 약칭 (SHORT)
    - 217개 직접 매칭
    - 통합시 12개(고양·성남·수원·안산·안양·용인·창원·포항·전주·천안·청주) →
      CAPSS는 시 단위 집계 → 우리 자치구로 '균등 분할'
    - 군위군: 2023.7 경북→대구 관할 이전 → alias

사용법:
    cd clicomap
    python utils/build_capss.py
"""

import json
import sys
from pathlib import Path

import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # Windows cp949 콘솔에서 한글·✓ 출력

PROJECT_ROOT = Path(__file__).parent.parent
if __package__ in (None, ''):
    sys.path.insert(0, str(PROJECT_ROOT.parent))

from clicomap.mock.sgg_list import SGG_LIST  # noqa: E402

CSV_PATH = PROJECT_ROOT.parent / (
    "기후에너지환경부 국가미세먼지정보센터_"
    "국가 대기오염물질 배출량 통계_20231231.csv"
)
OUT_DIR = PROJECT_ROOT / "data" / "capss"
PARQUET_PATH = OUT_DIR / "emissions_sgg_2023.parquet"
COMPOSITION_PATH = OUT_DIR / "sector_composition_2023.json"

# 시도 풀네임 → 우리 모델 약칭
SHORT = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구",
    "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
    "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기",
    "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남",
    "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
    "경상남도": "경남", "제주특별자치도": "제주",
}

# 우리 sgg_name → CAPSS region key (직접 strip으로 안 잡히는 예외만)
ALIAS = {
    "경북 군위군": "대구 군위군",  # 2023.7 관할 이전
}


def build() -> pd.DataFrame:
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"CAPSS CSV 없음: {CSV_PATH}")

    df = pd.read_csv(CSV_PATH, encoding="utf-8", low_memory=False)
    c = list(df.columns)
    sido, sgg, maj = c[0], c[1], c[2]
    nox, sox, pm25, voc, nh3 = c[8], c[9], c[12], c[13], c[14]

    df = df[df[sido] != "바다"].copy()
    df["region"] = df[sido].map(SHORT) + " " + df[sgg].astype(str)

    # 시군구 × 물질 집계
    agg = df.groupby("region")[[nox, sox, nh3, voc, pm25]].sum()
    agg.columns = [
        "nox_emission", "sox_emission", "nh3_emission",
        "voc_emission", "pm25_emission",
    ]

    # 우리 250 sgg에 매핑
    our = pd.DataFrame(SGG_LIST, columns=["sgg_code", "sgg_name", "sido"])
    direct = set(our["sgg_name"]) & set(agg.index)

    # 통합시 자녀 수 (균등 분할용): 직접매칭 안 되는 sgg의 부모 키별 카운트
    non_direct = our[~our["sgg_name"].isin(direct)]["sgg_name"].tolist()
    parent_of = {}
    for name in non_direct:
        if name in ALIAS:
            parent_of[name] = ALIAS[name]
        else:
            parent_of[name] = " ".join(name.split()[:-1])  # 끝 '구' 떼면 시 단위
    n_children = {}
    for name, parent in parent_of.items():
        n_children[parent] = n_children.get(parent, 0) + 1

    rows = []
    unmapped = []
    for _, r in our.iterrows():
        name, code = r["sgg_name"], r["sgg_code"]
        if name in direct:
            vals = agg.loc[name]
        else:
            parent = parent_of[name]
            if parent in agg.index:
                vals = agg.loc[parent] / n_children[parent]  # 균등 분할
            else:
                unmapped.append(name)
                continue
        rows.append({
            "sgg_code": code, "sgg_name": name,
            "nox_emission": float(vals["nox_emission"]),
            "sox_emission": float(vals["sox_emission"]),
            "nh3_emission": float(vals["nh3_emission"]),
            "voc_emission": float(vals["voc_emission"]),
            "pm25_emission": float(vals["pm25_emission"]),
        })

    out = pd.DataFrame(rows)

    # 검증 근거용: 대분류별 전국 조성
    comp = df.groupby(maj)[[nox, sox, nh3, voc, pm25]].sum()
    comp.columns = ["NOx", "SOx", "NH3", "VOC", "PM2.5"]
    composition = comp.round(0).astype("int64").to_dict(orient="index")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out.to_parquet(PARQUET_PATH, index=False)
    with open(COMPOSITION_PATH, "w", encoding="utf-8") as f:
        json.dump(composition, f, ensure_ascii=False, indent=2)

    print(f"[build_capss] 매핑 완료: {len(out)}/250 sgg")
    if unmapped:
        print(f"  ⚠️ 미매핑 {len(unmapped)}: {unmapped}")
    else:
        print("  ✓ 250개 전부 매핑")
    print(f"  → {PARQUET_PATH}")
    print(f"  → {COMPOSITION_PATH}")

    # 산단(제조업+생산공정) NOx:SOx 비율 — 결합 재근거 근거 출력
    ind_nox = composition["제조업 연소"]["NOx"] + composition["생산공정"]["NOx"]
    ind_sox = composition["제조업 연소"]["SOx"] + composition["생산공정"]["SOx"]
    print(f"  산단 NOx:SOx = {ind_nox:,} : {ind_sox:,} = {ind_nox/ind_sox:.2f} : 1")
    return out


if __name__ == "__main__":
    build()
