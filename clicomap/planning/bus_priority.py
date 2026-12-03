"""Roadside tailpipe estimates for matched bus-priority scenarios."""

from functools import lru_cache
from hashlib import sha256
import json
from math import fsum, isclose, isfinite
from pathlib import Path

from .vehicle_cohorts import deterioration, weighted_factor


PHASES = {'before':'시행 전','after':'시행 후'}
FLEET = {'diesel':'대형 경유 버스','electric':'전기 버스'}
FIELDS = {
    'place':('사업 지역',''), 'segment':('대상 노선·구간',''), 'period':('전후 공통 비교 기간',''),
    'model_month':('대형 경유 버스 제작연월',''), 'inventory_year':('열화 평가연도','년'),
    'car_count':('영향을 받은 승용차 통행','건'),
    'car_idle_seconds':('승용차 1대당 추가 엔진 가동 공회전','초/대'),
    'car_idle_factor':('승용차 NOx 공회전 배출계수','g/h'),
    **{f'{phase}_{key}':(f'{label} {name}',unit) for phase,label in PHASES.items()
       for key,(name,unit) in {'diesel':('경유 버스 VKT','km'),'electric':('전기 버스 VKT','km'),
                               'speed':('경유 버스 평균속도','km/h'),'bins':('경유 버스 속도별 VKT 비중',''),
                               'factor':('경유 버스 NOx 배출계수','g/km')}.items()},
}


@lru_cache(maxsize=1)
def reviewed_factors():
    root=Path(__file__).resolve().parents[2]/'data/road_expansion/2026-10-22'
    expected=json.loads((root/'audit.json').read_text(encoding='utf-8'))['outputs']['reviewed_factors.json']
    raw=(root/'reviewed_factors.json').read_bytes()
    if sha256(raw).hexdigest()!=expected:
        raise ValueError('검토한 도로 배출계수의 자료 지문을 다시 확인해 주세요.')
    return [row for row in json.loads(raw)['factors'] if (row['vehicle_type'],row['fuel'],row['pollutant'])==('bus_large','diesel','NOx')]


def number(value):
    if value==0:
        return '0'
    return f'{value:,.6f}'.rstrip('0').rstrip('.') if abs(value)>=.000001 else f'{value:.6g}'


def validate_value(key,value):
    low,high = (5,120) if key.endswith('_speed') else (1900,2100) if key=='inventory_year' else (0,1e13)
    if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high:
        raise ValueError(f'{FIELDS[key][0]} 값을 {low:g}~{high:g} {FIELDS[key][1]} 범위에서 확인해 주세요.')
    if key in ('car_count','inventory_year') and int(value)!=value:
        raise ValueError(FIELDS[key][0]+'은 정수로 알려주세요.')


def _record(label,value,unit,expression):
    return dict(label=label,value=value,unit=unit,expression=f'{expression} = {number(value)} {unit}')


