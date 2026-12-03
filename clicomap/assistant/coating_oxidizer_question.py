"""Keep the coating, schedule and fuel questions attached to one process scope."""

from copy import deepcopy
import re

from clicomap.planning.coating_references import DESTRUCTION, REFERENCES, RELEASE, applied, resolved
from clicomap.planning.coating_oxidizer import FUEL_SPECIES, MATERIAL_INPUTS, OXIDIZER_INPUTS, generation, validate
from clicomap.reporting.coating_oxidizer import KIND, build

from .coating_oxidizer_intake import BOUNDARY, COATING, GAS_WORD, LABELS, OXIDIZER, REPLAY, extract, numeric_reply
from .conversation_state import archive_result, result_revision
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


_NEW_TOPIC = re.compile(r'새\s*질문|처음부터|다른\s*(?:공장|정책|지역)')
_FOLLOWUP = re.compile(r'함유량|함량|사용량|VOC|포집|산화|가동률|방지장치|저감률|생산량|생산\s*비중|원단위|제품\s*당|개월|먼저|계량|대표성|함께', re.I)
_OBSERVED_ONLY = re.compile(r'가정\s*없이|실측(?:\s*자료)?\s*만|실제\s*측정값만')
_REFERENCE_QUERY = re.compile(r'(?:참고값|대용값|공개\s*(?:기술\s*)?자료|문헌\s*(?:값|자료))')
_INCOMPATIBLE_RELEASE = re.compile(r'(?:회수|잔류)(?:가|이|는|를)?\s*(?:있|포함|반영|함|합니다|됩니다|돼요)|부피\s*기준(?:이|은)?\s*다르')
_INCOMPATIBLE_DEVICE = re.compile(r'촉매\s*(?:식|산화)|활성탄|(?<![A-Za-z])RTO(?![A-Za-z])|(?<!비)할로겐\s*(?:계|VOC)|직화.{0,8}(?:말고|아닌)|저농도|2[, ]?000\s*ppm(?:\(v\))?\s*미만', re.I)
_COMPATIBLE_RELEASE = re.compile(r'(?:회수|잔류)(?:가|이|는|를)?\s*없')
_COMPATIBLE_DEVICE = re.compile(r'(?:장치|설비)(?:는|를|가)?\s*(?:비할로겐\s*VOC\s*)?직화\s*열\s*산화')
_DEVICE_CHANGE = re.compile(r'바꾸|바꿀|바꿔|변경|전환|교체')
_COATING_CHANGE = re.compile(r'수성\s*도료|저(?:VOC|휘발성)\s*도료|(?:전환|대안|신규|바꾼)\s*도료|도료.{0,10}(?:전환|교체|바꾸)', re.I)
_INSTALLATION = re.compile(r'산화\s*(?:장치|설비)(?:만|를|을)?\s*(?:달|설치|도입|신설)|\bRTO\s*(?:설치|도입)', re.I)
_SCOPE = {'release_reference': (_INCOMPATIBLE_RELEASE, _COMPATIBLE_RELEASE),
          'destruction_reference': (_INCOMPATIBLE_DEVICE, _COMPATIBLE_DEVICE)}


