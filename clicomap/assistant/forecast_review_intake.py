"""Explicit retrospective windows, never silently truncate to available dates."""
from calendar import monthrange
from copy import deepcopy
from datetime import date
import re

from .policy_dates import BoundCorrectionError, named_bounds, without_source_dates

ACCURACY=r'정확|오차|편향|과소예측|과대예측|포함률|얼마나.*(?:맞|달)|예측.*(?:실제|관측)|(?:실제|관측).*예측'
FULL=r'(?<!\d)(20\d{2})\s*(?:년\s*|[-./])(\d{1,2})\s*(?:월\s*|[-./])(\d{1,2})\s*일?'
MONTHS=r'(20\d{2})\s*년\s*(\d{1,2})\s*(?:월\s*(?:부터|~|에서|–|-)|[~–-])\s*(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월'
MONTH_DAY_SPAN = re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*(?:부터|~|–|에서|-)\s*(\d{1,2})\s*일')
MISSING_DAYS = re.compile(r'보간|결측|빠진\s*날짜')
AUDIT_DATA = re.compile(r'원\s*자료|원시\s*(?:예보|예측|관측|자료)|(?:검증|평가)\s*원장|검산')
AUDIT_TOPIC = re.compile(r'예보|예측|전망')
SAMPLE_CHANGE = re.compile(r'결측|누락|빠진\s*(?:날|표본)|(?:결과|예보|예측|관측)(?:가|이)?\s*없는\s*(?:날|일)')
RANKING_CHANGE = re.compile(r'(?:빼면|제외|빼고|전후|있을\s*때).{0,32}(?:순위|순서)')
MODEL_RUNTIME = re.compile(r'추론\s*시간|(?:예보|모델|모형)\s*(?:실행|계산)\s*시간')
SERVICE_RUNTIME = re.compile(r'(?:사용자|전체|서비스|체감|화면).{0,14}(?:응답|대기)\s*시간|(?:전체|체감)\s*시간')
DATED_REVIEW = re.compile(r'(?:하루\s*앞|일별|과거).{0,14}(?:예측|예보|전망).{0,42}(?:검토|비교|평가)')
VALIDATION_SCOPE = re.compile(
    r'(?:독립|홀드아웃|보정\s*밖)\s*(?:검증|평가|비교)'
    r'|(?:학습|훈련|보정).{0,35}(?:겹치|중복|사용하지\s*않|쓰지\s*않|기간\s*밖)'
    r'|(?:검증|평가)\s*(?:용\s*)?(?:값|자료|데이터).{0,24}(?:다시\s*적합|재\s*적합)'
    r'|(?:학습|훈련|보정)\s*(?:종료일|기간|일자|일)\s*(?:과|와|,|·).{0,45}(?:관측일|예보\s*생성일)'
)
FIT_DATE = r'20\d{2}(?:[-./]\d{1,2}(?:[-./]\d{1,2})?|\s*년(?:\s*\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?)?)(?![\d./-])'
FIT_DATE_SPAN = re.compile(
    r'(?<![가-힣])(?:학습|훈련|(?:모형|모델)\s*선택|(?:구간\s*)?보정)'
    r'\s*(?:기간|연도|(?:시작|종료|마감)\s*(?:일자|일|월)?)?\s*(?:은|는|이|가|[:：=])?'
    rf'\s*{FIT_DATE}(?:\s*(?:~|–|부터)\s*{FIT_DATE})?\s*(?:까지)?'
)
MONTH_SWITCH = re.compile(r'(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월\s*(?:에서|대신|말고)\s*'
                          r'(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월\s*(?:(?:로|으로)\s*'
                          r'(?:바꾸|바꿔|바꿀|바뀌|변경|옮기|옮겨|수정|볼|봐|다시)|(?:을|를)\s*(?:볼|봐|검토))')
