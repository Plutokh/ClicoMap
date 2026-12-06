"""Build the same TAN balance for the analysis, record, and exported result."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.manure_storage import INPUTS, assess

from .worked_model import EquationValue


KIND = 'manure_storage'
TITLES = {
    'rank': '돈사 저장조 덮개 설치 우선순위',
    'cover': '농가별 저장조 덮개 감축량',
    'interval': '반출 간격에 따른 저장조 덮개 효과',
    'evidence': '저장조 암모니아 산정에 필요한 자료',
    'stages': '축사·저장조·운반의 암모니아 질량수지',
}
SOURCES = (
    ('EMEP/EEA 2023 · 분뇨관리 TAN의 단계별 질량수지',
     'https://www.eea.europa.eu/en/analysis/publications/emep-eea-guidebook-2023/part-b-sectoral-guidance-chapters/3-agriculture/3-b-manure-management-2023'),
    ('홍성군 · 축산분뇨처리시설 확대 및 악취저감 사업 2022–2024',
     'https://www.hongseong.go.kr/thumbnail/ppldgDtl/PD_202411280436459471.pdf'),
    ('Misselbrook 외 · 저장 온도와 덮개를 바꾼 슬러리 실험',
     'https://acsess.onlinelibrary.wiley.com/doi/10.2134/jeq2015.12.0618'),
)
LIMITS = (
    '액상분뇨가 균등하게 유입되고 매 주기 전량 반출되는 상황의 연간화 시나리오입니다. 저장 단계에서 TAN 손실은 암모니아만 고려합니다.',
    '무덮개 손실률과 덮개별 계수는 같은 저장조 액면·온도·pH 조건의 현장 자료나 명시한 시나리오가 필요합니다. 공개 문헌은 계산 구조와 영향 변수의 근거입니다.',
    '운반계수에는 운반 중 해당 분뇨의 암모니아 손실만 포함합니다. 살포, 차량 배기가스, 지역 PM2.5 농도는 별도 평가 대상입니다.',
)
FUNCTION = 'F(x) = 1 + expm1(−x)/x, F(0) = 0 · x = −ln(1−일 손실률/100) × 덮개 상대계수/100 × 반출 간격'
EVIDENCE = (
    ('축종·사육 기간', '평균 개체 수, 성장단계 구성, 두당 연간 TAN 자료'),
    ('저장조 투입', '분뇨량과 저장조 유입 TAN 또는 농도×유량, 축사 배출 후의 질소 기준'),
    ('저장 운영', '유효 용량·하루 유입량·액면, 반출일지·반출 잔량'),
    ('배출·덮개', '같은 온도·pH·액면 조건의 NH₃ 손실 자료, 기존·신규 덮개의 노출 계수'),
    ('운반', '반출 TAN, 차량 밀폐·적재·운반시간 및 같은 경계의 NH₃ 손실'),
)


def shown(value):
    return f'{value:,.7f}'.rstrip('0').rstrip('.') if value else '0'


def build(fields, question, pending=None):
    mode = fields['mode']
    work = assess(fields)
    proof = []

    def add(label, value, unit, applied, expression, basis='사용자 조건의 모형 추정'):
        proof.append(dict(label=label,value=value,unit=unit,basis=basis,inputs=applied,
                          expression=f'{expression} = {shown(value)} {unit}'))

    def contrast(label, row):
        before, after = row['current'], row['new']
        tan, x, y = map(shown, (before['tan'], before['exposure'], after['exposure']))
        add(label,row['reduction'],'kg NH₃/년',
            f'TAN {tan}kg-N/년 · {row["days"]}일 · 무덮개 {shown(before["rate"])}%/일 · 계수 {shown(before["cover"])}%→{shown(after["cover"])}%',
            f'{tan} × [F({x}) − F({y})] × 17/14')

    def volume(label, row, inflow):
        if 'volume' in row:
            sym = '≤' if row['fits'] else '>'
            add(label,row['volume'],'m³',f'유효 용량 {shown(row["capacity"])}m³ · 사용량 {sym} 용량',
                f'{shown(inflow)} × {row["days"]}',
                basis='사용자 유입·용량 확인')

    def storage_mass(label, row):
        add(label,row['nh3'],'kg NH₃/년',
            f'TAN {shown(row["tan"])}kg-N/년 · {row["days"]}일 · 무덮개 {shown(row["rate"])}%/일 · 계수 {shown(row["cover"])}%',
            f'{shown(row["tan"])} × F({shown(row["exposure"])}) × 17/14')

    tables = {}
    notes = []
    if mode in ('rank','cover'):
        ranking_mode = mode == 'rank'
        by_code = {item['code']:item for item in work['sites']}
        ordered = work['ranked'] if ranking_mode else [code for code in by_code if 'reduction' in by_code[code]]
        position = {code:i for i,code in enumerate(ordered,1)} if ranking_mode else {}
        if not ranking_mode and work['complete']:
            add('대상 농가 전체 순감축',work['total'],'kg NH₃/년',
                f'농가 {len(ordered)}곳 · 동일한 1년 · 저장조 단계',
                ' + '.join(f'({shown(by_code[code]["reduction"])})' for code in ordered))
        for code in ordered:
            contrast(f'농가 {code} 추가 감축',by_code[code])
        if 'covered' in fields and 'farms' in fields:
            count = fields['farms'] - fields['covered']
            add('임시 덮개 사용으로 보고되지 않은 농가',count,'곳',
                f'대상 {fields["farms"]}곳 · 임시 덮개 {fields["covered"]}곳',
                f'{fields["farms"]} − {fields["covered"]}',basis='사용자 입력 수량')
        tables['농가별 후보'] = [
            {'농가':code,**({'순서':position.get(code)} if ranking_mode else {}),
             '현재 NH₃(kg/년)':by_code[code].get('current',{}).get('nh3'),
             '설치 후 NH₃(kg/년)':by_code[code].get('new',{}).get('nh3'),
             '추가 감축(kg/년)':by_code[code].get('reduction'),
             '저장량(m³)':by_code[code].get('volume'),'유효 용량(m³)':by_code[code].get('capacity'),
             '판정':('용량 초과' if by_code[code].get('fits') is False else
                   '입력 확인' if by_code[code]['missing'] or 'reduction' not in by_code[code] else
                   '효과 없음 또는 배출 증가' if by_code[code]['reduction'] <= 0 else '비교 가능')}
            for code in dict.fromkeys([*ordered,*sorted(by_code)])]
        if ordered and ranking_mode:
            scope='전체 대상' if work['complete'] else '입력 확인이 끝난 농가만'
            winners=[code for code in ordered if by_code[code]['reduction'] > 0]
            ranking=' → '.join(f'농가 {code}' for code in winners)
            notes.append(f'**{scope}** · '+(ranking if ranking else '추가 감축을 내는 후보가 없습니다.'))
            if len(ordered)>1 and by_code[ordered[0]]['reduction']==by_code[ordered[1]]['reduction']:
                notes.append('가장 큰 감축량이 같은 후보가 있어 설치 우선순위를 공동으로 봅니다.')
        if not ranking_mode:
            if 'farms' in fields:
                notes.append(f'대상 {fields["farms"]}곳 중 기존·신규 덮개를 비교할 수 있는 농가는 {len(ordered)}곳입니다.')
            else:
                notes.append('대상 농가 수를 확인하면 전체 산정의 범위를 잡을 수 있습니다.')
            if work['complete']:
                notes.append(f'전체 순감축 추정은 연 **{shown(work["total"]/1_000)}톤 NH₃**입니다.')
            else:
                notes.append('농가별 질소 유입과 배출계수가 갖춰지면 합산합니다. 저장조 용량은 취급 가능한 분뇨량을 확인하는 데 씁니다.')
                tables['필요한 자료'] = [dict(검토=label,확인=detail) for label,detail in EVIDENCE[1:4]]
        if 'covered' in fields:
            notes.append(f'현재 임시 덮개를 쓰는 농가 **{fields["covered"]}곳**을 기존 상태로 기록했습니다.')
    elif mode == 'interval':
        arms = work['arms']
        if work['delta'] is not None:
            a,b = arms['days_a'], arms['days_b']
            add('반출 간격 변경에 따른 덮개 효과 차',work['delta'],'kg NH₃/년',
                f'반출 {a["days"]}일→{b["days"]}일 · 연간 TAN 고정',
                f'{shown(b["reduction"])} − ({shown(a["reduction"])})')
        for key,label in (('days_a','기준'),('days_b','대안')):
            if not (row:=arms.get(key)):
                continue
            if 'reduction' in row:
                contrast(label+' 반출 간격의 덮개 감축',row)
            if row.get('fits') is False:
                notes.append(f'{label} {row["days"]}일 주기는 유효 저장용량을 초과합니다.')
                volume(label+' 반출 직전 예상 저장량',row,fields['inflow'])
        for key,label in (('days_a','기준'),('days_b','대안')):
            row = arms.get(key,{})
            for name, cover in (('current','현재 덮개'),('new','신규 덮개')):
                if name in row:
                    storage_mass(f'{label} {cover} 배출',row[name])
            if row.get('fits'):
                volume(label+' 반출 직전 예상 저장량',row,fields['inflow'])
        if 'capacity' not in fields and 'inflow' not in fields and any('reduction' in row for row in arms.values()):
            notes.append('유효 용량과 유입량을 추가하면 각 반출안의 저장 가능 여부를 검토할 수 있습니다.')
    elif mode == 'stages':
        for key,label,rate in (('barn','축사','barn_loss'),('storage','저장조',None),('haul','외부 운반','haul_loss')):
            if key not in work:
                continue
            row = work[key]
            if key == 'storage':
                storage_mass('저장조 암모니아 배출',row)
            else:
                t, r = map(shown,(row['tan'],fields[rate]))
                add(label+' 암모니아 배출',row['nh3'],'kg NH₃/년',
                    f'해당 단계 유입 TAN {t}kg-N/년 · 손실 비율 {r}%',f'{t} × {r}/100 × 17/14')
        if 'total' in work:
            total = ' + '.join(shown(work[key]['nh3']) for key in ('barn','storage','haul'))
            add('축사·저장조·운반 합계',work['total'],'kg NH₃/년','서로 겹치지 않는 3단계',total)
        if 'transfer_gap' in work:
            a,b = work['barn']['remaining_n'],fields['tan']
            add('축사 배출 후 TAN−저장조 실입력 TAN',work['transfer_gap'],'kg-N/년',
                f'축사 배출 후 {shown(a)} · 저장조 실입력 {shown(b)}',f'{shown(a)} − {shown(b)}',
                basis='사용자 질소 인계 대조')
            if abs(work['transfer_gap']) > 1e-9:
                notes.append('축사와 저장조 사이 TAN이 맞지 않아 세 단계 합계를 보류했습니다. 반출·처리·추가유입 기록을 확인해 주세요.')
        if 'animal_input' in work:
            a,b = fields['animals'],fields['animal_tan']
            add('두수 기준 축사 유입 TAN 참고',work['animal_input'],'kg-N/년',
                f'{a}두 · 두당 {shown(b)}kg-N/두/년',f'{a} × {shown(b)}')
        if 'storage_volume_exceeded' in work:
            notes.append('기준 반출 간격에서 유효 저장용량을 초과해 저장조와 운반량 계산을 보류했습니다.')
    else:
        tables['필요한 자료'] = [dict(검토=label,확인=detail) for label,detail in EVIDENCE]
        notes.append('두수는 활동량입니다. 저장조로 실제 들어가는 TAN과 저장 운영 및 배출자료가 있으면 저장단계 NH₃를 산정할 수 있습니다.')
    if not proof:
        for key in ('farms','animals','days_a','days_b','tan'):
            if key in fields:
                label,unit = INPUTS[key]
                add(label,fields[key],unit,'사용자 제시 조건',f'입력 {shown(fields[key])}',basis='사용자 입력')
    inputs = [dict(label=label,value=fields[key],unit=unit,basis='사용자 입력',source='대화')
              for key,(label,unit) in INPUTS.items() if key in fields]
    for code, values in sorted(fields.get('sites',{}).items()):
        inputs.extend(dict(label=f'농가 {code} · {label}',value=values[key],unit=unit,basis='사용자 입력',source='대화')
                      for key,(label,unit) in INPUTS.items() if key in values)
    for key,label,names in (('region_name','지역',{}),('hydraulic','저장 운전 조건',
                            {'complete':'균등 유입·매 주기 전량 반출','incomplete':'부분 반출 또는 잔량 있음'}),
                           ('equal_cost','비용 기준',{True:'동일 비용',False:'비용이 서로 다름'})):
        if key in fields:
            inputs.append(dict(label=label,value=names.get(fields[key],fields[key]),unit='',basis='사용자 조건',source='대화'))
    summary = '\n\n'.join(notes)
    numeric = '\n'.join(f'- {row["label"]} **{shown(row["value"])} {row["unit"]}**' for row in proof[:4])
    summary = '\n\n'.join(part for part in (summary,numeric) if part)
    tables['계산·입력 기록'] = [dict(항목=row['label'],값=row['value'],단위=row['unit'],근거=row['basis']) for row in proof]
    answer = dict(kind=KIND,title=TITLES[mode],summary=summary,inputs=inputs,rows=[],tables=tables,
                  metrics=[{key:row[key] for key in ('label','value','unit','basis')} for row in proof],
                  limitations=list(LIMITS),
                  document=dict(version='manure-storage-v1',mode=mode,proof=proof,trace=work,
                                source_snapshot=dict(sources=[dict(title=title,url=url) for title,url in SOURCES])),
                  adapter_request=dict(fields=fields,question=question,pending=pending))
    if mode=='cover' and not any('reduction' in item for item in work['sites']):
        answer['document']['scope_pending'] = True
    answer['seal'] = fingerprint(answer)
    return answer


def validate_result(result):
    request = result['adapter_request']
    if result != build(request['fields'],request['question'],request['pending']):
        raise ValueError('저장조 결과가 기록된 입력과 일치하지 않습니다.')


def columns(result):
    proof = result['document']['proof']
    if result['document'].get('scope_pending'):
        given = [EquationValue(item['label'],f"{item['value']} {item['unit']}".strip()) for item in result['inputs']]
        return (given or [EquationValue('대상 농가','농가 수와 저장조 자료 확인')],
                [EquationValue('농가별 덮개 감축',FUNCTION),
                 EquationValue('전체 대상 농가 감축','Σ [농가별 기존 NH₃ − 설치 후 NH₃]')],
                [EquationValue('전체 NH₃ 감축','대상 농가별 배출·운영 자료 필요')])
    values = [f'{shown(row["value"])} {row["unit"]}' for row in proof]
    applied = [f'사용자 입력 {value}' if row['inputs']=='사용자 제시 조건' else row['inputs']
               for row,value in zip(proof,values,strict=True)]
    return ([EquationValue(row['label'],source) for row,source in zip(proof,applied,strict=True)],
            [EquationValue(row['label'],row['expression'],value) for row,value in zip(proof,values,strict=True)],
            [EquationValue(row['label'],value) for row,value in zip(proof,values,strict=True)])
