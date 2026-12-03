"""Human-readable views of the same joint policy/cost record."""
from clicomap.scenarios.emission_inventory import SPECIES

STATUS={'pass':'충족','fail':'미충족','unknown':'판정 보류','not_set':'조건 없음'}


def missing_emission_reason(row):
    if row['inventory_tpy'] is None and row['method'] in ('unassessed','rate','shared_activity'):
        return '해당 지역·연도의 대상 부문 전체를 포함하는 기준 배출 재고 없음'
    if row['method']=='unassessed':
        return '이 후보의 물질별 순감축률 또는 활동 감소율 필요'
    return '현장·상류 활동량과 단위 배출계수 필요'


def summary(doc):
    best=[r['name'] for r in doc['candidates'] if r['id'] in doc['best_ids']]
    primary=doc['primary_pollutant']
    criterion={'max_reduction':primary+' 감축량 최대','min_cost':'순현재비용 최소','min_unit_cost':primary+' 1t당 순현재비용 최소'}[doc['request']['objective']]
    text=('판정 가능한 후보 중 추천: '+', '.join(best)+' · '+criterion+'.') if best else '필수 목표·비용·물질 효과가 부족하거나 제약을 충족하지 않아 추천을 보류합니다.'
    missing=sorted({s for c in doc['candidates'] for s in SPECIES if c['reductions'][s] is None})
    increases=[c['name']+'('+', '.join(c['increases'])+')' for c in doc['candidates'] if c['increases']]
    if increases:text+=' 배출 증가: '+', '.join(increases)+'.'
    if missing:text+=' 미평가/자료 부족 물질: '+', '.join(missing)+'.'
    return text+' 명시한 공동 경계와 가정 범위의 비교이며 농도·건강편익은 별도 단계입니다.'


def candidate_rows(doc):
    return [{'후보':c['name'],'대표 물질':doc['primary_pollutant'],
        '감축량 (t)':c['reductions'][doc['primary_pollutant']],'총지출 (백만원)':c['gross_cost_million'],
        '순현재비용 (백만원)':c['net_present_cost_million'],'예산':STATUS[c['budget_status']],
        '물질별 목표':' · '.join(s+': '+STATUS[v] for s,v in c['target_status'].items()) or '조건 없음',
        '판정':STATUS[c['status']],'추천':c['id'] in doc['best_ids']} for c in doc['candidates']]


def species_rows(doc):
    decisions=doc['request'].get('decision_species',[])
    return [dict(후보=r['name'],물질=r['pollutant'],기준_t=r['reference_tonnes'],대안_t=r['scenario_tonnes'],
        순감축_t=r['reduction_tonnes'],방향='미산출' if r['reduction_tonnes'] is None else '증가' if r['reduction_tonnes']<0 else '변화 없음' if r['reduction_tonnes']==0 else '감소',
        구분=missing_emission_reason(r) if r['pollutant'] in decisions and r['reduction_tonnes'] is None else r['basis'],
        근거=r['source']) for r in doc['species_ledger']]


def matrix_rows(doc):
    names=[c['name'] for c in doc['candidates']]
    return [dict(물질=s,**{c['name']+(f' ({i+1})' if names.count(c['name'])>1 else ''):c['reductions'][s]
        for i,c in enumerate(doc['candidates'])}) for s in SPECIES]


def export_rows(doc):
    result=[]
    for c in doc['candidates']:
        for key,label in [('gross_cost_million','총지출'),('net_present_cost_million','순현재비용')]:
            result.append(['정책 공통 비용',c['name'],'',label,c[key],'백만원','정책별 한 번 계산','동일 가격연도·명시한 현금흐름'])
    for row in doc['species_ledger']:
        basis=row['basis']
        if row['pollutant'] in doc['request'].get('decision_species',[]) and row['reduction_tonnes'] is None:
            basis=missing_emission_reason(row)
        for key,label in [('reference_tonnes','기준'),('scenario_tonnes','대안'),('reduction_tonnes','순감축')]:
            result.append(['공동 배출 원장',row['name'],row['pollutant'],label,row[key],'t',basis,row['source']])
    return result
