"""Apply source-backed changes to a confirmed vehicle scenario together."""

import math
import re
from dataclasses import dataclass
from datetime import date, timedelta

from .calendar_count_question import CLEAR_EXCLUSION, EXCLUDE, EXCLUDED_DATES, FULL_DATE, _token
from .conversation_state import archive_result, retain_turn
from .extraction_grounding import DAILY_COST_BASIS, MONEY_NUM, find_money, grounded_numeric
from .policy_dates import (BOUND_PRECISION, BOUND_ROLES, DATE_ATTACH, YEAR_HINT, BoundCorrectionError, NamedBound,
                           leading_answer, named_bounds, withdraw_window_edit, without_source_dates)
from .provider import ProviderError
from .source_selection import select


TAIL = (r'\s*(?:씩\s*)?(?:으로|로)?\s*(?:(?:바꿔|변경해|수정해|추가해|정해|해|적용해|'
        r'입니다|이에요|예요|이요|요)\s*(?:줘요?|주세요|세요|요)?)?')
LINK = r'\s*(?:이고|이며|이랑|하고|합니다|에다가|바꾸고|변경하고|수정하고|유지하고)?\s*[,，;.!?。！？]*\s*(?:그리고|또한|또|그리고는)?\s*'
PREFIX = re.compile(r'\s*(?:(?:그럼|그러면|이어서|그리고|또한)\s+)?(?:(?:그|같은|기존)\s*(?:분석|계산|조건)(?:에서|으로)?\s*[,，]?)?\s*')
COST_LABELS = dict(investment='초기비',operating='일 운영비',savings='일 절감액')
COST_LABEL = dict(investment=r'초기비(?:용)?|설치비|준비비',
                  operating=DAILY_COST_BASIS+r'\s*운영비',savings=DAILY_COST_BASIS+r'\s*절감액')
RECURRING = dict(operating='운영비',savings='절감액')
BOUND_SCOPE = r'시행|규제|정책'
BOUND_PREFIX = rf'(?:(?:{BOUND_SCOPE})\s*)?'
BOUND_TAIL = rf'\s*(?:(?:{BOUND_PRECISION})\s*(?:만)?{DATE_ATTACH}|(?:만)?{DATE_ATTACH}(?=(?:(?:{YEAR_HINT})\s*)?\d))'
START = rf'{BOUND_PREFIX}(?:{BOUND_ROLES["start"]}){BOUND_TAIL}'
END = rf'{BOUND_PREFIX}(?:{BOUND_ROLES["end"]}){BOUND_TAIL}'
PERIOD = r'(?:(?:기존|같은)\s*)?(?:(?:달력|시행|평가)\s*)?기간'+DATE_ATTACH
WINDOW_KEYS = {'start','calendar_end','traffic_period'}
CLAUSE = re.compile(r'(?P<clear>'+CLEAR_EXCLUSION.pattern+r')|(?P<dates>'+EXCLUDE.pattern+r')|'
                    r'(?<![가-힣\d])(?P<start>'+START+r')|(?<![가-힣\d])(?P<calendar_end>'+END+r')|'
                    r'(?<![가-힣\d])(?P<traffic_period>'+PERIOD+r')|'
                    r'(?<![가-힣\d])(?P<investment>'+COST_LABEL['investment']+r')|'
                    r'(?<![가-힣\d])(?P<operating>(?:'+DAILY_COST_BASIS+r'\s*)?운영비)|'
                    r'(?<![가-힣\d])(?P<savings>(?:'+DAILY_COST_BASIS+r'\s*)?절감액)')
