"""Expose source, substitution, and reported results for tank VOC comparisons."""

from copy import deepcopy

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.vapor_recovery import DESIGN, FIELDS, FINANCE, KIND, OUTAGE, assess, missing
from clicomap.reporting.calculation_record import EquationValue


EPA = [
    dict(title='미국 EPA EIIP 12장 · 방지시설 고장 시 배출 산정',
         url='https://19january2021snapshot.epa.gov/sites/static/files/2015-08/documents/ii12.pdf#page=134'),
    dict(title='미국 EPA AP-42 7.1 · 저장탱크 VOC 및 증기회수',
         url='https://www.epa.gov/sites/default/files/2020-10/documents/ch07s01.pdf#page=9'),
]
LABELS = {
    'baseline':'기존 VOC 방출량', 'closure':'우회 해소안 VOC 방출량', 'expansion':'증설안 VOC 방출량',
    'planned':'전 기간 정상 가정 VOC 방출량', 'actual':'고장 포함 VOC 방출량', 'difference':'고장 포함 − 정상 가정',
    'recovery_effect':'회수율 변화에 따른 방출량 차이', 'activity_effect':'발생량 변화에 따른 방출량 차이',
    'normal_release':'정상일 VOC 방출량', 'fault_release':'고장일 VOC 방출량', 'recovered':'회수된 VOC 질량',
    'revenue':'회수 용제 판매수입', 'opex':'연간 설비 운영비', 'net_operation':'판매수입 − 운영비',
}
FINANCIAL_VALUES = ('revenue','opex','net_operation')


def number(value):
    return f'{0 if abs(value)<0.0000005 else value:,.6f}'.rstrip('0').rstrip('.')


def _unit(key):
    return '원/년' if key in FINANCIAL_VALUES else 'kg/년'


def _values(work,fields):
    return work | ({'opex':fields['opex']} if fields.get('finance') and fields['mode']=='outage' and 'opex' in fields else {})


def build(fields,question):
    fields = deepcopy(fields)
    work = assess(fields)
    options = fields['mode']=='options'
    scope = DESIGN if options else (*OUTAGE,*(FINANCE if fields.get('finance') else ()))
    inputs = [_input(FIELDS[key][0],fields[key],FIELDS[key][1]) for key in scope if key in fields]
    if 'place' in fields:
        inputs.insert(0,_input('대상 지역',fields['place']['name'],'','사용자 지정 범위'))
    if work.get('fault_basis')=='생산량 비례 가정':
        inputs.append(_input('고장일 회수 전 VOC 발생량',work['fault_g'],'kg/일','사용자가 선택한 생산량 비례 가정',
                             '정상일 회수 전 VOC 발생량 × 고장일 생산량 비율'))
    if options:
        summary = '같은 연간 VOC 발생량을 주간과 야간으로 나눠 기존·우회 해소·증설안을 비교합니다.'
        if work:
            ranked = sorted(('closure','expansion'),key=work.get)
            delta = work[ranked[1]]-work[ranked[0]]
            summary = (f"연간 VOC 방출량은 기존 {number(work['baseline'])}kg, 우회 해소안 "
                       f"{number(work['closure'])}kg, 증설안 {number(work['expansion'])}kg입니다.")
            winner = '증설안' if ranked[0]=='expansion' else '우회 해소안'
            summary += (f' 입력 조건에서 {winner}의 방출량이 '
                        f'{number(delta)}kg 더 적습니다.' if delta>1e-6 else ' 입력 조건에서 두 대안의 방출량이 같습니다.')
    elif 'actual' in work:
        summary = (f"전 기간 정상 가정 {number(work['planned'])}kg/년 → 고장 포함 {number(work['actual'])}kg/년. "
                   f"회수율 변화 {work['recovery_effect']:+,.2f}kg, 발생량 변화 {work['activity_effect']:+,.2f}kg으로 "
                   f"순변화는 {work['difference']:+,.2f}kg/년입니다.")
    else:
        summary = '정상일과 고장일의 발생량·회수율을 각 일수에 적용해 합산합니다. 정상일과 고장일 평균을 같은 비중으로 섞으면 일수와 발생량 차이가 사라집니다.'
    if not options and fields.get('finance'):
        summary += ' 회수 용제 판매수입과 설비 운영비는 비용 원장에서 각각 표시합니다.'
        if 'net_operation' in work:
            summary += f" 연간 판매수입 {number(work['revenue'])}원, 운영비 {number(fields['opex'])}원, 차액 {number(work['net_operation'])}원입니다."
    values = _values(work,fields)
    metrics = [_metric(label,values[key],_unit(key),'사용자 조건의 비교' if key!='opex' else '사용자 입력 비용')
               for key,label in LABELS.items() if key in values]
    limitations = [
        '같은 탱크 경계의 회수 전 VOC를 조건별 평균으로 입력합니다. 전체 회수율은 우회 흐름을 포함한 발생량 중 실제 회수분입니다.',
        '회수되지 않은 몫을 공기 방출로 산정합니다. 소각·별도 이송·누출·비가동일의 별도 배출이 있으면 해당 흐름을 장부에서 구분해야 합니다.',
        'EPA 문헌은 산정 방법 근거입니다. 발생량·회수율·일수에는 공개 설계 기본값을 적용하지 않습니다.',
    ]
    if options:
        limitations.append('우회 해소안의 주간 전체 회수율은 기존과 같게 둡니다. 배관 변경 가능 여부, 설비 용량과 비용은 별도 검토가 필요합니다.')
    if fields.get('finance'):
        limitations.append('판매단가는 판매 가능한 회수 VOC 질량 1kg 기준입니다. 차액에는 설치비와 금융비용을 포함하지 않습니다.')
    if work.get('fault_basis')=='생산량 비례 가정':
        limitations.append('고장일 발생량에 생산량 비례를 적용했습니다. 저장 증발·온도·증기 조성이 달라지는 곳에서는 현장 발생량을 사용하세요.')
    rows = [{'항목':metric['label'],'값':metric['value'],'단위':metric['unit']} for metric in metrics]
    method = ('연간 VOC 발생량을 주간·야간 질량으로 나눈 뒤 대안별 미회수분을 더합니다.' if options else
              '정상일과 고장일에 각각 발생량, 미회수율, 일수를 곱한 뒤 두 방출량을 더합니다.')
    return _envelope(KIND,'저장탱크 증기회수 대안' if options else '증기회수설비 정상·고장 VOC 비교',
                     summary,metrics,[],inputs,dict(method=method,work=work,source_snapshot={'sources':EPA}),limitations,
                     adapter_request={'fields':fields,'question':question},tables={'VOC·비용 계산 원장':rows} if rows else {})


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question']) != result:
        raise ValueError('저장탱크 증기회수 계산 기록이 입력과 일치하지 않습니다.')