INPUT_DATE_QUESTION = re.compile(r'(?:예보|예측|관측|입력|자료|데이터).{0,14}(?:기준일|입력일|마감일|마지막\s*관측일)')
GRAPH_JOIN = re.compile(r'(?:같은|하나의|한)\s*그래프.{0,22}(?:같이|표시|겹|비교)|(?:겹쳐|나란히).{0,12}(?:그래프|시계열)')
OTHER_SPECIES = re.compile(r'PM\s*10|\b(?:NO[2x]|SO[2x]|CO2?|NH3|VOC)\b|미세먼지\s*PM10|질소산화물|황산화물|암모니아',re.I)


FUTURE_WINDOW = (r'(?:내년|내후년)(?:의)?\s*(?:(?:초|말|상반기|하반기|\d{1,2}\s*월)(?:의)?\s*)?'
                 r'(?:(?:대기\s*(?:질|농도)|PM\s*2[.]5|초미세먼지|미세먼지|농도)(?:의|를|가|는)?\s*)?(?:예측|전망|예보)')
EPISODE = re.compile(r'(?:이틀|사흘|나흘|\d+\s*일)\s*연속|연속\s*(?:이틀|사흘|나흘|\d+\s*일)')
REVIEW_DAYS = '고농도였던 날의 예측과 관측을 비교할게요'
DAILY_CHOICE = re.compile(r'(?:(?:그럼|그러면|네)[, ]+)?(?:하루씩|일별로|날짜별로)\s*'
                          r'(?:고농도\s*여부를\s*)?(?:비교(?:할게요|해\s*(?:줘요?|주세요))|볼게요|봐\s*(?:줘요?|주세요))[.!]?')


def chooses_daily_review(text):
    return text==REVIEW_DAYS or bool(DAILY_CHOICE.fullmatch(text))


def asks_audit_data(text, context):
    return bool(
        (context.get('topic') == 'review' or AUDIT_TOPIC.search(text))
        and (AUDIT_DATA.search(text) or (SAMPLE_CHANGE.search(text) and RANKING_CHANGE.search(text)))
    )


def compares_runtime_scope(text, context):
    return bool(MODEL_RUNTIME.search(text) and SERVICE_RUNTIME.search(text)
                and (context.get('topic') == 'review' or AUDIT_TOPIC.search(text)))


def resolve_region(text,regions):
    from .region_intake import resolve
    from .novice_language import InputIssue
    region,issue=resolve(text,regions)
    if re.search(r'서울(?:특별시)?\s*(?:전체|25\s*(?:개\s*)?구)',text):
        if region or issue:return None,InputIssue('서울25구 전체와 특정 구 중 비교할 공간 범위를 하나로 알려주세요.','region')
        return 'SEOUL25',None
    return region,issue


def evaluation_calendar(text):
    """Leave explicitly labelled fitting dates out of the scoring calendar."""
    return FIT_DATE_SPAN.sub(lambda span: ' ' * len(span.group()), text)


def month_switch(text, previous):
    """Require an unambiguous old and new calendar month for a replacement."""
    text = evaluation_calendar(text)
    edits = list(MONTH_SWITCH.finditer(text))
    if not edits:
        return None, None
    if len(edits) != 1 or re.match(r'\s*(?:하)?지\s*(?:않|말|마)',text[edits[0].end():]):
        return None, '바꿀 평가 월을 하나로 알려주세요. 기존 기간은 보관했습니다.'
    edit = edits[0]
    old_year, old_month, new_year, new_month = edit.groups()
    declared = [(int(y),int(m)) for y,m in re.findall(r'(20\d{2})\s*년\s*(\d{1,2})\s*월',text[:edit.start()])]
    if len(declared) > 1:
        return None, '변경 전 평가 월이 여러 개입니다. 연도와 월을 하나씩 알려주세요.'
    old_year = old_year or (declared[0][0] if declared else previous[0][:4] if previous else None)
    if old_year is None:
        return None, '바꾸기 전 비교의 연도도 알려주세요.'

    def bounds(year, month):
        year, month = int(year), int(month)
        return (date(year,month,1).isoformat(), date(year,month,monthrange(year,month)[1]).isoformat())

    try:
        before, after = bounds(old_year,old_month), bounds(new_year or old_year,new_month)
        stated_before = bounds(*declared[0]) if declared else None
    except ValueError:
        return None, '달력에 없는 월입니다. 변경 전과 변경 후의 연도·월을 알려주세요.'
    if (previous and tuple(previous) != before) or (stated_before and stated_before != before):
        return None, '말씀하신 변경 전 월이 현재 평가 기간과 다릅니다. 새로 볼 연도·월을 직접 알려주세요.'
    return (before,after), None


