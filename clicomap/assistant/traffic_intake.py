"""Explicit alternating-plate scenarios, not an empirical policy-effect claim."""
from calendar import monthrange
from datetime import date,timedelta
import re

NUMBERS={'traffic_months','traffic_coverage_pct','traffic_exempt_pct','traffic_compliance_pct','traffic_response_pct'}
TEXT={'traffic_scheme','traffic_week','traffic_basis','traffic_recheck','traffic_calendar'}
LABELS=dict(traffic_months='차량 규제 달력 개월 수',traffic_scheme='차량 규제 방식',traffic_week='시행 요일',
    traffic_calendar='확정한 시행 요일과 제외일',
    traffic_basis='차량 활동 시나리오 확인',traffic_recheck='차량 일정 재확인',traffic_coverage_pct='도로배출 중 규제 대상 비중',
    traffic_exempt_pct='대상 중 면제 비중',traffic_compliance_pct='규제 준수율',traffic_response_pct='제한 차량의 순주행 감소율')
CONFIRM='2부제 예비 가정으로 효과 계산'
WEEKDAYS={'weekdays':tuple(range(5)),'all':tuple(range(7))}
PARAMS={'traffic_coverage_pct':('대상 비중|대상비중|규제 대상 비중',100),
    'traffic_exempt_pct':('면제 비중|면제율',0),'traffic_compliance_pct':('준수율',100),
    'traffic_response_pct':('순주행 감소율|주행 감소율',100)}
NON_CALENDAR_DAYS = re.compile(r'(?:(?:^|\s)연(?:간)?\s*(?:(?:실제\s*)?(?:가동|운행|조업)\s*)?'
    r'|(?:실제(?:로)?\s*)?(?:가동|운행|조업)\s*(?:일\s*(?:수)?|(?:한|할|하는)\s*날)\s*(?:은|는|이|가|:)?\s*'
    r'|정비\s*일\s*(?:수|은|는|이|가|:)?\s*)$')


def short_period(text):
    """Calendar dates are not durations; corrections and ranges stay explicit."""
    from .extraction_grounding import MONEY_NUM
    from .novice_language import InputIssue
    t=re.sub(r'\d{4}(?:\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일|[-./]\d{1,2}[-./]\d{1,2})',' ',text)
    words={'하루':1,'이틀':2,'사흘':3,'나흘':4,'닷새':5,'일주일':7,'한':1,'두':2,'세':3,'네':4}
    pattern=(r'(?<![\d.])(-?\d+)\s*(일|주)(?=간|동안|시행|규제|평가|로|으로|만|정도|입니다|이에요|이예요|이고|이며|\s|[,;.!?]|$)'
             r'|하루|이틀|사흘|나흘|닷새|일주일|(?:한|두|세|네)\s*주(?=간|동안|로|만|\s|[,;.!?]|$)')
    spans=[]
    for m in re.finditer(pattern,t):
        if m[0] in ('하루','1일') and re.match(r'(?:에)?\s*(?:당|[\d,.]+\s*km|'+MONEY_NUM+r'\s*(?:원|톤|kg|㎏|t\b)|(?:조치\s*)?(?:비용|지출|운영비|단가)|(?:평균\s*)?(?:주행|운행)\s*거리)',t[m.end():],re.I):continue
        if m[2] == '일' and NON_CALENDAR_DAYS.search(t[:m.start()]):continue
        value=int(m[1])*(7 if m[2]=='주' else 1) if m[1] else words[m[0]] if m[0] in words else words[m[0].strip()[0]]*7
        spans.append((m,value))
    ranged=re.search(r'\d+\s*(?:일|주)?\s*(?:~|∼|내지|또는)\s*\d+\s*(?:일|주)',t)
    if ranged:return None,InputIssue('시행기간을 범위로 말씀하셨습니다. 적용할 기간 한 개를 알려주세요.','days')
    if len({value for _,value in spans})>1:
        if len(spans)==2 and re.search(r'말고|아니라|대신',t[spans[0][0].end():spans[1][0].start()]):return spans[-1][1],None
        return None,InputIssue('서로 다른 시행기간이 있습니다. 정책별 일정인지 한 기간을 정정한 것인지 알려주세요.','days')
    return (spans[-1][1] if spans else None),None


