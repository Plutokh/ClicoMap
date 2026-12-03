"""Keep short road/industry alternatives and their accounting inputs distinct."""

from copy import deepcopy
import re

from .conversation_state import result_revision
from .extraction_grounding import DAILY_COST_BASIS, MONEY_NUM, find_money
from .novice_language import InputIssue
from .policy_constraints import LABELS, POLICIES, policy_actions, unpack
from .traffic_intake import short_period


VEHICLE, INDUSTRY = 'vehicle_restriction', 'industrial_operation'
KEY = 'short_pair_scope'
VERSION = 'road_industry_v1'
PAIR = re.compile(r'비교|각각|두\s*(?:대안|후보|정책)')
FOCUS_CHANGE = re.compile(r'바꿔|바꾸|전환|변경|대신|말고|만\s*(?:계산|비교|봐|보여|알려|검토)')
FRESH = re.compile(r'새\s*질문|처음부터|다른\s*정책|장기\s*투자')
SINGLE_CANDIDATE = re.compile(
    r'(?:사업장|차량|정책|'+POLICIES[VEHICLE]+r'|'+POLICIES[INDUSTRY]+r')만\s*'
    r'(?:실행|시행|적용|투입|계산|비교|검토)|단독\s*(?:실행|계산|비교)')
COST_CHECK = re.compile(r'(?:비용|집행비).{0,18}(?:동일|같게|같았|똑같).{0,18}(?:넣|입력|적용|검토|확인)|(?:비용|집행비).{0,6}(?:출처|대입값).{0,6}(?:확인|보여)')
CHANGE_CHECK = re.compile(r'(?:조건|입력).{0,18}(?:이전|기존|앞서).{0,22}(?:달라|바뀌)|(?:이전|기존).{0,12}(?:계산|분석).{0,20}(?:달라|바뀌)')
DROP = r'(?:빼(?:고|줘|주세요)|제외(?!\s*(?:하지|해제|취소)))'
_DROP_ROLE = r'\s*(?:은|는|을|를)?\s*(?:(?:비교\s*)?(?:후보|대안)\s*에서\s*)?'
VEHICLE_DROP = re.compile(r'(?:차량|자동차)'+_DROP_ROLE+DROP)
INDUSTRY_DROP = re.compile(r'(?:사업장|공장|산업)'+_DROP_ROLE+DROP)
INCLUDE = (r'\s*(?:은|는|을|를|도)?\s*(?:(?:비교\s*)?(?:후보|대안)에\s*)?'
           r'(?:다시\s*)?(?:포함|제외하지\s*말|빼지\s*말)')
COST_OWNER = re.compile(r'(?<![가-힣])(?P<owner>차량(?:\s*운행\s*제한)?|도로|사업장(?:\s*가동\s*조정)?|공장|산업)\s*(?:후보|대안)?(?=\s*(?:비용|초기비|준비비|일당|매일|운영비|절감액|은|는|의))')
COST_TERMS = {'investment': r'초기비(?:용)?|준비비|설치비',
              'operating': DAILY_COST_BASIS+r'\s*운영비',
              'savings': DAILY_COST_BASIS+r'\s*절감액'}
_DAILY_SUFFIX=r'\s*(?:은|는|이|가|을|를|:)?\s*'+MONEY_NUM+r'\s*(?:원|억)\s*(?P<basis>/\s*(?:1\s*)?일|매일|하루\s*당|일당)'
_DAILY_AFTER_LABEL=r'\s*(?:은|는|이|가|을|를|:)?\s*'+DAILY_COST_BASIS+r'\s*(?P<amount>'+MONEY_NUM+r'\s*(?:원|억))'
_NON_DAILY_PREFIX=r'(?:연(?:간|당)?|매년|년당|월(?:간|당)?|매월)'
_RECURRING_AMOUNT=MONEY_NUM+r'\s*(?:원|억)'
_STATED_COST = re.compile(r'(초기비(?:용)?|설치비|준비비|운영비|절감액)\s*(?:은|는|을|를|이|가|:)?\s*'
                          r'(?:(?:'+DAILY_COST_BASIS+r'|'+_NON_DAILY_PREFIX+r')\s*)?'+_RECURRING_AMOUNT+
                          r'\s*(?:/\s*(?:1\s*)?[일월년])?')
_NON_DAILY_COST=(r'\s*(?:은|는|이|가|을|를|:)?\s*(?:'+_NON_DAILY_PREFIX+r'\s*'+_RECURRING_AMOUNT
                 +r'|(?:'+DAILY_COST_BASIS+r'\s*)?'+_RECURRING_AMOUNT+r'\s*(?:/\s*(?:1\s*)?[년월]|연간|월간))')
