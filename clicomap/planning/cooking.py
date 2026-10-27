"""Separate concentration pairs from explicit generation/capture/duct/device mass balances."""
from copy import deepcopy
import math

VERSION='cooking-v1'
POLLUTANTS={'PM25':'PM2.5','PM10':'PM10','TMP':'TMP(원문 총입자 표기)'}
EVIDENCE=('가정','대용값','사용자 제공 관측(미검증)')
KEYS={'question','mode','site_id','pollutant','segments','efficiency_transfer_confirmed','context_note',
      'incremental_cost_krw','cost_note','confirmed'}
SIDE_KEYS=('generated_kg','capture_pct','duct_delivery_pct','device_efficiency_pct','efficiency_record_id')
SEGMENT_KEYS={'label','evidence','note'}|{p+'_'+k for p in ('base','policy') for k in SIDE_KEYS}


def _text(value,label,required=True):
    if not isinstance(value,str) or len(value)>4000 or (required and not value.strip()):
        raise ValueError(label+'의 설명을4,000자 이내로 입력하세요.')


def _number(value,label,maximum=1e12):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=maximum:
        raise ValueError(label+'의 유한한 값·범위·단위를 확인하세요.')


def _sum(rows,key):
    return None if any(row[key] is None for row in rows) else sum(row[key] for row in rows)


def _side(segment,prefix,pm,pairs,transfer_confirmed):
    x={k:segment[prefix+'_'+k] for k in SIDE_KEYS}
    issues=[];reference=None
    rid=x['efficiency_record_id']
    if rid is not None:
        if not isinstance(rid,str) or rid not in pairs:raise ValueError('제거율 관측ID를 확인하세요.')
        reference=deepcopy(pairs[rid])
        if reference['pollutant']!=pm:raise ValueError('선택 입도가 다른 제거율은 전용할 수 없습니다.')
        if x['device_efficiency_pct'] is not None:raise ValueError('수동 제거분율과 관측 전용을 동시에 입력하지 마세요.')
        if transfer_confirmed is not True:raise ValueError('발표 농도제거율의 질량분율 전용 가정을 별도로 확인하세요.')
        x['device_efficiency_pct']=reference['reported_device_concentration_reduction_pct']
    for key in SIDE_KEYS[:-1]:
        if x[key] is None:issues.append(prefix+'_'+key+' 미확보')
        else:_number(x[key],prefix+'_'+key,1e12 if key=='generated_kg' else 100)
    out=dict(issues=issues,input_resolved=deepcopy(x),efficiency_reference=reference)
    metrics=('generated_kg','hood_captured_kg','uncaptured_kg','duct_retained_kg','device_inlet_kg',
             'device_collected_kg','device_outlet_kg','untreated_pathway_kg','retained_total_kg')
    if issues:
        out.update({k:None for k in metrics});return out
    g=x['generated_kg'];c=x['capture_pct']/100;t=x['duct_delivery_pct']/100;e=x['device_efficiency_pct']/100
    captured=g*c;uncaptured=g*(1-c);duct=captured*(1-t);inlet=captured*t
    collected=inlet*e;outlet=inlet*(1-e)
    out.update(generated_kg=g,hood_captured_kg=captured,uncaptured_kg=uncaptured,duct_retained_kg=duct,
        device_inlet_kg=inlet,device_collected_kg=collected,device_outlet_kg=outlet,
        untreated_pathway_kg=uncaptured+outlet,retained_total_kg=duct+collected)
    return out


