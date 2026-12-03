"""Compare source emissions and independently matched exposure observations."""

from math import isclose, isfinite


MODES = {'relocate','wind','monitoring','exposure'}
PM = ('PM10','PM2.5','총먼지')
SAND = {'PM10':13.0,'PM2.5':1.3}
ACTIVITY_UNITS = {'tonne':'톤/년','hour':'시간/년'}
RATE_UNITS = {'tonne':'kg/톤','hour':'kg/시간'}
WIND_ACTIVITY_FIELDS = (('suspended','suspended_pct'),('catchup','catchup_pct'))
SPECS = {
    'activity':('연간 기준 연마 작업량','활동',1e9),
    'gross_factor':('방지 전 연마 먼지 발생계수','계수',1e7),
    'baseline_factor':('기존 관리 후 실외 배출계수','계수',1e7),
    'baseline_share':('기존 실외 방출분율','%',100),
    'capture':('옥내 집진 포집률','%',100),
    'filter':('집진기 입구 대비 제거율','%',100),
    'escape':('미포집 먼지의 실외 유출률','%',100),
    'exhaust':('집진기 통과 잔여분의 실외 배기율','%',100),
    'move_capex':('시설 이전비','원',1e13),
    'filter_capex':('집진기 보강비','원',1e13),
    'move_opex':('옥내화 연간 추가 운영비','원/년',1e13),
    'mask':('보호구 지급비','원',1e13),
    'suspended':('새로 중지할 기존 연마 작업량','활동',1e9),
    'catchup':('같은 해 재배치할 연마 작업량','활동',1e9),
    'suspended_pct':('연간 기준 작업량 중 추가 중지 비율','%',100),
    'catchup_pct':('중지한 작업량 중 같은 해 재배치 비율','%',100),
    'high_factor':('중지 구간의 실외 배출계수','계수',1e7),
    'low_factor':('재배치 구간의 실외 배출계수','계수',1e7),
    'wind_cost':('중지안 첫해 추가비용','원',1e13),
    'worker_before':('작업자 개인측정 기준 농도','µg/m³',1e9),
    'worker_after':('작업자 개인측정 대안 농도','µg/m³',1e9),
    'resident_before':('주민 지점 기준 농도','µg/m³',1e9),
    'resident_after':('주민 지점 대안 농도','µg/m³',1e9),
}


def _parties(fields):
    return {person: (fields[person+'_before']-fields[person+'_after']
                     if fields.get(person+'_matched') and not fields.get(person+'_moved')
                     and {person+'_before',person+'_after'}<=fields.keys() else None)
            for person in ('worker','resident')}


def _relocate(fields):
    activity = fields.get('activity')
    reference = SAND.get(fields.get('species')) if fields.get('sand') else None
    gross = fields.get('gross_factor',reference)
    base = fields.get('baseline_factor')
    if base is None and gross is not None and 'baseline_share' in fields:
        base = gross*fields['baseline_share']/100
    moving = {'capture','filter','escape','exhaust'}
    residual = None
    if moving<=fields.keys():
        c,e,l,x = (fields[key]/100 for key in ('capture','filter','escape','exhaust'))
        residual = (1-c)*l+c*(1-e)*x
    if gross is not None and base is not None and base>gross and not isclose(base,gross,rel_tol=1e-9):
        raise ValueError('기존 실외 배출계수가 방지 전 발생계수보다 큽니다. 같은 작업량과 먼지 입경 기준인지 확인해 주세요.')
    can_report = fields.get('species') and fields.get('basis') and activity is not None
    before = activity*base if can_report and base is not None else None
    after = activity*gross*residual if can_report and None not in (gross,residual) else None
    cut = before-after if None not in (before,after) else None
    costs = [fields.get(key) for key in ('move_capex','filter_capex','move_opex')]
    cost = sum(costs) if None not in costs else None
    condition = None
    if gross and base is not None and {'capture','escape','exhaust'}<=fields.keys():
        captured,escape,exhaust = (fields[key]/100 for key in ('capture','escape','exhaust'))
        uncollected = (1-captured)*escape
        through = captured*exhaust
        condition = 100*(1-(base/gross-uncollected)/through) if through>0 else None
    return dict(reference=reference,gross=gross,base_factor=base,residual=residual,before=before,after=after,cut=cut,cost=cost,
                filter_threshold=condition,unit_cost=cost/cut if cost is not None and cut is not None and cut>0 else None)


def wind_activity(fields):
    """Resolve each quantity on the same annual work and activity basis."""
    planned,resumed = (fields.get(key) for key in ('suspended','catchup'))
    annual = fields.get('activity')
    for absolute,share in WIND_ACTIVITY_FIELDS:
        if absolute in fields and share in fields:
            raise ValueError(SPECS[absolute][0]+'을 작업량 또는 비율 중 하나로 알려주세요.')
    if 'suspended_pct' in fields and annual is not None:
        planned = annual*(fields['suspended_pct']/100)
    if 'catchup_pct' in fields and planned is not None:
        resumed = planned*(fields['catchup_pct']/100)
    if planned==0 and 'suspended_pct' in fields and resumed is None:
        resumed = 0
    return planned,resumed


