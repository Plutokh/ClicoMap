"""Carry a confirmed vehicle calendar into a new evaluation without reusing its old dates."""
from copy import deepcopy
from datetime import date
import re

from clicomap.planning.calendar_count import count_days
from clicomap.planning.integrated_policy import DATED_DAY_LIMIT, window

from . import calendar_count_question as calendar
from .policy_dates import FULL_DATE, without_source_dates
from .traffic_intake import PARAMS, WEEKDAYS, extract as traffic_inputs, prepare

_FIELDS = ('start','end','days','months','weekdays','excluded')
_DAY_TOKEN = rf'{calendar.TOKEN}(?:\s*일)?'
_DAY_EXCLUDE = re.compile(rf'(?P<days>{_DAY_TOKEN}(?:\s*(?:,|·|및|과|와)\s*{_DAY_TOKEN})*)'
                          r'\s*(?:은|는|을|를|만|도)?\s*(?:시행에서\s*)?(?:빼|제외|쉬)')
_NO_APPLY = re.compile(r'(?:제외|빼는지|시행하는지).{0,15}(?:모르겠|알고\s*싶|알려)')
_RESET_DAYS = re.compile(r'(?:기존\s*)?제외\s*(?:날짜|일)(?:은|는|을|를)?\s*(?:해제|없애|빼지\s*마|없)')
_DURATION_CUE = re.compile(r'기간|일수|일주일|이틀|사흘|\d+\s*(?:일|개월|주)\s*(?:간|동안|로)')
_KEEP_LENGTH = re.compile(r'(?:달력\s*)?(?:기간|일수)(?:은|는|을|를)?\s*(?:같게|기존대로|그대로|유지)')
_ROLE_REPLY = re.compile(r'(시작|종료|끝)\s*(?:일자|일|날짜)?\s*(?:이에요|입니다|이요|로|로요)?[.!?]?')
_ADD_EXCLUSION = re.compile(r'추가|더\s*(?:빼|제외)|도\s*(?:빼|제외)')
_CALENDAR_BASIS = 'calendar_source'
_LABELS=dict(calendar_start='차량 규제 시작일',calendar_end='차량 규제 종료일',calendar_days='전체 달력 기간(일)',
             calendar_months='달력 기간 입력(개월)',calendar_weekdays='시행 요일',calendar_excluded='제외 날짜',
             calendar_active='계산에 반영한 시행일 수')


def _numeric_controls(text):
    from .extraction_grounding import MONEY_NUM,find_money,grounded_numeric
    from .traffic_intake import LABELS as PARAMETER_LABELS
    from .traffic_calendar_edit import COST_LABEL,COST_LABELS

    rows={}
    parsed=traffic_inputs(text,context=True)
    for key,(pattern,_) in PARAMS.items():
        named=list(re.finditer(rf'(?:{pattern})\s*(?:은|는|이|가|:)?\s*(-?\d+(?:\.\d+)?)\s*%',text))
        alternative=named and re.match(r'\s*(?:~|에서|부터|또는|혹은|이나|과|와)\s*\d',text[named[0].end():])
        corrected=len(named)>1 and re.search(r'말고|아니라|대신',text[named[0].end():named[-1].start()])
        if parsed.get('traffic_recheck')=='ambiguous_parameters:'+key or alternative or len({row[1] for row in named})>1 and not corrected:
            return rows,(key,'해당 활동 조건에 여러 값이 있습니다. 적용할 비율을 하나만 알려주세요.',None)
        if key in parsed:
            if not 0<=parsed[key]<=100:
                return rows,(key,'차량 참여·면제·준수·순주행 조건은 0~100% 중 하나로 알려주세요.',None)
            rows[key]=dict(value=parsed[key],quote=text,label=PARAMETER_LABELS[key]+'(%)')
    for key,label in COST_LABELS.items():
        generic=COST_LABEL[key] if key=='investment' else '운영비' if key=='operating' else '절감액'
        amounts=list(re.finditer(rf'(?:{generic})\s*(?:은|는|을|를|만|:)?\s*{MONEY_NUM}\s*(?:원|억)',text))
        if not amounts:
            continue
        if len(amounts)>1:
            return rows,(key,f'{label}에 적용할 금액을 하나만 알려주세요.',None)
        try:
            value=find_money(text,r'(?:'+COST_LABEL[key]+r')')
        except ValueError:
            value=None
        if value is None or value<0 or not grounded_numeric(key,value,text,text):
            return rows,(key,f'{label}를 금액과 함께 알려주세요. 운영비와 절감액은 시행하는 날 하루 단위입니다.',amounts[0][0])
        rows[key]=dict(value=value,quote=text,label=label+'(백만원)')
    return rows,None


