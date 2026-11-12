"""Route named, historical incinerator questions to the published records."""
from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.incinerator_reference import CASES, DEFAULT_YEARS, KIND, build

from .conversation_state import archive_result
from . import incinerator_daily_conditions as daily_conditions


SITE = re.compile(r'(?<![가-힣])(영월|양평|청주)(?=군|읍|시|권|에|은|의|도|(?:과|와)(?:\s|$)|\s|[·,.?]|$)')
SUBJECT = re.compile(r'소각|폐기물\s*처리|여과집진|여과포')
YEAR = re.compile(r'(?<!\d)((?:19|20)\d{2})\s*년')
RANGE = re.compile(r'(?<!\d)((?:19|20)\d{2})\s*(?:년\s*)?(?:부터|[~∼–—-])\s*((?:19|20)\d{2})\s*년')
HYPOTHETICAL = re.compile(
    r'내년|미래|예측|시나리오|최적화|실시간|신규\s*(?:사업|설치|투자)|'
    r'(?:설치|교체|중단|적용|줄이|늘리)\s*(?:하?면|했을\s*때|할\s*경우)|예산\s*(?:한도|[0-9])'
)
OTHER_POLICY = re.compile(r'차량\s*(?:교체|운행)|전기버스|보일러|육상전력|항만')
RELATIVE_YEAR = {'올해': 0, '작년': -1, '재작년': -2}
FOLLOW_UP = re.compile(r'^\s*(?:그럼\s*|그렇다면\s*)?(?:(?:19|20)\d{2}\s*년|올해|작년|재작년|(?:영월|양평|청주)(?:군|시)?(?:은|도|의|\s))')
RECORD_FOCUS = (
    ('contracts', r'계약금|설치와\s*정비|(?:교체|설치).{0,14}(?:지급|공사비)'),
    ('operating', r'공사비\s*말고|지급된\s*운영비|운영비만|운영비.{0,5}결산|결산.{0,5}운영비'),
    ('observations', r'자료에\s*있는\s*날짜|정비\s*전후라고\s*가정하지\s*말고'),
    ('sources', r'자료를\s*받은\s*날짜|공표\s*대상\s*연도|원자료.{0,8}표에서'),
)
DIFFERENT_PLACE = re.compile(r'(?:서울|부산|울산|광주|인천|제주|대구|대전|세종|수원|용인|강릉|충주|포항)(?:시|에서|의|\s)')


def try_respond(previous, text, today):
    from .policy_navigation import open_burning

    if open_burning(text):
        return None
    sites = list(dict.fromkeys(SITE.findall(text)))
    continuing = (previous or {}).get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    historical = bool(sites and SUBJECT.search(text))
    prior_fields = previous['fields'] if continuing else {}
    daily_followup = '청주' in (sites or prior_fields.get('sites', ())) and daily_conditions.FOLLOW_UP.search(text)
    focus = next((kind for kind, pattern in RECORD_FOCUS if re.search(pattern, text)), None)
    if ((sites or prior_fields.get('sites', ())) == ['양평']
            and re.search(r'월별|월\s*단위|달별|결측', text)
            and re.search(r'질소\s*산화물|NOx|굴뚝|배출구', text, re.I)
            and ('질소' in text or re.search(r'NOx', text, re.I) or prior_fields.get('focus') == 'monthly_nox')):
        focus = 'monthly_nox'
    followup = continuing and (FOLLOW_UP.search(text) or daily_followup or focus and not DIFFERENT_PLACE.search(text))
    if HYPOTHETICAL.search(text) or OTHER_POLICY.search(text) or not (historical or followup):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = saved['fields'] if continuing else {}
    sites = sites or fields.get('sites', [])
    if not sites:
        return None
    years = {int(year) for year in YEAR.findall(text)}
    relative = re.findall(r'재작년|작년|올해', text)
    if relative:
        current_year = date.fromisoformat(today).year
        years.update(current_year + RELATIVE_YEAR[word] for word in relative)
    invalid_range = False
    for first, last in RANGE.findall(text):
        start, end = int(first), int(last)
        if not 0 <= end - start <= 12:
            invalid_range = True
            break
        years.update(range(start, end + 1))
    state = new_state()
    state.update(route=KIND, revision=saved['revision'] + 1, history=saved['history'], question=text,
                 fields=dict(sites=sites), messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    if invalid_range:
        message = '시작 연도와 종료 연도를 13년 이내로 알려주세요. 예를 들어 2023~2024년입니다.'
    else:
        chosen_years = sorted(years) if years else list(fields.get('years', DEFAULT_YEARS))
        state['fields']['years'] = chosen_years
        daily = None
        annual = None
        if '청주' in sites:
            try:
                annual = daily_conditions.annual_selection(text, sorted(years), fields.get('annual'))
                daily_years = sorted(years)
                if annual['priority']:
                    requested = annual['years']
                    interval = list(range(requested[0], requested[-1]+1))
                    daily_years = interval if requested == interval else requested[-1:]
                daily = daily_conditions.select(text, daily_years, fields.get('daily'))
            except ValueError as error:
                if fields.get('daily'):
                    state['fields']['daily'] = fields['daily']
                if fields.get('annual'):
                    state['fields']['annual'] = fields['annual']
                state['messages'].append(dict(role='assistant', content=str(error)))
                return state
            state['fields']['daily'] = daily
            state['fields']['annual'] = annual
            if len(sites) == 1:
                chosen_years = annual['years'] if annual['priority'] else list(range(int(daily['start'][:4]), int(daily['end'][:4])+1))
                state['fields']['years'] = chosen_years
        if '청주' not in sites and (focus or fields.get('focus')):
            state['fields']['focus'] = focus or fields['focus']
        compare_maintenance = {'영월', '양평'} <= set(sites) and bool(
            re.search(r'유지\s*(?:관리비|비)|운영비|단가', text) or fields.get('compare_maintenance'))
        if compare_maintenance:
            state['fields']['compare_maintenance'] = True
        try:
            state['result'] = build(sites, chosen_years, text, daily=daily, annual=annual, focus=state['fields'].get('focus'),
                                    compare_maintenance=compare_maintenance)
        except (OSError, ValueError, KeyError):
            message = '소각시설 공개 자료를 확인할 수 없습니다. 자료를 확인한 뒤 다시 조회해 주세요.'
        else:
            message = state['result']['summary']
    state['messages'].append(dict(role='assistant', content=message))
    return state
