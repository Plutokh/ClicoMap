"""Recognize read-only questions about already simulated differences."""
import re

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.forecast_replay_changes import AXES, budget_loss_note, combined_against, event_delta, paired_changes, pairs


PAYMENT = r'일괄\s*지급|분할\s*지급|(?:시작일?|첫날|처음)(?:에|부터)?\s*(?:예산\s*)?전액|전액\s*(?:지급|받|풀)'
CALENDAR = r'운영(?:일|요일)\s*(?:제한을?\s*(?:없|풀|해제|제거)|제한\s*없이)|매일\s*(?:운영|시행할\s*수)'
OUTCOME = r'(?:어느|어떤|언제|몇)\s*(?:날|일)|날짜별|날짜(?:가|를| 차이)|(?:더|추가로)\s*대응|대응.{0,12}달라|차이'
EDIT = (r'\d|바꿔\s*(?:줘|요|서)|변경(?:해|하자)|설정해|재계산|다시\s*계산|새\s*질문|'
        r'감축량|건강\s*편익|실제\s*발령|공식\s*기록|취소|제외해|빼\s*줘')
UNSUPPORTED_SCOPE = (r'(?:차량\s*(?:운행|통행)\s*제한|도로\s*살수|사업장\s*가동\s*조정|대중교통\s*증편)'
    r'\s*(?:단독|만)|Chronos|TimesFM|ARIMA|LSTM')


COMBINED_REQUEST = '시작일 전액 지급과 운영일 제한 해제를 함께 비교'


def requests_combined(text, comparison):
    return text==COMBINED_REQUEST or (comparison.get('axis')=='choice' and bool(re.fullmatch(
        r'(?:둘\s*다|두\s*조건(?:을|은)?)\s*(?:한꺼번에\s*|동시에\s*|함께\s*)?'
        r'(?:바꿔서\s*|적용해서\s*)?(?:비교|계산)(?:해\s*줘(?:요)?|할게요|해볼게요)?[.!?]?',text)))


def requested_comparison(text):
    if not re.search(OUTCOME,text) or re.search(EDIT,re.sub(r'PM\s*2[.]5','PM',text,flags=re.I)):
        return None
    payment = bool(re.search(PAYMENT,text))
    calendar = bool(re.search(CALENDAR,text))
    if not (payment or calendar):
        return None
    from .forecast_policy_replay import MODEL_TEXT, RULES
    axis = 'choice' if payment and calendar else 'payment' if payment else 'calendar'
    exclusions = any(re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|빼고|제외)',text[match.end():])
        for pattern in (*MODEL_TEXT.values(),*RULES.values()) for match in re.finditer(pattern,text,re.I))
    return dict(axis=axis,models=[key for key,pattern in MODEL_TEXT.items() if re.search(pattern,text,re.I)],
        rules=[key for key,pattern in RULES.items() if re.search(pattern,text)],
        unsupported=exclusions or bool(re.search(UNSUPPORTED_SCOPE,text,re.I)))


REFERENCES = {'specified':'지정안','payment':'전액 지급만','calendar':'운영일 제한 해제만'}
PAYMENT_ONLY = r'(?:일괄|전액|시작일\s*전액)\s*지급만|지급\s*일정만'
CALENDAR_ONLY = r'운영(?:일|요일)(?:\s*제한\s*해제)?만|운영일\s*제한을?\s*풀기만'


