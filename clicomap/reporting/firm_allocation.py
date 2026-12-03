"""Seal protected grant allocation and the evidence behind each comparison."""

from copy import deepcopy

from clicomap.planning.documents import fingerprint
from clicomap.planning.firm_allocation import DENOMINATORS,FIELDS,GROUPS,PLANS,SCOPES,SPECIES,assess


KIND='firm_allocation'
TITLE='소규모 업체 보호 배분과 감축 비교'
METHOD='평가기간의 직접 감축량을 kg으로 통일하고, 소규모 최소 배분과 업체별 지원 합계 상한으로 조합을 비교합니다.'
SOURCES=(
    dict(title='기후에너지환경부 · 2026년 소규모 사업장 방지시설 설치 지원 지침',url='https://mcee.go.kr/home/web/policy_data/read.do?condition.deleteYn=N&maxIndexPages=10&maxPageItems=10&menuId=10242&pagerOffset=0&seq=8616'),
    dict(title='국가법령정보센터 · 소기업과 중기업 규모 구분',url='https://www.law.go.kr/LSW/lsLawLinkInfo.do?chrClsCd=010202&lsJoLnkSeq=900658484'),
    dict(title='함안군의회 · 방지시설 설치지원 예산 심의 기록',url='https://councilbook.haman.go.kr/viewer/minutes.do?uid=3801'),
    dict(title='한국환경공단 · 굴뚝 원격감시와 농도·유량 자료',url='https://www.keco.or.kr/web/lay1/S1T166C1021/contents.do'),
)
GUIDANCE=(
    '같은 물질과 평가기간의 순감축량을 kg으로 맞춥니다. 예를 들어 g/시간은 1,000으로 나눈 뒤 각 공장의 실제 가동시간을 곱합니다. kg/일에는 해당 공장의 가동일을 곱합니다.',
    '농도만 있다면 전후의 동일 배출구·가스 기준에 맞춘 유량과 가동 자료가 필요합니다. 일반 먼지 농도를 PM2.5로 바로 쓰려면 입경별 근거부터 확인해야 합니다.',
)
LIMITS=(
    '비율·업체 상한·비용·감축량은 이 시나리오의 입력입니다. 사업 자격과 소규모 여부는 최신 신청 요건과 증빙으로 확인한 뒤 넣어 주세요.',
    '실제 집행액 기준은 선택한 안의 비용을, 총예산 기준은 미집행액을 포함한 입력 예산을 분모에 둡니다. 업체별 지원 상한은 같은 업체의 공공지원금을 합산해 확인합니다.',
    '연간 계수는 평가기간 내 같은 가동과 효과를 가정합니다. 시간·일 계수의 가동량은 시설별 입력을 사용합니다. 후보끼리 배출 감소가 독립이라는 조건의 직접 효과이며 NOx와 PM2.5를 더하지 않습니다.',
    '사용자 제시 자료의 원문은 확인하지 않았습니다. 공개 예산이나 지침은 개별 후보의 적격과 효과를 보증하지 않습니다.',
)
BASIS_LABEL={'total':'기간 누계','hours':'가동시간','days':'가동일','years':'평가 연수'}
BASIS_UNIT={'total':'kg','hours':'kg/시간','days':'kg/일','years':'kg/년'}


def n(value):
    return '자료 확인 중' if value is None else f'{value:,.6f}'.rstrip('0').rstrip('.')


def _summary(fields,work):
    plans=work['plans']
    if not plans:
        return '소규모 업체 배분의 기준과 공장별 입력을 확인하고 있습니다.'
    plan=plans[work['primary']]
    if plan is None:
        if work['primary']=='joint':
            return '업체별 지원 상한과 보호 배분을 지키면서 두 감축 목표를 함께 달성할 조합이 없습니다. 물질별 우선안은 목표 미달 여부와 함께 참고로 표시합니다.'
        return '현재 예산, 소규모 최소 배분, 업체별 상한을 모두 충족하는 지원 조합이 없습니다.'
    label=PLANS[work['primary']]
    outcomes=' · '.join(s+' **'+n(plan['totals'][s])+'kg**' for s in SPECIES)
    text=f'{label}안의 감축량은 {outcomes}입니다. 소규모 배분율 **{n(plan["share"])}%** · 최소 기준 충족.'
    achieved,missed=([s for s in SPECIES if plan['status'].get(s) is verdict] for verdict in (True,False))
    if achieved:
        text+=' 달성 '+', '.join(achieved)+'.'
    if missed:
        text+=' 미달 '+', '.join(missed)+'.'
    return text


