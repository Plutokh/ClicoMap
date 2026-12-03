"""Move the deadline of one saved monthly or cumulative reduction constraint."""

from dataclasses import dataclass
import re

from clicomap.planning.pathway_service import months

from .calendar_intake import TOKEN, value as calendar_amount
from .pathway_target_calendar import CALENDAR_DATE, MONTH_END, RELATIVE_DATE, ResolvedMonth, calendar_month, relative_month, shift_month
from .pathway_target_removal import TargetScopeQuestion, label, matched_targets, select_one
from .pathway_year_targets import MASS, input_key


DEADLINES = 'conversation_target_deadlines'
_TARGET = re.compile(r'목표|하한|감축\s*조건')
_DEADLINE = re.compile(r'마감(?:\s*(?:월|일자|일|시점))?|기한|달성\s*시점')
_MOVE = re.compile(r'옮겨|옮기|바꿔|바꾸|변경|앞당|당겨|당기|미뤄|미루|늦춰|늦추|연기|연장|(?:앞|뒤)로')
_NEW_DATE_TAIL = re.compile(r'\s*(?:(?:으)?로|까지)(?!였|이었|잡았)')
_REJECT = re.compile(r'예시|방법|여부|표에서|보고서|또는|혹은|거나|하지\s*마|하지\s*않|바꾸지|옮기지|했나요|했는지|됐나요|됐는지|예산|가동률|설치|종료\s*일|평가\s*기간|효과\s*지연')
_DAY = re.compile(r'(?:월\s*\d{1,2}\s*일|-\d{2}-\d{2}(?!\d))')
_EARLIER = re.compile(r'앞당|당겨|당기')
_LATER = re.compile(r'미뤄|미루|늦춰|늦추|연기|연장')
_SHIFT = re.compile(rf'(?<![\d.])(?:(?P<half>반)\s*년|(?P<count>{TOKEN})\s*(?P<unit>개월|달|년|해)(?!\s*(?:차|\d{{1,2}}\s*월)))')
_CUTOFF_ANCHOR = r'(?:기존|현재|원래|앞서\s*정한)\s*(?:목표(?:의)?\s*)?(?:마감|기한)(?:\s*(?:월|일|시점))?'
_OFFSET_ANCHOR = re.compile(_CUTOFF_ANCHOR+r'\s*(?:에서|보다|기준(?:으로)?|의)')
_LINKED_ANCHOR = re.compile(_CUTOFF_ANCHOR+r'\s*(?:의|기준(?:으로)?)?\s*$')
_DATE_LIMIT = re.compile(r'[~∼–]|대략|약\s*\d|정도|사이|한두|두세|서너')
_BARE_MONTH = re.compile(rf'(?<!\d)(?P<month>\d{{1,2}})\s*월{MONTH_END}\s*(?:으로|로|까지)')
_MONTH_REPLY = re.compile(rf'(?P<month>0?[1-9]|1[0-2])\s*월{MONTH_END}\s*(?:으로|로|까지|이요|요)?')
_YEAR_REPLY = re.compile(r'(?P<year>20\d{2})\s*년\s*(?:으로|로|까지|이요|요)?')
_SHIFT_REPLY_TAIL = re.compile(r'\s*(?:(?:앞당겨|당겨|미뤄|늦춰|연장해|연기해|전|후|앞|뒤)'
                              r'\s*(?:으로|로)?\s*(?:줘요?|주세요|요|이요)?)?\s*')


class TargetDeadlineQuestion(TargetScopeQuestion):
    """The target description is retained while only its destination is missing."""

    def __init__(self,message,clause,*,part=None):
        super().__init__(message,clause)
        self.part=part


@dataclass(frozen=True)
class DeadlineIntent:
    description: str
    explicit: str | None = None
    relative: re.Match | None = None
    offset: int | None = None
    linked_to_cutoff: bool = False
    retained_month: int | None = None
    original_year_reply: bool = False
    earlier_quote: str | None = None


@dataclass(frozen=True)
class TargetMove:
    target: dict
    date: ResolvedMonth
    from_month: str
    to_index: int
    earlier_quote: str | None


def recognizes(text):
    return bool(_TARGET.search(text) and _DEADLINE.search(text) and _MOVE.search(text))


