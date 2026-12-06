"""Clarify whether an ambiguous burning activity took place in a facility or a field."""
from copy import deepcopy
import re

from .conversation_state import archive_result
from .policy_navigation import guidance, open_burning
from .region_intake import resolve


ROUTE = 'waste_scope'
FACILITY = '시설에서 처리한 생활폐기물 소각'
OPEN = '논밭에서 태운 농업 부산물 노천소각'
FACILITY_TERMS = re.compile(r'생활\s*폐기물|소각장|소각\s*시설|시설\s*소각|소각로')
FIELD_TERMS = re.compile(r'영농|농업\s*부산물|농경지|논밭|과수원|노천\s*소각')
UNKNOWN = re.compile(r'모르|불명|확실하지|(?:무엇|어느|어떤)\s*(?:쪽|유형|소각)인지|(?:여부|구분).{0,5}확인')
ACTIVITY = re.compile(r'소각|태(?:운|웠|우|워)')
FIELD_POLICY = re.compile(r'파쇄|단속')


def try_respond(previous, text, resources):
    old = previous or {}
    continuing = old.get('route') == ROUTE and not re.search(r'새\s*질문|처음부터', text)
    fields = old.get('fields', {}) if continuing else {}
    facility = FACILITY_TERMS.search(text)
    field = FIELD_TERMS.search(text)
    ambiguous = facility and field and UNKNOWN.search(text) and ACTIVITY.search(text)
    excludes_field = re.search(r'(?:농업\s*부산물|노천\s*소각|논밭(?:에서\s*태운\s*(?:것|게)?)?)'
                               r'\s*(?:이|가|은|는)?\s*(?:아니라|말고|제외)', text)
    budget = re.search(r'예산|비용|집행비|사업비', text)
    method = re.search(r'태우지|피한|태운\s*양|건조\s*중량', text)
    compares_effect = re.search(r'효과|감축|저감', text) and re.search(r'비교|중\s|보다|더\s|어느|뭐가', text)
    field_comparison = not facility and open_burning(text) and FIELD_POLICY.search(text) and (
        (budget and method) or compares_effect)
    followup = continuing and (field or text == FACILITY or re.fullmatch(r'(?:시설|소각장)(?:\s*소각)?(?:이에요|입니다|이요)?[.!]?', text))
    if not (ambiguous or field_comparison or followup):
        return None
    # Explicit named-facility lookups still go through the public-record adapter.
    if not ambiguous and not field and facility and re.search(r'청주|영월|양평', text):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    region, issue = resolve(text, resources['regions'])
    if region is None and issue is None:
        region = fields.get('region')
    region_label = next((row['name'] for row in resources['regions'] if row['code'] == region), None)
    if not region_label:
        # A city can be named without choosing one of its districts.
        cities = {match[1] for row in resources['regions']
                  if (match := re.fullmatch(r'([가-힣]+?시)\s*[가-힣]+구', row['name'].partition(' ')[2]))}
        named = {city for city in cities if re.search(r'(?<![가-힣])' + re.escape(city) + r'(?=입니다|에서|의|\s|[,.?]|$)', text)}
        region_label = next(iter(named)) if len(named) == 1 else fields.get('waste_region_label') if issue is None else None
    state = new_state()
    state.update(route=ROUTE, revision=saved['revision'] + 1, history=saved['history'], question=text,
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    state['fields'].update({key: value for key, value in (('region', region), ('waste_region_label', region_label)) if value})
    place = f'{region_label}에서 ' if region_label else ''
    if ambiguous:
        question = f'{place}검토할 대상은 시설의 생활폐기물 소각인가요, 논밭의 농업 부산물 노천소각인가요?'
        answer = ('시설 처리량으로 농경지에서 태운 양을 확인할 수는 없습니다. 시설 소각은 반입·처리 실적과 굴뚝 기록부터, '
                  '노천소각은 작물별로 실제 태운 건조 중량과 날짜부터 확인합니다.\n\n' + question)
        state['clarification'] = dict(prompt=question, choices=[FACILITY, OPEN], reason='소각 유형에 따라 필요한 자료와 계산식이 달라집니다.')
    elif (field or field_comparison) and not (facility and excludes_field):
        state['fields']['waste_scope'] = 'open_burning'
        state['scope_guidance'] = guidance('농업 부산물 노천소각 방지 비용', region_known=bool(region_label))
        included = '과수원을 포함합니다. ' if '과수원' in text else ''
        answer = (f'{place}농업 부산물 노천소각을 검토합니다. {included}파쇄기 대여·단속으로 피한 노천소각량은 같은 기간에 '
                  '태웠을 것으로 확인한 기준 건조 중량에서 시행 후 실제로 태운 건조 중량을 빼서 구합니다. 대여량이나 단속 건수만으로는 감축량을 계산할 수 없습니다. '
                  '비용을 비교하려면 조치별 집행액을 같은 기간의 피한 노천소각량으로 나눕니다. '
                  '대상 작물과 기간, 기준·시행 후 소각량을 알고 계신가요?')
    else:
        state['fields']['waste_scope'] = 'facility'
        answer = f'{place}시설 소각을 검토합니다. 시설명과 조회할 연도를 알려주시면 공개된 처리량·굴뚝 관측·지출 기록을 확인하겠습니다.'
        state['clarification'] = dict(prompt=answer, choices=[], reason='시설과 연도를 맞춰 공개자료를 확인합니다.')
    state['messages'].append(dict(role='assistant', content=answer))
    return state