def columns(result):
    f = result['adapter_request']['fields']
    w = result['document']['work']
    values = _values(w,f)
    rows = []

    def add(key,applied,formula):
        value = f'{number(values[key])} {_unit(key)}'
        rows.append((EquationValue(LABELS[key],applied),EquationValue(LABELS[key],formula+' = '+value),
                     EquationValue(LABELS[key],value)))

    n = number
    if 'closure' in w:
        day,night = n(w['day_g']),n(w['night_g'])
        for key,day_key,night_key in (('baseline','day_eta','night_eta'),('closure','day_eta','closure_eta'),
                                      ('expansion','exp_day_eta','exp_night_eta')):
            eta_day,eta_night = n(f[day_key]),n(f[night_key])
            add(key,f'주간 {day}kg · 회수 {eta_day}% / 야간 {night}kg · 회수 {eta_night}%',
                f'{day} × (1 − {eta_day}%) + {night} × (1 − {eta_night}%)')
    if 'planned' in w:
        days,fault,normal,eta = (n(f[key]) for key in OUTAGE[:4])
        add('planned',f'{days}일 · 발생 {normal}kg/일 · 회수 {eta}%',
            f'{days} × {normal} × (1 − {eta}%)')
    if 'actual' in w:
        normal_days = n(f['days']-f['fault_days'])
        abnormal,abnormal_eta = n(w['fault_g']),n(f['fault_eta'] if f['fault_days'] else 0)
        add('actual',f"정상 {normal_days}일 + 고장 {fault}일 · 고장일 {abnormal}kg/일 ({w['fault_basis']})",
            f"{n(w['normal_release'])} + {n(w['fault_release'])}")
        add('difference','고장 포함 − 전 기간 정상 가정',f"{n(w['actual'])} − {n(w['planned'])}")
        add('recovery_effect',f'고장일 {fault}일 · 발생 {abnormal}kg/일 · 회수 {eta}% → {abnormal_eta}%',
            f'{fault} × {abnormal} × ({eta}% − {abnormal_eta}%)')
        add('activity_effect',f'고장일 발생량 {normal} → {abnormal}kg/일 · 정상 회수 {eta}%',
            f'{fault} × ({abnormal} − {normal}) × (1 − {eta}%)')
        add('normal_release',f'{normal_days}일 · {normal}kg/일 · 회수 {eta}%',
            f'{normal_days} × {normal} × (1 − {eta}%)')
        add('fault_release',f"{fault}일 · {abnormal}kg/일 ({w['fault_basis']}) · 회수 {abnormal_eta}%",
            f'{fault} × {abnormal} × (1 − {abnormal_eta}%)')
        add('recovered','정상일 회수량 + 고장일 회수량',
            f'{normal_days} × {normal} × {eta}% + {fault} × {abnormal} × {abnormal_eta}%')
    if 'revenue' in w:
        add('revenue',f"회수 {n(w['recovered'])}kg · 판매 가능 {n(f['sale_pct'])}% · {n(f['sale_rate'])}원/kg",
            f"{n(w['recovered'])} × {n(f['sale_pct'])}% × {n(f['sale_rate'])}")
    if 'opex' in values:
        add('opex','사용자가 입력한 연간 운영비',n(values['opex']))
    if 'net_operation' in w:
        add('net_operation','판매수입 − 연간 설비 운영비',f"{n(w['revenue'])} − {n(f['opex'])}")
    if prompt:=missing(f)[1]:
        formula = ('주간·야간 발생량 × (1 − 조건별 회수율)' if f['mode']=='options' else
                   '조건별 발생량 × (1 − 전체 회수율) × 적용 일수')
        rows.append((EquationValue('확인된 조건',' · '.join(f"{x['label']} {x['value']}{x['unit']}" for x in result['inputs']) or '입력을 확인 중입니다.'),
                     EquationValue('계산식',formula),
                     EquationValue('추가 입력',prompt)))
    return tuple(list(column) for column in zip(*rows))


def summary_columns(result,columns):
    fields = result['adapter_request']['fields']
    keys = ('revenue','opex','net_operation','difference') if fields.get('finance') else ()
    if not keys or not any(row.label==LABELS['revenue'] for row in columns[2]):
        return tuple(column[:5] for column in columns)
    order = {LABELS[key]:index for index,key in enumerate(keys)}
    return tuple(sorted(column,key=lambda row:order.get(row.label,len(order)))[:5] for column in columns)