AMOUNT = MONEY_NUM+r'\s*(?:원|억)'
COST_ATTACH = r'\s*(?:은|는|이|가|을|를|도|만|:|=)?\s*'
MONEY_TAIL = re.compile(COST_ATTACH+AMOUNT+TAIL+LINK)
PENDING_COST_TAIL = re.compile(COST_ATTACH+r'(?P<amount>'+AMOUNT+r')?'+TAIL+LINK)
DATE_TAIL = re.compile(TAIL+LINK)
DAY_COUNT = re.compile(r'(?P<days>[0-9]{1,4})\s*일(?:\s*(?:동안|간))?(?![0-9])')
KEEP_DURATION = re.compile(r'\s*(?:은|는|을|를)?\s*(?:그대로\s*)?(?:유지(?:해(?:\s*줘요?|\s*주세요)?|하고|할게요)?|그대로(?:로)?)(?:요)?'+LINK)
CLEAR_TAIL = re.compile(r'\s*(?:애고|애|애줘|애주세요|줘|주세요|어요?|습니다|해줘|해\s*주세요)?'+LINK)
CANCEL = re.compile(r'(?:이번\s*)?(?:조건\s*)?(?:변경|수정)(?:은|을)?\s*(?:취소|그만)(?:할게요|해줘|해\s*주세요|요)?[.!?]?')
REPLY_BASIS = '(?:'+DAILY_COST_BASIS+r'|하루에|일일)'
DAILY_REPLY = re.compile(r'(?:(?:네|예)[,\s]+)?'+REPLY_BASIS+r'\s*(?:기준|단위)?\s*(?:은|는)?\s*'
                         r'(?P<amount>'+AMOUNT+r')?'+TAIL+r'\s*[.!?。！？]*\s*')
UNIT_REPLY = re.compile(r'(?:(?:네|예|아니요)[,\s]+)?(?:'+REPLY_BASIS+r'|매월|월간|월|연간|매년|연|총액)\s*'
                        r'(?:(?:기준|단위)\s*|'+AMOUNT+r')?'
                        r'(?:\s*(?:은|이|는)?\s*아니(?:에요|예요|라고요))?'+TAIL+LINK)
UNLABELED_REPLY = re.compile(r'(?:'+AMOUNT+r'|'+EXCLUDED_DATES.pattern+r')'+TAIL+LINK)
BOUND_DAY_REPLY = re.compile(r'(?:(?P<month>\d{1,2})\s*월\s*)?(?P<day>\d{1,2})\s*일'+TAIL+LINK)
BOUND_YEAR_REPLY = re.compile(r'(?P<year>\d{4})\s*년(?:도)?'+TAIL+LINK)
PENDING = 'traffic_calendar_pending_edit'
PROMPTS = {
    'start':'바꿀 시행 시작일을 연·월·일로 알려주세요.',
    'calendar_end':'바꿀 시행 종료일을 연·월·일로 알려주세요.',
    'traffic_period':'적용할 달력 기간을 일 단위로 알려주세요. 예를 들어 “기간은 30일”입니다.',
    'window_choice':'적용할 종료일이나 달력 기간 중 하나를 알려주세요.',
    'traffic_calendar':'제외할 날짜를 연·월·일로 알려주세요. 예를 들어 “제외일은 2027-01-14”라고 답할 수 있어요.',
    'investment':'설치할 때 한 번 드는 비용을 알려주세요. 예를 들어 “초기비 700만원”이라고 답할 수 있어요.',
    'operating':'시행하는 날 하루에 드는 운영비를 알려주세요. 예를 들어 “일 운영비 20만원”이라고 답할 수 있어요.',
    'savings':'시행하는 날 하루에 줄어드는 비용을 알려주세요. 예를 들어 “일 절감액 2만원”이라고 답할 수 있어요.',
}
LABELS = {'start':'시행 시작일','calendar_end':'시행 종료일','traffic_period':'달력 기간',
          'traffic_calendar':'시행 제외일', **COST_LABELS}
SEPARATE = '기존 계산은 유지했어요. 시작일·종료일·제외일처럼 바꿀 항목 이름과 값을 함께 알려주세요.'


