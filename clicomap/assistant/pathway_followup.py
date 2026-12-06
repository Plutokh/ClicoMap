"""Bind short amendments to the scope of a confirmed monthly plan."""

from copy import deepcopy
import re

from .conversation_state import result_revision
from .extraction_grounding import MONEY_NUM, number_value


_OPEN = r'(?:그럼\s*|그러면\s*|같은\s*조건에서\s*)?'
_END = r'\s*(?:으로|로)?\s*(?:(?:바꿔|변경해|줄여|늘려|잡아|해)(?:\s*(?:줘요?|주세요))?)?[.!?？]*'
_BUDGET = re.compile(
    rf'{_OPEN}(?P<total>전체\s*|총\s*)?(?:사업비\s*)?예산\s*(?:만|은|는|을|이)?\s*(?P<amount>{MONEY_NUM})\s*(?P<won>원)?{_END}'
)
_SHORT_AMOUNT = re.compile(rf'{_OPEN}(?P<amount>{MONEY_NUM})\s*(?P<won>원)?{_END}')
_REMOVE = re.compile(
    rf'{_OPEN}(?P<target>.+?)\s*(?:은|는|을|를|만)?\s*(?:후보에서\s*)?(?:제외(?:해)?|빼)(?:\s*(?:줘요?|주세요))?\s*[.!?？]*'
)
_TIMING = re.compile(
    rf'{_OPEN}(?P<target>.*?)\s*(?P<label>설치\s*준비\s*기간|준비\s*기간|효과\s*지연|수명)'
    r'\s*(?:은|는|을|이|만)?\s*(?P<value>\d+)\s*(?P<unit>개월|년)'+_END
)
_BUDGET_POINT = re.compile(rf'{_OPEN}(?P<point>첫\s*해|둘째\s*해|셋째\s*해|\d+\s*년차|20\d{{2}}\s*(?:년\s*\d{{1,2}}\s*월|-\d{{2}})){_END}')
_BASIS_QUESTION = re.compile(
    r'(?:지금|아까|앞서|기존에)?\s*(?:쓴|사용한|적용한)?\s*(?:이\s*계산의\s*)?'
    r'(?:단가|비용|효과|감축량|참고값)\s*(?:의\s*)?(?:근거|출처)\s*(?:는|가|를)?\s*'
    r'(?:뭐야|뭐예요|무엇인가요|어디야|어디예요|어디인가요|알려\s*(?:줘|주세요))?\s*[.!?？]*'
)
_CRITERION_QUESTION = re.compile(r'어느\s*쪽을\s*우선|무엇을\s*우선|(?:비교|최적화|비용)\s*기준(?:은|이|을|도)?\s*(?:뭐|무엇|알려|보여)')
_DISPLAY_ONLY = re.compile(r'(?:순위|추천|최적화\s*기준|기존\s*계획).{0,16}(?:그대로|유지).{0,36}(?:숫자만|수치만|결과만).{0,12}(?:보여|알려)')
_CHANGE = re.compile(r'바꿔|변경해|반영해|적용해|추가해|다시\s*계산|빼줘|새\s*기준')
_REFERENT = {'그설비','그시설','그장비','그정책','그쪽','같은시설','같은정책'}
_ALIASES = {
    'industry_control': {'방지시설','산업방지시설','집진시설','여과집진'},
    'road_rental': {'임차','임차차량','청소차임차','분진흡입차임차','도로청소차','청소차','분진흡입차'},
    'road_extra': {'기존차량','추가운행','기존차량추가운행','도로청소차','청소차','분진흡입차'},
    'road_dust': {'도로먼지저감','도로청소','청소차'},
}


def _terms(clause):
    term = re.sub(r'\s+', '', clause)
    return term, re.sub(r'(?:은|는|을|를|만|의)$', '', term)


def _targets(clause, policies, last_selected):
    terms = _terms(clause)
    if _REFERENT.intersection(terms):
        return [p for p in policies if p['id']==last_selected] or policies
    if not terms[0]:
        return policies
    for term in terms:
        direct = [p for p in policies if term in (p['id'], re.sub(r'\s+', '', p['name']))]
        if direct:
            return direct
    return [p for p in policies if set(terms).intersection(_ALIASES.get(p['id'],()))]


