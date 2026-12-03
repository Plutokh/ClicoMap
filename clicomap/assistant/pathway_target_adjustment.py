"""Apply an authored numeric change to an unambiguously selected, saved floor."""

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
import re

from .extraction_grounding import number_value
from .pathway_target_calendar import CALENDAR_DATE, RELATIVE_DATE
from .pathway_target_removal import TargetScopeQuestion, label, matched_targets, select_one
from .pathway_year_targets import (MASS, RULES, YEAR, _species, apply as apply_targets, input_key, is_recurring,
                                   mass_has_rate, rule_key)


ADJUSTMENTS = 'conversation_target_adjustments'
_FLOOR = re.compile(r'목표|하한|최소\s*감축|감축\s*조건')
_UP = r'높여|높이|올려|올리|늘려|늘리|증가|상향|강화'
_DOWN = r'낮춰|낮추|줄여|줄이|내려|내리|감소|하향|완화'
_CHANGE = re.compile(rf'바꿔|바꾸|변경|조정|수정|별도\s*적용|설정|{_UP}|{_DOWN}')
FACTOR = re.compile(r'(?<![\d.,])(?P<multiplier>\d+(?:\.\d+)?|두|한|세|네|다섯|열)\s*배(?!출)|(?P<half>절반|반\s*으로)|(?P<double>갑절)')
_PERCENT = re.compile(r'(?<![\d.,])(?P<value>\d+(?:\.\d+)?)\s*(?:%|퍼센트)(?!\s*[pP]|포인트)')
_DELTA = re.compile(rf'(?<![가-힣])더(?=\s|$|{_UP}|{_DOWN})|만큼|기존\s*(?:값|목표)?\s*보다')
_AMBIGUOUS = re.compile(r'또는|혹은|거나|말고|아니라|미만|초과|이하|정도|대략|약\s*\d|사이|[~–]|\d+\s*-\s*\d+(?:\.\d+)?\s*(?:kg|톤|%|배)', re.I)
_NON_EDIT = re.compile(r'하지\s*마|하지\s*않|바꾸지|높이지|낮추지|줄이지|늘리지|조정하지|변경하지|예시|방법|여부|화면|표에서|보고서|이력')
_END_UNCHANGED = re.compile(r'[,， ]*나머지(?:\s*조건)?(?:는|를)?\s*(?:그대로|유지)(?:해\s*줘|해주세요)?[.!?。！？]*$')
_KEEP_PREFIX = re.compile(r'^(?P<target>[^;\n]*?(?:목표|하한)[^;\n]*?)\s*(?:그대로\s*(?:두고|유지하고)|유지(?:하고|하되))\s*[,，]?\s*')
_ORIGIN = re.compile(r'기존(?:의|\s*(?:하한|목표|값)(?:의|\s*대비))|원래\s*(?:하한|목표|값)(?:의|\s*대비)')
_KOREAN_FACTORS = {'한':1, '두':2, '세':3, '네':4, '다섯':5, '열':10}
_AMOUNTS = (('mass',MASS),('factor',FACTOR),('percent',_PERCENT))
_CHANGE_FROM = re.compile(r'\s*에서\s*(?:최소\s*)?')
_INVALID_OPERAND = re.compile(r'(?<!\d)[-−]\s*\d|\+\s*\d|마이너스|%\s*[pP]|퍼센트\s*포인트')


@dataclass(frozen=True)
class AmountEdit:
    method: str
    value: float
    start: int
    stop: int
    asserted_old: float | None = None


class TargetAmountQuestion(TargetScopeQuestion):
    """The existing target can still be resolved when the numeric intent is rephrased."""


def relative_value(text):
    return bool(FACTOR.search(text) or (_DELTA.search(text) and (MASS.search(text) or _PERCENT.search(text))))


def factor_amount(match):
    multiplier=match['multiplier']
    if match['half']:return .5
    if match['double']:return 2.
    return float(_KOREAN_FACTORS[multiplier]) if multiplier in _KOREAN_FACTORS else float(multiplier)


def _to_value(text, match):
    return bool(re.match(r'\s*(?:이상\s*)?(?:으)?로',text[match.end():]))


def _repeats(text):
    return any(marker.lastgroup in ('all','full') for marker in YEAR.finditer(text))


def _changed_phrase(text):
    text=_END_UNCHANGED.sub('',text)
    if match:=_KEEP_PREFIX.match(text):
        kept=match['target']
        if not _CHANGE.search(kept) and not relative_value(kept):
            return text[match.end():]
    return text


