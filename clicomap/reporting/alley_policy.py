"""Render the same alley-policy figures in result, replay and export views."""

from clicomap.planning.alley_policy import ENDPOINTS, FOOTPRINTS, INPUTS, SCOPES, calculate, paired_measurements
from clicomap.planning.documents import fingerprint

from .worked_model import EquationValue


KIND='alley_policy'
TITLES={'budget':'인쇄·조리 골목의 첫해 지원 조합','wind':'주간과 저녁의 골목 PM2.5 관측',
        'evidence':'골목의 VOC 표지물질과 PM2.5 측정','indicators':'인쇄 VOC·조리 PM2.5 성과 비교'}
SOURCES=(
    ('부천시 · 대기측정소와 공개 관측 항목','https://bucheon.go.kr/site/homepage/menu/viewMenu?menuid=148006007004'),
    ('에어코리아 · 최종확정 측정자료','https://www.airkorea.or.kr/web/last_amb_data?pMENU_NO=123'),
    ('기상청 · 방재기상관측 풍속과 품질 정보','https://data.kma.go.kr/data/grnd/selectAwsRltmList.do'),
    ('미국 EPA · 배경농도와 시간대·배출원 비교 방법',
     'https://www.epa.gov/system/files/documents/2024-11/guidance-on-developing-background-concentrations-for-use-in-modeling-demonstrations.pdf'),
)
LIMITS={
    'budget':'첫해 비교에서 입력한 두 사업을 전부 시행하거나 시행하지 않는 선택을 비교합니다. 같은 골목인지에 따라 지원 골목 수를 계산합니다. 인쇄 VOC와 조리 PM2.5는 해당 배출원의 직접 감축으로 제시합니다.',
    'wind':'각 시간대에서 동시간에 측정한 골목과 배경의 차이입니다. 주간과 저녁 차에는 배출 활동, 기상과 외부 유입이 함께 작용할 수 있습니다. 저풍속 기준은 사용자가 정하며, 관측 결과만으로 정책 시행 효과를 귀속하지 않습니다.',
    'evidence':'VOC 표지물질 ppb는 선택한 물질과 측정법의 결과이며 PM2.5 µg/m³는 해당 지점의 입자 질량농도입니다. 총 VOC 또는 특정 업소의 직접 배출량을 검증하려면 별도 물질·배출구·풍량 자료가 필요합니다.',
    'indicators':'인쇄 VOC와 조리 PM2.5 직접 감축은 물질별 kg/년으로 유지합니다. 비용 단위는 해당 항목에만 적용합니다. 주변 관측의 ppb·µg/m³는 별도 표입니다.',
}
OPTION_NAMES=('시행 보류','인쇄만','조리만','두 사업 함께')


def shown(value):
    return f'{value:,.6f}'.rstrip('0').rstrip('.')


