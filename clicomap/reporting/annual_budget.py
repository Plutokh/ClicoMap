"""Save the compared budgets, monthly effects, and provenance in a replayable result."""

from copy import deepcopy
from itertools import accumulate

from clicomap.planning.annual_budget import CASES, OPERATING, REFERENCE, SCOPES, SECTORS, assess, label
from clicomap.planning.documents import fingerprint


KIND = 'annual_budget'
TITLE = '초기비·운영비와 첫해 감축 비교'
METHOD = '입력한 가동 시점과 효과 지연을 월별로 반영합니다. 초기비와 운영비 한도를 각각 적용해 정수 조합을 비교합니다.'
SUMMARY = '일정별 비용·감축'
TIMELINE = '월별 감축'
DIAGNOSIS = '목표를 막는 조건'
EVIDENCE = '비용·효과 근거'
LEDGER = '선정 사업 원장'
LIMITS = (
    '후보별 단가·가용량·가동월·직접 감축량을 입력한 12개월 사업 시나리오입니다. 후보 간 같은 배출 저감이 두 번 포함되지 않았는지 확인해 주세요.',
    '초기비는 이 계획의 첫 달에 모두 지급한다고 가정합니다. 가동이 지연되어도 첫해 초기비는 유지합니다. 실제 검수 후 지급이나 이월 일정은 별도입니다.',
    '운영비는 가동한 달부터, 효과는 입력한 효과 지연이 지난 달부터 연간액의 1/12씩 적용합니다. 별도 효과 지연이 없으면 가동과 효과의 시작월을 같게 둡니다.',
    '운영 한도를 정상 가동 기준으로 선택하면 첫해에 가동하지 않은 설치 후보도 정상 12개월 운영비로 예산을 확인합니다. 첫해 지출과 정상 운영비 한도를 각각 표시합니다.',
    '공개 총사업비·보조율·지원 한도는 참고만 제공합니다. 세탁소 VOC 감축량을 직접 PM2.5 감축량이나 지역 농도 변화로 바꾸려면 별도 근거가 필요합니다.',
    '감축 목표를 주면 이를 충족하는 첫해 최소 지출을 찾습니다. 최대화할 물질을 지정하면 기존 목표를 제약으로 유지하며 해당 물질을 최대한 줄이는 조합을 찾습니다.',
)
SOURCES = (
    dict(title='안산시의회 · 2026년 운행경유차 배출가스 저감 예산안',
         url='https://council-record.ansan.go.kr/minutes/svc/web/cms/mnts/SvcMntsViewer.php?schSn=6023',
         sector='차량', description='23억 8,600만원 · 조기폐차와 저감장치를 합친 예산안'),
    dict(title='안산시 · 2026년 조기폐차 지원 기준',
         url='https://www.ansan.go.kr/www/common/bbs/selectBbsDetail.do?bbs_code=B0238&bbs_seq=1664609',
         sector='차량', description='차량 기준가액과 해당 지원율을 확인하는 경로'),
    dict(title='안산시의회 · 2026년 공장 방지시설 유지관리 예산안',
         url='https://council-record.ansan.go.kr/minutes/svc/web/cms/mnts/SvcMntsViewer.php?mode=spkr1&schSn=6015&spkrCd=MBR00109',
         sector='공장', description='1억 60만원 · 도비와 시비를 포함한 유지관리 지원 예산안'),
    dict(title='경기도 · 2025년 소규모 세탁소 지원',
         url='https://gnews.gg.go.kr/briefing/brief_gongbo_view.do?BS_CODE=s017&number=64784',
         sector='세탁소', description='용인 등 6개 시의 설치비 80%, 대당 최대 4천만원 · 타 지역 참고'),
)


def sources(fields):
    return list(SOURCES if '안산시' in fields.get('region_name','') else SOURCES[-1:])


def n(value):
    return '자료 미확보' if value is None else f'{value:,.4f}'.rstrip('0').rstrip('.')


def descriptions(fields):
    return '\n'.join('- ['+row['title']+']('+row['url']+') · '+row['description'] for row in sources(fields))


def outcome(entry, targets):
    if not targets:
        return '최대 감축'
    if entry['reached']:
        return '목표 충족'
    if entry['chosen']['capex_ok'] and entry['chosen']['opex_ok']:
        return '목표 미달'
    return '비용 한도 초과'


def summary(work):
    if not work['plans']:
        return '초기비·운영비 한도와 후보별 가동 조건을 확인하고 있습니다.'
    current = work['case']
    species = work['primary']
    entry = work['plans'][current]
    chosen = entry['chosen']
    verdict = outcome(entry,work['targets'])
    value = n(chosen['totals'].get(species))
    if current=='reference':
        return f'기준 일정에서 {species} **{value}kg** · {verdict}. 초기비 {n(chosen["capex"])}원, 첫해 운영비 {n(chosen["actual12"]/12)}원입니다.'
    baseline = work['plans']['reference']['chosen']
    held = work['plans']['held']['chosen']
    return f'{species} 첫해 감축은 기준 **{n(baseline["totals"].get(species))}kg**, 지연 후 기존 조합 **{n(held["totals"].get(species))}kg**, 재배분 **{value}kg**입니다. 재배분 결과 · {verdict}.'


