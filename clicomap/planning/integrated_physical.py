"""Project existing engineering calculations into the common joint emission ledger.

The source model is replayed with its frozen input snapshots. Grid scenarios
share one policy cost record; they are not separate installations or choices.
"""
from copy import deepcopy
from .documents import fingerprint
from .combustion import assess as combustion_assess
from .integrated_policy import CONDITIONS
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='integrated_combustion_case_v1'


def assess_combustion_joint(data,site,power,actuals,request):
    req=deepcopy(request)
    case_id=req.pop('case_id');profiles=req.pop('profile_ids')
    native=combustion_assess(case_id,data,site,power,actuals,profiles,**req)
    ledger=[]
    for profile in native['selected_grid']:
        for species in SPECIES:
            row=next((x for x in native['rows'] if x['profile_id']==profile['id'] and x['pollutant']==species),None)
            direct=None if row is None else row['conditional_outlet_replaced_kg']
            upstream=None if row is None else row['upstream_change_kg']
            net=None if row is None else row['conditional_net_replaced_kg']
            ledger.append(dict(scenario_id=profile['id'],scenario_label=profile['label'],pollutant=species,
                onsite_replaced_tonnes=None if direct is None else direct/1000,
                upstream_change_tonnes=None if upstream is None else upstream/1000,
                reduction_tonnes=None if net is None else net/1000,
                status='unassessed_species' if row is None else 'conditional_mass_balance' if net is not None else 'missing_required_boundary',
                source_note='해당 물질 연소·계통계수 미연결' if row is None else row['grid_status'],
                missing=['해당 물질의 현장·상류 계수 미확보'] if row is None else deepcopy(row['missing'])))
    review=native['activity']['investment_review']
    costs=dict(policy_id=case_id,policy_cost_count=1,
        reported_investment_krw=None if review is None else review['investment_krw'],
        reported_formula_energy_saving_krw_year=None if review is None else review['formula_energy_saving_krw_year'],
        actual_installation_payment_krw=None,actual_annual_om_krw=None,net_present_cost_krw=None,
        basis='동일 사례 투자 보고·에너지 차액 재계산. 실제 지급·전체 O&M 미확보. 발전원 대용 시나리오나 물질 수만큼 비용을 곱하지 않음.')
    stages=[dict(stage='emissions',status='partial',reason='기존 연소·전력 물질수지의 NOx·PM2.5와 상류 증감. 나머지7종은 미평가.'),
        dict(stage='concentration',status='missing',reason='현장·발전원 위치·기간·격자와 공동 화학반응 자료 미연결'),
        dict(stage='exposure',status='missing',reason='공동 농도 반응과 수용 인구 미연결'),
        dict(stage='health',status='missing',reason='같은 농도·기간·연령의 건강 반응 미연결'),
        dict(stage='welfare',status='missing',reason='실제 전체 현금흐름·건강편익·가치평가 미확보')]
    doc=dict(schema=1,kind='integrated_physical_case',model=VERSION,request=deepcopy(request),
        title=native['title'],native_result=native,
        source_snapshot=dict(combustion=deepcopy(data),site=deepcopy(site),power=deepcopy(power),actuals=deepcopy(actuals)),
        species_ledger=ledger,costs=costs,stages=stages,
        conditions=[*CONDITIONS,'발전원 계수들은 서로 다른 대용 시나리오이며 자유롭게 선택·조달 가능한 정책 후보라는 뜻은 아닙니다.',
            '대체 연소분과 추가 전력분의 증분 경계입니다. 시설 전체의 기준·대안 총배출량을 확보한 것은 아닙니다.'],
        ambient_concentration=None,health_benefit=None,policy_effect_validated=False)
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal:raise ValueError('공동 물질수지 기록이 변경됐습니다.')
    source=doc['source_snapshot']
    expected=assess_combustion_joint(source['combustion'],source['site'],source['power'],source['actuals'],doc['request'])
    if expected!=doc:raise ValueError('원래 물리모형과 공동 배출·비용 원장이 일치하지 않습니다.')
    return doc


def matrix_rows(doc):
    profiles=doc['native_result']['selected_grid']
    return [dict(물질=s,**{p['label']:next(r['reduction_tonnes'] for r in doc['species_ledger'] if r['pollutant']==s and r['scenario_id']==p['id']) for p in profiles}) for s in SPECIES]
