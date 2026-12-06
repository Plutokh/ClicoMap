"""Resolve annual reduction floors onto consecutive years of one project."""

import re

from .extraction_grounding import ALIASES, NUM, UNSIGNED_NUM, number_value


YEAR = re.compile(r'(?P<first>첫(?:째)?\s*(?:해|연차|년차))|(?P<second>둘째\s*해)|'
                  r'(?P<third>셋째\s*해)|(?<![\d.,])(?P<ordinal>\d{1,2})\s*년\s*차|'
                  r'(?P<full>완전한\s*(?:사업\s*)?연차\s*마다)|(?P<all>매년|해마다|각\s*(?:사업\s*)?연차(?:마다|별)?)')
MASS = re.compile(rf'(?<![A-Za-z\d.,-])(?P<number>[-−]?{UNSIGNED_NUM})\s*(?P<unit>kg|톤|t\b)', re.I)
_TARGET = re.compile(r'최소|이상|목표|하한|달성|바꿔|변경|조정|수정')
_WHOLE = re.compile(r'(?:평가|사업|계획)\s*기간\s*전체|전체\s*(?:평가|사업|계획)\s*기간|(?:평가|계획)\s*종료')
FULL_YEARS = '완전한 연차마다 적용'
RULES = 'recurring_year_targets'
RESIZE = 'recurring_goal_horizon_change'


class PartialYearQuestion(ValueError):
    choices = [FULL_YEARS, '변경 취소']


def mass_has_rate(text, match):
    """Recognize a denominator attached to the quantity, independent of target scope."""
    return bool(re.match(r'\s*(?:/|per\b|당(?![가-힣]))',text[match.end():],re.I)
                or re.search(r'(?:연간|월간|일간|연평균|월평균|일평균|연차당|년당|월당|일당|해마다)\s*$',text[:match.start()]))


def recognizes(text):
    return bool(YEAR.search(text) and MASS.search(text) and (_TARGET.search(text) or '감축' in text))


def _species(text):
    return {key for key, alias in ALIASES.items()
            if re.search(rf'(?<![A-Za-z])(?:{alias})(?![A-Za-z0-9])', text, re.I)}


def _project_years(markers, request, text):
    full_years, remainder = divmod(request['months'], 12)
    years = []
    for marker in markers:
        kind = marker.lastgroup
        if kind in ('all', 'full'):
            if len(markers)>1:
                raise ValueError('매년 적용할 공통 목표와 특정 연차의 별도 목표를 구분해 주세요.')
            if remainder and kind=='all':
                raise PartialYearQuestion('평가기간 끝에 12개월 미만인 구간이 있어요. 완전한 연차마다 적용할까요?')
            if duration := re.search(r'(?<!\d)(\d{1,2})\s*년\s*(?:동안|간)(?!\s*차)', text):
                if int(duration[1])*12 != request['months']:
                    raise ValueError('말씀하신 기간과 현재 평가기간이 다릅니다. 평가기간을 먼저 맞춰 주세요.')
            years.extend(range(1, full_years+1))
        else:
            years.append(int(marker['ordinal']) if kind=='ordinal' else {'first':1,'second':2,'third':3}[kind])
    if not years or any(not 1<=year<=full_years for year in years):
        raise ValueError('완전한 12개월이 들어 있는 사업연차를 지정해 주세요.')
    return years


