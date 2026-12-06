"""Compare pump replacements using the same duty and separate outage eligibility."""

from math import isfinite

from clicomap.scenarios.backup_power import fuel_factor


ARMS = {'fixed': '고정식', 'mobile': '이동식'}
SPECIES = {'PM10': 'pm10_factor', 'PM2.5': 'pm25_factor', 'NOx': 'nox_factor', 'CO': 'co_factor', 'SOx': 'sox_factor'}
SPECS = {
    'used': ('기존 실사용 연료', 'L', 0, 1e8),
    'per_day': ('기존 일평균 사용량', 'L/일', 0, 1e6),
    'start': ('기초 재고', 'L', 0, 1e8),
    'in': ('장비 실제 입고량', 'L', 0, 1e8),
    'end': ('기말 재고', 'L', 0, 1e8),
    'out': ('이관·누출 등 비운전 반출', 'L', 0, 1e8),
    'factor': ('기존 배출계수', 'g/L', 0, 1e4),
    'hp': ('기존 엔진 정격', 'hp', .01, 100000),
    'new_used': ('교체 후 실사용·계획 연료', 'L', 0, 1e8),
    'new_factor': ('교체 후 배출계수', 'g/L', 0, 1e4),
    'eligible': ('교체안 정전 중 가동 확인', '대', 0, 1000),
    'cost': ('평가기간 추가 사업비', '원', 0, 1e13),
}
COMMON = {
    'days': ('공통 평가기간', '일', 1, 3660),
    'reserve': ('정전 중 필요한 수', '대', 1, 1000),
    'purchased': ('시설 전체 계약·구매량', 'L', 0, 1e9),
    'flow': ('요구 유량', 'm³/h', .01, 1e6),
    'head': ('전양정', 'm', .01, 10000),
    'eff': ('펌프·전동기 종합효율', '%', .01, 100),
    'density': ('유체 밀도', 'kg/m³', 500, 2500),
    'hours': ('전기펌프 운전시간', 'h', 0, 24*3660),
}
SAME_DUTY = '두 대안 모두 같은 배수 서비스를 유지'
ELIGIBLE = '두 대안의 정전 가동 대수는 유량·양정·기동시간·지속시간을 모두 충족하는 장비만 집계'
FRESH = '물과 비슷한 밀도 1,000kg/m³ 참고값 적용'
ZERO = '현장 연소 없는 전동식으로 교체'
AP42 = '후처리 없는 산업용 경유 엔진에 AP-42 §3.3 적용'
CITY = dict(title='진주시의회 2026 행정사무감사 · 진주공공하수처리시설',
            url='https://www.jinjucl.com/viewer/minutes.do?mem_sch=06140&schwrd=&uid=12249')
STATS = dict(title='한국환경공단 공공하수처리시설 현황',
             url='https://www.data.go.kr/data/3073222/fileData.do?recommendDataYn=Y')
DESIGN = dict(title='기후에너지환경부 하수도설계기준',
              url='https://www.law.go.kr/admRulLsInfoP.do?admRulId=2106828&efYd=0')
DOE = dict(title='미국 에너지부 펌프 시스템 안내 · Tip Sheets 2, 4',
           url='https://www.energy.gov/cmei/ito/pump-systems')
EPA = dict(title='미국 EPA AP-42 §3.3 표 3.3-1 · 무후처리 산업용 엔진',
           url='https://www.epa.gov/system/files/documents/2025-04/c03s03_april2025.pdf')
HEAT_VALUE = dict(title='에너지법 시행규칙 · 국내 경유 총발열량',
                  url='https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=156772313')


def _usage(spec, days):
    if 'used' in spec:
        return dict(value=spec['used'], basis='운전기록 입력', operands=[spec['used']])
    if {'start', 'in', 'end', 'out'} <= spec.keys():
        operands = [spec[key] for key in ('start', 'in', 'end', 'out')]
        start, received, end, loss = operands
        use = start + received - end - loss
        if use < 0:
            raise ValueError('장비 입고·기초 재고 합계가 기말 재고와 비운전 반출보다 적습니다.')
        return dict(value=use, basis='장비별 재고 수지', operands=operands)
    if days is not None and 'per_day' in spec:
        return dict(value=days*spec['per_day'], basis='해당 평가기간의 일평균 사용 가정', operands=[days,spec['per_day']])
    return None


