"""Handle laundry policy turns before generic solvent-program lookup."""

from copy import deepcopy
import re

from clicomap.planning.laundry_voc import DEVICES, LEDGER_FIELDS, SPECS, calculate
from clicomap.reporting.laundry_voc import KIND, build

from .conversation_state import archive_result, result_revision
from .laundry_voc_intake import AMOUNT_ONLY, REPLAY, RESET, extract, opening, short_reply
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


GUIDANCE = {
    'material': '같은 기간에 투입한 용제량에 제품별 VOC 함유량을 곱합니다. 공기 방출분율이 확인되면 방출 추정도 보여드립니다.',
    'operation': '지원 대수를 고정하고 전량 가동과 부분 가동을 비교합니다. 점주 수와 실제 가동분의 배출잠재량은 따로 봅니다.',
    'evidence': '구매 장부로 구매량을, 제품 함유량까지 있으면 구매한 제품의 VOC 질량을 보고할 수 있습니다. 같은 기간 투입·재고·외부 반출 자료가 있어야 물질수지를 맞출 수 있고, 배출량 추정에는 방출 조건이 필요합니다.',
    'cost': '장비 보조금은 일회 공공지원, 외부 위탁 폐용제 처리비는 연간 운영비로 각각 계산합니다. 서울 지원 상한을 참고하려면 ‘서울 공개 사례’라고 입력할 수 있습니다.',
    'ledger': '장비 설치에 쓰는 시비와 점주 자부담은 한 번 드는 비용으로, 운영비는 1년치로 구분해 표시합니다. 같은 사업의 입력을 사용하고 보조율이나 다른 지역 단가를 자동으로 채우지 않습니다.',
    'public': '서울연구원의 지원 전후 수치는 용제 구매량 변화와 배출계수를 이용한 추정입니다. 2026년 장비 지원 상한은 별도 공고 기준입니다.',
}
INTENT = re.compile(r'폐용제|용제.{0,15}(?:사용량|구매량|함유량)|회수기.{0,15}(?:가동|운전)|물질수지|서울.{0,10}(?:공개|사례)')


def _next(fields):
    mode = fields['mode']
    if mode == 'public':
        return None, None
    if mode == 'evidence':
        keys = ('base_purchase_l', 'base_content')
    elif mode == 'ledger':
        keys = LEDGER_FIELDS
    elif mode == 'cost':
        keys = tuple(key for arm in DEVICES for key in (arm+'_count', arm+'_grant')
                     if not (key.endswith('_grant') and fields.get(arm+'_count') == 0))
        keys += ('waste',) if fields.get('waste') == 0 else ('waste', 'disposal_rate')
    else:
        if mode == 'operation' and fields.get('half_sites') and 'working_share' not in fields:
            return ('working_share', '절반의 업소가 전체 대안 방출잠재량에서 차지하는 비율(%)을 알려주세요. 업소별 방출잠재량이 같다면 50%로 입력할 수 있습니다.')
        if mode == 'material':
            keys = ('base_l', 'policy_l', 'base_content', 'policy_content', 'base_air', 'policy_air')
        else:
            keys = ('policy_l', 'policy_content', 'policy_air', 'working_share', 'incremental_recovery')
    for key in keys:
        if key not in fields:
            label, unit = SPECS[key]
            extra = {'base_content': '두 제품이 같다면 ‘기존과 대안 모두 300g/L’처럼 한 번에 입력할 수 있습니다.',
                     'policy_air': '대안에 추가 회수기를 가동하기 전 조건입니다.',
                     'incremental_recovery': '가동 부분의 전체 잠재 방출량 중 추가로 회수되는 비율입니다.'}
            if key.endswith('_count') and mode == 'cost':
                extra[key] = '이 장비를 지원하지 않으면 0대라고 알려주세요.'
            return key, f'{label}({unit})을 알려주세요.' + (' '+extra[key] if key in extra else '')
    return None, None


