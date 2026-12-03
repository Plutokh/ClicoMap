"""Separate school-front staffing, exhaust exposure inputs, and safety observations."""
from math import isfinite


CODE = '30170'
HISTORY = '대전 서구 2024년 안전신문고 횡단보도 신고 처리 기록 보기'
MATCHED = '시행 전후 같은 학교·요일·시간대·관찰 기준을 사용했습니다'
FLEET_BASIS = '통행 대수와 내연기관 차량당 공회전 감소 시간을 같게 가정합니다'
WAGE_RATES = {2026:12050,2027:12630}
WAGE_CHOICES = {year:f'대전 서구 {year}년 생활임금으로 기본급 추정' for year in WAGE_RATES}
CHOICES = {'history':HISTORY,'matched':MATCHED,'fleet_basis':FLEET_BASIS}
ARMS = {'rush':'등교 집중안','all_day':'종일 계도안'}
SPECS = {
    'crew_cap':('동시 배치 가능 팀','팀',100),
    'staff_hours':('팀당 하루 근무 가능 시간','시간/일',24),
    'days':('시행일수','일',3660),
    'fixed':('공통 준비비','원',1e14),
    'hourly_cost':('팀당 시간당 비용','원/팀·시간',1e10),
    'team_size':('팀당 인원','명',100),
    **{f'{arm}_{key}':(label+' '+name,unit,max_value) for arm,label in ARMS.items()
       for key,name,unit,max_value in (
           ('teams','배치 팀 수','팀',100), ('hours','하루 배치시간','시간/일',24),
           ('idle','하루 공회전 감소','분/일',1e7))},
    'base_ev':('기준 전기차 비중','%',100), 'new_ev':('변경 전기차 비중','%',100),
    'arrivals':('하루 통행대수','대/일',1e6),
    'saved_per_car':('내연기관 차량당 공회전 감소','분/대',1440),
    'nox':('내연기관 공회전 NOx 계수','g/시간',1e7),
    **{f'{side}_{key}':(f'시행 {period} {name}',unit,1e8) for side,period in (('before','전'),('after','후'))
       for key,name,unit in (
           ('tickets','단속 건수','건'),('vehicles','관찰 차량','대'),('idle','실제 공회전','분'),
           ('crossings','어린이 횡단','회'),('blocked','횡단 방해','건'))},
}
KEYS = {
    'plan':tuple(key for key in SPECS if key in ('crew_cap','staff_hours','days','fixed','hourly_cost','team_size') or key.startswith(('rush_','all_day_'))),
    'fleet':('base_ev','new_ev','arrivals','saved_per_car','nox'),
    'observe':('before_tickets','after_tickets','before_vehicles','after_vehicles','before_idle','after_idle','nox'),
    'safety':('before_crossings','after_crossings','before_blocked','after_blocked','before_vehicles','after_vehicles',
              'before_idle','after_idle','nox'),
    'history':(),
}
INTEGER = ('팀','일','원','원/팀·시간','명','대','대/일','건','회')
SOURCES = {
    'registry':dict(title='대전 서구 · 2024년 안전신문고 횡단보도 단속 원장',
                    url='https://www.data.go.kr/data/15155963/fileData.do', file_id='FILE_000000003555587',
                    raw_sha256='252b549b61d8b6bd0cb4086c9ca30438d01304514eb1b7e19e706654122dc35d'),
    'zones':dict(title='대전광역시 · 어린이보호구역 조회',
                 url='https://www.data.go.kr/data/15110683/openapi.do'),
    'check':dict(title='대전광역시 · 개학기 등·하교 집중 점검',
                 url='https://www.daejeon.go.kr/drh/board/boardNormalView.do?boardId=normal_0189&menuSeq=6825&ntatcSeq=1521083076&pageIndex=1'),
    'children':dict(title='대전 서구 · 어린이보호구역 불법주정차 단속현황 API',
                    url='https://www.data.go.kr/data/15108163/openapi.do'),
    'wage':dict(title='대전 서구 · 2026년과 2027년 생활임금',
                url='https://www.seogu.go.kr/bbs/BBSMSTR_000000000277/view.do?nttId=B000000219893Mb7vZ7'),
    'idle':dict(title='미국 EPA MOVES6 지침 · 학교 주변 대기 중 정차 공회전',
                url='https://www.epa.gov/system/files/documents/2026-10/moves6_technical_guidance_october2026.pdf'),
}
HOURLY = (628,516,440,206,180,167,245,331,529,865,1301,1488,2259,1722,1481,1405,1305,1389,1732,1911,2076,1767,1137,873)
FINE_COUNT = 25903