_COST_REPLY=re.compile(r'(?P<daily>'+DAILY_COST_BASIS+r')?\s*(?P<amount>'+MONEY_NUM+r'\s*(?:원|억))'
                       r'\s*(?P<basis>/\s*(?:1\s*)?(?:일|월|년)|일당|하루\s*당|연간|월간)?'
                       r'\s*(?:으로|로|이요|요|입니다)?\s*(?:하고|(?:해|바꿔)\s*(?:줘요?|주세요)|'
                       r'(?:적용|반영)\s*(?:하고|해\s*(?:줘요?|주세요)))?[.!?]?')
BASE_COSTS = set(COST_TERMS)
COST_KEYS = BASE_COSTS | {'industrial_'+key for key in BASE_COSTS}
COST_LABELS = {prefix+key: label+' '+term for prefix,label in (('','차량'),('industrial_','사업장'))
               for key,term in (('investment','초기비'),('operating','일당 운영비'),('savings','일당 절감액'))}
COMMON_EFFECT = re.compile(
    r'공통|양쪽|같은\s*(?:감축률|감소율)|(?:두\s*(?:정책|후보|대안))(?:\s*모두)?\s*(?:에|에는|에만)'
    r'|(?:모두|둘\s*다)\s*(?:에(?:는|만)?|같게|동일|적용|\d+(?:\.\d+)?\s*%)')


def opening(text):
    from .calendar_count_question import RANGE

    return (not FRESH.search(text) and PAIR.search(text) and all(re.search(POLICIES[name], text) for name in (VEHICLE, INDUSTRY))
            and (short_period(text)[0] is not None or RANGE.search(text) or re.search(r'단기|며칠', text))
            and not re.search(r'동시\s*시행|함께\s*시행|복합\s*시행|합산\s*효과|공동\s*비용|2\s*부제', text))


def active(fields):
    return fields.get(KEY) == VERSION and fields.get('group') == 'short'


def is_review(text):
    return bool(COST_CHECK.search(text) or CHANGE_CHECK.search(text))


def excluded_aliases(text):
    return {key for key, pattern in ((VEHICLE, VEHICLE_DROP), (INDUSTRY, INDUSTRY_DROP)) if pattern.search(text)}


def included_aliases(text):
    return {key for key, noun in ((VEHICLE,'차량|자동차'),(INDUSTRY,'사업장|공장|산업')) if re.search('(?:'+noun+')'+INCLUDE,text)}


def candidate_edit(text):
    return bool(excluded_aliases(text) or included_aliases(text) or any(policy_actions(text)))


def owned_costs(text,*,untouched=None):
    """Return only explicitly scoped fixed/per-day figures and their evidence."""
    from .comparison_rates import retains_parameter

    owners = list(COST_OWNER.finditer(text))
    figures, issues = {}, []
    for idx, owner in enumerate(owners):
        segment = text[owner.start():owners[idx+1].start() if idx+1<len(owners) else len(text)]
        prefix = 'industrial_' if owner['owner'].startswith(('사업장','공장','산업')) else ''
        skipped=set()
        for claim in _STATED_COST.finditer(segment):
            if retains_parameter(segment[claim.end():]):
                key={'운영비':'operating','절감액':'savings'}.get(claim[1],'investment')
                skipped.add(key)
        if untouched is not None:
            untouched.update(prefix+key for key in skipped)
        for key, pattern in COST_TERMS.items():
            if key in skipped:
                continue
            value = find_money(segment, '(?:'+pattern+')')
            if key in ('operating','savings'):
                term='운영비' if key=='operating' else '절감액'
                if re.search(term+_NON_DAILY_COST,segment):
                    continue
                if value is None:
                    if suffix:=re.search(term+_DAILY_SUFFIX,segment):
                        value=find_money(segment[suffix.start():suffix.start('basis')],term)
                    elif daily:=re.search(term+_DAILY_AFTER_LABEL,segment):
                        value=find_money('금액 '+daily['amount'],'금액')
            if key=='savings' and value is None and re.search(r'절감액\s*(?:은|는|이|가)?\s*(?:없|미발생)',segment):
                value = 0.
            if value is not None:
                field = prefix+key
                if field in figures and figures[field][0] != value:
                    issues.append(InputIssue('같은 후보의 비용에 두 금액이 있습니다. 적용할 금액을 하나만 알려주세요.',field))
                figures[field] = (value, segment.rstrip(' ,;'))
        if re.search(r'운영비|절감액', segment):
            for term, key in (('운영비','operating'),('절감액','savings')):
                if key not in skipped and prefix+key not in figures and (find_money(segment,term) is not None or re.search(term+_NON_DAILY_COST,segment)):
                    issues.append(cost_unit_issue(prefix+key))
    return figures, issues


