"""Site trends are descriptive; permit forecasts and assumed finance are separate."""
from copy import deepcopy
import math

VERSION='field-costs-v1'

def _number(v,label,*,maximum=None,signed=False):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or (v<0 and not signed) or (maximum is not None and v>maximum):
        raise ValueError(label+'의 유한한 범위·단위를 확인하세요.')
    return v


def capital_recovery_factor(years,rate):
    if isinstance(years,bool) or not isinstance(years,int) or not 1<=years<=50:raise ValueError('분석기간은1~50년 정수입니다.')
    _number(rate,'할인율',maximum=1)
    return 1/years if rate==0 else rate/-math.expm1(-years*math.log1p(rate))


def control_upgrade(before,after,mass_kg=None,*,mass_basis='baseline_outlet',confirmed=False):
    """Do not mistake an already controlled baseline outlet for uncontrolled input."""
    _number(before,'기준 방지효율',maximum=1);_number(after,'개선 방지효율',maximum=1)
    if mass_basis not in ['baseline_outlet','uncontrolled_inlet']:raise ValueError('기준 질량 경계를 선택하세요.')
    relative=None if before==1 else (after-before)/(1-before)
    inlet=baseline=post=delta=None
    if mass_kg is not None:
        _number(mass_kg,'사용자 기준 질량')
        if confirmed is not True:raise ValueError('같은 물질·호기·가동조건의 질량 가정을 확인하세요.')
        if mass_basis=='baseline_outlet' and before==1:raise ValueError('효율100%의 후단값으로 방지 전 질량을 역산할 수 없습니다.')
        inlet=mass_kg if mass_basis=='uncontrolled_inlet' else mass_kg/(1-before)
        baseline=_number(inlet*(1-before),'조건부 기준 후단')
        post=_number(inlet*(1-after),'조건부 개선 후단')
        delta=_number(baseline-post,'조건부 차이',signed=True)
    return dict(before=before,after=after,efficiency_point_change=after-before,
        relative_baseline_outlet_reduction=relative,mass_basis=mass_basis,assumed_mass_kg=mass_kg,
        assumed_inlet_kg=inlet,conditional_baseline_outlet_kg=baseline,conditional_post_outlet_kg=post,
        conditional_reduction_kg=delta,observed_reduction_kg=None,
        status='물리경계 식·가정. 허가 효율은 부하별 현장 성능곡선 아님')


def trends(site,before_year,after_year):
    annual={r['year']:r for r in site['annual']}
    if type(before_year) is not int or type(after_year) is not int or before_year not in annual or after_year not in annual or before_year>=after_year:
        raise ValueError('확보한 이전·이후 연도를 순서대로 선택하세요.')
    b=annual[before_year];a=annual[after_year];rows=[]
    for key,label in [('nox_t','NOx'),('sox_t','SOx'),('pm_unresolved_t','원문 먼지PM (입경 미확정)'),('total_air_reported_t','원문 대기물질 합계')]:
        delta=b[key]-a[key]
        rows.append(dict(pollutant=label,before_t=b[key],after_t=a[key],reported_difference_t=delta,
            reported_reduction_fraction=None if b[key]==0 else delta/b[key],causal_reduction_kg=None))
    series=[]
    for r in site['annual']:
        series.append(dict(year=r['year'],nox_t=r['nox_t'],sox_t=r['sox_t'],pm_unresolved_t=r['pm_unresolved_t'],
            pm25_t=None,total_air_reported_t=r['total_air_reported_t'],energy_tj=r['energy_tj'],
            energy_display_tj=r['energy_display_tj'],nox_kg_per_total_energy_tj=r['nox_t']*1000/r['energy_tj'],
            status='연간 공개 보고값의 기술통계; 연료별 EF·기술 인과효율 아님'))
    return dict(before_year=before_year,after_year=after_year,rows=rows,series=series,
        energy_change_tj=a['energy_tj']-b['energy_tj'],causal_effect_verified=False)


