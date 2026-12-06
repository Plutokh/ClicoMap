"""Record compost control comparisons with repeatable substitutions and scope."""

from clicomap.planning.compost_control import INPUTS, assess
from clicomap.planning.documents import fingerprint

from .worked_model import EquationValue


KIND = 'compost_control'
TITLES = {
    'performance':'공동 퇴비장 세정탑 감축과 건조톤당 비용',
    'wastewater':'폐수 처리비 변경과 설치비 비교',
    'evidence':'두 시기 퇴비 수분과 배출 측정 대조',
    'incidence':'처리장 운영비와 농가 회피비용',
}
LABELS = {
    'region_name':'검토 지역','mode':'검토 항목','basis':'퇴비 중량 기준','material':'월 퇴비량의 공정 경계',
    'duct_pair':'세정탑 입·출구 측정 일치','representative':'시료의 월 대표성',
    'facility_basis':'시설 전체 질량수지의 전제','period_pair':'두 시기 측정·운전 비교 조건',
}
NAMES = {
    'basis':{'wet':'습중량','dry':'건조중량'},
    'material':{'raw':'원료 반입량','finished':'완성 퇴비 생산량'},
    'duct_pair':{True:'동시 측정·같은 기체 기준',False:'측정 조건 다름'},
    'representative':{True:'같은 시료 조건이 월 가동을 대표',False:'월 대표성 미확인'},
    'facility_basis':{True:'기준 무처리·발생량과 미포집 배출 고정',False:'미포집 배출 변화'},
    'period_pair':{True:'측정 위치·방법과 부숙 단계 일치',False:'조건이 다름'},
}
SOURCES = (
    ('국립축산과학원 · 퇴적 송풍식 퇴비화의 암모니아 발생 특성',
     'https://nias.go.kr/front/atis_FarmingApply_view.do?cmCode=M091023194037455&otptCode=CIEA001170'),
    ('공공데이터포털 · 김제시 돼지농장 가축분뇨 처리 현황',
     'https://www.data.go.kr/data/15139968/fileData.do?recommendDataYn=Y'),
    ('LIFE MEGA · 농장 건식·습식 세정의 실증과 운영 항목',
     'https://lifemega.unimi.it/wp-content/uploads/2024/02/Final-report-LIFE-MEGA.pdf'),
)
LIMITS = (
    '건조톤 분모는 완성 퇴비의 건물 중량입니다. 원료 반입량은 생산량 자료와 분리합니다.',
    '세정탑 제거량은 동시간 입·출구와 일치한 기체 기준에서 계산합니다. 시설 전체 감축에는 기준 무처리, 같은 발생부하와 미포집 배출을 확인한 시나리오 전제가 추가됩니다.',
    '설치비는 입력 수명과 할인율로 월 환산하거나 이미 환산한 값을 씁니다. 폐수와 기타 운영비를 확인하며 농가 회피비용은 처리장 지출에서 차감하지 않습니다.',
    '수분·측정·부숙 조건 차가 있는 전후 값은 별도 관측치입니다. 공개 자료는 퇴비화의 방법 참고이며 해당 시설의 단가, 감축률, 계측값은 입력으로 확인합니다.',
)


def shown(value):
    if value == 0:
        return '0'
    if abs(value) < 1e-7:
        return f'{value:.7g}'
    return f'{value:,.7f}'.rstrip('0').rstrip('.')