def _cost_reply(packet,text):
    from .traffic_calendar_edit import COST_LABELS,daily_cost_value

    errors=packet.get('numeric_errors',{})
    if len(errors)!=1:
        return {}
    key,error=next(iter(errors.items()))
    if error['quote'] and (value:=daily_cost_value(key,error['quote'],text)) is not None:
        return {key:dict(value=value,quote=text,label=COST_LABELS[key]+'(백만원)',context_quotes=[error['quote']])}
    return {}


def has_basis(fields):
    return _CALENDAR_BASIS in fields.get('assessment_return',{})


def seed(result,doc,fields):
    if result['kind']!='comparison' or doc['kind']!='integrated_policy_comparison' or doc['request'].get('group')!='short':
        return None
    rows=[row for row in doc['request']['candidates'] if row['id']!='baseline']
    if len(rows)!=1 or rows[0]['id']!='vehicle_restriction' or not rows[0].get('active_dates'):
        return None
    rule=fields.get('traffic_calendar')
    week=fields.get('traffic_week')
    if not rule and week not in WEEKDAYS:
        return None
    first,last=window(doc['request'])
    return dict(start=first.isoformat(),end=last.isoformat(),
                weekdays=list(WEEKDAYS.get(week,rule['weekdays'] if rule else ())),
                excluded=list(rule['excluded']) if rule else [],active_dates=rows[0]['active_dates'].copy())


def _inline_exclusions(text,fields):
    spans=[]
    values=[]
    for match in _DAY_EXCLUDE.finditer(text):
        if calendar.EXCLUDE.search(text[:match.start()]):
            continue
        author_dates=list(FULL_DATE.finditer(match['days']))
        if not author_dates or calendar.PART_DAY.search(FULL_DATE.sub('',match['days'])):
            raise ValueError('제외할 날짜의 연도를 함께 알려주세요. 예를 들어 2026년 11월 18일입니다.')
        spans.append(match.span())
        values.extend(calendar._token(item[0]) for item in author_dates)
    if not spans:
        return text,None
    dates=sorted({*fields.get('excluded',()),*values}) if _ADD_EXCLUSION.search(text) else sorted(set(values))
    cleaned=list(text)
    for start,end in spans:
        cleaned[start:end]=' '*(end-start)
    return ''.join(cleaned),dates


def recognizes(context,text):
    if not context.get('policy_handoff',{}).get('calendar'):
        return False
    if _NO_APPLY.search(text):
        return False
    masked,_=without_source_dates(text)
    pending=(context.get('handoff_calendar') or {}).get('pending')
    if _cost_reply(context.get('handoff_calendar') or {},text):
        return True
    if pending=='date_role' and _ROLE_REPLY.fullmatch(text):
        return True
    if pending and (calendar.YEAR.fullmatch(text) or calendar.MONTH_DAY_REPLY.fullmatch(text)):
        return True
    return bool(FULL_DATE.search(masked) or calendar.RANGE.search(masked) or re.search(r'시작\s*(?:일|월|날짜)|종료\s*(?:일|월|날짜)|끝나는\s*날',masked)
                or calendar._weekday_candidates(masked) or calendar.EXCLUDE.search(masked) or _RESET_DAYS.search(masked)
                or _DAY_EXCLUDE.search(masked) or calendar.NO_HOLIDAY.search(masked) or calendar.WITH_HOLIDAY.search(masked)
                or calendar.OTHER_RULE.search(masked) or _DURATION_CUE.search(masked) or any(_numeric_controls(text)))


