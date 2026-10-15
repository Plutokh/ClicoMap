"""Expose the provenance and applicability of active scalar assumptions."""
from .representative import default_profile, default_cost_profile
from .activity_costs import default_profile as activity_defaults


def parameter_rows(draft):
    rows = []
    def add(name, value, unit, status, source, limit):
        rows.append(dict(parameter=name, value=value, unit=unit, evidence=status, reference=source, applicability=limit))
    for field, label, unit in [('activity','활동량 연 증감','%'),('factor','배출계수 연 증감','%'),
                               ('max_km','주변지표 최대 거리','km'),('decay_km','주변지표 거리 감쇠','km'),('spill','주변 전달 비율','비율')]:
        if field in draft:
            add(label, draft[field], unit, '시나리오 가정·실증 미검증', '앱 입력값; 실측 교정 또는 적용 가능한 연구 계수 없음',
                '0% 증감은 재고 유지. 거리·전달 값은 배출 노출지표이며 PM 농도·국외 기여율·정책 인과 효과가 아님')
    p = draft.get('assessment', {}).get('representative')
    if p:
        base = default_profile(); c = p.get('reference_pm25_context', {})
        add('기준 PM2.5', p['reference_pm25'], 'µg/m³', '지역 과거 실측' if c.get('mode')=='observed' else '직접 입력·참고 가정',
            f'{c.get("source", "앱 초기값 20")}; {c.get("year", "연도 미확인")}; {c.get("source_url", "")}',
            '관측률 75% 이상인 최근 연평균만 자동 적용. 평가연도 예보·정책 미시행 반사실이 아님')
        for field, name, unit in [('full_reduction_pm25','참고 농도 감소','µg/m³'),('emission_scale_tpy','농도 환산 배출규모','t/년')]:
            add(name, p[field], unit, '임의 선형 환산·실증 미검증', p['assumption_source'],
                '두 값의 비는 지역·물질·기간별 실증 계수가 아님. 국가 CMAQ zero-out 값으로 대체 불가. 독립 농도모형 결과 필요')
        for field, name, unit, source in [('beta','장기 건강 β','1/(µg/m³)','health_source'),
                ('baseline_rate','기저 사망률','명/10만명/년','baseline_source'),('vsl','통계적 사망 가치','백만원','value_source')]:
            add(name,p[field],unit,'국내 연구·통계 참고' if p[field]==base[field] else '사용자 수정·출처 확인 필요',p[source],
                '65세 이상 뇌졸중 사망·연평균 노출, 2024 가격. 전국 기저율·VSL의 지역 이전 가정 포함; 단기 결과와 합산 불가')
        context=p.get('population_context',{})
        add('평가 인구',p['population'],'명','지역 인구 통계' if context.get('mode')=='regional' else '직접 입력·표준인구 가정',
            context.get('source_url','앱 표준인구 100,000명'), '주민등록 65세 이상·기준월 고정. 외국인 제외·장래인구 예측 아님')
    acute=draft.get('acute_health')
    if acute:
        from .acute_health import RISK_SOURCE, BASELINE_SOURCE, VSL_SOURCE
        for field,unit,source,limit in [
            ('rr_per_10','RR/10µg/m³',RISK_SOURCE,'국내 7도시 전 연령 비사고 사망, 당일·전일 평균 노출'),
            ('rr_low','RR/10µg/m³',RISK_SOURCE,'역학계수 범위의 하한; 정책효과 신뢰구간 아님'),
            ('rr_high','RR/10µg/m³',RISK_SOURCE,'역학계수 범위의 상한; 정책효과 신뢰구간 아님'),
            ('annual_deaths_per_100k','명/10만명/년',BASELINE_SOURCE,'2024 전국 외인 제외 근사율; 지역·계절 보정 없음'),
            ('vsl_million_krw','백만원',VSL_SOURCE,'2015 VSL을 CPI로 2024 가격 환산; 지역 지불의사 추정 아님'),
            ('pm25_per_1000_tpy','µg/m³/1000t·년','실증 근거 없음','배출→단기 노출의 임의 선형 환산, 실제 정책 반응으로 사용 불가')]:
            add('단기 '+field,acute[field],unit,'임의 환산·실증 미검증' if field=='pm25_per_1000_tpy' else '연구 참고·현재 입력 확인 필요',source,limit)
    costs=draft.get('decision_support',{}).get('economics',{})
    if costs.get('enabled'):
        for field,value in costs.get('representative',{}).items():
            if field in ('version','source','price_year'):continue
            add('감축량 비용 '+field,value,'백만원/(감축량 또는 능력)','예시 단가·제외 가정',default_cost_profile()['source'],
                '절감·중단손실 0은 비용 없음의 증거가 아님. 실제 증분 집행비·자원비·지체량 필요')
        a=costs.get('activity',{})
        if a:
            defaults=activity_defaults()
            for group in ('ev','industry'):
                for field,value in a[group].items():
                    if field in ('source','equipment','capacity_unit'):continue
                    factual=group=='ev' and field=='incremental_price' and value==defaults[group][field]
                    add(group+' '+field,value,'프로필에 명시된 대수·용량·백만원·%',
                        '한 차종 공개가격 참고' if factual else '설비·운영 예시 또는 직접 입력',a[group]['source'],
                        '2024 차종 가격차는 실제 추가 사회적 비용이 아님. 산업 단가·규모·설치비20%·유지비3%는 견적 근거 미확보')
            row=a['regions'].get(draft['region'],{})
            for field,source in [('vehicles','vehicle_source'),('sites','site_source')]:
                if field in row:add('대상 '+field,row[field],'대/곳','인구비례 추정 또는 예시·직접 입력',row[source],
                    '전국 평균 차량수를 지역 인구에 곱한 추정은 실제 등록대수 아님. 사업장 100곳은 예시')
            subsidy=a.get('ev_subsidy',{})
            if subsidy:
                for field in ('national','local'):
                    add('EV 지원금 '+field,subsidy[field],'백만원/대','특정 연도·지역 최대액 참고 또는 직접 입력',subsidy['source'],
                        '2024 서울 승용차 최대액 6.9+1.5. 다른 지역·차종·연도 평균으로 자동 이전 불가. 재정 이전을 사회적 자원비로 합산 불가')
    for plan in ('reference','A','B'):
        for i,policy in enumerate(draft.get('plans',{}).get(plan,[])):
            for field in ('eligible_fraction','efficiency','compliance_fraction','activity_reduction_fraction','time_activity_fraction'):
                if field in policy:
                    add(f'{plan} 대책{i+1} {field}',policy[field],'비율','시행 입력·정의 또는 가정; 관측 이행 검증 필요',
                        policy.get('assumption_note','') or policy.get('shutdown_source','입력 근거 미기록'),
                        '시설 효율 70%·준수율100%·시간 배분·대상 대표성은 실제 배출 감축과 다를 수 있음. 2부제50%는 설계 정의')
    return rows