def recognizes(text):
    text=_changed_phrase(text)
    if not _FLOOR.search(text):
        return False
    if relative_value(text):
        return True
    if matches:=list(MASS.finditer(text)):
        match=matches[0]
        if _repeats(text):
            return bool(_CHANGE.search(text) and _to_value(text,matches[-1]))
        return _to_value(text,match) or bool(_CHANGE.search(text) and not re.search(r'최소\s*(?:비용|지출|지원금)|최대화',text))
    return bool(_PERCENT.search(text) and _CHANGE.search(text))


def _kg(match):
    return number_value(match['number'])*(1 if match['unit'].lower()=='kg' else 1000)


def _operation(text, clause):
    matches = [(kind,match) for kind,pattern in _AMOUNTS
               for match in pattern.finditer(text)]
    if _AMBIGUOUS.search(text) or _INVALID_OPERAND.search(text):
        matches=[]
    if len(matches)==2 and all(kind=='mass' for kind,_ in matches):
        first,last=sorted((match for _,match in matches),key=lambda match:match.start())
        if (_CHANGE_FROM.fullmatch(text[first.end():last.start()]) and _to_value(text,last)
                and not any(mass_has_rate(text,match) for match in (first,last)) and not _DELTA.search(text)):
            return AmountEdit('set',_kg(last),first.start(),last.end(),_kg(first))
    if len(matches)!=1:
        raise TargetAmountQuestion('새 목표량 또는 기존 목표에서 더하거나 뺄 양을 하나만 알려주세요. 예를 들어 “20kg으로” 또는 “5kg 더 높여줘”라고 적을 수 있어요.',clause)
    kind,match=matches[0]
    if kind=='mass' and mass_has_rate(text,match):
        raise TargetAmountQuestion('기간당 감축량과 목표 기간의 총량을 구분합니다. 그 기간 전체에 적용할 변경량을 kg 또는 톤으로 알려주세요.',clause)
    more,less=bool(re.search(_UP+r'|추가',text)),bool(re.search(_DOWN,text))
    destination=_to_value(text,match)
    relative=bool(_DELTA.search(text) or kind=='percent' and not destination and _ORIGIN.search(text))
    suffix=text[match.end():]
    if ('이상' in text and not (kind=='mass' and re.match(r'\s*이상\s*(?:으)?로',suffix))
            or relative and re.search(r'최소\s*$',text[:match.start()])):
        raise TargetAmountQuestion('한 번 적용할 정확한 변경량 또는 변경 후 최소 목표를 알려주세요.',clause)
    if kind=='mass':
        operand=_kg(match)
        if destination and not relative:
            return AmountEdit('set',operand,match.start(),match.end())
        if relative and (more!=less) and not destination:
            return AmountEdit('add' if more else 'subtract',operand,match.start(),match.end())
    elif kind=='factor':
        operand=factor_amount(match)
        if not relative and (not more or operand>=1) and (not less or operand<=1):
            return AmountEdit('multiply',operand,match.start(),match.end())
    else:
        operand=float(match['value'])
        if relative and (more!=less) and not destination:
            return AmountEdit('increase_percent' if more else 'decrease_percent',operand,match.start(),match.end())
        if destination and not relative and _ORIGIN.search(text):
            return AmountEdit('set_percent',operand,match.start(),match.end())
    raise TargetAmountQuestion('기존 목표에서 증감할 값인지, 바꾼 뒤의 목표값인지 구분해 주세요. 예를 들어 “5kg 더 높여줘” 또는 “20kg으로 바꿔줘”라고 적어 주세요.',clause)


def amount_reply(text):
    """An operand-only reply may inherit the original target, never introduce one."""
    if not any(pattern.search(text) for _,pattern in _AMOUNTS):
        return False
    remainder=text
    for _,pattern in _AMOUNTS:
        remainder=pattern.sub('',remainder)
    allowed=rf'더|만큼|기존(?:의|\s*목표\s*대비)|(?:으)?로|에서|최소|이상|{_CHANGE.pattern}|해\s*줘|줘|주세요|해요|이요|요|[\s.,!?。！？]'
    return not re.sub(allowed,'',remainder).strip()