def _period(fields):
    return {key:fields[key] for key in ('end','days','months') if key in fields}


def _count(fields):
    result=count_days(fields['start'],**_period(fields),weekdays=fields['weekdays'],excluded=fields.get('excluded',()))
    if result['total']>DATED_DAY_LIMIT:
        raise ValueError(f'달력 기간은 1~{DATED_DAY_LIMIT}일로 알려주세요.')
    if not result['active']:
        raise ValueError('정한 기간에 시행일이 없습니다. 시행 요일이나 제외일을 바꿔 주세요.')
    return result


def _stored(change,controls,text,old):
    rows={row['key']:row['quote'] for row in controls}
    tracked=deepcopy(old)
    for key in _FIELDS:
        if key in change:
            if key in ('start','end'):
                first=tracked.pop('partial_'+key,None) or tracked.pop('month_'+key,None)
                quote=rows.get(key)
                if not quote and key=='end' and 'start' in rows and first:
                    quote=rows['start']
                tracked[key]=dict(quote=quote or text,context_quotes=([first['quote']] if first else []))
            else:
                tracked[key]=dict(quote=rows.get(key,text))
    for key in ('partial_start','partial_end','month_start','month_end'):
        if key in change:
            tracked[key]=dict(quote=rows.get(key,text))
    if 'end' in change:
        for key in ('days','months'):
            tracked.pop(key,None)
    elif set(change)&{'days','months'}:
        tracked.pop('end',None)
        if 'days' in change:
            tracked.pop('months',None)
        if 'months' in change:
            tracked.pop('days',None)
    return tracked


def refresh(context):
    base=context['policy_handoff']['calendar']
    packet=context['handoff_calendar']
    fields=packet['fields']
    target=context['handoff_target']
    try:
        counted=_count(fields) if not calendar._missing(fields) else None
    except (ValueError,OverflowError,KeyError):
        counted=None
    packet['counted']=counted
    same_period=bool(counted and counted['start']==base['start'] and counted['end']==base['end'])
    target['period']='saved' if same_period else 'changed'
    context['period']=([f"{counted['start']}~{counted['end']} · {counted['total']}일"] if counted
                       else [packet['last_text']])
    if (fields.get('weekdays')==base['weekdays'] and fields.get('excluded',[])==base['excluded']
            and not (packet.get('pending') or packet.get('numeric') or packet.get('numeric_errors'))):
        target.pop('calendar_changed',None)
    else:
        target['calendar_changed']=True


def restore(context,key):
    base=context.get('policy_handoff',{}).get('calendar')
    packet=context.get('handoff_calendar')
    if not base or not packet:
        return
    keys=('start','end','days','months','partial_start','partial_end','month_start','month_end','end_year_offset') if key=='period' else ('weekdays','excluded','holiday_dates_required')
    for name in keys:
        packet['fields'].pop(name,None)
        packet['evidence'].pop(name,None)
        if name in base:
            packet['fields'][name]=deepcopy(base[name])
    if key=='execution':
        packet.pop('numeric',None)
        packet.pop('numeric_errors',None)
    packet.pop('pending',None)
    refresh(context)