class WindowEditError(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Clause:
    kind: str
    start: int
    end: int
    bound: NamedBound | None = None


def _bounds(text):
    return named_bounds(text,scope=BOUND_SCOPE,allow_unscoped=True)


def _clauses(text, offset=0):
    calendar,_ = without_source_dates(text)
    bounds = [Clause('start' if bound.role=='start' else 'calendar_end',*bound.span,bound)
              for bound in _bounds(calendar) if bound.span[0]>=offset]
    markers = [Clause(match.lastgroup,*match.span()) for match in CLAUSE.finditer(text,offset)
               if not any(bound.start<=match.start()<bound.end for bound in bounds)]
    return sorted([*bounds,*markers],key=lambda clause:clause.start)


def daily_cost_value(key, field_quote, reply_quote):
    """Resolve an explicitly named cost with a later per-day answer."""
    label = RECURRING.get(key)
    if not label or not field_quote.startswith(label) or not (field:=PENDING_COST_TAIL.fullmatch(field_quote[len(label):])):
        return None
    reply = DAILY_REPLY.fullmatch(reply_quote)
    if not reply:
        return None
    amount = reply['amount'] or field['amount']
    try:
        value = find_money('금액 '+amount,'금액') if amount is not None else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) and value >= 0 else None


def _short_cost_reply(pending, text):
    missing = pending.get('missing',[])
    if len(missing)!=1 or not (source:=pending.get('cost_sources',{}).get(missing[0])):
        return {}
    key = missing[0]
    if (value:=daily_cost_value(key,source['field_quote'],text)) is None:
        return {}
    return {key:(value,text)}


def _window_value(key, remainder):
    if key=='traffic_period':
        span = DAY_COUNT.match(remainder)
        tail = remainder[span.end():] if span else remainder
        if KEEP_DURATION.fullmatch(tail):
            return dict(mode='keep',days=int(span['days']) if span else None)
        if span and DATE_TAIL.fullmatch(tail):
            return dict(mode='set',days=int(span['days']))
    elif (span:=FULL_DATE.match(remainder)) and DATE_TAIL.fullmatch(remainder[span.end():]):
        try:
            return _token(span[0])
        except ValueError:
            return None
    return None


def _role_quote(key, text):
    withdrawal = withdraw_window_edit(text)
    clauses = _clauses(text,withdrawal[1] if withdrawal else 0)
    for index, marker in enumerate(clauses):
        if marker.kind==key:
            end = clauses[index+1].start if index+1<len(clauses) else len(text)
            return text[marker.start:end].strip()
    return None


def _bound_control(key, bound, *, replied_month=None, replied_day=None):
    """Retain a relative date as an instruction for the confirmed interval."""
    month,day = replied_month or bound.month,replied_day or bound.day
    if day is None or key=='start' and bound.year_offset is not None:
        return None
    try:
        parsed = date(bound.year or 2000,month,day)
    except ValueError:
        return None
    if bound.year and bound.year_offset is None:
        return parsed.isoformat()
    if bound.year_offset is not None or replied_day is not None:
        return dict(year=bound.year,month=month,day=day,offset=bound.year_offset or 0)
    return None


def _followup_bound_value(key, quote, text):
    if value:=_window_value(key,text):
        return value
    bound = next(_bounds(quote),None)
    if bound and bound.day is not None and bound.year is None and bound.year_offset is None:
        if year:=BOUND_YEAR_REPLY.fullmatch(text):
            try:
                return date(int(year['year']),bound.month,bound.day).isoformat()
            except ValueError:
                return None
    if bound and (named:=next(_bounds(text),None)) and named.role==bound.role and named.month==bound.month:
        if (named.day is not None and named.year is None and named.year_offset is None
                and PREFIX.fullmatch(text[:named.span[0]]) and DATE_TAIL.fullmatch(text[named.span[1]:])):
            return _bound_control(key,bound,replied_day=named.day)
    reply = BOUND_DAY_REPLY.fullmatch(text)
    if not bound or not reply or bound.day is not None and bound.year_offset is None:
        return None
    return _bound_control(key,bound,replied_month=int(reply['month']) if reply['month'] else None,
                          replied_day=int(reply['day']))


def _short_date_reply(pending, text):
    if not (source:=pending.get('date_source')):
        return {}
    key = next((item for item in pending.get('missing',[]) if item in ('start','calendar_end')),None)
    if key is None:
        return {}
    value = _followup_bound_value(key,source['field_quote'],text)
    return {key:(value,text)} if value else {}


