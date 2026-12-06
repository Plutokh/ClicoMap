"""Read literal pollutant rate revisions before committing comparison inputs."""

from dataclasses import dataclass
import re

from .conversation_parse import SPECIES_KEYS, SPECIES_PATTERNS, species_rate_matches, species_rate_prefix
from .extraction_grounding import _LIST_LINK, _REPLACE_VALUE, _RESTATE_VALUE, _SECOND_LIMIT, _SHARED_UNIT_PART, _TO_VALUE
from .short_comparison import COST_OWNER, DAILY_COST_BASIS, INDUSTRY, POLICIES, VEHICLE


_COST_ROLE = re.compile(r'\s*(?:은|는|이|가|의|을|를|도)?\s*(?:'+DAILY_COST_BASIS+r'\s*)?'
                        r'(?:초기비|설치비|준비비|운영비|절감액|비용|가동비|운전비)')
_BARE_RATE = re.compile(r'(-?\d+(?:\.\d+)?)\s*%(?!\s*(?:신뢰|확률))\s*(감축|감소|증가)?')
_SHARED_RATES = rf'(?P<unitless>(?:-?\d+(?:\.\d+)?\s*(?:{_LIST_LINK})\s*)+)'
_PERCENT_REPLY = re.compile(r'(-?\d+(?:\.\d+)?)\s*%\s*(감축|감소|증가)?\s*'
                            r'(?:으로|로)?\s*(?:하고|하되|요|이요|입니다|이에요|예요|'
                            r'(?:적용|반영)\s*해\s*(?:줘요?|주세요)|(?:해|바꿔)\s*(?:줘요?|주세요))?[.!?]?')


_CANDIDATE_LEAD = re.compile(
    rf'(?:(?P<vehicle>{POLICIES[VEHICLE]}|차량|자동차)|(?P<industry>{POLICIES[INDUSTRY]}|사업장|공장|산업))'
    r'\s*(?:쪽|의|은|는)?\s+',re.I)
_DIRECTIVE_HEAD = r'\s*(?P<particle>에(?:는|만|도)?|에게|쪽에|쪽은|은|는|을|를|이|가|만|도)?\s*(?:(?:모두|전부|둘\s*다)\s*)?'
_DECLINE = (r'(?:(?:(?:적용|반영|입력|사용|대입|포함)\s*하|쓰|넣)지\s*'
            r'(?:말(?:고|아(?:요|주세요)?|아야)|마(?:요|세요)?|않(?:고|아(?:요)?|겠습니다|습니다|는다?))|'
            r'(?:제외|취소)(?:하고|해\s*(?:줘요?|주세요)|해요|합니다|하세요)|빼(?:고|\s*줘요?|\s*주세요))')
_RETAIN = (r'(?:(?:기존대로|변경\s*없이|그대로)\s*)?(?:유지|고정)(?:하(?:고|되|세요)|해|합니다)|'
           r'그대로\s*(?:두고|두세요|둬(?:요|\s*줘요?)?)|'
           r'(?:바꾸|건드리|변경하|수정하)지\s*(?:말고|마(?:세요|요)?|않고)')
_APPLY = (r'(?:적용|반영|입력|사용|대입|설정)(?:해|하(?:고|되|세요|겠습니다)|합니다|할게요|한\s*(?:뒤|다음|후|상태로))|'
          r'(?:써|넣어)\s*(?:줘요?|주세요)')
_DIRECTIVE = re.compile(_DIRECTIVE_HEAD+rf'(?:(?P<decline>{_DECLINE})|(?P<retain>{_RETAIN})|(?P<apply>{_APPLY}))')
_ONLY_OWNER = re.compile(r'\s*(?:에만|만)(?:요)?[.!?]*\s*$')
_DIRECTION_OWNERS = {INDUSTRY:INDUSTRY,VEHICLE:VEHICLE,'industrial':INDUSTRY,'vehicle':VEHICLE}


@dataclass(frozen=True)
class RateOptions:
    values: tuple[float, ...]
    quote: str


@dataclass(frozen=True)
class RateDeclaration:
    part_start: int
    part_end: int
    end: int
    values: list[float]
    revised: bool


@dataclass(frozen=True)
class RateDirection:
    key: str
    value: float
    quote: str
    retain: tuple[str | None, ...]
    decline: tuple[str | None, ...]
    apply: tuple[str | None, ...]
    replacement: float | None = None


def cost_owners(part):
    return [owner for owner in COST_OWNER.finditer(part) if _COST_ROLE.match(part,owner.end())]


def rate_parts(part):
    """Start an independently labelled cost clause even without punctuation."""
    start=0
    for owner in cost_owners(part):
        if segment:=part[start:owner.start()].rstrip():
            yield segment
        start=owner.start()
    if segment:=part[start:].strip():
        yield segment


def field_for(key, owner):
    if owner in ('사업장','산업',INDUSTRY):
        return 'industrial_'+key
    if owner in ('차량','도로',VEHICLE):
        return 'vehicle_'+key
    return key


def _signed(number,direction,*,inherit=False):
    value=float(number)
    return -abs(value) if direction=='증가' or direction is None and inherit else value


def _values(part, match, end):
    increase='증가율' in match[0]
    shared=match.groupdict().get('unitless')
    values=[_signed(token['omitted'],None,inherit=increase) for token in _SHARED_UNIT_PART.finditer(shared or '')]
    values.append(_signed(match['number'],match['direction'],inherit=increase) if shared else _signed(match[2],match[3],inherit=increase))
    changed=bool(shared)
    cursor=match.end()
    while link:=_SECOND_LIMIT.match(part,cursor,end):
        replacement=_BARE_RATE.match(part,link.end(),end)
        correct=bool(_REPLACE_VALUE.fullmatch(link['link']))
        if not replacement:
            if correct:
                return [],True,cursor
            break
        if link['link']=='에서' and not _TO_VALUE.match(part,replacement.end(),end):
            break
        correct=correct or link['link']=='에서'
        if correct:
            values.clear()
        values.append(_signed(*replacement.groups(),inherit=increase))
        changed=True
        cursor=replacement.end()
    return values,changed,cursor


