"""Bind a labelled replay window and keep the cited inputs through clarification."""

from dataclasses import asdict, replace
from datetime import date
import re

from clicomap.planning.forecast_review_focus import OPERATORS, THRESHOLDS
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from .forecast_replay_calendar import weekday_sources
from .forecast_review_intake import FULL, MONTHS, ReviewBoundError, period, resolve_review_bounds, review_bounds
from .policy_dates import BoundCorrectionError, NamedBound, leading_answer
from .source_draft import evidenced_quotes, with_evidence


DAY_REPLY = re.compile(r'(?:(?:다음\s*해|이듬해|같은\s*해)\s*)?(?:(?:20\d{2}\s*년\s*)?'
                       r'\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?|20\d{2}[-./]\d{1,2}[-./]\d{1,2})'
                       r'\s*(?:이에요|예요|입니다|이요|요|로요)?[.!?]?')
YEAR_REPLY = re.compile(r'(20\d{2})\s*년(?:도)?\s*(?:이에요|예요|입니다|이요|요)?[.!?]?')
RANGE_REPLY = re.compile(
    rf'(?:(?:그럼|그러면|이어서)\s*[,，]?\s*)?(?:(?:평가|비교|검토)\s*기간\s*(?:은|는|을|를|:)?\s*)?'
    rf'(?P<dates>(?:{MONTHS})|(?:{FULL})\s*(?:부터|~|∼|–|에서)\s*'
    rf'(?:(?:{FULL})|\d{{1,2}}\s*월\s*\d{{1,2}}\s*일))'
    r'\s*(?:까지\s*)?(?:(?:으?로\s*)?(?:볼게요|봐\s*줘요?|해\s*줘요?|바꿔\s*줘요?|다시\s*계산해\s*줘요?)'
    r'|(?:입니다|이에요|예요))?[.!?]?'
)
LABELS = {'start':'평가 시작일','end':'평가 종료일'}


def confirmed_inputs(result):
    """Restore the exact controls of the most recent successful replay."""
    from copy import deepcopy

    saved = result['adapter_request']['fields']
    event = saved['review_decision']
    return {**deepcopy(saved['review_policy_replay']), 'region':saved['region'],
            'window':[saved['review_start'],saved['review_end']], 'clock':deepcopy(saved['input_clock']),
            'threshold':{key:event[key] for key in ('threshold','operator')}}


def read_window(text,previous,draft):
    try:
        incoming = review_bounds(text)
    except BoundCorrectionError as error:
        return None,str(error),dict(bounds=draft.get('bounds',[]),rows=draft.get('rows',{}),
                                    missing=draft.get('missing'),year_quote=draft.get('year_quote',''))
    saved = {item['role']:NamedBound(**item) for item in draft.get('bounds',())}
    year_quote = draft.get('year_quote','')
    pending = draft.get('missing')
    reply = text
    if draft:
        prefix,_ = leading_answer(text,lambda part: RANGE_REPLY.fullmatch(part)
            or pending in LABELS and DAY_REPLY.fullmatch(part) or pending in saved and YEAR_REPLY.fullmatch(part))
        if prefix:
            reply = prefix
    answer = ()
    if draft and (not incoming or reply!=text) and (match:=RANGE_REPLY.fullmatch(reply)):
        replacement,issue = period(match['dates'],previous)
        if issue:
            return None,issue,draft
        if replacement:
            dates = map(date.fromisoformat,replacement)
            answer = tuple(NamedBound(role,day.year,day.month,day.day,None,match['dates'],match.span('dates'))
                           for role,day in zip(LABELS,dates,strict=True))
            year_quote = ''
    if not answer and (not incoming or reply!=text) and pending in LABELS and DAY_REPLY.fullmatch(reply):
        head = '시작은 ' if pending=='start' else '종료는 '
        if parsed:=review_bounds(head+reply):
            answer = (replace(parsed[0],quote=reply),)
    if not answer and (not incoming or reply!=text) and pending in saved and (match:=YEAR_REPLY.fullmatch(reply)):
        answer = (replace(saved[pending],year=int(match[1]),year_offset=None),)
        year_quote = reply
    if {item.role for item in answer} & {item.role for item in incoming}:
        return None,'같은 날짜 항목에 값이 두 번 나왔어요. 적용할 날짜를 하나만 알려주세요.',draft
    incoming = (*incoming,*answer)
    if not incoming and not draft:
        return None,None,None
    if old:=saved.get(pending):
        incoming = tuple(replace(item,year=old.year,year_offset=old.year_offset)
                         if item.role==pending and item.year is None and item.year_offset is None else item
                         for item in incoming)
    bounds = [bound for role,bound in saved.items() if all(item.role!=role for item in incoming)]+list(incoming)
    try:
        window = resolve_review_bounds(bounds,previous)
    except ReviewBoundError as exc:
        # A changed end date must not silently reuse the old, valid end date.
        valid = {item.role:item for item in bounds if item.role!=exc.role}
        conflicts = [item for item in bounds if item.role==exc.role]
        if len(conflicts)==1:
            valid[exc.role] = conflicts[0]
        return None,str(exc),dict(bounds=[asdict(item) for item in valid.values()],
                                 missing=exc.role,rows=draft.get('rows',{}),year_quote=year_quote)
    if pending and not incoming:
        return None,draft['prompt'],draft
    return window,None,dict(bounds=[asdict(item) for item in bounds],rows=draft.get('rows',{}),year_quote=year_quote)


def inputs(window,draft,fields,threshold_text,calendar_text,calendar_edits,calendar_changed):
    rows = dict(draft['rows'])
    if window:
        for item in draft['bounds']:
            role = item['role']
            key = 'replay_'+role
            position = 0 if role=='start' else 1
            rows[key] = dict(key=key,label=LABELS[role],value=window[position],quote=item['quote'])
    if value:=fields.get('threshold'):
        matches = [match for match in THRESHOLDS.finditer(threshold_text)
                   if (float(match[1]),OPERATORS[match[2]])==(value['threshold'],value['operator'])]
        if matches:
            key = 'threshold'
            rows[key] = dict(key=key,label='공통 PM2.5 대응 기준',value=value,quote=matches[-1][0])
    if calendar_changed and all(kind=='weekdays' and value for _,kind,value in calendar_edits):
        for action,value,quote in weekday_sources(calendar_text):
            targets = fields['action_ids'] if action in (None,'all') else (action,)
            for target in targets:
                if value!=(fields.get('availability',{}).get(target,{}) or {}).get('weekdays'):
                    continue
                key = 'weekdays_'+target
                rows[key] = dict(key=key,label=f'{RESPONSE_ACTIONS[target]} 운영 요일 (월=0)',value=value,quote=quote)
    return rows


def keep_sources(draft,messages,carried):
    quotes = [*(bound['quote'] for bound in draft['bounds']),
              *(row['quote'] for row in draft['rows'].values()),draft['year_quote']]
    draft['source_quotes'] = evidenced_quotes(quotes,messages,carried)


def confirmation_text(text,rows,year_quote,messages,carried=()):
    return with_evidence(text,[*(row['quote'] for row in rows),year_quote],messages,carried)