def value_after(before, operation, operand):
    before, operand=Decimal(str(before)),Decimal(str(operand))
    if operation=='set':return float(operand)
    if operation=='add':return float(before+operand)
    if operation=='subtract':return float(before-operand)
    if operation=='multiply':return float(before*operand)
    if operation=='increase_percent':return float(before*(1+operand/100))
    if operation=='decrease_percent':return float(before*(1-operand/100))
    if operation=='set_percent':return float(before*(operand/100))
    raise ValueError('등록되지 않은 목표량 연산입니다.')


def current(plan):
    targets={input_key(plan,row):(row['minimum_kg'],is_recurring(plan,row)) for row in plan['targets']}
    targets.update({rule_key(plan,species):(rule['minimum_kg'],True)
                    for species,rule in plan['provenance'].get(RULES,{}).items()})
    return {key:entry for key,entry in plan['provenance'].get(ADJUSTMENTS,{}).items()
            if targets.get(key)==(entry['after_kg'],entry.get('recurring',False))}


def input_values(plan):
    values={}
    for key,entry in current(plan).items():
        basis={name:entry[name] for name in ('operation','before_kg','after_kg')}
        if entry['operation']!='set':
            values[key+'_adjustment']=entry['operand']
            values[key+'_adjustment_basis']=basis
        if entry.get('asserted_old'):
            values[key+'_adjustment_prior']=entry['before_kg']
            values[key+'_adjustment_prior_basis']=basis
    return values


def prune(plan):
    if ADJUSTMENTS in plan['provenance']:
        plan['provenance'][ADJUSTMENTS]=current(plan)


def _select_rule(plan, description, scope, clause, asserted_old):
    if (any(mark.lastgroup not in ('all','full') for mark in YEAR.finditer(description))
            or RELATIVE_DATE.search(description) or CALENDAR_DATE.search(description)
            or re.search(r'누적|당월|월간|시작\s*후|부터|까지|종료|마지막',description)):
        raise TargetScopeQuestion('공통 연차 목표와 특정 연차의 목표를 별도 문장으로 바꿔 주세요.',clause)
    rules=plan['provenance'].get(RULES,{})
    named=_species(description) | _species(scope or '')
    if re.search(r'CO[2₂]|이산화탄소|온실가스|탄소당량|농도|µg|μg',description,re.I) or len(named)>1:
        raise TargetScopeQuestion('한 번에 공통 목표 한 물질을 지정해 주세요.',clause)
    eligible=[species for species,rule in rules.items() if (not named or species in named)
              and any(month>=plan['frozen_months'] for month in rule['months'])]
    eligible=_match_previous(eligible,asserted_old,lambda species:rules[species]['minimum_kg'],clause)
    if not eligible:
        raise TargetScopeQuestion('변경할 수 있는 미래 공통 목표가 없어요. 기존 공통 목표의 물질을 확인해 주세요.',clause)
    if len(eligible)>1:
        raise TargetScopeQuestion('어느 물질의 공통 연차 목표를 변경할까요?',clause,eligible)
    return eligible[0],rules[eligible[0]]['minimum_kg']


def _match_previous(candidates, expected, amount, clause):
    if expected is None or not candidates:
        return candidates
    matched=[row for row in candidates if amount(row)==expected]
    if not matched:
        actual=', '.join(f'{min_kg:g}kg' for min_kg in sorted({amount(row) for row in candidates}))
        raise TargetAmountQuestion(f'말씀하신 이전 값은 {expected:g}kg이고 현재 가능한 목표량은 {actual}입니다. 새 목표량을 다시 확인해 주세요.',clause)
    return matched


def describe_edit(clause,correction=None):
    clean=_changed_phrase(clause)
    if _NON_EDIT.search(clean) or re.search(r'예산|최소\s*(?:비용|지출|지원금)|최대화|설치|준비\s*기간|가동률|참여율|할인율|효과\s*지연|수명',clean):
        raise TargetScopeQuestion('바꿀 감축 목표와 다른 변경 조건을 별도 문장으로 알려주세요.',clause)
    amount=_operation(correction or clean,clause)
    description=clean
    if correction:
        for _,pattern in _AMOUNTS:
            description=pattern.sub(' ',description)
    else:
        description=clean[:amount.start]+' '+clean[amount.stop:]
    return amount,description,_repeats(clean)


