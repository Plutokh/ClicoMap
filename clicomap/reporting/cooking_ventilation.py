"""Reconcile first-screen inputs and evaluated outcomes for cooking exhaust."""

from clicomap.planning.cooking_ventilation import GROUPS, INPUTS, calculate
from clicomap.planning.documents import fingerprint

from .worked_model import EquationValue


KIND = 'cooking_ventilation'
TITLES = {'rank':'조리 배기장치 지원 우선순위', 'service':'조리 배기장치 관리 간격',
          'duct':'조리 배기 덕트 한 지점의 측정', 'evidence':'조리 배기 민원과 실외 PM 관측'}
SOURCES = (
    ('환경부·한국환경공단 · 음식점 조리매연 관리 가이드북 4·5장',
     'https://clik.nanet.go.kr/clikr-collection/policyinfo/228/1076/2025/CLIKC1557289352185777_attach_3.pdf'),
    ('광주광역시 · 생활악취 저감 및 방지 조례 공개본',
     'https://www.law.go.kr/LSW/ordinInfoP.do?ordinSeq=1855297'),
)
LIMITS = {
    'rank':'그룹별 조리시간 및 감축량은 입력한 점포의 합입니다. 오후 그룹을 나눌 때 같은 업소를 중복 집계하지 않습니다. 실제 지원 조합을 고르려면 가게별 견적과 가능한 지원 물량이 필요합니다.',
    'service':'열화는 같은 장치·운전 조건의 두 효율에서 적합합니다. 세척·교체로 직후 효율이 복원되고 연간 유입이 균일한 시나리오입니다. 단순 점검의 관리 변화와 장치별 실제 청소·교체 주기는 따로 확인합니다.',
    'duct':'상류·하류의 시료와 유량은 한 매장·장치·동일 조리 조건의 자료입니다. 다른 매장에 이전하려면 조리 방식, 설비, 후드 포집, 풍량과 대표 기간을 확인합니다. 미포집 배출과 주변 농도는 별도입니다.',
    'evidence':'민원은 접수기록, 실외 PM은 지정한 측정 위치와 기간의 농도입니다. 두 지표의 수치와 방향을 각각 확인합니다. 효과를 귀속하려면 배경농도, 기상, 다른 배출원과 대조 구간을 확인합니다.',
}


def shown(value):
    return f'{value:,.4f}'.rstrip('0').rstrip('.')


