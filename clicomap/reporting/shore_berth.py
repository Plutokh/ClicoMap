"""Calculate berth-level connection windows, emission changes and comparable cash costs."""

from decimal import Decimal
from math import isfinite

from clicomap.data_access import ulsan_shore_use as shore_use

from . import shore_seasonal
from .shore_cost_boundary import GWANGYANG_TENDERS, format_value
from .worked_model import EquationValue


KIND = 'shore_berth'
TITLES = {'delay':'육상전력 접속 준비 단축', 'cost':'예인선 전동화와 육상전력 비용',
          'reference':'접안 선박의 배출 대용값', 'capacity':'예산 안에서 유지할 선석',
          'usage':'울산항 육상전력 공개 사용실적'}
PERSPECTIVES = {'operator':'항만 운영자 부담', 'public':'공공 지출', 'resource':'전체 자원비용'}
LABELS = {
    'stay': ('회당 평균 접안시간','시간/회'), 'setup': ('기준 접속 준비시간','시간/회'),
    'alternative': ('개선 후 접속 준비시간','시간/회'), 'release': ('두 경우 공통 해제시간','시간/회'),
    'before_connected': ('기준 회당 실제 연결시간','시간/회'),
    'after_connected': ('개선 후 회당 실제 연결시간','시간/회'),
    'berth_calls': ('한 선석의 연간 전체 접안','회/년'), 'amp_calls': ('연간 육상전력 이용 접안','회/년'),
    'displaced_kw': ('육상전력이 대체하는 선내 전기부하','kW'),
    'ship_factor': ('선내 전기 생산 NOx 계수','g/kWh'), 'grid_factor': ('소비단 전력 NOx 계수','g/kWh'),
    'years': ('평가기간','년'), 'price_year': ('공통 가격 기준연도','년'),
    'shore_initial': ('육상전력 초기비','원'), 'shore_annual': ('육상전력 연간 순운영비','원/년'),
    'tug_initial': ('예인선 전동화 초기비','원'), 'tug_annual': ('예인선 전동화 연간 순운영비','원/년'),
    'budget': ('평가기간 총예산','원'), 'shared': ('평가기간 공통비 합계','원'),
    'berth_initial': ('선석당 설치비','원/선석'), 'berth_annual': ('선석당 연간 유지비','원/선석·년'),
    'eligible': ('추가 가능한 적격 선석','곳'),
}
TIMES = ('stay','setup','alternative','release')
MEASURED_TIMES = ('before_connected','after_connected')
OPERATING = ('berth_calls','amp_calls','displaced_kw','ship_factor','grid_factor')
COSTS = ('shore_initial','shore_annual','tug_initial','tug_annual')
CAPACITY = ('budget','shared','berth_initial','berth_annual','eligible')
INTEGERS = frozenset(('berth_calls','amp_calls','years','price_year','eligible'))
MONEY = frozenset((*COSTS,*CAPACITY[:-1]))
ACTIVITY_SOURCE = {'title':'미국 EPA 항만 활동자료 지침 · 육상전력 공급시간과 이용 접안 횟수',
                   'url':'https://www.epa.gov/system/files/documents/2026-06/ports-program-guide-activity-data-collection-2026-06.pdf'}
VESSEL_SOURCE = {'title':'미국 EPA 육상전력 기술평가 · 부록 A와 5장 선박·계통 배출',
                 'url':'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1016C86.TXT'}
REFERENCE = ('선박 종류·규모와 동일한 운전모드의 보조엔진 평균 전기부하를 고르세요. 연료 사용량을 추정할 때는 같은 '
             '연료·엔진 형식·부하 구간의 연료소비율을 사용합니다. 하역 펌프가 증기구동식인 유조선은 보조보일러 연료를 따로 '
             '확인합니다. 적용한 선박군과 계수 출처를 남기고, 실제 사용량이 확보되면 해당 값으로 갱신할 수 있습니다.')


