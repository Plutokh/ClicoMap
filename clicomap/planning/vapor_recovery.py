"""Compare releases over the same tank VOC boundary and evaluation period."""

from math import isfinite


KIND = 'vapor_recovery'
PROPORTIONAL = '생산량 비율을 VOC 발생량에도 적용'
MEASURED = '고장일 VOC 발생량을 직접 입력'
FIELDS = {
    'days': ('연간 평가일수', '일', 366),
    'fault_days': ('고장일수', '일', 366),
    'normal_g': ('정상일 회수 전 VOC 발생량', 'kg/일', 1e9),
    'normal_eta': ('정상일 전체 회수율', '%', 100),
    'fault_g': ('고장일 회수 전 VOC 발생량', 'kg/일', 1e9),
    'fault_eta': ('고장일 전체 회수율', '%', 100),
    'activity_pct': ('고장일 생산량의 평소 대비 비율', '%', 1000),
    'annual_g': ('연간 회수 전 VOC 발생량', 'kg/년', 1e12),
    'night_pct': ('전체 발생량 중 야간 VOC 비중', '%', 100),
    'day_eta': ('기존 주간 전체 회수율', '%', 100),
    'night_eta': ('기존 야간 전체 회수율', '%', 100),
    'closure_eta': ('우회 해소안 야간 전체 회수율', '%', 100),
    'exp_day_eta': ('증설안 주간 전체 회수율', '%', 100),
    'exp_night_eta': ('증설안 야간 전체 회수율', '%', 100),
    'sale_pct': ('회수 VOC 중 판매 가능 비율', '%', 100),
    'sale_rate': ('회수 용제 판매단가', '원/kg', 1e9),
    'opex': ('연간 설비 운영비', '원/년', 1e15),
}
DESIGN = ('annual_g', 'night_pct', 'day_eta', 'night_eta', 'closure_eta', 'exp_day_eta', 'exp_night_eta')
OUTAGE = ('days', 'fault_days', 'normal_g', 'normal_eta', 'activity_pct', 'fault_g', 'fault_eta')
FINANCE = ('sale_pct', 'sale_rate', 'opex')


def missing(fields):
    if fields['mode']=='options':
        required = DESIGN
        prefix = '같은 탱크의 연간 발생량과 주간·야간 회수율을 비교합니다.'
    else:
        required = OUTAGE[:4]
        prefix = '정상일과 고장일을 따로 계산하려면 아래 값이 필요합니다.'
        if fields.get('fault_days', 0)>0:
            required += ('fault_eta',)
            if 'fault_g' not in fields and not (fields.get('proportional') and 'activity_pct' in fields):
                if 'activity_pct' in fields and fields.get('proportional') is not False:
                    return ['fault_basis', *[key for key in required if key not in fields]], (
                        '고장일 생산량 비율을 저장했습니다. 회수 전 VOC 발생량에도 이 비율을 적용할까요? '
                        '탱크 증기 발생이 생산량과 함께 변한다는 가정입니다. 고장일 발생량(kg/일)을 아시면 바로 입력해 주세요.'
                    ), [PROPORTIONAL, MEASURED]
                required += ('fault_g',)
        if fields.get('finance'):
            required += FINANCE
    keys = [key for key in required if key not in fields]
    return keys, prefix+' '+', '.join(f'{FIELDS[k][0]} ({FIELDS[k][1]})' for k in keys)+'.' if keys else None, []


def assess(fields):
    for key,(label,unit,upper) in FIELDS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=upper
                or unit=='일' and int(value)!=value or key=='days' and not value):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if fields.get('fault_days',0)>fields.get('days',366):
        raise ValueError('고장일수는 연간 평가일수를 넘을 수 없습니다. 두 일수를 확인해 주세요.')
    if fields['mode']=='options':
        return compare_designs(fields) if all(k in fields for k in DESIGN) else {}
    if any(k not in fields for k in OUTAGE[:4]):
        return {}
    days,fault,normal,eta_n = (fields[k] for k in OUTAGE[:4])
    eta_n /= 100
    planned = days*normal*(1-eta_n)
    work = dict(planned=planned)
    if not fault:
        abnormal,eta_f,basis = 0,0,'고장일 0일'
    elif 'fault_g' in fields:
        abnormal,eta_f,basis = fields['fault_g'],fields.get('fault_eta'),'사용자 입력'
    elif fields.get('proportional') and 'activity_pct' in fields:
        abnormal,eta_f,basis = normal*fields['activity_pct']/100,fields.get('fault_eta'),'생산량 비례 가정'
    else:
        return work
    if eta_f is None:
        return work
    eta_f /= 100
    normal_release = (days-fault)*normal*(1-eta_n)
    fault_release = fault*abnormal*(1-eta_f)
    recovery_effect = fault*abnormal*(eta_n-eta_f)
    activity_effect = fault*(abnormal-normal)*(1-eta_n)
    recovered = (days-fault)*normal*eta_n+fault*abnormal*eta_f
    work.update(actual=normal_release+fault_release, difference=recovery_effect+activity_effect, normal_release=normal_release,
                fault_release=fault_release, recovery_effect=recovery_effect, activity_effect=activity_effect, recovered=recovered,
                fault_g=abnormal, fault_basis=basis)
    if fields.get('finance'):
        if {'sale_pct','sale_rate'}<=fields.keys():
            work['revenue'] = recovered*fields['sale_pct']/100*fields['sale_rate']
        if 'opex' in fields and 'revenue' in work:
            work['net_operation'] = work['revenue']-fields['opex']
    return work


def compare_designs(fields):
    annual,night_pct,day_eta,night_eta,closure,exp_day,exp_night = (fields[k] for k in DESIGN)
    night = annual*night_pct/100
    day = annual-night
    return dict(day_g=day,night_g=night, baseline=day*(1-day_eta/100)+night*(1-night_eta/100),
                closure=day*(1-day_eta/100)+night*(1-closure/100),
                expansion=day*(1-exp_day/100)+night*(1-exp_night/100))
