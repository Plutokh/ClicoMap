"""Balance stack emissions across curtailed and replacement generation."""

from decimal import Decimal
from math import isfinite

from .power_dispatch import SPECIES


INTENT = 'power_replacement'
METER = '같은 시간대의 송전단 기준입니다'
REMAINDER = '나머지는 수요 절감으로 충당합니다'
KEEP_LOCAL = '이전 석탄 직접 감축량을 그대로 적용합니다'
INPUTS = {
    'replacement_mwh': ('감발 전력량','MWh',0,1e8),
    'replacement_mw': ('감발 출력','MW',0,1e5),
    'replacement_hours': ('감발 합계','시간',0,8784),
    'replacement_share': ('대체 발전 비율','%',0,100),
    **{f'local_{p}':(f'석탄 {p} 직접 감축','kg',-1e9,1e9) for p in SPECIES},
    **{f'factor_{p}':(f'대체 발전 {p} 배출계수','kg/MWh',0,1e4) for p in SPECIES},
}
ENERGY_FIELDS = ('replacement_mwh','replacement_mw','replacement_hours')


def _checked(fields,key):
    label,unit,low,high = INPUTS[key]
    value = fields.get(key)
    if key in fields and (type(value) not in (int,float) or not isfinite(value) or not low<=value<=high):
        raise ValueError(f'{label} 값과 단위({unit})를 확인해 주세요.')
    return value


def energy_mwh(fields):
    energy,power,hours = (_checked(fields,key) for key in ENERGY_FIELDS)
    if power is not None and hours is not None:
        derived = Decimal(str(power)) * Decimal(str(hours))
        if energy is not None and Decimal(str(energy))!=derived:
            raise ValueError('입력한 감발 전력량과 감발 출력 × 합계 시간이 다릅니다. 둘 중 하나를 확인해 주세요.')
        energy = float(derived)
        _checked({'replacement_mwh':energy},'replacement_mwh')
    return energy


def compare(fields, reference):
    for key in INPUTS.keys()-set(ENERGY_FIELDS):
        _checked(fields,key)
    energy = energy_mwh(fields)
    share = fields.get('replacement_share')
    if energy is None or share is None or not fields.get('replacement_meter'):
        return energy,None,None,[]
    energy = Decimal(str(energy))
    moved = energy * Decimal(str(share)) / 100
    uncovered = energy - moved if not fields.get('replacement_demand') else Decimal(0)
    rows = []
    for species in fields.get('dispatch_species',SPECIES):
        local = fields.get('local_'+species)
        if 'local_'+species in fields.get('replacement_local_recheck',()):
            local = None
        factor = fields.get('factor_'+species,reference.get('factors',{}).get(species))
        added = moved*Decimal(str(factor)) if moved and fields.get('replacement_fuel') and factor is not None else (Decimal(0) if not moved else None)
        net = Decimal(str(local))-added if local is not None and added is not None and not uncovered else None
        rows.append(dict(species=species,local_kg=local,factor=factor,added_kg=float(added) if added is not None else None,
                         net_kg=float(net) if net is not None else None,
                         proxy=f'factor_{species}' not in fields and species in reference.get('factors',{})))
    return float(energy),float(moved),float(uncovered),rows
