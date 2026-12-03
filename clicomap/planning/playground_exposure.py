"""Compare schoolyard use and time-integrated particulate exposure."""

from math import isfinite


POLLUTANTS = ('PM10','PM2.5')
PAIR = '두 센서를 같은 날·시간대·입경·평균시간으로 대조'
SAME_DRY = '시간 제한 후 건조일 농도는 기준과 같다고 가정'
RELOCATE = '줄인 운동장 이용시간 전부를 대체활동으로 이동'
SPECS = {
    'dry_days':('건조일 이용일수','일'),
    'other_days':('기타 이용일수','일'),
    'students':('일평균 참여 학생 수','명'),
    'base_minutes':('기준 하루 이용시간','분'),
    'restricted_minutes':('제한 후 건조일 하루 이용시간','분'),
    'min_minutes':('건조일 최소 이용시간','분'),
    'dry_base':('기준 건조일 운동장 농도','µg/m³'),
    'other_base':('기준 기타일 운동장 농도','µg/m³'),
    'dry_surface':('표면 개선 후 건조일 운동장 농도','µg/m³'),
    'other_surface':('표면 개선 후 기타일 운동장 농도','µg/m³'),
    'dry_restriction':('시간 제한 후 건조일 운동장 농도','µg/m³'),
    'replacement':('대체 장소 활동시간 농도','µg/m³'),
    'yard_sensor':('운동장 센서 농도','µg/m³'),
    'gate_sensor':('정문 센서 농도','µg/m³'),
}
COUNTS = {'dry_days','other_days','students'}
MINUTES = {'base_minutes','restricted_minutes','min_minutes'}
CONCENTRATIONS = SPECS.keys() - COUNTS - MINUTES


def _hours(days, people, minutes):
    if days == 0 or minutes == 0:
        return 0
    return days*people*minutes/60 if None not in (days,people,minutes) else None


def _exposure(hours, concentration):
    if hours == 0:
        return 0
    return hours*concentration if None not in (hours,concentration) else None


def _sum(a,b):
    return a+b if None not in (a,b) else None


def _difference(a,b):
    return a-b if None not in (a,b) else None


def assess(fields):
    for key,(label,_) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (not isfinite(value) or not 0 <= value <= 1e8 or key in COUNTS and int(value)!=value
                or key in MINUTES and value > 1440
                or key in ('base_minutes','students') and value==0):
            raise ValueError(label+'의 범위와 단위를 확인해 주세요.')
    dry, other, students = (fields.get(key) for key in ('dry_days','other_days','students'))
    base, reduced, minimum = (fields.get(key) for key in ('base_minutes','restricted_minutes','min_minutes'))
    if dry == other == 0:
        raise ValueError('같은 평가기간의 이용일을 두 범주에 중복 없이 1일 이상 입력해 주세요.')
    if None not in (base,reduced) and reduced > base:
        raise ValueError('제한 후 이용시간이 기준보다 깁니다. 같은 하루 기준의 시간을 확인해 주세요.')
    if fields.get('keep_open') and reduced==0 and dry!=0:
        raise ValueError('전면 금지 없이 검토하려면 제한 후 하루 이용시간을 0분보다 크게 알려주세요.')
    if minimum is not None and ((base is not None and minimum>base) or (reduced is not None and minimum>reduced and dry!=0)):
        raise ValueError('현재 입력한 시간은 건조일 최소 이용시간을 충족하지 못합니다.')

    pollutant = fields.get('pollutant')
    dry_after = fields.get('dry_restriction',fields.get('dry_base') if fields.get('same_dry') else None)
    assumed = bool(fields.get('same_dry') and 'dry_restriction' not in fields and dry_after is not None)
    raw = {'baseline':(base,fields.get('dry_base'),fields.get('other_base')),
           'surface':(base,fields.get('dry_surface'),fields.get('other_surface')),
           'restriction':(reduced,dry_after,fields.get('other_base'))}
    rows = {}
    for name,(minutes,c_dry,c_other) in raw.items():
        h_dry,h_other = _hours(dry,students,minutes),_hours(other,students,base)
        e_dry,e_other = (_exposure(h_dry,c_dry),_exposure(h_other,c_other)) if pollutant in POLLUTANTS else (None,None)
        rows[name] = dict(dry_hours=h_dry,other_hours=h_other,dry_exposure=e_dry,other_exposure=e_other,
                          use=_sum(h_dry,h_other),exposure=_sum(e_dry,e_other))
    original, surface, restriction = rows.values()
    lost = _difference(original['dry_hours'],restriction['dry_hours'])
    yard_drop = _difference(original['dry_exposure'],restriction['dry_exposure'])
    moved = (_exposure(lost,fields['replacement']) if fields.get('relocate') and 'replacement' in fields
             and pollutant in POLLUTANTS else None)
    pair = (fields['yard_sensor']-fields['gate_sensor'] if fields.get('pair') and pollutant in POLLUTANTS
            and {'yard_sensor','gate_sensor'} <= fields.keys() else None)
    return dict(plans=rows, lost=lost, surface_drop=_difference(original['exposure'],surface['exposure']),
                yard_drop=yard_drop, moved_exposure=moved, net_drop=_difference(yard_drop,moved),
                dry_after=dry_after, assumed=assumed, pair=pair)