def _bus_phase(fields,phase):
    label=PHASES[phase]
    part={key:fields.get(f'{phase}_{key}') for key in ('diesel','electric','speed','bins','factor')}
    km,ev,speed,bins,rate=part.values()
    if km is None:
        return dict(missing=[phase+'_diesel'])
    if km==0:
        return dict(km=0,electric=ev,kg=0,ef=0,expression='0 (경유 VKT 없음)',missing=[],factor_rows=[],basis='경유 주행 0km')
    if rate is not None:
        return dict(km=km,electric=ev,kg=km*rate/1000,ef=rate,expression=f'{number(km)} × {number(rate)} ÷ 1,000',
                    missing=[],factor_rows=[],basis='사용자 제시 같은 범위 유효 계수')
    if bins is None and speed is None:
        return dict(missing=[phase+'_speed'])
    missing = [key for key in ('model_month','inventory_year') if key not in fields]
    if missing:
        return dict(missing=missing)
    model=fields['model_month']
    year=fields['inventory_year']
    known=[row for row in reviewed_factors() if row['model_start']<=model<=row['model_end']]
    if not known:
        return dict(missing=[phase+'_factor'],unsupported_month=model)
    cohort=dict(id=label+' 대형 경유 버스',vehicle_type='bus_large',fuel='diesel',model_month=model,ambient_temperature_c=None)
    working=bins if bins is not None else [dict(speed_kmh=speed,vkt_share=1)]
    weighted,used=weighted_factor(cohort,known,'NOx',working)
    df=deterioration('bus_large','diesel',model,year,'NOx')
    mean=fsum(row['speed_kmh']*row['vkt_share'] for row in working)
    mean_factor=weighted_factor(cohort,known,'NOx',[dict(speed_kmh=mean,vkt_share=1)])[0] if bins is not None else weighted
    ef=df*weighted
    formula=used[0]['formula']
    if bins is None:
        expanded=f"{number(formula['a'])} × {number(speed)}^{number(formula['b'])}" if formula['kind']=='power' else number(weighted)
    elif len(working)<=3 and formula['kind']=='power' and all(row['formula']==formula for row in used):
        terms=' + '.join(f"{number(part['vkt_share']*100)}% × {number(part['speed_kmh'])}^{number(formula['b'])}"
                         for part in working if part['vkt_share'])
        expanded=f"{number(formula['a'])} × [{terms}]"
    else:
        expanded=number(weighted)
    return dict(km=km,electric=ev,kg=km*ef/1000,ef=ef,expression=f'{number(km)} × ({expanded}) × {number(df)} ÷ 1,000',
                curve=number(weighted),df=df,mean=mean,mean_kg=km*mean_factor*df/1000,bins=working,
                factor_rows=[{key:row[key] for key in ('id','source_page','source_sha256','source_url','formula')} for row in used],
                basis='속도대별 주행거리 가중' if bins is not None else '구간 평균속도 단일 입력',missing=[])


def _passenger_idle(fields):
    required=['car_count','car_idle_seconds','car_idle_factor']
    if fields.get('car_count')==0 or fields.get('car_idle_seconds')==0:
        name='승용차 영향 통행 0건' if fields.get('car_count')==0 else '대당 추가 엔진 공회전 0초'
        return dict(missing=[],idle=_record('승용차 추가 공회전 NOx',0,'kg',name))
    if missing:=[key for key in required if key not in fields]:
        return dict(missing=missing)
    count,seconds,factor=(fields[key] for key in required)
    return dict(missing=[],idle=_record('승용차 추가 공회전 NOx',count*seconds*factor/3_600_000,'kg',
                                       f'{number(count)} × {number(seconds)} ÷ 3,600 × {number(factor)} ÷ 1,000'))


def calculate(fields):
    for key in FIELDS:
        if key in fields and type(fields[key]) in (int,float):
            validate_value(key,fields[key])
    scope_missing=[key for key in ('place','segment','period') if not fields.get(key)]
    if scope_missing:
        return dict(phases={},metrics=[],missing=scope_missing)
    phases={phase:_bus_phase(fields,phase) for phase in PHASES}
    missing = list(dict.fromkeys(key for part in phases.values() for key in part['missing']))
    if fields.get('mixed'):
        missing.extend(phase+'_electric' for phase in PHASES if phase+'_electric' not in fields)
    metrics=[]
    for phase,row in phases.items():
        if 'kg' in row:
            metrics.append(_record(PHASES[phase]+' 경유 버스 NOx',row['kg'],'kg',row['expression']))
    both=all('kg' in row for row in phases.values())
    if both:
        before,after=(phases[name]['kg'] for name in PHASES)
        reduction=before-after
        metrics.append(_record('경유 버스 NOx 감축',reduction,'kg',f'{number(before)} − {number(after)}'))
    if fields.get('car_scope'):
        result=_passenger_idle(fields)
        missing.extend(result['missing'])
        if row:=result.get('idle'):
            metrics.append(row)
            if both:
                metrics.append(_record('버스·승용차 공회전 반영 순감축',reduction-row['value'],'kg',
                                       f"{number(reduction)} − {number(row['value'])}"))
    return dict(phases=phases,metrics=metrics,missing=missing)
