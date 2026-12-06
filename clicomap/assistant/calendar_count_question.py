"""Ground a policy day-count request and resume only unresolved date fields."""

from datetime import date
import re

from clicomap.planning.forecast_operating_days import DAY_NAMES
from clicomap.reporting.calendar_count import KIND, build

from .conversation_state import archive_result, retain_turn
from .forecast_replay_calendar import WEEK, _weekdays
from .policy_dates import DATE_ATTACH, FULL_DATE, named_bounds, without_source_dates
from .provider import ProviderError
from .source_selection import select
from .traffic_intake import extract as traffic_inputs, short_period


COUNT = re.compile(r'(?:시행\s*일\s*수|시행하는\s*날|실제\s*시행일|달력\s*(?:기간|일수)|평일|주말)'
                   r'.{0,38}(?:며칠|몇\s*(?:일|날)|총\s*일수|일수(?:를|도)?\s*(?:계산|알려))'
                   r'|시행\s*일\s*수(?:를|는)?\s*(?:계산|알려|보여|구해)'
                   r'|시행\s*일\s*수(?:는|가)?\s*[?？]'
                   r'|(?:시행|운영|적용)하면\s*(?:총\s*)?(?:며칠|몇\s*일)'
                   r'|(?:며칠|몇\s*일).{0,18}(?:시행|운영)(?:하는지|하나요|할까요)')
OTHER_OUTCOME = re.compile(r'배출|감축|저감효과|효과|비용|예산|농도|전망|편익|입자|계수|수요|영향|예보|발령|사례|공고',re.I)
RESET = re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*정책')
PART_DAY = re.compile(r'(?<![\d./-])(?:(\d{1,2})\s*월\s*(\d{1,2})\s*일|(\d{1,2})[-./](\d{1,2}))(?![\d./-])')
TOKEN = rf'(?:{FULL_DATE.pattern}|{PART_DAY.pattern})'
RANGE = re.compile(rf'(?P<first>{TOKEN})\s*(?:부터|[~∼–—]|에서)\s*'
                   rf'(?P<year_hint>이듬해|내년|다음\s*해|같은\s*해)?\s*(?P<last>{TOKEN})(?:\s*까지)?')
NAMED = re.compile(rf'(?P<name>시작|종료|마지막)\s*(?:일자|일|날짜){DATE_ATTACH}(?P<day>{TOKEN})')
YEAR = re.compile(r'\s*(?:(?P<year>\d{4})\s*년|(?P<next>다음\s*해|이듬해|내년)|같은\s*해)\s*(?:이에요|예요|입니다|이요|로요)?[.!?]?\s*')
EVERY = re.compile(r'매일|주말(?:도|까지)?\s*포함|모든\s*요일')
WEEK_SPAN = re.compile(r'([월화수목금토일])요일\s*(?:부터|~|∼)\s*([월화수목금토일])요일(?:까지|만)?')
WEEKEND_OFF = re.compile(r'주말(?:을|은|도)?\s*(?:제외|빼)')
WEEK_SHORT = re.compile(r'(평일|주말)\s*(?:에만|만|로|로요|이에요|입니다|요)?[.!?]?\s*$')
WEEK_COUNT = re.compile(r'(평일|주말)(?:이|은|는|만)?\s*(?:총\s*)?(?:며칠|몇\s*일)')
NO_HOLIDAY = re.compile(r'공휴일(?:은|을|도)?\s*(?:제외|빼)')
WITH_HOLIDAY = re.compile(r'공휴일(?:은|을|도|까지)?\s*(?:포함|적용)')
EXCLUDE = re.compile(r'(?:휴무|제외)\s*(?:날짜|일자|일|할 날)\s*(?::|：|은|는|을|를|에|이|가)?\s*')
EXCLUDED_DATES = re.compile(rf'{FULL_DATE.pattern}(?:\s*(?:,|·|및|과|와)\s*{FULL_DATE.pattern})*')
CLEAR_EXCLUSION = re.compile(r'제외\s*(?:날짜|일)(?:은|는|을|를)?\s*(?:없|없애|해제|취소)')
OTHER_RULE = re.compile(r'격주|매월|달의\s*첫|첫째\s*주|오전|오후|출퇴근|교대')
LABELS = {'start':'시행 시작일','end':'시행 종료일','days':'달력 일수','months':'달력 개월 수',
          'weekdays':'시행 요일','excluded':'추가 제외일','partial_start':'시작 월·일','partial_end':'종료 월·일',
          'month_start':'시행 시작 월','month_end':'시행 종료 월',
          'holiday_dates_required':'공휴일 제외 요청','end_year_basis':'종료 연도를 적용한 근거'}