def assess(data,project_ids,*,before_year=2019,after_year=2020,years=10,discount_rate=.045,
           confirmed=False,forecast_confirmed=False,cost_timing_confirmed=False,
           annual_incremental_om=None,control_scenario=None):
    if confirmed is not True:raise ValueError('연간보고·허가예상·보고투자·가정의 경계를 확인하세요.')
    factor=capital_recovery_factor(years,discount_rate)
    projects={p['id']:p for p in data['projects']['projects']}
    if not project_ids or len(project_ids)!=len(set(project_ids)) or set(project_ids)-set(projects):
        raise ValueError('중복 없이 확보한 사업을 선택하세요.')
    om={k:None for k in project_ids} if annual_incremental_om is None else annual_incremental_om
    if set(om)!=set(project_ids):raise ValueError('선택한 사업별 증분 O&M 가정을 구분하세요.')
    for v in om.values():
        if v is not None:_number(v,'증분 O&M',signed=True)
    trend=trends(data['site'],before_year,after_year);rows=[];controls=[]
    for pid in project_ids:
        p=projects[pid];cap=p['reported_total_investment_krw']
        annual=None if cost_timing_confirmed is not True else _number(cap*factor,'설치비 연간화')
        denominator=None if forecast_confirmed is not True else p['permit_forecast_nox_t_year']*1000
        conditional_annual=None if annual is None or om[pid] is None else _number(annual+om[pid],'조건부 연간 비용',signed=True)
        rows.append(dict(project_id=pid,project=p['label'],reported_capex_krw=cap,
            reported_forecast_t_year=p['permit_forecast_nox_t_year'],assumed_annualized_capex_krw=annual,
            assumed_incremental_om_krw_year=om[pid],conditional_annual_cost_krw=conditional_annual,
            forecast_capex_only_krw_per_kg=None if annual is None or denominator is None else annual/denominator,
            forecast_scenario_cost_krw_per_kg=None if conditional_annual is None or denominator is None else conditional_annual/denominator,
            actual_annual_om_krw=None,actual_cost_per_kg_krw=None,source_id=p['source_id'],locator=p['locator'],
            missing=[n for n,missing in [('역사 명목 설치비를 공통0시점에 놓는 가정',cost_timing_confirmed is not True),
                ('89일 허가 예상감축 지속·추가성 가정',forecast_confirmed is not True),('연간 증분 O&M 가정 미입력',om[pid] is None)] if missing]))
        for g in p['control_groups']:
            controls.append(dict(group_id=g['id'],label=g['label'],project_id=pid,
                **control_upgrade(g['before'],g['after'])))
    custom=None
    if control_scenario is not None:
        required={'group_id','mass_basis','mass_kg','confirmed'}
        if set(control_scenario)!=required:raise ValueError('호기군·질량·분모·확인을 함께 입력하세요.')
        matches=[r for r in controls if r['group_id']==control_scenario['group_id']]
        if len(matches)!=1:raise ValueError('선택 사업의 호기군을 지정하세요.')
        g=matches[0]
        custom=dict(group_id=g['group_id'],label=g['label'],**control_upgrade(g['before'],g['after'],
            control_scenario['mass_kg'],mass_basis=control_scenario['mass_basis'],confirmed=control_scenario['confirmed']))
    total_cap=sum(r['reported_capex_krw'] for r in rows)
    total_annual=None if cost_timing_confirmed is not True else sum(r['assumed_annualized_capex_krw'] for r in rows)
    forecast_mass=None if forecast_confirmed is not True else sum(r['reported_forecast_t_year'] for r in rows)*1000
    scenario_total=None if any(r['conditional_annual_cost_krw'] is None for r in rows) else sum(r['conditional_annual_cost_krw'] for r in rows)
    return dict(schema=1,kind='matched_site_projects',version=VERSION,title='용인지사 버너 투자·허가 예상·연간 실적 비교',
        inputs=dict(project_ids=list(project_ids),before_year=before_year,after_year=after_year,years=years,discount_rate=discount_rate,
            confirmed=True,forecast_confirmed=forecast_confirmed,cost_timing_confirmed=cost_timing_confirmed,
            annual_incremental_om=deepcopy(om),control_scenario=deepcopy(control_scenario)),
        trend=trend,project_rows=rows,controls=controls,custom_control=custom,
        totals=dict(reported_distinct_capex_krw=total_cap,assumed_annualized_capex_krw=total_annual,
            permit_forecast_kg_year=forecast_mass,conditional_annual_cost_krw=scenario_total,
            forecast_capex_only_krw_per_kg=None if total_annual is None or forecast_mass is None else total_annual/forecast_mass,
            forecast_scenario_cost_krw_per_kg=None if scenario_total is None or forecast_mass is None else scenario_total/forecast_mass),
        source_snapshot=deepcopy(data['site']),selected_projects=[deepcopy(projects[p]) for p in project_ids],
        contract_review=deepcopy(data['contracts']),source_versions=deepcopy(data['versions']),source_manifest_snapshot=deepcopy(data['manifest']),
        capital_recovery_factor=factor,actual_annual_om_krw=None,observed_npv_krw=None,actual_cost_per_kg_krw=None,
        pm25_reduction_kg=None,health_benefit_krw=None,causal_effect_verified=False,
        formulas=['연간 보고 차이 = 이전 보고량 − 이후 보고량. 인과효과 아님.',
            '설치비 연간화 = 보고 설치비 × r/[1−(1+r)^(-n)]; r=0이면 설치비/n.',
            '조건부 원/kg = (가정 설치비 연간화 + 입력 증분O&M) / 허가89일 예상감축 kg/년.',
            '고정 유입 조건: 후단기준 감축비 = (η후−η전)/(1−η전), 방지 전 기준은η후−η전.'],
        limitations=deepcopy(data['site']['limitations'])+deepcopy(data['site']['confounders'])+[
            '모든 설치비를 공통0시점의 역사 명목액으로 놓는 가정; 연도별 물가·실지급·부가세·교체·잔존·보조금 미반영.',
            '허가 예상감축의89일 가동·지속·추가성은 사용자 가정. 관측 전후 차이와 합산하거나 분모를 교체하지 않음.',
            '조건부 비용의 O&M0도 명시적 가정. 낙찰 단가표시값은 연간 정산·전체 O&M이 아님.',
            '효율 경계 변환은 물리식이며 질량은 선형·고정효율 가정이다. 부하·온도별 검증된 연소함수 아님.'])
