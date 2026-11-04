"""Explicit retrospective windows, never silently truncate to available dates."""
from calendar import monthrange
from datetime import date
import re

ACCURACY=r'정확|오차|과소예측|포함률|얼마나.*(?:맞|달)|예측.*(?:실제|관측)|(?:실제|관측).*예측'
FULL=r'(?<!\d)(20\d{2})\s*(?:년\s*|[-./])(\d{1,2})\s*(?:월\s*|[-./])(\d{1,2})\s*일?'
MONTHS=r'(20\d{2})\s*년\s*(\d{1,2})\s*(?:월\s*(?:부터|~|에서|–|-)|[~–-])\s*(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월'


def period(text):
    full=list(re.finditer(FULL,text));monthly=list(re.finditer(MONTHS,text))
    try:
        if len(full)>2 or len(monthly)>1:raise ValueError('비교 기간 하나씩 지정해 주세요.')
        if len(full)==2:start,end=[date(*map(int,m.groups())) for m in full]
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
            elif year:start=date(int(year[1]),1,1);end=date(int(year[1]),12,31)
            else:return None,None
        if start>end:raise ValueError('종료일이 시작일보다 빠릅니다. 비교할 시작일·종료일을 다시 알려주세요.')
    except (ValueError,OverflowError) as exc:
        return None,str(exc) if str(exc).startswith(('비교 기간','종료일')) else '달력에 없는 날짜입니다. 비교할 기간을 다시 알려주세요.'
    return (start.isoformat(),end.isoformat()),None


def requested(text,context):
    if re.search(r'내일|오늘|모레|기준일',text):return False
    full=list(re.finditer(FULL,text))
    if len(full)==1 and not re.search(r'정확|오차|과소|포함률|모델.*비교|Timestral',text,re.I) and context.get('topic')!='review' and not re.search(r'(?:부터|~).*월.*일',text[full[0].end():]):return False
    return bool(re.search(ACCURACY,text) or re.search(MONTHS,text) or
        (context.get('topic')=='review' and (re.search(r'20\d{2}|고농도|포함|구간|과소|범위|실제|관측|평균|모델|정확',text) or text=='90% 기준으로 볼게요')))


def respond(state,text,resources,say):
    context=state['forecast_context'];context['topic']='review';context.pop('navigate',None)
    from .region_intake import resolve
    region,issue=resolve(text,resources.get('regions',[]))
    if region:context['region']=region
    elif issue:
        context.pop('region',None);return say(state,str(issue))
    window,error=period(text)
    if error:
        context.pop('review_window',None);return say(state,error)
    if window:context['review_window']=list(window)
    if not context.get('region'):return say(state,'어느 시도·시군구의 예측 정확도를 볼까요? 비교 기간은 보존했습니다.')
    if not context.get('review_window'):return say(state,'비교할 기간을 알려주세요. 예: 2026년1월부터4월까지. 로컬 학습·보정 밖2025-01-01~2026-10-31의 예측·관측 쌍을 비교할 수 있습니다.')
    try:
        from clicomap.reporting.forecast_review import build
        state['result']=build(context['region'],*context['review_window'],text)
    except (OSError,ValueError,KeyError,TypeError) as exc:return say(state,str(exc))
    state['clarification']=None;state['messages'].append(dict(role='assistant',content=state['result']['summary']));state['messages']=state['messages'][-40:]
    return state