def activity_inputs(text):
    """Policy-scoped activity changes cannot be confused with a pollutant rate."""
    from .novice_language import InputIssue
    f={};issues=[]
    for key,noun in [('vehicle_activity_pct','차량|도로'),('industrial_activity_pct','사업장|산업|공장')]:
        matches=list(re.finditer(r'(?:'+noun+r')\s*(?:의\s*)?(?:활동량?|가동\s*(?:시간|량))\s*(?:은|는|을|를|:)?\s*(?:감소|감축)?\s*(-?\d+(?:\.\d+)?)\s*%',text))
        if not matches:continue
        m=matches[0];tail=text[m.end():]
        correction=re.match(r'\s*(?:이|가|은|는)?\s*(?:말고|아니라|대신)\s*(-?\d+(?:\.\d+)?)\s*%',tail)
        if correction:f[key]=float(correction[1])
        elif len({x[1] for x in matches})>1 or re.match(r'\s*(?:~|에서|부터|또는|증가)',tail):
            issues.append(InputIssue('정책별 활동 감소 조건의 값·방향이 모호합니다. 적용할 감소율 한 개를 알려주세요.',key))
        else:f[key]=float(m[1])
    return f,issues


def extract(text,*,context=False,calendar_only=False):
    from .vehicle_policy_intake import explicit_restriction
    alternating=bool(re.search(r'(?<!\d)(?:2|이)\s*부제',text) and explicit_restriction(text))
    if not (alternating or context):return {}
    f={}
    if alternating:f.update(traffic_scheme='alternating_plates_v1',policy='vehicle_restriction',group='short')
    if text==CONFIRM:f['traffic_basis']='screening_v1'
    if re.search(r'평일\s*(?:말고|대신)\s*매일',text):f['traffic_week']='all'
    elif re.search(r'평일(?:에)?만|주말.{0,5}(?:빼|제외)|월요일부터\s*금요일',text):f['traffic_week']='weekdays'
    elif re.search(r'매일|주말도|주말\s*포함|모든\s*요일',text):f['traffic_week']='all'
    if calendar_only:
        if f.get('traffic_week') == 'all' and not re.search(r'가동\s*조정|시행|일정|요일|평일|주말|^\s*매일(?:로|요|만|[.!?]|$)',text):
            return {}
        return {key: value for key,value in f.items() if key=='traffic_week'}
    m=re.search(r'(한|두|세|\d+)\s*(?:개월|달)\s*(?:동안|간|로|만|$)',text)
    if m:f['traffic_months']={'한':1,'두':2,'세':3}.get(m[1],int(m[1]) if m[1].isdigit() else 0)
    if re.search(r'(?:한두|두세|서너)\s*(?:개월|달)|(?:개월|달)\s*(?:~|에서|부터|또는)',text):f['traffic_recheck']='ambiguous_period'
    for key,(pattern,_) in PARAMS.items():
        matches=list(re.finditer('(?:'+pattern+r')\s*(?:은|는|이|가|:)?\s*(-?\d+(?:\.\d+)?)\s*%',text))
        if matches:
            m=matches[0];tail=text[m.end():]
            correction=re.match(r'\s*(?:이|가|은|는)?\s*(?:말고|아니라|대신)\s*(-?\d+(?:\.\d+)?)\s*%',tail)
            if correction:f[key]=float(correction[1])
            elif len({x[1] for x in matches})>1 or re.match(r'\s*(?:~|에서|부터|또는)',tail):f['traffic_recheck']='ambiguous_parameters:'+key
            else:f[key]=float(m[1])
    unsupported=re.search(r'격주|공휴일|출퇴근|오전|오후|[월화수목금토일]요일만|휴일',text)
    if unsupported:f['traffic_recheck']='unsupported_schedule'
    if alternating and re.search(r'사업장|가동\s*조정|산업',text):f['traffic_recheck']='mixed_policy'
    if text in ('평일만 시행','매일 시행'):f['traffic_recheck']=''
    return f