def _evidence(rows):
    notes = []
    for row in rows:
        item = SECTORS[row['sector']]+' '+row['name']
        for variable, amount, unit, stream in (
            ('초기비', row.get('capex'), '원/단위', 'capex'),
            ('12개월 운영비', row.get('opex'), '원/단위', 'opex'),
            *((s+' 연간 직접 감축', val, 'kg/단위', 'effect') for key,val in row.items()
              if key.startswith('effect_') for s in (key.removeprefix('effect_'),)),
        ):
            if amount is None:
                continue
            supplied = row.get('source_'+stream)
            basis = '사용자 제시 자료 · 원문 미검증' if supplied else '사용자 시나리오'
            notes.append({'사업':item,'적용 항목':variable,'값':amount,'단위':unit,'구분':basis,'근거':supplied or '대화 입력'})
    return notes


def build(fields, question, *, work=None):
    work = assess(fields) if work is None else work
    costs, series, diagnostics, ledgers, inputs, metrics = [], [], [], [], [], []
    rows = {row['id']:row for row in work['rows']}
    notes = _evidence(rows.values())
    inputs.extend(dict(label=row['사업']+' '+row['적용 항목'],value=row['값'],unit=row['단위'],basis=row['구분'],source=row['근거']) for row in notes)
    numeric_fields = {'capex_limit':'원','opex_limit':'원','capacity':'','commission':'개월차','lag':'개월','delay':'개월','start_all':'개월차'}
    for key,value in sorted(fields.items()):
        leaf = key.rsplit(':',1)[-1]
        if leaf in numeric_fields or key.startswith('target:') or key in ('region_name','start','scope','basis'):
            formatted = SCOPES.get(value,value) if key=='scope' else OPERATING.get(value,value) if key=='basis' else value
            inputs.append(dict(label=label(key),value=formatted,unit='kg' if key.startswith('target:') else numeric_fields.get(leaf,''),
                               basis='사용자 시나리오',source='대화 입력'))
    for case, entry in work['plans'].items():
        plan = entry['chosen']
        schedule = work['schedules']['delayed' if case=='held' else case]
        selected = ' · '.join(SECTORS[rows[k]['sector']]+' '+rows[k]['name']+f' {q}' for k,q in plan['selected'].items()) or '선정 없음'
        comparison={'일정':CASES[case],'판정':outcome(entry,work['targets']),'초기비(원)':plan['capex'],
                    '첫해 운영비(원)':plan['actual12']/12,'한도 적용 운영비(원)':plan['cap12']/12,
                    work['primary']+'(kg)':plan['totals'].get(work['primary'])}
        if len(work['targets'])>1:
            for s, goal in work['targets'].items():
                value=plan['totals'].get(s)
                value_label='자료 미확보' if value is None else n(value)+'kg'
                verdict='충족' if plan['pass_targets'][s] else '미달'
                comparison[s+' 목표 판정']=f'{value_label} / {n(goal)}kg · {verdict}'
        costs.append(dict(comparison,선정=selected))
        for s, value in plan['totals'].items():
            metrics.append(dict(label=CASES[case]+' '+s,value=value,unit='kg',basis='입력 시나리오의 첫해 직접 감축'))
        metrics.extend((dict(label=CASES[case]+' 초기비',value=plan['capex'],unit='원',basis=SCOPES[fields['scope']]),
                        dict(label=CASES[case]+' 첫해 운영비',value=plan['actual12']/12,unit='원',basis=SCOPES[fields['scope']])))
        for species, monthly in plan['monthly'].items():
            for month, amount, cumul in zip(work['clock'],monthly,accumulate(monthly),strict=True):
                series.append({'일정':CASES[case],'물질':species,'월':month,'월 감축(kg)':amount,'누적 감축(kg)':cumul})
        for row in schedule:
            if row['id'] not in plan['selected']:
                continue
            source=rows[row['id']]
            q=plan['selected'][row['id']]
            ledgers.append({'일정':CASES[case],'사업':SECTORS[source['sector']]+' '+source['name'],'수량':q,'가동 시작(개월차)':row['commission'],
                            '첫해 운영 월수':row['active'],'첫해 효과 월수':row['effect_months'],'초기비(원)':row['capex']*q,
                            '첫해 운영비(원)':row['actual12']*q/12,
                            **{s+'(kg)':row['effect'][s]*q if s in row['effect'] else None for s in plan['totals']}})
    for name, plan in work['diagnosis'].items():
        message='목표를 달성할 조합이 있음' if plan else '완화 후에도 미달'
        diagnostics.append({'바꿔 본 조건':REFERENCE[name],'판정':message,
                            '필요 초기비(원)':plan['capex'] if isinstance(plan,dict) else None,
                            '필요 운영 한도(원)':plan['cap12']/12 if isinstance(plan,dict) else None})
    document = dict(version='annual-budget-v1',method=METHOD,source_snapshot={'sources':sources(fields)},work=work)
    result = dict(kind=KIND,title=TITLE,summary=summary(work),metrics=metrics,inputs=inputs,rows=[],
                  tables={SUMMARY:costs,TIMELINE:series,DIAGNOSIS:diagnostics,EVIDENCE:notes,LEDGER:ledgers},
                  limitations=list(LIMITS),document=document,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result != build(request['fields'],request['question']):
        raise ValueError('평가 일정과 계산된 비용·감축 기록이 일치하지 않습니다.')