def make_proof(fields, work):
    mode = fields['mode']
    duct, cost, observed, per = (work[key] for key in ('duct','cost','evidence','per_dry_t'))
    proof = {}

    def add(key,label,value,unit,inputs,formula=None,basis='사용자 조건으로 산정'):
        if value is None:
            return
        output = f'{shown(value)} {unit}'
        proof[key] = dict(label=label,value=value,unit=unit,inputs=inputs,basis=basis,
                          expression=f'{formula} = {output}' if formula is not None else f'입력값 · {output}')

    def n(key):
        return shown(fields[key])

    if mode != 'evidence':
        if (dry:=work['dry_t']) is not None:
            wet = fields['basis']=='wet'
            formula = f'{n("mass")} × (1 − {n("moisture")}/100)' if wet else None
            source = f'완성 퇴비 {n("mass")}톤/월 · 수분율 {n("moisture")}%' if wet else '완성 퇴비에서 직접 입력한 건조량'
            add('dry','월 건조 퇴비 생산량',dry,'톤/월',source,formula)
        elif 'mass' in fields:
            name = NAMES['material'].get(fields.get('material'),'공정 경계 확인 필요')
            basis = NAMES['basis'].get(fields.get('basis'),'중량 기준 확인 필요')
            add('mass','월 퇴비량 입력',fields['mass'],'톤/월',name+' · '+basis,basis='사용자 입력')

        if 'capital' in cost:
            formula = None
            source = '이미 월 환산한 설치비'
            if 'crf' in cost:
                total,life,rate = (n(k) for k in ('capex','life','discount'))
                source = f'설치 {total}원 · 수명 {life}년 · 실질 할인 {rate}%'
                factor = f'1/{life}' if not fields['discount'] else f'({rate}/100) ÷ [1 − (1 + {rate}/100)^(-{life})]'
                formula = f'{total} × ({factor}) ÷ 12'
            add('capital','월 환산 설치비',cost['capital'],'원/월',source,formula)
        elif 'capex' in fields:
            add('capex','일회 설치비',fields['capex'],'원','수명·실질 할인율 입력 시 월 환산',basis='사용자 입력')
        for key,label in (('wastewater','기준 월 폐수 처리비'),('new_wastewater','변경 월 폐수 처리비')):
            if key in cost:
                item = cost[key]
                v,p = map(shown,(item['volume'],item['rate']))
                add(key,label,item['cost'],'원/월',f'폐수 {v}m³/월 · 처리 {p}원/m³',f'{v} × {p}')
        if 'wastewater_delta' in cost:
            a,b = (shown(cost[key]['cost']) for key in ('wastewater','new_wastewater'))
            add('wastewater_delta','폐수 처리비 증감',cost['wastewater_delta'],'원/월',
                '같은 월 기준 · 기준과 변경의 처리비 사용',f'{b} − {a}')
        for key,label,previous in (('operating','처리장 월 운영비','wastewater'),
                                   ('new_operating','변경 처리장 월 운영비','new_wastewater'),
                                   ('facility','처리장 월 총비용','operating'),
                                   ('new_facility','변경 처리장 월 총비용','new_operating')):
            if key in cost:
                op = key.endswith('operating')
                if op and 'operating_month' in fields:
                    expense = n('operating_month')
                    source = '폐수를 포함해 입력한 월 운영비'
                    formula = None
                    if key == 'new_operating':
                        a,b = (shown(cost[k]['cost']) for k in ('wastewater','new_wastewater'))
                        formula = f'{expense} − {a} + {b}'
                else:
                    a = n('other') if op else shown(cost['capital'])
                    b = shown(cost[previous]['cost'] if op else cost[previous])
                    source = '기타 운영비 + 폐수 처리비' if op else '월 환산 설치비 + 월 운영비'
                    formula = f'{a} + {b}'
                add(key,label,cost[key],'원/월',source,formula)
        if 'farm_avoided' in cost:
            formula = f'{n("farm_before")} − {n("farm_after")}' if 'farm_before' in fields else None
            source = '농가 기준·변경 월 처리비' if formula else '농가 관점 · 별도 입력'
            add('farm_avoided','농가 월 회피비용',cost['farm_avoided'],'원/월',source,formula,
                basis='사용자 조건으로 산정' if formula else '사용자 입력')
        if 'duct_kg' in duct:
            a,b = (shown(duct[key]) for key in ('in_g_h','out_g_h'))
            h = n('hours')
            add('duct_kg','세정탑 월 NH₃ 제거량',duct['duct_kg'],'kg/월',
                f'유입 {a}g/h · 유출 {b}g/h · 대표 {h}시간/월',f'({a} − {b}) × {h} ÷ 1,000')
        elif 'removed_g_h' in duct:
            a,b = (shown(duct[key]) for key in ('in_g_h','out_g_h'))
            add('removed_g_h','동시 측정 세정탑 시간당 제거량',duct['removed_g_h'],'g/시간',
                '세정탑 입구·출구의 같은 시각과 기체 기준',f'{a} − {b}')
        for side,tag in (('in','유입'),('out','유출')):
            if f'{side}_g_h' in duct:
                c,q = n(f'{side}_c'),n(f'{side}_q')
                add(f'{side}_g_h',f'세정탑 {tag} NH₃ 질량률',duct[f'{side}_g_h'],'g/시간',
                    f'{c}mg/m³ · {q}m³/시간',f'{c} × {q} ÷ 1,000',basis='입력 측정값의 질량 환산')
        if 'facility_kg' in duct:
            g,h,p = shown(duct['in_g_h']),n('hours'),n('capture')
            add('before_kg','기준 시설 전체 NH₃',duct['before_kg'],'kg/월',
                f'무처리 기준 · 포집률 {p}% · 대표 {h}시간/월',
                f'({g} × {h} ÷ 1,000) ÷ ({p}/100)')
            a,b = shown(duct['bypass_kg']),shown(duct['out_g_h'])
            add('after_kg','설치 후 시설 전체 NH₃',duct['after_kg'],'kg/월',
                '같은 발생부하의 미포집 배출 + 세정탑 배출',f'{a} + {b} × {h} ÷ 1,000')
            a,b = shown(duct['before_kg']),shown(duct['after_kg'])
            add('facility_kg','시설 전체 월 NH₃ 감축',duct['facility_kg'],'kg/월',
                '기준 무처리 · 포집 밖 배출 변화 없음',f'{a} − {b}')
        for key,title,unit in (
                ('duct_kg','건조톤당 세정탑 NH₃ 제거','kg/건조톤'),('facility_kg','건조톤당 시설 전체 NH₃ 감축','kg/건조톤'),
                ('capital','건조톤당 환산 설치비','원/건조톤'),('facility','건조톤당 처리장 총비용','원/건조톤'),
                ('new_facility','변경 건조톤당 처리장 총비용','원/건조톤'),
                ('wastewater_delta','건조톤당 폐수 비용 증감','원/건조톤')):
            if key in per:
                upstream = proof[key]
                add('per_'+key,title,per[key],unit,upstream['label']+' ÷ 월 건조 퇴비 생산량',
                    f'{shown(upstream["value"])} ÷ {shown(dry)}')
    else:
        if 'water_gap' in observed:
            a,b = n('a_w'),n('b_w')
            add('water_gap','퇴비 수분율 차이',observed['water_gap'],'%p',f'이전 {a}% · 이후 {b}%',f'{b} − {a}',
                basis='사용자 관측 대조')
        if 'matched_rate_gap' in observed:
            a,b = (shown(observed[key]) for key in ('a_g_h','b_g_h'))
            add('matched_rate_gap','비교 조건 확인 후 질량률 차이',observed['matched_rate_gap'],'g/시간',
                '같은 수분율 · 일치한 위치·방법과 부숙 단계',f'{b} − {a}',basis='조건을 맞춘 관측 차')
        for side, name in (('a','이전'),('b','이후')):
            if f'{side}_g_h' in observed:
                c,q = n(f'{side}_c'),n(f'{side}_q')
                add(f'{side}_g_h',name+' NH₃ 질량률',observed[f'{side}_g_h'],'g/시간',
                    f'{c}mg/m³ · {q}m³/시간',f'{c} × {q} ÷ 1,000',basis='입력 측정값의 질량 환산')
            elif f'{side}_c' in fields:
                add(f'{side}_c',name+' NH₃ 농도',fields[f'{side}_c'],'mg/m³','입력 시료 농도',basis='사용자 관측 입력')
    lead = {
        'performance':('dry','per_duct_kg','per_facility_kg','per_facility','duct_kg','facility_kg','facility','removed_g_h'),
        'wastewater':('capital','wastewater_delta','facility','new_facility','wastewater','new_wastewater','per_wastewater_delta'),
        'incidence':('operating','farm_avoided','capital','facility'),
        'evidence':('water_gap','matched_rate_gap','a_g_h','b_g_h','a_c','b_c'),
    }[mode]
    return [proof[key] for key in dict.fromkeys((*lead,*proof)) if key in proof]


