"""Show the same dry-cleaning results in analysis, replay and export."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.laundry_voc import DEVICES, GRANT_NOTICE, LEDGER_FIELDS, PUBLIC_STUDY, SPECS, calculate

from .worked_model import EquationValue


KIND = 'laundry_voc'
TITLE = '세탁소 용제 회수와 장비 지원'
SOURCES = (
    ('서울연구원 · 2023–2024년 세탁시설 지원 효과 추정', PUBLIC_STUDY['url']),
    ('서울특별시 · 2026년 소규모 세탁소 지원 상한', GRANT_NOTICE['url']),
    ('국가미세먼지정보센터 · 세탁시설 배출계수 개선 계획',
     'https://capss.air.go.kr/article/view.do?articleId=659&boardId=21&menuId=214'),
    ('미국 EPA AP-42 §4.1 · 세탁시설 용제 손실 경로',
     'https://www.epa.gov/sites/default/files/2020-10/documents/c4s01.pdf'),
)
LIMITS = (
    '비교 조건은 같은 기간과 시설 범위로 맞춥니다. 구매량 자료로는 구매한 제품과 그 안의 VOC만 계산합니다.',
    '대기 배출은 직접 계측치 또는 방출·회수 조건에 따른 추정치로 표시합니다. 작업장 공기 농도나 지역 PM2.5 농도로 환산하려면 별도 자료가 필요합니다.',
    '가동 몫은 전체 대안 방출잠재량 중 가동분의 비율입니다. 가동 업소의 추가 회수율은 건조기 단독 시험 회수율과 구분합니다.',
    '이미 회수 효과가 반영된 방출분율에는 같은 회수 효과를 한 번만 반영합니다. 공정 안에서 재사용한 용제는 외부 위탁 폐용제량과 구분합니다.',
    '장비 보조는 일회 공공지원 예정액, 외부 처리비는 연간 운영비입니다. 처리비 부담 주체와 나머지 운영비는 계약에서 확인합니다.',
    '서울 공개 사업의 추정 효과와 지원 상한은 별도 조회 자료입니다. 다른 지역의 보조 단가나 현장 배출분율에 자동 적용하지 않습니다.',
)


def shown(value):
    return f'{value:,.6f}'.rstrip('0').rstrip('.')


def _proof(f, work):
    mode = f.get('mode', 'material')
    rows = []

    def add(label, value, unit, inputs, formula, basis='사용자 입력 시나리오'):
        if value is not None:
            output = f'{shown(value)} {unit}'
            rows.append(dict(label=label, value=value, unit=unit, basis=basis, inputs=inputs,
                             expression=f'{formula} = {output}' if formula else f'기록값 · {output}'))

    if mode == 'public':
        public = PUBLIC_STUDY
        b, a = public['before_kg'], public['after_kg']
        area = '서울연구원 · 2023–2024년 지원 36개 업체'
        basis = '공개 연구의 배출량 추정 · 연간'
        add('지원 전 연간 VOC', b, 'kg/년', area, None, basis)
        add('지원 후 연간 VOC', a, 'kg/년', area, None, basis)
        add('공개 추정 감축', b-a, 'kg/년', f'지원 전 {shown(b)} · 후 {shown(a)} kg/년', f'{shown(b)} − {shown(a)}', basis)
        add('공개 추정 감축률', 100*(b-a)/b, '%', f'감축 {shown(b-a)}kg/년 · 지원 전 {shown(b)}kg/년',
            f'{shown(b-a)} ÷ {shown(b)} × 100', basis)
        for key, label in DEVICES.items():
            add(f'{label} 지원 상한', GRANT_NOTICE[key+'_cap'], '원/대',
                '2026년 서울시 공고 · 적격 설치비 최대 80%', None, '공개 공고 상한')
        return rows

    if mode == 'cost':
        for arm, label in DEVICES.items():
            value = work['cost'][arm]
            if value is None:
                continue
            count, grant = f[arm+'_count'], f.get(arm+'_grant')
            add(label+' 일회 보조금', value, '원',
                f'{shown(count)}대' if count == 0 else f'{shown(count)}대 · {shown(grant)}원/대',
                '0대 × 대당 보조금' if count == 0 else f'{shown(count)} × {shown(grant)}')
        if work['grant'] is not None:
            amounts = [shown(value) for value in work['cost'].values()]
            add('장비 일회 보조금 합계', work['grant'], '원', '일체형세탁기와 회수건조기 보조금 합계', ' + '.join(amounts))
        if work['disposal'] is not None:
            mass = f['waste']
            rate = f.get('disposal_rate')
            add('외부 위탁 폐용제 연간 처리비', work['disposal'], '원/년',
                '외부 위탁량 0kg/년' if mass == 0 else f'{shown(mass)}kg/년 · {shown(rate)}원/kg',
                '0kg/년 × 처리 단가' if mass == 0 else f'{shown(mass)} × {shown(rate)}')
        # First viewport: both fiscal endpoints before their constituent line items.
        return sorted(rows, key=lambda row: row['label'] not in ('장비 일회 보조금 합계', '외부 위탁 폐용제 연간 처리비'))

    if mode == 'ledger':
        for key in LEDGER_FIELDS:
            label, unit = SPECS[key]
            add(label, work[key], unit, '같은 사업의 비용 입력', None)
        return rows

    evidence = mode == 'evidence'
    bases = []
    for arm, label in (('base', '기준'), ('policy', '대안')):
        key = arm+('_purchase_l' if evidence else '_l')
        litres = f.get(key)
        if evidence:
            add(label+' 용제 구매량', litres, 'L/년', '같은 기간의 구매 장부 입력', None)
        if (mass := work['amounts'][arm]) is not None:
            content = f[arm+'_content']
            add(label+(' 구매 제품 함유 VOC' if evidence else ' 용제 함유 VOC'), mass, 'kg/년',
                f'{shown(litres)}L/년 · VOC {shown(content)}g/L',
                f'{shown(litres)} × {shown(content)} ÷ 1,000')
        if (air := work['air'][arm]) is not None:
            fraction = f[arm+'_air']
            add(label+(' 공기 방출 추정' if arm == 'base' else ' 추가 회수 전 방출 추정'), air, 'kg/년',
                f'함유 VOC {shown(mass)}kg/년 · 방출분율 {shown(fraction)}%',
                f'{shown(mass)} × {shown(fraction)}%')
        if mass is not None:
            bases.append(mass)
    if len(bases) == 2:
        a,b = bases
        add('함유 VOC 감소', a-b, 'kg/년', '같은 기간 기준과 대안의 함유 질량 차', f'{shown(a)} − {shown(b)}')
    if work['always'] is not None:
        potential, rate = work['air']['policy'], f['incremental_recovery']
        add('전량 가동 시 공기 방출 추정', work['always'], 'kg/년',
            f'대안 잠재 {shown(potential)}kg/년 · 추가 회수 {shown(rate)}%',
            f'{shown(potential)} × (1 − {shown(rate)}%)')
        if work['mix'] is not None:
            share = f['working_share']
            add('입력 가동 몫의 공기 방출 추정', work['mix'], 'kg/년',
                f'대안 잠재 {shown(potential)}kg/년 · 가동 몫 {shown(share)}% · 추가 회수 {shown(rate)}%',
                f'{shown(potential)} × (1 − {shown(share)}% × {shown(rate)}%)')
            add('전량 가동으로 추가 감축할 수 있는 양', work['gap'], 'kg/년',
                f'부분 가동 {shown(work["mix"])}kg/년 · 전량 가동 {shown(work["always"])}kg/년',
                f'{shown(work["mix"])} − {shown(work["always"])}')
    if work['reduction'] is not None:
        baseline = work['air']['base']
        alternative = work['mix'] if mode == 'operation' else work['air']['policy']
        add('기준 대비 VOC 방출 감소', work['reduction'], 'kg/년',
            f'기준 {shown(baseline)}kg/년 · 대안 {shown(alternative)}kg/년', f'{shown(baseline)} − {shown(alternative)}')
    if mode == 'operation':
        heads = ('입력 가동 몫의 공기 방출 추정', '전량 가동 시 공기 방출 추정',
                 '전량 가동으로 추가 감축할 수 있는 양', '기준 대비 VOC 방출 감소')
        return sorted(rows, key=lambda row: heads.index(row['label']) if row['label'] in heads else len(heads))
    if not evidence:
        return sorted(rows, key=lambda row: '함유 VOC' not in row['label'])
    return rows


def build(fields, question, pending=None):
    work = calculate(fields)
    proof = _proof(fields, work)
    mode = fields.get('mode', 'material')
    summary = '\n'.join(f'- {row["label"]} **{shown(row["value"])} {row["unit"]}**' for row in proof[:4])
    inputs = [dict(label=title, value=fields[key], unit=unit, basis='사용자 입력', source='대화')
              for key, (title, unit) in SPECS.items() if key in fields]
    if fields.get('region_name'):
        inputs.insert(0, dict(label='검토 지역', value=fields['region_name'], unit='', basis='사용자 지정', source='대화'))
    if mode == 'public':
        inputs.extend(dict(label=key, value=value, unit=unit, basis=basis, source=url)
                      for key, value, unit, basis, url in (
                          ('공개 연구 지원 업체', PUBLIC_STUDY['sites'], '곳', PUBLIC_STUDY['period'], PUBLIC_STUDY['url']),
                          ('서울 설치비 지원 비율 상한', GRANT_NOTICE['rate_pct'], '%', '2026년 공고', GRANT_NOTICE['url'])))
    result = dict(kind=KIND, title=TITLE, summary=summary, inputs=inputs,
                  metrics=[{k: row[k] for k in ('label', 'value', 'unit', 'basis')} for row in proof],
                  rows=[], tables={'계산 결과': [dict(항목=row['label'], 값=row['value'], 단위=row['unit'], 근거=row['basis'])
                                             for row in proof]},
                  limitations=list(LIMITS),
                  document=dict(version='laundry-voc-v1', mode=mode, proof=proof, trace=work,
                                source_snapshot={'sources': [dict(title=title, url=url) for title, url in SOURCES]}),
                  adapter_request=dict(fields=fields.copy(), question=question, pending=pending))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question'], request['pending']) != result:
        raise ValueError('세탁소 입력과 저장된 계산 기록이 일치하지 않습니다.')


def columns(result):
    proof = result['document']['proof']
    values = [f'{shown(row["value"])} {row["unit"]}' for row in proof]
    trace = result['document']['trace']
    applied = {}
    if result['document']['mode']=='cost' and trace['grant'] is not None:
        applied['장비 일회 보조금 합계'] = ' · '.join(
            f'{label} {shown(trace["cost"][arm])} 원' for arm,label in DEVICES.items())
    if result['document']['mode'] in ('material','evidence','operation') and all(
            trace['amounts'][arm] is not None for arm in ('base','policy')):
        base,alternative = (shown(trace['amounts'][arm]) for arm in ('base','policy'))
        applied['함유 VOC 감소'] = f'같은 기간 · 기준 {base} kg/년 · 대안 {alternative} kg/년'
    inputs = [EquationValue(row['label'],applied.get(row['label']) or
                            (f'{row["inputs"]} · {value}' if row['expression'].startswith('기록값 · ') else row['inputs']))
              for row,value in zip(proof,values,strict=True)]
    return (inputs,
            [EquationValue(row['label'], row['expression'], value) for row, value in zip(proof, values, strict=True)],
            [EquationValue(row['label'], value) for row, value in zip(proof, values, strict=True)])