PROMPTS = {'start':'시행 시작일을 연·월·일로 알려주세요.',
           'end':'시행 종료일 또는 달력 일수를 알려주세요.',
           'start_year':'시작일의 연도를 알려주세요.',
           'end_year':'종료일은 몇 년인가요? 시작일과 같은 해인지 다음 해인지 알려주세요.',
           'weekdays':'시행 요일을 알려주세요. 예를 들어 평일만, 매일, 월·수·금요일만입니다.',
           'excluded':'제외할 공휴일을 연·월·일로 알려주세요. 요일 규칙과 겹치는 날짜만 차감합니다.'}
WEEK_CHOICES = ['평일만','매일','주말만']
MONTH_DAY_REPLY = re.compile(r'\s*(?:(?P<month>\d{1,2})\s*월\s*)?(?P<day>\d{1,2})\s*일'
                             r'\s*(?:입니다|이에요|이요|요|부터|까지)?[.!?]?\s*')


def _token(text):
    if match:=FULL_DATE.fullmatch(text):
        return date(int(match[1]),int(match[2] or match[4]),int(match[3] or match[5])).isoformat()
    match = PART_DAY.fullmatch(text)
    month,day = int(match[1] or match[3]),int(match[2] or match[4])
    date(2000,month,day)
    return [month,day]


def _weekday_candidates(text):
    matches = [(match,list(range(7))) for match in EVERY.finditer(text)]
    matches += [(match,list(range(5))) for match in WEEKEND_OFF.finditer(text)]
    ranges = list(WEEK_SPAN.finditer(text))
    for match in ranges:
        first,last = DAY_NAMES.index(match[1]),DAY_NAMES.index(match[2])
        matches.append((match,[(first+i)%7 for i in range((last-first)%7+1)]))
    matches += [(match,_weekdays(match['days'])) for match in WEEK.finditer(text)
                if not any(span.start()<=match.start()<span.end() for span in ranges)]
    if not matches:
        match = WEEK_SHORT.fullmatch(text) or WEEK_COUNT.search(text)
        if match:
            matches.append((match,_weekdays(match[1])))
    return [(match,sorted(set(days))) for match,days in matches
            if not re.match(r'\s*(?:말고|아니라|대신|제외)',text[match.end():])]


