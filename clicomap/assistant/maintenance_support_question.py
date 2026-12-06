"""Screen the spending ceiling of per-business maintenance support."""

from copy import deepcopy
import re

from clicomap.planning.documents import fingerprint

from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, money_amounts, number_value
from .region_intake import resolve


KIND = 'maintenance_support'
SCOPE = re.compile(r'공동.{0,8}(?:정비|관리).{0,70}(?:업체별|사업장별|시설별)|(?:업체별|사업장별|시설별).{0,70}공동.{0,8}(?:정비|관리)')
COHORT = re.compile(r'(?:소규모\s*)?(?:공장|사업장|시설|참여\s*업체)\s*(\d[\d,]*)\s*(?:곳|개소|개|개\s*업체)')
LIMIT = re.compile(rf'(?:업체|사업장|시설|개소)\s*당\s*(?P<amount>{MONEY_NUM})\s*원')
OTHER = re.compile(r'새\s*질문|처음부터|태양광|전기버스|차량\s*규제|보일러|육상\s*전력|소각장|조기\s*폐차')


def build(fields, question):
    count, limit = fields['business_count'], fields['limit_krw']
    if type(count) is not int or not 1 <= count <= 1_000_000 or type(limit) is not int or not 0 <= limit <= 10**12:
        raise ValueError('참여 업체 수와 업체당 한도를 원 단위로 확인해 주세요.')
    total = count*limit
    inputs = [dict(label=label, value=value, unit=unit, basis='사용자 입력', source='질문·후속 응답')
              for label, value, unit in (('참여 업체', count, '곳'), ('업체당 정비비 한도', limit, '원/곳'))]
    if fields.get('region_name'):
        inputs.insert(0, dict(label='대상 지역', value=fields['region_name'], unit='', basis='사용자 지정', source='질문'))
    limits = ['모든 참여 업체가 한도를 모두 쓸 때의 상한입니다. 실제 보조율과 집행액은 별도입니다.',
              '같은 기간의 공동 정비팀 운영비와 각 대안의 예상 가동률·배출 변화가 있어야 두 대안을 비교할 수 있습니다.']
    result = dict(kind=KIND, title='업체별 정비 지원 지출 상한',
                  summary=f'{count:,}곳에 업체당 최대 {limit:,}원을 적용하면 지출 상한은 {total:,}원입니다. '+limits[1],
                  inputs=inputs, metrics=[dict(label='업체별 지원을 합한 지출 상한', value=total, unit='원', basis=limits[0])],
                  rows=[], tables={'참여 규모와 정비비 상한': [dict(참여_업체=count, 업체당_한도_원=limit, 지출_상한_원=total)]},
                  document=dict(method='참여 업체 수에 업체당 정비비 한도를 곱합니다.', source_snapshot={'sources': []}),
                  limitations=limits, adapter_request=dict(fields=deepcopy(fields), question=question))
    result['seal'] = fingerprint(result)
    return result


def try_respond(previous, text, regions):
    if OTHER.search(text):
        return None
    count, limit = COHORT.search(text), LIMIT.search(text)
    first = bool(SCOPE.search(text) and count)
    active = (previous or {}).get('route') == KIND
    if not first and not (active and (limit or count) and len(text) <= 120):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = {} if first else deepcopy(saved['fields'])
    if count:
        fields['business_count'] = int(count[1].replace(',', ''))
    region_code, _ = resolve(text, regions)
    if region_code:
        fields['region_name'] = next(row['name'] for row in regions if row['code'] == region_code)
    if limit and len(money_amounts(text)) == 1 and not re.search(r'마이너스|음수|말고|아니고|아니라', text):
        won = number_value(limit['amount'])
        if 0 <= won <= 10**12 and won.is_integer():
            fields['limit_krw'] = int(won)
        else:
            fields.pop('limit_krw', None)
    elif limit:
        fields.pop('limit_krw', None)

    question = text if first else (saved['question']+'\n'+text)[-4000:]
    state = new_state()
    state.update(route=KIND, fields=fields, question=question, revision=saved['revision']+1,
                 history=saved['history'], messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    try:
        if 'limit_krw' not in fields:
            raise ValueError(f'참여 업체 {fields["business_count"]:,}곳을 확인했습니다. 업체당 정비비 상한은 얼마인가요?')
        state['result'] = build(fields, question)
        answer = state['result']['summary']
    except ValueError as error:
        answer = str(error)
        state['clarification'] = dict(prompt=answer, choices=[], reason='업체당 지출 한도와 전체 사업비를 구분합니다.')
    state['messages'].append(dict(role='assistant', content=answer))
    return state


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('업체별 지원 상한과 계산 기록이 일치하지 않습니다.')
    return result