def finish_review(result,text,edit):
    from clicomap.planning.forecast_review_focus import compare_count_request
    from clicomap.reporting.forecast_review_change import attach_calendar,attach_counts

    if INPUT_DATE_QUESTION.search(text):
        attach_calendar(result,edit[0] if edit else None)
    if result['document'].get('focus',{}).get('subset')=='absolute' and (before := compare_count_request(text)):
        attach_counts(result,before)
    notes = []
    if GRAPH_JOIN.search(text):
        notes.append('같은 그래프에 놓으려면 두 기록의 지역과 PM2.5 단위, 예측 대상일, 마지막 관측일 기준을 맞춰야 합니다. '
                     '날짜와 지역이 겹치는 구간에서 관측·예측을 대조하고, 비교 기간이나 모형이 다르면 각각의 범례를 붙입니다. '
                     '현재 기록의 시계열을 열었습니다. 앞서 본 기록을 대조하려면 기록에서 해당 분석을 골라주세요.')
    if VALIDATION_SCOPE.search(text):
        document = result['document']
        lineage = document.get('lineage', {})
        if (end := lineage.get('calibration_end')) and end < document['start']:
            notes.append(f'로컬 구간 보정은 {end}에 끝났습니다. 이 기간은 보관된 예측과 관측만 대조했으며 '
                         '평가 관측값으로 다시 적합하지 않았습니다. 사전학습 자료의 중복과 당시 예보 공개 시각은 확인되지 않았습니다.')
    return '\n\n'.join(notes)


class ReviewBoundError(ValueError):
    def __init__(self, role, prompt):
        super().__init__(prompt)
        self.role = role


def review_bounds(text):
    """Return only evaluation bounds, excluding explicitly labelled evidence dates."""
    calendar,_ = without_source_dates(text)
    return tuple(named_bounds(calendar,scope=r'평가|비교|검토',contextual=True))


def resolve_review_bounds(bounds, previous):
    """Resolve calendar months to their edges, retaining unmentioned saved bounds."""
    def boundary(bound, anchor):
        role = bound.role
        label = '평가 시작일' if role=='start' else '평가 종료일'
        if role=='start' and bound.year_offset is not None:
            raise ReviewBoundError(role,'평가 시작일의 연도를 숫자로 알려주세요.')
        year = bound.year
        if bound.year_offset is not None:
            relative_year = anchor.year+bound.year_offset
            if year is not None and year!=relative_year:
                raise ReviewBoundError(role,'종료 연도와 같은 해·다음 해 표현이 다릅니다. 평가 종료일을 알려주세요.')
            year = relative_year
        if year is None and anchor:
            year = anchor.year
        if year is None:
            raise ReviewBoundError(role,f'{label}의 연도를 알려주세요.')
        try:
            day = bound.day if bound.day is not None else 1 if role=='start' else monthrange(year,bound.month)[1]
            return date(year,bound.month,day)
        except ValueError:
            raise ReviewBoundError(role,f'달력에 없는 날짜입니다. {label}을 알려주세요.') from None

    selected = {}
    for bound in bounds:
        existing = selected.get(bound.role)
        if existing and (existing.year,existing.month,existing.day,existing.year_offset)!=(bound.year,bound.month,bound.day,bound.year_offset):
            name = '시작일' if bound.role=='start' else '종료일'
            raise ReviewBoundError(bound.role,f'평가 {name}이 여러 개입니다. 적용할 날짜 하나를 알려주세요.')
        selected[bound.role] = bound
    old_start,old_end = map(date.fromisoformat,previous) if previous else (None,None)
    if 'start' not in selected and not old_start:
        raise ReviewBoundError('start','평가 시작일을 연도와 함께 알려주세요.')
    if 'end' not in selected and not old_end:
        raise ReviewBoundError('end','평가 종료일을 알려주세요.')
    first = boundary(selected['start'],old_start) if 'start' in selected else old_start
    if 'end' in selected:
        bound = selected['end']
        anchor = first if bound.year_offset is not None or 'start' in selected else old_end or first
        last = boundary(bound,anchor)
    else:
        last = old_end
    if first>last:
        invalid = 'end' if 'end' in selected else 'start'
        name = '종료일' if invalid=='end' else '시작일'
        raise ReviewBoundError(invalid,f'종료일이 시작일보다 빠릅니다. 평가 {name}을 다시 알려주세요.')
    return first.isoformat(),last.isoformat()


