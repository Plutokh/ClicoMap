"""Budget-only screening for two measures operated on the same day."""
from copy import deepcopy
from math import isclose, isfinite
import re

from clicomap.planning.documents import fingerprint

from . import provider
from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, find_money, number_value
from .novice_language import budget_range_issue, budget_reply, negative_budget_issue


KIND = 'joint_day_budget'
DAILY_COSTS = re.compile(rf'각각\s*(?:하루(?:당)?|일당|1\s*일당)\s*({MONEY_NUM})\s*원\s*[,，·]\s*({MONEY_NUM})\s*원(?=\s*(?:이면|이라면|일\s*때|[.;!?]|$|예산))')
QUESTION = re.compile(r'(?:동시(?:에)?\s*(?:시행|실행|운영|대응|하면)|(?:함께|같이|둘\s*다)\s*(?:시행|실행|운영|대응|하면)).{0,16}(?:며칠|몇\s*일)')
CONFIRM_DAILY = re.compile(r'두\s*조치\s*비용은\s*둘\s*다\s*(?:실제\s*)?하루당\s*지출\s*가정입니다[.!]?')
BUDGET_EDIT = re.compile(r'예산(?:만|을|은|은\s*최대)?\s*(?:마이너스\s*)?[\d영공일이삼사오육칠팔구십백천만억조,.−\-\s]+(?:원|억)\s*(?:으로|로)?\s*(?:(?:바꿔|변경해|줄여|늘려)(?:줘|주세요)?)?[.!]?')
EXTRA_COST = re.compile(r'초기비|설치비|고정비|예약금|취소비|환급|할인|가산|중복비용|감축량|얼마나\s*줄')
METHOD = '일일 합계 = 조치별 하루 비용의 합계. 최대 일수 = 총예산 ÷ 일일 합계의 정수 몫. 잔액 = 총예산 − 최대 일수 × 일일 합계.'
SHORT_ACTION = {'traffic': r'차량|경유차|통행', 'industry': r'공장|사업장|산업', 'water': r'살수', 'transit': r'대중교통|버스'}


def _won(value, *, allow_zero=False):
    if type(value) not in (int, float) or not isfinite(value) or not (0 if allow_zero else 1) <= value <= 1e12:
        raise ValueError('금액은 1조 원 이내의 원 단위로 알려주세요. 두 조치의 하루 비용은 각각 0원보다 커야 합니다.')
    rounded = round(value)
    if not isclose(value, rounded, rel_tol=0, abs_tol=1e-4):
        raise ValueError('금액은 정수 원 단위로 알려주세요.')
    return rounded


def _named_rates(text):
    from .forecast_replay_actions import ACTION_PATTERN, DAILY_LABEL, read_cost

    mentions = list(ACTION_PATTERN.finditer(text))
    if len({mention.lastgroup for mention in mentions}) > 2:
        return {}
    rates = {}
    for i, mention in enumerate(mentions):
        stop = mentions[i+1].start() if i+1 < len(mentions) else len(text)
        clause = re.split(r'[,.;。!?\n](?=\s*[^\d])', text[mention.end():stop], maxsplit=1)[0]
        value, issue = read_cost(clause, DAILY_LABEL)
        if issue or value is not None and mention.lastgroup in rates and rates[mention.lastgroup] != value:
            return {}
        if value is not None:
            rates[mention.lastgroup] = value
    return rates


