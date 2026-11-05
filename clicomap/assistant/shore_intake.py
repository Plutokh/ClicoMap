"""Explicit maritime operating assumptions; never borrow a vessel's annual totals."""
import json
import math
import re

NUMBERS={'shore_kwh','shore_hours','shore_rated_kw','shore_eta_pct','shore_density',
    'shore_fuel_price','shore_tariff','shore_price_year','shore_grid_nox'}
TEXT={'shore_mode','shore_plan','shore_share_basis','shore_proxy_basis','shore_scope','shore_grid_basis'}
LABELS=dict(shore_kwh='육상전력 공급량',shore_hours='분석기간',shore_rated_kw='정격 축출력',
    shore_eta_pct='축에서 전기로의 효율',shore_density='연료 밀도',shore_fuel_price='연료 단가',
    shore_tariff='전기 변동단가',shore_price_year='운전비 가격연도',shore_grid_nox='소비단 전력 NOx 계수',
    shore_mode='항만 시나리오 방식',shore_plan='부하 구간과 비중',shore_share_basis='구간 비중의 기준',
    shore_proxy_basis='기술계수 대용값 확인',shore_scope='항만 평가 범위',shore_grid_basis='전력 배출계수 경계')
CONFIRM='공개 기술계수·제조사 곡선을 대용값으로 예비 계산'
ENERGY='구간 비중은 전력량 기준'
TIME='구간 비중은 시간 기준'
ENERGY_ONLY='전체 사업비 판단과 별도로 운전 에너지비만 비교'
N=r'(-?\d[\d,]*(?:\.\d+)?)'


class Issue(str):
    def __new__(cls,prompt,key=None):
        obj=super().__new__(cls,prompt);obj.input_keys=(key,) if key else ();return obj


def candidate(text):
    return bool(re.search(r'육상\s*(?:전력|전원)|(?<![A-Za-z])AMP(?![A-Za-z])|shore\s*power',text,re.I))


def extract(text,*,context=False):
    f={};issues=[]
    if text==CONFIRM:return {'shore_proxy_basis':'references_confirmed'},issues
    if text in (ENERGY,TIME):return {'shore_share_basis':'energy' if text==ENERGY else 'time'},issues
    if text==ENERGY_ONLY:return {'shore_scope':'operating_only'},issues
    if context and '나라호' in text and re.search(r'공개|기록|발표',text) and not re.search(r'전력량\s*'+N+r'\s*kWh|부하(?:율)?\s*'+N+r'\s*%',text,re.I):
        return {'shore_mode':'published_record_v1'},issues
    if not (candidate(text) or context):return f,issues
    t=text.replace('㎾','kW').replace('㎏','kg').replace('㎘','kL')
    patterns={
        'shore_kwh':r'(?:전력(?:량|수요|\s*공급량)?|전기(?:량|수요)?|육상전력)\s*(?:은|는|을|를|:)?\s*'+N+r'\s*kWh',
        'shore_hours':r'(?:분석기간|평가기간|접안기간|기간)\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*(?:시간|h)(?![A-Za-z])',
        'shore_rated_kw':r'정격\s*(?:축\s*)?출력\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*kW(?!h)',
        'shore_eta_pct':r'(?:발전|축.?전기|발전기)?\s*효율\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*%',
        'shore_density':r'(?:연료\s*)?밀도\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*kg\s*/\s*L',
        'shore_fuel_price':r'(?:연료(?:\s*단가)?|경유(?:\s*단가)?|MGO(?:\s*단가)?)\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*원\s*/\s*L',
        'shore_tariff':r'(?:전기(?:\s*(?:단가|요금))?|전력단가|전기\s*변동단가)\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*원\s*/\s*kWh',
        'shore_price_year':r'(?:모든\s*가격|가격(?:\s*기준)?(?:연도)?|단가\s*기준연도)\s*(?:은|는|이|가|을|를|:)?\s*'+N+r'\s*년',
        'shore_grid_nox':r'(?:소비단\s*)?(?:전력\s*)?NOx\s*(?:배출)?계수\s*(?:는|은|:)?\s*'+N+r'\s*kg\s*/\s*kWh'}
    for key,pattern in patterns.items():
        matches=list(re.finditer(pattern,t,re.I))
        values={float(m[1].replace(',','')) for m in matches}
        if len(values)>1:issues.append(Issue(LABELS[key]+'에 서로 다른 값이 있습니다. 적용할 값을 하나로 알려주세요.',key))
        elif values:f[key]=values.pop()
    if re.search(r'소비단.{0,25}NOx\s*(?:배출)?계수',t,re.I):f['shore_grid_basis']='consumption'
    if re.search(r'생산단.{0,25}NOx\s*(?:배출)?계수',t,re.I):f['shore_grid_basis']='production'
    # Every load occurrence must belong to a complete pair. An unparsed extra
    # segment may not be dropped while the remaining pair is calculated.
    loads=list(re.finditer(r'부하(?:율)?\s*'+N+r'\s*%',t))
    pairs=list(re.finditer(r'부하(?:율)?\s*'+N+r'\s*%\s*(?:에서|구간(?:에|은|는)?|[:：])?\s*(?:(전력량|에너지|시간)(?:의|\s*비중|\s*비율)?\s*)?'+N+r'\s*%',t))
    if loads:
        if len(loads)!=len(pairs):issues.append(Issue('각 부하 구간의 비중도 알려주세요. 예: 부하25%에서 전력량40%, 부하62.5%에서 전력량60%.','shore_plan'))
        else:
            plan=[dict(load_pct=float(m[1].replace(',','')),share_pct=float(m[3].replace(',','')),
                basis='time' if m[2]=='시간' else 'energy' if m[2] else 'ambiguous') for m in pairs]
            f['shore_plan']=json.dumps(plan,ensure_ascii=False,separators=(',',':'))
            bases={p['basis'] for p in plan}-{'ambiguous'}
            if len(bases)==1 and all(p['basis']!='ambiguous' for p in plan):f['shore_share_basis']=bases.pop()
    if f or issues:f['shore_mode']='load_scenario_v1'
    return f,issues


