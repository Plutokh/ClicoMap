"""Keep opening, comparison and revisions in one annual cleanup-solvent process."""

from copy import deepcopy
import re

from clicomap.planning.solvent_balance import SIDES, compare, merge
from clicomap.reporting.solvent_balance import KIND, build

from .conversation_state import archive_result, result_revision
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .solvent_balance_intake import BARE_VALUE, FOLLOWUP, OTHER_SCOPE, REPLAY, TOPIC, extract, label, numeric_reply
from .source_selection import select


_NEW = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책|공장|지역)')
_REFERENCE = re.compile(r'(?:공개\s*(?:자료|근거|참고)|참고값|기본값|대용값).{0,30}(?:쓸|써|사용|적용|채울|가능|있)',re.I)


def _next_question(fields, rows):
    def ask(side, field, options=''):
        key = f'{side}_{field}'
        name, unit = label(key)
        return key, f'{name}({unit})을 알려주세요.' + (f' {options}' if options else '')

    for side, name in SIDES.items():
        row = rows[side]
        values = row['inputs']
        if row['fresh'] is None:
            for known, needed in (('fresh_kg','fresh_pct'), ('fresh_pct','fresh_kg'),
                                  ('fresh_l','fresh_g_l'), ('fresh_g_l','fresh_l'), ('per_job_g','jobs')):
                if known in values:
                    return ask(side, needed)
            if fields.get('activity_requested') or 'jobs' in values:
                field = 'per_job_g' if 'jobs' in values else 'jobs'
                return ask(side, field, '건당 신규 VOC(g/건)과 연간 세척 건수를 함께 알려주셔도 됩니다.')
            return ask(side, 'fresh_voc', '연간 구매량과 VOC 함량으로도 계산할 수 있습니다.')
        if fields.get('activity_requested') and 'jobs' in values and 'per_job_g' not in values:
            return ask(side, 'per_job_g', '건당 값을 주시면 방금 입력한 작업량 기준으로 다시 계산합니다.')
        if row['stock'] is None:
            if 'opening' in values:
                return ask(side, 'closing')
            if 'closing' in values:
                return ask(side, 'opening')
            return f'{side}_stock_same', f'{name}의 기초·기말 VOC 재고(kg)를 알려주세요. 변화가 없다면 재고 동일로 확인할 수 있습니다.'
        if row['waste_kg'] is None:
            return ask(side, 'waste_kg', '가능하면 폐용제 VOC 질량분율(%) 또는 별도로 잰 VOC 질량도 알려주세요.')
        if row['waste_voc'] is None:
            return ask(side, 'waste_pct', '폐용제 중 VOC를 따로 계량했다면 그 질량(kg/년)을 알려주셔도 됩니다.')
        if row['other'] is None:
            return ask(side, 'other_voc', '해당하는 반출·제거가 없으면 0으로 기록할 수 있습니다.')
        if fields.get('reuse_requested') and row['reuse_kg'] is None:
            return ask(side, 'reuse_kg')
    return None, None


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route') == KIND and not _NEW.search(text)
    start = bool(TOPIC.search(text) and FOLLOWUP.search(text))
    if not start and (not active or OTHER_SCOPE.search(text)):
        return None
    if active and not start:
        from .coating_oxidizer_intake import COATING, OXIDIZER

        if COATING.search(text) and OXIDIZER.search(text):
            return None
    region, issue = resolve(text, regions)
    pending = (previous.get('clarification') or {}).get('field') if active else None
    short_reply = numeric_reply(text, pending)
    check_unit = pending and BARE_VALUE.fullmatch(text) and not short_reply
    reference_question = _REFERENCE.search(text)
    if not (start or FOLLOWUP.search(text) or short_reply or active and (text==REPLAY or issue or check_unit or reference_question)
            or region and is_region_reply(text, region, regions)):
        return None
    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    old = saved.get('fields', {}) if active else {}
    changed_site = bool(region and old.get('region') and region != old['region'])
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'], fields=deepcopy(old),
                 question=((saved['question']+'\n' if old and not changed_site else '')+text)[-4000:],
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def reply(message, prompt=None, *, field=None, preserve=False):
        if preserve and active and saved.get('result'):
            state.update(result=saved['result'], result_revision=result_revision(saved), question=saved['question'], view_request='대화')
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=[], reason='개방형과 밀폐형을 각각 같은 1년 공정 경계로 맞춥니다.')
            state['view_request'] = '대화'
            if field:
                state['clarification']['field'] = field
        state['messages'].append(dict(role='assistant', content=message))
        return state

    if issue:
        return reply(str(issue), str(issue), preserve=True)
    if check_unit:
        prompt = (previous.get('clarification') or {}).get('prompt')
        return reply('현재 확인하고 있는 항목의 단위와 값이 맞는지 확인해 주세요. '+prompt,
                     prompt, field=pending, preserve=True)
    if reference_question:
        prompt = (previous.get('clarification') or {}).get('prompt')
        message = ('공개 산정법으로 물질수지의 항목과 계산식을 확인할 수 있습니다. '
                   '이 공정의 투입량·재고·반출량·폐용제 VOC 함량은 같은 해의 장부나 성분자료에서 확인해야 합니다.')
        return reply(message+('\n\n'+prompt if prompt else ''),prompt,field=pending,preserve=True)
    numeric_fields = []
    try:
        parsed = {} if text==REPLAY else extract(text, confirmed_field=None if changed_site else pending)
        numeric_fields = [key for key, value in parsed.items() if type(value['value']) in (float, int)]
        if region:
            place = next(row for row in regions if row['code'] == region)
            if quote := next((word for word in reversed(place['name'].split()) if word in text), None):
                parsed['region_name'] = dict(key='region_name', label='검토 지역', value=place['name'], quote=quote)
        candidate = merge({} if changed_site else old, {key: item['value'] for key,item in parsed.items()})
        if region:
            candidate.update(region=region, region_name=place['name'])
        rows, _ = compare(candidate)
        chosen = select(text, list(parsed.values()),
                        '같은 연간 세척 공정에서 기존 개방형, 대안 밀폐형과 공통 조건을 확인하세요. '
                        '신규 투입, 재고, 외부 반출, 내부 재사용은 서로 다른 항목입니다.', config) if config is not None and parsed else []
    except ProviderError as error:
        state['interpreter'] = 'llm_rejected'
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={}, read_only=True)
        preserved = ' 직전 계산을 유지했습니다.' if active and saved.get('result') else ''
        prompt = 'AI가 이번 조건을 모두 확인하지 못했습니다.'+preserved+' 적용할 항목과 단위를 다시 알려주세요.'
        return reply(prompt, prompt, field=numeric_fields[0] if len(numeric_fields)==1 else pending, preserve=True)
    except ValueError as error:
        return reply(str(error), str(error), field=numeric_fields[0] if len(numeric_fields)==1 else pending, preserve=True)

    archive_result(saved)
    state['history'] = saved['history']
    state['fields'] = candidate
    if chosen:
        values = {row['key']: row['value'] for row in chosen}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
                                   proposals=[dict(key=row['key'], value=row['value'], quote=row['quote'], status='accepted',
                                                   reason='원문에서 확인한 공정과 단위') for row in chosen])
    field, prompt = _next_question(candidate, rows)
    answer = []
    if changed_site:
        answer.append('새 지역의 세척 공정을 별도 사례로 열었습니다.')
    if parsed.get('outsourced') or parsed.get('reuse_requested'):
        answer.append('외부로 보낸 폐용제는 총량과 포함된 VOC를 나눠 확인합니다. 공정 안에서 다시 쓰는 용제는 별도로 표시합니다.')
    if parsed.get('ledger_requested'):
        answer.append('작업일지와 장부의 기간을 맞추면 대기 배출을 물질수지로 추정할 수 있습니다. 직접 측정으로 대조하려면 같은 시간대의 VOC 농도·유량과 측정 지속시간이 필요합니다. 배기구 밖으로 새는 양은 별도로 확인합니다.')
    if any(key.endswith(('_jobs', '_per_job_g')) for key in parsed) and any(row['waste_voc'] is not None for row in rows.values()):
        answer.append('작업량을 바꿀 때 재고와 반출량은 입력한 값을 유지합니다. 새 대안의 장부 조건이 다르면 이 값도 바꿀 수 있습니다.')
    result = build(candidate, state['question'], prompt)
    if result['tables']['대안별 연간 비교']:
        state['result'] = result
        if not answer or not prompt or any(row['key'] not in ('ledger_requested', 'outsourced', 'reuse_requested') for row in parsed.values()):
            answer.append('\n'.join(f'- {line}' for line in result['summary'].splitlines()))
    if not answer:
        answer.append('신규 VOC 투입과 재고 변화를 맞춘 뒤 폐용제에 남아 반출된 VOC를 빼면, 대기 배출 추정량을 비교할 수 있습니다.')
    if prompt:
        answer.append(prompt)
    return reply('\n\n'.join(answer), prompt, field=field)
