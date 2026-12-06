"""Use the same named results in analysis, calculation records and downloads."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.market_electrification import FUELS, SPECS, compare

from .worked_model import EquationValue


KIND = 'market_electrification'
TITLE = '야시장 노점 전기 인입·배터리 임차 비교'
METHOD = '같은 노점 공급량에서 인입·임차 및 충전 비용을 계산하고, 현장 연료 배출과 전기 소비에 따른 배출을 구분합니다.'
SECTIONS = {'cost':'설치·운영비','days':'개장일 비교','ledger':'연료 장부','emissions':'현장·전력 배출'}
SOURCES = (
    ('부산광역시 · 부평깡통야시장 소개와 영업시간', 'https://www.busan.go.kr/news/totalnews01/view?dataNo=72220&gugun=Next'),
    ('한국전력 · 2022년 12월 시행 시설부담금 단가표', 'https://cyber.kepco.co.kr/ckepco/notice_jpg/notice_20220729.pdf'),
    ('미국 EPA · 소비전력과 발전 위치의 배출 산정 경계', 'https://www.epa.gov/sites/default/files/2020-08/documents/egrid_footprinting.pdf'),
)
LIMITS = (
    '인입 견적은 노점당 시공비를 입력합니다. 공용 수전·외부 시설부담금·장비비·부가세·보조금이 포함되는지는 실제 견적 범위를 확인합니다.',
    '임차료에 충전 전기비가 포함될 때는 별도로 더하지 않습니다. 월 기본요금을 포함할 때는 대안별 계약 개월 수를 사용합니다.',
    '노점에 공급한 전력량과 충전 계량기의 사용량을 구분합니다. 필요한 피크 전력·배터리 용량·가동 중 교체 횟수는 설비 검토에서 확인합니다.',
    '영수증은 구매량을 확인하는 자료입니다. 시작·종료 재고, 반품·이전, 타용도를 맞춰 집계 기간 사용량을 계산하고 노점별 실사용은 노점별 장부로 확인합니다.',
    '현장 수치는 입력한 LPG와 숯의 연소 부문입니다. 기름·음식에서 생기는 조리매연, 보행자 농도 및 건강편익은 별도 자료로 평가합니다.',
    '전기 배출에는 인입과 충전에 적용할 동일 소비단 배출계수를 사용합니다. 실제 발전원과 충전 시점이 다르면 해당 공급 경계를 확인합니다.',
)


def n(value):
    return f'{value:,.6f}'.rstrip('0').rstrip('.')


def _proof(fields, work):
    rows = []

    def add(group,key,label,value,unit,applied,formula):
        if value is not None:
            rows.append(dict(group=group,key=key,label=label,value=value,unit=unit,
                             inputs=applied,expression=f'{formula} = {n(value)} {unit}' if formula else f'입력값 적용 · {n(value)} {unit}'))

    ledger = work['ledger']
    add('ledger','purchases','영수증 구매량',ledger['purchased'],'kg','같은 기간에 산 연료의 질량',None)
    if ledger['used'] is not None:
        p,a,b,r,o = (fields[key] for key in ('purchases','opening','closing','returns','other'))
        fuel = FUELS[fields['ledger_fuel']]
        add('ledger','used',fuel+' 장부 사용량',ledger['used'],'kg',
            f'구매 {n(p)} · 시작 {n(a)} · 종료 {n(b)} · 반품·이전 {n(r)} · 타용도 {n(o)} kg',
            f'{n(p)} + {n(a)} − {n(b)} − {n(r)} − {n(o)}')
        if ledger['average'] is not None:
            count = fields['ledger_sites']
            add('ledger','average','장부 노점당 평균 사용량',ledger['average'],'kg/곳',
                f'집계 사용량 {n(ledger["used"])}kg · 집계 {n(count)}곳',f'{n(ledger["used"])} ÷ {n(count)}')

    versions = (('earlier',work['earlier']),('present',work['present'])) if work['earlier'] is not None else (('present',work['present']),)
    for version,row in versions:
        period = f' {n(row["days"])}일' if row['days'] is not None else ''
        prefix = (('기준' if version=='earlier' else '대안')+period+' · ') if work['earlier'] is not None else ''
        if row['delivered'] is not None:
            places,days,load = fields['sites'],row['days'],fields['load']
            add('cost',version+'_delivered',prefix+'노점 공급 전력량',row['delivered'],'kWh/년',
                f'{n(places)}곳 · {n(days)}일 · 하루 {n(load)}kWh/곳',f'{n(places)} × {n(days)} × {n(load)}')
        if row['charged'] is not None:
            applied = f'노점 공급 {n(row["delivered"])}kWh · 효율 {n(fields["efficiency"])}%'
            add('cost',version+'_charged',prefix+'배터리 충전 전력량',row['charged'],'kWh/년',applied,
                f'{n(row["delivered"])} ÷ {n(fields["efficiency"])}%')
        if row['wire_fixed'] is not None:
            add('cost',version+'_wire_fixed',prefix+'인입 공사 일회 비용',row['wire_fixed'],'원',
                f'{n(fields["sites"])}곳 · 노점당 견적 {n(fields["wire_quote"])}원',
                f'{n(fields["sites"])} × {n(fields["wire_quote"])}')
        if row['rental'] is not None:
            add('cost',version+'_rental',prefix+'연간 임차료',row['rental'],'원/년',
                f'{n(row["site_days"])}곳·일 · 하루 {n(fields["rental"])}원/곳',
                f'{n(row["site_days"])} × {n(fields["rental"])}')
        for arm,name in (('wire','인입안'),('battery','배터리안')):
            if row[arm+'_power'] is not None:
                bundled = arm=='battery' and fields.get('rental_includes_charge')
                energy = row['delivered'] if arm=='wire' else row['charged']
                rate = row[arm+'_rate']
                add('cost',version+'_'+arm+'_power',prefix+name+' 별도 전기 사용료',row[arm+'_power'],'원/년',
                    '임차료에 충전 전기비 포함' if bundled else f'{n(energy)}kWh · {n(rate)}원/kWh',
                    None if bundled else f'{n(energy)} × {n(rate)}')
            if row[arm+'_fee'] is not None and arm+'_monthly' in fields and arm+'_months' in fields:
                fee,months = fields[arm+'_monthly'],fields[arm+'_months']
                add('cost',version+'_'+arm+'_fee',prefix+name+' 연간 기본요금',row[arm+'_fee'],'원/년',
                    f'월 {n(fee)}원 · 계약 {n(months)}개월',f'{n(fee)} × {n(months)}')
            if row[arm+'_first'] is not None:
                parts = [row['wire_fixed'],row['wire_power']] if arm=='wire' else [row['rental'],row['battery_power']]
                expenses = ['일회 인입', '전기 사용'] if arm=='wire' else ['임차', '별도 충전']
                if fields['fees']=='include':
                    parts.append(row[arm+'_fee'])
                    expenses.append('기본요금')
                detail = ' · '.join(f'{expense} {n(cost)}원' for expense,cost in zip(expenses,parts,strict=True))
                add('cost',version+'_'+arm+'_first',prefix+name+' 첫해 비용',row[arm+'_first'],'원',detail,
                    ' + '.join(n(cost) for cost in parts))
                if arm=='wire':
                    add('cost',version+'_wire_repeat',prefix+'인입안 연간 반복비',row['wire_repeat'],'원/년',
                        ' · '.join(f'{expense} {n(cost)}원' for expense,cost in zip(expenses[1:],parts[1:],strict=True)),
                        ' + '.join(n(cost) for cost in parts[1:]))
        if row['difference'] is not None:
            a,b = row['wire_first'],row['battery_first']
            add('cost',version+'_difference',prefix+'첫해 비용 차(인입−배터리)',row['difference'],'원',
                f'인입 {n(a)}원 · 배터리 {n(b)}원',f'{n(a)} − {n(b)}')

        species = fields.get('pollutant')
        if row['before'] is not None:
            masses = row['masses']
            terms = ['0' if masses[fuel]==0 else f'{n(masses[fuel])} × {n(fields[fuel+"_factor"])}' for fuel in FUELS]
            factors = ' · '.join(f'{FUELS[fuel]} {n(mass)}kg 연소' if mass==0 else
                               f'{FUELS[fuel]} {n(mass)}kg × {n(fields[fuel+"_factor"])}g/kg' for fuel,mass in masses.items())
            add('emissions',version+'_before',prefix+'기존 골목 연료 연소 '+species,row['before'],'kg/년',factors,
                '('+' + '.join(terms)+') ÷ 1,000')
            if row['avoided'] is not None:
                percent = fields['replaced']
                add('emissions',version+'_avoided',prefix+'골목 연료 연소 '+species+' 감축',row['avoided'],'kg/년',
                    f'기존 연료 연소 {n(row["before"])}kg · 대체 {n(percent)}%',f'{n(row["before"])} × {n(percent)}%')
                add('emissions',version+'_remaining',prefix+'전환 후 남는 연료 연소 '+species,row['remaining'],'kg/년',
                    f'기존 {n(row["before"])}kg · 감축 {n(row["avoided"])}kg',f'{n(row["before"])} − {n(row["avoided"])}')
        for arm,measure,name in (('wired_grid','delivered','인입안'),('battery_grid','charged','배터리안')):
            if row[arm] is not None:
                electricity,factor = row[measure],fields['grid_factor']
                add('emissions',version+'_'+arm,prefix+name+' 전력 부문 '+species,row[arm],'kg/년',
                    f'소비단 {n(electricity)}kWh × {n(factor)}g/kWh',f'{n(electricity)} × {n(factor)} ÷ 1,000')

    names = {'wire_first':'인입안 첫해 비용 변화','battery_first':'배터리안 첫해 비용 변화','avoided':'골목 연료 감축량 변화',
             'wired_grid':'인입안 전력 배출 변화','battery_grid':'배터리안 전력 배출 변화'}
    for key,value in work['change'].items():
        earlier,present = work['earlier'],work['present']
        unit = '원' if key.endswith('_first') else 'kg/년'
        add('days','change_'+key,names[key],value,unit,
            f'기준 {n(earlier["days"])}일 · 대안 {n(present["days"])}일',f'{n(present[key])} − {n(earlier[key])}')
    return rows


def _ordered(rows, focus):
    if focus=='ledger':
        keys = ['used','average','purchases']
    elif focus=='days':
        keys = ['change_wire_first','change_battery_first','change_avoided','change_wired_grid','change_battery_grid',
                'earlier_wire_first','present_wire_first','earlier_battery_first','present_battery_first','present_delivered']
    elif focus=='emissions':
        keys = ['present_avoided','present_wired_grid','present_battery_grid','present_before','present_remaining',
                'present_delivered','present_charged']
    else:
        keys = ['present_wire_first','present_battery_first','present_difference','present_wire_repeat','present_charged',
                'present_wire_fixed','present_rental','present_delivered']
    index = {key:i for i,key in enumerate(keys)}
    order = sorted(rows,key=lambda row:(index.get(row['key'],len(keys)),row['group']!=focus))
    return order


def build(fields, question, pending=None):
    work = compare(fields)
    focus = fields.get('focus','cost')
    record = _ordered(_proof(fields,work),focus)
    inputs = [dict(label='검토 지역',value=fields['region_name'],unit='',basis='사용자 지정',source='대화')] if fields.get('region_name') else []
    inputs.extend(dict(label=title,value=fields[key],unit=unit,basis='사용자 입력',source='대화')
                  for key,(title,unit,_) in SPECS.items() if key in fields)
    if fields.get('fees'):
        inputs.append(dict(label='기본요금 반영',value='별도' if fields['fees']=='separate' else '포함',unit='',basis='사용자 선택',source='대화'))
    tables={}
    for kind,title in SECTIONS.items():
        if entries := [dict(항목=row['label'],값=row['value'],단위=row['unit']) for row in record if row['group']==kind]:
            tables[title]=entries
    metrics=[dict(label=row['label'],value=row['value'],unit=row['unit'],
                  basis='사용자 조건 · 연료 장부' if row['group']=='ledger' else '사용자 조건 · 대안 계산') for row in record]
    preferred=[row for row in record if row['group']==focus]
    if focus=='days' and not preferred:
        preferred=[row for row in record if row['group']=='cost' and row['key'].endswith('_first')]
    summary=' · '.join(f"{row['label']} **{n(row['value'])}{row['unit']}**" for row in preferred[:3])
    if not summary:
        summary='확인한 야시장 조건으로 비용 또는 배출 비교를 준비합니다.'
    before, after = work['earlier'], work['present']
    if focus=='days' and before and None not in (before['difference'],after['difference']):
        comparisons=[]
        for label,row in (('기준',before),('대안',after)):
            difference=row['difference']
            outcome=('같은 비용' if difference==0 else
                     f'{"인입안" if difference<0 else "배터리안"}이 {n(abs(difference))}원 낮음')
            comparisons.append(f'{label} {n(row["days"])}일은 {outcome}')
        summary += '\n\n'+' · '.join(comparisons)
    if focus in ('cost','days') and fields.get('fees')=='separate':
        summary += '\n\n월 기본요금 별도 비교'
    result=dict(kind=KIND,title=TITLE,summary=summary,metrics=metrics,inputs=inputs,rows=[],tables=tables,limitations=list(LIMITS),
                document=dict(version='market-electrification-v1',method=METHOD,trace=work,proof=record,focus=focus,
                              source_snapshot={'sources':[dict(title=name,url=url) for name,url in SOURCES]}),
                adapter_request=dict(fields=fields.copy(),question=question,pending=pending))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'],request['pending']) != result:
        raise ValueError('야시장 입력과 저장된 계산 기록이 일치하지 않습니다.')


def columns(result):
    rows = result['document']['proof']
    values = [f"{n(row['value'])} {row['unit']}" for row in rows]
    return ([EquationValue(row['label'],row['inputs']) for row in rows],
            [EquationValue(row['label'],row['expression'],value) for row,value in zip(rows,values,strict=True)],
            [EquationValue(row['label'],value) for row,value in zip(rows,values,strict=True)])


def summary_columns(result, full):
    return tuple(column[:5] for column in full)
