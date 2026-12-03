"""Keep applied inputs, numeric substitutions and reported excavator results aligned."""

from decimal import Decimal
from math import isclose

from clicomap.planning.excavator_upgrade import CAPSS, COUNCIL, GRANTS, GRANT_CHOICES, HVO_TRIAL, INSPECTION, PEMS, SPECS, assess

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'excavator_upgrade'
TITLE = '굴착기 엔진 교체·연료 변경 비교'
GUIDE = {
    'compare':'같은 굴착기와 연간 작업 범위에서 엔진 교체안과 연료 변경안의 직접 배기관 감축량을 각각 비교합니다.',
    'energy':'평균 축출력과 대당 가동시간·대수를 곱해 엔진 축일을 계산합니다. 여기에 같은 입경 또는 물질의 배출계수를 적용합니다.',
    'payback':'연간 작업일 수에 일당 연료비 절감을 곱하고 연간 추가 고정비를 빼서 순초기비의 단순 회수기간을 계산합니다.',
    'inspection':'정기검사로 장비 제원과 검사 이력을 확인합니다. 연간 현장 배기관 질량을 대조하려면 같은 장비·작업 범위의 전후 질량이 필요합니다.',
    'support':'경기도청 공개표의 5톤급 굴착기 지원 참고단가입니다. Tier-3 1,328만 2천 원, Tier-4 ED22 1,439만 7천 원, Tier-4 D24NAP 1,783만 9천 원입니다. 실제 지급 조건은 관할 공고로 확인합니다.',
}


def _operand(value):
    return format(Decimal(str(value)).normalize(),',f')