def period(text,previous=None):
    if re.search(FUTURE_WINDOW,text,re.I):
        return None,'연간 미래 농도 전망은 현재 제공 범위 밖입니다. 예측 정확도는 같은 날짜의 예측과 관측을 비교합니다. 과거 비교를 원하시면 지역과 같은 기간을 알려주세요.'
    edit, issue = month_switch(text,previous)
    if edit or issue:
        return edit[1] if edit else None, issue
    text = evaluation_calendar(text)
    try:
        if bounds:=review_bounds(text):
            return resolve_review_bounds(bounds,previous),None
    except (ReviewBoundError,BoundCorrectionError) as exc:
        return None,str(exc)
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
    adjacent = re.search(r'(20\d{2}\s*년\s*)(\d{1,2})\s*월\s*(?:과|와|및)\s*(\d{1,2})\s*월(?!\s*\d)', text)
    if adjacent and int(adjacent[3]) == int(adjacent[2]) + 1:
        text = text[:adjacent.start()] + f'{adjacent[1]}{adjacent[2]}월부터 {adjacent[3]}월' + text[adjacent.end():]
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
    if asks_audit_data(text, context) or compares_runtime_scope(text, context):return True
    if DATED_REVIEW.search(text) and re.search(r'20\d{2}',text):return True
    if VALIDATION_SCOPE.search(text) and (context.get('topic')=='review' or re.search(r'예보|예측|전망',text)):
        return True
    if context.get('topic')=='review' and (MONTH_SWITCH.search(text) or INPUT_DATE_QUESTION.search(text)):return True
    if context.get('topic')=='review' and re.search(r'기존\s*기상|기상\s*선택',text):return True
    if MONTH_DAY_SPAN.search(text) and re.search(r'전망|예측|예보',text) and re.search(r'실제|관측|실측',text):return True
    if context.get('topic')=='review' and MISSING_DAYS.search(text):return True
    if (context.get('topic')=='review' or re.search(r'20\d{2}\s*년',text)) and re.search(r'미탐|오탐|놓친|놓쳤|경보|재현율|적중률|포착률|상한|하한|점\s*예측',text):return True
    if re.search(r'내일|오늘|모레|기준일',text):return False
    full=list(re.finditer(FULL,text))
    if len(full)==1 and not re.search(r'정확|오차|편향|과소|과대|포함률|모델.*비교|Timestral',text,re.I) and context.get('topic')!='review' and not re.search(r'(?:부터|~).*월.*일',text[full[0].end():]):return False
    return bool(re.search(ACCURACY,text) or re.search(MONTHS,text) or
        context.get('topic')=='review' and re.search(r'계산\s*시간|추론\s*시간|연산\s*비용|자료|지난\s*(?:주|달)|사흘|나흘|일주일|지연|늦|선형\s*회귀|최신\s*관측\s*유지|이틀\s*전|PM\s*2[.]5|초미세먼지|PM\s*10|NOx|NO2|SOx|SO2|NH3|VOC',text,re.I) or
        (context.get('topic')=='review' and (re.search(r'20\d{2}|\d{1,2}\s*월|고농도|급하강|급상승|P80|초과|이상|이하|미만|포함|구간|과소|과대|편향|범위|실제|관측|평균|모델|정확|기준|그래프|시계열|출력부|미세조정|Timestral|비선형|단독|가스|LSTM|GRU|ARIMA|Prophet|Chronos|TimesFM|평일|주말|공휴일|[월화수목금토일]요일|표로|수치로|같은\s*조건|다시\s*(?:검토|계산)',text,re.I) or text=='90% 기준으로 볼게요')))