def _changes(fields,text,pending):
    calendar,conflicting = without_source_dates(text)
    if conflicting:
        raise ValueError('자료 날짜와 시행 시작일을 구분해 알려주세요.')
    if OTHER_RULE.search(calendar):
        raise ValueError('이 일정에는 주차나 시간대 조건이 있습니다. 매주 적용할 요일이나 셀 날짜 범위를 지정해 주세요.')
    changes,items = {},[]

    def put(key,value,quote,*,confirm=True):
        if key in changes and changes[key]!=value:
            raise ValueError(LABELS[key]+'을 하나로 알려주세요.')
        changes[key]=value
        if confirm:
            items.append(dict(key=key,value=value,quote=quote,label=LABELS[key]))

    def apply_day(side,token,quote):
        key = side if isinstance(token,str) else 'partial_'+side
        put(key,token,quote)

    marked_exclusion = EXCLUDE.search(calendar)
    if clear:=CLEAR_EXCLUSION.search(calendar):
        put('excluded',[],clear[0])
        put('holiday_dates_required',False,'',confirm=False)
    elif marked_exclusion and (dates:=EXCLUDED_DATES.match(calendar,marked_exclusion.end())):
        if re.match(r'\s*(?:부터|[~∼–—])',calendar[dates.end():]):
            raise ValueError('제외할 날짜를 연·월·일로 나누어 알려주세요.')
        names = sorted({_token(match[0]) for match in FULL_DATE.finditer(dates[0])})
        put('excluded',names,text[marked_exclusion.start():dates.end()])
        put('holiday_dates_required',False,'',confirm=False)
        calendar = calendar[:marked_exclusion.start()]+' '*(dates.end()-marked_exclusion.start())+calendar[dates.end():]
    if NO_HOLIDAY.search(calendar) and 'excluded' not in changes:
        put('holiday_dates_required',True,NO_HOLIDAY.search(calendar)[0])
    elif WITH_HOLIDAY.search(calendar):
        put('holiday_dates_required',False,WITH_HOLIDAY.search(calendar)[0])

    ranges = list(RANGE.finditer(calendar))
    named = []
    if len(ranges)>1:
        raise ValueError('먼저 계산할 시행 날짜 범위를 하나만 알려주세요.')
    if ranges:
        match = ranges[0]
        first,last = _token(match['first']),_token(match['last'])
        hint = match['year_hint']
        apply_day('start',first,text[match.start('first'):match.end('first')])
        quote = text[match.start():match.end()]
        if isinstance(first,str) and isinstance(last,list):
            opening = date.fromisoformat(first)
            same_year = hint and re.sub(r'\s+','',hint)=='같은해'
            if hint or tuple(last)>=(opening.month,opening.day):
                follow_year = bool(hint and not same_year)
                last = date(opening.year+follow_year,*last).isoformat()
                put('end_year_basis','다음 해를 명시함' if follow_year else '같은 범위에서 시작일의 연도를 적용함','',confirm=False)
        apply_day('end',last,quote)
    else:
        named = list(named_bounds(calendar))
        named.sort(key=lambda bound:bound.role!='start')
        for bound in named:
            side,year,month,day,hint = bound.role,bound.year,bound.month,bound.day,bound.year_offset
            quote = text[slice(*bound.span)]
            if side=='start' and hint is not None:
                raise ValueError('시작일의 연도를 숫자로 알려주세요. 상대 연도는 종료일에만 적용합니다.')
            if year is None and day is not None and (confirmed_month:=fields.get('month_'+side)):
                year,_,confirmed_hint = confirmed_month
                if hint is None:
                    hint = confirmed_hint
            if day is None and year is None and side=='start' and fields.get('start'):
                year = date.fromisoformat(fields['start']).year
            if day is None:
                date(year or 2000,month,1)
                put('month_'+side,[year,month,hint],quote)
                continue
            if side=='end' and hint is not None:
                put('end_year_offset',hint,'',confirm=False)
            value = date(year,month,day).isoformat() if year else _token(f'{month}월 {day}일')
            apply_day(side,value,quote)
        if not named and pending in ('start_day','end_day') and (match:=MONTH_DAY_REPLY.fullmatch(calendar)):
            side = pending.removesuffix('_day')
            year,month,hint = fields['month_'+side]
            if year is None and side=='end' and hint is not None:
                put('end_year_offset',hint,'',confirm=False)
            month,day = int(match['month'] or month),int(match['day'])
            apply_day(side,date(year,month,day).isoformat() if year else _token(f'{month}월 {day}일'),match[0].strip())
        elif not named and (match:=YEAR.fullmatch(calendar)) and pending in ('start_year','end_year'):
            side = 'start' if pending=='start_year' else 'end'
            initial = fields.get('start') if side=='end' else fields.get('end')
            if not match['year'] and not initial:
                raise ValueError(PROMPTS[pending])
            year = int(match['year']) if match['year'] else int(initial[:4])+bool(match['next'])
            value = date(year,*fields['partial_'+side]).isoformat()
            put(side,value,match[0].strip())
            if side=='end':
                put('end_year_basis','이어지는 답변에서 종료 연도를 확인함','',confirm=False)
            if side=='start' and 'partial_end' in fields and 'end_year_offset' not in fields and tuple(fields['partial_end'])>=tuple(fields['partial_start']):
                put('end',date(year,*fields['partial_end']).isoformat(),'',confirm=False)
                put('end_year_basis','같은 범위에서 시작일의 연도를 적용함','',confirm=False)
        elif not named and (matches:=list(FULL_DATE.finditer(calendar))):
            if len(matches)>1:
                raise ValueError('시작일과 종료일을 “부터 …까지”로 연결하거나 각각 이름을 붙여 주세요.')
            match = matches[0]
            end = pending in ('end','end_day','end_year') or re.match(r'\s*까지',calendar[match.end():])
            if fields.get('start') and pending not in ('start','end','start_day','end_day','start_year','end_year') and not end and not re.match(r'\s*부터',calendar[match.end():]):
                raise ValueError('말씀하신 날짜가 시작일인지 종료일인지 알려주세요.')
            put('end' if end else 'start',_token(match[0]),text[match.start():match.end()])

    for match,days in _weekday_candidates(calendar):
        put('weekdays',days,text[match.start():match.end()])
    if 'weekdays' not in changes and not fields and re.search(r'달력\s*(?:기간|일수)',calendar):
        put('weekdays',list(range(7)),'',confirm=False)
    duration_text = calendar
    for bound in sorted(named,key=lambda bound:bound.span[0],reverse=True):
        first,last = bound.span
        duration_text = duration_text[:first]+' '+duration_text[last:]
    if pending in ('start_day','end_day') and MONTH_DAY_REPLY.fullmatch(calendar):
        duration_text = ''
    duration_text = re.sub(TOKEN,' ',duration_text)
    days,issue = short_period(duration_text)
    months = traffic_inputs(duration_text,context=True).get('traffic_months')
    if issue:
        raise ValueError(str(issue))
    if days is not None or months is not None:
        if months is not None and days is not None:
            raise ValueError('달력 기간은 일수와 개월 수 중 한 단위로 알려주세요.')
        if 'end' in changes:
            start = changes.get('start',fields.get('start'))
            if not(start and days==(date.fromisoformat(changes['end'])-date.fromisoformat(start)).days+1):
                raise ValueError('종료일과 말씀하신 달력 기간이 다릅니다. 적용할 범위를 알려주세요.')
        elif not {'partial_end','month_end'}&changes.keys():
            put('days' if days is not None else 'months',days if days is not None else months,text)
    return changes,items