def _proof(fields,work):
    view = fields['view']
    rows = {}

    def add(key,label,value,unit,expression,basis):
        if value is None:
            return
        before_unit = n(value)
        sign = '=' if float(before_unit.replace(',',''))==value else '≈'
        rows[key] = dict(label=label,value=value,unit=unit,expression=f'{expression} {sign} {before_unit} {unit}',basis=basis)

    def f(key):
        return _operand(fields[key]) if key in fields else '확인 필요'

    if view=='payback':
        payback = work['payback']
        for side,label in (('before','기존 일정'),('after','변경 일정')):
            row = payback[side]
            add(side+'_days',label+' 연간 작업일',row['days'],'일/년',f"{f('days_'+side)} × {f('weeks')}",'주당 작업일 × 공통 연간 작업 주수')
            if row['net'] is not None:
                add(side+'_net',label+' 대당 연간 순절감',row['net'],'원/년',f"{n(row['days'])} × {f('saving')} − {f('fixed')}",'작업일당 연료비 절감에서 추가 연간 고정비 차감')
            if row['period'] is not None:
                formula = '0' if fields['investment']==0 else f"{f('investment')} ÷ {n(row['net'])}"
                basis = '순초기비가 0원 · 연간 순절감은 별도' if fields['investment']==0 else '대당 순초기비 ÷ 연간 순절감 · 시간가치 제외'
                add(side,label+' 회수기간',row['period'],'년',formula,basis)
        before,after = (payback[side]['period'] for side in ('before','after'))
        if None not in (before,after):
            add('delta','회수기간 변화',after-before,'년',f'{n(after)} − {n(before)}','변경 일정에서 기존 일정 차감')
        order = ('before','after','delta','after_net','before_net','after_days','before_days')
        return rows,[rows[k] for k in order if k in rows][:4]

    species = fields.get('species','배출물질')
    if view in ('compare','support') and work['grant'] is not None:
        add('grant','공표 엔진 지원액 환산',work['grant'],'원',f"{f('fleet')} × {n(work['grant_rate'])}",'전 대수 규격·자격 충족 시 참고 · 실제 승인액 별도')
    if view=='support':
        return rows,list(rows.values())
    if view=='inspection':
        if work['observed'] is not None:
            add('observed',f'현장 연간 {species} 감축',work['observed'],'kg/년',f"{f('measured_old')} − {f('measured_new')}",'사용자가 확인한 동일 장비·연간 범위의 실측 질량 차이')
            if work['engine_saved'] is not None:
                add('error','모형과 현장 감축 차이',work['engine_saved']-work['observed'],'kg/년',f"{n(work['engine_saved'])} − {n(work['observed'])}",'엔진안 추정 감축량에서 같은 범위의 현장 감축을 차감')
        return rows,list(rows.values())

    for arm,label in (('old','기존 엔진'),('new','교체 엔진')):
        part = work[arm]
        if part['energy'] is not None:
            power = f(arm+'_average') if arm+'_average' in fields else f"({f(arm+'_rated')} × {_operand(part['load'])}%)"
            span = f"({f('spring_hours')} + {f('other_hours')})" if {'spring_hours','other_hours'}<=fields.keys() else _operand(work['hours'])
            add(arm+'_energy',label+' 연간 축일',part['energy'],'kWh/년',f"{power} × {span} × {f('fleet')}",'평균 축출력 × 연간 대당 가동시간 × 대수')
        applied = part['coefficient']
        if (ref:=part['reference']) is not None and applied is not None:
            product = f"{_operand(ref['base'])} × {_operand(ref['multiplier'])}"
            if ref['annual']:
                product = f"{_operand(ref['base'])} × (1 + {_operand(ref['annual'])} × min({f(arm+'_warranty')}, 20))"
            add(arm+'_factor',label+f' 적용 {species} 계수',applied,'g/kWh',product,'CAPSS 기본계수 × 해당 물질 보정')
        if part['mass'] is not None:
            add(arm,label+f' 연간 직접 {species}',part['mass'],'kg/년',f"{_operand(part['energy'])} × {_operand(applied)} ÷ 1,000",'연간 축일 × 축일당 배출계수')
    if work['engine_saved'] is not None:
        add('engine',f'엔진 교체안 연간 직접 {species} 감축',work['engine_saved'],'kg/년',f"{n(work['old']['mass'])} − {n(work['new']['mass'])}",'기존과 교체 엔진의 같은 연간 작업 범위')
    if view=='compare' and work['fuel_saved'] is not None:
        if fields.get('price_only') and fields.get('species'):
            add('fuel',f'유류비 보조안 연간 직접 {species} 감축',0,'kg/년','0','같은 연료·작업량을 고정한 사용자 시나리오')
        elif not fields.get('price_only'):
            add('fuel',f'연료 변경안 연간 직접 {species} 감축',work['fuel_saved'],'kg/년',
                f"({f('fuel_before')} × {f('fuel_old_factor')} − {f('fuel_after')} × {f('fuel_new_factor')}) ÷ 1,000",'기존·대체 연료의 사용량과 같은 물질의 연료당 배출계수')
        if None not in (work['old']['mass'],work['fuel']['old']):
            old_engine,old_fuel = work['old']['mass'],work['fuel']['old']
            add('baseline',f'계산 방법별 기존 {species} 배출 차이',old_engine-old_fuel,'kg/년',
                f'{n(old_engine)} − {n(old_fuel)}','축일로 계산한 기존 배출에서 연료 사용량 기준 기존 배출을 차감')
    order = ('engine','fuel','grant','old','new','old_energy','new_energy') if view=='compare' else ('old_energy','new_energy','old','new')
    return rows,[rows[k] for k in order if k in rows][:4]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    view = fields['view']
    rows,shown = _proof(fields,work)
    sources = [CAPSS,GRANTS,INSPECTION]
    if '화성' in fields.get('place',''):
        sources.append(COUNCIL)
    if view=='inspection':
        sources.append(PEMS)
    if view=='compare' and fields.get('fuel_name','').casefold()=='hvo':
        sources.append(HVO_TRIAL)
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    for key,label in (('species','대상 물질'),('fuel_name','대체 연료 규격'),('old_tier','기존 엔진 규제 단계'),('new_tier','교체 엔진 규제 단계')):
        if key in fields:
            inputs.append(_input(label,fields[key]))
    inputs.extend(_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields)
    if fields.get('spring_record'):
        inputs.append(_input('업체 가동 원장','봄철 별도 기록',basis='사용자 확인'))
    if fields.get('matched'):
        inputs.append(_input('실측 대조 범위','같은 장비·연간 작업·배기관 경계',basis='사용자 확인'))
    if fields.get('price_only'):
        inputs.append(_input('연료안 범위','같은 경유·작업량, 유류비만 보조',basis='사용자 확인'))
    if view in ('compare','energy','inspection'):
        for arm,label in (('old','기존 엔진'),('new','교체 엔진')):
            part = work[arm]
            if part['load_reference']:
                inputs.append(_input(label+' 평균 부하율',part['load'],'%',basis='CAPSS 건설장비 대표 부하율 대용값',source=CAPSS['url']))
            if (ref:=part['reference']) is not None:
                page = '표 8-39' if ref['tier']=='Tier-4' else '표 8-38'
                unit = 'g/kWh / 황함량 %' if fields['species']=='SOx' else 'g/kWh'
                inputs.append(_input(label+' CAPSS 기본계수',ref['base'],unit,
                                     basis=f"{page} {ref['tier']} · 정격 {ref['low']} 이상 {ref['high']} 미만 kW",source=CAPSS['url']))
                if part['coefficient'] is not None and ref['multiplier']!=1:
                    inputs.append(_input(label+' 적용 배출계수',part['coefficient'],'g/kWh',basis='CAPSS 기본계수에 황함량 또는 열화 보정',source=CAPSS['url']))
    if work['grant_rate'] is not None:
        inputs.append(_input('공표 대당 엔진 지원단가',work['grant_rate'],'원',basis=GRANT_CHOICES[fields['grant']][0],source=GRANTS['url']))

    summary = ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown)+'.' if shown else GUIDE[view]
    if fields.get('spring_record') and work['hours'] is None and view in ('compare','energy'):
        summary += ' 봄철 별도 기록을 유지합니다. 봄철 가동시간만으로 연간 값을 추정하지 않습니다.'
    if view=='payback':
        for key,label in (('before','기존 일정'),('after','변경 일정')):
            net = work['payback'][key]['net']
            if net is not None and net<=0:
                summary += (f' {label}에서는 순초기비가 0원이며 연간 순절감은 0원 이하입니다.' if fields.get('investment')==0 else
                            f' {label}에서는 연간 순절감이 0원 이하라 초기비를 회수할 수 없습니다.')
    if view=='inspection' and shown:
        summary += ' '+GUIDE[view]
    if view=='compare' and work['fuel_saved'] is not None and work['engine_saved'] is not None:
        difference = work['engine_saved']-work['fuel_saved']
        if work['fuel']['old'] is not None and not isclose(work['old']['mass'],work['fuel']['old'],rel_tol=1e-9,abs_tol=1e-9):
            summary += f" 기존 배출 추정이 방법에 따라 다릅니다(축일 {n(work['old']['mass'])}, 연료 {n(work['fuel']['old'])} kg/년). 두 추정의 장비·작업 범위를 대조한 뒤 우선순위를 판단하세요."
        else:
            summary += (' 입력 조건에서 두 안의 감축량이 같습니다.' if abs(difference)<1e-9 else
                        ' 입력 조건에서 '+('엔진 교체안' if difference>0 else '유류비 보조안' if fields.get('price_only') else '연료 변경안')+'의 직접 감축량이 더 큽니다.')

    limits = [
        '가동시간과 계수는 같은 장비군·작업·연간 범위의 배기관에 맞춥니다. 재비산먼지, 도시 농도와 건강편익은 별도 범위입니다.',
        '정격과 CAPSS 대표 부하는 대용값입니다. 같은 엔진의 실측 평균 축출력을 우선합니다. PM·VOC·CO는 보증기간 초과 연수, SOx는 연료 황함량을 확인합니다.',
        '저공해 연료는 종류·혼합률과 엔진·작업 조건이 맞는 시험 계수를 사용합니다. 유류 보조금은 비용 조건이고 그 자체로 감축률을 정하지 않습니다.',
        '5톤급 단가는 경기도청 공개표의 참고값이며 기관별 안내 금액에는 차이가 있습니다. 개별 적용은 해당 연도·관할 공고와 승인 서류를 확인합니다.',
        '회수기간은 민간 대당 순초기비, 연료비 차이 및 추가 고정비 기준입니다. 공표 지원액을 순초기비에서 자동 차감하지 않습니다.',
    ]
    if HVO_TRIAL in sources:
        limits.append('영국 HS2 시험에서는 두 20톤급 굴착기의 HVO 전환 효과가 기종·작업에 따라 달랐습니다. 시험의 비교 결과를 화성 장비의 연간 계수로 사용하지 않습니다.')
    tables = {}
    if rows:
        tables['수치 대입'] = [{'지표':r['label'],'대입식':r['expression'],'적용 근거':r['basis']} for r in rows.values()]
    if view=='inspection':
        tables['자료별 확인 범위'] = [
            {'자료':'등록·정기검사 및 교체 서류','확인할 값':'장비 식별, 엔진 정격·규제 단계, 교체일과 검사 시점'},
            {'자료':'배출 실측·작업 원장','확인할 값':'같은 입경, 대표 작업의 배출질량률과 시각별 가동시간 또는 동일 기간 적산 질량'},
            {'자료':'부지 비산 및 배경 농도','확인할 값':'공정·날씨·배경 관측 · 배기관 질량과 별도'},
        ]
    if view=='support':
        tables['5톤급 공표 단가'] = [{'규격':phrase.removesuffix(' 장치 지원 참고값 적용'),'장치 가격 및 지원 참고(원/대)':cost}
                                for phrase,cost in GRANT_CHOICES.values()]
    if COUNCIL in sources and view=='compare':
        tables['화성 공개계획'] = [{'자료':'2025 행정사무감사','시 전체 엔진 교체 목표(대)':60,'범위':'건설기계 전체 · 굴착기별 실적이나 사업 승인 대수는 별도'}]
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=GUIDE[view],scope_pending=not shown,source_snapshot={'sources':sources}),limits,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('굴착기 계산 기록과 적용값이 일치하지 않습니다.')
    return result