def _next_question(fields):
    only = fields.get('oxidizer_only')
    fuel_arm = 'oxidizer_only' if only else 'both'
    gas_key = 'oxidizer_only_gas_y' if only else 'both_oxidizer_gas_y'
    if only and fields.get('fuel_requested') and gas_key not in fields:
        return gas_key, '같은 공장 범위에서 새 장치의 보조가스 계량값을 m³/월 또는 m³/년으로 알려주세요.'
    if (fields.get('phase_requested') or 'phase_output_share_pct' in fields) and 'phase_months' not in fields:
        return 'phase_months', '첫해에 도료만 먼저 적용하는 기간은 몇 개월인가요?'
    for side, label in (('base', '기존'),) if only else (('base', '기존'), ('coating', '전환')):
        if generation(fields, side) is None:
            missing = [side+'_'+key for key in MATERIAL_INPUTS if side+'_'+key not in fields]
            if len(missing) < len(MATERIAL_INPUTS):
                key = missing[0]
                name, unit = LABELS[key]
                return key, f'{name}({unit})을 알려주세요.'
            return side+'_generated_kg_y', f'{label} 도료의 연간 방지 전 VOC(kg/년)를 알려주세요. 연간 도료 사용량·함유량·공기배출분율로도 계산할 수 있습니다.'
    if 'baseline_control_pct' not in fields:
        return 'baseline_control_pct', '기존 공정 전체 저감률(%)을 알려주세요. 기존 방지장치가 없다면 그 사실을 알려주세요.'
    if missing := [key for key in OXIDIZER_INPUTS if key not in fields]:
        return missing[0] if len(missing)==1 else None, '신설 장치에서 확인할 값은 '+', '.join(LABELS[k][0]+'(%)' for k in missing)+'입니다.'
    if fields.get('intensity_requested') and 'reference_units' not in fields:
        return 'reference_units', '제품당 VOC 계산에 쓸 기준 연간 생산량(개)을 알려주세요.'
    if fields.get('fuel_requested'):
        if gas_key not in fields:
            return gas_key, '동시 도입 시 산화장치 보조가스(m³/월 또는 m³/년)를 알려주세요.'
        if not any('oxidizer_'+name+'_g_m3' in fields for name in FUEL_SPECIES):
            return None, '보조연료 배출에서 비교할 물질과 산화장치의 해당 배출계수(g/m³)를 알려주세요.'
        dryer_gas = fuel_arm+'_dryer_gas_y'
        if fields.get('dryer_separate') or dryer_gas in fields or 'base_dryer_gas_y' in fields:
            if missing := [key for key in ('base_dryer_gas_y', dryer_gas) if key not in fields]:
                return missing[0] if len(missing)==1 else None, '건조 가스의 변화까지 보려면 '+ '와 '.join(LABELS[k][0] for k in missing)+'를 같은 기간 기준으로 알려주세요.'
            if missing := ['dryer_'+name+'_g_m3' for name in FUEL_SPECIES if 'oxidizer_'+name+'_g_m3' in fields and 'dryer_'+name+'_g_m3' not in fields]:
                return missing[0] if len(missing)==1 else None, '연료 배출 순변화에 쓸 '+', '.join(LABELS[k][0]+'(g/m³)' for k in missing)+'를 알려주세요.'
    return None, None


def _out_of_scope(key, source_text):
    incompatible, correction = _SCOPE[key]
    last_exclusion = max((match.start() for match in incompatible.finditer(source_text)), default=-1)
    last_correction = max((match.start() for match in correction.finditer(source_text)), default=-1)
    return last_exclusion > last_correction


def _reference_choices(fields, source_text):
    implied = applied({**fields, **dict.fromkeys(REFERENCES, True)})
    missing = set(implied.values())
    return [ref.command for key, ref in REFERENCES.items() if ref in missing and not fields.get(key)
            and not _out_of_scope(key, source_text)]


