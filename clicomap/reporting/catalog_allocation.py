"""Auditable budget account, compared with the best single action."""
from copy import deepcopy

from clicomap.data_access.allocation_catalog import load
from clicomap.planning.catalog_allocation import assess, preview
from clicomap.planning.program_references import DIESEL
from clicomap.planning.documents import fingerprint
from clicomap.planning.joint_targets import SCOPES, spend_limits
from clicomap.scenarios.emission_inventory import SPECIES

LEGACY = 'catalog-allocation-v1'
VERSION = 'catalog-allocation-v2'


def kg(v):
    if v and abs(v)<.01:
        return f'{v:.4g}'
    return f'{v:,.2f}'


def selected(plan, rows):
    return ' · '.join(f"{k} {q}{rows[k]['unit']}" for k,q in plan.get('quantities',{}).items() if q)


def example_options(fields):
    """Suggest affordable standalone actions before asking for an objective."""
    choices = preview(fields,load(fields['region']))
    lines, goals, seen = [], [], set()
    for s in ('PM2.5','PM10','NOx','VOC','SOx','TSP','NH3','CO','BC'):
        options = sorted((r for r in choices if r['species']==s),key=lambda r:-r['low'])
        if not options:
            continue
        goals.append(s+' 최대화')
        best = next((r for r in options if r['name'] not in seen),None)
        if best is None:
            continue
        seen.add(best['name'])
        if len(lines)<5:
            lines.append(f"- {s} · {best['name']} {best['quantity']}{best['unit']} · "
                         f"{best['cost']:,}원 · {kg(best['low'])}kg")
    if not lines:
        return '',[]
    return ('예산 안에서 한 사업씩 시행할 때의 예시입니다. 공개 단가와 물량 가정에 따른 하단 추정이며, '
            '물질 간 순위는 매기지 않습니다.\n\n'+'\n'.join(lines)),goals


def reason(row, plan, fields):
    if row['gaps']:
        return ' · '.join(row['gaps'])
    if row['cost']>spend_limits(fields)[1]:
        return '1단위 비용이 예산 초과'
    if not row['capacity']:
        return '실행 상한 0'
    if not plan['feasible']:
        return '전체 조건 동시 충족 불가'
    q = plan['quantities'].get(row['name'],0)
    if q:
        return '선택 · 상한 도달' if q==row['capacity'] else '선택'
    if (row['name'] in DIESEL and 'diesel_cap' in fields and
            sum(plan['quantities'].get(k,0) for k in DIESEL)>=fields['diesel_cap']):
        return '조기폐차·DPF 합계 상한 도달'
    if row['sector']=='industrial' and plan['industry_count']>=fields.get('industry_cap',2):
        return '산업시설 공통 상한 도달'
    if row['effects'][plan['primary']]<=0:
        return '목표 물질 보수 순감축이 0 이하'
    if row['cost']>spend_limits(fields)[1]-plan['cost']:
        return '선택안 잔액으로 추가 불가'
    return '최적 조합 미선택 · 목표 및 동률 조건 적용'


