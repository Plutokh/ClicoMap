"""Explicit retrospective windows, never silently truncate to available dates."""
from calendar import monthrange
from datetime import date
import re

ACCURACY=r'정확|오차|편향|과소예측|과대예측|포함률|얼마나.*(?:맞|달)|예측.*(?:실제|관측)|(?:실제|관측).*예측'
FULL=r'(?<!\d)(20\d{2})\s*(?:년\s*|[-./])(\d{1,2})\s*(?:월\s*|[-./])(\d{1,2})\s*일?'
MONTHS=r'(20\d{2})\s*년\s*(\d{1,2})\s*(?:월\s*(?:부터|~|에서|–|-)|[~–-])\s*(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월'
MONTH_DAY_SPAN = re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*(?:부터|~|–|에서|-)\s*(\d{1,2})\s*일')
MISSING_DAYS = re.compile(r'보간|결측|빠진\s*날짜')


FUTURE_WINDOW = (r'(?:내년|내후년)(?:의)?\s*(?:(?:초|말|상반기|하반기|\d{1,2}\s*월)(?:의)?\s*)?'
                 r'(?:(?:대기\s*(?:질|농도)|PM\s*2[.]5|초미세먼지|미세먼지|농도)(?:의|를|가|는)?\s*)?(?:예측|전망|예보)')
EPISODE = re.compile(r'(?:이틀|사흘|나흘|\d+\s*일)\s*연속|연속\s*(?:이틀|사흘|나흘|\d+\s*일)')
REVIEW_DAYS = '하루씩 고농도 여부를 비교할게요'


def resolve_region(text,regions):
    from .region_intake import resolve
    from .novice_language import InputIssue
    region,issue=resolve(text,regions)
    if re.search(r'서울(?:특별시)?\s*(?:전체|25\s*(?:개\s*)?구)',text):
        if region or issue:return None,InputIssue('서울25구 전체와 특정 구 중 비교할 공간 범위를 하나로 알려주세요.','region')
        return 'SEOUL25',None
    return region,issue


