# ClicoMap IAM 아키텍처 그림 근거

2026-09-10. 기존 연구의 모듈 경계를 참고해 ClicoMap의 현재 계산 구조와 후속 확장을 함께 나타낸 개념도다. 기존 연구의 그림을 복제하거나 GAINS-Korea, SHERPA를 실행하는 시스템으로 표시한 것이 아니다.

## 구조 선택

- Woo et al. (2024), Figure 1: 배출 산정 → 대기 확산 → 영향 평가의 계산 모듈과 각 모듈로 들어가는 외부 자료를 분리한 구성을 참고했다. ClicoMap에서는 현재 영향 평가를 배출·공간 영향의 정책 비교로 한정하고 건강·비용 평가는 점선 확장으로 표시했다.
- Thunis et al. (2016): 지역별 정책 시나리오와 주변 지역 영향을 평가하는 SHERPA 접근을 참고했다.
- Pisoni et al. (2019): 오프라인 화학수송모델 실험에서 배출원–수용지 반응을 추정하고 정책 시나리오를 빠르게 평가하는 구성을 농도 반응 모듈의 후속 교체 목표로 삼았다.
- Calvin et al. (2019), Figures 1 and 3도 비교했다. GCAM의 에너지·물·토지·경제·기후 결합과 시장균형을 ClicoMap이 구현한 것처럼 그리지 않았으며, 더 직접적으로 맞는 GAINS 계열을 주 구조로 선택했다.

## 현재 코드와의 대응

1. 배출 산정: `clicomap/scenarios/assessment.py`의 공유 활동·배출계수 경로와 기준/정책 패키지 비교, `clicomap/scenarios/regional.py`의 부문별 정책 적용. 현재 CAPSS 잔여 배출량에서 출발하며 활동량×배출계수의 완전한 상향식 재구성을 실행하는 것은 아니다.
2. 공간 영향·농도 반응: `clicomap/pipeline/spatial.py`의 W[배출원, 수용지]와 `regional.py`, `assessment.py`의 W.T @ ΔE. W는 거리·인접성·바람에 따른 행 정규화 지표이며 검증된 CTM 전달계수가 아니다. 수동 θ가 있을 때만 가정 농도 변화가 계산된다.
3. 정책 평가: `assessment.py`의 일별 계산·기간 집계와 대시보드의 지도·비교 출력. 배출 변화도 결과로 유지된다. 농도 가정 범위는 통계적 신뢰구간이 아니다.
4. 국외 배경은 동일 조건을 명시하는 메타데이터다. 현재 농도 기여를 정량 계산하지 않으며 0으로 처리했다는 뜻도 아니다.
5. 점선의 CTM 반응모형 및 인구·건강·비용·최적화 모듈은 미구현이다. 인구 노출·비용 자료는 미래 영향평가 부분에만 연결된다.
6. 관측 기준선 회귀와 사후 정책 진단은 독립적인 연구·검증 경로이며 현재 정책효과에 자동 연결되지 않으므로 이 핵심 시나리오 개념도에서 제외했다.

## 참고 문헌

- Woo, J.-H. et al. (2024). *Development of a greenhouse gas–air pollution interactions and synergies model for Korea (GAINS-Korea).* Scientific Reports 14, 3372. [논문 및 Figure 1](https://www.nature.com/articles/s41598-024-53632-w). DOI: 10.1038/s41598-024-53632-w.
- Thunis, P. et al. (2016). *On the design and assessment of regional air quality plans: The SHERPA approach.* Journal of Environmental Management 183, 952–958. [논문](https://www.sciencedirect.com/science/article/pii/S0301479716307125). DOI: 10.1016/j.jenvman.2016.09.049.
- Pisoni, E., Thunis, P., and Clappier, A. (2019). *Application of the SHERPA source-receptor relationships, based on the EMEP MSC-W model, for the assessment of air quality policy scenarios.* Atmospheric Environment: X 4, 100047. [논문](https://www.sciencedirect.com/science/article/pii/S2590162119300504). DOI: 10.1016/j.aeaoa.2019.100047.
- Calvin, K. et al. (2019). *GCAM v5.1: representing the linkages between energy, water, land, climate, and economic systems.* Geoscientific Model Development 12, 677–698. [논문](https://gmd.copernicus.org/articles/12/677/2019/gmd-12-677-2019.html). DOI: 10.5194/gmd-12-677-2019.

출력: `clicomap-iam-architecture.svg`(편집 가능한 벡터 원본), `clicomap-iam-architecture.png`(고해상도 미리보기).