def answer(fields, work):
    plan, single = work['plans']
    rows, s = work['rows'],plan['primary']
    limits = f"{fields['region_name']} · {fields['years']}년 · {SCOPES[fields['scope']]} {fields['budget']:,}원"
    if fields.get('budget_relation')=='lt':
        limits += ' 미만'
    if not plan['eligible']:
        return limits+'\n\n요청한 물질과 비용 범위를 함께 충족하는 후보가 없습니다. 사업별 단가·가능 수량·기간 감축량을 추가해 주세요.'
    if not plan['feasible']:
        if plan['blocking']:
            return limits+'\n\n필수 사업의 근거 또는 제외 조건을 확인해 주세요. '+', '.join(plan['blocking'])
        return limits+'\n\n현재 자료에서 물량·예산·목표를 동시에 만족하는 조합이 없습니다. 최소 감축량이나 필수 물량을 조정해 주세요.'
    if not any(plan['quantities'].values()):
        prices = [rows[k]['cost'] for k in plan['eligible'] if rows[k]['effects'][s]>0]
        return limits+'\n\n'+(f'감축 가능한 최저 단가는 {min(prices):,}원입니다.' if prices and min(prices)>spend_limits(fields)[1]
                               else '현 조건에서 추가 집행을 추천할 양의 순감축 근거가 없습니다.')
    low = plan['totals'][s]
    lines = [selected(plan,rows),
             f"- {s} 직접 순감축 추정 {kg(low)}kg · 설정 범위 상단 {kg(plan['bounds']['high'][s])}kg",
             f"- 배정 {plan['cost']:,}원 · 잔액 {plan['remaining']:,}원"]
    if single['feasible']:
        if fields.get('least_cost'):
            lines.append(f"- 단일 사업 대비 지출 차이 {plan['cost']-single['cost']:+,}원")
        else:
            diff = low-single['totals'][s]
            lines.append(f"- 단일 사업 최선 대비 {kg(diff)}kg "+('추가 감축' if diff>0 else '차이' if diff==0 else '차이 · 복수 선택 제한 적용'))
    else:
        lines.append('- 단일 사업으로는 해당 필수 조건 충족 불가')
    if work.get('alternatives') and fields.get('min_count',0)<=1:
        seen, suggestions = set(), []
        for a in work['alternatives']:
            if a['sector'] in seen or plan['quantities'].get(a['name']) and sum(q>0 for q in plan['quantities'].values())==1:
                continue
            seen.add(a['sector'])
            suggestions.append(f"{a['name']} {a['quantity']}{a['unit']} ({kg(a['low'])}kg)")
            if len(suggestions)==2:
                break
        if suggestions:
            lines.append('- 각각 단독 시행 시 '+s+' · '+' / '.join(suggestions))
    for k,q in plan['quantities'].items():
        r = rows[k]
        if q and 'reference_capacity' in r:
            lines.append(f"- {k} 가정 · "+r['assumption'].split(' · 공개 규모')[0])
    if other:=work.get('other'):
        if other['feasible']:
            lines.append(f"- {other['budget']:,}원일 때 {kg(other['total'])}kg · 첫 예산 대비 {other['total']-low:+,.2f}kg")
        else:
            lines.append(f"- {other['budget']:,}원에서는 조건을 만족하는 조합 없음")
    if work['targets']:
        lines.append('- 최소 목표 충족 · '+' · '.join(f"{p} {kg(plan['totals'][p])}kg ≥ {kg(v)}kg" for p,v in work['targets'].items()))
    lines.append(f"- {limits} · {len(work['review'])}개 경로 검토, 비교 가능 실행안 {len(plan['eligible'])}개")
    basis = '설비 유지비·민간 부담 제외' if fields['scope']=='allocation' else '공공지원금만 집계'
    lines.append(basis+' · 공개 단가와 가정에 따른 추정입니다. 현장 물량과 계약 조건은 별도 확인이 필요합니다.')
    return '\n\n'.join([lines[0],'\n'.join(lines[1:-1]),lines[-1]])


