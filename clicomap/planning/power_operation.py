"""Compare a part-load operation with a complete outage and restart."""

from decimal import Decimal
from math import isfinite

from .power_dispatch import SPECIES


INTENT = 'power_operation'
SPECS = {
    'op_normal_mw': ('정상 평균출력','MW',5000),
    'op_cut_mw': ('감발 폭','MW',5000),
    'op_min_mw': ('최소 안정출력','MW',5000),
    'op_part_h': ('출력 제한 합계시간','시간',8784),
    'op_stop_h': ('정지 시간','시간',8784),
    **{f'op_{key}_{p}':(f'{label} {p} 배출',unit,maximum) for p in SPECIES for key,label,unit,maximum in (
        ('base','정상','kg/h',1e6),('part','저부하','kg/h',1e6),('restart','재가동 추가','kg',1e8))},
}


def assess(fields):
    for key,(label,unit,maximum) in SPECS.items():
        if key in fields and (type(fields[key]) not in (float,int) or not isfinite(fields[key]) or not 0<=fields[key]<=maximum):
            raise ValueError(f'{label}을 0~{maximum:g} {unit} 범위로 확인해 주세요.')
    value = {key:Decimal(str(fields[key])) for key in SPECS if key in fields}
    normal,cut,floor,part_h,stop_h = (value.get(key) for key in ('op_normal_mw','op_cut_mw','op_min_mw','op_part_h','op_stop_h'))
    if (normal is not None and normal==0) or (cut is not None and cut==0):
        raise ValueError('정상 평균출력과 감발 폭은 양의 MW로 지정해 주세요.')
    if normal is not None and floor is not None and floor>normal:
        raise ValueError('최소 안정출력이 정상 평균출력보다 높습니다. 같은 호기의 수치를 확인해 주세요.')
    part_mw = normal-cut if normal is not None and cut is not None else None
    feasible = (part_mw>0 and (floor is None or part_mw>=floor)) if part_mw is not None else None
    part = cut*part_h if feasible and part_h is not None else None
    stop = normal*stop_h if normal is not None and stop_h is not None else None
    matching = stop/cut if feasible and stop is not None else None
    rows = []

    def real(x):
        return float(x) if x is not None else None

    for p in fields.get('dispatch_species',SPECIES):
        baseline,low,restart = (value.get(f'op_{key}_{p}') for key in ('base','part','restart'))
        if stop_h==0 and restart:
            raise ValueError('정지 시간이 0이면 재가동 추가 배출도 0인지 확인해 주세요.')
        direct_part = (baseline-low)*part_h if part is not None and baseline is not None and low is not None else None
        direct_stop = baseline*stop_h-restart if stop is not None and baseline is not None and restart is not None else None
        rows.append(dict(species=p,part_kg=real(direct_part),stop_kg=real(direct_stop),
                         part_kg_mwh=real(direct_part/part) if part and direct_part is not None else None,
                         stop_kg_mwh=real(direct_stop/stop) if stop and direct_stop is not None else None))
    return dict(part_mwh=real(part),stop_mwh=real(stop),part_mw=real(part_mw),part_feasible=feasible,
                checked_floor=floor is not None,equal_hours=real(matching),rows=rows)