def _proof(f, result):
    rows = []
    mode = f['mode']
    species = f.get('pollutant','PM')

    def add(label,value,unit,applied,formula=None,basis='사용자 조건 계산'):
        if value is not None:
            formatted = f'{shown(value)} {unit}'
            rows.append(dict(label=label,value=value,unit=unit,basis=basis,inputs=applied,
                             expression=f'{formula} ≈ {formatted}' if formula else f'입력 기록 · {formatted}'))

    if mode=='rank':
        for key, group in result['groups'].items():
            label=GROUPS[key]
            n,h,r,e=(f.get(key+'_'+item) for item in ('shops','hours','rate','removed'))
            if group['saved'] is not None:
                add(label+' 연간 '+species+' 감축',group['saved'],'kg/년',
                    f'{shown(n)}곳 × {shown(h)}시간/곳 = {shown(group["hours"])}시간/년 · {shown(r)}g/시간 · {shown(e)}%',
                    f'{shown(n)} × {shown(h)} × {shown(r)} × {shown(e)}% ÷ 1,000')
            if group['hours'] is not None:
                add(label+' 조리시간 합계',group['hours'],'시간/년',
                    f'{shown(n)}곳 · {shown(h)}시간/곳',f'{shown(n)} × {shown(h)}')
            add(label+' 지원 신청 업소 수',n,'곳','해당 그룹에서 확인한 지원 대상 업소',basis='사용자 집계')
        return sorted(rows,key=lambda row: {'kg/년':0,'시간/년':1,'곳':2}[row['unit']])
    if mode=='service':
        if 'inspection_delta' in result:
            add('점검만 조정한 효율 차',0,'%p',
                f'점검 {shown(f["months_a"])}→{shown(f["months_b"])}개월 · 실제 청소·교체 동일',
                '같은 효율 경로 − 같은 효율 경로',basis='사용자 지정 조건')
        if arms:=result.get('arms'):
            k=result['decay']
            for arm, title in (('a','기준'),('b','대안')):
                row=arms[arm]
                m=row['months']
                rate=shown(row['mean_pct'])
                fresh=shown(f['fresh_pct'])
                inputs=f'직후 {fresh}% · {shown(f["tested_month"])}개월 후 {shown(f["tested_pct"])}% · k={k:.8g}/개월'
                integral=f'(1 − exp(−{k:.8g}t)) ÷ {k:.8g}' if k else 't'
                formula=f'{fresh} × [{row["cycles"]} × F({shown(m)}) + F({shown(row["tail"])})] ÷ 12, F(t)={integral}'
                add(title+' '+shown(m)+'개월 연평균 제거효율',row['mean_pct'],'%',inputs,formula)
                if row['removed_kg'] is not None:
                    mass=shown(f['inlet_kg'])
                    add(title+' 연간 '+species+' 제거',row['removed_kg'],'kg/년',f'유입 {mass}kg/년 · 연평균 {rate}%',f'{mass} × {rate}%')
            a,b=arms['a'],arms['b']
            add('관리 간격 변경에 따른 연평균 효율 차',a['mean_pct']-b['mean_pct'],'%p',
                f'기준 {shown(a["months"])}개월 · 대안 {shown(b["months"])}개월',f'{shown(a["mean_pct"])} − {shown(b["mean_pct"])}')
            if a['removed_kg'] is not None:
                add('대안의 연간 제거량 감소',a['removed_kg']-b['removed_kg'],'kg/년',
                    f'기준 {shown(a["removed_kg"])} · 대안 {shown(b["removed_kg"])} kg/년',
                    f'{shown(a["removed_kg"])} − {shown(b["removed_kg"])}')
        return rows
    if mode=='duct':
        for arm, label in (('a','상류'),('b','하류')):
            data=result['rows'][arm]
            c,q=data['concentration'],data['flow']
            add(label+' '+species+' 시료 농도',c,'mg/m³','해당 측정 지점에서 입력한 농도',basis='사용자 관측 입력')
            if data['mass_g_h'] is not None:
                add(label+' 덕트 '+species+' 질량률',data['mass_g_h'],'g/시간',f'{shown(c)}mg/m³ · {shown(q)}m³/시간',
                    f'{shown(c)} × {shown(q)} ÷ 1,000')
        if result['delta'] is not None:
            a,b=(row['mass_g_h'] for row in result['rows'].values())
            add('상류−하류 덕트 PM 질량률 차',result['delta'],'g/시간','한 장치의 같은 조리·운전 조건 시료',
                f'{shown(a)} − {shown(b)}')
            add('덕트 구간 질량 제거율',result['efficiency'],'%','위 질량률 차와 상류 질량률',
                f'({shown(a)} − {shown(b)}) ÷ {shown(a)} × 100')
            rows.sort(key=lambda row: not ('질량률 차' in row['label'] or '제거율' in row['label']))
        return rows

    for arm, label in (('a','시행 전'),('b','시행 후')):
        row=result['rows'][arm]
        add(label+' 실외 '+species+' 농도',row['ambient'],'µg/m³','해당 지점·기간의 관측 입력',basis='사용자 관측 입력')
        add(label+' 민원 접수',row['complaints'],'건','해당 기간의 접수기록',basis='사용자 접수기록')
        if row['per_day'] is not None:
            c,d=shown(row['complaints']),shown(row['days'])
            add(label+' 일평균 민원',row['per_day'],'건/일',f'{c}건 · {d}일',f'{c} ÷ {d}')
    a,b=result['rows'].values()
    if result['complaint_change'] is not None:
        add('일평균 민원 전−후 차',result['complaint_change'],'건/일','동일 범위·집계 기준',
            f'{shown(a["per_day"])} − {shown(b["per_day"])}')
    if result['ambient_change'] is not None:
        add('동일 지점 실외 PM 전−후 차',result['ambient_change'],'µg/m³','전후 동일 위치·방법·평균시간',
            f'{shown(a["ambient"])} − {shown(b["ambient"])}')
    return sorted(rows,key=lambda row:'전−후 차' not in row['label'])