def missing(fields):
    intent = fields['intent']
    if intent=='usage':
        if 'use_site' not in fields:
            return ('use_site',),'어느 부두의 공개 실적을 볼까요? 매암부두, 일반부두 등 부두명이나 울산항 전체를 알려주세요.'
        if 'use_year' not in fields:
            return ('use_year',),'어느 연도의 연간 사용량을 볼까요? 공표표의 범위는 2018~2023년입니다.'
        return (), ''
    if intent=='reference':
        return (), ''
    if intent=='delay':
        if any(key in fields for key in MEASURED_TIMES):
            for key in MEASURED_TIMES:
                if key not in fields:
                    return (key,), '같은 선석·선박 조건의 '+LABELS[key][0]+'을 알려주세요.'
        else:
            for key, prompt in (
                ('stay','같은 선석의 회당 평균 접안시간을 알려주세요.'),
                ('setup','기준 접속 준비시간을 회당 몇 시간으로 볼까요?'),
                ('alternative','개선 후 접속 준비시간을 회당 몇 시간으로 볼까요?'),
                ('release','두 경우에 공통으로 전력 공급을 끊고 연결을 해제하는 시간은 회당 몇 시간인가요?'),
            ):
                if key not in fields:
                    return (key,), prompt
        if 'displaced_kw' not in fields:
            return ('displaced_kw',), '육상전력으로 실제 대체할 선내 전기부하는 몇 kW인가요?'
        if not {'ship_factor','grid_factor'}<=fields.keys():
            keys = tuple(key for key in ('ship_factor','grid_factor') if key not in fields)
            return keys, ' · '.join(LABELS[key][0] for key in keys)+'를 g/kWh로 알려주세요.'
        if 'amp_calls' not in fields:
            return ('amp_calls',), '연간으로 환산하려면 같은 선석에서 두 경우에 공통으로 육상전력을 이용할 접안 횟수를 알려주세요.'
        return (), ''
    if 'perspective' not in fields:
        return ('perspective',),'어느 장부의 비용을 볼까요? 항만 운영자 부담, 공공 지출, 전체 자원비용 중 하나를 골라주세요.'
    if not {'years','price_year'}<=fields.keys():
        keys = tuple(key for key in ('years','price_year') if key not in fields)
        return keys, ' · '.join(LABELS[key][0] for key in keys)+'를 알려주세요.'
    required = COSTS if intent=='cost' else CAPACITY[:-1]
    keys = tuple(key for key in required if key not in fields)
    if keys:
        return keys, (' · '.join(LABELS[key][0] for key in keys)+'를 알려주세요. '
                      '해당 비용이 없으면 0원으로 알려주세요.'+
                      (' 연간 순운영비에는 연료·전력 비용 증감을 반영할 수 있습니다.' if intent=='cost' else ''))
    if (intent=='capacity' and not fields['berth_initial'] and not fields['berth_annual']
            and fields['shared']<=fields['budget'] and 'eligible' not in fields):
        return ('eligible',),'선석당 비용이 0원입니다. 설치 가능한 적격 선석 수를 알려주세요.'
    return (), ''


