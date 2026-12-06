"""Screen slurry-storage alternatives on a common annual nitrogen balance."""

from math import expm1, fsum, isfinite, log1p


GAS_PER_N = 17 / 14  # Approximate molecular mass ratio, kg NH3 per kg NH3-N.
INPUTS = {
    'farms': ('대상 농가 수', '곳'),
    'covered': ('현재 임시 덮개 농가 수', '곳'),
    'animals': ('돼지 두수', '두'),
    'days_a': ('기준 반출 간격', '일'),
    'days_b': ('대안 반출 간격', '일'),
    'tan': ('저장조 유입 TAN', 'kg-N/년'),
    'loss_rate': ('무덮개 일 손실률', '%/일'),
    'current': ('현재 덮개 상대 손실계수', '%'),
    'new': ('신규 덮개 상대 손실계수', '%'),
    'capacity': ('유효 저장용량', 'm³'),
    'inflow': ('하루 분뇨 유입량', 'm³/일'),
    'barn_tan': ('축사 단계 유입 TAN', 'kg-N/년'),
    'barn_loss': ('축사 TAN의 암모니아 손실 비율', '%'),
    'haul_loss': ('운반 TAN의 암모니아 손실 비율', '%'),
    'animal_tan': ('돼지 한 두당 축사 단계 유입 TAN', 'kg-N/두/년'),
}
SITE_INPUTS = ('tan', 'days_a', 'capacity', 'inflow', 'loss_rate', 'current', 'new')
BOUNDS = {
    **dict.fromkeys(('tan', 'barn_tan'), (0, 1e10)),
    **dict.fromkeys(('loss_rate', 'current', 'new', 'barn_loss', 'haul_loss'), (0, 100)),
    **dict.fromkeys(('farms', 'animals'), (1, 10_000_000)),
    'covered': (0, 10_000_000),
    'days_a': (1, 366),
    'days_b': (1, 366),
    'capacity': (0.001, 1e7),
    'inflow': (0.000001, 1e6),
    'animal_tan': (0, 1000),
}
COUNTS = {'farms', 'covered', 'animals', 'days_a', 'days_b'}


def _validate(values):
    for key, value in values.items():
        if key not in BOUNDS:
            continue
        low, high = BOUNDS[key]
        label, unit = INPUTS[key]
        if (type(value) not in (int, float) or not isfinite(value) or not low <= value <= high
                or key in COUNTS and type(value) is not int or key == 'loss_rate' and value == 100):
            raise ValueError(f'{label} 값을 {unit} 단위로 확인해 주세요.')


def cycle(tan, days, loss_rate, cover):
    """Average loss over parcel residence times uniformly distributed on [0,T]."""
    # Convert the daily loss fraction to a continuous rate before applying the cover.
    exposure = -log1p(-loss_rate / 100) * cover / 100 * days
    if exposure < 1e-4:
        # Avoid subtractive cancellation for small rates, including a sealed tank.
        loss = exposure * (1/2 - exposure * (1/6 - exposure/24))
    else:
        loss = 1 + expm1(-exposure) / exposure
    emitted = tan * loss
    return dict(days=days, tan=tan, rate=loss_rate, cover=cover, exposure=exposure,
                fraction=loss, emitted_n=emitted, nh3=emitted * GAS_PER_N,
                remaining_n=tan - emitted)


def fits_tank(fields, days):
    if not {'capacity', 'inflow'} <= fields.keys():
        return None
    volume = fields['inflow'] * days
    return volume <= fields['capacity'] * (1 + 1e-12)


def _compare(fields, days, tan):
    allowed = fits_tank(fields, days)
    result = dict(days=days, fits=allowed)
    if {'inflow', 'capacity'} <= fields.keys():
        result.update(volume=fields['inflow'] * days, capacity=fields['capacity'])
    if allowed is False or tan is None or 'loss_rate' not in fields:
        return result
    for label in ('current', 'new'):
        if label in fields:
            result[label] = cycle(tan, days, fields['loss_rate'], fields[label])
    if {'current', 'new'} <= result.keys():
        result['reduction'] = result['current']['nh3'] - result['new']['nh3']
    return result