def build(fields, question, pending=None):
    mode=fields['mode']
    trace=calculate(fields)
    proof=_proof(fields,trace)
    summary=[]
    if mode=='rank':
        labels={'shops':'업소 수','hours':'조리시간 합계','saved':'연간 감축량'}
        for key,tiers in trace['orders'].items():
            ordered=' → '.join(' = '.join(GROUPS[item] for item in group) for group in tiers)
            summary.append(f'- {labels[key]} 기준 **{ordered}**')
    endpoints=[r for r in proof if '차' in r['label'] or '감소' in r['label']]
    summary.extend(f'- {r["label"]} **{shown(r["value"])} {r["unit"]}**' for r in (endpoints or proof)[:4])
    inputs=[dict(label=label,value=fields[key],unit=unit,source='대화',basis='사용자 입력')
            for key,(label,unit) in INPUTS.items() if key in fields]
    extras={'region_name':'검토 지역','pollutant':'입경','action':'점검·복원 구분',
            'paired_duct':'덕트 시료 비교 조건','comparable_complaints':'민원 집계 기준','paired_ambient':'실외 관측 일치'}
    for key,label in extras.items():
        if key in fields:
            value=fields[key]
            display={'inspect':'점검만 변경','restore':'관리 때 초기 효율 복원',True:'일치 확인',False:'조건 차이 확인'}.get(value,value)
            inputs.append(dict(label=label,value=display,unit='',source='대화',basis='사용자 조건'))
    record=dict(kind=KIND,title=TITLES[mode],summary='\n'.join(summary),inputs=inputs,
                metrics=[{k:r[k] for k in ('label','value','unit','basis')} for r in proof],rows=[],
                tables={'계산·입력 기록':[dict(항목=r['label'],값=r['value'],단위=r['unit'],근거=r['basis']) for r in proof]},
                limitations=[LIMITS[mode]],
                document=dict(version='cooking-ventilation-v1',trace=trace,proof=proof,mode=mode,
                              source_snapshot={'sources':[dict(title=name,url=url) for name,url in SOURCES]}),
                adapter_request=dict(fields=fields.copy(),question=question,pending=pending))
    record['seal']=fingerprint(record)
    return record


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question'],request['pending']):
        raise ValueError('조리 배기 계산이 저장한 조건과 일치하지 않습니다.')


def columns(result):
    proof=result['document']['proof']
    values=[f'{shown(r["value"])} {r["unit"]}' for r in proof]
    trace=result['document']['trace']
    operands={}
    if result['document']['mode']=='duct' and trace['delta'] is not None:
        before,after = (shown(trace['rows'][arm]['mass_g_h']) for arm in ('a','b'))
        rates = f'상류 {before} g/시간 · 하류 {after} g/시간'
        operands.update({'상류−하류 덕트 PM 질량률 차':rates,'덕트 구간 질량 제거율':rates})
    if result['document']['mode']=='evidence':
        before,after=(trace['rows'][arm] for arm in ('a','b'))
        if trace['complaint_change'] is not None:
            operands['일평균 민원 전−후 차'] = (
                f'시행 전 {shown(before["complaints"])}건/{shown(before["days"])}일 · '
                f'시행 후 {shown(after["complaints"])}건/{shown(after["days"])}일')
        if trace['ambient_change'] is not None:
            operands['동일 지점 실외 PM 전−후 차'] = (
                f'시행 전 {shown(before["ambient"])} µg/m³ · 시행 후 {shown(after["ambient"])} µg/m³')
    inputs = [EquationValue(row['label'],f'{operands[row["label"]]} · {row["inputs"]}' if row['label'] in operands
                            else f'{value} · {row["inputs"]}' if row['expression'].startswith('입력 기록 · ')
                            else row['inputs']) for row,value in zip(proof,values,strict=True)]
    return (inputs,
            [EquationValue(r['label'],r['expression'],value) for r,value in zip(proof,values,strict=True)],
            [EquationValue(r['label'],value) for r,value in zip(proof,values,strict=True)])


def first_columns(result, full):
    order={'service':('관리 간격 변경에 따른 연평균 효율 차','대안의 연간 제거량 감소'),
           'evidence':('일평균 민원 전−후 차','동일 지점 실외 PM 전−후 차'),
           'duct':('상류−하류 덕트 PM 질량률 차','덕트 구간 질량 제거율')}
    lead=order.get(result['document']['mode'],())
    return tuple(sorted(column,key=lambda row:lead.index(row.label) if row.label in lead else len(lead))[:4]
                 for column in full)
