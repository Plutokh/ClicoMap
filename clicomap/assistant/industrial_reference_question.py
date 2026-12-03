"""Match narrowly scoped questions about the published industrial reference."""
from copy import deepcopy
import re

from clicomap.data_access.industrial_installation import load_reference
from clicomap.reporting.industrial_installation import HOUR_BASES, KIND, NUMERIC_INPUTS, result

from .conversation_state import archive_result
from .extraction_grounding import ALIASES, NEG, NUM, find_money, number_value


FACILITIES = {
    '여과·흡착': r'여과\s*(?:[·+]|및|와)\s*흡착',
    '여과집진': r'여과\s*(?:집진|시설)',
    '흡수': r'흡수(?:\s*(?:시설|방식))?',
    '흡착': r'흡착(?:\s*(?:시설|방식))?',
    '원심력집진': r'원심력\s*(?:집진)?',
    '전기집진': r'전기\s*집진',
    '촉매반응(RCO·SCR 집계)': r'촉매\s*반응|RCO\s*[·+/]\s*SCR|SCR\s*[·+/]\s*RCO',
    '축열식 열산화(RTO)': r'\bRTO\b|축열식\s*(?:열산화|소각)',
    '세정': r'세정(?:\s*시설)?',
    '기타(여러 설비 집계)': r'기타\s*\(여러 설비 집계\)',
}
REFERENCE = r'공개\s*(?:자료|근거|실적|사례)|과거\s*설치\s*실적|한국환경연구원|\bKEI\b'
CAPEX = r'(?:총\s*설치비|설치비\s*총액)'
HOURS = r'(?:연간?\s*(?:가동\s*)?|매년\s*|가동\s*시간\s*(?:은|을|:)?\s*)('+NUM+r')\s*시간'
YEARS = r'(?<![\d,.])('+NUM+r')\s*년(?!\s*[\d월~])'
CONDITION = re.compile(r'재원|시행일|보조금\s*비율|최소\s*\d|\d\s*(?:원|톤|t|kg|시간|년)\s*(?:이상|이하|초과|미만)|달성|최적|병행|운영비|유지비|연차별\s*예산|지원금\s*한도|가동률|월별\s*가동')
SPECIES = {**ALIASES, 'THC': r'\bTHC\b|총\s*탄화수소', 'CO2': r'\bCO2\b|이산화탄소', 'O3': r'\bO3\b|오존'}


def _facilities(text):
    found = []
    remaining = text
    for name, pattern in FACILITIES.items():
        match = re.search(pattern, remaining, re.I)
        if match:
            if not re.match(NEG, remaining[match.end():]):
                found.append(name)
            remaining = remaining[:match.start()]+' '+remaining[match.end():]
    return found


def _values(text, pattern):
    values = []
    for match in re.finditer(pattern, text):
        if not re.match(NEG, text[match.end():]):
            values.append(number_value(match[1]))
    return values


