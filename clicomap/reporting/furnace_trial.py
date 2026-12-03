"""Monthly trial calendar, separate physical scopes, and factor coverage proof."""

from copy import deepcopy
from math import fsum

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.furnace_trial import EXCLUSIONS, GRID_MODES, INPUTS, KIND, OFF_DAYS, WEEKDAYS, assess, missing
from clicomap.reporting.calculation_record import EquationValue


METHOD = '한국시간 달력으로 주말 가동일을 세고 연료·전기로의 굴뚝 배출과 추가전력의 발전 배출을 따로 합산합니다.'
SOURCES = [
    dict(title='전력거래소 · 지역별 시간대별 전력거래량',url='https://www.data.go.kr/data/15161044/fileData.do'),
    dict(title='전력거래소 · 연료원별 시간대별 전력거래량(2023)',
         url='https://www.data.go.kr/data/15081098/fileData.do'),
    dict(title='국가미세먼지정보센터 · CAPSS 배출량 산정방법',
         url='https://www.air.go.kr/contents/view.do?contentsId=4&menuId=27'),
]
GUIDE = ('시험 달력의 실제 날짜와 한국시간 시작·종료 시각으로 공장 추가전력량(kWh)과 같은 물질의 소비단 계수(g/kWh)를 맞추세요. '
         '평균 계수는 배분된 배출량, 한계 계수는 추가 수요의 영향 검토에 씁니다. 전력거래소 자료의 MWh는 '
         '발전·거래 활동량입니다. NOx·SO₂·먼지의 시간별 계수를 구하려면 같은 시각의 발전원 배출량과 송배전 경계가 더 필요합니다.')
LABELS = {
    'baseline':'기존 연료안 예정일', 'trials':'전기로 시험일', 'fallback':'전기로안 중 기존 연료 가동일',
    'energy':'전기로 추가 전력량', 'baseline_direct':'기존 연료안 굴뚝', 'alternative_direct':'전기로안 굴뚝',
    'grid':'추가 전력 생산 배출', 'difference':'전기로안 − 기존 연료안',
}
MASS_KEYS = ('baseline_direct','alternative_direct','grid','difference')


def number(v):
    return f'{0 if abs(v)<0.0000005 else v:,.6f}'.rstrip('0').rstrip('.')


def clock(window):
    return '~'.join(f'{point//60:02d}:{point%60:02d}' for point in window)+' KST'


def totals(work,fields):
    rows = list(work['months'].values())
    if not rows:
        return {}
    aggregate = {key:sum(row[key] for row in rows) for key in ('baseline','trials','fallback')}
    for key in ('baseline_direct','alternative_direct','difference'):
        if fields.get('species') and all(key in row for row in rows):
            aggregate[key] = fsum(row[key] for row in rows)
    if all(row['grid'].get('energy') is not None for row in rows):
        aggregate['energy'] = fsum(row['grid']['energy'] for row in rows)
    if fields.get('species') and all(row['grid'].get('kg') is not None for row in rows):
        aggregate['grid'] = fsum(row['grid']['kg'] for row in rows)
    return aggregate


