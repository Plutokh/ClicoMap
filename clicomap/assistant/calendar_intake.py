"""Literal date/month extraction, separate from eligibility and policy routing."""
from datetime import date
from copy import deepcopy
import math,re
import pandas as pd

WORDS={'한':1,'일':1,'두':2,'이':2,'세':3,'삼':3,'네':4,'사':4,'다섯':5,'오':5,'여섯':6,'육':6,
 '일곱':7,'칠':7,'여덟':8,'팔':8,'아홉':9,'구':9,'열':10,'십':10,'열한':11,'열두':12,'십이':12}
TOKEN=r'(?:-?\d+(?:\.\d+)?|'+ '|'.join(sorted(WORDS,key=len,reverse=True))+')'
NUMBERS={'period_months','lead_months','gas_price_krw_m3'}
TEXT={'calendar_end','calendar_season','calendar_recheck','calendar_mode','installed_context','energy_detail'}
LABELS=dict(period_months='평가 달력 개월 수',lead_months='설치 준비 달력 개월 수',gas_price_krw_m3='가스 변동단가',
    calendar_end='평가 종료일',calendar_season='확인할 평가 계절',calendar_recheck='평가 일정의 재확인',installed_context='이미 설치한 설비의 검토',energy_detail='연료량·변동비 검토')


def value(token):return float(WORDS[token]) if token in WORDS else float(token)