def number(value):
    return f'{value:,.2f}'.rstrip('0').rstrip('.') if value % 1 else f'{int(value):,}'


def _rows(result):
    def add(key,label,value,unit,expression,basis='사용자 조건으로 계산'):
        result['rows'].append(dict(key=key,label=label,value=value,unit=unit,expression=expression,basis=basis))
    return add


def wage_rate(fields):
    year = fields.get('wage_reference')
    if year is None or 'hourly_cost' in fields:
        return None
    if fields.get('place',{}).get('code')!=CODE or year not in WAGE_RATES or fields.get('plan_year',year)!=year:
        raise ValueError('대전 서구 생활임금은 해당 지역의 2026년 또는 2027년 기본급 추정에 적용할 수 있습니다.')
    return WAGE_RATES[year]


def _plan(fields,result,add):
    result['plans'] = {}
    rate = wage_rate(fields)
    for arm,label in ARMS.items():
        teams = fields.get(arm+'_teams',1 if fields.get('crew_cap')==1 else None)
        hours = fields.get(arm+'_hours')
        cap = fields.get('crew_cap')
        available = fields.get('staff_hours')
        tests = [teams<=cap] if None not in (teams,cap) else []
        if None not in (hours,available):
            tests.append(hours<=available)
        fit = False if False in tests else True if len(tests)==2 else None
        values = dict(teams=teams,fit=fit)
        result['plans'][arm] = values
        if fit is not None:
            add(arm+'_fit',label+' 인력 조건',int(fit),'',
                f'{number(teams)}팀 ≤ {number(cap)}팀, {number(hours)}시간 ≤ {number(available)}시간'
                if len(tests)==2 else '확인한 인력 제약 중 초과 있음','1은 가능, 0은 초과')
        if None in (teams,hours,fields.get('days')):
            continue
        days = fields['days']
        if hours==0 and fields.get(arm+'_idle',0)>0:
            raise ValueError(label+'의 배치 시간이 0인데 공회전 감소량이 양수입니다. 적용 조건을 확인해 주세요.')
        effort = teams*hours*days
        values['effort'] = effort
        add(arm+'_effort',label+' 투입',effort,'팀·시간',f'{number(teams)} × {number(hours)} × {number(days)}')
        if rate is not None and (size:=fields.get('team_size')) is not None:
            add(arm+'_wage',label+' 기본급 추정',effort*size*rate,'원',
                f'{number(effort)} × {number(size)} × {number(rate)}',
                f'{fields["wage_reference"]}년 대전 서구 생활임금 참고 · 인원과 배치시간은 사용자 조건')
        if (per_day:=fields.get(arm+'_idle')) is not None:
            idle = per_day*days/60
            values['idle'] = idle
            add(arm+'_idle',label+' 공회전 감소 가정',idle,'대·시간',
                f'{number(per_day)} × {number(days)} ÷ 60','입력한 효과 가정 또는 별도 조사값')
        if not {'fixed','hourly_cost'}<=fields.keys():
            continue
        fixed,actual_rate = fields['fixed'],fields['hourly_cost']
        cost = fixed+effort*actual_rate
        values['cost'] = cost
        add(arm+'_cost',label+' 비용',cost,'원',f'{number(fixed)} + {number(effort)} × {number(actual_rate)}')
        if fit is True and values.get('idle',0)>0:
            values['unit_cost'] = cost/values['idle']
            add(arm+'_unit_cost',label+' 공회전 감소 1시간당 비용',values['unit_cost'],'원/대·시간',
                f'{number(cost)} ÷ {number(values["idle"])}')
    a,b = result['plans'].values()
    if 'unit_cost' in a and 'unit_cost' in b:
        result['choice'] = '두 안의 공회전 감소시간당 비용이 같습니다.' if a['unit_cost']==b['unit_cost'] else (
            ARMS['rush' if a['unit_cost']<b['unit_cost'] else 'all_day']+'의 공회전 감소시간당 비용이 더 낮습니다.')
    elif any(p.get('fit') is False for p in (a,b)):
        result['choice'] = '인력 조건을 초과한 안은 비용효율 비교에서 제외했습니다.'