def window_source_matches(key, value, quote, text, *, context=None):
    if context:
        original = _role_quote(key,context['field_message'])
        return (key in ('start','calendar_end') and quote in text and original==context['field_quote']
                and _followup_bound_value(key,original,quote)==value and value is not None)
    parsed = _candidates(text,{'excluded':[]},cost_editable=True,start=_named_clause_start(text))
    return bool(parsed and parsed[0].get(key)==(value,quote))


def edited_window(base_start, base_end, controls):
    """Resolve named date edits without treating exclusion dates as bounds."""
    from clicomap.planning.integrated_policy import DATED_DAY_LIMIT

    def resolve_date(key,fallback,anchor):
        value = controls.get(key,fallback)
        if isinstance(value,str):
            return date.fromisoformat(value)
        year = anchor.year+value['offset']
        label = LABELS[key]
        if value['year'] is not None and value['year']!=year:
            raise WindowEditError(key,f'{label}의 연도와 같은 해·다음 해 표현이 다릅니다. 적용할 연도를 알려주세요.')
        try:
            return date(year,value['month'],value['day'])
        except ValueError:
            raise WindowEditError(key,f'{year}년 {value["month"]}월에는 {value["day"]}일이 없습니다. {label}을 다시 알려주세요.') from None

    start = resolve_date('start',base_start,date.fromisoformat(base_start))
    last = resolve_date('calendar_end',base_end,start)
    period = controls.get('traffic_period')
    if period:
        old_days = (date.fromisoformat(base_end)-date.fromisoformat(base_start)).days+1
        days = period['days']
        if period['mode']=='keep':
            if days is not None and days!=old_days:
                raise WindowEditError('traffic_period',
                                      f'기존 달력 기간은 {old_days}일입니다. 유지할지, 새 기간으로 바꿀지 알려주세요.')
            days = old_days
        if not 1<=days<=DATED_DAY_LIMIT:
            raise WindowEditError('traffic_period',f'달력 기간은 1~{DATED_DAY_LIMIT}일로 알려주세요.')
        try:
            derived = start+timedelta(days=days-1)
        except OverflowError:
            raise WindowEditError('traffic_period','달력에서 지원하는 종료일과 기간을 알려주세요.') from None
        if 'calendar_end' in controls and last!=derived:
            raise WindowEditError('window_choice',
                                  f'시작일부터 {days}일이면 {derived.isoformat()}에 끝납니다. 적용할 종료일 또는 기간을 알려주세요.')
        last = derived
    days = (last-start).days+1
    if days<1:
        field = 'calendar_end' if 'calendar_end' in controls else 'start'
        boundary = f'{start.isoformat()} 이후의 종료일' if field=='calendar_end' else f'{last.isoformat()}까지의 시작일'
        raise WindowEditError(field,f'종료일이 시작일보다 앞섭니다. 적용할 {boundary}을 알려주세요.')
    if days>DATED_DAY_LIMIT:
        field = 'calendar_end' if 'calendar_end' in controls else 'start'
        raise WindowEditError(field,f'달력 기간은 1~{DATED_DAY_LIMIT}일입니다. 범위에 맞는 날짜를 알려주세요.')
    return dict(base_start=base_start,base_end=base_end,controls=controls,start=start.isoformat(),end=last.isoformat(),days=days)


def _recorded_bounds(result):
    if result['kind']=='traffic_compliance':
        schedule = result['document']['work']['schedule']
        return result['adapter_request']['fields']['start'],schedule['end']
    from clicomap.planning.integrated_policy import window

    start,end = window(result['document']['request'])
    return start.isoformat(),end.isoformat()


def _named_clause_start(text):
    return leading_answer(text,lambda prefix: BOUND_DAY_REPLY.fullmatch(prefix) or BOUND_YEAR_REPLY.fullmatch(prefix)
                          or DAILY_REPLY.fullmatch(prefix) or _window_value('start',prefix))[1]


