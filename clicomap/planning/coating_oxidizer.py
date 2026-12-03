"""Explicit coating and oxidizer scenarios for a common production boundary."""

from math import fsum, isfinite

from .coating_references import REFERENCES, resolved


SCENARIOS = {'existing': '기존 공정', 'coating': '도료만 전환', 'oxidizer': '산화장치만 도입',
             'both': '동시 도입', 'phased': '도료 먼저 전환'}
FUEL_SPECIES = ('CO2', 'NOx', 'CO')
MATERIAL_INPUTS = ('volume_l', 'content_g_l', 'release_pct')
OXIDIZER_INPUTS = ('capture_pct', 'destruction_pct', 'online_pct')
CONTROL_INPUTS = (*OXIDIZER_INPUTS, 'baseline_control_pct', 'coating_control_pct')
GAS_INPUTS = ('oxidizer_only_gas_y', 'both_oxidizer_gas_y', 'base_dryer_gas_y', 'coating_dryer_gas_y',
              'both_dryer_gas_y', 'oxidizer_only_dryer_gas_y')
MATERIAL_KEYS = {f'{side}_{field}' for side in ('base', 'coating') for field in ('generated_kg_y', *MATERIAL_INPUTS)}
EMISSION_FACTORS = {f'{source}_{name}_g_m3' for source in ('oxidizer', 'dryer') for name in FUEL_SPECIES}


def validate(fields):
    for key, value in fields.items():
        if key in ('region', 'region_name'):
            if not isinstance(value, str) or not value:
                raise ValueError('대상 지역을 확인해 주세요.')
            continue
        if key in (*REFERENCES, 'phase_requested', 'fuel_requested', 'intensity_requested', 'scope_requested', 'dryer_separate',
                   'oxidizer_only'):
            if type(value) is not bool:
                raise ValueError('검토 범위를 확인해 주세요.')
            continue
        if key not in {*CONTROL_INPUTS, *GAS_INPUTS, *MATERIAL_KEYS, *EMISSION_FACTORS,
                       'phase_months', 'phase_output_share_pct', 'reference_units', 'growth_pct', 'coverage_pct'}:
            raise ValueError('지원하는 도장 공정 입력을 확인해 주세요.')
        minimum, maximum = (0, 100) if key.endswith('_pct') else (0, 1e12)
        if key == 'growth_pct':
            minimum, maximum = -100, 1000
        elif key == 'phase_months':
            maximum = 12
        elif key == 'reference_units':
            minimum = 1
        if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= maximum:
            raise ValueError('입력 수치 또는 비율이 허용 범위를 벗어났습니다.')
        if key in ('phase_months', 'reference_units') and value != int(value):
            raise ValueError('개월 수와 기준 생산량은 정수로 알려주세요.')
    if fields.get('phase_months') in (0,12) and 'phase_output_share_pct' in fields:
        expected=100 if fields['phase_months']==12 else 0
        if fields['phase_output_share_pct']!=expected:
            raise ValueError('도료만 적용하는 기간이 0개월 또는 12개월이면 생산 비중도 각각 0% 또는 100%입니다.')
    for side in ('base', 'coating'):
        if side+'_generated_kg_y' in fields and any(side+'_'+key in fields for key in MATERIAL_INPUTS):
            raise ValueError('같은 도료는 방지 전 VOC 발생량 또는 사용량·함유량·공기배출분율 중 한 방식만 적용할 수 있습니다.')


def generation(fields, side):
    key = side+'_generated_kg_y'
    if key in fields:
        return fields[key]
    volume, content, release = (fields.get(side+'_'+key) for key in MATERIAL_INPUTS)
    if None not in (volume, content, release):
        return volume * content / 1000 * release / 100
    return None


def _blend(first, second, months):
    """Use full-precision period weights and permit zero-length stages."""
    if months == 12:
        return first
    if months == 0:
        return second
    if first is None or second is None:
        return None
    return fsum((first * months / 12, second * (12 - months) / 12))


def control_fraction(capture, efficiency, online):
    """Fraction of generated gas removed within the stated process boundary."""
    return capture / 100 * efficiency / 100 * online / 100


def compare(fields):
    validate(fields)
    fields = resolved(fields)
    base, coating = (generation(fields, side) for side in ('base', 'coating'))
    growth = 1 + fields.get('growth_pct', 0) / 100
    prior = fields.get('baseline_control_pct')
    controlled = tuple(fields.get(key) for key in OXIDIZER_INPUTS)
    remaining = None if None in controlled else 1 - control_fraction(*controlled)

    def residual(gross, fraction, multiplier=1):
        return None if gross is None or fraction is None else gross * multiplier * fraction

    prior_remaining = None if prior is None else 1 - prior / 100
    coating_control = fields.get('coating_control_pct', prior)
    coating_remaining = None if coating_control is None else 1 - coating_control / 100
    masses = {
        'existing': residual(base, prior_remaining),
        'coating': residual(coating, coating_remaining, growth),
        'oxidizer': residual(base, remaining, growth),
        'both': residual(coating, remaining, growth),
    }
    gas = {
        'existing': (fields.get('base_dryer_gas_y'), 0),
        'coating': (fields.get('coating_dryer_gas_y'), 0),
        'oxidizer': (fields.get('oxidizer_only_dryer_gas_y'), fields.get('oxidizer_only_gas_y')),
        'both': (fields.get('both_dryer_gas_y'), fields.get('both_oxidizer_gas_y')),
    }
    if 'phase_months' in fields:
        months = fields['phase_months']
        voc_weight = months if 'phase_output_share_pct' not in fields else fields['phase_output_share_pct']*12/100
        masses['phased'] = _blend(masses['coating'], masses['both'], voc_weight)
        gas['phased'] = tuple(_blend(first, second, months) for first, second in zip(gas['coating'], gas['both']))
    rows = []
    for key, voc in masses.items():
        if fields.get('oxidizer_only') and key not in ('existing','oxidizer'):
            continue
        count = fields.get('reference_units')
        if count is not None and key != 'existing':
            count *= growth
        dryer, oxidizer = gas[key]
        base_gas = gas['existing'][0]
        dryer_delta = None if dryer is None or base_gas is None else dryer - base_gas
        emissions = {}
        for species in FUEL_SPECIES:
            ox_factor, dryer_factor = (fields.get(f'{source}_{species}_g_m3') for source in ('oxidizer', 'dryer'))
            ox_mass = None if oxidizer is None or ox_factor is None else oxidizer * ox_factor / 1000
            dryer_mass = None if dryer_delta is None or dryer_factor is None else dryer_delta * dryer_factor / 1000
            combined = None if ox_mass is None or dryer_mass is None else fsum((ox_mass, dryer_mass))
            emissions[species] = {'oxidizer': ox_mass, 'dryer_delta': dryer_mass, 'combined_delta': combined}
        rows.append(dict(key=key, voc_kg=voc, reduction_kg=(masses['existing'] - voc if None not in (masses['existing'], voc) else None),
                         units=count, grams_per_unit=(voc * 1000 / count if voc is not None and count else None),
                         dryer_gas_m3=dryer, oxidizer_gas_m3=oxidizer, dryer_delta_m3=dryer_delta,
                         net_gas_delta_m3=(fsum((dryer_delta, oxidizer)) if None not in (dryer_delta, oxidizer) else None), emissions=emissions))
    return rows
