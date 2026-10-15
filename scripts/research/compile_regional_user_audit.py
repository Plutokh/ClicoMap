"""Compile inspected journey receipts and source-located default assumptions.

This is an audit of the checked-out application, not a scientific calibration.
Source comments/documentation explain intent; lack of empirical justification
is explicitly retained instead of supplying a paper for an unrelated number.
"""
from __future__ import annotations
import argparse
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def parameter_catalog():
    from clicomap.planning.drafts import new_draft
    from clicomap.planning.representative import default_profile, default_cost_profile
    from clicomap.planning.activity_costs import default_profile as equipment
    from clicomap.planning.acute_health import default_profile as acute
    from clicomap.planning.ev_subsidies import defaults as subsidy
    d, r, c, e, a, s = new_draft('emissions','11110'), default_profile(), default_cost_profile(), equipment(), acute(), subsidy()
    rows = []
    def add(key, value, unit, category, active, file, needle, rationale, limitation, priority='P2', reference=''):
        lines = (ROOT / file).read_text(encoding='utf-8').splitlines()
        positions = [i+1 for i, line in enumerate(lines) if needle in line]
        if not positions:
            raise ValueError(f'Unlocated source: {file}: {needle}')
        rows.append(dict(parameter=key, value=json.dumps(value, ensure_ascii=False), unit=unit,
            classification=category, activation=active, source_file=file, source_line=positions[0],
            rationale=rationale, limitation=limitation, priority=priority, reference=reference))
    drafts='clicomap/planning/drafts.py'; rep='clicomap/planning/representative.py'
    costs='clicomap/planning/activity_costs.py'; action='clicomap/planning/policy_actions.py'
    # Meaningful user inputs and screening physics, excluding formatting/version literals.
    for key in ('activity','factor'):
        add(key,d[key],'%/년','제품 가정','기본 활성',drafts,'activity=0.0',
            '0%는 기준 배출재고 유지. 미래 활동·기술 변화의 별도 전망이 없다는 기본 조건.',
            '예측한 성장률·공식 전망치가 아니며 평가연도까지 고정 재고를 투영.', 'P1')
    for key, unit in [('max_km','km'),('decay_km','km'),('spill','비율')]:
        add(key,d[key],unit,'제품 가정','주변 영향지표 기본 활성',drafts,'max_km=180.0',
            '거리·바람 기반 screening 설정. 코드와 기존 가정 점검은 미교정 값으로 명시.',
            '정책의 물리적 수송·농도 기여율로 보정한 근거 없음. spill 0.35는 국외 유입 기여율이 아님.', 'P1')
    spatial='clicomap/pipeline/spatial.py'
    add('spatial.calm_ms',.5,'m/s','연구·계산 설계','주변 영향지표 기본 활성',spatial,'calm_ms=0.5',
        '정온·풍속 결측 때 방향 대신 거리 가중치로 돌아가는 조건.', '지역별 확산 임계풍속의 실증 추정이 아님.')
    add('spatial.adjacency_multiplier',2,'배','제품 가정','주변 영향지표 기본 활성',spatial,'1 + edges.adjacent',
        '인접 경계에 거리 가중치를 추가하는 구현 규칙.', '인접 지역 영향이 실제 두 배라는 검증 없음.', 'P1')
    add('spatial.direction_power',2,'지수','제품 가정','유효 바람이 있을 때',spatial,'alignment, 0)**2',
        '풍향 정렬의 양수 부분을 제곱하고 source별 합을 1로 정규화.', '질량 보존 수송모형·침적·화학 반응 아님.', 'P1')
    add('reference_pm25.fallback',r['reference_pm25'],'µg/m³','제품 가정','유효 관측 기준을 적용하지 못한 계획의 fallback',rep,'reference_pm25=20.',
        '앱 참고 가정 v1의 기준 농도. 유효 관측이 연결되면 대체.',
        '20은 선택 지역의 실측·미래 예측이 아님. 지역 변경 시 실제 적용값과 출처 확인 필요.', 'P1')
    add('reference_pm25.observed','지역별 최근 관측률 75% 이상 연평균','µg/m³','관측 자료·집계 규칙','자료가 있으면 기본 적용',
        'clicomap/data_access/observed_reference.py','.75',
        '저장된 실관측으로 집계. 지역별 실제 선택 연도·값은 지역 CSV에 기록.',
        '공식 연보 확정값·정책 미시행 반사실·미래 기준 농도가 아님.', 'P1','AirKorea; clicomap/data/processed/pm25_sgg_daily.parquet')
    for key,unit in [('emission_scale_tpy','t/년'),('full_reduction_pm25','µg/m³')]:
        add('assessment.'+key,r[key],unit,'제품 가정','장·단기 대표 농도 평가 기본 활성',rep,'reference_pm25=20.',
            '1000t/년 감축당 PM2.5 1µg/m³ 감소의 선형 예비 계산.',
            '지역·배출물질·기상·비선형 화학별 정책 반응 계수의 실증 근거 없음. 건강편익에 직접 전파됨.', 'P0')
    add('assessment.population.fallback',r['population'],'65+ 명','제품 가정','지역 인구 미연결 때',rep,'reference_pm25=20.',
        '표준인구 10만명. 이번 정상 경계 250지역에서는 실제 주민등록 자료가 연결되는지 별도 검사.',
        '지역 인구로 오인 금지. 인구의 연도·연령 범위 확인 필요.')
    add('assessment.population.regional','2024-12 지역 65+; 단기는 전 연령','명','공식 통계·이전 가정','기본 활성',
        'clicomap/data_access/population.py',"reference_date=row['reference_date']",
        '행정안전부 주민등록 인구통계. 고정 경계 매핑 후 총인구와 65+ 별도 사용.',
        '외국인 제외·평가기간 인구 고정. 이후 인구 변화와 공간 노출 불균등 미반영.', 'P1','data/municipal_population/manifest.json; https://jumin.mois.go.kr/ageStatMonth.do')
    for key, unit, needle, reference, limitation in [
        ('beta','1/(µg/m³)',"beta=stroke[",'Oh et al. 2025 Table 3 Model 4; https://doi.org/10.4178/epih.e2025028','65+ 뇌졸중 장기 노출 연관계수. 정책 인과효과 계수·전 질환 편익 아님.'),
        ('baseline_rate','건/10만명/년',"beta=stroke[",'통계청 2025 고령자 통계의 2024 65+ 뇌혈관질환 사망률; data/korea_impact/catalog.json','전국 211.5를 모든 지역에 이전. 지역·연령구성·연도 차이 미보정.'),
        ('vsl','백만원/통계적 사망',"vsl=derived[",'Shin 2017 Table 6; 700 × 114.18 / 94.861; https://doi.org/10.5620/eht.e2017020','2015 연구값을 2024 CPI로 조정. 특정 지자체 지급금·정부 수익이 아님.')]:
        add('assessment.'+key,r[key],unit,'연구·통계 참고값','장기 건강평가 기본 활성',rep,needle,
            '동결 catalog/derived의 연구·통계와 계산식 추적 가능.',limitation,'P1',reference)
    add('assessment.health_lag','steady_state_annual_no_lag','방식','제품 가정','장기 건강평가 기본 활성',rep,"lag_assumption='steady_state_annual_no_lag'",
        '연평균 정상상태 계산으로 즉시 반영.', '수년간 질환·사망 반응의 지연과 정책 시행 후 안정화 기간을 추정하지 않음.', 'P1')
    acute_file='clicomap/planning/acute_health.py'
    for key in ('rr_per_10','rr_low','rr_high'):
        add('acute.'+key,a[key],'위험비/PM2.5 10µg/m³','연구 참고값','단기 건강평가 기본 활성',acute_file,'rr_per_10=1.0033',
            'Lim et al. 2022 Table 3 기본 lag 0–1, 2006–2019 국내 7개 도시 비사고 사망.',
            '당일·전일 평균 노출. 계수 범위는 정책효과·농도모형을 합친 신뢰구간이 아님.', 'P1','https://doi.org/10.4178/epih.e2022052; docs/SHORT_TERM_HEALTH_REFERENCE.md')
    add('acute.annual_deaths_per_100k',a['annual_deaths_per_100k'],'건/10만명/년','공식 통계로 만든 근사값','단기 건강평가 기본 활성',acute_file,'annual_deaths_per_100k=644.3',
        '2024 전국 조사망률 702.6 − 외인 58.3 = 644.3.',
        'A00–R99와 사인 코드 차이·지역·계절 미보정. 연간 평균 빈도를 365/366일에 균등 배분.', 'P1','docs/SHORT_TERM_HEALTH_REFERENCE.md')
    add('acute.pm25_per_1000_tpy',a['pm25_per_1000_tpy'],'µg/m³/(1000t/년)','제품 가정','단기 건강평가 기본 활성',acute_file,'pm25_per_1000_tpy=1.0',
        '대표 농도 평가와 동일 규모의 예시 환산.', '단기 역학연구는 이 배출→농도 계수를 제공하지 않음.', 'P0')
    add('acute.vsl',a['vsl_million_krw'],'백만원/통계적 사망','연구 참고값·이전 가정','단기 건강평가 기본 활성',acute_file,'vsl_million_krw=700',
        '2015 VSL 700을 2024 CPI로 조정.', '단기 사망 시점 지연 전용 가치가 아님. 장기 편익과 합산 금지.', 'P1','https://doi.org/10.5620/eht.e2017020')
    for key,value in [('policy.target_emission_share',100),('policy.ev_tailpipe_efficiency',100),('policy.temporary_industry_efficiency',100),('policy.compliance',100)]:
        add(key,value,'%','제품 가정','기본 정책 실행량 입력',action,'return dict(coverage=100.',
            '시행 대상이 부문 배출을 대표하고 차량·사업장별 배출이 같다는 초기 조건.',
            '차량·시설 수 비율과 배출 비중의 동등성, 완전 준수의 실측 근거 없음. EV 비배기·발전 배출 제외.', 'P1')
    add('policy.industrial_persistent_efficiency',70,'%','제품 가정','장기 산업시설 입력 초기값',action,'return dict(coverage=100.',
        '코드가 예비비교용 70%로 명시.', 'SCR·물질·시설별 성능조사·실측 효율의 평균이 아님.', 'P1')
    add('policy.vehicle_restriction_daily_share',50,'%','정책 설계 가정','단기 차량 2부제',action,"activity=50.",
        '참여 차량 중 하루 절반을 제한한다는 2부제 설계.', '실제 통행·배출이 50% 감소한다는 인과 추정 아님. 준수·주행·면제 반영 필요.', 'P1')
    add('policy.lag_ramp_hours_exclusions',dict(lag_months=0,ramp_months=0,hours=[0,24],excluded_fraction=0,time_activity_fraction=1),
        '월·시간·비율','제품 가정','기본 저장 정책', 'clicomap/scenarios/regional.py','implementation_lag_months: int = 0',
        '추가 지연·점진 도입·면제·시간대 활동 차이를 입력하지 않은 기본값.',
        '실제 24시간 동일 활동·즉시 도입·면제 없음의 증거가 아님. 일정 입력과 함께 검토.', 'P1')
    add('cost.regional_vehicle_estimate','round(지역 총인구 × 23371000 / 51217221)','대','공식 전국 통계 기반 추정','장기 실행량 비용 기본 활성',costs,'vehicles=round(population',
        '2024말 전국 휘발유·경유·LPG 23,371,000대와 전국 주민등록 인구로 인구비례 배분.',
        '시군구 실제 자동차등록·차종·주행거리 아님. 하이브리드 제외. 선택 지역 실측으로 교체 필요.', 'P1','docs/ACTIVITY_COSTS.md; STOCK_SOURCE')
    add('cost.regional_sites',100,'곳','제품 예시','장기 산업시설 비용 기본값',costs,'sites=100.',
        '문서와 코드가 검토 사업장 100곳의 예시로 명시.', '신규 FactoryOn 공장 원장의 수량과 별개. 시설 대상 전수조사나 실제 사업장 수가 아님.', 'P0')
    for key in ('national','local'):
        add('cost.ev_subsidy.'+key,s[key],'백만원/대 (UI는 만원/대)','공식 사례의 일반화 가정','장기 EV 비용 기본 활성',
            'clicomap/planning/ev_subsidies.py',"return dict(basis='subsidy'",
            '서울시 2024-02-28 전기승용차 최대액 국비 690만원+시비 150만원.',
            '모든 250지역에 같은 초기 단가. 지역·차종별 평균·현재 지급액 아님. 국비+지방비는 지자체 자체 부담금과 다름.', 'P0',s['source'])
    for key in ('units_per_site','capacity_per_unit','price_per_capacity','installation_pct','annual_om_pct'):
        add('cost.industry.'+key,e['industry'][key], {'units_per_site':'대/곳','capacity_per_unit':'m³/min','price_per_capacity':'백만원/(m³/min)','installation_pct':'%','annual_om_pct':'%/년'}[key],
            '제품 예시','장기 산업시설 비용',costs,key+'=',
            '사업장당 1대·500m³/min·0.3백만원/용량·설치20%·연 유지3%의 대표 설비 예시.',
            '공식 표준단가·조달 견적·실제 시설 성능 자료 아님.', 'P1')
    for key in ('investment_per_tpy','operating_per_tonne','savings_per_tonne','disruption_per_tonne'):
        add('cost.short_reference.'+key,c[key],'백만원/(t/년 감축능력)' if key=='investment_per_tpy' else '백만원/t 감축량','제품 예시·제외 가정',
            'UI에 있으나 단기 자동 비용에는 미사용; 장기 대표단가 방식에서 사용' if key=='investment_per_tpy' else '단기 비용 기본 활성',rep,
            key+'=',
            '초기 투자 10백만원/(t/년), 운영 1백만원/t. 절감·중단손실 0은 제외.',
            '단기는 capacity=0이므로 이 단가를 바꿔도 초기 투자액 0 유지. 직접 초기 투자 총액 입력은 별도로 유효.' if key=='investment_per_tpy' else
            '집행 인력·단속비·민간 운행 불편·생산 손실을 조사한 값 아님. 낮은 비용이나 무손실의 증거로 읽지 않음.', 'P1' if key=='investment_per_tpy' else 'P0')
    for key in ('incremental_price','vehicles_per_charger','charger_price'):
        add('cost.ev_purchase.'+key,e['ev'][key],{'incremental_price':'백만원/대','vehicles_per_charger':'대/기','charger_price':'백만원/기'}[key],
            '공개 가격의 사례' if key=='incremental_price' else '제품 예시',
            '추가 구입비 방식 선택 때; 기본 지원금 방식에서는 미사용',costs,'ev=dict(incremental_price=20.56',
            '2024 코나 두 모델 공개 판매가 차액20.56. 충전기10대당1기·2백만원은 예시.',
            '차종 전체 평균·동일 사양 자원비용 아님. 보조금 방식과 중복 합산하지 않음.', 'P2',e['ev']['source'])
    add('cost.zero_operating_savings',dict(ev_annual_operating=0,ev_annual_savings=0,industry_annual_savings=0),'백만원','제외 가정',
        '구매비 방식·산업시설 비용',costs,'annual_operating=0.',
        '운영비 차액·연료 절감·산업 절감액을 산정에서 제외.', '실제 무상 운영·무편익·사회적 비용 0의 실증 근거가 아님.', 'P1')
    add('economics.discount_pct',0,'%','제품 가정','장기 비용 기본; 단기는 할인 미적용','clicomap/planning/economics.py',"'discount_pct': 0.",
        '시간 할인 없이 합산하는 기본 조건.', '공식 사회적 할인율·지자체 재정 평가 지침을 적용한 값 아님.', 'P1')
    add('economics.manual_totals',None,'백만원','미입력','직접 총액 입력란','clicomap/planning/economics.py',"field: None",
        '누락은 None, 명시적인 0과 구별. 입력한 직접 총액이 자동 항목을 대체.', '비어 있는 비용이 무료를 뜻하지 않음.')
    road='clicomap/planning/road_comparison.py'
    add('road.relative_activity',dict(mode='uniform',weekday=1,weekend=.8,holiday=.6,months=[1]*12),'상대 비중',
        '제품 가정','도로이동 분석 선택; 기본 uniform에서는 평일·주말 차이 미사용',road,"profile=dict(mode='uniform'",
        'calendar 선택 시 전체 연도로 정규화하는 상대 활동량 예시.', '실제 교통량·요일 배출 패턴 미연결.', 'P1')
    add('road.compliance_bounds','[min(0.5,기준), 기준, max(0.95,기준)]','비율','민감도 설계',
        '도로이동 분석 선택',road,'return [min(.5, base)', '준수율 낮음·기준·높음의 가정 조합.', '신뢰구간·확률분포·실측 준수율이 아님.')
    add('compound.sensitivity',dict(activity=[.9,1,1.1],other=[.8,1,1.2]),'배율','민감도 설계','복합 분석 선택',
        'clicomap/planning/compound_comparison.py',"ranges={v:", '활동±10%, 참여·준수·효율·비용±20%의 상대 가정.', '관측에서 얻은 불확실성 범위 아님.')
    add('multi.activity',dict(weekday=1,weekend=1,holiday=1,monthly=[1]*12),'상대 비중','제품 가정','다물질 분석 선택',
        'clicomap/planning/multi_species.py','return dict(weekday=1.', '균등 배분. 선택 물질 외 미평가는 None으로 보존.', '지역·부문별 실측 시간 배분 미연결.')
    add('budget.long_grid',[0,25,50,75,100],'%','탐색 설계','장기 예산 탐색','clicomap/planning/long_term_candidates.py','GRID=',
        '유한 5단계 실행비율 조합. 비용은 입력한 100% 총공공지출에 선형 비례.', '전체 정책의 연속 최적해·실증 최적정책 아님. 규모의 경제 미반영.')
    add('budget.short_compliance_grid',[.5,.6,.7,.8,.9,1],'비율','탐색 설계','단기 예산 탐색',
        'clicomap/planning/candidate_explorer.py','compliance_grid=[i / 10', '준수율을 50~100%에서 유한 탐색.', '실제 준수율 분포·고정 확률 아님.')
    add('budget.short_costs',dict(setup=None,per_day=None,per_compliance_day=None),'백만원','미입력',
        '단기 예산 탐색','clicomap/planning/candidate_explorer.py','costs=dict(setup=None',
        '비용 근거 없는 자동 단가를 채우지 않음. 장기 탐색 예산·100% 비용도 기본 미입력.', '보고서의 검수용 100/200/2/1/2는 테스트 값이며 제품 기본값·현실 단가 아님.')
    add('period.defaults',dict(long_years='현재연도~+2; base+5 상한',short_days=7,short_max_days=30,projection_max_years=5),
        '년·일','제품 운영 범위','기본 활성',drafts,'year = min(max', '선택 범위를 제한하는 제품 계약.', '정책 효과가 5년 동안 검증됐거나 모든 비상조치가 7일이라는 근거가 아님.')
    add('history.before_after',dict(window=[-7,7],before=[-3,-1],after=[1,3]),'시행일 상대 일','표시·비교 설계',
        '단기 과거 사례','clicomap/data_access/policy_history.py',"('직전 3일', -3, -1)",
        '사용자 요청에 맞춘 전후 3일 평균. 해당 구간 완전 관측일 때만 평균 계산.', '3일이 정책 인과효과 식별에 충분하다는 근거가 아님.')
    add('history.neighbors',dict(radius_km=75,max_regions=5),'km·개','표시·분석 설계','주변 관측 비교',
        'clicomap/data_access/event_replay.py','distances.le(75)', '가까운 최대5지역의 관측 맥락을 함께 표시.', '비시행 대조군·인과적 spillover 범위가 아님. 180km screening과 별도 목적.')
    add('history.wind_direction_min',.1,'m/s','표시 설계','풍향 표시','clicomap/data_access/event_replay.py','math.hypot(u, v) < .1',
        '일평균 벡터가 거의 상쇄되면 풍향을 표시하지 않음.', '일중 실제 정온 여부를 확정하지 않음.')
    dynamics='clicomap/research_validation/input_dynamics.py'
    add('dynamics.lag_blocks',dict(day1=[1],day2=[2],day3_4=[3,4],day5_7=[5,6,7]),'이전 일','연구 설계',
        '관계·검증 상세 분석',dynamics,'BLOCKS =', '즉시·수일 지연 관계를 비교하는 사전 선택 범위.', '3~4일의 인과 지연을 미리 확정한 계수가 아님.')
    add('dynamics.ridge_alphas',[.1,1,10,100],'패널티 후보','연구 설계','관계·검증 상세 분석',dynamics,'ALPHAS =',
        '정규화 후보를 과거 선택기간에서 비교하며 회귀 계수 자체는 데이터로 추정.', '후보 숫자는 학습된 물리계수 아님. 미래 평가기간으로 튜닝하지 않음.')
    add('dynamics.min_pairs',90,'대응일','연구 품질 규칙','상관계수 표시',dynamics,'min_pairs=90',
        '상관 계산 최소 유효 대응일 수.', '유효 표본 독립성·인과성·통계적 유의성을 보장하는 숫자 아님.')
    features='clicomap/pipeline/improvement_features.py'
    add('v4.neighbor_feature',dict(radius_km=500,decay_km=150,calm_ms=.5,direction_power=2),'km·m/s·지수','연구 설계',
        '과거 v4의 주변·상풍 관측 feature',features,'base = np.exp(-distance / 150)',
        '전날 주변·상풍 농도를 거리와 방향으로 가중하는 입력 구성.',
        '학습 입력의 근사 범위이며 정책 인과 파급 범위 아님. 화면 주변75km·정책 screening180km와 목적이 다름.', 'P1')
    add('v4.relative_humidity_formula',dict(a=17.625,b=243.04),'계산식 상수','파생식·출처 보완 필요',
        '과거 v4 기상 feature',features,'17.625 * td',
        '일평균 기온·이슬점의 지수식으로 상대습도를 근사. 코드에 일평균 관측 습도와 다름을 명시.',
        '이 파일에는 공식 식의 원문 인용이 없음. 계수 출처·온도 유효범위를 보완해야 하며 정책 반응 계수로 읽지 않음.')
    v4='clicomap/research_validation/v4_revision.py'
    add('v4_revision.learner',dict(loss='poisson',learning_rate=.07,max_iter=220,max_leaf_nodes=31,min_samples_leaf=80,l2_regularization=5,random_state=1926),
        '알고리즘 설정','연구 설계·개발자료 선택','과거 v4 비교 재생; 정책 반응 계산에는 미사용',v4,"model=HistGradientBoostingRegressor",
        'v4와 같은 학습기를 유지해 시차 입력 추가를 통제 비교. 계수/트리 예측은 학습자료로 추정.', '수동 설정 자체가 관측된 환경 반응값은 아님. production_enabled=False 유지.')
    add('v4_revision.peak_candidate',dict(high_pm=35,rise=10,weight=1.5),'µg/m³·배율','연구 설계','별도 고농도 가중 후보',v4,'weights=np.where',
        '고농도·전일 대비 급등의 학습 손실 가중을 별도 후보로 비교.', '1.5배의 자연 기여도가 아님. 후보 선택·최종 평가를 구분.')
    add('v4_revision.rolling_range',dict(days=365,quantiles=[.05,.95],group_min=[60,120,200]),'일·분위수·행','연구 설계',
        '과거 예측 범위 재생',v4,'window_days=365', '이전 날짜의 out-of-sample 잔차로 지역/시도/전국 조건별 경험 범위 계산.',
        '명목90%가 실제90% 포함률을 보장하지 않음. 고농도 포함률 부족 별도 표시.', 'P1')
    add('v4_revision.selection_rule',dict(worsening_tolerance=1.02,score_weights=dict(all=.35,high=.35,rise=.30)),
        '비율·배율','연구 설계','개발연도 후보 선택',v4,"candidate['mae']<=baseline['mae']*1.02",
        '2023/2024 개발자료에서 전체·고농도·급등 오차에 사전 가중치로 후보를 비교.',
        '가중치가 실제 오염 기여도인 것은 아님. 최종 미사용기간의 성능을 별도 확인해야 함.')
    return rows


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer=csv.DictWriter(stream, fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


def independent_checks(records):
    """Reconcile report claims without the product's readiness/population helpers."""
    import numpy as np
    import pandas as pd
    boundary=json.loads((ROOT/'clicomap/data/static/sgg.geojson').read_text(encoding='utf-8'))
    codes={f['properties']['sgg_code'] for f in boundary['features']}
    geo_names=[f['properties']['sgg_name'] for f in boundary['features']]
    current_incheon_names=['제물포구','영종구','서해구','검단구']
    assert len(codes)==250 and codes=={r['region'] for r in records}
    stock=pd.read_parquet(ROOT/'clicomap/data/processed/capss_sector_yearly.parquet')
    source=stock.loc[stock.year.eq(2023)&stock.sector.isin(['에너지산업 연소','제조업 연소','생산공정'])]
    ready=set()
    for code,group in source.groupby('sgg_code'):
        values=group.nox_tpy.to_numpy()
        if len(group)==3 and group.sector.nunique()==3 and np.isfinite(values).all() and (values>=0).all():ready.add(code)
    actual={r['region'] for r in records if r['modes'].get('long_term',{}).get('industry_status')=='ready'}
    assert ready==actual
    context=json.loads((ROOT/'data/policy_targets/2026-10-15/regional_context.json').read_text(encoding='utf-8'))
    factories={r['region']:r for r in context['regions']}
    assert set(factories)==codes and all(r['factory_records']>0 for r in factories.values())
    with (ROOT/'data/municipal_population/population.csv').open(encoding='utf-8',newline='') as stream:
        population={r['sgg_code']:r for r in csv.DictReader(stream)}
    checked=0
    for r in records:
        for mode,m in r['modes'].items():
            if 'defaults' not in m:continue
            profile=m['defaults']['assessment']['representative'];p=population[r['region']]
            assert profile['population']==int(p['population_65_plus'])
            if mode=='short_term':assert m['defaults']['acute_health']['population']==int(p['population'])
            checked+=1
    derived=json.loads((ROOT/'data/korea_impact/derived.json').read_text(encoding='utf-8'))
    beta=next(r['beta_central_per_ug_m3'] for r in derived['coefficients'] if r['endpoint']=='stroke')
    assert math.isclose(beta,math.log(1.023)/10,rel_tol=1e-12)
    assert math.isclose(derived['valuation']['million_krw_per_statistical_death']['central'],700*114.18/94.861,rel_tol=1e-12)
    source_files=['clicomap/data/static/sgg.geojson','clicomap/data/processed/capss_sector_yearly.parquet',
        'data/policy_targets/2026-10-15/regional_context.json','data/municipal_population/population.csv','data/korea_impact/derived.json']
    return dict(method='Raw CAPSS rows and explicit three-sector completeness; boundary codes; registered-factory context; population CSV; independent log-risk arithmetic. Product assess_targets/population helper not reused.',
        inventory_year=2023,industry_complete_regions=len(ready),industry_complete_codes=sorted(ready),
        registered_factory_present_regions=len(factories),certified_absence_records=len(context['absence_evidence']),
        population_mode_checks=checked,beta_log_1_023_div_10=math.log(1.023)/10,vsl_700_times_cpi=700*114.18/94.861,
        current_incheon_check=dict(source_url='https://www.incheon.go.kr/IC01070101',source_review_date='2026-10-15',effective_date='2026-07-01',
            missing_names=[name for name in current_incheon_names if not any(name in old for old in geo_names)],
            scope='Named official Incheon reorganization compared to all app geography names; not a nationwide current-boundary crosswalk.'),
        source_files_sha256={f:sha256((ROOT/f).read_bytes()).hexdigest() for f in source_files})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipts',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    records=[json.loads(line) for path in sorted(args.receipts.glob('journeys-*.jsonl')) for line in path.read_text(encoding='utf-8').splitlines()]
    if len(records)!=250 or len({r['region'] for r in records})!=250:
        raise ValueError('Require exactly 250 distinct regional journey receipts')
    records.sort(key=lambda r:r['region']);regions=[];steps=[]
    for r in records:
        row=dict(region=r['region'],name=r['name'],status=r['status'],failure=r.get('failure',''),steps=len(r['steps']),seconds=r['total_seconds'],mode_retention=r.get('mode_retention',False))
        for mode in ('long_term','short_term'):
            m=r['modes'].get(mode,{});d=m.get('defaults',{});p=d.get('assessment',{}).get('representative',{});ctx=p.get('reference_pm25_context',{})
            for k in ('status','industry_status','industry_save_disabled','industry_calculated','ab_independent','a_reduction_tonnes','b_reduction_tonnes','json_import_keeps_calculation','stale_export_guard','budget_default_types_has_result','acute_population_matches_region'):
                row[mode+'_'+k]=m.get(k,'')
            row[mode+'_observed_reference_year']=ctx.get('year','');row[mode+'_reference_pm25']=p.get('reference_pm25','')
            row[mode+'_reference_mode']=ctx.get('mode','assumption');row[mode+'_age65']=p.get('population','')
            row[mode+'_all_age']=d.get('acute_health',{}).get('population','')
            row[mode+'_history_cases']=json.dumps(m.get('history_cases',[]),ensure_ascii=False)
            row[mode+'_budget_warning']=' | '.join(m.get('budget_default_types_warnings',[]))
        regions.append(row)
        steps.extend(dict(region=r['region'],step=s['step'],seconds=s['seconds'],errors=json.dumps(s['errors'],ensure_ascii=False),exceptions=json.dumps(s['exceptions'],ensure_ascii=False)) for s in r['steps'])
    write_csv(args.output/'regional_flows.csv',regions)
    write_csv(args.output/'flow_steps.csv',steps)
    catalog=parameter_catalog();write_csv(args.output/'parameter_catalog.csv',catalog)
    summary=dict(regions=len(records),passed=sum(r['status']=='passed' for r in records),failed=[dict(region=r['region'],failure=r.get('failure'),traceback=r.get('traceback')) for r in records if r['status']!='passed'],
        steps=len(steps),parameter_rows=len(catalog),industry_ready=sum(r['modes'].get('long_term',{}).get('industry_status')=='ready' for r in records),
        sum_journey_seconds=sum(r['total_seconds'] for r in records),
        scope='250 real-input AppTest sessions, each long/short default NOx journeys; browser QA recorded separately in report; not exhaustive all inputs or live APIs',
        status_meaning='Passed means observed behavior matched checked contracts, including expected missing-data blocks. It does not mean every policy is available or empirically validated in every region.',
        manifests=[json.loads(p.read_text(encoding='utf-8')) for p in sorted(args.receipts.glob('manifest-*.json'))])
    summary['independent_checks']=independent_checks(records)
    files=['regional_flows.csv','flow_steps.csv','parameter_catalog.csv']
    files += [p.relative_to(args.output).as_posix() for p in sorted((args.output/'screenshots').glob('*.png'))]
    if (args.output/'short_cost_control.json').exists():files.append('short_cost_control.json')
    summary['outputs_sha256']={f:sha256((args.output/f).read_bytes()).hexdigest() for f in files}
    sources={ROOT/item['source_file'] for item in catalog}
    sources.update([Path(__file__).resolve(),ROOT/'scripts/research/audit_regional_user_flows.py',ROOT/'scripts/research/audit_short_cost_control.py'])
    summary['source_hash_normalization']='UTF-8 text decoded with universal newlines, then encoded as UTF-8 (LF)'
    summary['source_sha256']={p.relative_to(ROOT).as_posix():sha256(p.read_text(encoding='utf-8').encode('utf-8')).hexdigest() for p in sorted(sources)}
    (args.output/'manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('manifests','source_sha256','outputs_sha256')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