def revised_amount(old_amount,amount,clause,correction=None):
    operation,operand=amount.method,amount.value
    if amount.asserted_old is not None and amount.asserted_old!=old_amount:
        raise TargetAmountQuestion(f'말씀하신 이전 값은 {amount.asserted_old:g}kg이고 선택한 목표량은 {old_amount:g}kg입니다. '
                                   '새 목표량을 다시 확인해 주세요.',clause)
    if not isfinite(operand) or operand<0:
        raise TargetAmountQuestion('목표 조정에는 0 이상의 유한한 값을 알려주세요.',clause)
    new_amount=value_after(old_amount,operation,operand)
    if not isfinite(new_amount) or new_amount<0:
        raise TargetAmountQuestion(f'현재 목표는 {old_amount:g}kg입니다. 변경 후 최소 감축 목표가 0kg 이상이 되도록 값을 알려주세요.',clause)
    if operation=='set':
        authored=correction or _changed_phrase(clause)
        up,down=bool(re.search(_UP,authored)),bool(re.search(_DOWN,authored))
        if (up and new_amount<old_amount) or (down and new_amount>old_amount):
            raise TargetAmountQuestion(f'현재 목표는 {old_amount:g}kg입니다. 말씀하신 증감 방향과 새 목표량을 확인해 주세요.',clause)
    return new_amount


def apply(plan, clause, *, scope=None, scope_quote=None, correction=None, today=None, scope_today=None):
    amount,description,recurring=describe_edit(clause,correction)
    if recurring:
        species,old_amount=_select_rule(plan,description,scope,clause,amount.asserted_old)
        key=rule_key(plan,species)
        name=f'완전한 연차마다 {species} 공통 최소 감축'
    else:
        matches=matched_targets(plan,description,plan['targets'],clause,scope=scope,today=today,scope_today=scope_today)
        eligible=_match_previous(matches,amount.asserted_old,lambda row:row['minimum_kg'],clause)
        old=select_one(plan,eligible,clause,'변경')
        old_amount=old['minimum_kg']
        key=input_key(plan,old)
        name=label(plan,old).rsplit(' 최소 ',1)[0]+' 최소 감축'
    new_amount=revised_amount(old_amount,amount,clause,correction)
    if new_amount==old_amount and (recurring or not (is_recurring(plan,old) and re.search(r'별도|예외',_changed_phrase(clause)))):
        return [],f'{name} {old_amount:g}kg 유지',None
    if recurring:
        apply_targets(plan,{}, {species:new_amount})
    else:
        changed={**old,'minimum_kg':new_amount}
        if changed['kind']=='yearly':
            apply_targets(plan,{(changed['species'],changed['month'],changed['kind']):changed},{})
        else:
            plan['targets']=[changed if input_key(plan,row)==key else row for row in plan['targets']]
    return record(plan,key,name,amount,old_amount,new_amount,clause,recurring=recurring,scope_quote=scope_quote,correction=correction)


def record(plan,key,name,amount,old_amount,new_amount,clause,*,recurring=False,scope_quote=None,correction=None):
    from .pathway_objectives import DECLARED_OBJECTIVES

    operation,operand=amount.method,amount.value
    plan['provenance'].setdefault(ADJUSTMENTS,{})[key]=dict(operation=operation,operand=operand,before_kg=old_amount,
                                                          after_kg=new_amount,recurring=recurring,asserted_old=amount.asserted_old is not None)
    plan['provenance'][DECLARED_OBJECTIVES]=True
    # An operand repair is read from the new turn; the earlier turn identifies the field.
    quote=correction or clause
    confirmed_scope=scope_quote or (clause if correction else None)
    evidence=dict(quote=quote)
    if confirmed_scope:evidence.update(scope_quote=confirmed_scope,basis_confirmation=True)
    if operation=='set':
        rows=[dict(key=key,value=new_amount,label=name+' · kg',**evidence)]
    else:
        units='kg' if operation in ('add','subtract') else '배' if operation=='multiply' else '%'
        requested={'add':'증가량','subtract':'감소량','multiply':'배수','increase_percent':'증가율','decrease_percent':'감소율','set_percent':'기존 목표 대비 비율'}[operation]
        rows=[dict(key=key+'_adjustment',value=operand,label=f'{name} {old_amount:g}kg의 {requested} · {units}',**evidence)]
    if amount.asserted_old is not None:
        rows.insert(0,dict(key=key+'_adjustment_prior',value=old_amount,label=name+'의 이전 값 · kg',**evidence))
    if correction and scope_quote:
        for row in rows:
            row['context_quotes']=[clause]
    return rows,f'{name} {old_amount:g}kg → {new_amount:g}kg',key
