"""
푸터 — 한계 명시 12항목 + 학술 기여 두 가설 + 데이터 출처
"""

import streamlit as st

from dashboard import theme


LIMITATIONS = [
    ("화학수송모델 부재 (GAINS-Korea 대비)",
     "실측치 + 패널 회귀로 대체하여 해상도·접근성을 확보하는 대신 메커니즘적 인과 추론을 일부 포기."),
    ("국외 유입(LRTT)",
     "한국 PM2.5의 38.4%가 LRTT 기여(Jun & Gu 2023). 본 모델은 중국 5개 도시 PM2.5 평균을 단일 변수로 통제하지만, 풍향·기단 형성 등 기상 동학을 직접 반영하지 못함."),
    ("2차 생성 PM2.5",
     "PM2.5의 상당 부분이 대기 화학반응 생성물. NOx·SOx·NH3(무기 전구체)에 더해 VOC(2차 유기에어로졸 전구체)까지 4종을 반영했으나, 화학 반응 메커니즘 자체는 미반영. 또한 VOC 최대 배출원인 유기용제 사용은 활동변수 부재로 부분만 반영(NH3-농업과 동일 공백)."),
    ("BAU 가정",
     "과거 추세 지속 가정. 정책 환경 급변 시 부정확."),
    ("인과 vs 상관",
     "패널 회귀 기반 상관관계 추정. '정책 시뮬레이션' 사용, '인과효과 추정'은 자제."),
    ("계수 갱신 주기",
     "모델 재학습은 연 1회. 단기 변화 즉시 반영 불가."),
    ("앙상블의 정책 시뮬레이션 분리",
     "앙상블은 BAU 예측 전용. 시나리오 시뮬레이션은 패널 β계수만 사용 → 비선형성·시계열성은 시나리오 결과에 미반영."),
    ("Stacking 검증의 사후성",
     "본 연구의 방법론적 기여는 RMSE 개선·메타가중치 다양성이라는 검증 가설로 제시되며, 검증 결과에 따라 기여의 강도가 결정된다."),
    ("다중공선성",
     "산단·NOx·SOx·차량 변수 간 상관관계 가능성. VIF 진단 후 변수 선택 검토 필요."),
    ("경제비용 미환산 (v2 신규)",
     "교수님 피드백에 따라 BenMAP 단기 적용을 정당화할 수 없어 화폐 단위 환산을 제거. PM2.5 농도 자체와 WHO·한국 환경기준 비교로 영향을 표출."),
    ("입력 결합의 축약형 처리 (v2 신규)",
     "활동(산단·차량 등)과 배출(NOx·SOx·NH3·VOC)의 상보적 결합을 Phase 1에서는 축약형으로 처리한다 — "
     "활동 계수가 배출 경로(활동→배출→PM)를 흡수하고, 배출은 활동·배출관리 레버에서 자동 산정되는 "
     "파생 진단값으로만 표시한다. 이로써 이중계산은 차단되나, 배출 변수의 독립 공간분포와 2차 생성 "
     "메커니즘은 미반영. 배출관리(방지시설·연료전환) 레버 부분만 배출 고유 분포를 부분 복원하며, "
     "활동→배출 1단계의 정식 경로분해는 Phase 2(CAPSS·굴뚝 TMS 실측 기반)로 미룬다."),
    ("활동변수의 단년 스냅샷 + 분포 편중 (v2 신규)",
     "인구밀도·산림율·산단면적은 현재값 실측 스냅샷으로 반영(차량·도로·건설은 시도 단위뿐이라 미반영, "
     "Mock 유지). 단년이라 패널 회귀는 불가하며 지역 공간분포(local_factor) 개선 용도다. 또한 실측 "
     "산단분포가 매우 편중되어, Mock SCALE·local_factor의 선형 증폭이 일부 공업 시군구의 절대 ΔPM을 "
     "과장한다(실제 β 추정 시 정상화). 지도는 로버스트 분위수로 표시하되, 절대 크기는 신뢰 한계가 있다."),
]