def build(fields, question, *, version=None):
    if version not in (None,LEGACY,VERSION):
        raise ValueError('정책 배분 자료 버전을 확인해 주세요.')
    bundle = load(fields['region'])
    if version==LEGACY:
        bundle['legacy'] = True
    work = assess(fields,bundle)
    rows, plan = work['rows'],work['plans'][0]
    s = plan['primary']
    comparison, breakdown, effects, evidence, metrics = [],[],[],[],[]
    for p in work['plans']:
        comparison.append({'기준':p['label'],'실행안':selected(p,rows) or ('집행 없음' if p['feasible'] else '충족안 없음'),
                           '지출(원)':p.get('cost'),'잔액(원)':p.get('remaining'),
                           **{k+'(kg)':p.get('totals',{}).get(k) for k in work['species']}})
    if 'other_budget' in fields:
        budget = fields['other_budget']
        alt = assess(dict(fields,budget=budget),bundle)['plans'][0]
        work['other'] = dict(budget=budget,feasible=alt['feasible'],total=alt.get('totals',{}).get(s),
                             cost=alt.get('cost'),quantities=alt.get('quantities'))
        comparison.append({'기준':f'비교 예산 {budget:,}원','실행안':selected(alt,rows) or ('집행 없음' if alt['feasible'] else '충족안 없음'),
                           '지출(원)':alt.get('cost'),'잔액(원)':alt.get('remaining'),
                           **{k+'(kg)':alt.get('totals',{}).get(k) for k in work['species']}})
    for k,r in rows.items():
        q = plan.get('quantities',{}).get(k,0)
        evidence.append({'사업':k,'검토 결과':reason(r,plan,fields),'단위':r['unit'],'단가(원)':r['cost'],
                         '상한':r['capacity'],s+' 하단(kg)':r['effects'].get(s),s+' 상단(kg)':r['upper'].get(s),
                         '단가·계수 근거':r['source'],'적용 가정':r['assumption']})
        if q:
            breakdown.append({'사업':k,'물량':f"{q}{r['unit']}",'단가(원)':r['cost'],'배정(원)':q*r['cost'],
                              '예산 비중(%)':100*q*r['cost']/fields['budget'],
                              **{p+'(kg)':q*r['effects'][p] for p in work['species']}})
    if plan['feasible']:
        for pollutant in SPECIES:
            missing = [k for k,q in plan['quantities'].items() if q and pollutant not in rows[k]['effects']]
            effects.append({'물질':pollutant,'순감축 하단(kg)':plan['bounds']['low'][pollutant],
                            '순감축 상단(kg)':plan['bounds']['high'][pollutant],'계수 확인 필요':', '.join(missing) or '없음'})
        metrics = [dict(label=k,value=v,unit=u,basis='가정 범위 하단 · 평가기간 합계')
                   for k,v,u in [('배정액',plan['cost'],'원'),('잔액',plan['remaining'],'원'),
                                  *((k+' 순감축',v,'kg') for k,v in plan['totals'].items())]]
    inputs = [dict(label=k,value=v,unit=u,basis=b,source='대화·검토 설정') for k,v,u,b in [
        ('지역',fields['region_name'],'','입력'),('평가 기간',fields['years'],'년','입력'),
        ('시작일',fields.get('start','2027-01-01'),'','입력' if 'start' in fields else '기준일 가정'),
        ('예산',fields['budget'],'원',SCOPES[fields['scope']]),('우선 감축',s,'kg','기간 누계'),
        ('산업시설 합계 상한',fields.get('industry_cap',2),'곳','입력' if 'industry_cap' in fields else '검토 가정'),
        ('최소 실행안 수',fields.get('min_count',0),'개','단일 비교안에는 미적용'),
        ('최대 실행안 수',fields.get('max_count',len(plan['eligible'])),'개','가용 후보 이내')]]
    limits = ['지원금과 직접 발주액을 합산할 때 발주액은 장비·설비 구입 또는 작업비입니다. 유지비·민간부담·장기 총비용은 제외합니다.',
              '각 사업의 하단 계수가 동시에 적용되는 경우를 기준으로 비교합니다. 상단은 같은 물량의 민감도이며 통계적 신뢰구간이 아닙니다.',
              '사업별 대상·노선이 다르고 물량에 비례해 직접 배출이 변한다고 가정합니다. 지역 농도·노출·건강편익은 별도 평가가 필요합니다.',
              '물질별로 선택 사업 중 하나라도 계수가 없으면 해당 물질의 합계를 보류합니다. 음수는 배출 증가입니다.']
    result = dict(kind='joint_targets',title='정책별 예산 배분',summary=answer(fields,work),
        metrics=metrics,inputs=inputs,rows=[],limitations=limits,
        tables={'정책별 배분':breakdown,'단일 사업과 비교':comparison,'공동 배출':effects,
                '후보별 선택 근거':evidence,'전체 경로 검토':work['review']},
        document=dict(version=version or VERSION,work=work),adapter_request=dict(fields=deepcopy(fields),question=question))
    if version!=LEGACY:
        limits.insert(0,'추가 사업은 공고·실적의 물량을 비교 상한으로 썼습니다. 해당 지역의 잔여 물량·금년도 지원 자격은 미확인입니다. '
                      '단가는 각 자료의 명목 원화이고 사업마다 감축을 인정한 기간이 다릅니다.')
        result['tables']['사업별 단독 시행'] = [
            {'분야':a['sector'],'단독 대안':a['name'],'물량':f"{a['quantity']}{a['unit']}",
             '지출(원)':a['cost'],s+' 하단(kg)':a['low'],s+' 상단(kg)':a['high']}
            for a in work['alternatives']]
        result['tables']['추가 사업 근거'] = [
            {'사업':k,'공개자료':r['source'],'단가(원)':r['cost'],
             '참고 상한':f"{r['reference_capacity']}{r['unit']}",'적용 가정':r['assumption'],
             '출처':r['sources']} for k,r in rows.items() if 'reference_capacity' in r]
        if 'diesel_cap' in fields:
            inputs.append(dict(label='조기폐차·DPF 공동 상한',value=fields['diesel_cap'],unit='대',
                               basis='사용자 지정',source='대화'))
    result['seal'] = fingerprint(result)
    return result
