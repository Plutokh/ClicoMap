"""Answer the budget bound of the monthly plan's fixed cost-sharing constraint."""

from decimal import Decimal
from fractions import Fraction
from math import floor
import re

from .conversation_state import retain_turn
from .extraction_grounding import MONEY_NUM, number_value
from .funding_intake import monies
from .provider import ProviderError
from .source_selection import select
from .turn_scope import calculation_text


PAYERS = {
    'national': ('국비', '국가', '정부'),
    'city': ('시비', '시청', '시'),
    'district': ('구비', '구청', '구'),
    'county': ('군비', '군청', '군'),
    'province': ('도비', '도청', '도'),
    'local': ('지방비', '지자체'),
    'private': ('자부담', '민간부담', '업체', '민간'),
}
ALIAS = {alias: key for key, labels in PAYERS.items() for alias in labels}
ROLE = '|'.join(sorted(ALIAS, key=len, reverse=True))
TOTAL = r'(?:총\s*사업비|전체\s*(?:사업\s*)?(?:비용|사업비)|사업비\s*총액)'
SHARES = re.compile(
    rf'(?<![가-힣])(?P<payer>{ROLE})(?:\s*(?:부담률|분담률|몫|부담))?\s*(?:은|는|이|가|가\s*부담)?'
    r'\s*(?:[:=]\s*)?(?P<pct>-?\d{1,3}(?:\.\d{1,4})?)\s*(?:%|퍼센트)')
BASIS = re.compile(rf'{TOTAL}\s*(?:를|을|의|기준(?:으로)?|중|대상으로)|{TOTAL}.{0,35}(?:분담|매칭|부담\s*비율)')
GRANT_BASIS = re.compile(r'(?:공공\s*(?:지원금|보조금)|보조금\s*총액)\s*(?:을|를|의|기준|중)')
BOUND = re.compile(rf'{TOTAL}.{{0,20}}(?:최대|상한|얼마까지|어디까지)|(?:최대|상한).{{0,16}}{TOTAL}')
FEE = re.compile(r'(?:정산|행정|사업\s*관리)\s*(?:인력\s*)?(?:인건비|비용|수수료|비)')
MANUAL = re.compile(r'아니라|말고|대신|범위|가량|대략|\d\s*%\s*에서|\d\s*%\s*(?:[~～]|→)|않|안\s*(?:쓰|내|하)')
SEPARATE = re.compile(r'별도|따로|먼저\s*빼|제외')
INCLUDED = re.compile(r'(?:같은|동일한)\s*(?:비율|분담률)|(?:공동|함께)\s*분담')
FRESH = re.compile(r'새\s*(?:질문|사업)|다른\s*사업|처음부터')
FINANCE_FOLLOWUP = re.compile(
    rf'^(?:(?:그럼|그러면|이때|추가로|이번에는)[,，]?\s*)?(?:{ROLE})(?:\s|예산|한도|상한|은|는|이|가|\d)')


def _item(key, value, quote):
    return dict(key=key, value=value, quote=quote)


def _inputs(text):
    shares = [_item('share:'+ALIAS[m['payer']], m['pct'], m[0]) for m in SHARES.finditer(text)]
    caps = []
    for key, aliases in PAYERS.items():
        labels = '|'.join(alias for alias in aliases if len(alias) > 1)
        label = rf'(?<![가-힣])(?:{labels})(?:\s*(?:가용\s*예산|예산|한도|상한))?'
        caps.extend(_item('cap:'+key, row['amount_krw'], row['quote']) for row in monies(text, label))
    return shares, caps