def validate_fields(fields):
    _validate(fields)
    if ('farms' in fields and fields.get('covered', 0) > fields['farms']
            or 'farms' in fields and len(fields.get('sites', {})) > fields['farms']):
        raise ValueError('임시 덮개 농가 수와 후보 농가 수는 전체 대상보다 클 수 없습니다.')
    mode = fields['mode']
    if mode not in ('rank','cover','interval','evidence','stages'):
        raise ValueError('분뇨 저장조 검토 항목을 확인해 주세요.')
    if mode in ('rank','cover'):
        for inputs in fields.get('sites', {}).values():
            _validate(inputs)


def assess(fields):
    validate_fields(fields)
    mode = fields['mode']
    if mode in ('rank','cover'):
        sites = []
        for code, inputs in sorted(fields.get('sites', {}).items()):
            item = dict(code=code, missing=[key for key in SITE_INPUTS if key not in inputs])
            if not item['missing']:
                if fields.get('hydraulic') == 'complete':
                    item.update(_compare(inputs, inputs['days_a'], inputs['tan']))
                else:
                    item['fits'] = fits_tank(inputs, inputs['days_a'])
            sites.append(item)
        if mode == 'cover':
            comparable = [item for item in sites if 'reduction' in item]
            complete = len(comparable) == len(sites) == fields.get('farms')
            return dict(sites=sites, complete=complete,
                        total=fsum(item['reduction'] for item in comparable) if complete else None)
        ranked = sorted((site for site in sites if 'reduction' in site),
                        key=lambda site: (-site['reduction'], site['code'])) if fields.get('equal_cost') else []
        return dict(sites=sites, ranked=[item['code'] for item in ranked],
                    complete=len(sites) == fields.get('farms') and all(
                        'reduction' in site or site.get('fits') is False for site in sites))
    if mode == 'interval':
        arms = {}
        for key in ('days_a', 'days_b'):
            if key in fields:
                arms[key] = (_compare(fields, fields[key], fields.get('tan'))
                             if fields.get('hydraulic') == 'complete' else dict(days=fields[key]))
        delta = None
        if all('reduction' in arms.get(key, {}) for key in ('days_a', 'days_b')):
            delta = arms['days_b']['reduction'] - arms['days_a']['reduction']
        return dict(arms=arms, delta=delta)
    if mode == 'evidence':
        return {}
    steps = {}
    if 'animals' in fields and 'animal_tan' in fields:
        steps['animal_input'] = fields['animals'] * fields['animal_tan']
    start = fields.get('barn_tan', steps.get('animal_input'))
    if start is not None and 'barn_loss' in fields:
        lost = start * fields['barn_loss'] / 100
        steps['barn'] = dict(tan=start, emitted_n=lost, nh3=lost * GAS_PER_N, remaining_n=start-lost)
    inferred_tan = steps.get('barn', {}).get('remaining_n')
    tan = fields.get('tan', inferred_tan)
    if inferred_tan is not None and 'tan' in fields:
        # An independently metered transfer cannot be reconciled by assuming extra NH3.
        steps['transfer_gap'] = inferred_tan - tan
    if (tan is not None and fields.get('hydraulic') == 'complete' and 'days_a' in fields
            and 'loss_rate' in fields and 'current' in fields):
        if fits_tank(fields, fields['days_a']) is False:
            steps['storage_volume_exceeded'] = True
        else:
            steps['storage'] = cycle(tan, fields['days_a'], fields['loss_rate'], fields['current'])
    if 'storage' in steps and 'haul_loss' in fields:
        start = steps['storage']['remaining_n']
        lost = start * fields['haul_loss'] / 100
        steps['haul'] = dict(tan=start, emitted_n=lost, nh3=lost * GAS_PER_N, remaining_n=start-lost)
    # Report a chain total only for a reconciled TAN transfer.
    if all(key in steps for key in ('barn', 'storage', 'haul')) and abs(steps.get('transfer_gap', 0)) <= 1e-9:
        steps['total'] = sum(steps[key]['nh3'] for key in ('barn', 'storage', 'haul'))
    return steps