def build(fields,question):
    fields = deepcopy(fields)
    work = assess(fields)
    aggregate = totals(work,fields)
    inputs = [_input(INPUTS[key][0],fields[key],INPUTS[key][1]) for key in INPUTS
              if key in fields and (key!='uniform_factor' or fields.get('grid_mode')=='uniform')]
    if 'place' in fields:
        inputs.insert(0,_input('대상 지역',fields['place']['name'],'','사용자 지정 범위'))
    if 'species' in fields:
        inputs.append(_input('비교할 배출물질',fields['species']))
    if 'weekdays' in fields:
        inputs.append(_input('실제 시험 요일',next(label for label,value in WEEKDAYS.items() if value==fields['weekdays'])))
    if 'interval' in fields:
        inputs.append(_input('전기로 시험 간격',fields['interval'],'주'))
    if fields.get('interval')==2 and 'anchor' in fields:
        inputs.append(_input('첫 시험일' if fields.get('anchor_start') else '격주 기준 시험일',fields['anchor']))
    if fields.get('excluded_months'):
        inputs.append(_input('제외월','·'.join(map(str,fields['excluded_months'])),'월'))
    for key,options in (('exclusion_scope',EXCLUSIONS),('off_action',OFF_DAYS),('grid_mode',GRID_MODES)):
        if key in fields:
            label = {'exclusion_scope':'제외월 적용 범위','off_action':'시험 외 운전 방식','grid_mode':'전력 계수 시간 범위'}[key]
            inputs.append(_input(label,next(title for title,value in options.items() if value==fields[key])))
    if fields.get('window'):
        inputs.append(_input('시험 시간대',clock(fields['window'])))
    if fields.get('uniform_load') and fields.get('grid_mode') in ('hour_profile','dated'):
        inputs.append(_input('시간대별 사용량','시험시간에 하루 추가 전력량 균등 배분','','사용자가 선택한 부하 가정'))
    mode = fields.get('grid_mode')
    if mode in ('dated','hour_profile'):
        inputs.append(_input('입력한 소비단 계수',len(fields.get(mode,{})),'개','사용자 제공 시나리오 · 공식 원자료와 별도'))
    metrics = [_metric(label,aggregate[key],'일' if key in ('baseline','trials','fallback') else 'kWh' if key=='energy' else 'kg',
                       '시험 달력으로 계산' if key in ('baseline','trials','fallback') else '입력한 조건의 합계')
               for key,label in LABELS.items() if key in aggregate]
    summary = GUIDE if fields.get('guide_only') else METHOD
    if aggregate:
        summary = f"연료안 {aggregate['baseline']}일, 전기로 시험 {aggregate['trials']}일"
        if aggregate['fallback']:
            summary += f", 전기로안의 기존 연료 가동 {aggregate['fallback']}일"
        summary += '입니다.'
        if fields.get('off_action')=='idle' and aggregate['baseline']!=aggregate['trials']:
            summary += ' 비교안의 총 가동일이 다릅니다.'
        if 'difference' in aggregate:
            s = fields['species']
            summary += (f" {s} 굴뚝 배출은 기존 {number(aggregate['baseline_direct'])}kg, 전기로안 "
                        f"{number(aggregate['alternative_direct'])}kg입니다. 추가 전력 생산 {number(aggregate['grid'])}kg을 합하면 "
                        f"전기로안 − 기존 연료안은 {aggregate['difference']:+,.3f}kg입니다.")
        elif any(row['grid'].get('missing') for row in work['months'].values()):
            summary += ' 일부 시험시간의 전력 배출계수가 누락돼 해당 월과 연간 합산을 보류했습니다.'
        if fields.get('guide_only'):
            summary += ' '+GUIDE
    monthly, calendar_rows, series = [],[],[]
    for month,row in work['months'].items():
        label = f"{int(fields['year'])}-{month}"
        grid = row['grid']
        monthly.append({'월':label,'기존 연료안 (일)':row['baseline'],'전기로 시험 (일)':row['trials'],
                        '시험 외 기존 연료 (일)':row['fallback'],'추가 전력 (kWh)':grid.get('energy'),
                        '기존 굴뚝 (kg)':row.get('baseline_direct'),'대안 굴뚝 (kg)':row.get('alternative_direct'),
                        '전력 생산 (kg)':grid.get('kg'),'대안−기존 (kg)':row.get('difference')})
        calendar_rows.append({'월':label,'전기로 가동일 (KST)':', '.join(row['electric_dates']) or '없음',
                              '전기로안의 기존 연료 가동일':', '.join(row['fallback_dates']) or '없음',
                              '매칭 시간 수':grid.get('matched'),'필요 시간 수':grid.get('total'),
                              '필요한 최초 시각':', '.join(grid.get('first_slots',())),
                              '계수 누락 예시':', '.join(grid.get('missing',()))})
        if fields.get('species'):
            series.extend({'월':label,'항목':LABELS[key],'kg':value} for key,value in
                          (('baseline_direct',row.get('baseline_direct')),('alternative_direct',row.get('alternative_direct')),
                           ('grid',grid.get('kg'))) if value is not None)
    grid_inputs = [{'한국시간 또는 대표 시':key,'소비단 계수 (g/kWh)':value}
                   for key,value in sorted(fields.get(mode,{}).items())] if mode in ('dated','hour_profile') else []
    tables = {}
    if monthly:
        tables.update({'월별 계산':monthly,'시험 달력과 계수 대조':calendar_rows})
    if grid_inputs:
        tables['사용자 입력 전력계수'] = grid_inputs
    limitations = [
        '시험 시간은 한국시간이며 격주 기준일은 달이 바뀌거나 시험을 제외해도 유지합니다. 지정한 요일·제외월을 사용합니다.',
        '추가 전력은 기존 연료안과 비교해 늘어나는 전력량입니다. 발전 배출계수는 소비단 기준을 사용합니다.',
        '두 안의 제품·생산량이 같을 때 저감 비교가 가능합니다. 가동일이 다른 미가동 시나리오는 운전량 차이를 포함합니다.',
        '전력거래량(MWh) 공개값은 활동량 자료입니다. 현재 입력 계수는 사용자 시나리오이며 발전 실측 배출량, 연간 공표계수, 한계계수를 자동 전용하지 않습니다.',
        '여기 표시되는 차이는 배출 질량이며 권역별 대기농도나 건강편익을 산정하려면 별도 근거가 필요합니다.',
    ]
    return _envelope(KIND,'전기로 주말 시험 가동과 배출 비교',summary,metrics,[],inputs,
                     dict(method=METHOD,work=work,source_snapshot={'sources':SOURCES},comparison_chart=series),limitations,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('전기로 가동·배출 계산이 원래 조건과 일치하지 않습니다.')


def columns(result):
    f = result['adapter_request']['fields']
    w = result['document']['work']
    a = totals(w,f)
    rows=[]

    def add(label,given,formula,output):
        rows.append((EquationValue(label,given),EquationValue(label,formula),EquationValue(label,output)))

    if a:
        counts = ', '.join(f"{int(f['year'])}-{month} {row['trials']}일" for month,row in w['months'].items() if row['trials']) or '시험일 0일'
        exclusions = ' · 제외월 '+', '.join(map(str,f['excluded_months'])) if f.get('excluded_months') else ''
        interval = f"격주 기준 {f['anchor']}" if f['interval']==2 else '매주'
        count = f"{a['trials']}일"
        add(LABELS['trials'],f"{int(f['year'])}년 · {interval}{exclusions}",
            ' + '.join(str(row['trials']) for row in w['months'].values())+' = '+count,count)
        if 'baseline_direct' in a:
            value = f"{number(a['baseline_direct'])} kg"
            add(LABELS['baseline_direct'],f"{a['baseline']}일 · {number(f.get('fuel_direct',0))} kg/일",
                f"{a['baseline']} × {number(f.get('fuel_direct',0))} = {value}",value)
        if 'alternative_direct' in a:
            value = f"{number(a['alternative_direct'])} kg"
            terms = [(a['trials'],f.get('electric_direct',0)),(a['fallback'],f.get('fuel_direct',0))]
            formula = ' + '.join(f'{days} × {number(rate)}' for days,rate in terms if days) or '0'
            add(LABELS['alternative_direct'],f"전기로 {a['trials']}일 · 기존 연료 {a['fallback']}일",formula+' = '+value,value)
        if 'grid' in a:
            energy = a.get('energy',0)
            value = f"{number(a['grid'])} kg"
            if not energy:
                formula = '추가 사용량 0 kWh'
            elif f.get('grid_mode')=='uniform':
                formula = f"{number(energy)} × {number(f['uniform_factor'])} ÷ 1,000"
            else:
                subs = [number(row['grid']['kg']) for row in w['months'].values() if row['grid']['total']]
                formula = ' + '.join(subs)
            grid_basis = '기간 공통 계수' if f.get('grid_mode')=='uniform' else '시간대별 계수'
            if sample:=next((row['grid']['sample'] for row in w['months'].values() if 'sample' in row['grid']),None):
                grid_basis = f"{sample['stamp']} 예시 {number(sample['kwh'])} kWh × {number(sample['factor'])} g/kWh ÷ 1,000"
            add(LABELS['grid'],f"{number(energy)} kWh · "+grid_basis,
                formula+' = '+value,value)
        if 'difference' in a:
            value = f"{number(a['difference'])} kg"
            add(LABELS['difference'],'전기로안 굴뚝 + 추가전력 배출 − 기존 연료안 굴뚝',
                f"{number(a['alternative_direct'])} + {number(a['grid'])} − {number(a['baseline_direct'])} = {value}",value)
        if f.get('window') and 'load_kw' in f:
            hours=(f['window'][1]-f['window'][0])/60
            energy = f"{number(a['energy'])} kWh"
            add(LABELS['energy'],f"{clock(f['window'])} · {counts}",
                f"{a['trials']} × {number(f['load_kw'])} × {number(hours)} = {energy}",energy)
        for month,row in w['months'].items():
            if not row['trials'] or not (points:=row['grid'].get('first_slots')):
                continue
            need = row['grid'].get('total',0)
            missing_slots = row['grid'].get('missing',[])
            count_status = (f"{row['grid']['matched']}/{need}시간" if 'matched' in row['grid'] else f"{need}개 선택 시간")
            add(f'{month}월 시간대 연결',', '.join(points),'시간대별 Σ(추가 kWh × 소비단 g/kWh) ÷ 1,000',
                count_status+(' · 계수 누락 '+', '.join(missing_slots) if missing_slots else ''))
    if (pending:=missing(f,w)[1]) or not rows:
        add('추가 입력' if pending else '자료 연결',
            '한국시간 시험일 · 시작/종료 · 시각별 소비단 계수',
            '추가전력량(kWh) × 소비단 계수(g/kWh) ÷ 1,000',
            pending or result['summary'])
    return tuple(list(col) for col in zip(*rows))


def summary_columns(result,record):
    return tuple(column[:5] for column in record)
