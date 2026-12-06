"""Direct material use and costs for road treatment work."""

from math import isclose, isfinite


MATERIAL_INPUTS = {
    'spray_width_m': ('실제 살포 폭', 'm', 1000),
    'dose_l_m2': ('면적당 약품 사용량', 'L/m²', 100),
    'price_krw_l': ('약품 단가', '원/L', 1e9),
}
MATERIAL_FIELDS = frozenset({*MATERIAL_INPUTS, 'material_requested', 'distance_includes_material'})


def uses_material(fields):
    return bool(MATERIAL_FIELDS.intersection(fields) or
                any('area_m2_per_visit' in fields.get(role, {}) for role in 'AB'))


def material_inputs(fields):
    """Keep each known stage calculable while waiting for downstream values."""
    inputs = {key: fields[key] for key in MATERIAL_INPUTS if key in fields}
    for key, value in inputs.items():
        label, unit, maximum = MATERIAL_INPUTS[key]
        if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= maximum:
            raise ValueError(f'{label}을 {unit} 단위의 유효한 수치로 알려주세요.')
        if key == 'spray_width_m' and value == 0:
            raise ValueError('실제 살포 폭은 0보다 큰 값으로 알려주세요.')
    if 'distance_includes_material' in fields:
        if type(fields['distance_includes_material']) is not bool:
            raise ValueError('km당 작업비에 약품비가 포함되는지 확인해 주세요.')
        inputs['distance_includes_material'] = fields['distance_includes_material']
    return inputs


def applied_material(applied_km, visits, inputs, area_m2_per_visit=None):
    """Use the sprayed area on each pass, including repeated passes."""
    if area_m2_per_visit is not None:
        area = visits * area_m2_per_visit
    elif 'spray_width_m' in inputs:
        area = applied_km * 1000 * inputs['spray_width_m']
    else:
        return {}
    output = {'area_m2': area}
    if 'dose_l_m2' in inputs:
        litres = area * inputs['dose_l_m2']
        output['material_l'] = litres
        if 'price_krw_l' in inputs:
            output['material_cost_krw'] = litres * inputs['price_krw_l']
    return output


def included_costs(option, fields):
    """Return components eligible for a combined quoted total, or no total."""
    if option['distance_cost_krw'] is None or option['dispatch_cost_krw'] is None:
        return ()
    base = ('distance_cost_krw', 'dispatch_cost_krw')
    if not uses_material(fields):
        return base
    scope = fields.get('distance_includes_material')
    if scope is True and not inconsistent_included_cost(option, fields):
        return base
    if scope is False and 'material_cost_krw' in option:
        return (*base, 'material_cost_krw')
    return ()


def inconsistent_included_cost(option, fields):
    work = option['distance_cost_krw']
    material = option.get('material_cost_krw')
    return (fields.get('distance_includes_material') is True and work is not None and material is not None
            and material > work and not isclose(material, work, rel_tol=1e-9))