def assess(data,request):
    if not isinstance(request,dict) or set(request)!=KEYS:raise ValueError('조리매연 입력 항목을 확인하세요.')
    r=deepcopy(request)
    if r['confirmed'] is not True:raise ValueError('관측·포집·장치제거·가정의 경계를 확인하세요.')
    for key in ('question','context_note','cost_note'):_text(r[key],key,key!='cost_note')
    if not isinstance(r['pollutant'],str) or r['pollutant'] not in POLLUTANTS:raise ValueError('하나의 입도를 선택하세요.')
    if type(r['efficiency_transfer_confirmed']) is not bool:raise ValueError('농도제거율 전용 여부를 명시하세요.')
    if not isinstance(r['segments'],list):raise ValueError('조리매연 구간 목록을 확인하세요.')
    if r['incremental_cost_krw'] is not None:
        _number(r['incremental_cost_krw'],'추가비용 원',1e15);_text(r['cost_note'],'비용 기간·가격시점·항목·근거')
    result=dict(actual_installation_paid_krw=None,actual_incremental_om_paid_krw=None,
        actual_observed_mass_removed_kg=None,causal_outdoor_pm_reduction_kg=None,
        outdoor_released_mass_kg=None,indoor_pm25_change_ug_m3=None,health_benefit_krw=None,full_net_benefit_krw=None,
        assumed_incremental_cost_krw=r['incremental_cost_krw'])
    if r['mode']=='observations':
        sites={site['id'] for site in data['records']['sites']}
        if not isinstance(r['site_id'],str) or r['site_id'] not in sites|{'all'} or r['segments'] or r['efficiency_transfer_confirmed']:
            raise ValueError('공개 관측은 현장·입도를 선택하고 시나리오·효율 전용을 비워 두세요.')
        episodes={e['id']:e for e in data['records']['episodes']}
        rows=[]
        for pair in data['records']['pairs']:
            if pair['pollutant']!=r['pollutant'] or (r['site_id']!='all' and pair['site_id']!=r['site_id']):continue
            ratio=(1-pair['outlet_mg_m3']/pair['inlet_mg_m3'])*100
            rows.append(dict(pair,episode=deepcopy(episodes[pair['episode_id']]),
                recalculated_rounded_concentration_reduction_pct=ratio,
                reported_minus_recalculated_pp=pair['reported_device_concentration_reduction_pct']-ratio))
        n=len(rows);ins=sum(p['inlet_mg_m3'] for p in rows);outs=sum(p['outlet_mg_m3'] for p in rows)
        result.update(complete=True,selected_pairs=n,selected_sites=len({p['site_id'] for p in rows}),
            mean_published_device_concentration_reduction_pct=sum(p['reported_device_concentration_reduction_pct'] for p in rows)/n,
            rounded_concentration_ratio_of_sums_pct=(1-outs/ins)*100,
            selected_inlet_concentration_sum_mg_m3=ins,selected_outlet_concentration_sum_mg_m3=outs,
            reported_all_sites_conclusion_pct=data['records']['reported_overall_conclusion_pct'][r['pollutant']],
            conditional_untreated_pathway_change_kg=None,conditional_cost_per_positive_kg=None)
        method='같은 장치의 입·출구 표시농도와 발표 제거율을 조회. (1−출구/입구)×100과 발표값을 나란히 보존. 선택한 발표율의 단순평균과(1−농도합출구/농도합입구)×100을 구분하며 유량·시간 가중 질량제거율로 사용하지 않음.'
    elif r['mode']=='capture_balance':
        if r['site_id'] is not None:raise ValueError('물질수지에 공개 현장의 전체 발생량·후드 포집률을 자동 연결하지 않습니다.')
        if not 1<=len(r['segments'])<=1000:raise ValueError('1~1,000개 비중복 조리 구간을 입력하세요.')
        pairs={p['id']:p for p in data['records']['pairs']};rows=[]
        for i,segment in enumerate(r['segments'],1):
            if not isinstance(segment,dict) or set(segment)!=SEGMENT_KEYS:raise ValueError(f'{i}구간 입력 항목을 확인하세요.')
            for key in ('label','note'):_text(segment[key],f'{i}구간 '+key)
            if segment['evidence'] not in EVIDENCE:raise ValueError('입력 근거 구분을 확인하세요.')
            base=_side(segment,'base',r['pollutant'],pairs,r['efficiency_transfer_confirmed'])
            policy=_side(segment,'policy',r['pollutant'],pairs,r['efficiency_transfer_confirmed'])
            issues=base['issues']+policy['issues']
            rows.append(dict(index=i,input_snapshot=deepcopy(segment),base=base,policy=policy,issues=issues,
                untreated_pathway_change_kg=None if issues else base['untreated_pathway_kg']-policy['untreated_pathway_kg']))
        complete=all(not row['issues'] for row in rows)
        change=_sum(rows,'untreated_pathway_change_kg')
        known=[row['untreated_pathway_change_kg'] for row in rows if not row['issues']]
        result.update(complete=complete,segments=len(rows),known_supported_segments=len(known),
            known_untreated_change_subtotal_kg=sum(known) if known else None,
            conditional_untreated_pathway_change_kg=change,
            conditional_cost_per_positive_kg=None if change is None or change<=0 or r['incremental_cost_krw'] is None else r['incremental_cost_krw']/change)
        for prefix in ('base','policy'):
            for key in ('generated_kg','uncaptured_kg','duct_retained_kg','device_inlet_kg','device_collected_kg',
                        'device_outlet_kg','untreated_pathway_kg','retained_total_kg'):
                result['conditional_'+prefix+'_'+key]=_sum([row[prefix] for row in rows],key)
        method='기준/대안의 같은 입도별 G,c,t,η를 명시. 미포집 G(1−c),덕트잔류 Gc(1−t),장치포집 Gctη,장치출구 Gct(1−η). 미처리경로=미포집+장치출구,변화=기준−대안. 각 상태의 네 경로 합은 발생량G. 구간별 일정 분율의 곱셈·합산으로 실외 방출량·정책 인과효과·유지관리 반응곡선은 아님.'
    else:raise ValueError('공개 농도 관측 또는 포집·장치 물질수지를 선택하세요.')
    if any(not math.isfinite(v) for v in result.values() if type(v) in (int,float)):raise ValueError('조리매연 산출 범위를 벗어났습니다.')
    return dict(schema_version=1,model_version=VERSION,title='조리매연 관측·포집·장치 검토',request=r,result=result,
        rows=rows,method=method,actual_policy_effect_verified=False,mass_efficiency_from_source_verified=False,
        source_snapshot=deepcopy(data['manifest']),reference_snapshot=deepcopy(data['records']),
        data_versions=deepcopy(data['versions']),limitations=deepcopy(data['records']['limitations']))


def example_request(question='음식점 조리매연의 국내 현장 관측과 포집·장치제거의 차이는?'):
    return dict(question=question,mode='observations',site_id='all',pollutant='PM25',segments=[],
        efficiency_transfer_confirmed=False,context_note='국내5음식점2회차 PM2.5 장치 전후 농도 검토. 질량감축·다른현장 전용·인과효과를 자동 계산하지 않음.',
        incremental_cost_krw=None,cost_note='',confirmed=True)