def columns(result):
    view = result['adapter_request']['fields']['view']
    groups = {
        'compare':(('장비와 활동',('대상','비교','공통','봄철','업체')),('엔진·계수',('기존 엔진','교체 엔진','기존 연료 황','공표')),('연료안',('대체 연료','연료안','기존 연료 배출'))),
        'energy':(('장비와 활동',('대상','비교','공통','봄철','업체')),('기존 엔진',('기존 엔진','기존 연료 황')),('교체 엔진',('교체 엔진',))),
        'payback':(('일정',('대상 지역','기존 주당','변경 후 주당','연간 작업')),('대당 비용',('대당',))),
        'inspection':(('현장 대조',('대상','비교','공통','실측 대조','기존 연간','교체 후 연간')),),
        'support':(('적용할 장비',('대상 지역','비교 대상','공표','교체 엔진 규제')),),
    }[view]
    applied = []
    for label,names in groups:
        cells = []
        for r in result['inputs']:
            if not r['label'].startswith(names):
                continue
            value = _operand(r['value']) if type(r['value']) in (int,float) else r['value']
            source = ' · CAPSS 참고' if r['source']==CAPSS['url'] else ''
            cells.append(f"{r['label']} {value} {r['unit']}".strip()+source)
        if cells:
            applied.append(EquationValue(label,' · '.join(cells)))
    shown = result['document']['proof']
    return (applied or [EquationValue('평가 대상',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in shown] or [EquationValue('계산 규칙',GUIDE[view])],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in shown] or [EquationValue('검토 상태','계산 조건 확인 중')])
