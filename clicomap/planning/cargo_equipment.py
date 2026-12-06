"""Compare equipment interventions on a matched terminal inventory and cost boundary."""

from math import isclose, isfinite


ACTS = {'fork':'지게차 전동화','idle':'야드트랙터 공회전 단속'}
MODES = {'compare','workload','fuel','intensity','grant'}
SPECIES = ('NOx','PM2.5','PM10','CO','VOC','CO₂')
LOAD_REFERENCE = 0.59
FORK_DAILY = {'8K':7.5,'36K':12.2}
GRANT_CAP = 150_000_000
GRANT_SHARE = 0.5
NOTICES = {
    2025: (
        ('2025-09-18','2025-10-02','제2025-212호',
         'https://www.busanpa.com/board/view.bpa?boardId=BBS_0000011&dataSid=34184&menuCd=DOM_000000102006001001'),
        ('2025-11-17','2025-12-05','제2025-248호',
         'https://www.busanpa.com/board/view.do?boardId=BBS_0000011&dataSid=34431&menuCd=DOM_000000102006001001'),
    ),
    2026: (
        ('2026-06-24','2026-07-14','제2026-135호',
         'https://www.busanpa.com/board/view.bpa?boardId=BBS_0000011&dataSid=36469&menuCd=DOM_000000102006001001'),
        ('2026-07-16','2026-07-22','제2026-163호',
         'https://www.busanpa.com/board/view.bpa?boardId=BBS_0000011&dataSid=36577&menuCd=DOM_000000102006001001'),
        ('2026-11-02','2026-11-16','제2026-216호',
         'https://www.busanpa.com/board/view.bpa?boardId=BBS_0000011&dataSid=36997&menuCd=DOM_000000102006001001'),
    ),
}
SPECS = {
    'fork_count':('지게차 보유','대',100_000),
    'yard_count':('야드트랙터 보유','대',100_000),
    'budget':('첫해 공공예산','원',1e13),
    'fork_cost':('전동화 첫해 공공지출','원',1e13),
    'idle_cost':('단속 첫해 공공지출','원',1e13),
    'fork_fuel':('대상 지게차 연간 연료','L/년',1e12),
    'fork_fuel_factor':('지게차 연료 배출계수','g/L',1e6),
    'fork_hours':('대상 지게차 연간 합산 가동','시간/년',1e9),
    'fork_kw':('기존 지게차 대당 정격출력','kW',2_000),
    'fork_load':('기존 지게차 평균 부하율','%',100),
    'fork_shaft_factor':('지게차 축일 배출계수','g/kWh축',1e6),
    'idle_hours':('단속 대상 트랙터 연간 합산 공회전','시간/년',1e9),
    'idle_cut':('공회전 시간 감축률','%',100),
    'idle_factor':('트랙터 공회전 배출계수','g/시간',1e6),
    'charger_after':('하역 감소 후 대상 지게차 연간 충전기 계량','kWh/년',1e12),
    'charger_kwh':('대상 지게차 연간 충전기 계량','kWh/년',1e12),
    'fork_days':('대상 지게차 연간 합산 작업일','대·일/년',1e8),
    'charge_eff':('충전기 입력 대비 배터리 유효효율','%',100),
    'tariff':('전력량 요금 단가','원/kWh',1e6),
    'grid':('소비단 전력 배출계수','g/kWh',1e6),
    'work_cut':('야간 하역량 감소율','%',100),
    'fuel_cut':('하역 감소 시 지게차 연료 감소율','%',100),
    'charge_cut':('하역 감소 시 지게차 충전량 감소율','%',100),
    'cargo_tons':('해당 하역량','톤/년',1e12),
    'terminal_base':('같은 물동량의 부두 기준 직접배출','kg/년',1e12),
    'stock_open':('기초 연료 재고','L',1e12),
    'purchases':('기간 내 연료 구매량','L',1e12),
    'stock_close':('기말 연료 재고','L',1e12),
    'fuel_log':('같은 범위 장비 일지 사용량','L',1e12),
    'grant_year':('공고 연도','년',2100),
    'grant_qty':('전기 야드트랙터 도입','대',100_000),
    'grant_unit':('전기 야드트랙터 대당 도입비','원',1e11),
    'charger_cost':('민간 충전설비 총비용','원',1e13),
}
INTEGERS = frozenset({'fork_count','yard_count','grant_qty','grant_year',
                      *(key for key,(_,unit,_) in SPECS.items() if unit=='원')})