def _arm(spec, days, species):
    used = _usage(spec,days)
    rate = spec.get('factor')
    reference = None
    if rate is None and species in ('PM10','NOx','CO') and spec.get('ap42') and 0 < spec.get('hp',0) <= 600:
        reference = fuel_factor(dict(ap42=True,diesel=True,uncontrolled=True,engine_hp=spec['hp'],pollutant=species))
        rate = reference['g_per_l']
    base = used['value']*rate/1000 if used is not None and rate is not None else None
    after = 0 if spec.get('electric') else None
    if after is None and {'new_used','new_factor'} <= spec.keys():
        after = spec['new_used']*spec['new_factor']/1000
    return dict(used=used,rate=rate,reference=reference,base=base,after=after,
                saved=base-after if base is not None and after is not None else None)


def _power(fields):
    density = fields.get('density',1000 if fields.get('fresh_water') else None)
    if density is None or not {'flow','head'} <= fields.keys():
        return None
    fluid = density*9.80665*fields['flow']*fields['head']/3_600_000
    electrical = fluid/(fields['eff']/100) if 'eff' in fields else None
    energy = electrical*fields['hours'] if electrical is not None and 'hours' in fields else None
    return dict(density=density,fluid=fluid,electrical=electrical,energy=energy)


def assess(fields):
    for key,value in fields.items():
        arm,_,field = key.partition('_')
        spec = COMMON.get(key) or (SPECS.get(field) if arm in ARMS else None)
        if spec:
            label,unit,low,high = spec
            if (type(value) not in (float,int) or not isfinite(value) or not low <= value <= high or
                    (unit in ('대','일') and value != int(value))):
                raise ValueError(f'{label}의 범위와 단위({unit})를 확인해 주세요.')
    days = fields.get('days')
    species = fields.get('species')
    if species is not None and species not in SPECIES:
        raise ValueError('장비별 계수와 비교에 같은 배출물질을 선택해 주세요.')
    if days is not None and fields.get('hours',0)>24*days:
        raise ValueError('전기펌프 한 대의 운전시간이 평가기간 전체를 초과합니다.')
    rows = {}
    for arm in ARMS:
        spec = {key[len(arm)+1:]:value for key,value in fields.items() if key.startswith(arm+'_')}
        if spec.get('electric') and (spec.get('new_used',0) or spec.get('new_factor',0)):
            raise ValueError('전동식으로 교체한 안의 현장 연료 사용 여부를 먼저 확인해 주세요.')
        row = _arm(spec,days,species)
        # These are counts for whole alternatives, qualified at the same peak duty.
        available = spec.get('eligible') if fields.get('criteria_met') else None
        reserve = fields.get('reserve')
        eligible = available >= reserve if reserve is not None and available is not None else None
        rows[arm] = dict(row,available=available,eligible=eligible)

    comparable = fields.get('same_duty') and fields.get('period') and species
    ready = comparable and all(row['saved'] is not None for row in rows.values())
    constrained = 'reserve' in fields
    allowed = [key for key,row in rows.items() if row['eligible'] is True] if constrained else list(ARMS)
    checked = not constrained or all(row['eligible'] is not None for row in rows.values())
    winners = []
    if ready and checked and allowed:
        most = max(rows[key]['saved'] for key in allowed)
        if most>0:
            winners = [key for key in allowed if rows[key]['saved']==most]
    costs = {key: fields[key+'_cost']/row['saved'] for key,row in rows.items()
             if ready and key in allowed and row['saved']>0 and key+'_cost' in fields}
    return dict(rows=rows,winners=winners,comparable=bool(comparable),rank_ready=bool(ready and checked),
                allowed=allowed,costs=costs,power=_power(fields))