def update(context,text):
    if not recognizes(context,text):
        return False,None
    original=context['policy_handoff']['calendar']
    existing='handoff_calendar' in context
    packet=context.setdefault('handoff_calendar',dict(fields={key:deepcopy(original[key]) for key in ('start','end','weekdays','excluded')},
                                                       evidence={},last_text=text))
    old=packet['fields']
    pending=packet.get('pending')
    packet['last_text']=text
    try:
        cleaned,dates=_inline_exclusions(text,old)
        masked,conflict=without_source_dates(cleaned)
        if conflict:
            raise ValueError('자료 날짜와 적용 날짜의 역할을 구분해 주세요.')
        if calendar.EXCLUDE.search(masked) and not (calendar.EXCLUDED_DATES.search(masked) or _RESET_DAYS.search(masked)) and not dates:
            packet['pending']='excluded'
            return True,calendar.PROMPTS['excluded']
        if pending=='excluded' and calendar.EXCLUDED_DATES.fullmatch(masked.strip().rstrip('.!?')):
            dates=sorted({calendar._token(day[0]) for day in FULL_DATE.finditer(masked)})
            masked=' ' * len(masked)
        cost_reply=_cost_reply(packet,text)
        if cost_reply:
            masked=' ' * len(masked)
        evidence_context={}
        bare=masked.strip().rstrip('.!?')
        if pending in (None,'date_role') and FULL_DATE.fullmatch(bare):
            packet['unbound_date']=dict(value=calendar._token(bare),quote=bare)
            packet['pending']='date_role'
            return True,'말씀하신 날짜를 시작일로 쓸까요, 종료일로 쓸까요?'
        elif pending=='date_role' and (role:=_ROLE_REPLY.fullmatch(text)) and (item:=packet.get('unbound_date')):
            key='start' if role[1]=='시작' else 'end'
            changes,controls={key:item['value']},[dict(key=key,quote=item['quote'])]
            evidence_context[key]=[text]
            pending=None
        else:
            changes,controls=calendar._changes(old,masked,pending)
        numeric,numeric_issue=_numeric_controls(text)
        numeric.update(cost_reply)
        numeric_errors=packet.setdefault('numeric_errors',{})
        if numeric:
            packet.setdefault('numeric',{}).update(numeric)
            for name in numeric:
                numeric_errors.pop(name,None)
        if numeric_issue:
            name,message,quote=numeric_issue
            numeric_errors[name]=dict(message=message,quote=quote)
        if dates is not None or _RESET_DAYS.search(text):
            changes.update(excluded=dates or [],holiday_dates_required=False)
            controls.append(dict(key='excluded',quote=text))
        elif 'excluded' in changes and _ADD_EXCLUSION.search(text):
            changes['excluded']=sorted({*old.get('excluded',()),*changes['excluded']})
        if 'start' in changes and not (set(changes)&{'end','days','months'}) and _KEEP_LENGTH.search(text):
            changes['days']=(date.fromisoformat(old['end'])-date.fromisoformat(old['start'])).days+1 if 'end' in old else old.get('days')
            if changes['days'] is None:
                changes.pop('days')
                changes['months']=old['months']
        if not changes and not (pending or numeric or numeric_errors):
            if not existing:
                context.pop('handoff_calendar',None)
            return True,None
        packet['fields']=calendar._merge(old,changes)
        packet['evidence']=_stored(changes,controls,text,packet['evidence'])
        for key,quotes in evidence_context.items():
            packet['evidence'][key].setdefault('context_quotes',[]).extend(quotes)
        if set(changes)&{'start','end','partial_start','partial_end'}:
            packet.pop('unbound_date',None)
        unresolved=calendar._missing(packet['fields'])
        if pending=='date_role' and not set(changes)&{'start','end','partial_start','partial_end','month_start','month_end'}:
            unresolved='date_role'
        if not unresolved:
            try:
                _count(packet['fields'])
            except (ValueError,OverflowError) as error:
                unresolved=('excluded' if '제외일은 시작일' in str(error) else 'end' if '종료일은' in str(error) else None)
                raise ValueError(str(error)) from None
            if 'end' not in packet['fields'] and 'end' in packet['evidence']:
                packet['evidence'].pop('end')
        packet['pending']=unresolved
    except (ValueError,AttributeError,OverflowError) as error:
        message=str(error) or '적용할 시작일, 종료일 또는 요일을 확인해 주세요.'
        issue='excluded' if '제외' in message and ('날짜' in message or '연도' in message) else 'end' if '종료일은' in message else None
        packet['pending']=issue or pending
        refresh(context)
        if issue=='excluded':
            message+=' 기존 제외일을 해제하려면 “제외일 해제”라고 답해 주세요.'
        return True,message
    refresh(context)
    if unresolved:
        prompt=calendar.PROMPTS.get(unresolved,{
            'date_role':'말씀하신 날짜를 시작일로 쓸까요, 종료일로 쓸까요?',
            'start_day':'시행을 시작할 날의 일자를 알려주세요.',
            'end_day':'시행을 끝낼 날의 일자를 알려주세요.',
        }.get(unresolved,'날짜 범위를 확인해 주세요.'))
        return True,prompt
    if numeric_errors:
        return True,next(iter(numeric_errors.values()))['message']
    return True,None