def extract(text):
    fields={};issues=[];metadata={};lead_spans=[]
    for m in re.finditer(r'준비\s*(?:기간)?\s*(?:는|은|이|가|에|:)?\s*\d+\s*일\s*(?:과|,|또는|=|\()\s*\d+\s*개월',text):
        lead_spans.append(m.span())
        issues.append('준비기간의 일수와 달력 개월을 함께 입력했습니다. 어느 단위를 적용할지 알려주세요.')
    for m in re.finditer(r'(?:설치\s*|시공\s*)?준비\s*(?:기간)?\s*(?:는|은|이|가|에|:)?\s*('+TOKEN+r')\s*(개월|달)',text):
        n=value(m[1]);lead_spans.append(m.span())
        if n.is_integer() and 0<=n<=12:fields['lead_months']=int(n)
        else:issues.append('설치 준비의 달력 월수는0~12개월 정수 또는 실제 준비 완료일로 알려주세요.')
    period_spans=[];month_values=[]
    range_pattern=r'(?<![\d.])('+TOKEN+r')\s*(?:개월|달)?\s*(?:~|∼|[-–])\s*('+TOKEN+r')\s*(?:개월|달)|(?<![\d.])('+TOKEN+r')\s*(?:개월|달)\s*(?:에서|부터|내지|또는)\s*('+TOKEN+r')\s*(?:개월|달)'
    for m in re.finditer(range_pattern,text):
        period_spans.append(m.span());metadata['period_explicit']=True
        issues.append('기간을 범위로 말씀하셨습니다. 한 기간 또는 여러 기간의 시나리오 중 어느 방식인지 확인해 주세요.')
    for m in re.finditer(r'(?:한두|두세|서너)\s*(?:개월|달)',text):
        period_spans.append(m.span());metadata['period_explicit']=True
        issues.append('기간을 범위로 말씀하셨습니다. 한 기간 또는 여러 기간의 시나리오 중 어느 방식인지 확인해 주세요.')
    for m in re.finditer(r'(?<![\d.])(\d+)\s*년\s*(\d+)\s*개월',text):
        period_spans.append(m.span());metadata['period_explicit']=True
        n=int(m[1])*12+int(m[2])
        if 1<=n<=36 and 0<=int(m[2])<12:month_values.append(n)
        else:issues.append('평가기간은 총1~36개월이며 연수 뒤의 개월 수는0~11개월로 알려주세요.')
    for m in re.finditer(r'(?<![\d.])('+TOKEN+r')\s*(?:개월|달)(?!력)',text):
        if any(a<=m.start()<b for a,b in lead_spans):continue
        if any(a<=m.start()<b for a,b in period_spans):continue
        metadata['period_explicit']=True
        n=value(m[1])
        if n.is_integer() and 1<=n<=36:month_values.append(int(n))
        else:issues.append('개월 수는1~36개월의 정수 또는 실제 시작·종료일로 알려주세요.')
    half=re.search(r'(?<!\d)(\d+)\s*년\s*반',text)
    fractional=re.search(r'(?<![\d.])(\d+\.\d+)\s*년',text)
    if half:month_values.append(int(half[1])*12+6);metadata['period_explicit']=True
    elif re.search(r'반\s*년',text):month_values.append(6);metadata['period_explicit']=True
    if fractional:
        metadata['period_explicit']=True
        n=float(fractional[1])*12
        if math.isclose(n,round(n),abs_tol=1e-10,rel_tol=0) and 1<=n<=36:month_values.append(int(round(n)))
        else:issues.append('입력한 연수는 정수 개월에 맞지 않습니다. 기간을 자르지 않고 실제 시작·종료일을 확인하겠습니다.')
    if len(set(month_values))>1:issues.append('평가 개월 수가 여러 개입니다. 어떤 기간으로 계산할지 알려주세요.')
    elif month_values:fields['period_months']=month_values[0]
    matches=list(re.finditer(r'(?<!\d)(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?!\d)',text))
    matches+=list(re.finditer(r'(?<!\d)(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일',text))
    matches.sort(key=lambda m:m.start())
    dates=[]
    for m in matches:
        try:dates.append(date(*map(int,m.groups())))
        except ValueError:issues.append('달력에 없는 날짜입니다. 시작·종료일을 다시 알려주세요.')
    if len(dates)>2:issues.append('시작·종료일 외의 날짜가 함께 있습니다. 평가창을 두 날짜로 분명히 알려주세요.')
    elif len(dates)==2:
        metadata['period_explicit']=True
        fields.update(start=dates[0].isoformat(),calendar_end=dates[1].isoformat())
        if dates[1]<dates[0]:issues.append('평가 종료일이 시작일보다 빠릅니다. 원래 날짜를 확인해 주세요.')
    elif len(dates)==1:
        m=matches[0];before=text[max(0,m.start()-12):m.start()];after=text[m.end():m.end()+10]
        if re.search(r'종료|마지막',before) or re.match(r'\s*까지',after):fields['calendar_end']=dates[0].isoformat();metadata['end_only']=True;metadata['period_explicit']=True
        else:fields['start']=dates[0].isoformat()
    if 'period_months' in fields and 'start' in fields and 'calendar_end' in fields:
        expected=(pd.Timestamp(fields['start'])+pd.DateOffset(months=fields['period_months'])-pd.Timedelta(days=1)).date().isoformat()
        if expected!=fields['calendar_end']:issues.append('입력한 개월 수와 시작·종료일이 다릅니다. 어느 평가창을 적용할까요?')
    if re.search(r'(?:이번|올해|내년)?\s*(?:겨울|여름)',text) and 'start' not in fields:
        fields['calendar_season']='winter' if '겨울' in text else 'summer'
    if 'lead_months' in fields and re.search(r'(?:설치|시공)?\s*준비(?:기간)?\s*(?:는|은|이|가|에|:)?\s*\d+\s*일',text):
        issues.append('준비기간의 일수와 달력 개월을 함께 입력했습니다. 같은 기간인지 먼저 확인해 주세요.')
    price=re.search(r'가스\s*(?:변동\s*)?단가\s*(?:는|은|가|:)?\s*(\d+(?:\.\d+)?)\s*원\s*/\s*(?:N?m(?:3|³)|㎥)',text,re.I)
    if price:fields['gas_price_krw_m3']=float(price[1])
    if re.search(r'연료비|가스비|가스\s*(?:사용량|절감량)|연료\s*(?:사용량|절감량)',text):fields['energy_detail']='fuel'
    if re.search(r'이미\s*(?:설치|교체).{0,8}완료|(?:설치|교체)는?\s*이미\s*완료',text):
        fields['installed_context']='needs_cost_and_remaining_life_scope'
    if lead_spans or re.search(r'(?:설치|시공)?\s*준비\s*(?:기간)?\s*(?:는|은|이|가|에|:)?\s*\d+\s*일',text):metadata['lead_explicit']=True
    return fields,list(dict.fromkeys(issues)),metadata


def adjust_context(old,patch,text):
    """A new period/lead replaces that input family, never adds it to stale dates."""
    old=deepcopy(old);patch=deepcopy(patch)
    if not (old.get('calendar_mode') or patch.get('calendar_mode')):return old,patch
    _,_,meta=extract(text)
    period=meta.get('period_explicit') or 'years' in patch or 'calendar_recheck' in patch and '준비' not in patch['calendar_recheck']
    if {'period_months','calendar_end'}&patch.keys():
        patch.pop('years',None);patch.pop('days',None)
    if period:
        for key in ('years','days','period_months','calendar_end','calendar_recheck'):old.pop(key,None)
    if meta.get('lead_explicit'):
        for key in ('lead_days','lead_months'):old.pop(key,None)
        if 'calendar_recheck' not in patch:old.pop('calendar_recheck',None)
    if 'start' in patch:old.pop('calendar_season',None)
    return old,patch