def adjust(old,patch):
    old=dict(old);patch=dict(patch)
    if not ({'traffic_scheme','traffic_week','traffic_months','traffic_calendar'}&(old.keys()|patch.keys())):return old,patch
    recheck=old.get('traffic_recheck','')
    if recheck.startswith('ambiguous_parameters:') and recheck.split(':')[1] in patch and 'traffic_recheck' not in patch:old.pop('traffic_recheck',None)
    if recheck=='ambiguous_period' and {'days','traffic_months'}&patch.keys() and 'traffic_recheck' not in patch:old.pop('traffic_recheck',None)
    if 'traffic_months' in patch:old.pop('days',None);old.pop('calendar_end',None)
    elif 'days' in patch:old.pop('traffic_months',None);old.pop('calendar_end',None)
    return old,patch


def calendar_label(calendar, week=None, *, max_dates=2):
    from clicomap.planning.calendar_count import weekday_label

    label = weekday_label(WEEKDAYS.get(week,calendar['weekdays']))
    dates = calendar['excluded']
    if dates:
        label += ' · 제외 '+', '.join(dates[:max_dates])
        if len(dates)>max_dates:
            label += f' 외 {len(dates)-max_dates:,}일'
    return label


def validate(f):
    for key,allowed in [('traffic_scheme',{'alternating_plates_v1'}),('traffic_week',{'weekdays','all'}),
                        ('traffic_basis',{'screening_v1'}),('traffic_recheck',{'','unsupported_schedule','mixed_policy','ambiguous_period'}|{'ambiguous_parameters:'+key for key in PARAMS})]:
        if key in f and f[key] not in allowed:raise ValueError('차량 규제 조건을 다시 확인해 주세요.')
    if 'traffic_months' in f and (type(f['traffic_months']) not in (int,float) or not float(f['traffic_months']).is_integer() or not 1<=f['traffic_months']<=12):
        raise ValueError('차량 규제 개월 수는1~12개월 정수로 알려주세요.')
    if 'traffic_calendar' in f:
        rule = f['traffic_calendar']
        if not isinstance(rule,dict) or set(rule)!={'weekdays','excluded'}:
            raise ValueError('차량 규제의 요일과 제외 날짜를 확인하세요.')
        days, excluded = rule['weekdays'], rule['excluded']
        if (not isinstance(days,list) or not days or any(type(day) is not int or not 0<=day<7 for day in days)
                or days!=sorted(set(days)) or not isinstance(excluded,list) or len(excluded)>366
                or any(not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day for day in excluded)
                or excluded!=sorted(set(excluded))):
            raise ValueError('차량 규제의 요일과 제외 날짜를 확인하세요.')


def day_limit(fields):
    """Require a dated vehicle schedule for the integrated model's longer window."""
    from clicomap.planning.integrated_policy import DATED_DAY_LIMIT, SHORT_DAY_LIMIT
    from clicomap.planning.short_policy_schedules import FIELD

    dated = (fields.get('traffic_week') in WEEKDAYS or 'traffic_calendar' in fields
             or fields.get('traffic_recheck')=='unsupported_schedule')
    vehicle_calendar=fields.get('policy')=='vehicle_restriction' and dated
    if fields.get('group')=='short' and fields.get('start') and (vehicle_calendar or fields.get(FIELD)):
        return DATED_DAY_LIMIT
    return SHORT_DAY_LIMIT


def active_schedule(start, days, months, week, calendar=None):
    if calendar is not None:
        from clicomap.planning.calendar_count import count_days

        validate({'traffic_calendar':calendar})
        week_days = WEEKDAYS.get(week,calendar['weekdays'])
        exceptions = set(calendar['excluded'])
        period = dict(months=months) if months else dict(days=days)
        counted = count_days(start,**period,weekdays=week_days,excluded=exceptions)
        first = date.fromisoformat(start)
        active = [day.isoformat() for i in range(counted['total'])
                  if (day:=first+timedelta(days=i)).weekday() in week_days and day.isoformat() not in exceptions]
        if not active:
            raise ValueError('정한 기간에 시행일이 없습니다. 시행 요일이나 제외일을 바꿔 주세요.')
        return dict(days=counted['total'],end=counted['end'],active_dates=active)
    start = date.fromisoformat(start)
    if months:
        year, month = divmod(start.year*12+start.month-1+months,12)
        month += 1
        end = date(year,month,min(start.day,monthrange(year,month)[1]))-timedelta(days=1)
        days = (end-start).days+1
    else:
        end = start+timedelta(days=days-1)
    dates = [day.isoformat() for i in range(days) if (day:=start+timedelta(days=i)).weekday()<5 or week=='all']
    if not dates:
        raise ValueError('정한 기간에 시행 요일이 없습니다. 시작일·기간·시행 요일을 바꿔 주세요.')
    return dict(days=days,end=end.isoformat(),active_dates=dates)