def cost_unit_issue(key):
    label=COST_LABELS[key].replace(' 일당 ',' ')
    return InputIssue(f'{label} 금액은 하루당 얼마인가요? 40만원/일처럼 입력해 주세요.',key)


def cost_amount_reply(text,key):
    """Identify a reply to the single outstanding cost field and keep its time unit explicit."""
    if key not in COST_KEYS or key.endswith('investment') or not (match:=_COST_REPLY.fullmatch(text)):
        return False,None
    suffix=match['basis'] or ''
    if (not suffix and not match['daily']) or re.search(r'월|년|연간',suffix):
        return True,None
    return True,find_money('금액 '+match['amount'],'금액')


def scoped_rates(rates,candidates):
    return {('industrial_' if owner==INDUSTRY else 'vehicle_')+key:value
            for owner in candidates for key,value in rates.items()}


def rate_owner_reply(draft,text,candidates,choices):
    from .comparison_rates import qualified_reply
    from .conversation_parse import RATE_FIELDS,SPECIES_KEYS,species_rate_matches
    from .grounded_reply import choice_position

    if not draft.get('rates') or not draft.get('quote') or not candidates:
        return None
    rates={key:value for key,value in draft['rates'].items() if key in RATE_FIELDS and not key.startswith(('vehicle_','industrial_'))}
    if (phrase:=qualified_reply(text,rates)) is None:
        return None
    if (position:=choice_position(phrase)) and position<=len(choices):
        selected=choices[position-1]
    else:
        selected=phrase
    ending=(r'(?:\s*(?:쪽|후보|대안))?(?:\s*(?:에만|에|만|으로|로|을|를))?'
            r'(?:\s*(?:(?:적용|반영|선택|정정|수정|변경)\s*(?:하고|하겠습니다|해(?:\s*(?:줘요?|주세요))?)|하고))?'
            r'\s*(?:이에요|입니다|이요|요)?[.!?]?')
    aliases={VEHICLE:r'차량(?:\s*운행\s*제한)?|자동차',INDUSTRY:r'사업장(?:\s*가동\s*조정)?|공장|산업'}
    def matching_owners(phrase):
        if re.fullmatch(r'(?:두\s*(?:후보|정책)\s*(?:모두|다)?|둘\s*다|양쪽)'+ending,phrase):
            return candidates
        return [owner for owner in candidates if re.fullmatch('(?:'+aliases[owner]+')'+ending,phrase)]

    owners=matching_owners(selected)
    revised={}
    if not owners:
        named=[(key+'_pct',match,float(match[2]),match[1] or '') for species,key in SPECIES_KEYS.items()
               if key+'_pct' in rates for match in species_rate_matches(phrase,species)]
        if not named and len(rates)==1:
            named=[(next(iter(rates)),match,float(match[1]),'') for match in re.finditer(r'(-?\d+(?:\.\d+)?)\s*%',phrase)]
        if len(named)==1:
            key,match,value,owner_token=named[0]
            remainder=phrase[:match.start()]+owner_token+re.sub(r'^\s*(?:으로|로|은|는|을|를)(?=\s|[.!?]|$)',' ',phrase[match.end():])
            if 0<=value<=100 and (owners:=matching_owners(remainder.strip())):
                revised[key]=-value if '증가' in match[0] else value
    if owners and rates:
        return dict(owners=owners,rates={**rates,**revised},source_quote=draft['quote'],choice_quote=text,
                    context_quotes=draft.get('context_quotes',[]))
    return None


def requested_candidates(fields):
    selected = fields.get('policy')
    return [item for item in (VEHICLE, INDUSTRY) if (not selected or item==selected) and item not in unpack(fields.get('excluded_policies'))]


def candidates_after_edit(fields, patch):
    excluded = (unpack(fields.get('excluded_policies')) | unpack(patch.get('excluded_policies')))
    included = unpack(patch.get('included_policies'))
    excluded -= included
    selected = patch.get('policy') or (None if included else fields.get('policy'))
    return [item for item in (VEHICLE, INDUSTRY)
            if item not in excluded and (not selected or selected in excluded or item == selected)]


def money_text(amount):
    if amount is None:
        return '미입력'
    return f'{amount*100:,.4f}'.rstrip('0').rstrip('.')+'만원'