def assess(fields):
    """Use the stated comparable cost boundary and a representative call of mean duration."""
    intent = fields['intent']
    if intent not in TITLES or fields.get('perspective') not in (None,*PERSPECTIVES):
        raise ValueError('비교 항목과 비용을 부담하는 주체를 확인해 주세요.')
    for key,(label,_) in LABELS.items():
        if key not in fields:
            continue
        value = fields[key]
        lo = -1e15 if key in ('shore_annual','tug_annual') else {'years':1,'price_year':1900}.get(key,0)
        hi = (1e15 if key in MONEY else 8760 if key in (*TIMES,*MEASURED_TIMES) else
              {'years':50,'price_year':2199,'berth_calls':1e6,'amp_calls':1e6,'eligible':1e5}.get(key,1e6))
        if (type(value) not in (float,int) or not isfinite(value) or not lo<=value<=hi
                or key in INTEGERS and type(value) is not int):
            raise ValueError(label+'의 값과 단위를 확인해 주세요.')
    if {'berth_calls','amp_calls'}<=fields.keys() and fields['amp_calls']>fields['berth_calls']:
        raise ValueError('같은 선석의 연간 이용 접안은 전체 접안 횟수 이하여야 합니다.')
    results = {}
    if intent=='delay' and fields.keys() & set(MEASURED_TIMES):
        measured = {side:fields[key] for side,key in zip(('before','after'),MEASURED_TIMES) if key in fields}
        if 'stay' in fields and any(hours>fields['stay'] for hours in measured.values()):
            raise ValueError('회당 실제 연결시간은 같은 선석의 회당 평균 접안시간 이하여야 합니다. 서로 다른 집계라면 같은 범위의 시간을 알려주세요.')
        results['timing'] = dict(mode='measured', **measured)
        if len(measured)==2:
            results['timing']['difference'] = measured['after']-measured['before']
    elif {'stay','setup'}<=fields.keys():
        stay = fields['stay']
        # A missing disconnect duration allows a bound, rather than an assumed duration.
        release = fields.get('release')
        mode = 'scenario' if release is not None else 'upper_bound'
        results['timing'] = timing = dict(mode=mode, before=max(0,stay-fields['setup']-(release or 0)))
        if 'alternative' in fields:
            timing['after'] = max(0,stay-fields['alternative']-(release or 0))
            timing['difference'] = timing['after']-timing['before']
    timing = results.get('timing',{})
    if (intent=='delay' and 'difference' in timing and timing['mode'] in ('scenario','measured')
            and 'displaced_kw' in fields):
        energy = timing['difference']*fields['displaced_kw']
        results['effect'] = effect = dict(energy=energy)
        for field,key in (('ship_factor','onsite'),('grid_factor','grid')):
            if field in fields:
                effect[key] = energy*fields[field]/1000
        if {'onsite','grid'}<=effect.keys():
            effect['net'] = effect['onsite']-effect['grid']
        if 'amp_calls' in fields:
            results['annual'] = {key: amount*fields['amp_calls'] for key,amount in effect.items()}
    common = {'perspective','years','price_year'}
    if intent=='cost' and common.union(COSTS)<=fields.keys():
        years = fields['years']
        shore = Decimal(str(fields['shore_initial']))+years*Decimal(str(fields['shore_annual']))
        tug = Decimal(str(fields['tug_initial']))+years*Decimal(str(fields['tug_annual']))
        results['cost'] = dict(shore=float(shore),tug=float(tug),difference=float(shore-tug))
    if intent=='capacity' and common.union(CAPACITY[:-1])<=fields.keys():
        shared = Decimal(str(fields['shared']))
        budget = Decimal(str(fields['budget']))
        per_berth = Decimal(str(fields['berth_initial']))+fields['years']*Decimal(str(fields['berth_annual']))
        if not per_berth and shared<=budget and 'eligible' not in fields:
            results['capacity'] = dict(per_berth=0, count=None, spent=None)
        else:
            affordable = 0 if shared>budget else int((budget-shared)//per_berth) if per_berth else fields['eligible']
            count = min(affordable,fields.get('eligible',affordable))
            # Avoid reporting unavoidable, unapproved expenditure when the plan is infeasible.
            spent = shared+count*per_berth if shared<=budget else None
            results['capacity'] = dict(per_berth=float(per_berth),count=count,spent=float(spent) if spent is not None else None)
    return results


def _proof(fields, results):
    """Keep every displayed substitution and its output together."""
    def number(key):
        return format_value(fields[key])

    rows = []
    def add(label, expression, value, unit, basis='입력 조건의 모델 계산'):
        rows.append((label, expression, value, unit, basis))

    def timing_rows(timing):
        if timing['mode']=='measured':
            for side,title in (('before','기준'),('after','개선 후')):
                if side in timing:
                    add(title+' 실제 연결시간',format_value(timing[side]),timing[side],'시간/회','사용자가 제공한 회당 실제 연결시간')
            if 'difference' in timing:
                before,after = (format_value(timing[key]) for key in ('before','after'))
                add('회당 연결시간 차이',f'{after} − {before}',timing['difference'],'시간/회','전후 사용자 제공 시간 차이')
            return
        stay, base = number('stay'), number('setup')
        verified_release = timing['mode']=='scenario'
        release = ' − '+number('release') if verified_release else ''
        label = '공급 가능시간' if verified_release else '해제 차감 전 시간 상한'
        basis = '대표 접안과 공통 해제시간으로 계산' if verified_release else '공통 해제시간을 알기 전의 이론 상한'
        add('기준 '+label, f'max(0, {stay} − {base}{release})',timing['before'],'시간/회',basis)
        if 'after' not in timing:
            return
        add('개선 후 '+label, f"max(0, {stay} − {number('alternative')}{release})",timing['after'],'시간/회',basis)
        before,after = (format_value(timing[key]) for key in ('before','after'))
        if verified_release or timing['difference']==0:
            add('회당 시간 차이',f'{after} − {before}',timing['difference'],'시간/회',basis)
        else:
            sign = '감소' if timing['difference']<0 else '증가'
            add(f'회당 시간 {sign} 상한',f'|{after} − {before}|',abs(timing['difference']),'시간/회',
                '같은 해제시간을 가정. 실제 차이는 0부터 이 값까지')

    timing = results.get('timing')
    if timing and fields['intent']=='delay':
        timing_rows(timing)
    if effect := results.get('effect'):
        time = format_value(timing['difference'])
        energy = format_value(effect['energy'])
        add('회당 육상전력 증감',f"{time} × {number('displaced_kw')}",effect['energy'],'kWh/회')
        for key,factor,label in (('onsite','ship_factor','선내 NOx 대체'),('grid','grid_factor','전력 공급 NOx')):
            if key in effect:
                add(f'회당 {label} 증감',f'{energy} × {number(factor)} ÷ 1,000',effect[key],'kg/회')
        if 'net' in effect:
            add('회당 NOx 순감축 증감',
                f"{format_value(effect['onsite'])} − {format_value(effect['grid'])}",effect['net'],'kg/회')
    if annual := results.get('annual'):
        for key,label,unit in (('energy','연간 육상전력 증감','kWh/년'),('net','연간 NOx 순감축 증감','kg/년')):
            if key in annual:
                add(label,f"{format_value(effect[key])} × {number('amp_calls')}",annual[key],unit)
    if cost := results.get('cost'):
        for side,name in (('shore','육상전력'),('tug','예인선 전동화')):
            add(f'{name} 비용 합계',f"{number(side+'_initial')} + {number('years')} × {number(side+'_annual')}",
                cost[side],'원','공통 가격 기준의 할인 전 합계')
        add('비용 차이 · 육상전력−예인선',f"{format_value(cost['shore'])} − {format_value(cost['tug'])}",
            cost['difference'],'원','지출 비교 · 대안의 서비스와 감축량은 별도')
    if capacity := results.get('capacity'):
        add('선석당 기간비용',f"{number('berth_initial')} + {number('years')} × {number('berth_annual')}",
            capacity['per_berth'],'원/선석')
        if capacity['count'] is not None:
            per = format_value(capacity['per_berth'])
            if capacity['spent'] is None:
                expression = f"0 (공통비 {number('shared')}원 > 예산 {number('budget')}원)"
            elif capacity['per_berth']==0:
                expression = f"선석당 0원 · 적격 상한 {number('eligible')}"
            else:
                expression = f"⌊({number('budget')} − {number('shared')}) ÷ {per}⌋"
                if 'eligible' in fields:
                    expression = f"min({expression}, {number('eligible')})"
            add('유지할 수 있는 선석 상한',expression,capacity['count'],'곳','비용과 입력한 적격 상한을 함께 적용')
            if capacity['spent'] is not None:
                add('기간 지출 추정',f"{number('shared')} + {capacity['count']:,} × {per}",capacity['spent'],'원')
    if timing and fields['intent']!='delay' and ('cost' not in results and 'capacity' not in results):
        timing_rows(timing)
    return rows


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if fields['intent'] in shore_seasonal.MODES:
        return shore_seasonal.build(fields,question)
    if fields['intent']=='usage':
        return _build_usage(fields,question,_envelope,_input,_metric)
    results = assess(fields)
    intent = fields['intent']
    proof = _proof(fields,results)
    inputs = []
    if 'region' in fields:
        inputs.append(_input('대상 지역',fields['region']))
    if 'perspective' in fields:
        inputs.append(_input('비용 주체',PERSPECTIVES[fields['perspective']]))
    inputs.extend(_input(label,fields[key],unit,'사용자가 제공한 실제 연결시간') if key in MEASURED_TIMES
                  else _input(label,fields[key],unit) for key,(label,unit) in LABELS.items() if key in fields)
    show = proof[-3:] if results.keys() & {'effect','cost','capacity'} else proof
    metrics = [_metric(label,value,unit,basis) for label,_,value,unit,basis in show]
    summary = ' · '.join(f'{label} {format_value(value)} {unit}' for label,_,value,unit,_ in show)
    sources = [ACTIVITY_SOURCE,VESSEL_SOURCE]
    details = []
    if intent=='reference':
        details.append(REFERENCE)
    if 'berth_calls' in fields and 'amp_calls' not in fields:
        details.append(f"연 {fields['berth_calls']:,}회는 한 선석의 전체 접안입니다. 육상전력 이용 횟수는 따로 확인합니다.")
    if results.get('timing',{}).get('mode')=='upper_bound':
        details.append('연결 해제와 운영 제한 시간을 확인하면 실제 적용할 평가시간을 계산할 수 있습니다.')
    elif results.get('timing',{}).get('mode')=='measured':
        details.append('사용자가 제공한 실제 연결시간을 사용했습니다. 전후 시간에 준비·해제시간을 다시 차감하지 않습니다. 배출 변화는 입력한 전기부하와 계수로 추정합니다.')
    if intent=='cost':
        details.append('예인선은 항만 운항 서비스, 유조선 육상전력은 접안 중 전기 공급을 평가합니다. 비용과 감축 효율의 비교 범위가 다릅니다.')
    if intent in ('cost','capacity'):
        tender = GWANGYANG_TENDERS[2026]
        sources.append({key:tender[key] for key in ('title','url')})
    if 'capacity' in results and results['capacity']['count'] is not None and results['capacity']['spent'] is None:
        details.append('공통비만으로 총예산을 넘습니다.')
    limits = [
        '입력한 평균 접안시간을 대표 1회에 적용합니다. 개별 접안이 짧거나 하역 중 전력 공급이 제한되면 접안별 기록이 필요합니다.',
        '보조보일러·하역 펌프·추진기관과 주변 농도는 별도 계산 대상입니다. 전후 전기부하와 공급 계수는 같다고 둡니다.',
        '비용은 같은 가격 기준으로 초기비에 일정한 연간 순비용을 더한 할인 전 합계입니다. 보조금과 이전지출은 선택한 장부 경계에 맞춰 입력합니다.',
    ]
    if intent in ('cost','capacity'):
        limits.append('광양항 2026년 운영·관리 공고의 1억 758만원은 별도 용역 설계금액입니다. '
                      '대상 사업의 계약금액과 선석별 유지비는 해당 범위의 자료를 사용합니다.')
    method = '회당 가능시간에서 접속 준비와 해제를 차감합니다. 같은 접안의 전기부하로 전력·NOx 증감을 계산하고, 비용은 같은 기간의 지출을 맞춰 비교합니다.'
    tables = {'대입과 검산':[{'항목':label,'대입식':expression,'계산값':value,'단위':unit,'범위':basis}
                             for label,expression,value,unit,basis in proof]} if proof else {}
    return _envelope(KIND,TITLES[intent],'. '.join(filter(None,(summary,' '.join(details)))) or method,
                     metrics,[],inputs,dict(method=method,results=results,source_snapshot={'sources':sources}),
                     limits,adapter_request={'fields':fields,'question':question},tables=tables)


def _build_usage(fields, question, envelope, input_row, metric):
    site, year = (fields.get(key) for key in ('use_site','use_year'))
    doc = dict(method='공표된 연간 천kWh를 같은 부두·연도의 kWh로 환산합니다.',
               source_snapshot={'sources':[shore_use.SOURCE]},results={})
    inputs = [input_row(label,value,unit) for label,value,unit in (('공표 집계 범위',site,''),('기준연도',year,'년'))
              if value is not None]
    metrics, rows = [], []
    current = shore_use.usage(site,year) if site and year else None
    summary = '울산항만공사의 부두별 연간 육상전력 사용실적을 조회합니다.'
    limits = ['공표 자료의 집계 단위는 부두·연도입니다. 개별 선박 접속시간·전기부하·감축량에는 별도 자료가 필요합니다.']
    if current:
        value = current['kwh']
        value_label = '공표 사용량 · 합계 대조 필요' if current['affected'] else '공표된 연간 육상전력 사용량'
        metrics.append(metric(value_label,value,'kWh','울산항만공사 공표값의 단위 환산'))
        inputs.append(input_row('공표 사용실적',current['published_thousand_kwh'],'천kWh',
                                '공개 공표값 · 같은 부두와 연도',shore_use.SOURCE['url']))
        rows.append({'항목':value_label,'대입식':f"{current['published_thousand_kwh']:,} × 1,000",
                     '계산값':value,'단위':'kWh','범위':'천kWh → kWh'})
        summary = f'{year}년 {site}의 공표 사용량은 {value:,}kWh입니다.'
        if current['affected']:
            summary += (f" 같은 해 5개 부두의 공표 행 합계 {current['row_sum_kwh']:,}kWh와 "
                        f"공표 총계 {current['published_total_kwh']:,}kWh가 다릅니다. 원표에 적힌 숫자를 표시합니다.")
            difference = current['row_sum_kwh']-current['published_total_kwh']
            rows.append({'항목':'공표 총계와의 차이',
                         '대입식':f"{current['row_sum_kwh']:,} − {current['published_total_kwh']:,}",
                         '계산값':difference,'단위':'kWh','범위':'부두별 행 합계 − 공표 총계'})
            limits.append('공표 총계와 합계가 다른 2023년 행은 정책 감축에 자동 적용할 수 있는 확정 사용량으로 취급하지 않습니다.')
        doc['results']['usage'] = current
    elif site and year:
        summary = f'{year}년 {site}는 확보한 공개표에서 사용실적을 확인할 수 없습니다.'
        doc['scope_pending'] = '같은 부두와 연도의 전력 사용량 원장 필요'
    else:
        doc['scope_pending'] = missing(fields)[1]
    return envelope(KIND,TITLES['usage'],summary,metrics,[],inputs,doc,limits,
                    adapter_request={'fields':fields,'question':question},
                    tables={'대입과 검산':rows} if rows else {})


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('선석 검토의 저장 입력과 계산 결과가 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    intent = fields['intent']
    if intent in shore_seasonal.MODES:
        return shore_seasonal.columns(result)
    rows = result['tables'].get('대입과 검산',[])
    work = result['document']['results']
    if intent=='usage':
        inputs = [EquationValue(label,str(fields[key])) for key,label in
                  (('use_site','부두 집계 범위'),('use_year','공표 기준연도')) if key in fields]
        if point := work.get('usage'):
            inputs.append(EquationValue('공표 사용실적',f"{point['published_thousand_kwh']:,}천kWh"))
            outputs = [EquationValue(row['항목'],f"{row['계산값']:,}kWh") for row in rows]
            equations = [EquationValue(row['항목'],f"{row['대입식']} = {output.expression}") for row,output in zip(rows,outputs)]
            return inputs,equations,outputs
        pending = result['document']['scope_pending']
        return inputs or [EquationValue('자료 범위','울산항만공사 · 2018~2023년')], [
            EquationValue('요청 범위 대조',pending)], [EquationValue('사용실적 확인',result['summary'])]
    measured = work.get('timing',{}).get('mode')=='measured'
    groups = [MEASURED_TIMES if measured else TIMES,('berth_calls','amp_calls'),('displaced_kw','ship_factor','grid_factor')]
    if intent in ('cost','capacity'):
        groups = [('years','price_year'),COSTS[:2],COSTS[2:]] if intent=='cost' else [
            ('years','price_year','budget'),('shared','eligible'),('berth_initial','berth_annual')]
        if not work.keys() & {'cost','capacity'}:
            groups.insert(0,(*TIMES,'berth_calls'))
    inputs = []
    if intent in ('cost','capacity') and 'perspective' in fields:
        inputs.append(EquationValue('비용 주체',PERSPECTIVES[fields['perspective']]))
    for group in groups:
        items = [f'{LABELS[key][0]} {fields[key] if key=="price_year" else format_value(fields[key])} {LABELS[key][1]}'
                 for key in group if key in fields]
        if items:
            inputs.append(EquationValue('사용자 제공 실제 시간' if group==MEASURED_TIMES else '입력 조건',' · '.join(items)))
    def equation(row):
        return f"{row['대입식']} = {format_value(row['계산값'])} {row['단위']}"

    if effect := work.get('effect'):
        combined = equation(rows[2]) if measured else ' · '.join(equation(row) for row in rows[:2])
        energy_row = next(row for row in rows if row['항목']=='회당 육상전력 증감')
        equations = [EquationValue('회당 실제 연결시간 차이' if measured else '기준 → 개선 공급 가능시간',combined),
                     EquationValue(energy_row['항목'],equation(energy_row))]
        if 'net' in effect:
            energy, ship, grid = (format_value(value) for value in (effect['energy'],fields['ship_factor'],fields['grid_factor']))
            equations.append(EquationValue('회당 NOx 순감축 증감',
                                           f"{energy} × ({ship} − {grid}) ÷ 1,000 = {format_value(effect['net'])} kg/회"))
        else:
            equations.extend(EquationValue(row['항목'],equation(row)) for row in rows
                             if row['항목'] in ('회당 선내 NOx 대체 증감','회당 전력 공급 NOx 증감'))
        equations.extend(EquationValue(row['항목'],equation(row)) for row in rows if row['항목'].startswith('연간'))
    else:
        equations = [EquationValue(row['항목'],equation(row)) for row in rows]
    outputs = [EquationValue(row['label'],f"{format_value(row['value'])} {row['unit']}") for row in result['metrics']]
    prompt = missing(fields)[1]
    if prompt:
        outputs.append(EquationValue('추가 입력',prompt))
    return (inputs or [EquationValue('범위',TITLES[intent])],
            equations or [EquationValue('수치 계산 보류',prompt or REFERENCE)],
            outputs or [EquationValue('확인할 자료',REFERENCE)])