def interaction_scope(text, previous):
    outcome = r'왜|이유|차이|줄|늘|놓|비교'
    joint = r'두\s*조건|둘\s*다|동시\s*변경안'
    if not re.search(outcome,text) or re.search(EDIT,re.sub(r'PM\s*2[.]5','PM',text,flags=re.I)):
        return None
    payment = bool(re.search(PAYMENT_ONLY,text))
    calendar = bool(re.search(CALENDAR_ONLY,text))
    refers_to_combined = bool(re.search(joint,text) or (
        re.search(r'동시에|함께',text) and re.search(PAYMENT,text) and re.search(CALENDAR,text)))
    if not (refers_to_combined or (previous.get('axis')=='combined' and (payment or calendar))):
        return None
    from .forecast_policy_replay import MODEL_TEXT, RULES
    requested = dict(previous)
    models = [key for key,pattern in MODEL_TEXT.items() if re.search(pattern,text,re.I)]
    rules = [key for key,pattern in RULES.items() if re.search(pattern,text)]
    if models:requested['models']=models
    if rules:requested['rules']=rules
    exclusions = any(re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|빼고|제외)',text[match.end():])
        for pattern in (*MODEL_TEXT.values(),*RULES.values()) for match in re.finditer(pattern,text,re.I))
    if payment and calendar:
        reference = 'choice'
    elif payment or calendar:
        reference = 'payment' if payment else 'calendar'
    elif re.search(r'지정안|원래\s*조건|기준\s*시행안',text):
        reference = 'specified'
    else:
        reference = previous.get('reference','choice')
    return {**requested,'axis':'combined','reference':reference,
            'unsupported':bool(exclusions or requested.get('unsupported') or re.search(UNSUPPORTED_SCOPE,text,re.I))}


def scoped_pairs(replay, axis, scope):
    if scope.get('unsupported'):
        return []
    alternatives = combined_against(replay,scope.get('reference','specified')) if axis=='combined' else pairs(replay,axis)
    return [(base,alternative) for base,alternative in alternatives
            if (not scope.get('models') or base['model'] in scope['models'])
            and (not scope.get('rules') or base['rule'] in scope['rules'])]


def unavailable_message(scope, axis):
    if axis=='combined' and not scope.get('unsupported'):
        return '현재 계산에는 시작일 전액과 운영일 제한 해제를 함께 적용한 비교안이 없습니다.'
    if scope.get('unsupported'):
        return '현재 계산에는 질문에서 지정한 조치나 예보 방법으로 맞춘 날짜 비교가 없습니다.'
    return f'현재 계산에 {AXES[axis][0]}만 바꾼 두 시행안이 모두 포함된 경우가 없습니다.'


def reply(replay, scope):
    axis = scope['axis']
    if axis=='choice':
        return '날짜별 차이 탭에서 먼저 볼 조건을 골라주세요. 두 조건을 함께 바꾼 안도 별도로 계산할 수 있습니다.'
    reference = scope.get('reference','specified')
    if axis=='combined' and reference=='choice':
        return '두 조건을 함께 바꾼 안을 어느 기준과 비교할까요? 지정안, 전액 지급만, 운영일 제한 해제만 중에서 골라주세요.'
    matched = scoped_pairs(replay,axis,scope)
    if not matched:
        return unavailable_message(scope,axis)
    base,alternative = matched[0]
    try:
        dates = paired_changes(replay,matched[0])
        gained,lost,changed = event_delta(dates)
    except ValueError as exc:
        return str(exc)
    label,original,revised,_,_ = AXES[axis]
    scope_name = f'{base["plan"]} · {base["label"]} · {RESPONSE_RULES[base["rule"]]}'
    extra = f' 기준 해당일 중 시행 조치만 달라진 날은 {changed}일입니다.' if changed else ''
    if axis=='combined':
        original = REFERENCES[reference]
        note = budget_loss_note(dates)
        if note:extra += ' '+note
    options = ' 다른 예보·경보 기준의 경우도 탭에서 고를 수 있습니다.' if len(matched)>1 else ''
    introduction = ('두 조건을 함께 바꾼 안의 날짜별 차이입니다.' if axis=='combined' else f'{label}만 비교했습니다.')
    return (f'{scope_name}에서 {introduction} {original}에서 {revised}로 보면 '
            f'관측 기준 해당일 대응은 {base["events_served"]}일에서 {alternative["events_served"]}일로 바뀝니다. '
            f'추가 대응 {gained}일, 빠진 대응 {lost}일입니다.{extra} 날짜별 차이에서 두 일정을 함께 볼 수 있습니다.{options}')