MASS_FIELDS = frozenset({'fork_fuel_factor','fork_shaft_factor','idle_factor','grid','terminal_base'})
WORKLOAD_INPUTS = ('charger_after','fuel_cut','charge_cut')


def _product_kg(activity,factor):
    return None if None in (activity,factor) else activity*factor/1000


def notice_for(fields,today):
    if not fields.get('busan_port'):
        return None
    return next((note for note in reversed(NOTICES.get(fields.get('grant_year'),())) if note[0]<=today),None)


def _grant(fields,today):
    notice = notice_for(fields,today)
    units,price = fields.get('grant_qty'),fields.get('grant_unit')
    private_charger = fields.get('charger_cost')
    unit_grant = min(price//2, GRANT_CAP) if notice and price is not None else None
    total = units*price if None not in (units,price) else None
    public = units*unit_grant if None not in (units,unit_grant) else None
    private = total-public if public is not None else None
    return dict(unit_public=unit_grant,public=public,private=private,
                private_with_charger=private+private_charger if None not in (private,private_charger) else None)


def _fuel(fields):
    begin,buy,end,log = (fields.get(key) for key in ('stock_open','purchases','stock_close','fuel_log'))
    total = begin+buy-end if None not in (begin,buy,end) else None
    if total is not None and total<0:
        raise ValueError('기말 재고가 기초 재고와 구매량의 합보다 큽니다. 재고 이동과 집계 범위를 확인해 주세요.')
    if not fields.get('closed_fuel_book'):
        total = None
    return dict(used=total,gap=total-log if None not in (total,log) else None)


def _compare(fields,fork,idle):
    costs = {'fork':fields.get('fork_cost'),'idle':fields.get('idle_cost')}
    reductions = {'fork':fork,'idle':idle}
    plans = []
    for actions in ((),('fork',),('idle',),('fork','idle')):
        impacts = [reductions[key] for key in actions]
        amounts = [costs[key] for key in actions]
        amount = sum(amounts) if None not in amounts else None
        balance = fields['budget']-amount if 'budget' in fields and amount is not None else None
        value = sum(impacts) if None not in impacts else None
        plans.append(dict(actions=list(actions),cost=amount,balance=balance,kg=value))
    if any(row['balance'] is None for row in plans):
        return plans,None
    available = [row for row in plans if row['balance']>=0]
    if any(row['kg'] is None for row in available):
        return plans,None
    best = max(row['kg'] for row in available)
    best_rows = [row for row in available if isclose(row['kg'],best,rel_tol=1e-12,abs_tol=1e-9)]
    return plans,[row['actions'] for row in best_rows if row['cost']==min(item['cost'] for item in best_rows)]


def workload_adjustments(fields):
    if 'work_cut' not in fields:
        return 0,0,None
    default = fields['work_cut'] if fields.get('scale_with_cargo') else None
    return fields.get('fuel_cut',default), fields.get('charge_cut',default), fields.get('charger_after')


def assess(fields,today):
    if fields['mode'] not in MODES or fields.get('species') not in (None,*SPECIES):
        raise ValueError('평가 항목과 배출 물질을 확인해 주세요.')
    if fields.get('daily_proxy') not in (None,*FORK_DAILY):
        raise ValueError('충전량 환산에 적용할 지게차 참고 조건을 확인해 주세요.')
    for key,(label,_,maximum) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=maximum
                or key in INTEGERS and int(value)!=value
                or key in ('charge_eff','cargo_tons','grant_unit','grant_qty') and value==0):
            raise ValueError(label+'의 값과 단위를 확인해 주세요.')
    if fields['mode']=='grant':
        return _grant(fields,today)
    if fields['mode']=='fuel':
        return _fuel(fields)
    if {'charger_after','charge_cut'}<=fields.keys():
        raise ValueError('감소 후 충전기 계량값과 충전량 감소율 중 이번 계산에 적용할 값을 골라 주세요.')

    work_ratio = 1-fields['work_cut']/100 if fields.get('scale_with_cargo') and 'work_cut' in fields else 1.0
    load = fields['fork_load']/100 if 'fork_load' in fields else LOAD_REFERENCE if fields.get('load_proxy') else None
    kw,hours = (fields.get(key) for key in ('fork_kw','fork_hours'))
    shaft = kw*hours*load if None not in (kw,hours,load) else None
    if 'species' not in fields:
        fork_direct = None
    elif 'fork_fuel_factor' in fields:
        fork_direct = _product_kg(fields.get('fork_fuel'),fields['fork_fuel_factor'])
    else:
        fork_direct = _product_kg(shaft,fields.get('fork_shaft_factor'))
    hours,cut = (fields.get(key) for key in ('idle_hours','idle_cut'))
    removed = hours*cut/100 if None not in (hours,cut) else None
    idle = _product_kg(removed,fields.get('idle_factor')) if 'species' in fields else None
    proxy = FORK_DAILY.get(fields.get('daily_proxy'))
    energy = fields.get('charger_kwh')
    if energy is None and proxy is not None and {'fork_days','charge_eff'}<=fields.keys():
        energy = (proxy*fields['fork_days'])/(fields['charge_eff']/100)
    base_energy,base_direct = energy,fork_direct
    fuel_cut, charge_cut, after_charge = workload_adjustments(fields)
    pending_ratio = fuel_cut is None or charge_cut is None and after_charge is None
    energy = after_charge if after_charge is not None else (
        energy*(1-charge_cut/100) if None not in (energy,charge_cut) else None)
    if 'work_cut' in fields and 'fuel_cut' in fields and 'fork_fuel_factor' not in fields:
        fork_direct = None
    fork_direct = fork_direct*(1-fuel_cut/100) if None not in (fork_direct,fuel_cut) else None
    supply = _product_kg(energy,fields.get('grid')) if 'species' in fields else None
    net = fork_direct-supply if None not in (fork_direct,supply) else None
    fork = net if fields.get('net') else fork_direct
    tariff = fields.get('tariff')
    bill = energy*tariff if None not in (energy,tariff) else None
    total = fork_direct+idle if None not in (fork_direct,idle) else None
    plans,best = _compare(fields,fork,idle)
    tonnes = fields.get('cargo_tons')
    base_mass = fields.get('terminal_base')
    if 'work_cut' in fields and 'terminal_base' in fields:
        if fields['mode']=='intensity':
            raise ValueError('물동량이 바뀐 부두 전체는 새 기준 원장이 필요합니다. 물동량 민감도와 전체 배출 검토를 따로 계산해 주세요.')
        base_mass = None
    if None not in (total,base_mass) and total>base_mass and not isclose(total,base_mass,abs_tol=1e-9):
        raise ValueError('두 정책의 직접 감축이 부두 기준 배출보다 큽니다. 배출물질과 장비·부두 범위를 확인해 주세요.')
    after = max(base_mass-total,0) if None not in (total,base_mass) else None
    return dict(load=load,shaft=shaft,removed=removed,proxy=proxy,base_energy=base_energy,base_direct=base_direct,
                energy=energy,direct=fork_direct,net=net,supply=supply,idle=idle,total=total,bill=bill,
                intensity=(total*1000/tonnes if None not in (total,tonnes) else None),
                after=after,plans=plans,best=best,ratio=work_ratio,pending_ratio=pending_ratio)