def period(text,previous=None):
    if re.search(FUTURE_WINDOW,text,re.I):
        return None,'연간 미래 농도 전망은 현재 제공 범위 밖입니다. 예측 정확도는 같은 날짜의 예측과 관측을 비교합니다. 과거 비교를 원하시면 지역과 같은 기간을 알려주세요.'
    spans = list(MONTH_DAY_SPAN.finditer(text))
    if spans:
        years = set(re.findall(r'(?<!\d)(20\d{2})\s*년', text))
        if not years and previous and previous[0][:4] == previous[1][:4]:
            years.add(previous[0][:4])
        if len(spans) != 1 or len(years) != 1:
            return None, '같은 달에서 비교할 연도와 날짜 범위를 하나 알려주세요.'
        month, first, last = map(int, spans[0].groups())
        stated_months = {int(token) for token in re.findall(r'(?<!\d)(\d{1,2})\s*월', text)}
        if stated_months != {month} or first > last:
            return None, '같은 달의 시작일과 종료일을 순서대로 알려주세요.'
        try:
            year = int(years.pop())
            return (date(year, month, first).isoformat(), date(year, month, last).isoformat()), None
        except ValueError:
            return None, '달력에 없는 날짜입니다. 비교할 기간을 다시 알려주세요.'
    text=re.sub(r'(?<!\d)(20\d{2})[-./](\d{1,2})(?!\d|[-./]\d)',lambda m:m[1]+'년'+m[2]+'월',text)
    if len(re.findall(r'20\d{2}\s*년',text))==1 and len(re.findall(r'\d{1,2}\s*월',text))==1:
        # A region can sit between an explicitly stated year and month.
        text=re.sub(r'(20\d{2}\s*년)\s+[가-힣\s]{1,28}?(?:시|도|군|구)(?:의|에서|은|는)?\s+(?=\d{1,2}\s*월)',r'\1 ',text,count=1)
    if not re.search(r'20\d{2}',text) and re.search(r'\d{1,2}\s*월',text):
        if not previous or previous[0][:4]!=previous[1][:4]:return None,'월·일의 연도를 알려주세요. 이전 비교 기간에서 한 연도로 정할 수 없습니다.'
        at=re.search(r'\d{1,2}\s*월',text).start();text=text[:at]+previous[0][:4]+'년'+text[at:]
    full=list(re.finditer(FULL,text));monthly=list(re.finditer(MONTHS,text))
    try:
        if len(full)>2 or len(monthly)>1:raise ValueError('비교 기간 하나씩 지정해 주세요.')
        month_count=len(re.findall(r'\d{1,2}\s*월',text))
        if re.search(r'20\d{2}\s*년\s*\d{1,2}\s*(?:[,·와과]\s*\d{1,2}\s*)+월',text) or month_count>2 or (not full and not monthly and month_count>1):raise ValueError('비교 기간이 여러 개이거나 떨어진 월입니다. 연속 기간 하나씩 알려주세요. 중간 날짜를 임의로 포함하지 않습니다.')
        if len(full)==2:
            between=text[full[0].end():full[1].start()]
            if not re.search(r'부터|~|–|-|에서|to|through',between,re.I):raise ValueError('비교 기간의 두 날짜가 연속 범위인지 확인해 주세요. 서로 떨어진 두 날짜를 합치지 않습니다.')
            start,end=[date(*map(int,m.groups())) for m in full]
        elif len(full)==1:
            start=date(*map(int,full[0].groups()));tail=text[full[0].end():]
            short=re.search(r'^\s*(?:부터|~|에서|–|-)\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일',tail)
            if not short and re.search(r'^\s*(?:부터|~|에서|–|-)',tail):raise ValueError('비교 기간의 종료 날짜를 일까지 알려주세요. 시작 날짜 하루로 대신 계산하지 않습니다.')
            end=date(start.year,int(short[1]),int(short[2])) if short else start
        elif monthly:
            y,m,ey,em=monthly[0].groups();y,m,ey,em=int(y),int(m),int(ey or y),int(em)
            start=date(y,m,1);end=date(ey,em,monthrange(ey,em)[1])
        else:
            month=re.search(r'(20\d{2})\s*년\s*(\d{1,2})\s*월',text)
            year=re.search(r'(20\d{2})\s*년',text)
            if month:
                y,m=map(int,month.groups());start=date(y,m,1);end=date(y,m,monthrange(y,m)[1])
                if re.search(r'^\s*(?:부터|~|–|-)\s*\d',text[month.end():]):raise ValueError('비교 기간의 종료 월도 알려주세요. 시작 월만으로 대신 계산하지 않습니다.')
            elif year:start=date(int(year[1]),1,1);end=date(int(year[1]),12,31)
            else:return None,None
        if start>end:raise ValueError('종료일이 시작일보다 빠릅니다. 비교할 시작일·종료일을 다시 알려주세요.')
    except (ValueError,OverflowError) as exc:
        return None,str(exc) if str(exc).startswith(('비교 기간','종료일')) else '달력에 없는 날짜입니다. 비교할 기간을 다시 알려주세요.'
    return (start.isoformat(),end.isoformat()),None


def requested(text,context):
    if re.search(FUTURE_WINDOW,text,re.I):return True
    if MONTH_DAY_SPAN.search(text) and re.search(r'전망|예측|예보',text) and re.search(r'실제|관측|실측',text):return True
    if context.get('topic')=='review' and MISSING_DAYS.search(text):return True
    if (context.get('topic')=='review' or re.search(r'20\d{2}\s*년',text)) and re.search(r'미탐|오탐|놓친|놓쳤|경보|재현율|적중률|포착률|상한|하한|점\s*예측',text):return True
    if re.search(r'내일|오늘|모레|기준일',text):return False
    full=list(re.finditer(FULL,text))
    if len(full)==1 and not re.search(r'정확|오차|편향|과소|과대|포함률|모델.*비교|Timestral',text,re.I) and context.get('topic')!='review' and not re.search(r'(?:부터|~).*월.*일',text[full[0].end():]):return False
    return bool(re.search(ACCURACY,text) or re.search(MONTHS,text) or
        context.get('topic')=='review' and re.search(r'계산\s*시간|추론\s*시간|연산\s*비용|자료|지난\s*(?:주|달)|사흘|나흘|일주일|지연|늦|선형\s*회귀|최신\s*관측\s*유지|이틀\s*전|PM\s*2[.]5|초미세먼지|PM\s*10|NOx|NO2|SOx|SO2|NH3|VOC',text,re.I) or
        (context.get('topic')=='review' and (re.search(r'20\d{2}|\d{1,2}\s*월|고농도|급하강|급상승|P80|초과|이상|이하|미만|포함|구간|과소|과대|편향|범위|실제|관측|평균|모델|정확|기준|그래프|시계열|출력부|미세조정|Timestral|비선형|단독|가스|LSTM|GRU|ARIMA|Prophet|Chronos|TimesFM|평일|주말|공휴일|[월화수목금토일]요일|표로|수치로|같은\s*조건|다시\s*(?:검토|계산)',text,re.I) or text=='90% 기준으로 볼게요')))


