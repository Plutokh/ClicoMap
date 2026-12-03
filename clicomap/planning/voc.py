"""Keep reported inventory estimates distinct from explicit material-content/air-release scenarios."""
from copy import deepcopy
import math

VERSION='voc-v1'
EVIDENCE=('가정','대용값','사용자 제공 관측(미검증)')
BASIS={'volume':'용적 L · 함유량 g/L','mass':'질량 kg · 함유질량 %'}
KEYS={'question','mode','record_id','segments','context_note','incremental_cost_krw','cost_note','confirmed'}
SIDE_KEYS=('basis','quantity','content','airborne_pct')
SEGMENT_KEYS={'label','evidence','note'}|{p+'_'+k for p in ('base','policy') for k in SIDE_KEYS}


def convert_quantity(quantity, unit, density):
    """Translate the same product quantity between L and kg."""
    if unit not in ('L','kg') or not math.isfinite(density) or not 0<density<=100:
        raise ValueError('제품 밀도와 사용량 단위를 확인해 주세요.')
    return quantity*density if unit=='L' else quantity/density


def _text(value,label,required=True):
    if not isinstance(value,str) or len(value)>4000 or (required and not value.strip()):
        raise ValueError(label+'의 설명을4,000자 이내로 입력하세요.')


def _number(value,label,maximum=1e12):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=maximum:
        raise ValueError(label+'의 유한한 값·범위·단위를 확인하세요.')


def _sum(rows,key):
    return None if any(row[key] is None for row in rows) else sum(row[key] for row in rows)


def _source_calculation(source):
    p=source['parameters'];kind=source['formula_kind']
    if kind=='paint_volume':
        # A missing control term means this source formula has no such term, not measured zero control.
        residual=1 if p['control_pct'] is None else 1-p['control_pct']/100
        base=p['quantity']*p['share_pct']/100*p['base_content_g_l']/1000*residual
        policy=p['quantity']*p['share_pct']/100*p['policy_content_g_l']/1000*residual
        method='표시L×원문 적용분율×함유기준g/L÷1000. 자동차도장에만 원문의(1−31%)를 적용. 방지효율 항이 없는 건축식을 실측 무처리 상태로 해석하지 않음.'
    elif kind=='ink_mass':
        base=p['quantity']*p['share_pct']/100*p['base_content_mass_pct']/100
        policy=p['quantity']*p['share_pct']/100*p['policy_content_mass_pct']/100
        method='방법표의kg/년×친환경 사용분율×함유질량분율. 결과표의kg/L·일부g/L 표기를 실제 밀도로 해석하지 않음.'
    elif kind=='employee_factor':
        base=p['employees']*p['factor_kg_employee_year'];policy=base*(1-p['control_pct']/100)
        method='해당 익명 현장 종사자수×원문248.3kg/종사자·년×방지 가정. 원문31%를 실측 장치효율로 표시하지 않고2025편람310.5를 자동 대체하지 않음.'
    elif kind=='facility_factor':
        base=p['facilities']*p['factor_kg_facility_year'];policy=base*(1-p['purchase_reduction_pct']/100)
        method='해당 지원 코호트의 업소수×원문610.368kg/업소·년. 구매감소 설문58%를 배출감소에 전용한 원문 가정의 재계산. 실측 질량효율 아님.'
    else:raise ValueError('검토하지 않은 VOC 산정식입니다.')
    return base,policy,method


def _side(segment,prefix):
    p={key:segment[prefix+'_'+key] for key in SIDE_KEYS};issues=[]
    if not isinstance(p['basis'],str) or p['basis'] not in BASIS:raise ValueError('용적L·g/L 또는질량kg·함유질량%를 선택하세요.')
    for key in ('quantity','content','airborne_pct'):
        if p[key] is None:issues.append(prefix+'_'+key+' 미확보')
        else:_number(p[key],prefix+'_'+key,100 if key=='airborne_pct' or (key=='content' and p['basis']=='mass') else 1e12)
    contained=None if p['quantity'] is None or p['content'] is None else p['quantity']*p['content']/(1000 if p['basis']=='volume' else 100)
    air=None if contained is None or p['airborne_pct'] is None else contained*p['airborne_pct']/100
    return dict(input_snapshot=deepcopy(p),issues=issues,contained_voc_kg=contained,
        conditional_air_voc_kg=air,remaining_voc_kg=None if air is None else contained-air)


def material_rows(segments):
    """Calculate each material on its own before aggregating comparable streams."""
    if not 1<=len(segments)<=1000:
        raise ValueError('1~1,000개 비중복 용제 구간을 입력하세요.')
    rows=[]
    for i,s in enumerate(segments,1):
        if not isinstance(s,dict) or set(s)!=SEGMENT_KEYS:
            raise ValueError(f'{i}구간 입력 항목을 확인하세요.')
        for key in ('label','note'):
            _text(s[key],key)
        if s['evidence'] not in EVIDENCE:
            raise ValueError('입력 근거 구분을 확인하세요.')
        base=_side(s,'base')
        policy=_side(s,'policy')
        issues=base['issues']+policy['issues']
        rows.append(dict(index=i,input_snapshot=deepcopy(s),base=base,policy=policy,issues=issues,
            contained_voc_change_kg=None if base['contained_voc_kg'] is None or policy['contained_voc_kg'] is None
                else base['contained_voc_kg']-policy['contained_voc_kg'],
            air_voc_change_kg=None if issues else base['conditional_air_voc_kg']-policy['conditional_air_voc_kg']))
    return rows