def build(fields, question, pending=None):
    mode = fields['mode']
    work = assess(fields)
    proof = make_proof(fields,work)
    notes = []
    if mode == 'performance':
        if fields.get('material') == 'raw':
            notes.append('입력한 퇴비량은 원료 반입량입니다. 건조톤당 지표에는 완성 퇴비 생산량이 필요합니다.')
        if 'duct_kg' in work['duct'] and 'facility_kg' not in work['duct']:
            notes.append('계산 범위는 세정탑입니다. 시설 전체 시나리오에는 포집률과 기준·미포집 배출 조건이 필요합니다.')
    if mode == 'wastewater':
        notes.append('폐수 처리비는 월 운영비에 더해집니다. 월 환산 설치비는 같은 설비 조건에서 유지됩니다.')
    if mode == 'evidence':
        if work['evidence'].get('water_gap') not in (None,0):
            notes.append('수분율이 달라 두 시기의 질량률을 각각 표시합니다. 차이를 세정 설비의 효과로 해석하려면 운전·부숙 조건을 맞춰야 합니다.')
        else:
            notes.append('농도는 풍량과 함께 질량률로 환산합니다. 측정 위치·방법, 부숙 단계와 수분율을 맞춰 전후 기록을 비교할 수 있습니다.')
    if mode == 'incidence':
        notes.append('처리장이 지출하는 비용과 농가가 피한 비용을 각각 표시합니다. 두 주체의 장부를 비교할 때는 같은 관점과 비용 항목인지 확인합니다.')
    lines = '\n'.join(f'- {row["label"]} **{shown(row["value"])} {row["unit"]}**' for row in proof[:4])
    summary = '\n\n'.join(part for part in (*notes,lines) if part)
    inputs = [dict(label=label,value=fields[key],unit=unit,basis='사용자 입력',source='대화')
              for key,(label,unit) in INPUTS.items() if key in fields]
    inputs += [dict(label=label,value=NAMES.get(key,{}).get(fields[key],fields[key]),
                    unit='',basis='사용자 조건',source='대화')
               for key,label in LABELS.items() if key in fields and key!='mode']
    tables = {'계산·입력 기록':[dict(항목=row['label'],값=row['value'],단위=row['unit'],근거=row['basis']) for row in proof]}
    result = dict(kind=KIND,title=TITLES[mode],summary=summary,inputs=inputs,rows=[],tables=tables,
                  metrics=[{key:row[key] for key in ('label','value','unit','basis')} for row in proof],
                  limitations=list(LIMITS),
                  document=dict(mode=mode,version='compost-control-v1',proof=proof,trace=work,
                                source_snapshot=dict(sources=[dict(title=title,url=url) for title,url in SOURCES])),
                  adapter_request=dict(fields=fields,question=question,pending=pending))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if result != build(request['fields'],request['question'],request['pending']):
        raise ValueError('공동 퇴비장 결과가 기록된 조건과 일치하지 않습니다.')