def _matches(text,species):
    shared=re.finditer(species_rate_prefix(species)+_SHARED_RATES+
                       r'(?P<number>-?\d+(?:\.\d+)?)\s*%(?!\s*(?:신뢰|확률))\s*(?P<direction>감축|감소|증가)?',text,re.I)
    return [*species_rate_matches(text,species),*shared]


def _rate_matches(part):
    return sorted((match.start(),tag+'_pct',match) for species,tag in SPECIES_KEYS.items()
                  for match in _matches(part,species))


def owner_for(field):
    if field.startswith('industrial_'):
        return INDUSTRY
    if field.startswith('vehicle_'):
        return VEHICLE
    return None


def rate_directions(text):
    """Scope keep, decline and apply directions to the rate mentioned immediately before them."""
    from .emission_review_question import _followup_parts, _OWNER

    for clause,_ in _followup_parts(text):
        for part in rate_parts(clause):
            matches=_rate_matches(part)
            for index,(start,key,match) in enumerate(matches):
                end=matches[index+1][0] if index+1<len(matches) else len(part)
                prefix=owner_for(field_for(key,match[1]))
                values,_,cursor=_values(part,match,end)
                if not values:
                    continue
                tail=part[cursor:end]
                actions={kind:[] for kind in ('retain','decline','apply')}
                limited=[]
                replacement=None
                if first:=_DIRECTIVE.match(tail):
                    actions[first.lastgroup].append(prefix)
                    if first['decline']:
                        suffix=tail[first.end():].lstrip()
                        new=_BARE_RATE.match(suffix)
                        if new and _TO_VALUE.match(suffix,new.end()):
                            replacement=_signed(*new.groups(),inherit='증가율' in match[0])
                cost_names={m.start() for m in cost_owners(tail)}
                for owner in _OWNER.finditer(tail):
                    candidate=_DIRECTION_OWNERS.get(owner.lastgroup)
                    if owner.start() in cost_names or not (candidate or owner.lastgroup=='all'):
                        continue
                    if directive:=_DIRECTIVE.match(tail,owner.end()):
                        if candidate is None and directive['apply']:
                            actions['apply'].extend((VEHICLE,INDUSTRY))
                        else:
                            actions[directive.lastgroup].append(candidate)
                        if directive['decline'] and directive['particle'] in ('에만','만'):
                            limited.append(candidate)
                        if directive['apply'] and directive['particle'] in ('에도','도'):
                            for earlier in limited:
                                actions['decline'].remove(earlier)
                                actions['apply'].append(earlier)
                            limited.clear()
                    elif candidate and (actions['decline'] or actions['retain']) and _ONLY_OWNER.match(tail,owner.end()):
                        actions['apply'].append(candidate)
                if any(actions.values()):
                    quote=part[start:end].rstrip(' ,;')
                    for value in values:
                        yield RateDirection(key,value,quote,tuple(actions['retain']),tuple(actions['decline']),tuple(actions['apply']),replacement)


def alternatives(parts, text):
    """Return corrections and conflicts; keep repeated entries separable by material and owner."""
    grouped={}
    last_field={}
    offset=0
    for part in parts:
        start=text.find(part,offset)
        if start<0:
            continue
        offset=start+len(part)
        matches=_rate_matches(part)
        for index,(_,key,match) in enumerate(matches):
            end=matches[index+1][0] if index+1<len(matches) else len(part)
            field=field_for(key,match[1])
            values,changed,_=_values(part,match,end)
            if field==key and key in last_field:
                previous=last_field[key]
                if _REPLACE_VALUE.fullmatch(text[grouped[previous][-1].end:start+match.start()]):
                    field=previous
            entries=grouped.setdefault(field,[])
            if entries:
                between=text[entries[-1].end:start+match.start()]
                if _REPLACE_VALUE.fullmatch(between) or _RESTATE_VALUE.search(between):
                    entries.clear()
                    changed=True
            entries.append(RateDeclaration(start,offset,start+match.end(),values,changed))
            last_field[key]=field
    edits={}
    for field,entries in grouped.items():
        values=tuple(dict.fromkeys(value for entry in entries for value in entry.values))
        if len(values)>1 or any(entry.revised for entry in entries):
            edits[field]=RateOptions(values,text[entries[0].part_start:entries[-1].part_end])
    return edits


def value_reply(text):
    if match:=_PERCENT_REPLY.fullmatch(text.strip()):
        return _signed(*match.groups())
    return None


def owner_reply_prefix(text):
    if match:=_CANDIDATE_LEAD.match(text):
        return VEHICLE if match['vehicle'] else INDUSTRY, text[match.end():]
    return None,text


def retains_parameter(tail):
    return bool((direction:=_DIRECTIVE.match(tail)) and (direction['decline'] or direction['retain']))


def qualified_reply(text, keys):
    """Strip an explicit leading material, rejecting replies addressed to a different one."""
    for species,key in SPECIES_KEYS.items():
        label=re.match(r'(?:'+SPECIES_PATTERNS[species]+r')(?:\s*(?:직접\s*배출\s*)?(?:순\s*)?(?:감축률|저감률|증가율))?'
                       r'\s*(?:부터|은|는|을|를|만|:)\s*',text,re.I)
        if label:
            return text[label.end():] if key+'_pct' in keys else None
    return text