def parse(request, text):
    """Read each mass in its local period and pollutant scope."""
    if not _TARGET.search(text) or re.search(r'또는|혹은|거나|상한|이하|미만|초과|넘지|연평균|(?:kg|톤|t)\s*/', text, re.I):
        raise ValueError('적용할 사업연차별 최소 순감축량을 kg 또는 톤으로 하나씩 알려주세요.')
    if re.search(r'20\d{2}\s*년', text):
        raise ValueError('달력 연도와 사업 시작 월 기준 연차 중 어느 기간에 목표를 적용할지 알려주세요.')
    found = {}
    defaults = {}
    start = 0
    previous_months = []
    previous_recurs = False
    amounts = list(MASS.finditer(text))
    for index, amount in enumerate(amounts):
        prefix=text[start:amount.start()]
        local_end=amounts[index+1].start() if index+1<len(amounts) else len(text)
        if (re.search(r'(?:최대|상한)\s*(?:감축\s*)?(?:목표\s*)?$', prefix)
                or re.search(rf'{NUM}\s*(?:[~∼–-]|에서|부터)\s*$',prefix)):
            raise ValueError('범위나 상한을 최소 감축량으로 바꿀 수 없습니다. 적용할 하한을 알려주세요.')
        months = []
        kind = 'yearly'
        recurs = False
        markers=list(YEAR.finditer(prefix))
        if markers:
            if re.search(r'누적|당월|월간|\d\s*월', prefix):
                raise ValueError('사업연차 합계와 누적·당월 목표는 각각의 물질과 질량으로 구분해 주세요.')
            joined=prefix[markers[-1].end():]+text[amount.end():local_end]
            if len(markers)>1 and not re.search(r'각각|둘\s*다|모두', joined):
                raise ValueError('같은 목표량을 말씀하신 연차마다 따로 달성해야 하나요?')
            months=[12*year-1 for year in _project_years(markers, request, text)]
            recurs=markers[0].lastgroup in ('all','full')
        elif _WHOLE.search(prefix) and '누적' in prefix:
            kind='cumulative'
            months=[request['months']-1]
        elif previous_months and _species(prefix) and not re.search(r'누적|당월|월간', prefix):
            months=previous_months
            recurs=previous_recurs
        if not months:
            raise ValueError('각 목표량의 사업연차 또는 전체 평가기간 누적 기준을 알려주세요.')
        previous_months=months if kind=='yearly' else []
        previous_recurs=recurs
        available={item['species'] for item in request['targets']
                   if item['kind']==kind and item['month'] in months}
        species=_species(prefix) or _species(text) or available
        if len(species)!=1:
            raise ValueError('각 연차의 목표 질량이 어떤 물질에 대한 값인지 알려주세요.')
        pollutant=next(iter(species))
        mass=number_value(amount['number'].replace('−','-'))*(1 if amount['unit'].lower()=='kg' else 1000)
        if not 0<=mass<=1e12:
            raise ValueError('최소 순감축 목표는 0kg 이상이어야 합니다.')
        start=amount.end()
        if recurs:
            if pollutant in defaults:
                raise ValueError('같은 물질에 매년 적용할 감축 목표를 하나만 알려주세요.')
            if all(month<request['frozen_months'] for month in months):
                raise ValueError('감축 목표를 적용할 미래의 완전한 연차가 필요합니다.')
            defaults[pollutant]=mass
            continue
        for month in months:
            if month<request['frozen_months']:
                raise ValueError('마감까지 확정된 사업연차의 목표는 유지했습니다. 변경할 미래 연차를 알려주세요.')
            key=(pollutant,month,kind)
            if key in found:
                raise ValueError('같은 물질과 연차에 여러 목표량이 있습니다. 적용할 최종 값을 알려주세요.')
            found[key]=dict(month=month,species=pollutant,minimum_kg=mass,kind=kind)
    if YEAR.search(text[start:]):
        raise ValueError('마지막으로 말씀하신 연차의 목표량도 kg 또는 톤으로 알려주세요.')
    return found, defaults


def _target_key(row):
    return row['species'],row['month'],row['kind']


def is_recurring(request, row):
    rule = request['provenance'].get(RULES,{}).get(row['species'])
    return bool(row['kind']=='yearly' and rule and row['month'] in rule['months']
                and row['minimum_kg']==rule['minimum_kg'])


def apply(request, edits, defaults):
    """Materialize complete-year floors and keep dated exceptions independent."""
    targets = {_target_key(row):row for row in request['targets']}
    rules = request['provenance'].get(RULES,{})
    for pollutant, minimum in defaults.items():
        covered=[]
        excluded=rules.get(pollutant,{}).get('excluded_months',[])
        for month in range(11,request['months'],12):
            key=(pollutant,month,'yearly')
            old=targets.get(key)
            if month<request['frozen_months'] or month in excluded or key in edits or (old and not is_recurring(request,old)):
                continue
            targets[key]=dict(month=month,species=pollutant,minimum_kg=minimum,kind='yearly')
            covered.append(month)
        rules[pollutant]=dict(minimum_kg=minimum,months=covered)
        if excluded:rules[pollutant]['excluded_months']=excluded
    for key,row in edits.items():
        targets[key]=row
        if row['kind']=='yearly' and (rule:=rules.get(row['species'])):
            rule['months']=[month for month in rule['months'] if month!=row['month']]
            if 'excluded_months' in rule:
                rule['excluded_months']=[month for month in rule['excluded_months'] if month!=row['month']]
    request['targets']=list(targets.values())
    if rules:
        request['provenance'][RULES]=rules