def _fee_input(text, existing, *, has_other_inputs):
    """Classify how the fee is paid only when the wording assigns it."""
    if not FEE.search(text) and (existing is None or has_other_inputs or not re.match(
            r'^(?:[\d영공일이삼사오육칠팔구십백천만억]|같은|동일|공동|시비|정산|총사업비|별도|따로)', text)):
        return None, []
    clauses = [clause for clause in re.split(r'(?<!\d)[.;!?](?!\d)|\n', text.strip()) if clause.strip()]
    if explicit := [clause for clause in clauses if FEE.search(clause)]:
        clauses = explicit
    if len(clauses) != 1:
        raise ValueError('정산 비용의 부담 방식과 금액을 한 문장으로 알려주세요.')
    text = clauses[0].strip()
    fee = FEE.search(text)
    payers = [key for key, aliases in PAYERS.items() if any(
        re.search(r'(?<![가-힣])'+re.escape(alias)+r'(?=에서|로|만|에|\s|$)', text) for alias in aliases if len(alias)>1)]
    if len(payers) > 1:
        raise ValueError('정산 비용을 별도로 지급할 경우 부담 재원 하나를 알려주세요.')
    scope = 'shared' if INCLUDED.search(text) else None
    payer = payers[0] if payers else (existing or {}).get('payer')
    if not scope and SEPARATE.search(text):
        scope = 'separate'
    if scope == 'shared' and SEPARATE.search(text):
        raise ValueError('정산 비용이 분담 대상과 별도 지출 중 어느 쪽인지 확인해 주세요.')

    money = list(re.finditer(rf'(?<![\d.])({MONEY_NUM})\s*원', text))
    if len(money) > 1 or MANUAL.search(text):
        raise ValueError('확정할 정산 비용과 부담 방식을 한 가지씩 알려주세요.')
    if not (fee or money or scope):
        return None, []
    amount = int(number_value(money[0][1])) if money else (existing or {}).get('amount_krw')
    if amount is not None and (not 0 <= amount <= 10**12 or money and amount != number_value(money[0][1])):
        raise ValueError('정산 비용은 0원 이상 정수 원 단위로 알려주세요.')
    result = dict(payer=payer, scope=scope or (existing or {}).get('scope'), amount_krw=amount)
    proof = [_item('fee_terms', result, text.strip())]
    return result, proof


def _reply(data):
    shares, budgets, fee = data['shares'], data['budgets'], data['fee']
    if not data['project_basis']:
        return ('제시한 비율은 전체 사업비에서 각 재원이 부담하는 비율인가요? '
                '공공지원금 안에서의 비율이면 전체 사업비 중 공공지원금이 차지하는 비율도 필요합니다.'), True
    rates = {key: Fraction(value)/100 for key, value in shares.items()}
    if not rates or any(not 0 <= value <= 1 for value in rates.values()) or sum(rates.values()) != 1:
        return '국비·지방비·민간부담 등 최종 분담률을 합계 100%가 되도록 알려주세요.', True
    available = budgets.copy()
    if fee:
        if not fee['scope']:
            amount = fee['amount_krw']
            lead = f'정산 비용 {amount:,}원을 기록했습니다. ' if amount is not None else ''
            payer = PAYERS[fee['payer']][0] if fee['payer'] else '한 재원'
            missing = [label for key, label in (('payer', '부담 재원'), ('amount_krw', '금액')) if fee[key] is None]
            detail = f" 별도라면 {'과 '.join(missing)}을 알려주세요." if missing else ''
            return f'{lead}정산 비용도 같은 비율로 분담하나요, 아니면 {payer}에서 별도로 부담하나요?{detail}', True
        if fee['scope'] == 'separate':
            payer, amount = fee['payer'], fee['amount_krw']
            if payer is None:
                return '정산 비용을 지급할 재원을 알려주세요.', True
            if amount is None:
                return '분담과 별도로 지급할 정산 비용은 얼마인가요?', True
            if payer not in available:
                return f'{PAYERS[payer][0]}에서 정산 비용을 뺄 수 있도록 해당 재원 한도를 알려주세요.', True
            if amount > available[payer]:
                return f'별도 정산 비용이 {PAYERS[payer][0]} 한도를 {amount-available[payer]:,}원 초과합니다.', False
            available[payer] -= amount
    limits = {key: cash/rates[key] for key, cash in available.items() if rates.get(key)}
    if not limits:
        example = PAYERS[next(key for key, rate in rates.items() if rate)][0]
        return f'상한을 적용할 재원과 가용 예산을 알려주세요. “{example} 한도 3억원”처럼 입력할 수 있습니다.', True
    total = floor(min(limits.values()))
    payer = min(limits, key=limits.get)
    label, pct = PAYERS[payer][0], shares[payer]
    rows = [f'**분담 대상 총사업비 상한은 {total:,}원입니다.**',
            f'- 제한 재원 {label} · 사용 가능한 금액 {available[payer]:,}원 ÷ {pct}% (원 단위 내림)']
    if fee and fee['scope'] == 'separate':
        rows.append(f"- 별도 정산비 {fee['amount_krw']:,}원은 {PAYERS[fee['payer']][0]}에서 먼저 차감")
    elif fee:
        rows.append('- 정산 비용은 같은 비율로 분담하는 총사업비에 포함')
    rows.extend(f'- {PAYERS[key][0]} 필요액 {Decimal(total)*rate.numerator/rate.denominator:,.2f}원 ({shares[key]}%)'
                for key, rate in rates.items())
    rows.append('입력한 분담률과 한도로 계산한 이론상 상한입니다. 교부 확정과 지원 가능 개소 수는 별도로 확인해야 합니다.')
    return '\n'.join(rows), False


