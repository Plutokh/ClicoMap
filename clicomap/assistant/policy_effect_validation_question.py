"""Select historical validation evidence from an explicit comparison request."""

import re

from clicomap.reporting.policy_effect_validation import CASE_NAMES, KIND, build
from clicomap.data_access import boryeong_shutdown, samcheonpo_shutdown

from .conversation_state import archive_result


SUBJECTS = {
    'seoul-rotation': r'(?:서울.*(?:차량\s*)?2\s*부제|2018.*(?:차량\s*)?2\s*부제)',
    'daejeon-cleaning': r'(?:대전|유성구|도안대로).*(?:청소|분진\s*흡입)|도로\s*청소.*(?:대전|유성구)',
    'buyeo-recharge': r'부여.*(?:액비\s*순환|양돈장|돈사)|(?:액비\s*순환|양돈장).*부여',
    boryeong_shutdown.CASE_ID: r'(?:보령|대천2동).*(?:가동\s*(?:중단|중지|정지)|셧다운)|(?:가동\s*(?:중단|중지|정지)|셧다운).*보령',
    samcheonpo_shutdown.CASE_ID: r'삼천포.*(?:가동\s*(?:중단|중지|정지)|셧다운)|(?:가동\s*(?:중단|중지|정지)|셧다운).*삼천포',
}
YEARS = {'seoul-rotation': {2018}, 'daejeon-cleaning': {2022}, 'buyeo-recharge': {2017, 2018},
         boryeong_shutdown.CASE_ID: {2018}, samcheonpo_shutdown.CASE_ID: {2018}}
COAL = {boryeong_shutdown.CASE_ID: boryeong_shutdown.TITLE, samcheonpo_shutdown.CASE_ID: samcheonpo_shutdown.TITLE}
CATALOG = re.compile(r'실제\s*(?:시행|정책)\s*사례.{0,14}(?:정책\s*)?효과\s*검증|정책\s*효과\s*검증\s*사례')
REVIEW = re.compile(r'검증|미\s*적용|(?:모의|추정|모델).{0,32}(?:실측|관측)|(?:실측|관측).{0,32}(?:모의|추정|모델)')
FUTURE = re.compile(r'예산|사업비|설치비|건강\s*편익|앞으로|내년|한다면|시행하면|적용하면|가정\s*변경')


def try_respond(previous, text):
    old = previous or {}
    matches = [key for key, pattern in SUBJECTS.items() if re.search(pattern, text)]
    active = old.get('route') == KIND
    current_case = (old.get('fields') or {}).get('validation_case')
    if (samcheonpo_shutdown.CASE_ID not in matches and re.search(r'(?<!\d)2018(?!\d)', text)
            and '삼천포' in text and re.search(r'월별\s*발전량|일별\s*가동|굴뚝\s*배출', text)):
        matches.append(samcheonpo_shutdown.CASE_ID)
    if active and current_case in COAL and not matches and re.search(r'삼천포.*(?:비교|검증|풍향)', text):
        matches = [samcheonpo_shutdown.CASE_ID]
    historic_coal = (any(key in COAL for key in matches) and re.search(r'2018|실제|당시', text)
                     and re.search(r'효과|영향|위약|풍향|발전량|오차', text))
    entry = CATALOG.search(text) or matches and (REVIEW.search(text) or active or historic_coal)
    if not entry or FUTURE.search(text):
        return None
    years = {int(year) for year in re.findall(r'(?<!\d)20\d{2}(?!\d)', text)}
    if years and (not matches or not years <= set.union(*(YEARS[case] for case in matches))):
        return None
    selected = matches[0] if len(matches) == 1 else (
        samcheonpo_shutdown.CASE_ID if set(matches) == COAL.keys() else None)

    from .conversation import new_state

    saved = dict(old or new_state())
    archive_result(saved)
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'], question=text,
                 fields={'validation_case': selected}, messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    try:
        state['result'] = build(text, selected)
    except (OSError, KeyError, TypeError, ValueError):
        title = COAL.get(selected, CASE_NAMES.get(selected, '실제 시행 사례'))
        message = f'{title}의 보존 자료와 비교 기준을 확인할 수 없습니다. 해당 사례의 결과를 표시하지 않았습니다.'
    else:
        message = state['result']['summary']
        state['view_request'] = '결과'
    state['messages'].append(dict(role='assistant', content=message))
    return state