def missing(fields,work):
    questions = {
        'dry_days':'같은 평가기간의 등교일 중 운동장을 쓰는 건조일이 며칠인가요?',
        'other_days':'같은 기간의 나머지 운동장 이용일은 며칠인가요? 건조일만 평가한다면 0일로 알려주세요.',
        'students':'비교할 방과후 활동의 하루 평균 참여 학생은 몇 명인가요?',
        'base_minutes':'한 학생이 기준안에서 하루 몇 분 동안 운동장을 쓰나요?',
        'restricted_minutes':'제한하는 건조일에 하루 몇 분을 계속 이용할 수 있나요?',
        'pollutant':'운동장 농도는 PM10과 PM2.5 중 어느 물질로 비교할까요?',
        'dry_base':'기존 흙 운동장의 건조일 활동시간 평균 농도를 알려주세요.',
        'other_base':'기존 운동장의 기타일 활동시간 평균 농도를 알려주세요.',
        'dry_surface':'같은 활동 조건에서 표면 개선 후 건조일의 농도 또는 시나리오 값을 알려주세요.',
        'other_surface':'같은 활동 조건에서 표면 개선 후 기타일의 농도 또는 시나리오 값을 알려주세요.',
        'dry_restriction':'시간 제한을 적용했을 때 건조일 평균 농도를 알려주세요. 같다고 보는 시나리오도 선택할 수 있습니다.',
        'yard_sensor':'동시간대의 운동장 센서 농도를 µg/m³로 알려주세요.',
        'gate_sensor':'동시간대의 학교 정문 센서 농도를 µg/m³로 알려주세요.',
        'pair':'두 센서의 날짜·시간대·입경·평균시간과 장비 비교 조건이 맞는지 확인해 주세요.',
        'replacement':'이동한 학생들이 대체 장소에서 활동하는 동안의 평균 농도를 알려주세요.',
    }
    mode = fields['mode']
    if mode=='monitor':
        if not {'yard_sensor','gate_sensor'} & fields.keys():
            return (), ''
        order = ('pollutant','yard_sensor','gate_sensor','pair')
    elif mode=='dry_rule' and fields.get('dry_days')==0:
        return (), ''
    else:
        order = ['dry_days','students','base_minutes']
        if fields.get('dry_days',1) != 0:
            order.append('restricted_minutes')
        if mode=='compare':
            order.append('other_days')
        order.append('pollutant')
        if fields.get('dry_days',1) != 0:
            order.append('dry_base')
            if mode=='compare':
                order.append('dry_surface')
            if fields.get('restricted_minutes') != 0 and work['dry_after'] is None:
                order.append('dry_restriction')
        if mode=='compare' and fields.get('other_days',1) != 0:
            order.extend(('other_base','other_surface'))
        if fields.get('relocate') and work['lost'] != 0:
            order.append('replacement')
    for key in order:
        if key not in fields or key=='pair' and not fields[key]:
            return (key,),questions[key]
    return (), ''