def respond(state,text,resources,say,*,config=None):
    context=state['forecast_context']
    daily_from_episode = bool(context.get('episode_review') and chooses_daily_review(text))
    if daily_from_episode:
        if issues:=context.get('episode_issues'):
            return say(state,' '.join(issues.values()))
        context.pop('episode_review',None)
        context.pop('episode_issues',None)
    elif EPISODE.search(text) or context.get('episode_review'):
        from .provider import ProviderError
        from .regional_forecast_intake import confirm_inputs

        regions=resources.get('regions',[])
        region,issue=resolve_region(text,regions)
        window,date_issue=period(text,context.get('review_window'))
        context.update(topic='review',episode_review=True)
        issues=context.setdefault('episode_issues',{})
        for key,error in (('region',issue),('window',date_issue)):
            if error:
                issues[key]=str(error)
        if issue or date_issue:
            return say(state,str(issue or date_issue))
        if config is not None:
            try:
                confirm_inputs(state,text,region,window,None,None,{},False,config)
            except ProviderError as error:
                state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
                if region:
                    issues['region']='사용할 비교 지역을 다시 알려주세요.'
                if window:
                    issues['window']='사용할 비교 기간을 다시 알려주세요.'
                return say(state,str(error)+' 바꾸려는 지역 또는 기간을 다시 알려주세요.')
        if region:
            context['region']=region
            issues.pop('region',None)
        if window:
            context['review_window']=list(window)
            issues.pop('window',None)
        if issues:
            return say(state,' '.join(issues.values()))
        label = '서울 25개 구' if context.get('region')=='SEOUL25' else next(
            (item['name'] for item in regions if item['code']==context.get('region')),None)
        dates = ' ~ '.join(context.get('review_window') or ())
        scope = ' · '.join(filter(None,(label,dates)))
        note = f'{scope}의 검토 조건을 확인했습니다. ' if scope else ''
        return say(state,note+'연속 구간을 같은 발행 시점의 예보로 검증한 결과는 제공 범위 밖입니다. '
                   '대신 실제로 고농도였던 날의 보관 예측값과 관측값을 비교할 수 있습니다. 당시 예보의 발행 시각은 확인되지 않았습니다.', [REVIEW_DAYS])
    from .regional_forecast_intake import should_handle,respond as regional_respond
    if should_handle(state,text,resources):
        return regional_respond(state,text,resources,say,config=config,daily_from_episode=daily_from_episode)
    if state['forecast_context'].pop('review_regional_mode',False):
        for key in ('availability','cost','decision'):state['forecast_context'].get('review_issues',{}).pop(key,None)
        if state['forecast_context'].get('review_display') in ('decision', 'tradeoff', 'clock_accuracy'):
            state['forecast_context']['review_display']='accuracy'
    from clicomap.planning.forecast_input_clock import recognizes as clock_requested
    if clock_requested(text) or state['forecast_context'].get('review_clock_mode') or state['forecast_context'].get('input_clock') or state['forecast_context'].get('focus_issue',{}).get('keys')==['input_clock']:
        from .forecast_input_clock_intake import respond as clock_respond
        return clock_respond(state,text,resources,say,config=config)
    context=state['forecast_context'];before=deepcopy(context);context['topic']='review';context.pop('navigate',None)
    region,region_issue=resolve_region(text,resources.get('regions',[]))
    if region:context['region']=region
    elif region_issue:context.pop('region',None)
    edit,_=month_switch(text,before.get('review_window'))
    window,date_issue=period(text,before.get('review_window'))
    issues=context.setdefault('review_issues',{})
    if date_issue:
        context.pop('review_window',None);issues['date']=date_issue
    if window:
        context['review_window']=list(window);issues.pop('date',None)
    selected_other = any(not re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|제외|아니|빼)',text[hit.end():])
                         for hit in OTHER_SPECIES.finditer(text))
    if selected_other:
        issues['pollutant']='이 지역의 과거 예측 검토에는 PM2.5 관측·예측이 연결되어 있습니다. 요청한 물질은 별도 검증 원장이 필요합니다.'
    elif re.search(r'PM\s*2[.]5|초미세먼지',text,re.I):
        issues.pop('pollutant',None)
    from clicomap.planning.forecast_review_focus import compare_count_request, interpret
    previous_focus=context.get('review_focus');legacy_source=context.get('legacy_focus_source')
    if previous_focus is None and legacy_source:
        try:previous_focus,_=interpret(legacy_source)
        except ValueError as exc:context['focus_issue']=dict(prompt=str(exc),keys=getattr(exc,'keys',['subset','threshold','operator','measure','reference']))
    try:focus,stated=interpret(REVIEW_DAYS if daily_from_episode else text,previous_focus)
    except ValueError as exc:
        context['focus_issue']=dict(prompt=str(exc),keys=getattr(exc,'keys',['subset','threshold','operator','measure','reference']))
        return say(state,str(exc))
    pending=context.get('focus_issue')
    if pending and not set(pending['keys']).issubset(stated):
        if pending['keys']==['input_clock']:context['review_focus']=focus
        return say(state,pending['prompt'])
    context.pop('focus_issue',None);context['review_focus']=focus
    if message := issues.get('pollutant'):
        return say(state,message,['PM2.5 기준으로 검토할게요'])
    if config is not None and not region_issue and not issues.get('date'):
        from .provider import ProviderError
        from .regional_forecast_intake import confirm_inputs

        try:
            used_focus = {key:focus[key] for key in ('subset','threshold','operator') if 'threshold' in stated}
            if used_focus and (prior_threshold:=compare_count_request(text)):
                used_focus['criteria_before']=prior_threshold
            if 'reference' in stated:
                used_focus['reference']=focus['reference']
            if 'view' in stated and GRAPH_JOIN.search(text):
                used_focus['view']=focus['view']
            confirm_inputs(state,text,region,window,None,None,used_focus,False,config)
        except ProviderError as error:
            state['forecast_context']=before
            state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
            return say(state,str(error)+' 바꾸려는 지역·기간 또는 농도 기준을 다시 알려주세요.')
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
    if not context.get('review_window'):
        prompt = '비교할 기간을 알려주세요. 로컬 학습·보정 밖 2025-01-01~2026-10-31의 예측·관측 쌍을 비교할 수 있습니다.'
        if VALIDATION_SCOPE.search(text):
            prompt += ' 계산 기록에는 로컬 학습·보정 기간과 실제 평가 대상일을 나눠 표시합니다. 당시 예보 공개 시각은 확인되지 않았습니다.'
        return say(state,prompt)
    try:
        from clicomap.reporting.forecast_review import build
        state['result']=build(context['region'],*context['review_window'],text,focus=focus)
    except (OSError,ValueError,KeyError,TypeError) as exc:return say(state,str(exc))
    context.pop('legacy_focus_source',None)
    note = finish_review(state['result'],text,edit)
    answer = '\n\n'.join(filter(None,(note,state['result']['summary'])))
    state['clarification']=None;state['messages'].append(dict(role='assistant',content=answer));state['messages']=state['messages'][-40:]
    return state