def try_respond(previous, wording, *, config=None):
    text = calculation_text(wording).strip()
    previous = previous or {}
    old = previous.get('funding_ceiling', {})
    active = bool(old and old['revision'] == previous.get('revision') and not FRESH.search(text))
    opening = bool(BOUND.search(text) and SHARES.search(text) and (BASIS.search(text) or GRANT_BASIS.search(text)))
    confirmed_basis = bool(active and not old['project_basis'] and re.fullmatch(
        rf'{TOTAL}\s*(?:기준|의\s*분담률)\s*(?:입니다|이에요|이요|입니다\s*맞아요)?[.!]?', text))
    shares, caps = _inputs(text) if opening or (active and FINANCE_FOLLOWUP.search(text)) else ([], [])
    if not opening and not (active and (confirmed_basis or shares or caps or FEE.search(text) or old.get('fee') is not None)):
        return None
    from .conversation import new_state

    data = dict(shares={}, budgets={}, fee=None, project_basis=False) if opening else {
        **old, 'shares': old['shares'].copy(), 'budgets': old['budgets'].copy()}
    state = retain_turn(previous or new_state(), wording, '')
    try:
        fee, fee_proof = _fee_input(text, data['fee'], has_other_inputs=bool(shares or caps))
        items = [*shares, *caps, *fee_proof]
        if confirmed_basis:
            items.append(_item('project_basis', True, text))
        if not items:
            return None
        if MANUAL.search(text) or len({item['key'] for item in items}) != len(items):
            raise ValueError('이번 계산에 적용할 최종 분담률 또는 확정 금액을 한 가지씩 알려주세요.')
        if any(type(row['value']) is not int or not 0 <= row['value'] <= 10**12 for row in caps):
            raise ValueError('가용 예산 한도는 0원 이상 정수 원 단위로 알려주세요.')
        if config is not None:
            select(text, items, '총사업비 분담률과 재원별 금액 한도, 별도 정산 비용을 구분하세요.', config)
        data['shares'].update({row['key'][6:]: row['value'] for row in shares})
        data['budgets'].update({row['key'][4:]: row['value'] for row in caps})
        if opening:
            clauses = re.split(r'(?<!\d)[.;!?](?!\d)|\n', text)
            data['project_basis'] = any(BASIS.search(clause) and SHARES.search(clause) for clause in clauses) and not any(
                GRANT_BASIS.search(clause) and SHARES.search(clause) for clause in clauses)
        if confirmed_basis:
            data['project_basis'] = True
        if fee is not None:
            data['fee'] = fee
        message, pending = _reply(data)
        if config is not None:
            state['extraction'].update(interpreter='compatible_llm',
                                       ai_updates={item['key']:item['value'] for item in items},
                                       applied_fields={item['key']:item['value'] for item in items})
    except ValueError as error:
        message, pending = str(error), True
        if isinstance(error, ProviderError):
            state['extraction'].update(interpreter='llm_rejected', failure_code=error.code)
    if not state.get('result') and (not previous.get('route') or active):
        state['clarification'] = (dict(prompt=message, choices=[], reason='재원별 지급 한도와 분담 대상 비용을 확인합니다.')
                                  if pending else None)
    state['messages'][-1]['content'] = message
    state['funding_ceiling'] = {**data, 'revision': state['revision']}
    return state