def _proof(f, work):
    mode=f['mode']
    rows=[]

    def add(label,value,unit,applied,formula=None,basis='사용자 조건 계산'):
        if value is not None:
            v=f'{shown(value)} {unit}'
            rows.append(dict(label=label,value=value,unit=unit,basis=basis,inputs=applied,
                             expression=f'{formula} = {v}' if formula else f'기록값 · {v}'))

    if mode=='budget':
        options=work['options']
        if not options:
            return rows
        p,c=map(shown,(f['print_cost'],f['cook_cost']))
        both=options[3]
        if (index:=work['preferred']) is not None:
            selected=options[index]
            add('우선 시행안 첫해 지출',selected['total'],'원',OPTION_NAMES[index]+' · '+ENDPOINTS[f['priority']]+' 우선',
                f'{shown(selected["print_cost"])} + {shown(selected["cook_cost"])}')
        add('두 사업 첫해 지출',both['total'],'원',f'인쇄 {p}원 · 조리 {c}원 · {SCOPES[f["scope"]]}',f'{p} + {c}')
        site=f['footprint']
        add('두 사업 지원 골목 수',both['alleys'],'골목',
            f'{FOOTPRINTS[site]} · 상한 {shown(f["site_cap"])}골목',
            'max(1, 1)' if site=='same' else '1 + 1')
        add('두 사업 시행 뒤 예산 잔액',both['remaining'],'원',
            f'첫해 예산 {shown(f["budget"])}원 · 두 사업 지출 {shown(both["total"])}원',
            f'{shown(f["budget"])} − {shown(both["total"])}')
        for index, key, label, cost_key in (
                (1,'print_voc','인쇄 단독 첫해 지출','print_cost'),
                (2,'cook_pm','조리 단독 첫해 지출','cook_cost')):
            row=options[index]
            add(label,row['total'],'원',OPTION_NAMES[index]+' 1건',f'1 × {shown(row[cost_key])}')
            endpoint=ENDPOINTS['print' if index==1 else 'cook']
            add(endpoint+' 직접 감축',row[key],'kg/년',f'{OPTION_NAMES[index]} · 같은 첫해 기간')
        return rows
    if mode=='wind':
        a,b=work['rows'].values()
        inclusive=f.get('wind_inclusive',True)
        low_word,high_word=('이하','초과') if inclusive else ('미만','이상')
        if work['difference'] is not None:
            add('저녁−주간 골목 초과 농도 차',work['difference'],'µg/m³',
                f'저녁 {shown(b["increment"])} · 주간 {shown(a["increment"])} µg/m³',
                f'{shown(b["increment"])} − {shown(a["increment"])}')
        for key,label in (('day','주간'),('evening','저녁')):
            row=work['rows'][key]
            if row['increment'] is not None:
                street,background=map(shown,(row['street'],row['background']))
                weather=f' · 풍속 {shown(row["wind"])}m/s' if row['wind'] is not None else ''
                if row['low'] is not None:
                    weather+=f' (기준 {shown(f["wind_cut"])}m/s ' + (low_word if row['low'] else high_word)+')'
                add(label+' 골목−배경 PM2.5',row['increment'],'µg/m³',
                    f'골목 {street} · 동시간 배경 {background} µg/m³'+weather,f'{street} − {background}')
            elif row['street'] is not None or row['background'] is not None:
                for loc,loc_name in (('street','골목'),('background','배경')):
                    add(label+' '+loc_name+' PM2.5 입력',row[loc],'µg/m³','현장 입력',basis='사용자 관측 입력')
            if row['wind'] is not None:
                comparison=(' · 저풍속' if row['low'] else ' · 기준 '+high_word) if row['low'] is not None else ''
                applied=f'비교 기준 {shown(f["wind_cut"])}m/s {low_word}' if row['low'] is not None else '입력 풍속'
                add(label+' 풍속'+comparison,row['wind'],'m/s',applied,basis='사용자 관측 입력')
        return rows

    if mode=='indicators':
        for key,label in ENDPOINTS.items():
            row=work[key]
            add(label+' 직접 감축',row['mass'],'kg/년','사업 조건 또는 측정에 근거해 입력한 값')
            if row['cost_per_kg'] is not None:
                c,m=map(shown,(row['cost'],row['mass']))
                add(label+' 1kg당 첫해 비용',row['cost_per_kg'],'원/kg',
                    f'{SCOPES[f["scope"]]} {c}원 · 첫해 감축 {m}kg',f'{c} ÷ {m}')
        work=paired_measurements(f)
    names={'voc':f.get('marker') or 'VOC 표지물질','pm':'PM2.5'}
    for key,unit in (('voc','ppb'),('pm','µg/m³')):
        row=work[key]
        label=names[key]
        if row['delta'] is not None:
            a,b=map(shown,(row['before'],row['after']))
            add(label+' 전−후 관측 차',row['delta'],unit,
                f'시행 전 {a} · 후 {b} {unit} · 같은 지점·시간대·측정법',f'{a} − {b}')
    for key,unit in (('voc','ppb'),('pm','µg/m³')):
        for arm,period in (('before','시행 전'),('after','시행 후')):
            add(period+' '+names[key]+' 관측',work[key][arm],unit,'입력한 시료',basis='사용자 관측 입력')
    return rows


