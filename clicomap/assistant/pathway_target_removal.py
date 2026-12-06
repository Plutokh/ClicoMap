"""Resolve a requested removal against the active plan's reduction constraints."""

import re

from clicomap.planning.pathway_service import months

from .extraction_grounding import number_value
from .pathway_target_calendar import CALENDAR_DATE, RELATIVE_DATE, calendar_month, relative_month
from .pathway_year_targets import MASS, RULES, YEAR, _species, input_key, is_recurring, mass_has_rate


REMOVALS = 'conversation_target_removals'
_ACTION = re.compile(r'제외|해제|제거|빼(?:고|줘|주|도|자|달|면|볼|기|지|세요|\s)|없애|삭제|지워')
_FLOOR = re.compile(r'목표|하한|감축\s*조건|최소\s*(?:감축|\d)')
_NEGATED = re.compile(r'빼지|(?:제외|해제|제거|삭제)\s*하지|없애지|지우지|말고|아니라|또는|혹은|거나|그대로|유지')
_NON_EDIT = re.compile(r'방법|예시|이력|기록|화면|표에서|보고서|각각\s*비교|여부|했었|됐(?:었|는지)|했는지')
_BASIS = r'누적|당월|월간|한\s*달|(?:평가|계획)\s*종료|마지막\s*달'
_YEAR_NUMBER = {'first': 1, 'second': 2, 'third': 3}


class TargetScopeQuestion(ValueError):
    def __init__(self, message, clause, choices=()):
        super().__init__(message)
        self.clause = clause
        self.choices = [*choices, '변경 취소']


def recognizes(text):
    return bool(_FLOOR.search(text) and _ACTION.search(text))


def label(plan, row):
    if row['kind'] == 'yearly':
        window = f"{(row['month']+1)//12}년차"
    else:
        date = months(plan['start'], plan['months'])[row['month']]
        window = f"{date} {'누적' if row['kind']=='cumulative' else '당월'}"
    return f"{window} {row['species']} 최소 {row['minimum_kg']:g}kg"


def reply_scope(reply, choices):
    """Accept a listed choice or a short description of the target's scope."""
    value = reply.strip().rstrip('.?!。？！')
    offered = [item for item in choices if item != '변경 취소']
    if value in offered:
        return value
    if match := re.fullmatch(r'([1-9]\d*)\s*번(?:으로|이요|요)?', value):
        index = int(match[1]) - 1
        return offered[index] if index < len(offered) else None
    pattern = rf'(?:{_BASIS}|{YEAR.pattern}|{CALENDAR_DATE.pattern}|\d{{1,2}}\s*월)'
    if re.fullmatch(pattern + r'\s*(?:목표|하한)?\s*(?:만|이요|요)?', value):
        return value
    if re.fullmatch(RELATIVE_DATE.pattern+r'\s*(?:목표|하한)?\s*(?:만|이요|요)?',value):
        return value
    if _species(value) and re.fullmatch(r'[a-z0-9.₂₅₀ₓ가-힣]+\s*(?:물질|목표)?\s*(?:만|이요|요)?', value, re.I):
        return value
    return None