def columns(result):
    proof = result['document']['proof']
    if not proof:
        request = result['adapter_request']
        region = request['fields'].get('region_name')
        pending = request['pending'] or '해당 월의 시설 측정값과 비용 범위를 확인해 주세요.'
        inputs = [EquationValue('검토 대상',result['title'])]
        if region:
            inputs.append(EquationValue('검토 지역',region))
        return (inputs,
                [EquationValue('수치 계산 보류','같은 월·시설 범위의 입력을 확인한 뒤 계산합니다.')],
                [EquationValue('추가 입력',pending)])
    values = [f'{shown(row["value"])} {row["unit"]}' for row in proof]
    trace = result['document']['trace']
    applied = _displayed_cost_inputs(result['adapter_request']['fields'],trace['cost'])
    observed = trace['evidence']
    if 'matched_rate_gap' in observed:
        a,b = (shown(observed[key]) for key in ('a_g_h','b_g_h'))
        applied['비교 조건 확인 후 질량률 차이'] = f'이전 {a} g/시간 · 이후 {b} g/시간 · 수분·측정·부숙 조건 일치'
    return ([EquationValue(row['label'],applied.get(row['label']) or _displayed_inputs(row)) for row in proof],
            [EquationValue(row['label'],row['expression'],value) for row,value in zip(proof,values,strict=True)],
            [EquationValue(row['label'],value) for row,value in zip(proof,values,strict=True)])


def _displayed_cost_inputs(fields, cost):
    """Present the numeric operands from the frozen calculation."""
    inputs = {}

    def monthly(value):
        return f'{shown(value)} 원/월'

    if 'capital_month' in fields:
        inputs['월 환산 설치비'] = f'사용자 입력 {monthly(fields["capital_month"])}'
    if 'wastewater_delta' in cost:
        base,new = cost['wastewater'],cost['new_wastewater']
        inputs['폐수 처리비 증감'] = (
            f'기준 {shown(base["volume"])} m³/월 × {shown(base["rate"])} 원/m³ · '
            f'변경 {shown(new["volume"])} m³/월 × {shown(new["rate"])} 원/m³')
    for prefix, heading in (('', ''), ('new_', '변경 ')):
        if prefix+'facility' in cost:
            inputs[heading+'처리장 월 총비용'] = (
                f'환산 설치비 {monthly(cost["capital"])} · 운영비 {monthly(cost[prefix+"operating"])}')
        if prefix+'operating' not in cost:
            continue
        if 'operating_month' in fields:
            parts = [f'기준 운영비 {monthly(fields["operating_month"])}']
            if prefix:
                parts.append(f'폐수비 변화 {monthly(cost["wastewater_delta"])}')
        else:
            parts = [f'기타 운영비 {monthly(fields["other"])}',
                     f'폐수비 {monthly(cost[prefix+"wastewater"]["cost"])}']
        inputs[heading+'처리장 월 운영비'] = ' · '.join(parts)
    if 'farm_before' in fields and 'farm_avoided' in cost:
        inputs['농가 월 회피비용'] = f'기준 {monthly(fields["farm_before"])} · 변경 {monthly(fields["farm_after"])}'
    elif 'avoided' in fields:
        inputs['농가 월 회피비용'] = f'사용자 입력 {monthly(fields["avoided"])}'
    return inputs


def _displayed_inputs(row):
    unit = row['unit']
    if not unit.endswith('/건조톤'):
        return row['inputs']
    # Ratios in the record contain the actual month denominator and numerator.
    numerator,dry = row['expression'].partition(' = ')[0].split(' ÷ ')
    return f'{numerator} {unit.split("/")[0]}/월 · 완성 퇴비 건조량 {dry} 톤/월'
