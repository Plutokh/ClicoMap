"""Native-unit calculations from published Korean records.

Published aggregates and engineering scenarios remain distinct. This adapter
never invents flow from annual mass, replaces PM with CO2, or allocates a
different project's expenditure to the selected facility.
"""
from copy import deepcopy
import math

from .policy_workspace import parameter_rows, calculate

VERSION='domestic-cases-v1'


def observed(case):
    obs=case['observations']
    values=[]
    def add(label,value,unit,formula):
        if not math.isfinite(value): raise ValueError('국내 사례 계산값이 유한하지 않습니다.')
        values.append(dict(label=label,value=value,unit=unit,formula=formula))
    model=case['model']
    if model=='stack':
        for p in ('NOx','SOx','total_dust'):
            b,a=obs['baseline'][p],obs['after'][p]
            add(p+' 보고 총량 감소',b-a,'kg/각 연도','2013년 보고 총량 − 2015년 보고 총량; 음수는 증가')
            add(p+' 배출집약도 감소율',100*(1-(a/obs['after_generation_mwh'])/(b/obs['baseline_generation_mwh'])),
                '%','1 − (2015 kg/MWh)/(2013 kg/MWh); 인과효과 아님')
        add('기준선 실제 발전량',obs['baseline_generation_mwh'],'MWh/2013','동일 기력 발전소 공시 실적')
        add('이후 실제 발전량',obs['after_generation_mwh'],'MWh/2015','동일 기력 발전소 공시 실적')
    elif model=='heat':
        rows=obs['months']
        sh=sum(r['sh_kwh'] for r in rows);dhw=sum(r['dhw_kwh'] for r in rows);power=sum(r['power_kwh'] for r in rows)
        add('공간난방 열량 합계',sh,'kWh열','표5 월별 SH 합계')
        add('급탕 열량 합계',dhw,'kWh열','표5 월별 DHW 합계')
        add('보고 소비전력 합계',power,'kWh전기','표5 월별 전력 합계; 난방·급탕·대기전력 분리 불가')
        add('총 공급열 / 보고 소비전력', (sh+dhw)/power,'열/전기','(SH + DHW) / 보고 전력; 논문 평균 SH COP와 구별')
        modeled=sum(r['sh_kwh']/r['sh_cop'] for r in rows if r['sh_kwh']>0)
        add('월별 COP로 역산한 공간난방 전력',modeled,'kWh전기','Σ Q_SH월/COP_SH월; 반올림된 COP 사용; 계량 전력 아님')
        add('논문 표7 열량과 표5 합계 차이',obs['table7_heat_kwh']-sh-dhw,'kWh열','표7 − (표5 SH + DHW); 자동 보정하지 않음')
    elif model=='shore':
        energy=sum(obs['berth_mwh'].values())*1000
        add('보고 연간 AMP 공급전력',energy,'kWh전기','(관공서 232 + 해경 653) MWh × 1000')
        add('보고서 CO2eq 산정 재현',energy*obs['report_co2_factor'],'kgCO2eq',
            '공급전력 × 보고서 계수 0.4653 kgCO2eq/kWh; PM·NOx 효과 아님')
    elif model=='indoor':
        add('실제 교실 면적',obs['area_m2'],'m²','원연구 두 교실 동일 면적; 천장 높이 미확보')
        add('닫힌 창의 침기량 보고값',obs['closed_infiltration_m3h'],'m³/h','CO2 감쇠 측정 기반; 2022-11-07 교실2')
        add('2023-01-03 교실2 기계환기량',obs['ventilation_m3h'],'m³/h','표1(b); 공기청정기 CADR와 합산해 인증 CADR로 표시하지 않음')
        add('챔버 CADR×실 공간 혼합계수',obs['stated_cadr_m3h']*obs['mixing_factor'],'m³/h',
            '324 × 0.5; 원연구의 챔버 CADR와 공간 혼합계수 결합; 독립 현장 검증값 아님')
        add('창 개방/폐쇄 침기량 비',obs['open_infiltration_m3h']/obs['closed_infiltration_m3h'],'배','교실2 창 개방207 / 폐쇄16; 동일 기상 측정 조건')
    else: raise ValueError('지원하는 국내 사례 모델이 아닙니다.')
    return dict(case_id=case['id'],model=model,status='published_record_calculation_not_causal_effect',
                values=values,actual_policy_effect_verified=False,ambient_health_effect_available=False,
                cost_npv=None,cost_reason='대상 사업·기간·부담주체가 일치하는 전체 현금흐름 미확보')


def heating_bins(case):
    """Two harmonic COP bins preserve Q/COP from all observed monthly rows."""
    rows=case['observations']['months']
    groups=[[r for r in rows if r['sh_kwh']>0 and r['outdoor_c']<=3],
            [r for r in rows if r['sh_kwh']>0 and r['outdoor_c']>3]]
    heat=[sum(r['sh_kwh'] for r in g) for g in groups]
    cops=[q/sum(r['sh_kwh']/r['sh_cop'] for r in g) for q,g in zip(heat,groups)]
    return dict(heat=sum(heat)*.0036,cold_share=heat[0]/sum(heat),cold_cop=cops[0],warm_cop=cops[1])


def conditional(case, *, confirmed=False):
    if confirmed is not True: raise ValueError('대용값·가정과 평가 경계를 확인하세요.')
    model=case['model']
    rows=deepcopy(case['scenario_parameters'])
    expected=parameter_rows(model)
    if len(rows)!=len(expected) or any(any(r.get(k)!=e[k] for k in ('parameter','label','unit')) for r,e in zip(rows,expected)):
        raise ValueError('사례 변수·단위가 모델 계약과 일치하지 않습니다.')
    if any(r['status'] not in ('미확보','대용값','가정') or
           (r['value'] is not None and r['status']=='미확보') or
           (r['status']=='대용값' and not r['source_id']) for r in rows):
        raise ValueError('대용값·가정·미확보의 구분과 출처를 확인하세요.')
    missing=[r['label'] for r in rows if r['value'] is None]
    if missing:
        return dict(case_id=case['id'],status='not_calculated_missing_inputs',missing=missing,values={})
    # These are future/comparison scenarios. Even published parameters are proxies
    # when transferred to this constructed scenario, not observed policy effects.
    legacy=[]
    for spec,row in zip(parameter_rows(model),rows):
        legacy.append(dict(spec,value=row['value'], evidence='가정' if row['status']=='가정' else '대용값',
                           source=row['note']+'; 근거 '+str(row.get('source_id'))))
    result=calculate(model,legacy,confirmed=True)
    return dict(result,case_id=case['id'],published_input_ledger=rows)


def report(case,source_versions, *, include_scenario=False,confirmed=False):
    return dict(schema=1,kind='domestic_policy_case',version=VERSION,case=deepcopy(case),
                observed_calculation=observed(case),
                conditional_scenario=conditional(case,confirmed=confirmed) if include_scenario else None,
                source_versions=deepcopy(source_versions),
                interpretation='공개 보고·실증값의 재계산이며 인과효과 검증 아님. 비용 원장의 타 사업·연도·범위 금액을 자동 합산하지 않음.')
