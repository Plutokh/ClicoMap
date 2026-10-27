# 도로 링크·검사 구성·저감 정책 근거 묶음

2026-10-22. 설명과 전체 정책 지도: [연구 문서](../../../docs/ROAD_LINKS_AND_POLICY_RESEARCH_2026-10-22.md).

* `source_manifest.json`, `source_catalog.json`: 새 공개 원문 27개·재사용 4개의 해시 및 정확한 요청. 원문은 Git 제외 경로에 보존.
* `road_segments.csv`: 부산 66·대구 110·인천 86개 출처 정의 가로축. 중복 공간/양방향/차종별 조사축을 도로 총연장으로 합산하지 않는다.
* `speed_segment_matches.csv`: 기존 속도 5,676행 중 시·종점까지 일치하는 2,880행에 길이 연결. 나머지는 미연결.
* `vds_link_candidates.json`: 노변교 좌표 주변 공식 지도 4개 링크. 공간 후보이며 2024 형상·차로·속도와의 공식 결합은 미확보. 실시간 지도 속도는 모델 입력에서 제외.
* `fleet_marginals.csv`: 검사 용도×차종×규모별 연료 또는 차령 주변분포 745셀. 교차표·지역 VKT 구성으로 만들지 않는다. 연료 표 연도는 포털 표기만 확인.
* `foreign_control_menu.csv`: 미국 기술 264개 물질별 행. 외국 효율·2018 USD/ton 참고값. 국내 자동 기본값 아님.
* `foreign_control_reference_index.csv`: 2025 EPA 규제·기술 사례 5,492행. 배출 제한은 제거효율이 아님.
* `policy_catalog.json`: 47개 유의미한 정책 연구 경로·자료 요건·모형 확장·한계·원문 쪽. 정량 효과 결과 없음.
* `audit.json`, `review_evidence.ipynb`: 결과 해시·범위·실행된 검토 및 가정을 명시한 단일 차로 VKT 예제.

재현 순서: `scripts/research/collect_road_policy_expansion.py`(동결 요청/캐시 검증), `build_policy_catalog.py`, `build_road_policy_expansion.py`, `review_road_policy_expansion.py`. PDF 추출은 pdfplumber/openpyxl이 있는 번들 Python을 사용한다. 원문 확보 없이 자료 생성 스크립트가 성공했다고 간주하지 않는다.