def assess(data,request):
    if not isinstance(request,dict) or set(request)!=KEYS:raise ValueError('VOC 입력 항목을 확인하세요.')
    r=deepcopy(request)
    if r['confirmed'] is not True:raise ValueError('산정자료·함유량·공기배출분율·가정의 경계를 확인하세요.')
    for key in ('question','context_note','cost_note'):_text(r[key],key,key!='cost_note')
    if not isinstance(r['segments'],list):raise ValueError('VOC 구간 목록을 확인하세요.')
    if r['incremental_cost_krw'] is not None:
        _number(r['incremental_cost_krw'],'명시한 추가비용 원',1e15);_text(r['cost_note'],'비용 기간·항목·가격시점·근거')
    result=dict(actual_installation_paid_krw=None,actual_incremental_om_paid_krw=None,
        measured_policy_voc_reduction_kg=None,causal_voc_reduction_kg=None,ambient_pm25_change_ug_m3=None,
        ozone_change_ug_m3=None,soa_reduction_kg=None,health_benefit_krw=None,full_net_benefit_krw=None,
        assumed_incremental_cost_krw=r['incremental_cost_krw'])
    source_record=None;cost_reference=None
    if r['mode']=='record_review':
        records={s['id']:s for s in data['records']['records']}
        if not isinstance(r['record_id'],str) or r['record_id'] not in records or r['segments']:
            raise ValueError('하나의 공개 연도·현장/코호트 산정행을 선택하고 시나리오를 비워 두세요.')
        source_record=deepcopy(records[r['record_id']]);base,policy,method=_source_calculation(source_record)
        cost_reference=next((deepcopy(c) for c in data['records']['cost_references'] if c['id']==source_record['cost_reference_id']),None)
        x=source_record
        result.update(complete=True,year=x['year'],reported_baseline_kg_per_year=x['reported_baseline_kg_per_year'],
            reported_policy_kg_per_year=x['reported_policy_kg_per_year'],reported_change_kg_per_year=x['reported_change_kg_per_year'],
            difference_of_reported_endpoints_kg_per_year=x['reported_baseline_kg_per_year']-x['reported_policy_kg_per_year'],
            recalculated_baseline_kg_per_year=base,recalculated_policy_kg_per_year=policy,recalculated_change_kg_per_year=base-policy,
            reported_minus_recalculated_change_kg_per_year=x['reported_change_kg_per_year']-(base-policy),
            reported_program_support_krw=None if cost_reference is None else cost_reference['reported_program_support_krw'],
            conditional_air_voc_change_kg=None,conditional_cost_per_positive_air_kg=None)
        rows=[dict(source_record,recalculated_baseline_kg_per_year=base,recalculated_policy_kg_per_year=policy,
            recalculated_change_kg_per_year=base-policy)]
    elif r['mode']=='material_scenario':
        if r['record_id'] is not None:raise ValueError('용제 시나리오에 공개 사업의 함유상한·설문·재고계수를 자동 연결하지 않습니다.')
        rows=material_rows(r['segments'])
        change=_sum(rows,'air_voc_change_kg');known=[row['air_voc_change_kg'] for row in rows if not row['issues']]
        result.update(complete=all(not row['issues'] for row in rows),segments=len(rows),known_supported_segments=len(known),
            conditional_contained_voc_change_kg=_sum(rows,'contained_voc_change_kg'),conditional_air_voc_change_kg=change,
            known_air_voc_change_subtotal_kg=sum(known) if known else None,
            conditional_cost_per_positive_air_kg=None if change is None or change<=0 or r['incremental_cost_krw'] is None else r['incremental_cost_krw']/change)
        for prefix in ('base','policy'):
            for key in ('contained_voc_kg','conditional_air_voc_kg','remaining_voc_kg'):
                result[prefix+'_'+key]=_sum([row[prefix] for row in rows],key)
        method='기준/대안별 함유VOC kg=L×g/L÷1000 또는kg×질량%÷100. 조건부 공기방출VOC kg=함유VOC kg×명시한 공기배출분율. 잔여VOC=함유−공기방출. 비중복 구간의 기준−대안 변화를 합산. 단위/분율의 선형 물질수지이며 휘발속도·흡착 파과·대기화학·PM2.5/오존 반응함수는 아님.'
    else:raise ValueError('공개 사업 산정 검토 또는 용제 물질량 시나리오를 선택하세요.')
    if any(not math.isfinite(v) for v in result.values() if type(v) in (int,float)):raise ValueError('VOC 산출 범위를 벗어났습니다.')
    return dict(schema_version=1,model_version=VERSION,title='VOC 사업 산정·용제 물질량 검토',request=r,result=result,rows=rows,
        method=method,actual_policy_effect_verified=False,source_record=source_record,selected_cost_reference=cost_reference,
        source_snapshot=deepcopy(data['manifest']),reference_snapshot=deepcopy(data['records']),
        data_versions=deepcopy(data['versions']),limitations=deepcopy(data['records']['limitations']))


def example_request(question='도료·용제 전환의 공개 사업 산정과 실제 VOC 방출은 어떻게 다를까?'):
    return dict(question=question,mode='record_review',record_id='auto-2023',segments=[],
        context_note='서울2023 자동차 수성도료 장비지원 코호트의 공개 산정 검토. 실측 감축·새 지역 전용·인과효과가 아님.',
        incremental_cost_krw=None,cost_note='',confirmed=True)