def date_reply(text):
    value=text.strip().rstrip('.!?。！？')
    if _MONTH_REPLY.fullmatch(value):
        return True
    if any(re.fullmatch(pattern.pattern+r'\s*(?:로|으로|까지|이요|요)?',value) for pattern in (CALENDAR_DATE,RELATIVE_DATE)):
        return True
    spans=list(_SHIFT.finditer(value))
    if not spans or any(value[a.end():b.start()].strip() for a,b in zip(spans,spans[1:])):
        return False
    prefix=value[:spans[0].start()].strip()
    return bool((not prefix or _OFFSET_ANCHOR.fullmatch(prefix)) and _SHIFT_REPLY_TAIL.fullmatch(value[spans[-1].end():]))


def _date_part(reply):
    if not reply:
        return None
    value=reply.strip().rstrip('.!?。！？')
    for field,pattern in (('year',_YEAR_REPLY),('month',_MONTH_REPLY)):
        if match:=pattern.fullmatch(value):
            return dict(field=field,value=int(match[field]),quote=reply)
    return None


def current(plan):
    targets={input_key(plan,row):row['minimum_kg'] for row in plan['targets']}
    return {key:change for key,change in plan['provenance'].get(DEADLINES,{}).items()
            if change['minimum_kg']==targets.get(key)}


def input_values(plan):
    values={}
    for key,change in current(plan).items():
        values[key+'_deadline']=change['to']
        values[key+'_deadline_basis']=[change['from'],change['minimum_kg'],change.get('calendar')]
        if change.get('calendar',{}).get('kind')=='offset':
            values[key+'_deadline_offset']=change['calendar']['offset']
            values[key+'_deadline_offset_basis']=values[key+'_deadline_basis']
    return values


def prune(plan):
    if DEADLINES in plan['provenance']:
        plan['provenance'][DEADLINES]=current(plan)


def _coordinates(text, *, answer=False):
    dates=sorted([*CALENDAR_DATE.finditer(text),*RELATIVE_DATE.finditer(text)],key=lambda match:match.start())
    candidates=[match for match in dates if (_NEW_DATE_TAIL.match(text[match.end():]) or
                answer and not text[:match.start()].strip() and re.fullmatch(r'\s*(?:이요|요)?[.!?。！？]*',text[match.end():]))]
    return dates,candidates


def _outside(pattern, text, dates):
    return [match for match in pattern.finditer(text)
            if not any(date.start()<match.end() and match.start()<date.end() for date in dates)]


def _duration(text, direction_hint, clause, dates):
    items=_outside(_SHIFT,text,dates)
    if not items:
        return None
    if _DATE_LIMIT.search(text) or len(items)>2 or (len(items)==2 and not (
            items[0]['unit'] in ('년','해') and items[1]['unit'] in ('개월','달') and not text[items[0].end():items[1].start()].strip())):
        raise TargetDeadlineQuestion('마감을 옮길 정수 개월 수 하나 또는 새 마감 월을 알려주세요.',clause)
    first,last=items[0],items[-1]
    before,after=text[:first.start()],text[last.end():]
    earlier,later=bool(_EARLIER.search(text)),bool(_LATER.search(text))
    if _OFFSET_ANCHOR.search(before):
        earlier|=bool(re.match(r'\s*(?:전|앞)',after))
        later|=bool(re.match(r'\s*(?:후|뒤)',after))
    if not earlier and not later and direction_hint:
        earlier,later=bool(_EARLIER.search(direction_hint)),bool(_LATER.search(direction_hint))
    count=sum(6 if item['half'] else calendar_amount(item['count'])*(12 if item['unit'] in ('년','해') else 1) for item in items)
    if earlier==later or not 1<=count<=120 or not float(count).is_integer() or any(item['count'] and calendar_amount(item['count'])<0 for item in items):
        raise TargetDeadlineQuestion('기존 마감에서 앞당길지 늦출지와 정수 개월 수를 알려주세요. 예를 들어 “6개월 앞당겨줘”입니다.',clause)
    return (-int(count) if earlier else int(count)),(first.start(),last.end())