def matched_targets(plan, text, rows, clause, *, scope=None, today=None, scope_today=None):
    dated=scope and any(calendar_month(match) for match in CALENDAR_DATE.finditer(scope))
    annual=scope and any(mark.lastgroup in (*_YEAR_NUMBER,'ordinal') for mark in YEAR.finditer(scope))
    if dated or annual or scope and RELATIVE_DATE.search(scope):
        text=RELATIVE_DATE.sub(' ',text)
    inferred=[]
    for wording,reference in ((text,today),(scope or '',scope_today or today)):
        for match in RELATIVE_DATE.finditer(wording):
            try:
                inferred.append(relative_month(match,today=reference,allow_year_only=True).month)
            except ValueError as error:
                raise TargetScopeQuestion('감축 목표의 시점을 확인할게요. 연도와 월을 함께 적거나 사업의 몇 년차인지 알려주세요.',clause) from error
    text=RELATIVE_DATE.sub(' ',f"{text} {scope or ''}")
    species = _species(text)
    if len(species) > 1 or re.search(r'CO[2₂]|이산화탄소|온실가스|탄소당량|%|농도|률|µg|μg', text, re.I):
        raise TargetScopeQuestion('현재 계획에 등록된 직접 감축 목표의 물질과 적용 시점을 하나씩 알려주세요.', clause)
    if species:
        rows = [row for row in rows if row['species'] in species]
    years = {int(mark['ordinal']) if mark.lastgroup=='ordinal' else _YEAR_NUMBER[mark.lastgroup]
             for mark in YEAR.finditer(text) if mark.lastgroup in (*_YEAR_NUMBER, 'ordinal')}
    if years:
        rows = [row for row in rows if row['kind']=='yearly' and (row['month']+1)//12 in years]
    if re.search(r'누적', text):
        rows = [row for row in rows if row['kind']=='cumulative']
    if re.search(r'당월|월간|한\s*달', text):
        rows = [row for row in rows if row['kind']=='monthly']
    if re.search(r'(?:평가|계획)\s*종료|마지막\s*달', text):
        rows = [row for row in rows if row['month']==plan['months']-1]
    clock = months(plan['start'], plan['months'])
    dates = [calendar_month(match) or match['year'] for match in CALENDAR_DATE.finditer(text)]
    if dates or inferred:
        for prefix in [*dates,*inferred]:
            rows = [row for row in rows if clock[row['month']].startswith(prefix)]
        if inferred and not rows:
            raise TargetScopeQuestion(f"상대 시점은 {' · '.join(inferred)}으로 확인했지만 해당 목표가 없어요. 변경할 목표의 연도와 월을 알려주세요.",clause)
    elif month := re.search(r'(?<!\d)(\d{1,2})\s*월', text):
        rows = [row for row in rows if int(clock[row['month']][5:])==int(month[1])]
    amounts=list(MASS.finditer(text))
    if any(mass_has_rate(text,match) for match in amounts):
        raise TargetScopeQuestion('감축량을 지정할 때는 해당 기간의 총량을 kg 또는 톤으로 알려주세요.',clause)
    quantities = {number_value(match['number'])*(1 if match['unit'].lower()=='kg' else 1000) for match in amounts}
    if quantities:
        rows = [row for row in rows if all(row['minimum_kg']==value for value in quantities)]
    return rows


def select_one(plan, matches, clause, action):
    if not matches:
        raise TargetScopeQuestion(f'현재 계획에서 {action}할 감축 목표를 찾지 못했어요. 기존 목표의 물질이나 시점을 알려주세요.', clause)
    if len(matches)>1:
        raise TargetScopeQuestion(f'어느 감축 목표를 {action}할까요? 적용 시점이나 아래 조건을 선택해 주세요.',
                                  clause, [label(plan,row) for row in matches if row['month']>=plan['frozen_months']])
    row=matches[0]
    if row['month']<plan['frozen_months']:
        raise TargetScopeQuestion('해당 목표의 마감 월은 이미 확정됐어요. 변경할 미래 목표를 알려주세요.', clause)
    return row


def current(plan):
    present = {input_key(plan, row) for row in plan['targets']}
    return [row for row in plan['provenance'].get(REMOVALS, ()) if row['month']<plan['months']
            and input_key(plan, row) not in present]


def _removal_key(plan, row):
    return input_key(plan, row) + '_removed'


def input_values(plan):
    return {_removal_key(plan, row): True for row in current(plan)}


def forget_reinstated(plan):
    if saved := plan['provenance'].get(REMOVALS):
        present = {input_key(plan, row) for row in plan['targets']}
        plan['provenance'][REMOVALS] = [row for row in saved if input_key(plan, row) not in present]


def apply(plan, clause, *, scope=None, scope_quote=None, today=None, scope_today=None):
    """Keep the original comparison and remove only explicitly selected floors."""
    text = f'{clause} {scope}' if scope else clause
    if (_NEGATED.search(clause) or _NON_EDIT.search(clause)
            or re.search(r'예산|최소\s*비용|최대화|가동률|참여율|설치|설비|(?:마감|기한)(?:을|를|은|는)?\s*(?:제외|해제|삭제|제거|빼)', clause)):
        raise TargetScopeQuestion('해제할 감축 하한만 지정하고, 유지하거나 변경할 다른 조건은 별도 문장으로 적어주세요.', clause)
    rules = plan['provenance'].get(RULES, {})
    recurring = bool(re.search(r'반복|정기', text) or any(mark.lastgroup in ('all','full') for mark in YEAR.finditer(text)))
    pool = plan['targets']
    if recurring:
        pool = [row for row in pool if is_recurring(plan, row)]
    matches = matched_targets(plan,clause,pool,clause,scope=scope,today=today,scope_today=scope_today)
    if not recurring:
        matches=[select_one(plan,matches,clause,'해제')]
    if not matches:
        raise TargetScopeQuestion('현재 계획에서 반복 감축 목표를 찾지 못했어요. 적용 중인 반복 목표의 물질을 알려주세요.', clause)
    if recurring and (len({row['species'] for row in matches})!=1 or
                      {input_key(plan, row) for row in matches} != {input_key(plan, row) for row in pool if row['species']==matches[0]['species']}):
        raise TargetScopeQuestion('매년 반복하는 목표를 해제할 물질 하나를 알려주세요. 특정 연차만 빼려면 연차를 지정해 주세요.', clause)
    removed = [row for row in matches if row['month']>=plan['frozen_months']]
    if not removed:
        raise TargetScopeQuestion('해당 목표의 마감 월은 이미 확정됐어요. 변경할 미래 목표를 알려주세요.', clause)
    keys = {input_key(plan, row) for row in removed}
    plan['targets'] = [row for row in plan['targets'] if input_key(plan, row) not in keys]
    if recurring:
        rules.pop(removed[0]['species'])
    elif (row := removed[0])['kind']=='yearly' and (rule := rules.get(row['species'])):
        rule['months'] = [month for month in rule['months'] if month!=row['month']]
        rule['excluded_months'] = sorted({*rule.get('excluded_months', ()), row['month']})
    prior = [row for row in current(plan) if input_key(plan, row) not in keys]
    plan['provenance'][REMOVALS] = [*prior, *removed]
    sources = [dict(key=_removal_key(plan, row), value=True, quote=clause,
                    label=label(plan,row)+' 해제') for row in removed]
    if scope_quote:
        for row in sources:
            row.update(scope_quote=scope_quote, basis_confirmation=True)
    return sources