def respond(state,text,resources,say):
    context=state['forecast_context']
    if text==REVIEW_DAYS:
        context.pop('episode_review',None)
    elif EPISODE.search(text) or context.get('episode_review'):
        context.update(topic='review',episode_review=True)
        region, issue=resolve_region(text,resources.get('regions',[]))
        if region:context['region']=region
        elif issue:context.pop('region',None)
        window,date_issue=period(text,context.get('review_window'))
        if window:context['review_window']=list(window)
        elif date_issue:context.pop('review_window',None)
        if issue or date_issue:return say(state,str(issue or date_issue))
        return say(state,'연속 구간 전체를 맞혔는지 평가하려면 첫날 전에 발행한 이틀치 예보가 필요합니다. 현재 연결된 일별 비교로는 날짜마다 그 전날의 예측을 실제 관측과 대조할 수 있습니다. 먼저 일별로 비교할까요?', [REVIEW_DAYS])
    from .regional_forecast_intake import should_handle,respond as regional_respond
    if should_handle(state,text,resources):return regional_respond(state,text,resources,say)
    if state['forecast_context'].pop('review_regional_mode',False):
        for key in ('availability','cost','decision'):state['forecast_context'].get('review_issues',{}).pop(key,None)
        if state['forecast_context'].get('review_display') in ('decision', 'tradeoff'):
            state['forecast_context']['review_display']='accuracy'
    from clicomap.planning.forecast_input_clock import recognizes as clock_requested
    if clock_requested(text) or state['forecast_context'].get('review_clock_mode') or state['forecast_context'].get('input_clock') or state['forecast_context'].get('focus_issue',{}).get('keys')==['input_clock']:
        from .forecast_input_clock_intake import respond as clock_respond
        return clock_respond(state,text,resources,say)
    context=state['forecast_context'];context['topic']='review';context.pop('navigate',None)
    region,region_issue=resolve_region(text,resources.get('regions',[]))
    if region:context['region']=region
    elif region_issue:context.pop('region',None)
    window,date_issue=period(text,context.get('review_window'))
    issues=context.setdefault('review_issues',{})
    if date_issue:
        context.pop('review_window',None);issues['date']=date_issue
    if window:
        context['review_window']=list(window);issues.pop('date',None)
    from clicomap.planning.forecast_review_focus import interpret
    previous_focus=context.get('review_focus');legacy_source=context.get('legacy_focus_source')
    if previous_focus is None and legacy_source:
        try:previous_focus,_=interpret(legacy_source)
        except ValueError as exc:context['focus_issue']=dict(prompt=str(exc),keys=getattr(exc,'keys',['subset','threshold','operator','measure','reference']))
    try:focus,stated=interpret(text,previous_focus)
    except ValueError as exc:
        context['focus_issue']=dict(prompt=str(exc),keys=getattr(exc,'keys',['subset','threshold','operator','measure','reference']))
        return say(state,str(exc))
    pending=context.get('focus_issue')
    if pending and not set(pending['keys']).issubset(stated):
        if pending['keys']==['input_clock']:context['review_focus']=focus
        return say(state,pending['prompt'])
    context.pop('focus_issue',None);context['review_focus']=focus
    if region_issue:return say(state,str(region_issue))
    if issues.get('date'):return say(state,issues['date'])
    if legacy_source and not window:
        old_window,old_issue=period(legacy_source,context.get('review_window'))
        if old_issue:return say(state,old_issue)
        if old_window and list(old_window)!=context.get('review_window'):return say(state,'이전 기록의 기간과 원문 날짜가 다릅니다. 새로 비교할 시작일·종료일을 알려주세요.')
    if not context.get('region'):
        prompt='어느 시도·시군구의 예측 정확도를 볼까요?'
        if context.get('review_window'):prompt+=' 입력한 비교 기간은 그대로 적용합니다.'
        return say(state,prompt)
    if not context.get('review_window'):return say(state,'비교할 기간을 알려주세요. 예: 2026년1월부터4월까지. 로컬 학습·보정 밖2025-01-01~2026-10-31의 예측·관측 쌍을 비교할 수 있습니다.')
    try:
        from clicomap.reporting.forecast_review import build
        state['result']=build(context['region'],*context['review_window'],text,focus=focus)
    except (OSError,ValueError,KeyError,TypeError) as exc:return say(state,str(exc))
    context.pop('legacy_focus_source',None)
    state['clarification']=None;state['messages'].append(dict(role='assistant',content=state['result']['summary']));state['messages']=state['messages'][-40:]
    return state