def _merge(previous, changes):
    fields = dict(previous)
    if {'end','partial_end','month_end','days','months'}&changes.keys():
        for key in ('end','partial_end','month_end','days','months','end_year_basis','end_year_offset'):
            fields.pop(key,None)
    if {'start','partial_start','month_start'}&changes.keys():
        fields.pop('start',None)
        fields.pop('partial_start',None)
        fields.pop('month_start',None)
    fields.update(changes)
    if 'start' in fields and 'partial_end' in fields and 'end_year_offset' in fields:
        hint = fields.pop('end_year_offset')
        year = date.fromisoformat(fields['start']).year+hint
        fields['end'] = date(year,*fields.pop('partial_end')).isoformat()
        fields['end_year_basis'] = '다음 해를 명시함' if hint else '같은 해를 명시함'
    if 'start' in fields and 'end' in fields and 'end_year_offset' in fields:
        hint = fields.pop('end_year_offset')
        if int(fields['end'][:4])!=int(fields['start'][:4])+hint:
            raise ValueError('종료 연도와 같은 해·다음 해라는 표현이 서로 다릅니다. 종료 연도를 확인해 주세요.')
    return fields


def _missing(fields):
    if 'month_start' in fields:
        return 'start_day'
    if 'start' not in fields:
        return 'start_year' if 'partial_start' in fields else 'start'
    if 'month_end' in fields:
        return 'end_day'
    if 'partial_end' in fields:
        return 'end_year'
    if not {'end','days','months'}&fields.keys():
        return 'end'
    if 'weekdays' not in fields:
        return 'weekdays'
    if fields.get('holiday_dates_required'):
        return 'excluded'
    return None