def _candidates(text, rule, *, cost_editable, start=0):
    withdrawal = withdraw_window_edit(text)
    offset = start or (withdrawal[1] if withdrawal else 0)
    clauses = _clauses(text,offset)
    if not clauses or not PREFIX.fullmatch(text[offset:clauses[0].start]):
        return None
    values, missing, mentions = {}, [], {}
    for index, marker in enumerate(clauses):
        end = clauses[index+1].start if index+1 < len(clauses) else len(text)
        remainder = text[marker.end:end]
        quote = text[marker.start:end].strip()
        key = 'traffic_calendar' if marker.kind in ('dates','clear') else marker.kind
        if key in values or key in missing or (key in COST_LABEL and not cost_editable):
            return None
        if key in WINDOW_KEYS:
            bound = marker.bound
            if bound and not DATE_TAIL.fullmatch(remainder):
                return None
            if bound is None and key!='traffic_period' and FULL_DATE.match(remainder) and not _window_value(key,remainder):
                return None
            value = _bound_control(key,bound) if bound else _window_value(key,remainder)
            if value is None:
                missing.append(key)
                continue
            values[key] = (value,quote)
        elif marker.kind == 'clear':
            if not CLEAR_TAIL.fullmatch(remainder):
                return None
            values[key] = ({**rule,'excluded':[]},quote)
        elif marker.kind == 'dates':
            matched = EXCLUDED_DATES.match(remainder)
            if not matched:
                if KEEP_DURATION.fullmatch(remainder):
                    values[key] = (rule,quote)
                    continue
                missing.append(key)
                continue
            tail = remainder[matched.end():]
            if not DATE_TAIL.fullmatch(tail):
                return None
            try:
                dates = {_token(item[0]) for item in FULL_DATE.finditer(matched[0])}
            except ValueError:
                missing.append(key)
                continue
            if '추가' in tail:
                dates.update(rule['excluded'])
            values[key] = ({**rule,'excluded':sorted(dates)},quote)
        else:
            try:
                value = find_money(quote,'(?:'+COST_LABEL[key]+')')
            except ValueError:
                value = None
            if not MONEY_TAIL.fullmatch(remainder) or value is None or not grounded_numeric(key,value,quote,text):
                missing.append(key)
                if key in RECURRING and text[marker.start:marker.end]==RECURRING[key] and PENDING_COST_TAIL.fullmatch(remainder):
                    mentions[key] = dict(field_message=text,field_quote=quote)
                continue
            values[key] = (value,quote)
    return values, missing, mentions


def _prompt(needed, cost_sources):
    if len(needed)==1:
        key = needed[0]
        source = cost_sources.get(key)
        if source and daily_cost_value(key,source['field_quote'],'하루 기준') is not None:
            subject = '운영비가' if key=='operating' else '절감액이'
            return f'{subject} 시행하는 날 하루 기준인지 알려주세요. 하루 기준이면 “하루 기준이에요”라고 답할 수 있어요.'
    return ' '.join(PROMPTS[key] for key in needed)


def _next_date_source(needed,text,prior):
    key = next((item for item in needed if item in ('start','calendar_end')),None)
    if key is None:
        return None,''
    for message in [text,*(step['message'] for step in reversed(prior))]:
        if quote:=_role_quote(key,message):
            bound = next(_bounds(quote),None)
            source = dict(field_message=message,field_quote=quote)
            if bound:
                action = '시작' if key=='start' else '종료'
                if bound.day is None:
                    return source,f'{bound.month}월 며칠에 {action}하나요?'
                if bound.year is None and bound.year_offset is None:
                    return source,f'{action}일 {bound.month}월 {bound.day}일은 몇 년인가요?'
            return source,PROMPTS[key]
    return None,''


def is_pending_cost_source(key, message, quote):
    parsed = _candidates(message,{'excluded':[]},cost_editable=True,start=_named_clause_start(message))
    return bool(parsed and parsed[2].get(key,{}).get('field_quote')==quote)