def missing(fields,work,today):
    mode = fields['mode']
    if mode=='grant':
        if not fields.get('busan_port'):
            return ('busan_port',),'이 공고는 부산항 항만구역의 국산 전기 야드트랙터 사업입니다. 적용 항만을 확인해 주세요.'
        if notice_for(fields,today) is None:
            if fields.get('grant_year') in NOTICES:
                return (), '평가 시점까지 확인된 해당 연도의 공고가 없습니다. 공고 발표 시점부터 다시 조회할 수 있습니다.'
            return ('grant_year',),'부산항 2025년 또는 2026년 모집 공고 중 어느 연도를 볼까요?'
        keys = tuple(key for key in ('grant_qty','grant_unit') if key not in fields)
        return keys, ('도입할 국산 전기 야드트랙터의 대수와 장비 대당 도입비를 알려주세요.' if keys else '')
    if mode=='fuel':
        if not fields.get('closed_fuel_book'):
            return ('closed_fuel_book',),'같은 기간·장비 범위에서 반출입과 타 장비 주유가 없는 별도 연료 원장인가요?'
        keys = tuple(key for key in ('stock_open','purchases','stock_close','fuel_log') if key not in fields)
        return keys, ('같은 기간의 기초 재고·구매량·기말 재고와 장비 일지 사용량을 L로 알려주세요.' if keys else '')
    if mode=='workload':
        if 'work_cut' not in fields:
            return ('work_cut',),'하역량이 몇 % 줄어드는 경우인지 알려주세요.'
        if work['pending_ratio']:
            if not any(key in fields for key in WORKLOAD_INPUTS):
                return ('scale_with_cargo',),'지게차의 연료와 충전량 중 물동량에 비례하는 항목만 비교합니다. 두 입력량이 모두 물동량과 비례하는 시나리오인가요?'
            fuel_cut, charge_cut, after_charge = workload_adjustments(fields)
            if fuel_cut is None:
                return ('fuel_cut',),'하역량이 줄었을 때 경유 지게차의 연료 사용량은 몇 % 줄어드나요? 그대로라면 0%를 입력해 주세요.'
            if charge_cut is None and after_charge is None:
                return ('charge_cut',),'지게차 충전량 감소율(%) 또는 감소 후 연간 충전기 계량값(kWh/년)을 알려주세요.'
        if work['energy'] is None:
            return _energy_missing(fields)
        if work['bill'] is None:
            return ('tariff',),'전력량 요금 단가(원/kWh)를 알려주세요. 기본료는 별도입니다.'
        if work['direct'] is None:
            return _fork_missing(fields)
        if fields.get('net') and fields.get('workload_net') and 'grid' not in fields:
            return ('grid',),'같은 물질의 소비단 전력 배출계수(g/kWh 또는 kg/MWh)를 알려주세요.'
        return (), ''
    if mode=='compare':
        if 'budget' not in fields:
            return ('budget',),'첫해 공공예산 한도를 알려주세요. 두 사업의 도입비와 1년 공공 운영비를 같은 기준으로 비교합니다.'
        keys = tuple(key for key in ('fork_cost','idle_cost') if key not in fields)
        if keys:
            return keys,'각 사업의 첫해 공공지출(도입비와 1년 공공 운영비 합계)을 알려주세요.'
        if work['best']==[[]] and all(row['balance']<0 for row in work['plans'][1:]):
            return (), ''
    if work['pending_ratio']:
        return ('scale_with_cargo',),'대상 지게차의 연료·충전량을 하역량에 비례해 조정하는 조건인가요?'
    interested = {key for row in work['plans'] if row['balance'] is None or row['balance']>=0 for key in row['actions']}
    if mode=='intensity' or 'fork' in interested:
        if work['direct'] is None:
            return _fork_missing(fields)
        if fields.get('net') and mode=='compare':
            if work['energy'] is None:
                return _energy_missing(fields)
            if 'grid' not in fields:
                return ('grid',),'같은 물질의 소비단 전력 배출계수(g/kWh)를 알려주세요.'
    if (mode=='intensity' or 'idle' in interested) and work['idle'] is None:
        keys = tuple(key for key in ('idle_hours','idle_cut','species','idle_factor') if key not in fields)
        return keys,'단속 대상 장비의 연간 공회전 합계, 줄일 비율, 같은 물질의 공회전 배출계수(g/시간)를 알려주세요.'
    if mode=='intensity':
        keys = tuple(key for key in ('cargo_tons','terminal_base') if key not in fields)
        return keys, ('같은 부두·기간의 하역량(톤/년)과 부두 전체의 기준 직접배출(kg/년)을 알려주세요.' if keys else '')
    return (), ''