def _chat_only(state, text, reply):
    from .conversation import _say

    s = deepcopy(state)
    if s.get('result'):
        s['result_revision'] = result_revision(s)
    s['revision'] += 1
    s['view_request'] = '대화'
    s['messages'].append(dict(role='user',content=text))
    return _say(s, reply)


def _hold(state, text, prompt, *, choices=(), selection=None):
    s = _chat_only(state,text,prompt)
    active = s['fields'].setdefault('pathway_draft',{})
    if selection:
        active['followup_selection'] = selection
    else:
        active.pop('followup_selection',None)
    s['clarification'] = dict(prompt=prompt, choices=list(choices), reason='확인한 계획에서 변경할 항목만 연결합니다.')
    return s


def _apply(state, text, command, *, anchor=None):
    from .pathway_edits import try_edit

    result = try_edit(state, text, resolved_command=command)
    if anchor and result.get('result'):
        result['fields']['pathway_draft']['followup_anchor'] = anchor
    return result


def _apply_budget(state, text, request, match):
    amount = match['amount']
    if not match['won'] and (not re.search(r'천|만|억|조',amount) or re.search(r'[만억조]\s*\d+$',amount)):
        return _hold(state,text,'바꿀 금액의 단위를 함께 알려주세요. 예를 들어 1억원으로 적을 수 있습니다.')
    try:
        value = number_value(amount)
    except ValueError:
        return _hold(state,text,'바꿀 예산 금액 하나를 원 단위로 알려주세요.')
    if not 0 <= value <= 1e12 or not value.is_integer():
        return _hold(state,text,'예산 금액을 0 이상 1조원 이하의 정수 원 단위로 알려주세요.')
    if (request.get('schema')==1 and request['budget_period_months']==12 and request['months']>=12
            and not request['frozen_months'] and not any(request['budget_krw'][1:])):
        return _apply(state,text,f'첫해 예산 {int(value)}원',anchor={'kind':'budget_total'})
    if match.groupdict().get('total'):
        return _hold(state,text,f'전체 예산을 {int(value):,}원으로 바꾸려면 연차별 또는 월별 배정도 정해야 합니다. 어떻게 나눌까요?',
                     selection={'kind':'total_budget','value':int(value)})
    prompt=f'변경할 {int(value):,}원은 확인했습니다. 어느 연차나 월의 예산에 적용할까요?'
    return _hold(state,text,prompt,selection={'kind':'budget','value':int(value)})


def _answer_basis(state, text, request):
    policies = request['policies']
    lines = []
    for policy in policies:
        detail = policy['cost_basis'] if re.search(r'단가|비용',text) else policy['effect_basis']
        if '참고값' in text:
            detail = f"비용 {policy['cost_basis']} · 효과 {policy['effect_basis']}"
        lines.append(f"- **{policy['name']}** · {detail}")
    answer = '현재 실행계획에 적용한 근거입니다.\n\n'+'\n'.join(lines)
    if state.get('clarification'):
        answer += '\n\n'+state['clarification']['prompt']
    return _chat_only(state,text,answer)


def _answer_comparison(state,text):
    from .conversation_models import validate_result
    from .conversation_state import retain_turn
    from .extraction_grounding import positive_species
    from .pathway_objective_intake import summary

    result=state.get('result') or {}
    if result.get('kind')!='pathway' or _CHANGE.search(text):
        return None
    display=_DISPLAY_ONLY.search(text)
    if not display and not _CRITERION_QUESTION.search(text):
        return None
    try:
        doc=validate_result(result)['document']
    except (ValueError,KeyError,TypeError):
        return retain_turn(state,text,'현재 계산의 기록을 확인하지 못했습니다.')
    plan=doc['request']
    if display:
        species=positive_species(text)
        if len(species)!=1 or species[0] not in doc['totals']:
            return retain_turn(state,text,'현재 계획에서 확인할 물질 하나를 알려주세요. 예를 들어 PM2.5를 볼 수 있습니다.')
        pollutant,=species
        amount=doc['totals'][pollutant]
        if amount['low_kg'] is None or amount['high_kg'] is None:
            answer=f'선택된 계획의 {pollutant}는 전체 감축량을 확인하려면 추가 효과 근거가 필요합니다.'
        else:
            amount_text=(f"{amount['low_kg']:,.3f}kg" if amount['low_kg']==amount['high_kg'] else
                         f"{amount['low_kg']:,.3f}~{amount['high_kg']:,.3f}kg")
            answer=f'선택된 계획의 {pollutant} 누적 직접 감축량은 입력한 경우에서 {amount_text}입니다.'
        return retain_turn(state,text,answer)
    scope='공공지원금' if plan['cost_scope']=='public_support' else '전체 사업비'
    basis=f'연 {plan["discount_rate"]*100:g}%를 적용한 평가기간 내 현재가치' if plan['discount_rate'] else '평가기간 내 명목 합계'
    return retain_turn(state,text,summary(plan)+f'\n\n비용 범위는 {scope}입니다. {basis}를 함께 보여줍니다.')