def try_respond(previous,text,*,regions=(),config=None):
    from .conversation import new_state
    from .calendar_handoff import scope_for

    old = previous or new_state()
    active = old['route']==KIND and not RESET.search(text)
    opening = bool(COUNT.search(text) and (re.search(r'정책|제한|규제|시행|운영',text) or re.search(TOKEN,text)))
    calendar,_ = without_source_dates(text) if opening or active else (text,False)
    if not (opening or active) or OTHER_OUTCOME.search(calendar):
        return None
    source = old['fields'] if active else {}
    recheck = (old.get('pending_recheck') or {}) if active else {}
    pending = next(iter(recheck.get('keys',())),None)
    draft = recheck.get('calendar_named_fields') if recheck.get('result_seal')==(old.get('result') or {}).get('seal') else None
    if draft is not None:
        source = draft

    def advance(fields,prompt=None,key=None,result=None):
        state=retain_turn(old,text,prompt or result['summary'])
        archive_result(state)
        state.update(route=KIND,fields=fields,result=result,clarification=None)
        state.pop('pending_recheck',None)
        state.pop('input_disambiguation',None)
        state.pop('input_questions',None)
        if not active:
            state.pop('calendar_pending_effect',None)
        state['question'] = question
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=WEEK_CHOICES if key=='weekdays' else [],reason='달력 계산에 필요한 조건을 확인합니다.')
            if key:
                state['pending_recheck'] = dict(keys=[key],prompt=prompt,origin=KIND)
        else:
            state['view_request'] = '결과'
        return state

    question = ('\n'.join((old['question'],text)) if active else text)[-4000:]
    try:
        changes,items = _changes(source,text,pending)
        if not (changes or opening):
            return None
        fields = _merge(source,changes)
        key = _missing(fields)
        accepted = select(text,items,'정책 시행일수를 셀 시작·종료일과 요일, 제외일을 구분하세요. '
                          '이번에 입력한 날짜 역할만 확인하세요. 시작일이 확정된 경우, 종료일의 같은 해 또는 다음 해 표현은 시작 연도를 기준으로 검증했습니다. '
                          '정정 표현에서 철회된 날짜는 확인 대상에서 제외하세요. '
                          '이미 확인한 연·월에 대해 일자만 답한 경우, 이번 원문에 그 일자가 있는지 확인하세요.',config) if config and items else []
        result = None if key else build(fields,question)
    except ProviderError as error:
        held = retain_turn(old,text,'AI 입력 확인을 마치지 못했습니다. 날짜·요일을 다시 확인해 주세요.')
        held['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return held
    except (ValueError,OverflowError) as error:
        if active:
            held = retain_turn(old,text,str(error))
            held['clarification'] = dict(prompt=str(error),choices=[],reason='이전 계산 조건을 보관했습니다.')
            return held
        return advance(source,str(error))
    if key in ('start_day','end_day'):
        side = key.removesuffix('_day')
        month = fields['month_'+side][1]
        prompt = f'{month}월 며칠에 {"시작" if side=="start" else "종료"}하나요? 시행일수 계산에는 일자가 필요합니다.'
    else:
        prompt = PROMPTS[key] if key else None
    if active and key and (draft is not None or key in ('start_day','end_day')) and old.get('result'):
        answer = retain_turn(old,text,prompt)
        answer['clarification'] = dict(prompt=prompt,choices=[],reason='달력 계산에 필요한 조건을 확인합니다.')
        answer['pending_recheck'] = dict(keys=[key],prompt=prompt,origin=KIND,calendar_named_fields=fields,
                                         result_seal=old['result']['seal'])
        answer['question'] = question
    else:
        answer = advance(fields,prompt,key,result)
    earlier_scope = old.get('calendar_scope') if active else None
    answer['calendar_scope'] = scope_for(text,regions,earlier_scope)
    if answer['calendar_scope'] != earlier_scope:
        answer.pop('calendar_effect_draft',None)
    verified = {item['key']:item['value'] for item in accepted}
    answer['extraction'].update(read_only=False,applied_fields=changes,ai_updates=verified,
        proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',reason='달력 역할과 원문을 확인')
                   for item in accepted])
    if accepted:
        answer['interpreter'] = answer['extraction']['interpreter'] = 'compatible_llm'
    return answer