def _fork_missing(fields):
    if 'work_cut' in fields and 'fuel_cut' in fields and 'fork_fuel_factor' not in fields:
        keys = tuple(key for key in ('species','fork_fuel','fork_fuel_factor') if key not in fields)
        return keys,'연료 감소율을 반영하려면 대상 경유 지게차의 기준 연료 합계와 같은 물질의 연료 기준 계수(g/L)를 알려주세요.'
    if fields.get('load_proxy') or {'fork_hours','fork_kw','fork_shaft_factor'}&fields.keys():
        keys = tuple(key for key in ('species','fork_hours','fork_kw','fork_load','fork_shaft_factor')
                     if key not in fields and not (key=='fork_load' and fields.get('load_proxy')))
        return keys,'대상 지게차 가동 합계, 기존 장비 출력·평균 부하율과 물질별 축일 계수를 확인해 주세요.'
    keys = tuple(key for key in ('species','fork_fuel','fork_fuel_factor') if key not in fields)
    return keys,'전동화할 기존 지게차의 연간 연료 합계와 물질별 배출계수(g/L)를 알려주세요. 정격출력·가동시간 기준으로도 계산할 수 있습니다.'


def _energy_missing(fields):
    if 'daily_proxy' in fields:
        keys = tuple(key for key in ('fork_days','charge_eff') if key not in fields)
        return keys,'전동화할 지게차의 연간 합산 작업일(대·일/년)과 충전 효율을 알려주세요.'
    return ('charger_kwh',),'같은 작업을 하는 전기 지게차의 연간 충전기 입력 계량값을 알려주세요. 장비와 작업이 유사하면 롱비치 실증 참고값을 선택할 수 있습니다.'