def _extraction(text, candidates, confirmed):
    updates = {key:value for key,(value,_) in candidates.items()}
    proposals = [dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                      reason='이번 문장에서 변경할 항목과 입력 단위를 대조함') for row in confirmed]
    step = dict(message=text,interpreter='compatible_llm' if confirmed else 'local',local_updates=updates,
                ai_updates=updates if confirmed else {},proposals=proposals,applied_fields=updates)
    if window_fields:={key:quote for key,(_,quote) in candidates.items() if key in WINDOW_KEYS}:
        step['window_fields'] = window_fields
    return step


def try_respond(state, text, resources, *, today, config):
    from .conversation_models import MODELS, NeedInput, validate_result
    from .conversation_parse import validate
    from .traffic_intake import WEEKDAYS
    from clicomap.reporting.traffic_compliance import build, inventory_reference, missing

    fields = state['fields']
    current = state.get('result')
    week = fields.get('traffic_week')
    rule = fields.get('traffic_calendar')
    if not rule and week in WEEKDAYS:
        rule = dict(weekdays=list(WEEKDAYS[week]),excluded=[])
    if not rule or not current:
        return None
    route = state['route']
    cost_editable = route == 'comparison' and fields.get('group') == 'short' and fields.get('policy') == 'vehicle_restriction'
    if (current['kind']!=route or not (cost_editable or route=='traffic_compliance')
            or route=='traffic_compliance' and not current['document']['work']['schedule']):
        return None
    pending = state.get(PENDING) or {}
    if pending.get('result_seal') != current['seal']:
        pending = {}
    if pending and CANCEL.fullmatch(text):
        reply = retain_turn(state,text,'대기 중이던 변경을 취소했어요. 기존 입력과 결과를 유지했습니다.')
        reply.pop(PENDING,None)
        reply['clarification'] = None
        return reply
    withdrawal = withdraw_window_edit(text) if pending else None
    intake = text[withdrawal[1]:] if withdrawal else text
    if withdrawal:
        scope,_,one_change = withdrawal
        removed = {*WINDOW_KEYS,'window_choice'}
        if scope=='일정':
            removed.add('traffic_calendar')
        if one_change:
            pending = {}
        else:
            pending = {**pending,'fields':{key:value for key,value in pending['fields'].items() if key not in removed},
                       'missing':[key for key in pending['missing'] if key not in removed]}
            pending.pop('date_source',None)
    try:
        clauses = _clauses(intake)
    except BoundCorrectionError as error:
        held = retain_turn(state,text,str(error))
        held['clarification'] = dict(prompt=str(error),choices=[],reason='정정할 날짜의 역할과 값을 하나로 확인합니다.')
        return held
    has_dates = CLEAR_EXCLUSION.search(intake) or EXCLUDE.search(intake)
    short_cost = _short_cost_reply(pending,intake)
    short_date = _short_date_reply(pending,intake)
    clause_start = 0
    if pending and not withdrawal and not (short_cost or short_date):
        quote,clause_start = leading_answer(intake,lambda prefix: _short_date_reply(pending,prefix) or _short_cost_reply(pending,prefix))
        if clause_start:
            short_cost = _short_cost_reply(pending,quote)
            short_date = _short_date_reply(pending,quote)
    first = next(iter(clauses),None)
    kinds = {clause.kind for clause in clauses}
    correction = any(clause.bound and clause.bound.corrected for clause in clauses)
    # A start and a policy duration belong to the main intake, which also separates reference activity.
    window_edit = 'calendar_end' in kinds or correction and 'traffic_period' not in kinds
    standalone = first and (window_edit and first.kind in WINDOW_KEYS
                or cost_editable and bool(kinds&COST_LABEL.keys()) and first.kind in {*WINDOW_KEYS,*COST_LABEL})
    standalone = standalone and PREFIX.fullmatch(intake[:first.start])
    if short_cost or short_date:
        reply_candidates = short_cost or short_date
        if clause_start:
            parsed = _candidates(text,rule,cost_editable=cost_editable,start=clause_start)
            if parsed is None:
                return retain_turn(state,text,SEPARATE)
            candidates, missing_keys, mentions = parsed
            if reply_candidates.keys() & (candidates.keys()|set(missing_keys)):
                return retain_turn(state,text,'같은 조건에 값이 두 번 나왔어요. 적용할 값을 하나만 알려주세요.')
            candidates = {**reply_candidates,**candidates}
        else:
            candidates, missing_keys, mentions = reply_candidates, [], {}
    elif withdrawal and not intake:
        candidates, missing_keys, mentions = {}, [], {}
    elif has_dates or (pending and first) or standalone or withdrawal:
        parsed = _candidates(text,rule,cost_editable=cost_editable)
        if parsed is None:
            return retain_turn(state,text,SEPARATE) if has_dates or pending or withdrawal or correction else None
        candidates, missing_keys, mentions = parsed
        if withdrawal and removed & (candidates.keys()|set(missing_keys)):
            return retain_turn(state,text,'기간을 기존대로 둘지 새로 바꿀지 하나로 알려주세요.')
        if not (withdrawal or has_dates or pending or candidates or mentions):
            return None
    else:
        if pending and any(pattern.fullmatch(text) for pattern in (UNIT_REPLY,UNLABELED_REPLY,BOUND_DAY_REPLY,BOUND_YEAR_REPLY)):
            prompt = pending.get('prompt') or _prompt(pending['missing'],pending.get('cost_sources',{}))
            return retain_turn(state,text,'기존 결과를 유지하고 있어요. '+prompt)
        return None
    prior = pending.get('steps',[])
    staged = pending.get('fields',{})
    answered = set(candidates)
    if {'calendar_end','traffic_period'}&answered:
        answered.add('window_choice')
    needed = list(dict.fromkeys([key for key in pending.get('missing',[]) if key not in answered]+missing_keys))
    bindings = {key:{**pending['cost_sources'][key],'reply_quote':quote} for key,(_,quote) in short_cost.items()}
    changes = {**{key:value for key,value in staged.items() if key not in needed},
               **{key:value for key,(value,_) in candidates.items()}}
    if withdrawal and not changes and not needed:
        reply = retain_turn(state,text,'대기 중이던 기간 변경을 취소했어요. 기존 조건을 유지했습니다.')
        reply.pop(PENDING,None)
        reply['clarification'] = None
        return reply
    controls = {key:value for key,value in changes.items() if key in WINDOW_KEYS}
    since = '\n'.join((state['question'],*(step['message'] for step in prior),text))[-4000:]
    window = None
    issue = None
    if controls and not needed:
        try:
            window = edited_window(*_recorded_bounds(current),controls)
            exceptions = changes.get('traffic_calendar',rule)['excluded']
            if outside:=[day for day in exceptions if not window['start']<=day<=window['end']]:
                rejected_days = ', '.join(outside[:3])
                if len(outside)>3:
                    rejected_days += f' 외 {len(outside)-3}일'
                raise WindowEditError('traffic_calendar',
                    f'새 시행 기간에 {rejected_days}은 포함되지 않습니다. 기간 안의 제외일을 알려주거나 기존 제외일을 없애 주세요.')
        except WindowEditError as error:
            window = None
            issue = str(error)
            needed.append(error.field)
            rejected = {'calendar_end','traffic_period'} if error.field=='window_choice' else {error.field}
            changes = {key:value for key,value in changes.items() if key not in rejected}
            candidates = {key:value for key,value in candidates.items() if key not in rejected}
        except ValueError as error:
            return retain_turn(state,text,str(error))
    proposed = {**fields,**{key:value for key,value in changes.items() if key not in WINDOW_KEYS}}
    if window:
        proposed.update(start=window['start'],days=window['days'])
        for key in ('traffic_months','calendar_end','start_month','reference_period'):
            proposed.pop(key,None)
    rows = [dict(key=key,label=LABELS[key],value=value,quote=quote) for key,(value,quote) in candidates.items()]
    instructions = '이번 문장에서 지정한 시작일, 종료일, 기간, 제외일, 비용의 역할을 구분하고 명시된 변경 항목을 모두 확인하세요.'
    if correction:
        instructions += ' “A 말고 B”와 같은 정정에서 A는 철회된 날짜이고 B만 새 입력입니다.'
    if bindings or short_date:
        for row in rows:
            if row['key'] in short_date:
                row['field_context'] = pending['date_source']['field_quote']
            if row['key'] not in bindings:
                continue
            row['field_context'] = bindings[row['key']]['field_quote']
        instructions += (' field_context가 있는 항목은 앞서 질문한 항목에 대한 짧은 응답입니다. '
                         '이전 문장의 역할·단위와 이번 quote를 함께 확인하세요. 연도 오프셋의 기준은 시작일입니다.')
    try:
        if route=='comparison':
            validate(proposed,resources['regions'])
        confirmed = select(text,rows,instructions,config) if config and rows else []
        if not needed:
            if route=='comparison':
                result = MODELS[route](proposed,resources,since,today)
            else:
                start = proposed.get('start')
                reference = inventory_reference(resources,proposed.get('region'),proposed.get('year'),
                                                as_of_year=int(start[:4]) if start else None)
                result = build(proposed,since,reference)
                if prompt:=missing(proposed,result['document']['work'],reference)[1]:
                    raise NeedInput(prompt)
            validate_result(result)
    except ProviderError as error:
        held = retain_turn(state,text,'AI가 이번에 바꿀 조건을 확인하지 못했어요. 이전 계산을 유지했습니다.')
        held['interpreter'] = 'llm_rejected'
        held['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return held
    except (NeedInput,ValueError) as error:
        return retain_turn(state,text,str(error))

    step = _extraction(text,candidates,confirmed)
    if bindings:
        step['cost_bindings'] = bindings
    if short_date and step.get('window_fields'):
        step['window_reply_source'] = {**pending['date_source'],'reply_key':next(iter(short_date))}
    if needed:
        date_source,date_prompt = _next_date_source(needed,text,prior)
        keep_step = candidates or mentions or date_source and date_source['field_message']==text
        steps = ([*prior,step] if keep_step else prior)[-12:]
        available_messages = {item['message'] for item in steps}
        cost_sources = {key:source for key,source in {**pending.get('cost_sources',{}),**mentions}.items()
                        if key in needed and source['field_message'] in available_messages
                        and (key not in missing_keys or key in mentions)}
        prompt = issue or date_prompt or _prompt(needed,cost_sources)
        held = retain_turn(state,text,'바꿀 조건을 함께 적용할 수 있도록 일부만 확인할게요. '+prompt)
        held[PENDING] = dict(result_seal=current['seal'],fields=changes,missing=needed,
                             steps=steps,cost_sources=cost_sources,prompt=prompt)
        if date_source and date_source['field_message'] in available_messages:
            held[PENDING]['date_source'] = date_source
        held['clarification'] = dict(prompt=prompt,choices=[],
                                     reason='각 변경 조건을 확인한 뒤 한 번에 다시 계산합니다.')
        held['extraction'].update(step,applied_fields={})
        held['interpreter'] = step['interpreter']
        return held

    reply = retain_turn(state,text,result['summary'])
    archive_result(reply)
    reply.update(result=result,fields=proposed,question=since,clarification=None,interpreter=step['interpreter'])
    if route=='traffic_compliance':
        reply['view_request'] = '결과'
    else:
        reply.pop('view_request',None)  # The integrated comparison attaches its review before opening results.
    reply.pop('pending_recheck',None)
    reply.pop(PENDING,None)
    if 'carried_calendar' in reply:
        for key in ('traffic_calendar','start','days','traffic_months'):
            if proposed.get(key)==fields.get(key):
                continue
            reply['carried_calendar'].pop(key,None)
    reply['extraction'].update(step,read_only=False,applied_fields=proposed,prior_steps=prior)
    if window:
        reply['extraction']['window_edit'] = window
    if confirmed:
        reply['extraction']['calendar_effect_trigger'] = text
    return reply