def _short_rate_edit(text, fields, config):
    """Let Groq resolve the shorthand; apply only the independently verified rate."""
    from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
    from .forecast_replay_actions import DAILY_LABEL, read_cost

    actions = fields['actions']
    possible = [action for action in actions if re.search(SHORT_ACTION[action], text)]
    amount, issue = read_cost(text, DAILY_LABEL)
    if amount is None and not issue:
        return None, None
    if len(possible) != 1 or issue:
        return None, 'ambiguous_edit'
    if not isinstance(config, provider.Connection):
        return dict.fromkeys(possible, amount), None
    schema = dict(type='object', additionalProperties=False, required=['action'],
                  properties={'action': {'type': 'string', 'enum': actions}})
    payload = dict(question=text, actions=[dict(id=action, name=RESPONSE_ACTIONS[action]) for action in actions])
    try:
        answer = provider.request_json('질문의 새 하루 비용을 직전에 비교한 조치 한 가지에 연결하세요. '
                                       '공장이나 사업장 쪽은 사업장 가동조정, 차량 쪽은 차량 운행제한을 뜻합니다. '
                                       '선택한 조치의 ID만 반환하세요.',
                                       payload, schema, config=config, timeout_seconds=15)
        action = possible[0]
        if answer['action'] != action:
            return None, 'condition_grounding'
    except provider.ProviderError as error:
        return None, error.code
    except (ValueError, TypeError, KeyError):
        return None, 'condition_grounding'
    return {action: amount}, None