def _fleet(fields,result,add):
    base,new = (fields.get(key) for key in ('base_ev','new_ev'))
    if None in (base,new) or fields.get('fleet_basis') is not True:
        return
    ice0,ice1 = 100-base,100-new
    result['baseline_ice_share'] = ice0
    result['changed_ice_share'] = ice1
    if ice0:
        decrease = 100*(ice0-ice1)/ice0
        add('relative','기준 대비 공회전 감축 가능량 감소율',decrease,'%',
            f'100 × ({number(ice0)} − {number(ice1)}) ÷ {number(ice0)}','통행과 내연기관 차량당 감소 시간 동일')
    if not {'arrivals','saved_per_car'}<=fields.keys():
        return
    trips,minutes = fields['arrivals'],fields['saved_per_car']
    for side,label,share in (('before','기준',ice0),('after','변경',ice1)):
        idle = trips*share/100*minutes/60
        formula = f'{number(trips)} × {number(share)} ÷ 100 × {number(minutes)} ÷ 60'
        add(side+'_idle',label+' 공회전 감축 가능량',idle,'대·시간/일',formula,'시나리오 가정')
        if 'nox' in fields:
            factor = fields['nox']
            add(side+'_nox',label+' 직접 NOx 감축 가능량',idle*factor,'g/일',
                f'({formula}) × {number(factor)}','같은 내연기관 차량군의 공회전 계수 사용')


def _observed(fields,result,add):
    if fields.get('matched') is not True:
        return
    if fields['mode']=='safety':
        specs = [('blocked','crossings','어린이 횡단 100회당 방해','건/100회')]
    else:
        specs = [('tickets','vehicles','관찰 차량 100대당 단속','건/100대')]
    specs.append(('idle','vehicles','관찰 차량 100대당 실제 공회전','분/100대'))
    for kind,denom,label,unit in specs:
        a,b = (fields.get(side+'_'+kind) for side in ('before','after'))
        x,y = (fields.get(side+'_'+denom) for side in ('before','after'))
        if None in (a,b) or not x or not y:
            continue
        subtraction = f'100 × ({number(b)} ÷ {number(y)} − {number(a)} ÷ {number(x)})'
        difference = 100*(b/y-a/x)
        add(kind,label+' 변화',difference,unit,subtraction,'같은 관찰 범위의 시행 후 − 전')
        if kind=='idle' and 'nox' in fields:
            factor = fields['nox']
            add('no_change','100대당 직접 NOx 변화',difference*factor/60,'g/100대',
                f'[{subtraction}] × {number(factor)} ÷ 60','관측 시간 차이와 사용자 공회전 계수')


def _history(result,add):
    total = sum(HOURLY)
    morning = sum(HOURLY[7:9])
    result['hours'] = list(HOURLY)
    basis = '2024년 대전 서구 안전신문고 신고 처리 원장'
    add('records','전체 신고 처리 건수',total,'건','24개 시각별 처리 건수 합계',basis)
    add('early','07:00~09:00 처리 건수',morning,'건',f'{number(HOURLY[7])} + {number(HOURLY[8])}',basis)
    add('share','07:00~09:00 처리 비중',100*morning/total,'%',f'100 × {number(morning)} ÷ {number(total)}',basis)
    add('fine','과태료 부과 기록',FINE_COUNT,'건',f'{number(total)} − {number(total-FINE_COUNT)}',basis)


def assess(fields):
    mode = fields['mode']
    result = {'rows':[]}
    for key in KEYS[mode]:
        if key not in fields:
            continue
        label,unit,maximum = SPECS[key]
        value = fields[key]
        minimum = 1 if unit in ('팀','명') or key=='days' else 0
        if (type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=maximum or
                unit in INTEGER and value%1):
            raise ValueError(f'{label}에 적용할 값과 단위를 확인해 주세요. 범위는 {minimum:g}~{maximum:g} {unit}입니다.')
    add = _rows(result)
    if mode=='plan':
        _plan(fields,result,add)
    elif mode=='fleet':
        _fleet(fields,result,add)
    elif mode in ('observe','safety'):
        _observed(fields,result,add)
    elif (fields.get('place') or {}).get('code')==CODE:
        _history(result,add)
    return result