def try_respond(previous, text, *, config=None):
    facilities = _facilities(text)
    active = (previous or {}).get('route') == KIND
    industry = re.search(r'방지\s*시설|사업장|공장|집진|활성탄|\bRTO\b|\bSCR\b|\bRCO\b', text, re.I)
    initial = bool(re.search(REFERENCE, text, re.I) and industry)
    continuation = active and bool(facilities or re.search(CAPEX+r'|설치비|가동\s*시간|연\s*[\d,]+\s*시간|평가\s*기간|보고서\s*가정|보조금|지원금|\d\s*년(?:으로|간|동안)|'+'|'.join(SPECIES.values()), text, re.I))
    fresh = bool(re.search(r'새\s*질문|처음부터', text))
    if not (initial or continuation and not fresh):
        return None
    if re.search(r'차량|보일러|항만|가동\s*제한|지역\s*농도|건강\s*편익|함께\s*최적화', text):
        return None

    from .conversation import new_state
    saved = deepcopy(previous or new_state())
    archive_result(saved)
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'],
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    state['question'] = (saved['question']+'\n추가 조건 '+text)[-4000:] if active and not fresh else text
    fields = deepcopy(saved['fields']) if active and not fresh else {}
    fields.pop('input_transformations', None)
    state['fields'] = fields

    def say(message, *, choices=None):
        if choices is not None:
            state['clarification'] = dict(prompt=message, choices=choices, reason='공개 사업의 비용·효과 범위와 입력 조건을 확인합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    if CONDITION.search(text) or len(facilities) > 1:
        return say('공개 자료에서는 설비 한 종류씩 총설치비와 가동조건에 따른 감축 규모를 비교할 수 있습니다. 여러 사업의 예산 배분이나 유지관리비를 검토하려면 사업별 설치 일정·운영비·효과를 확인해야 합니다.', choices=[])
    if re.search(r'(?:현장\s*)?실측(?:값|자료)?만|추정(?:치|값)?\s*빼고|가정\s*없이', text):
        return say('공개 기록에는 실제 설치비와 배출구의 전후 농도를 바탕으로 한 감축량 추정이 있습니다. 같은 사업장의 실측 감축량을 확인하려면 전후 배출구 농도, 유량과 가동시간 기록이 필요합니다. 설치비 실적과 보고서 추정치를 함께 볼 수 있습니다.', choices=[])
    if re.search(r'\d{1,3}\s*[-~∼–]\s*\d{1,3}\s*년|\d[\d,]*\s*[-~∼–]\s*\d[\d,]*\s*시간', text):
        return say('이번 계산에 적용할 연간 가동시간과 평가기간을 각각 하나씩 알려주세요.', choices=[])
    if re.search(r'(?<![A-Za-z])(?:SCR|RCO)(?![A-Za-z])', text, re.I) and not facilities:
        return say('이 보고서는 SCR과 RCO를 촉매반응 설비로 묶어 공개했습니다. 두 기술을 합친 참고값을 볼까요?', choices=['촉매반응(RCO·SCR 집계)'])
    if facilities:
        fields['facility'] = facilities[0]
    mentions = {name: list(re.finditer(pattern, text, re.I)) for name, pattern in SPECIES.items()}
    species = [name for name, matches in mentions.items() if any(not re.match(NEG, text[m.end():]) for m in matches)]
    if species:
        fields['species'] = species
    elif any(mentions.values()):
        return say('어느 물질의 비용과 감축 근거를 확인할까요?', choices=[])
    from .industrial_reference_intake import candidates, interpret, apply
    from .provider import ProviderError

    try:
        source = candidates(text, fields)
        extraction = interpret(text, source, fields, config) if config is not None and source else None
        if config is not None and source and extraction is None:
            state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates={}, applied_fields={}, proposals=[])
            return say('이번에 바꿀 총설치비·연간 가동시간·평가기간을 다시 확인해 주세요. 이전 조건은 유지했습니다.', choices=[])
    except ProviderError as error:
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code,
                                   ai_updates={}, applied_fields={}, proposals=[])
        return say(str(error)+' 입력 변경을 확인한 뒤 계산하겠습니다. 이전 조건은 유지했습니다.', choices=[])
    except ValueError as error:
        return say(str(error), choices=[])
    if extraction is not None:
        state['extraction'] = extraction
    proposed = {row['key']: row['value'] for row in source}
    hours = [proposed['hours_per_year']] if 'hours_per_year' in proposed else []
    horizons = [proposed['requested_years']] if 'requested_years' in proposed else []
    cost = proposed.get('installation_krw')
    no_report_hours = re.search(r'(?:보고서\s*가정|공개\s*가동\s*가정).{0,16}(?:말고|제외|사용하지|빼)', text)
    if no_report_hours and fields.get('hours_basis') == HOUR_BASES[1]:
        fields.pop('hours_per_year', None)
        fields.pop('hours_basis', None)
    reported_hours = not no_report_hours and bool(re.search(r'보고서\s*가정|공개\s*가동\s*가정', text))
    if active and re.search(r'바[꿔꾸]|줄[여이]|늘[려리]|수정|변경', text):
        if re.search(r'설치비', text) and cost is None and not re.search(r'그대로|유지', text):
            return say('새 총설치비를 원 단위와 함께 알려주세요. 공공지원금과 자부담을 합한 금액입니다.', choices=[])
        if re.search(r'가동\s*시간', text) and not (hours or reported_hours):
            return say('새 연간 가동시간을 알려주세요. 예를 들어 연 1,200시간입니다.', choices=['보고서 가정 사용'])
        if re.search(r'평가\s*기간', text) and not horizons:
            return say('바꿀 평가기간을 가동 후 몇 년으로 볼까요?', choices=[])
    fields.update(apply(fields, source, extraction))
    if not hours and reported_hours:
        case = load_reference()
        fields.update(hours_per_year=case['assumed_days_per_year']*case['assumed_hours_per_day'], hours_basis=HOUR_BASES[1])
    if not fields.get('facility'):
        return say('어느 방지시설의 비용과 효과를 볼까요? 예를 들어 여과집진, 흡수시설, 활성탄 흡착, 전기집진, RTO를 선택할 수 있습니다.',
                   choices=['여과집진', '흡수', '흡착', '전기집진'])
    if re.search(r'지원금|보조금|예산|총\s*설치비\s*[\d]', text) and cost is None:
        fields.pop('installation_krw', None)
        return say('이번 자료는 공공지원금과 민간 자부담을 합한 설치비 기준입니다. 참고 계산에 쓸 총설치비를 원 단위와 함께 알려주세요.', choices=[])
    if set(fields) & set(NUMERIC_INPUTS):
        for key, prompt, choices in (
                ('installation_krw', '공공지원과 자부담을 합친 총설치비를 알려주세요. 예를 들어 총설치비 10억 원입니다.', []),
                ('hours_per_year', '연간 가동시간은 몇 시간으로 볼까요? 보고서 가정은 연 1,976시간입니다.', ['보고서 가정 사용']),
                ('requested_years', '가동 시작 후 몇 년을 평가할까요? 예를 들어 5년 동안입니다.', [])):
            if key not in fields:
                return say(prompt, choices=choices)
    state['result'] = result(fields, state['question'])
    return say(state['result']['summary'])