def _destination(clause, correction, earlier_part=None):
    wording=correction or clause
    current_part=_date_part(correction)
    earlier_quote=None
    if current_part and earlier_part and current_part['field']!=earlier_part['field']:
        date={part['field']:part['value'] for part in (current_part,earlier_part)}
        wording=f"{date['year']}년 {date['month']}월"
        earlier_quote=earlier_part['quote']
    dates,candidates=_coordinates(wording,answer=correction is not None)
    if len(candidates)>1 or len(dates)>2 or _DATE_LIMIT.search(wording) or _DAY.search(wording):
        raise TargetDeadlineQuestion('기존 마감의 기준과 새 마감 월을 각각 하나만 알려주세요.',clause)
    match=candidates[0] if candidates else None
    original_dates,original_candidates=(_coordinates(clause) if correction else (dates,candidates))
    bare=_outside(_BARE_MONTH,clause,original_dates)
    retained_month=int(bare[0]['month']) if len(bare)==1 and 1<=int(bare[0]['month'])<=12 else None
    month_answer=_MONTH_REPLY.fullmatch(wording.strip().rstrip('.!?。！？')) if correction else None
    original_year_reply=False
    if month_answer:
        old=original_candidates[0] if len(original_candidates)==1 else None
        year_only=old and not (old['month'] or old['end'] or ('iso' in old.groupdict() and old['iso']))
        if not year_only or ('clock_month' in old.groupdict() and old['clock_month']):
            raise TargetDeadlineQuestion(f"새 마감 월은 {month_answer['month']}월로 확인했어요. 어느 연도인가요?",clause,part=current_part)
        match=old
        retained_month=int(month_answer['month'])
        original_year_reply=True
    offset=_duration(wording,clause if correction else None,clause,dates)
    if not match and not offset:
        if retained_month is not None:
            raise TargetDeadlineQuestion(f'새 마감은 {retained_month}월로 확인했어요. 어느 연도인가요?',clause)
        raise TargetDeadlineQuestion('새 마감 월을 알려주세요. 예를 들어 “2028년 6월로”라고 입력할 수 있어요.',clause)
    spans=[]
    linked=False
    if match:
        if not original_year_reply and any(other.end()<=match.start() and not wording[other.end():match.start()].strip()
                                           for other in dates if other is not match):
            raise TargetDeadlineQuestion('상대 시점과 연도를 함께 적어 주셨어요. 적용할 연도와 월을 한 번만 알려주세요.',clause)
        relative='clock_year' in match.groupdict()
        explicit=None if relative else calendar_month(match)
        if relative and match['anchor_year']:
            source_dates=[other for other in original_dates if other not in original_candidates and 'year' in other.groupdict()
                          and calendar_month(other) and re.match(r'\s*(?:에서|마감|기한|의)',clause[other.end():])]
            link_text=clause if original_year_reply else wording
            linked=bool(_LINKED_ANCHOR.search(link_text[:match.start()]) or source_dates)
            if not linked:
                raise TargetDeadlineQuestion('“다음 해”의 기준 연도를 알려주세요. 기존 마감의 다음 해라면 그 기준을 함께 적어 주세요.',clause)
        if not relative and not explicit:
            if correction and retained_month:
                explicit=f"{match['year']}-{retained_month:02d}"
            else:
                raise TargetDeadlineQuestion(f"새 마감 연도는 {match['year']}년으로 확인했어요. 몇 월인가요?",clause,part=current_part)
        if relative and (match['clock_year'] or match['anchor_year']) and not (match['month'] or match['end'] or retained_month):
            raise TargetDeadlineQuestion(f'“{match[0].strip()}”의 몇 월로 옮길까요?',clause)
        spans.append(match.span())
    if offset:spans.append(offset[1])
    if correction:
        spans=[item.span() for item in original_candidates]
        spans.extend(item.span() for item in _outside(_SHIFT,clause,original_dates))
        spans.extend(item.span() for item in bare)
    description=list(clause)
    for start,end in spans:
        description[start:end]=' '*(end-start)
    return DeadlineIntent(''.join(description),explicit if match else None,match if match and relative else None,
                          offset[0] if offset else None,linked,retained_month if correction else None,original_year_reply,earlier_quote)