def apply(fields,context,meta):
    if not (packet:=context.get('handoff_calendar')):
        return []
    counted=_count(packet['fields'])
    draft=packet['fields']
    fields.update(start=counted['start'],days=counted['total'],traffic_calendar=dict(weekdays=draft['weekdays'],excluded=draft.get('excluded',[])))
    numeric=packet.get('numeric',{})
    fields.update({key:row['value'] for key,row in numeric.items()})
    for key in ('traffic_week','traffic_months','calendar_end','start_month','reference_period'):
        fields.pop(key,None)
    meta[_CALENDAR_BASIS]=dict(original=deepcopy(context['policy_handoff']['calendar']),months=draft.get('months'),
                              intended=deepcopy(prepare(fields)['active_dates']),numeric=list(numeric))
    values=proposed_values(fields)
    evidence=packet['evidence']
    # A partial date confirmation may produce the final ISO value from two authored turns.
    rows=[]
    for key in _FIELDS:
        source=evidence.get(key) or (evidence.get('partial_'+key) if key in ('start','end') else None)
        field='calendar_'+key
        if source and field in values:
            rows.append(dict(key='assessment_return_'+field,value=values[field],label=_LABELS[field],**source))
    for key,source in numeric.items():
        rows.append(dict(key='assessment_return_calendar_'+key,**source))
    return rows


def proposed_values(fields):
    packet=fields['assessment_return'][_CALENDAR_BASIS]
    expected=prepare(fields)
    values=dict(calendar_start=fields['start'],calendar_end=expected['end'],calendar_days=expected['days'],
                calendar_weekdays=fields['traffic_calendar']['weekdays'],calendar_excluded=fields['traffic_calendar']['excluded'],
                calendar_active=len(expected['active_dates']))
    if packet.get('months') is not None:
        values['calendar_months']=packet['months']
    values.update({'calendar_'+key:fields[key] for key in packet.get('numeric',())})
    return values


def realized_values(result):
    fields=result['adapter_request']['fields']
    meta=fields.get('assessment_return',{})
    if _CALENDAR_BASIS not in meta or 'traffic_calendar' not in fields:
        return {}
    doc=result['document']
    vehicle=next((row for row in doc['request']['candidates'] if row['id']=='vehicle_restriction'),None)
    if not vehicle:
        return {}
    values=proposed_values(fields)
    first,last=window(doc['request'])
    values.update(calendar_start=first.isoformat(),calendar_end=last.isoformat(),calendar_days=doc['request']['days'],
                  calendar_active=len(vehicle.get('active_dates',())))
    if vehicle.get('active_dates')!=meta[_CALENDAR_BASIS]['intended']:
        return {}
    return values


def ledger_rows(doc,fields):
    if not has_basis(fields):
        return []
    from datetime import timedelta

    start,end=window(doc['request'])
    active=set(next(row['active_dates'] for row in doc['request']['candidates'] if row['id']=='vehicle_restriction'))
    if active!=set(fields['assessment_return'][_CALENDAR_BASIS]['intended']):
        return []
    rule=fields['traffic_calendar']
    dates=[start+timedelta(days=i) for i in range((end-start).days+1)]
    return [dict(날짜=value,상태='시행' if value in active else '요일 제외' if day.weekday() not in rule['weekdays'] else '지정 제외')
            for day in dates for value in (day.isoformat(),)]