def validate(fields):
    for key in NUMBERS&fields.keys():
        v=fields[key]
        if type(v) not in (int,float) or not math.isfinite(v):raise ValueError(LABELS[key]+'의 수치와 단위를 확인하세요.')
        positive=key in {'shore_kwh','shore_hours','shore_rated_kw','shore_eta_pct','shore_density'}
        if v<0 or positive and v==0:raise ValueError(LABELS[key]+'의 허용 범위를 확인하세요.')
        if key=='shore_eta_pct' and v>100:raise ValueError('발전효율은0초과100%이하입니다.')
        if key=='shore_price_year' and (not float(v).is_integer() or not 1900<=v<=2100):raise ValueError('운전비 가격연도를1900~2100년의 정수로 알려주세요.')
    for key,allowed in [('shore_mode',{'load_scenario_v1','published_record_v1'}),('shore_share_basis',{'energy','time'}),
        ('shore_proxy_basis',{'references_confirmed'}),('shore_scope',{'operating_only'}),('shore_grid_basis',{'consumption','production'})]:
        if key in fields and fields[key] not in allowed:raise ValueError('항만 운전 조건의 확인 범위를 점검하세요.')
    if 'shore_plan' in fields:
        try:plan=json.loads(fields['shore_plan'])
        except (ValueError,TypeError):raise ValueError('부하 구간 형식을 확인하세요.') from None
        if not isinstance(plan,list) or not 1<=len(plan)<=24:raise ValueError('부하 구간은1~24개입니다.')
        for row in plan:
            if not isinstance(row,dict) or set(row)!={'load_pct','share_pct','basis'}:raise ValueError('부하율·비중·기준을 함께 확인하세요.')
            if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) for k in ('load_pct','share_pct')):raise ValueError('부하·비중은 유한한 수치입니다.')
            if not 25<=row['load_pct']<=100:raise ValueError('연결한 제조사 곡선은25~100% 부하만 보간합니다. 범위 밖을 외삽하지 않습니다.')
            if not 0<row['share_pct']<=100 or row['basis'] not in ('energy','time','ambiguous'):raise ValueError('구간 비중과 시간·전력량 기준을 확인하세요.')
        if not math.isclose(sum(r['share_pct'] for r in plan),100,abs_tol=1e-8):raise ValueError('부하 구간의 비중 합은100%여야 합니다.')


def segments(fields):
    plan=json.loads(fields['shore_plan']);basis=fields.get('shore_share_basis')
    explicit={row['basis'] for row in plan}-{'ambiguous'}
    if len(explicit)>1 or explicit and basis and explicit!={basis}:raise ValueError('시간 비중과 전력량 비중을 섞지 않고 하나의 기준으로 다시 알려주세요.')
    basis=basis or (next(iter(explicit)) if explicit and all(r['basis']!='ambiguous' for r in plan) else None)
    if basis is None:return None,None
    weights=[r['share_pct']*(r['load_pct']/100 if basis=='time' else 1) for r in plan]
    total=math.fsum(weights)
    return [dict(load_fraction=r['load_pct']/100,energy_share=w/total) for r,w in zip(plan,weights)],basis