def effect_prompt(fields):
    display = ', '.join(fields.get('joint_review_species','').split('|')) or fields.get('primary_pollutant','NOx')
    labels = {VEHICLE:'차량 활동량',INDUSTRY:'사업장 활동량'}
    selected = requested_candidates(fields)
    timing = f"시행 기간 {fields['days']:g}일"
    if 'budget_million' in fields:
        timing += f" · 총지출 한도 {money_text(fields['budget_million'])}"
    target = '과 '.join(labels[item] for item in selected)
    examples = ', '.join(labels[item]+(' 20% 감소' if item==VEHICLE else ' 10% 감소') for item in selected)
    return (f'{timing}을 적용합니다. {display} 감축량을 구하려면 {target}의 감소율을 알려주세요. '
            f'예를 들어 {examples}입니다. 물질별 순감축률을 알면 그 값을 쓸 수 있습니다.'
            + (' 총지출 한도도 함께 검토하려면 사용할 예산을 알려주세요.' if 'budget_million' not in fields else ''))


def decision_species(fields, thresholds):
    return list(dict.fromkeys([*filter(None,fields.get('joint_review_species','').split('|')),
                               *([fields['primary_pollutant']] if 'primary_pollutant' in fields else []),
                               *thresholds]))


def requested_pollutant(text):
    from .extraction_grounding import positive_species

    requested=set()
    for clause in re.split(r'[.!?](?=\s|$)|[;\n]',text):
        if (re.search(r'배출(?:량|을|이|은)|감축량|저감량|감축\s*효과',clause)
                and re.search(r'비교|얼마|알려|보여|계산|기준(?:으로|을|은)|초점을?\s*(?:맞|두)',clause)):
            requested.update(positive_species(clause))
    return next(iter(requested)) if len(requested)==1 else None


def effect_question(doc, fields, *, has_effect_input):
    """Ask only for effects that could be calculated from the available inventory."""
    from .conversation_parse import SPECIES_KEYS

    request=doc['request']
    selected={row['id'] for row in requested_rows(request)}
    ledger=[item for item in doc['species_ledger'] if item['candidate_id'] in selected]
    required=request.get('decision_species',[])
    if not has_effect_input and (not required or all(
            row['inventory_tpy'] is not None for row in ledger if row['pollutant'] in required)):
        return dict(prompt=effect_prompt(fields),choices=['설명용 목표·비용 가정 사용','감축 목표를 직접 입력할게요'])
    if required:
        missing=[row for row in ledger if row['pollutant'] in required and row['method']=='unassessed'
                 and row['inventory_tpy'] is not None]
    else:
        methods={row['candidate_id'] for row in ledger if row['method']!='unassessed'}
        uncovered=selected-methods
        missing=[row for row in ledger if row['candidate_id'] in uncovered and row['inventory_tpy'] is not None]
        if not missing:
            return None
        name='사업장' if missing[0]['candidate_id']==INDUSTRY else '차량'
        key=('industrial_' if missing[0]['candidate_id']==INDUSTRY else 'vehicle_')+'activity_pct'
        return dict(prompt=f'{name} 활동량을 몇 % 줄인다고 가정할까요? {name}의 물질별 순감축률을 알려주셔도 됩니다.',field=key)
    if not missing:
        return None
    by_candidate={}
    for row in missing:
        by_candidate.setdefault(row['candidate_id'],[]).append(row['pollutant'])
    labels={VEHICLE:'차량',INDUSTRY:'사업장'}
    remaining=', '.join(f"{labels[key]} {'·'.join(species)}" for key,species in by_candidate.items())
    question=f'{remaining}의 순감축률을 알려주세요. 정책의 활동량 감소율도 사용할 수 있습니다.'
    keys=[('industrial_' if row['candidate_id']==INDUSTRY else 'vehicle_')+SPECIES_KEYS[row['pollutant']]+'_pct'
          for row in missing]
    return dict(prompt=question,field=keys[0] if len(keys)==1 else None,
                input_context=dict(effect_keys=keys))


def requested_rows(request):
    return [row for row in request['candidates'] if row['id'] in (VEHICLE,INDUSTRY)]