def resolve(plan, clause, *, scope=None, correction=None, today=None, scope_today=None, correction_today=None,
            other_description='', earlier_part=None):
    if _REJECT.search(clause) or correction and _REJECT.search(correction) or any(
            re.match(r'\s*(?:으)?로',clause[match.end():]) for match in MASS.finditer(clause)):
        raise TargetScopeQuestion('마감만 변경하려면 다른 조건을 별도 문장으로 알려주세요.',clause)
    intent=_destination(clause,correction,earlier_part)
    clock=months(plan['start'],plan['months'])
    description=f'{intent.description} {other_description}'
    old=select_one(plan,matched_targets(plan,description,plan['targets'],clause,scope=scope,today=today,scope_today=scope_today),clause,'변경')
    if old['kind']=='yearly':
        raise TargetScopeQuestion('사업연차 목표는 계획 시작 기준 12개월 합계입니다. 새 월까지의 누적 목표를 원하시면 물질과 목표량을 함께 알려주세요.',clause)
    cutoff=clock[old['month']]
    resolved=ResolvedMonth(intent.explicit,{}) if intent.explicit else None
    if intent.relative:
        try:
            reference=today if intent.original_year_reply else correction_today or today
            resolved=relative_month(intent.relative,today=reference,cutoff=cutoff if intent.linked_to_cutoff else None,
                                    allow_year_only=intent.retained_month is not None)
            if len(resolved.month)==4:
                resolved=ResolvedMonth(f'{resolved.month}-{intent.retained_month:02d}',resolved.basis)
        except ValueError as error:
            raise TargetDeadlineQuestion(str(error),clause) from error
    if intent.offset is not None:
        moved=shift_month(cutoff,intent.offset)
        if resolved and moved!=resolved.month:
            raise TargetDeadlineQuestion(f'개월 수로 계산하면 {moved}이고 적어 주신 날짜는 {resolved.month}입니다. 적용할 새 마감 월을 확인해 주세요.',clause)
        resolved=ResolvedMonth(moved,dict(kind='offset',base=cutoff,offset=intent.offset))
    date=resolved.month
    if date not in clock or clock.index(date)<plan['frozen_months']:
        raise TargetDeadlineQuestion(f'계산한 마감 {date}이 현재 적용 가능한 월을 벗어납니다. 평가기간 {clock[0]}~{clock[-1]} 안의 확정되지 않은 월을 알려주세요.',clause)
    new_index=clock.index(date)
    if (_EARLIER.search(clause) and new_index>old['month']) or (_LATER.search(clause) and new_index<old['month']):
        direction='앞당기는' if _EARLIER.search(clause) else '늦추는'
        raise TargetDeadlineQuestion(f"마감을 {direction} 방향과 입력하신 월이 일치하지 않아요. 기존 마감 {clock[old['month']]} 기준으로 새 마감 월을 알려주세요.",clause)
    if new_index!=old['month'] and any((row['species'],row['kind'],row['month'])==(old['species'],old['kind'],new_index)
                                       for row in plan['targets']):
        raise TargetDeadlineQuestion(f'{date}에 같은 물질과 기준의 목표가 이미 있어요. 적용할 다른 마감 월을 알려주세요.',clause)
    return TargetMove(old,resolved,cutoff,new_index,intent.earlier_quote)


def apply_move(plan,move,clause,*,scope_quote=None,correction=None,minimum_kg=None):
    from .pathway_objectives import DECLARED_OBJECTIVES

    old,date=move.target,move.date.month
    applied_amount=old['minimum_kg'] if minimum_kg is None else minimum_kg
    if move.to_index==old['month']:
        if applied_amount!=old['minimum_kg']:
            plan['targets']=[{**row,'minimum_kg':applied_amount} if row is old else row for row in plan['targets']]
        return [],label(plan,old)+' 마감 유지',None
    changed={**old,'month':move.to_index,'minimum_kg':applied_amount}
    key=input_key(plan,changed)
    plan['targets']=[changed if row is old else row for row in plan['targets']]
    cutoff=move.from_month
    change={'minimum_kg':applied_amount,'from':cutoff,'from_index':old['month'],'to':date}
    if move.date.basis:change['calendar']=move.date.basis
    plan['provenance'].setdefault(DEADLINES,{})[key]=change
    plan['provenance'][DECLARED_OBJECTIVES]=True
    basis='누적' if old['kind']=='cumulative' else '당월'
    output=dict(key=key+'_deadline',value=date,label=f"{old['species']} {basis} {applied_amount:g}kg의 새 마감 월",quote=correction or clause)
    calendar=move.date.basis
    if calendar.get('kind')=='offset':
        output.update(key=key+'_deadline_offset',value=calendar['offset'],
                      label=f'{cutoff} 기준 {old["species"]} {basis} 목표의 마감 이동 · 달력 개월')
    elif calendar:
        name='대화 기준일' if calendar['kind'].startswith('clock') else '기존 마감'
        output['label']+=f" · {name} {calendar['base']}"
    confirmed_scope=scope_quote or (clause if correction else None)
    if confirmed_scope:output.update(scope_quote=confirmed_scope,basis_confirmation=True)
    if correction and scope_quote:output['context_quotes']=[clause]
    if move.earlier_quote:output.setdefault('context_quotes',[]).append(move.earlier_quote)
    return [output],f"{old['species']} {basis} 최소 {applied_amount:g}kg 마감 {cutoff} → {date}",key+'_deadline'


def apply(plan, clause, *, scope=None, scope_quote=None, correction=None, today=None, scope_today=None, correction_today=None,
          earlier_part=None):
    move=resolve(plan,clause,scope=scope,correction=correction,today=today,scope_today=scope_today,
                 correction_today=correction_today,earlier_part=earlier_part)
    return apply_move(plan,move,clause,scope_quote=scope_quote,correction=correction)