def _summary(fields, work, proof):
    mode=fields['mode']
    if mode=='budget' and work['options']:
        options=work['options']
        feasible=[OPTION_NAMES[index] for index,row in enumerate(options) if index and not row['unmet']]
        joint=options[3]
        line=' · '.join(feasible) or '현재 조건에서 가능한 시행안 없음'
        parts=[f'가능한 첫해 시행안 **{line}**']
        if joint['unmet']:
            parts.append('두 사업 동시 시행 제한 · '+', '.join(joint['unmet']))
        if (index:=work['preferred']) is not None:
            parts.append(f'{ENDPOINTS[fields["priority"]]} 우선에서 **{OPTION_NAMES[index]}**가 선택됩니다.')
        parts.append(f'두 사업 비용 **{shown(joint["total"])} 원** · 지원 골목 **{shown(joint["alleys"])} 골목**')
        return '\n\n'.join(parts)
    return '\n'.join(f'- {row["label"]} **{shown(row["value"])} {row["unit"]}**' for row in proof[:4])


def build(fields, question, pending=None):
    mode=fields['mode']
    work=calculate(fields)
    proof=_proof(fields,work)
    inputs=[dict(label=label,value=fields[key],unit=unit,basis='사용자 입력',source='대화')
            for key,(label,unit) in INPUTS.items() if key in fields]
    meta=(('region_name','검토 지역',{}),('scope','예산 범위',SCOPES),('footprint','골목 중복',FOOTPRINTS),
          ('priority','우선 물질',ENDPOINTS),('marker','VOC 표지물질',{}),
          ('wind_inclusive','저풍속 기준 경계',{True:'이하',False:'미만'}),
          ('wind_pair','골목·배경 시각 일치',{True:'일치 확인',False:'조건 차이 확인'}),
          ('pm_pair','기존 PM2.5 전후 비교 조건',{True:'일치 확인',False:'조건 차이 확인'}),
          ('measure_pair','전후 비교 조건',{True:'일치 확인',False:'조건 차이 확인'}))
    inputs.extend(dict(label=label,value=names.get(fields[key],fields[key]),unit='',basis='사용자 조건',source='대화')
                  for key,label,names in meta if key in fields)
    tables={'계산·입력 기록':[dict(항목=row['label'],값=row['value'],단위=row['unit'],근거=row['basis']) for row in proof]}
    if mode=='budget' and work['options']:
        tables['첫해 실행안']=[
            {'시행안':OPTION_NAMES[index], '인쇄 배분(원)':row['print_cost'],'조리 배분(원)':row['cook_cost'],
             '지원 골목':row['alleys'],'잔액(원)':row['remaining'],
             '인쇄 VOC(kg/년)':row['print_voc'],'조리 PM2.5(kg/년)':row['cook_pm'],
             '판정':' · '.join(row['unmet']) or '가능'}
            for index,row in enumerate(work['options'])]
    result=dict(kind=KIND,title=TITLES[mode],summary=_summary(fields,work,proof),inputs=inputs,
                metrics=[{k:row[k] for k in ('label','value','unit','basis')} for row in proof],
                rows=[],tables=tables,limitations=[LIMITS[mode]],
                document=dict(mode=mode,version='alley-policy-v1',proof=proof,trace=work,
                              source_snapshot={'sources':[dict(title=title,url=url) for title,url in SOURCES]}),
                adapter_request=dict(fields=fields.copy(),question=question,pending=pending))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question'],request['pending']):
        raise ValueError('골목 정책 계산이 저장한 조건과 일치하지 않습니다.')


def columns(result):
    proof=result['document']['proof']
    values=[f'{shown(row["value"])} {row["unit"]}' for row in proof]
    return ([EquationValue(row['label'],f'{row["inputs"]} · {value}' if row['expression'].startswith('기록값 · ')
                           else row['inputs']) for row,value in zip(proof,values,strict=True)],
            [EquationValue(row['label'],row['expression'],value) for row,value in zip(proof,values,strict=True)],
            [EquationValue(row['label'],value) for row,value in zip(proof,values,strict=True)])


def first_columns(result, full):
    preferred={'wind':('저녁−주간 골목 초과 농도 차','주간 골목−배경 PM2.5','저녁 골목−배경 PM2.5')}
    lead=preferred.get(result['document']['mode'],())
    return tuple(sorted(column,key=lambda row:lead.index(row.label) if row.label in lead else len(lead))[:4] for column in full)