def build(fields,question,*,work=None):
    work=assess(fields) if work is None else work
    comparison,goals,allocations,normalized,metrics,inputs=[],[],[],[],[],[]
    for key,title,unit in (('region_name','평가 지역',''),('budget','예산','원'),('years','평가 기간','년'),
                           ('share','소규모 최소 배분율','%'),('firm_cap','업체별 지원 상한','원')):
        if key in fields:
            inputs.append(dict(label=title,value=fields[key],unit=unit,basis='사용자 입력',source='대화'))
    for name,value in work['targets'].items():
        inputs.append(dict(label=name+' 최소 목표',value=value,unit='kg',basis='공통 평가기간',source='대화'))
    rows={row['id']:row for row in work['rows']}
    for row in rows.values():
        for s,value in row['effects'].items():
            original=BASIS_UNIT[value['basis']].replace('kg',value['source_unit'])
            normalized.append({'업체':row['firm'],'사업':row['project'],'물질':s,'원 계수':n(value['source_value'])+' '+original,
                               '적용 가동량':value['multiplier'],'기간 감축(kg)':value['kg'],
                               '근거':row['source']+' · 원문 미검증' if row['source'] else '사용자 가정'})
            inputs.append(dict(label=f"{row['firm']} {row['project']} {s}",value=value['source_value'],unit=original,
                               basis='사용자 제시 · 원문 미검증' if row['source'] else '사용자 가정',source=row['source'] or '대화'))
    for key,label in PLANS.items():
        if key not in work['plans']:
            continue
        plan=work['plans'][key]
        status='조건 충족' if plan else '선택 가능한 조합 없음'
        if plan and fields.get('require_targets') and key!='joint':
            status='단일 물질 우선 참고'
        comparison.append({'방안':label,'판정':status,'비용(원)':plan['spent'] if plan else None,'소규모 배분(%)':plan['share'] if plan else None,
                           **{s+'(kg)':plan['totals'][s] if plan else None for s in SPECIES}})
        if not plan:
            continue
        for s,amount in plan['totals'].items():
            target=work['targets'].get(s)
            gap=amount-target if target is not None else None
            goals.append({'방안':label,'물질':s,'감축(kg)':amount,'목표(kg)':target,'목표 대비(kg)':gap,
                          '판정':'목표 미입력' if s not in plan['status'] else '달성' if plan['status'][s] else '미달'})
        for rid in plan['selected']:
            row=rows[rid]
            allocations.append({'방안':label,'업체':row['firm'],'사업':row['project'],'배분 대상':GROUPS[row['group']],
                                '선정 비용(원)':row['cost'],'지원금(원)':row['support'], '업체 지원 합계(원)':plan['paid'].get(row['firm'])})
        metrics.extend(dict(label=label+' '+s,value=amount,unit='kg',basis='입력 시나리오의 직접 감축') for s,amount in plan['totals'].items())
        metrics.append(dict(label=label+' 소규모 배분',value=plan['share'],unit='%',basis=DENOMINATORS[fields['denominator']]))
    tables={'보호 배분·감축 비교':comparison,'목표 달성 판정':goals,'선정된 업체와 사업':allocations,'공장별 단위 환산':normalized}
    doc=dict(version='firm-allocation-v1',method=METHOD,source_snapshot={'sources':list(SOURCES)},work=work)
    result=dict(kind=KIND,title=TITLE,summary=_summary(fields,work),metrics=metrics,inputs=inputs,rows=[],tables=tables,limitations=list(LIMITS),
                document=doc,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question']):
        raise ValueError('보호 배분의 조건과 저장된 선택·감축 수치를 확인해 주세요.')