def bind_effect_reply(text,patch,expected):
    """Bind a short rate reply only where the outstanding conditions identify its scope."""
    from .conversation_parse import RATE_FIELDS
    from .source_draft import numeric_replies

    if not expected:
        return {},[]
    quotes,issues={},[]
    pending=expected[0] if len(expected)==1 else None
    if pending not in patch:
        replies=numeric_replies(r'(-?\d+(?:\.\d+)?)\s*%',text)
        rates={float(reply[1]) for reply in replies}
        if pending and len(rates)==1:
            patch[pending]=next(iter(rates))
            quotes[pending]=replies[0][0]
        elif rates:
            issues.append(InputIssue('적용할 정책과 물질에 맞춰 감축률을 하나씩 알려주세요.',*expected))
    scopes={key.split('_',1)[0] for key in expected}
    if len(scopes)!=1 or COMMON_EFFECT.search(text):
        return quotes,issues
    prefix=next(iter(scopes))+'_'
    other='사업장|공장|산업' if prefix=='vehicle_' else '차량|자동차|도로'
    if not re.search(other,text):
        unscoped=sorted(key for key in RATE_FIELDS&patch.keys() if not key.startswith(('industrial_','vehicle_')))
        for key in unscoped:
            scoped=prefix+key
            value=patch.pop(key)
            if scoped in patch and patch[scoped]!=value:
                issues.append(InputIssue('같은 정책과 물질에 적용할 감축률을 한 개만 알려주세요.',scoped))
            else:
                patch[scoped]=value
        if prefix+'nox_pct' in patch:
            patch.pop('reduction_pct',None)
    return quotes,issues


def review_turn(state, text, *, changes):
    """Inspect the current input/record without creating a recalculation."""
    updated = deepcopy(state)
    updated['revision'] += 1
    updated['view_request'] = '대화'
    updated['messages'].append(dict(role='user',content=text))
    updated['extraction'] = dict(message=text,interpreter='local',read_only=True)
    current = updated.get('result')
    if current:
        updated['result_revision'] = result_revision(state)
    fields = updated['fields']
    if changes:
        prior = next((entry for entry in reversed(updated['history']) if
                      entry['revision'] < updated.get('result_revision',updated['revision']) and
                      active(entry['result'].get('adapter_request',{}).get('fields',{}))),None)
        if prior:
            old = prior['result']['adapter_request']['fields']
            from .conversation_parse import LABELS as FIELD_LABELS, RATE_FIELDS

            keys = ('region','start','days','budget_million','excluded_policies','joint_review_species',
                    'vehicle_activity_pct','industrial_activity_pct',*sorted(RATE_FIELDS),*sorted(COST_KEYS))
            def display(key,value):
                if key == 'excluded_policies':
                    return ', '.join(LABELS[name] for name in sorted(unpack(value))) or '없음'
                if key in COST_KEYS or key == 'budget_million':
                    return money_text(value)
                if key == 'days' and value is not None:
                    return f'{value:g}일'
                return '미입력' if value is None else str(value)
            changed = [f'{COST_LABELS.get(key,FIELD_LABELS.get(key,key))} {display(key,old.get(key))} → {display(key,fields.get(key))}'
                       for key in keys if old.get(key) != fields.get(key)]
            message = f"계산 기록 #{prior['revision']} 이후 바뀐 입력입니다. " + (' · '.join(changed) if changed else '같은 입력으로 확인했습니다.')
        else:
            message = '비교할 이전 단기 정책 계산이 이 대화에 없습니다. 저장된 분석 기록을 열어 비교하거나 현재 조건으로 먼저 계산할 수 있습니다.'
    else:
        selected = requested_candidates(fields)
        values = {item: [fields.get(('industrial_' if item==INDUSTRY else '')+key) for key in COST_TERMS] for item in selected}
        if current and current['kind']=='comparison':
            costs = {item['id']:item for item in current['document']['request']['candidates']}
            values = {item:[costs.get(item,{}).get(key) for key in COST_TERMS] for item in selected}
        lines = [f'{LABELS[item]} · 초기비 {money_text(cost[0])} · 일 운영비 {money_text(cost[1])} · 일 절감액 {money_text(cost[2])}' for item,cost in values.items()]
        budget = fields.get('budget_million')
        ceiling = (f'총지출 한도는 {money_text(budget)}이며 각 대안의 지출은 따로 계산합니다.' if budget is not None else
                   '총지출 한도를 입력하면 각각의 예산 충족 여부도 계산할 수 있습니다.')
        if len(values)==2 and all(amount is not None for cost in values.values() for amount in cost):
            verdict = '두 대안의 세 입력 금액이 같습니다.' if values[VEHICLE]==values[INDUSTRY] else '두 대안의 입력 금액에 차이가 있습니다.'
        else:
            verdict = '비용이 같은지 확인하려면 각 대안의 세 항목이 필요합니다.'
        message = '\n\n'.join((verdict,*lines,ceiling))
    updated['messages'].append(dict(role='assistant',content=message))
    updated['messages'] = updated['messages'][-40:]
    return updated