def _wind(fields,move):
    planned,resumed = wind_activity(fields)
    if planned is not None and 'activity' in fields and planned>fields['activity']:
        raise ValueError('중지 대상 작업량이 전체 기준 작업량보다 큽니다.')
    if None not in (planned,resumed) and resumed>planned:
        raise ValueError('같은 해 재배치 물량은 새로 중지하는 작업량 이하여야 합니다.')
    high = fields.get('high_factor',0 if planned==0 else None)
    low = fields.get('low_factor',0 if resumed==0 else None)
    cut = None
    if fields.get('extra_pause') and fields.get('species') and fields.get('basis') and None not in (planned,resumed,high,low):
        cut = planned*high-resumed*low
        if move['before'] is not None and planned*high>move['before'] and not isclose(planned*high,move['before'],rel_tol=1e-9):
            raise ValueError('중지 구간의 기준 배출이 연간 기준 배출보다 큽니다. 계수·작업량·입경을 확인해 주세요.')
    after = max(move['before']-cut,0) if None not in (move['before'],cut) else None
    cost = fields.get('wind_cost')
    return dict(cut=cut,after=after,high=high,low=low,unserved=planned-resumed if None not in (planned,resumed) else None,
                cost=cost,unit_cost=cost/cut if cost is not None and cut is not None and cut>0 else None)


def assess(fields):
    if fields.get('mode') not in MODES or fields.get('species') not in (None,*PM) or fields.get('basis') not in (None,*ACTIVITY_UNITS):
        raise ValueError('평가할 먼지 입경과 활동 단위를 확인해 주세요.')
    for key,(label,unit,limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=limit or unit.startswith('원') and int(value)!=value:
            raise ValueError(label+'의 값과 단위를 확인해 주세요.')
    if fields.get('sand') and fields.get('basis')=='hour':
        raise ValueError('EPA 모래 분사 계수는 연마재 톤 기준입니다. 시간 기준은 같은 단위의 현장 계수를 알려주세요.')
    if 'baseline_factor' in fields and 'baseline_share' in fields:
        raise ValueError('기존 실외 배출계수와 방출분율 중 하나를 사용해 주세요.')
    move = _relocate(fields)
    return dict(move=move,wind=_wind(fields,move),observed=_parties(fields))


def missing(fields,work):
    mode = fields['mode']
    if mode=='monitoring':
        return (), ''
    if mode=='exposure':
        for party,label in (('worker','작업자'),('resident','주민')):
            if work['observed'][party] is not None:
                continue
            if fields.get(party+'_moved'):
                locus = '같은 주민 지점' if party=='resident' else '같은 유사노출군과 채취방식'
                return (party+'_matched',),f'{label}의 이전 자료와 새 자료는 분리했습니다. {locus}으로 다시 측정한 전후 자료가 있나요?'
            if not fields.get(party+'_matched'):
                method = ('같은 유사노출군의 같은 입경·채취방법·평균시간의 개인측정 자료'
                          if party=='worker' else '같은 주민 지점에서 같은 입경·평균기간으로 측정한 자료')
                return (party+'_matched',),method+'인가요?'
            keys = tuple(party+'_'+side for side in ('before','after') if party+'_'+side not in fields)
            return keys,label+'의 기준과 대안 농도(µg/m³)를 알려주세요.'
        return (), ''
    if mode=='wind':
        if not fields.get('extra_pause'):
            return ('extra_pause',),'기존 기준에서 이미 쉬는 시간은 제외합니다. 현재 기준에서 하던 작업을 추가로 중지하는 시나리오인가요?'
        planned,resumed = wind_activity(fields)
        if 'suspended_pct' in fields and 'activity' not in fields:
            return ('activity',),'연간 기준 연마 작업량을 알려주세요. 중지 비율을 이 작업량에 적용합니다.'
        if ('suspended_pct' in fields or 'catchup_pct' in fields) and None in (planned,resumed):
            if planned is None:
                return ('suspended','suspended_pct'),'연간 연마 물량 중 추가로 멈출 작업량 또는 비율을 알려주세요.'
            return ('catchup','catchup_pct'),'같은 해 다시 할 작업량 또는 중지 물량 대비 비율을 알려주세요. 재배치가 없으면 0을 입력하세요.'
        keys = tuple(key for key,needed in (('species','species' not in fields),('suspended',planned is None),
                                           ('catchup',resumed is None)) if needed)
        if keys:
            return keys,'같은 해에 새로 중지할 작업량과 재배치량, 비교할 먼지 입경을 알려주세요. 재배치가 없으면 0을 입력하세요.'
        keys = tuple(key for key,value in (('high_factor',work['wind']['high']),('low_factor',work['wind']['low'])) if value is None)
        if keys:
            return keys,'중지 시간대와 재배치 시간대의 기존 관리 후 실외 배출계수를 작업량과 같은 단위로 알려주세요.'
        return (), ''
    if 'species' not in fields:
        return ('species',),'직접 PM10, PM2.5, 총먼지 중 어느 입경을 볼까요?'
    if 'activity' not in fields or work['move']['gross'] is None:
        keys = tuple(key for key in ('activity','gross_factor') if key not in fields and
                     (key!='gross_factor' or work['move']['gross'] is None))
        return keys,'같은 공법의 연간 연마 작업량과 방지 전 먼지 발생계수를 알려주세요. 공법에 따라 연마재 톤 또는 가동시간 기준을 씁니다.'
    if work['move']['before'] is None:
        return ('baseline_factor','baseline_share'),'기존 야외 집진·방진 조치 후의 실외 배출계수 또는 실외로 나온 비율을 알려주세요.'
    keys = tuple(key for key in ('capture','filter','escape','exhaust') if key not in fields)
    if keys:
        return keys,'옥내 집진 포집률, 필터 제거율, 미포집 먼지의 실외 유출률, 집진기를 지난 먼지의 실외 배기율을 확인해 주세요.'
    keys = tuple(key for key in ('move_capex','filter_capex','move_opex') if key not in fields)
    return keys, ('첫해 비용까지 비교하려면 시설 이전비·집진기 보강비·옥내화 연간 추가 운영비를 알려주세요.' if keys else '')