CONTRIBUTIONS = [
    {
        "title": "기여 1 — 도구·데이터 (해상도 + 접근성)",
        "body": ("한국 PM2.5 정책평가 도구의 정점에는 GAINS-Korea가 있다. ClicoMap은 GAINS-Korea의 보완재로 자리잡는다. "
                 "화학수송모델 대신 실측치 + 통계·ML 모델을 직접 활용하는 trade-off(메커니즘 일부 포기)를 통해 "
                 "(1) 시·군·구 250개 단위로 13배 정밀도 향상, (2) 공개 Streamlit 인터페이스, "
                 "(3) 자유로운 변수 슬라이더 입력을 제공한다."),
    },
    {
        "title": "기여 2 — 방법론 (이질 패러다임 stacking + 모델 비교)",
        "body": ("PM2.5 stacking 앙상블 선행연구는 모두 ML끼리 결합해 왔다. "
                 "본 연구는 계량경제학적 패널 회귀를 베이스 모델로 포함하는 stacking을 시도하고, "
                 "단순 선형회귀부터 ML, Stacking까지 정량 비교한다. "
                 "검증 1·2·3을 통해 사후적으로 평가된다."),
    },
]


REFERENCES = [
    "Woo et al. (2024, Scientific Reports) GAINS-Korea — 보완재 위치의 비교 기준점",
    "WHO Air Quality Guidelines (2021) — 연평균 5 μg/m³ 권고치",
    "한국 환경기준 — 15 μg/m³ 비교 기준선",
    "Jun & Gu (2023, PLOS ONE) — LRTT 38.4% 기여",
    "장경수·여준호 (2020, 환경정책) — 패널 분석 + 인구밀도 0.214 효과",
    "Son & Kim (2021, KJRS) — RF + 시군구 시각화 선례",
    "Wolpert (1992) — Stacked Generalization 원전",
    "Taylor & Letham (2018) — Prophet 원전",
    "CAPSS 2023 배출량 통계 (국가미세먼지정보센터) — NOx·SOx·NH3·VOC 시군구 실측값 + 결합계수 구조 근거",
    "환경부 비산먼지 관리 정책 자료 — 건설 변수 학술 근거",
    "PM2.5 stacking ML 선례 — 방법론 기여 비교 기준",
]


def render() -> None:
    """푸터 렌더링."""
    p = theme.palette()
    accent = "#6db8cc" if theme.is_dark() else "#1a5a78"
    st.divider()
    st.markdown("##### 학술 기여")

    cols = st.columns(2)
    for col, c in zip(cols, CONTRIBUTIONS):
        with col:
            st.markdown(
                f"""
                <div style='background:{p["surface_alt"]};border-left:3px solid {accent};padding:10px 14px;
                            border-radius:4px;'>
                    <div style='font-weight:600;color:{accent};font-size:13px;'>{c['title']}</div>
                    <div style='color:{p["text_muted"]};font-size:12px;margin-top:6px;line-height:1.5;'>{c['body']}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    
    # 한계 명시 (접이식)
    with st.expander("⚠️ 한계 명시 (12항목)", expanded=False):
        for i, (title, body) in enumerate(LIMITATIONS, 1):
            st.markdown(f"**{i}. {title}**  \n{body}")
    
    # 데이터 출처
    with st.expander("📚 데이터 출처 + Reference"):
        st.markdown("**Reference 문헌**")
        for r in REFERENCES:
            st.markdown(f"- {r}")
        st.markdown("---")
        st.markdown("**데이터 출처** (Phase 1+2)")
        st.markdown("""
        - 한국환경공단 최종확정 측정자료 — PM2.5 historical
        - 에어코리아 OpenAPI — nowcasting (Could-Have)
        - 국가공간정보포털 — 시군구 GeoJSON
        - 행정안전부 주민등록 — 인구밀도 ✅ 시군구 실측 반영(스냅샷)
        - 산림청 임업통계 — 산림율 ✅ 시군구 실측 반영(스냅샷)
        - 한국산업단지공단 — 산단 면적 ✅ 시군구 실측 반영(스냅샷)
        - KOSIS 자동차등록 — 차량 (시도 단위만 확보 → 미반영, Mock)
        - KOSIS / 국토부 — 도로·건설 착공 (시도 단위만 확보 → 미반영, Mock)
        - 국가미세먼지정보센터 CAPSS 2023 — NOx·SOx·NH3·VOC 시군구 실측 (250개 매핑) + 결합계수 구조 근거
        - 기상청 ASOS, ECMWF ERA5 — 기상
        - OpenAQ — 중국 LRTT
        """)
    
    st.markdown(
        f"""
        <div style='text-align:center;color:{p["text_faint"]};font-size:11px;margin-top:24px;'>
            ClicoMap v2 prototype · Phase 1.5 (UI 골격) ·
            <a href='https://github.com' style='color:{p["text_faint"]};'>repo</a>
        </div>
        """,
        unsafe_allow_html=True,
    )