def try_respond(previous, text, regions, *, config=None):
    from .conversation import new_state

    previous = previous or {}
    active = previous.get('route') == KIND and not RESET.search(text)
    start = not RESET.search(text) and opening(text)
    if not start and not active:
        return None
    old = previous['fields'] if active else {}
    pending = (previous.get('clarification') or {}).get('field') if active else None
    region, issue = resolve(text, regions)
    region_reply = bool(region and is_region_reply(text, region, regions))
    wrong_unit = pending and short_reply(text, pending) is None and AMOUNT_ONLY.fullmatch(text)
    try:
        parsed = extract(text, pending, old) if text != REPLAY else {}
    except ValueError as exc:
        parsed, parse_error = {}, str(exc)
    else:
        parse_error = None
    if not (start or parsed or text == REPLAY or region_reply or wrong_unit or parse_error
            or (active and INTENT.search(text))):
        return None

    snapshot = deepcopy(previous or new_state())
    public = parsed.get('mode', {}).get('value') == 'public'
    changed = bool(region and old.get('region') and region != old['region'] and not public)
    state = new_state()
    state.update(route=KIND, fields=deepcopy(old), revision=snapshot['revision']+1, history=snapshot['history'],
                 question=((snapshot['question']+'\n' if old and not changed else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:], dict(role='user', content=text)])

    def reply(content, field=None, prompt=None, preserve=False):
        if preserve and snapshot.get('result'):
            state.update(result=snapshot['result'], result_revision=result_revision(snapshot), question=snapshot['question'])
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=[], reason='같은 기간과 시설 범위에 적용할 값을 확인합니다.')
            if field:
                state['clarification']['field'] = field
            state['view_request'] = '대화'
        state['messages'].append(dict(role='assistant', content=content))
        return state

    if parse_error or (issue and start and not public) or wrong_unit:
        prompt = previous['clarification']['prompt'] if wrong_unit else (parse_error or str(issue))
        return reply(prompt, pending, prompt, preserve=active)
    if region and not public:
        name = next(row['name'] for row in regions if row['code'] == region)
        if quote := next((word for word in reversed(name.split()) if word in text), None):
            parsed['region_name'] = dict(key='region_name', label='검토 지역', value=name, quote=quote)
    fields = {**({} if changed else old), **{key: item['value'] for key, item in parsed.items()}}
    if region and not public:
        fields.update(region=region, region_name=name)
    fields.setdefault('mode', 'material')
    try:
        selected = select(text, list(parsed.values()),
                          '세탁소의 기준·대안 용제 사용과 구매, 잠재 방출·회수, 장비별 보조와 위탁 처리비를 구분합니다.',
                          config) if config is not None and parsed else []
        calculate(fields)
    except (ProviderError, ValueError) as exc:
        changed_keys = [key for key in parsed if key in SPECS]
        field = changed_keys[0] if len(changed_keys) == 1 else pending
        if isinstance(exc, ProviderError):
            state['interpreter'] = 'llm_rejected'
            state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=exc.code,
                                       read_only=True, applied_fields={})
            prompt = 'AI가 이번 조건을 확인하지 못했습니다. 항목과 단위를 다시 알려주세요.'
        else:
            prompt = str(exc)
        return reply(prompt, field, prompt, preserve=active)

    archive_result(snapshot)
    state.update(fields=fields, history=snapshot['history'])
    if selected:
        values = {row['key']: row['value'] for row in selected}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
                                   proposals=[dict(key=row['key'], value=row['value'], quote=row['quote'], status='accepted',
                                                   reason='원문의 입력과 단위 확인') for row in selected])
    field, prompt = _next(fields)
    result = build(fields, state['question'], prompt)
    pieces = []
    if start or 'mode' in parsed or not result['metrics']:
        pieces.append(GUIDANCE[fields['mode']])
    if result['metrics']:
        state['result'] = result
        pieces.append(result['summary'])
    if prompt:
        pieces.append(prompt)
    return reply('\n\n'.join(pieces), field, prompt)
