"""Compare first-year alley investments and keep observation units explicit."""

from math import isfinite


INPUTS = {
    'budget': ('첫해 예산','원'), 'site_cap': ('첫해 골목 상한','골목'),
    'print_cost': ('인쇄 개선 첫해 비용','원'), 'cook_cost': ('조리 개선 첫해 비용','원'),
    'print_voc': ('인쇄 직접 VOC 감축','kg/년'), 'cook_pm': ('조리 직접 PM2.5 감축','kg/년'),
    'wind_cut': ('저풍속 비교 기준','m/s'),
    'day_wind': ('주간 풍속','m/s'), 'evening_wind': ('저녁 풍속','m/s'),
    'day_street': ('주간 골목 PM2.5','µg/m³'), 'day_background': ('주간 배경 PM2.5','µg/m³'),
    'evening_street': ('저녁 골목 PM2.5','µg/m³'), 'evening_background': ('저녁 배경 PM2.5','µg/m³'),
    'voc_before': ('시행 전 VOC 표지물질','ppb'), 'voc_after': ('시행 후 VOC 표지물질','ppb'),
    'pm_before': ('시행 전 관측 PM2.5','µg/m³'), 'pm_after': ('시행 후 관측 PM2.5','µg/m³'),
}
SCOPES = {'city':'지자체 부담','public':'공공지원금','total':'총사업비'}
FOOTPRINTS = {'same':'같은 골목','different':'서로 다른 골목'}
ENDPOINTS = {'print':'인쇄 VOC','cook':'조리 PM2.5'}
MODES = {'budget','wind','evidence','indicators'}


def budget_options(fields):
    """Enumerate the four subsets because the first-year menu has two projects."""
    budget,cap,footprint = (fields.get(key) for key in ('budget','site_cap','footprint'))
    printing,cooking = (fields.get(key) for key in ('print_cost','cook_cost'))
    if None in (budget,cap,footprint,printing,cooking,fields.get('scope')):
        return {'options':[], 'preferred':None}
    options=[]
    for p,c in ((0,0),(1,0),(0,1),(1,1)):
        cost=p*printing+c*cooking
        alleys=max(p,c) if footprint=='same' else p+c
        unmet=[]
        if cost>budget:
            unmet.append('예산 초과')
        if alleys>cap:
            unmet.append('골목 상한 초과')
        options.append(dict(print_selected=p,cook_selected=c,print_cost=p*printing,cook_cost=c*cooking,
                            total=cost,alleys=alleys,remaining=budget-cost,unmet=unmet,
                            print_voc=fields.get('print_voc') if p else 0,
                            cook_pm=fields.get('cook_pm') if c else 0))
    preferred=None
    if (primary:=fields.get('priority')) in ENDPOINTS:
        key='print_voc' if primary=='print' else 'cook_pm'
        feasible=[index for index,row in enumerate(options) if not row['unmet']]
        if all(options[index][key] is not None for index in feasible):
            preferred=min(feasible,key=lambda index:(-options[index][key],options[index]['total'],options[index]['alleys'],index))
    return {'options':options, 'preferred':preferred}


def wind_observations(fields):
    rows={}
    threshold=fields.get('wind_cut')
    inclusive=fields.get('wind_inclusive',True)
    for arm in ('day','evening'):
        speed,street,reference=(fields.get(arm+'_'+item) for item in ('wind','street','background'))
        low=(speed<=threshold if inclusive else speed<threshold) if None not in (speed,threshold) else None
        rows[arm]=dict(wind=speed,street=street,background=reference,
                       low=low,
                       increment=street-reference if fields.get('wind_pair') and None not in (street,reference) else None)
    day,evening=rows.values()
    difference=evening['increment']-day['increment'] if None not in (day['increment'],evening['increment']) else None
    return dict(rows=rows,difference=difference)


def indicators(fields):
    rows={}
    for arm,field in (('print','print_voc'),('cook','cook_pm')):
        mass,cost=fields.get(field),fields.get(arm+'_cost')
        rows[arm]=dict(mass=mass,cost=cost,cost_per_kg=cost/mass if fields.get('scope') and mass and cost is not None else None)
    return rows


def paired_measurements(fields):
    rows={}
    for key in ('voc','pm'):
        before,after=(fields.get(key+'_'+arm) for arm in ('before','after'))
        ready=(fields.get('measure_pair') and fields.get('marker')) if key=='voc' else fields.get('pm_pair',fields.get('measure_pair'))
        rows[key]=dict(before=before,after=after,delta=before-after if ready and None not in (before,after) else None)
    return rows


def calculate(fields):
    mode=fields.get('mode')
    if (mode not in MODES or fields.get('scope') not in (None,*SCOPES)
            or fields.get('footprint') not in (None,*FOOTPRINTS) or fields.get('priority') not in (None,*ENDPOINTS)):
        raise ValueError('검토 항목·지원 범위·성과 우선순위를 확인해 주세요.')
    for key in INPUTS.keys() & fields.keys():
        value,unit=fields[key],INPUTS[key][1]
        if (type(value) not in (float,int) or not isfinite(value) or not 0<=value<=1e12
                or (unit in ('원','골목') and value!=int(value))
                or (unit=='m/s' and value>100)):
            raise ValueError(f'{INPUTS[key][0]}에 적용할 {unit} 값을 확인해 주세요.')
    return {'budget':budget_options,'wind':wind_observations,'evidence':paired_measurements,'indicators':indicators}[mode](fields)