def try_followup(state, text):
    """Use saved scope for a unique edit and offer explicit choices when it is ambiguous."""
    if not state or state.get('route')!='pathway' or re.search(r'새\s*질문|처음부터',text):
        return None
    fields = state.get('fields',{})
    request = fields.get('pathway_request')
    if review:=_answer_comparison(state,text):
        return review
    if request and _BASIS_QUESTION.fullmatch(text):
        return _answer_basis(state,text,request)
    if not request or request.get('schema')!=1 or any(fields.get(key) for key in (
            'pending_pathway_edit','pending_fiscal','pending_funds','pending_source_funding')):
        return None
    draft = fields.get('pathway_draft',{})
    anchor = draft.get('followup_anchor',{})
    selection = draft.get('followup_selection',{})
    if selection and text.rstrip('.!?？')=='변경 취소':
        s = _chat_only(state,text,'변경 요청을 취소했습니다. 기존 계획을 유지했습니다.')
        s['fields']['pathway_draft'].pop('followup_selection',None)
        s['clarification'] = None
        return s
    policies = request['policies']
    amount = _BUDGET.fullmatch(text) or (anchor.get('kind')=='budget_total' and _SHORT_AMOUNT.fullmatch(text))
    if amount:
        return _apply_budget(state,text,request,amount)
    removal, timing = _REMOVE.fullmatch(text), _TIMING.fullmatch(text)
    if removal or timing:
        target = (removal or timing)['target'].strip()
        targets = _targets(target,policies,anchor.get('policy'))
        action = ('후보에서 제외' if removal else
                  f"{timing['label']} {timing['value']}{timing['unit']}")
        if timing and timing['unit']=='년' and timing['label']!='수명':
            return _hold(state,text,'설치 준비기간과 효과 지연은 적용할 개월 수로 알려주세요.')
        if len(targets)==1:
            policy = targets[0]
            new_anchor = None if removal else {'kind':'policy','policy':policy['id']}
            return _apply(state,text,f"{policy['name']} {action}",anchor=new_anchor)
        if targets:
            intent = {'kind':'policy','action':action,'policies':[p['id'] for p in targets],'removal':bool(removal)}
            return _hold(state,text,'어느 정책에 적용할까요? 변경할 후보 하나를 골라 주세요.',
                         choices=[f"{p['name']} {action}" for p in targets[:4]],selection=intent)
        return None
    if selection.get('kind')=='budget':
        point = _BUDGET_POINT.fullmatch(text)
        if point:
            return _apply(state,text,f"{point['point']} 예산 {selection['value']}원")
    elif selection.get('kind')=='total_budget' and '예산' in text:
        from .pathway_edits import edit_request

        try:
            candidate,_ = edit_request(request,text)
        except ValueError:
            return None
        prior = deepcopy(request)
        prior['budget_krw'] = candidate['budget_krw']
        if candidate==prior and sum(candidate['budget_krw'])!=selection['value']:
            return _hold(state,text,f"입력한 배정의 합계는 {sum(candidate['budget_krw']):,}원입니다. "
                         f"요청하신 전체 예산 {selection['value']:,}원에 맞춰 연차별 또는 월별 배정을 알려주세요.",
                         selection=selection)
    elif selection.get('kind')=='policy':
        options = [p for p in policies if p['id'] in selection['policies']]
        targets = _targets(text.rstrip('.?!').strip(),options,last_selected=None)
        if len(targets)==1:
            policy = targets[0]
            new_anchor = None if selection['removal'] else {'kind':'policy','policy':policy['id']}
            return _apply(state,text,f"{policy['name']} {selection['action']}",anchor=new_anchor)
    return None