def compliance_activity_pct(restricted, coverage, exempt, compliance, response):
    return restricted*(coverage/100)*(1-exempt/100)*(compliance/100)*(response/100)


def prepare(f):
    """Return calendar window, actual operating dates and conditional activity %."""
    from .conversation_models import NeedInput
    from .conversation_parse import RATE_FIELDS
    if f.get('traffic_scheme') and (RATE_FIELDS|{'reduction_pct','industrial_reduction_pct'})&f.keys():
        raise NeedInput('물질별 감축률과 2부제 활동 조건을 동시에 입력했습니다. 두 효과를 중복 적용하거나 한 값을 무시하지 않습니다. 새 대화에서 2부제 대상·면제·준수·순주행 조건으로 계산하거나, 물질별 감축률 시나리오만 선택해 주세요.')
    if f.get('traffic_recheck')=='mixed_policy':
        raise NeedInput('2부제와 사업장 조정은 대상·시행 일정·활동 변화가 서로 다릅니다. 현재 이 경로에서 두 정책을 합산하지 않습니다. 새 대화에서 각각 검토하거나 차량·사업장의 활동 감소 조건을 구분한 공동 비교가 필요합니다.')
    if f.get('traffic_recheck','').startswith('ambiguous_parameters:'):
        raise NeedInput('차량 참여·면제·준수·주행 조건에 여러 값 또는 범위가 있습니다. 적용할 한 값을 단위와 함께 다시 알려주세요.',field=f['traffic_recheck'].split(':')[1])
    if f.get('traffic_recheck')=='ambiguous_period':
        raise NeedInput('시행기간을 범위로 말씀하셨습니다. 적용할 기간 한 개를 알려주세요. 예: 한 달 동안, 또는 일주일 동안.')
    if f.get('traffic_recheck'):
        raise NeedInput('말씀하신 휴일·시간대·격주 조건은 아직 이 계산에 적용되지 않았습니다. 평일 전체 또는 매일 전체로 범위를 정하거나 세부 일정 자료가 필요합니다.',
            ['평일만 시행','매일 시행'],field='traffic_recheck')
    if not f.get('start'):raise NeedInput('정책을 시작할 날짜를 알려주세요. 평일 수와 달력 한 달의 실제 길이를 계산하겠습니다. 예: 2026년11월9일.',field='start')
    if not (f.get('traffic_months') or f.get('days')):
        raise NeedInput('차량 규제를 얼마나 시행할까요? 달력 기간과 실제 시행일을 구분합니다. 예: 한 달 동안, 또는 일주일 동안.')
    if not (f.get('traffic_week') or f.get('traffic_calendar')):raise NeedInput('평일에만 시행할까요, 주말을 포함해 매일 시행할까요?', ['평일만 시행','매일 시행'])
    try:
        schedule=active_schedule(f['start'],int(f.get('days') or 0),int(f.get('traffic_months') or 0),
                                 f.get('traffic_week'),f.get('traffic_calendar'))
    except ValueError as error:
        raise NeedInput(str(error)) from error
    if not f.get('traffic_scheme'):
        return dict(schedule,activity_pct=None,parameters={})
    if f.get('traffic_basis')!='screening_v1' and not all(k in f for k in PARAMS):
        raise NeedInput('2부제는 하루에 대상 번호판 절반을 제한하는 설계입니다. 실제 배출이50% 줄어든다는 뜻은 아닙니다. 대상 비중·면제율·준수율·순주행 감소율을 알려주세요. 예비 가정은 도로배출 전체 대상100%, 면제0%, 준수100%, 제한 차량의 순주행 감소100%입니다. 우회·비배기먼지 변화는 검증하지 못한 높은 참여 가정의 시나리오로 계산합니다.', [CONFIRM])
    p={key:f.get(key,default) for key,(_,default) in PARAMS.items()}
    pct=compliance_activity_pct(50,p['traffic_coverage_pct'],p['traffic_exempt_pct'],p['traffic_compliance_pct'],p['traffic_response_pct'])
    return dict(schedule,activity_pct=pct,parameters=p)