def try_respond(previous, text, regions, *, config=None):
    """Only a verified new value can enter the result or the next confirmation."""
    previous = previous or {}
    active = previous.get('route') == KIND and not _NEW_TOPIC.search(text)
    start = bool(COATING.search(text) and OXIDIZER.search(text))
    if not (start or active):
        return None
    region, issue = resolve(text, regions)
    place_reply = region and is_region_reply(text, region, regions)
    ask_reference = _REFERENCE_QUERY.search(text)
    pending = (previous.get('clarification') or {}).get('field') if active else None
    short_reply = numeric_reply(text, pending)
    if not (start or place_reply or _FOLLOWUP.search(text) or GAS_WORD.search(text) or BOUNDARY.search(text)
            or short_reply or active and text.startswith(REPLAY) or _OBSERVED_ONLY.search(text) or ask_reference or _INCOMPATIBLE_RELEASE.search(text)
            or _INCOMPATIBLE_DEVICE.search(text) or _COMPATIBLE_RELEASE.search(text) or _COMPATIBLE_DEVICE.search(text)):
        return None
    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    retained = deepcopy(saved.get('fields', {})) if active else {}
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'], fields=retained,
                 question=((saved['question']+'\n' if retained else '')+text)[-4000:],
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def reply(message, required=None, choices=(), *, field=None, preserve=False):
        if preserve and active and saved.get('result'):
            state.update(result=saved['result'],result_revision=result_revision(saved),view_request='대화')
            state['question'] = saved['question']
        if required:
            state['clarification'] = dict(prompt=required, choices=list(choices), reason='같은 생산·계량 경계에서 확인한 조건으로 비교합니다.')
            if field:
                state['clarification']['field'] = field
            if choices:
                state['view_request'] = '대화'
        state['messages'].append(dict(role='assistant', content=message))
        return state

    if issue:
        return reply(str(issue), str(issue), preserve=True)
    changed_site = region and retained.get('region') and region != retained['region']
    base = {} if changed_site else retained
    if _OBSERVED_ONLY.search(text):
        prompt = ('실측 비교에는 기준·대안별 같은 생산 기간의 입·출구 농도와 유량, 전체 공정의 포집 경계, '
                  '건조·산화장치 연료 계량 기록이 필요합니다. 사용하실 기록의 범위와 기간을 알려주세요.')
        return reply(prompt, prompt, preserve=True)

    accepted_reference = next((key for key, ref in REFERENCES.items() if ref.command == text.strip().rstrip('.!')), None)
    numeric_fields=[]
    try:
        parsed = ({} if accepted_reference else
                  extract(text, phase_context=active and (base.get('phase_requested') or 'phase_months' in base),
                          confirmed_field=pending))
        if accepted_reference:
            parsed[accepted_reference] = dict(key=accepted_reference, label='조건부 공개 참고값 사용',
                                              value=True, quote=REFERENCES[accepted_reference].command)
        numeric_fields=[key for key,item in parsed.items() if type(item['value']) in (int,float)]
        if region:
            place = next(row for row in regions if row['code'] == region)
            quote = next((word for word in reversed(place['name'].split()) if word in text), None)
            if quote:
                parsed['region_name'] = dict(key='region_name', label='검토 지역', value=place['name'], quote=quote)
        candidate = {**base, **{key: item['value'] for key, item in parsed.items()}}
        withdrawn = []
        if ('phase_months' in parsed and 'phase_output_share_pct' not in parsed and 'phase_output_share_pct' in base
                and candidate['phase_months']!=base.get('phase_months')):
            candidate.pop('phase_output_share_pct')
            withdrawn.append('이전 기간의 생산 비중')
        used_context = state['question']
        for key in REFERENCES:
            if _out_of_scope(key, used_context) and candidate.pop(key, None):
                if key == accepted_reference:
                    prompt = '앞서 확인한 공정 조건에 이 공개 참고값을 적용하기 어렵습니다. 해당 공정에 맞는 수치나 자료를 알려주세요.'
                    return reply(prompt, prompt, preserve=True)
                withdrawn.append(REFERENCES[key].title)
        if 'destruction_pct' in parsed:
            candidate.pop('destruction_reference', None)
        elif _DEVICE_CHANGE.search(text) and (_INCOMPATIBLE_DEVICE.search(text) or _COMPATIBLE_DEVICE.search(text)):
            if candidate.pop('destruction_pct', None) is not None:
                withdrawn.append('이전 장치의 산화효율')
        if region:
            candidate.update(region=region, region_name=place['name'])
        if start and not active and _INSTALLATION.search(text) and not _COATING_CHANGE.search(text) and not candidate.get('phase_requested'):
            candidate['oxidizer_only'] = True
        elif candidate.get('oxidizer_only') and (_COATING_CHANGE.search(text) or candidate.get('phase_requested')):
            candidate.pop('oxidizer_only')
        for side in ('base','coating'):
            direct = side+'_generated_kg_y'
            material = {side+'_'+key for key in MATERIAL_INPUTS}
            if direct in parsed and not material.intersection(parsed):
                for key in material:
                    candidate.pop(key, None)
            elif material.intersection(parsed) and direct not in parsed:
                candidate.pop(direct, None)
        validate(candidate)
        chosen = select(text, list(parsed.values()),
                        '도장 공정의 기준·전환 도료, 연간량, 방지 성능, 도입 순서와 공정별 가스를 확인하세요. '
                        '건조 공정과 새 산화장치의 보조연료는 별개입니다. 확인 가능한 이번 입력 ID를 모두 사용하세요.',
                        config) if config is not None and parsed else []
    except ProviderError as error:
        state['interpreter'] = 'llm_rejected'
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code,
                                   ai_updates={}, applied_fields={}, read_only=True)
        if region and not active:
            # Location is a deterministic catalogue match, independent of the provider reply.
            state['fields'].update(region=region, region_name=place['name'])
            state['extraction']['local_updates'] = dict(region=region, region_name=place['name'])
        if not active and candidate.get('oxidizer_only'):
            state['fields']['oxidizer_only'] = True
        prompt = 'AI가 이번 공정 조건을 모두 확인하지 못했습니다. 확인된 기존 값은 유지했습니다. 변경할 조건을 다시 알려주세요.'
        return reply(prompt, prompt, field=numeric_fields[0] if len(numeric_fields)==1 else None,preserve=True)
    except ValueError as error:
        field=getattr(error,'field',None) or (numeric_fields[0] if len(numeric_fields)==1 else None)
        return reply(str(error), str(error), field=field, preserve=True)

    archive_result(saved)
    state['history'] = saved['history']
    state['fields'] = candidate
    if chosen:
        values = {item['key']: item['value'] for item in chosen}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
                                  proposals=[dict(key=item['key'], value=item['value'], quote=item['quote'], status='accepted',
                                                  reason='원문에서 확인한 공정과 단위') for item in chosen])
    scope_only=parsed.get('scope_requested') and not base and not (set(candidate)-{'region','region_name','scope_requested','coverage_pct'})
    field, prompt = (None,None) if scope_only else _next_question(resolved(candidate))
    prefix = []
    if withdrawn:
        prefix.append('바뀐 공정에 적용하기 어려운 값을 해제했습니다. '+', '.join(withdrawn)+'.')
    if ask_reference and not accepted_reference:
        hint = ('도료 방지 전 전량 방출(100%)과 비할로겐 직화 열산화장치의 설계 효율(98%)을 조건에 맞을 때 쓸 수 있습니다. '
                '열산화는 약 870°C·0.75초·적절한 혼합을 전제로 하며 유입 VOC가 약 2,000ppm(v) 미만이면 이 값을 적용하지 않습니다. '
                '현장의 포집률·생산 중 가동률·연료 사용량은 따로 확인합니다.')
        prefix.append(hint)
    if changed_site:
        prefix.append('새 지역의 공장은 별도 사례로 열었습니다.')
    if parsed.get('scope_requested'):
        prefix.append('성분자료가 있는 도료의 결과는 그 자료 범위에 적용됩니다. 공장 전체를 평가하려면 누락된 도료의 사용량·함유량·공기배출분율도 확인해 주세요.')
    if parsed.get('dryer_separate'):
        prefix.append('건조 가스는 신설 산화장치 보조가스와 구분합니다. 열회수가 건조 가스에 이미 반영됐으면 같은 절감을 다시 더하지 않습니다.')
    if parsed.get('phase_requested') and 'phase_months' not in candidate:
        prefix.append('동시 도입은 12개월 동안 두 조치를 적용하고, 순차 도입은 연초 도료만 바꾼 기간과 두 조치 적용 기간의 VOC를 합칩니다.')
    if candidate.get('oxidizer_only'):
        prefix.append('기존 도료를 사용하는 공정에 산화장치를 설치하는 경우를 비교합니다. 도장 VOC와 별도로 보조가스 연소에서 생기는 NOx·CO 등을 확인합니다.')
    result = build(candidate, state['question'])
    work = result['document']['rows']
    if result['metrics'] or any(row['oxidizer_gas_m3'] is not None for row in work if row['key'] in ('both','oxidizer','phased')):
        state['result'] = result
        prefix.append(result['summary'])
    elif not candidate.get('oxidizer_only'):
        prefix.append('도료 전환으로 달라진 방지 전 VOC에 포집률·산화효율·가동률을 순서대로 적용해 대안별 첫해 배출을 계산합니다.')
    return reply('\n\n'.join([*prefix, *([prompt] if prompt else [])]), prompt,
                 _reference_choices(candidate, state['question']) if (ask_reference or accepted_reference) else [], field=field)