def resize_change(request, count):
    """Only rule-generated deadlines stay relative to the evaluation horizon."""
    added = [dict(species=species,month=month,kind='yearly',minimum_kg=rule['minimum_kg'])
             for species,rule in request['provenance'].get(RULES,{}).items()
             for month in range(11,count,12) if month>=request['months'] and month not in rule.get('excluded_months',())]
    removed = [row for row in request['targets'] if row['month']>=count and is_recurring(request,row)]
    return dict(from_months=request['months'],to_months=count,added=added,removed=removed)


def apply_resize(request, change, mode):
    if mode=='fixed':
        retained=[row for row in request['targets'] if is_recurring(request,row)]
        request['provenance'].pop(RULES,None)
        change={**change,'added':[],'retained':retained}
    else:
        removed={_target_key(row) for row in change['removed']}
        request['targets']=[row for row in request['targets'] if _target_key(row) not in removed]+change['added']
        rules=request['provenance'][RULES]
        for rule in rules.values():
            rule['months']=[month for month in rule['months'] if month<request['months']]
        for row in change['added']:
            rules[row['species']]['months'].append(row['month'])
    request['provenance'][RESIZE]={**change,'mode':mode}


def confirm_partial_year(text):
    return YEAR.sub(lambda match: '완전한 연차마다' if match.lastgroup=='all' else match[0], text)


def input_key(plan, target):
    """Identify a target by its calculation scope, independent of row order."""
    return (f"pathway_target:{plan['region']}:{plan['start']}:"
            f"{target['kind']}:{target['month']}:{target['species']}")


def rule_key(plan, species):
    return f"pathway_recurring_floor:{plan['region']}:{plan['start']}:{species}"


def _resize_key(plan):
    return f"pathway_recurring_floor_resize:{plan['region']}:{plan['start']}:{plan['months']}"


def input_values(request):
    values={input_key(request,row):row['minimum_kg'] for row in request['targets']}
    values.update({input_key(request,row)+'_basis':'recurring' if is_recurring(request,row) else 'dated'
                   for row in request['targets'] if row['kind']=='yearly'})
    values.update({rule_key(request,species):rule['minimum_kg']
                   for species,rule in request['provenance'].get(RULES,{}).items()})
    if (change:=request['provenance'].get(RESIZE)) and change['to_months']==request['months']:
        values[_resize_key(request)]=change['mode']
    return values


def resized_source_rows(request, quote):
    change=request['provenance'][RESIZE]
    label='완전한 연차마다 반복 목표 적용' if change['mode']=='repeat' else '기존 감축 목표 연차만 적용'
    rows=[dict(key=_resize_key(request),value=change['mode'],label=label,quote=quote)]
    for field,basis in (('added','반복'),('retained','기존')):
        for row in change.get(field,()):
            year=(row['month']+1)//12
            rows.append(dict(key=input_key(request,row),value=row['minimum_kg'],quote=quote,
                             label=f"{year}년차 {row['species']} {basis} 최소 순감축 · kg"))
    return rows


def verification_rows(before, after, quote, *, scope_quote=None):
    old = {input_key(after,row):(row['minimum_kg'],is_recurring(before,row)) for row in before['targets']}
    updates = [row for row in after['targets']
               if (row['minimum_kg'],is_recurring(after,row))!=old.get(input_key(after,row))]
    earlier = before['provenance'].get(RULES,{})
    defaults = {species:rule['minimum_kg'] for species,rule in after['provenance'].get(RULES,{}).items()
                if rule['minimum_kg']!=earlier.get(species,{}).get('minimum_kg')}
    if not updates and not defaults:
        return []
    from clicomap.planning.pathway_service import months
    from clicomap.planning.policy_pathways import target_window

    clock = months(after['start'],after['months'])
    evidence=dict(quote=quote)
    if scope_quote:
        evidence.update(scope_quote=scope_quote,basis_confirmation=True)
    rows = [dict(key=rule_key(after,species),value=value,label=f'완전한 연차마다 {species} 최소 순감축 · kg',**evidence)
            for species,value in defaults.items()]
    for update in updates:
        window = target_window(update)
        kind = {'yearly':f'{window.stop//12}년차', 'monthly':'당월', 'cumulative':'누적'}[update['kind']]
        last = clock[window.stop-1]
        period = last if update['kind']=='monthly' else f'{clock[window.start]}~{last}'
        label = f"{kind} {update['species']} 최소 순감축 · {period} · kg"
        rows.append(dict(key=input_key(after,update),value=update['minimum_kg'],label=label,**evidence))
    return rows
