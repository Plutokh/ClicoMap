"""Explicit execution quantities and intent; no invented reduction percentages."""
import re

NUMBERS={'bus_capacity','boiler_capacity','daily_km','speed_kmh','annual_gas_m3','reference_efficiency','lead_days'}
TEXT={'portfolio_goal','mix_mode','portfolio_basis','budget_scope','portfolio_menu','vehicle_month','capacity_mode'}
LABELS=dict(bus_capacity='지원·시공 가능한 대형 경유버스 상한',boiler_capacity='지원·시공 가능한 LNG 보일러 상한',
 daily_km='버스 일평균 주행거리',speed_kmh='버스 주행속도',annual_gas_m3='보일러 연간 기준 연료량',
 reference_efficiency='기존 보일러 열효율',lead_days='설치 준비기간',portfolio_goal='정책 효과의 우선순위',
 mix_mode='정책 조합 허용',portfolio_basis='공개 근거·대용 가정 검토',budget_scope='예산의 부담주체 범위',
 portfolio_menu='실행 정책 후보 범위',vehicle_month='버스 제작연월',capacity_mode='검토 물량의 근거')
CONFIRM='공개 근거·대용값으로 예비 비교'
MENU='연결된 차량 장치·LNG 보일러로 검토'


def extract(text,continue_portfolio=False):
    fields={}
    explicit=bool(re.search(r'정책\s*조합|포트폴리오|어떤\s*정책|어느\s*정책|무슨\s*정책|정책[^.\n]{0,20}(?:추천|최적|최고|가장\s*좋)|동시\s*저감|(?:예산|지원금).{0,50}보일러|보일러.{0,50}(?:예산|조합|비교)',text,re.I))
    if re.search(r'운행\s*제한|가동\s*조정|전기차.*산업|산업.*전기차',text) and not re.search(r'정책\s*조합|포트폴리오|보일러|동시저감',text):explicit=False
    for key,pattern in [
      ('bus_capacity',r'(?:대형\s*)?(?:경유\s*)?버스\s*(?:(?:최대|상한|가능|대수|지원가능|는|가|:|까지)\s*)*(-?[\d,.]+)\s*대'),
      ('boiler_capacity',r'보일러\s*(?:(?:최대|상한|가능|대수|지원가능|는|가|:|까지)\s*)*(-?[\d,.]+)\s*대'),
      ('daily_km',r'(?:일평균\s*(?:주행거리)?|하루\s*(?:주행거리)?|주행거리)\s*(-?[\d,.]+)\s*km(?:/일|/대/일)?'),
      ('speed_kmh',r'(?:속도|시속)\s*(-?[\d,.]+)\s*(?:km/h|km|킬로미터)?'),
      ('annual_gas_m3',r'(?:연간\s*(?:도시가스|가스|LNG|연료량|연료)?|연료량)\s*(-?[\d,.]+)\s*(?:N?m3|세제곱미터)'),
      ('lead_days',r'(?:설치\s*)?(?:준비기간|준비|소요기간|착수지연)\s*(-?[\d,]+)\s*일'),
      ('reference_efficiency',r'(?:기존|기준)\s*(?:보일러\s*)?(?:열)?효율\s*(-?[\d,.]+)\s*%')]:
        m=re.search(pattern,text,re.I)
        if m:fields[key]=float(m[1].replace(',',''))/(100 if key=='reference_efficiency' else 1)
    if {'bus_capacity','boiler_capacity'}&fields.keys():explicit=True
    # Natural investment horizons need not contain the legacy “년간” suffix.
    m=re.search(r'(?<![\d-])(-?\d{1,2})\s*년(?!식|도|\s*\d+월)(?:간|동안|투자|평가|검토|(?=[\s,?.!]|$))',text)
    if m:fields.update(years=float(m[1]),group='long')
    m=re.search(r'(20\d{2})[-./](0?[1-9]|1[012])\s*(?:제작|년식)',text)
    if m:fields['vehicle_month']=f'{int(m[1]):04}-{int(m[2]):02}'
    else:
        m=re.search(r'(20\d{2})\s*년식',text)
        if m:fields['vehicle_month']=m[1]+'-06'
    if re.search(r'단일\s*정책만|한\s*가지\s*정책만|단일만|조합\s*제외|복합\s*제외',text):fields['mix_mode']='single'
    if re.search(r'조합\s*허용|복합\s*허용|여러\s*정책.{0,10}(?:함께|동시)',text):fields['mix_mode']='allow'
    if re.search(r'보일러\s*(?:교체|지원)?\s*만',text):
        fields.update(bus_capacity=0.,mix_mode='single');explicit=True
    if re.search(r'(?:버스\s*(?:장치)?|차량\s*장치)\s*만',text):
        fields.update(boiler_capacity=0.,mix_mode='single');explicit=True
    for species,alias in [('NOx',r'NOx|질소산화물'),('PM2.5',r'PM[- ]?2\.5|직접\s*초미세먼지'),('CO',r'CO(?!2)|일산화탄소'),('PM10',r'PM[- ]?10')]:
        if re.search('(?:'+alias+r').{0,12}(?:최대|우선|가장|많이)|(?:우선|대표).{0,8}(?:'+alias+')',text,re.I):fields['portfolio_goal']=species
    if re.search(r'(?:둘\s*다|절충|트레이드오프|공동\s*목표|효과별\s*비교|대표\s*대안)',text) and not fields.get('portfolio_goal'):
        fields['portfolio_goal']='tradeoffs'
    if text==CONFIRM or re.search(r'대용값(?:과|·)?\s*가정(?:을|으로)?\s*(?:확인|사용|비교)',text):
        fields['portfolio_basis']='references_confirmed';explicit=True
    if text=='현장 물량을 입력할게요':fields['capacity_mode']='site';explicit=True
    if text==MENU:fields['portfolio_menu']='supported';explicit=True
    if re.search(r'국비.{0,12}(?:시비|지방비).{0,12}(?:합산|합계)|공공지원금\s*(?:총액|합계)|합산\s*공공지원금',text):fields['budget_scope']='public_support_reserve'
    elif re.search(r'구비만|시비만|자체\s*재원|지방비만|(?:구비|시비)\s*예산',text):fields['budget_scope']='local_only'
    if fields.get('portfolio_goal') and re.search(r'최대|우선|가장|많이|대표\s*대안|둘\s*다',text):fields['objective']='max_reduction'
    if 'budget_scope' in fields:explicit=True
    if continue_portfolio and (fields or re.search(r'예산|기간|설치\s*준비|같은\s*조건|다시\s*계산|최소\s*비용',text)) and not re.search(r'운행\s*제한|가동\s*조정|전기차|실내|육상전력|도료',text):explicit=True
    return ('portfolio' if explicit else None),fields