def build(fields, question):
    budget = _won(fields['budget_krw'], allow_zero=True)
    first, second = (_won(value) for value in fields['daily_costs_krw'])
    daily = first + second
    days, remaining = divmod(budget, daily)
    spent = days * daily
    labels = ('첫 조치 하루 비용', '둘째 조치 하루 비용')
    daily_summary = f'하루에 {first:,}원과 {second:,}원, 합계 {daily:,}원이 듭니다. '
    if actions := fields.get('actions'):
        from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

        if len(actions) != 2 or len(set(actions)) != 2 or not set(actions) <= RESPONSE_ACTIONS.keys():
            raise ValueError('하루 비용을 적용할 두 조치를 확인해 주세요.')
        names = [RESPONSE_ACTIONS[action] for action in actions]
        labels = [name+' 하루 비용' for name in names]
        daily_summary = f'하루에 {names[0]} {first:,}원, {names[1]} {second:,}원으로 합계 {daily:,}원이 듭니다. '
    summary = (f'입력한 총예산 {budget:,}원으로 두 조치를 동시에 최대 {days:,}일 시행할 수 있습니다. '
               + daily_summary +
               f'{days:,}일 지출은 {spent:,}원이고 남는 예산은 {remaining:,}원입니다.')
    metrics = [dict(label=label, value=value, unit=unit, basis='사용자 비용 가정으로 계산') for label, value, unit in (
        ('동시 시행 가능 일수', days, '일'), ('동시 시행 하루 비용', daily, '원/일'), ('남는 예산', remaining, '원'))]
    inputs = [dict(label=label, value=value, unit=unit, basis='사용자 입력 가정', source='질문·후속 응답') for label, value, unit in (
        ('총예산', budget, '원'), (labels[0], first, '원/일'), (labels[1], second, '원/일'))]
    result = dict(kind=KIND, title='두 조치의 동시 시행 가능 일수', summary=summary, metrics=metrics, inputs=inputs, rows=[],
                  tables={'일일 비용에서 시행 일수까지': [dict(총예산_원=budget, 일일_합계_원=daily, 최대_일수=days, 사용액_원=spent, 잔액_원=remaining)]},
                  document=dict(method=METHOD, source_snapshot={'sources': []}),
                  limitations=['두 조치를 같은 날에 한 번씩 시행하고 하루 비용이 일정하다는 예산 상한입니다.',
                               '실제 발령·운영 가능일과 추가 비용, 배출량·농도 변화는 별도 자료로 확인해야 합니다.'],
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['seal'] = fingerprint(result)
    return result


def try_respond(previous, text, *, config=None):
    active = (previous or {}).get('route') == KIND
    cost_match = DAILY_COSTS.search(text)
    if cost_match:
        from .forecast_replay_actions import ACTION_PATTERN

        named = list(dict.fromkeys(mention.lastgroup for mention in ACTION_PATTERN.finditer(text[:cost_match.start()])))
        if len(named) > 2:
            return None
    rates = _named_rates(text) if not cost_match and '예산' in text and QUESTION.search(text) else {}
    first_turn = QUESTION.search(text) and (cost_match or len(rates) == 2) and '예산' in text and not EXTRA_COST.search(text)
    confirmation = active and CONFIRM_DAILY.fullmatch(text)
    budget_edit = active and BUDGET_EDIT.fullmatch(text)
    pending = active and (previous.get('clarification') or {}).get('field') == 'budget_krw'
    short_budget = budget_reply(text) if pending else None
    edits = {}
    ai_edit = False
    edit_error = None
    if active and not first_turn and previous['fields'].get('actions') and '예산' not in text and re.search(r'바꿔|변경|올려|내려|수정', text):
        edits = _named_rates(text)
        if not set(edits) <= set(previous['fields']['actions']):
            edits = {}
        if not edits:
            edits, edit_error = _short_rate_edit(text, previous['fields'], config)
            ai_edit = bool(edits and isinstance(config, provider.Connection))
    if not (first_turn or confirmation or budget_edit or short_budget is not None or edits or edit_error):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = {} if first_turn else deepcopy(saved['fields'])
    question = text if first_turn else (saved['question'] + '\n' + text)[-4000:]
    state = new_state()
    state.update(route=KIND, fields=fields, question=question, revision=saved['revision']+1,
                 history=saved['history'], messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    try:
        if edit_error:
            if edit_error != 'ambiguous_edit':
                state['extraction'] = dict(message=text, interpreter='local_fallback', failure_code=edit_error)
            raise ValueError('바꿀 조치 이름과 하루 비용을 함께 다시 알려주세요. 앞서 확인한 예산과 비용은 그대로 두었습니다.')
        if first_turn:
            if cost_match:
                fields['daily_costs_krw'] = [_won(number_value(amount)) for amount in cost_match.groups()]
                if len(named) == 2:
                    fields['actions'] = named
            else:
                fields['actions'] = list(rates)
                fields['daily_costs_krw'] = [_won(amount) for amount in rates.values()]
        elif edits:
            fields['daily_costs_krw'] = [_won(edits.get(action, cost)) for action, cost in
                                        zip(fields['actions'], fields['daily_costs_krw'], strict=True)]
            if ai_edit:
                accepted = dict(daily_costs_krw=list(fields['daily_costs_krw']))
                state['interpreter'] = 'compatible_llm'
                state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=accepted, applied_fields=accepted,
                                           proposals=[dict(key='daily_costs_krw', value=accepted['daily_costs_krw'], quote=text,
                                                           status='accepted', reason='직전 조치 목록과 이번 원문의 일당이 일치함')])
        if first_turn or budget_edit or short_budget is not None:
            issue = budget_range_issue(text) or negative_budget_issue(text)
            budget = short_budget if short_budget is not None else find_money(text, '예산')
            if issue or budget is None:
                raise ValueError(str(issue) if issue else '합산 예산 상한을 한 금액으로 알려주세요.')
            fields['budget_krw'] = _won(budget * 1_000_000, allow_zero=True)
        state['result'] = build(fields, question)
        answer = state['result']['summary'] + ' 실제 발령 가능일과 효과는 별도입니다.'
    except (KeyError, ValueError) as error:
        answer = '두 조치의 하루 비용을 각각 원 단위로 알려주세요.' if isinstance(error, KeyError) else str(error)
        state['clarification'] = dict(prompt=answer, choices=[], reason='합산 예산과 각 조치의 일일 지출을 확인합니다.')
        if 'daily_costs_krw' in fields and 'budget_krw' not in fields:
            state['clarification']['field'] = 'budget_krw'
    state['messages'].append(dict(role='assistant', content=answer))
    return state


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('동시 시행 예산 계산의 입력과 결과가 일치하지 않습니다.')
    return result
