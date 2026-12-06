"""Route named, historical incinerator questions to the published records."""
from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.incinerator_reference import CASES, DEFAULT_YEARS, KIND, build

from .conversation_state import archive_result, result_revision
from . import incinerator_daily_conditions as daily_conditions
from .extraction_grounding import NEG
from .provider import ProviderError
from .source_selection import select
from clicomap.reporting.yangpyeong_incinerator_cost import MAX_PLACES, operating_years_with_throughput


SITE = re.compile(r'(?<![가-힣])(영월|양평|청주)(?=군|읍|시|권|에|은|의|도|(?:과|와)(?:\s|$)|\s|[·,.?]|$)')
SUBJECT = re.compile(r'소각|폐기물\s*처리|여과집진|여과포')
YEAR = re.compile(r'(?<!\d)((?:19|20)\d{2})\s*년')
RANGE = re.compile(r'(?<!\d)((?:19|20)\d{2})\s*(?:년\s*)?(?:부터|[~∼–—-])\s*((?:19|20)\d{2})\s*년')
MONTH = re.compile(r'(?<!\d)(1[0-2]|0?[1-9])\s*월')
MONTH_RANGE = re.compile(r'(?<!\d)(1[0-2]|0?[1-9])\s*(?:월\s*)?(?:부터|[~∼–—-])\s*(1[0-2]|0?[1-9])\s*월')
YEAR_MONTH = r'((?:19|20)\d{2})\s*년\s*(1[0-2]|0?[1-9])\s*월'
YEAR_MONTH_RANGE = re.compile(YEAR_MONTH+r'\s*(?:부터|[~∼–—-])\s*'+YEAR_MONTH)
PAYMENT_DATE = re.compile(r'실제\s*지급\s*일|지급\s*일\s*(?:기준|별)|실제\s*지급\s*월')
HYPOTHETICAL = re.compile(
    r'내년|미래|예측|시나리오|최적화|실시간|신규\s*(?:사업|설치|투자)|'
    r'(?:설치|교체|중단|적용|줄이|늘리)\s*(?:하?면|했을\s*때|할\s*경우)|예산\s*(?:한도|[0-9])'
)
OTHER_POLICY = re.compile(r'차량\s*(?:교체|운행)|전기버스|보일러|육상전력|항만')
RELATIVE_YEAR = {'올해': 0, '작년': -1, '재작년': -2}
FOLLOW_UP = re.compile(r'^\s*(?:그럼\s*|그렇다면\s*)?(?:(?:19|20)\d{2}\s*년|올해|작년|재작년|(?:영월|양평|청주)(?:군|시)?(?:은|도|의|\s))')
RECORD_FOCUS = (
    ('contracts', r'계약\s*(?:금(?:액)?|액)|계약.{0,14}(?:최초|당초)\s*금액|설치와\s*정비|(?:교체|설치).{0,14}(?:지급|공사비)'),
    ('operating', r'공사비\s*말고|지급된\s*운영비|운영비만|운영비.{0,5}결산|결산.{0,5}운영비'),
    ('observations', r'자료에\s*있는\s*날짜|정비\s*전후라고\s*가정하지\s*말고'),
    ('sources', r'자료를\s*받은\s*날짜|공표\s*대상\s*연도|원자료.{0,8}표에서'),
)
DIFFERENT_PLACE = re.compile(r'(?:서울|부산|울산|광주|인천|제주|대구|대전|세종|수원|용인|강릉|충주|포항)(?:시|에서|의|\s)')
UNITS = re.compile(r'백\s*만\s*원|단위\s*(?:변환|환산)|원\s*(?:으로|단위로)')
FINANCE_SITE = re.compile(r'소각\s*(?:시설|장|로)')
FINANCE_TERMS = re.compile(r'결산|유지\s*관리비|(?:실제\s*)?운영\s*(?:비|지출)|톤당\s*(?:비용|운영비)')
YEAR_REPLY = re.compile(r'(?:(?:그럼|그렇다면|그러면)\s*)?(?:(?:19|20)\d{2}\s*년|올해|작년|재작년)'
                        r'\s*(?:은|는|도|으로|으로\s*(?:바꿔|보여)\s*(?:줘|주세요)|이요|요|입니다)?[.!?]?')
YEAR_CORRECTION = re.compile(rf'(?:\d{{4}}\s*년|재작년|작년|올해){NEG}\s*(?:\d{{4}}\s*년|재작년|작년|올해)')
DECIMALS = re.compile(r'소수(?:점)?\s*(\d+|한|첫(?:째)?|두|둘(?:째)?|세|셋(?:째)?|네|넷(?:째)?|다섯(?:째)?|여섯(?:째)?)\s*자리')
DECIMAL_RANGE = re.compile(r'소수(?:점)?\s*\d+\s*(?:~|∼|부터|–|-)\s*\d+\s*자리')
PLACE_VALUES = dict(한=1, 첫=1, 두=2, 둘=2, 세=3, 셋=3, 네=4, 넷=4, 다섯=5, 여섯=6)
EXCLUDE_CAPITAL = re.compile(r'증설(?:비|\s*공사비)?(?:은|는|을|를)?\s*(?:빼|제외)|운영(?:비|\s*지출|\s*결산)?\s*만(?:\s|[.!?]|$)')
MAINTENANCE_ONLY = re.compile(r'유지\s*관리비\s*만(?:\s|[.!?]|$)')
RESTORE_BOTH = re.compile(r'유지\s*관리비(?:도|와)|두\s*(?:항목|금액|자료)(?:을|를)?\s*(?:다|둘\s*다|함께)|운영\s*지출과\s*유지\s*관리비')
SEPARATE_LEDGER = re.compile(r'증설.{0,7}(?:지출\s*란|원표|이월|예산\s*현액)|하수\s*처리장\s*처분비')
AVAILABLE_YEARS = re.compile(r'(?:비교|계산|산정)할\s*수\s*있는\s*(?:해|연도)|(?:어느|몇)\s*년.{0,12}(?:비교|계산|산정)')
WHICH_ACCOUNT = re.compile(r'어느\s*(?:항목|금액|수치)(?:을|를)?\s*(?:써|사용|적용)|어떤\s*비용(?:을|를)?\s*(?:써|사용|적용)')
FINANCE_CHOICE = '양평 하수찌꺼기 소각시설 2024년'


def _financial_turn(previous, text, sites, prior_fields, today, config):
    words = FINANCE_TERMS.search(text)
    omit = next((match for match in EXCLUDE_CAPITAL.finditer(text) if not re.match(NEG, text[match.end():])), None)
    maintenance = next((match for match in MAINTENANCE_ONLY.finditer(text) if not re.match(NEG, text[match.end():])), None)
    both = RESTORE_BOTH.search(text)
    facility = FINANCE_SITE.search(text)
    digits = [match for match in DECIMALS.finditer(text) if not re.match(NEG, text[match.end():])]
    precision_range = DECIMAL_RANGE.search(text)
    won_rounding = re.search(r'(?:소수점\s*없이|원\s*단위(?:까지|로)?\s*반올림)', text)
    period = YEAR_REPLY.fullmatch(text) or YEAR_CORRECTION.search(text) or (YEAR.search(text) and words)
    active = prior_fields.get('finance')
    pending = prior_fields.get('finance_wait_site')
    same_facility = not sites or sites == ['양평']
    if not same_facility or DIFFERENT_PLACE.search(text) or '양평' not in (sites or prior_fields.get('sites', ())):
        return None
    if SEPARATE_LEDGER.search(text) and not omit:
        return None
    financial = bool(words and (UNITS.search(text) or digits or '반올림' in text or
                                 ('유지관리비' in text and '결산' in text)))
    contextual = bool((active or pending) and (period or facility and (pending or words) or
                      digits or precision_range or won_rounding or omit or maintenance or both or words and UNITS.search(text)))
    if not (financial or contextual or omit and (facility or prior_fields.get('sites') == ['양평'])):
        return None
    if re.search(r'(?:증설만|증설\s*(?:예산현액|이월액)|굴뚝|배출량)', text) and not (financial or omit):
        return None

    from .conversation import new_state

    previous = previous or new_state()
    state = new_state()
    state.update(route=KIND, revision=previous['revision'] + 1, history=deepcopy(previous['history']), question=text,
                 fields=deepcopy(prior_fields), messages=[*previous['messages'][-38:], dict(role='user', content=text)])
    default = dict(scope='both', places=0)
    settings = {**(active or default)}
    years = set()
    selected = []

    def hold(prompt, choices=(), intro=''):
        if previous.get('result') is not None:
            state.update(result=previous['result'], result_revision=result_revision(previous))
        state['view_request'] = '대화'
        state['clarification'] = dict(prompt=prompt, choices=list(choices), reason='같은 시설과 연도의 비용·소각량을 맞춥니다.')
        state['messages'].append(dict(role='assistant', content='\n\n'.join(filter(None, (intro, prompt)))))
        return state

    # Keep explicit turns traceable even when the final values come from a public record.
    ranges = list(RANGE.finditer(text))
    year_mentions = [match for match in YEAR.finditer(text) if not re.match(NEG, text[match.end():])
                     and not any(span.start() <= match.start() < span.end() for span in ranges)]
    for match in year_mentions:
        years.add(int(match[1]))
    ranges = [match for match in ranges if not re.match(NEG, text[match.end():])]
    for match in ranges:
        start, end = map(int, match.groups())
        if not 0 <= end - start <= 12:
            return hold('시작 연도와 종료 연도를 13년 이내로 알려주세요.')
        years.update(range(start, end + 1))
    relative = [match for match in re.finditer(r'재작년|작년|올해', text) if not re.match(NEG, text[match.end():])]
    for match in relative:
        years.add(date.fromisoformat(today).year + RELATIVE_YEAR[match[0]])
    if years:
        evidence = [*year_mentions, *ranges, *relative]
        quote = text[min(match.start() for match in evidence):max(match.end() for match in evidence)]
        selected.append(dict(key='years', value=sorted(years), quote=quote, label='조회 연도'))
    precision_prompt = f'표시할 소수 자릿수를 0~{MAX_PLACES} 중 하나로 알려주세요. 예를 들어 소수점 2자리입니다.'
    if precision_range:
        return hold(precision_prompt)
    if digits or won_rounding:
        values = {int(match[1]) if match[1].isdigit() else PLACE_VALUES[match[1].removesuffix('째')] for match in digits}
        if won_rounding:
            values.add(0)
        if len(values) != 1 or not 0 <= next(iter(values)) <= MAX_PLACES:
            return hold(precision_prompt)
        settings['places'] = values.pop()
        selected.append(dict(key='places', value=settings['places'], quote=(digits[0] if digits else won_rounding)[0], label='톤당 비용 표시 자릿수'))
    if scope_match := omit or maintenance or both:
        settings['scope'] = 'operating' if omit else 'maintenance' if maintenance else 'both'
        selected.append(dict(key='scope', value=settings['scope'], quote=scope_match[0], label='요청 비용 범위'))
    confirmed_site = bool(facility or not pending and prior_fields.get('sites') == ['양평'] or
                          pending and prior_fields.get('finance_site_confirmed'))
    available_years = confirmed_site and settings['scope'] == 'operating' and not years and AVAILABLE_YEARS.search(text)
    years = (operating_years_with_throughput() if available_years else sorted(years or prior_fields.get('years', ())))
    try:
        checked = select(text, selected, '조회 연도, 톤당 표시 자릿수, 비용 범위를 구분하세요. 숫자와 공개 비용을 추정하지 마세요.',
                         config) if config and selected and text != FINANCE_CHOICE else []
    except ProviderError as error:
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return hold('이번 변경에서 조회 연도나 비용 범위를 확인하지 못했습니다. 바꿀 조건만 다시 알려주세요.',
                    intro='이전 계산 조건은 유지했습니다.' if previous.get('result') else '')
    if checked:
        applied = {row['key']: row['value'] for row in checked}
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=applied, applied_fields=applied,
                                   proposals=[dict(key=row['label'], value=row['value'], quote=row['quote'], status='accepted',
                                                   reason='조회 조건을 사용자 원문에서 확인') for row in checked])
    state['fields'] = dict(sites=['양평'], years=years, finance=settings)
    if not confirmed_site or not years:
        state['fields'].update(finance_wait_site=True, finance_site_confirmed=confirmed_site)
        prompt = '어느 시설과 연도의 자료인가요?' if not confirmed_site and not years else (
            '어느 시설의 자료인가요?' if not confirmed_site else '어느 연도의 자료인가요?')
        options = (FINANCE_CHOICE,) if not years or years == [2024] else ()
        intro = ('시설의 실제 운영 지출을 확인하려면 결산서의 운영 행을, 시설끼리 같은 통계 항목을 비교하려면 '
                 '전국 폐기물 통계의 유지관리비를 사용합니다.' if WHICH_ACCOUNT.search(text) else
                 '1백만원은 1,000,000원입니다. 단위를 맞춘 뒤에도 예산, 통계 유지관리비, 결산 지출의 집계 범위를 확인해야 합니다.')
        return hold(prompt, options, intro)
    if previous.get('result'):
        old = dict(previous, history=state['history'])
        archive_result(old)
        state['history'] = old['history']
    state['result'] = build(['양평'], years, text, finance_settings=settings)
    intro = f'같은 해 운영 지출과 소각량이 모두 있는 해는 {len(years)}개입니다. ' if available_years else ''
    state['messages'].append(dict(role='assistant', content=intro+state['result']['summary']))
    return state


def daily_history_request(previous, text):
    if HYPOTHETICAL.search(text) or OTHER_POLICY.search(text):
        return False
    sites = SITE.findall(text)
    current = previous or {}
    cheongju = sites == ['청주'] or (not sites and current.get('route') == KIND
                                   and current.get('fields', {}).get('sites') == ['청주']
                                   and not DIFFERENT_PLACE.search(text))
    return bool(cheongju and (daily_conditions.ZERO_SENSITIVITY.search(text) or daily_conditions.SCOPE_CHANGE.search(text)))


def _daily_proposals(text, daily, annual):
    """Only send the current utterance and explicitly requested choices."""
    proposals = []

    def keep(key, label, value, quote):
        proposals.append(dict(key=key,label=label,value=value,quote=quote))

    if city := re.search(r'청주(?:시|권)?', text):
        keep('site','공개 시설 소재지','청주',city[0])
    if annual['priority']:
        if YEAR.search(text) or re.search(r'재작년|작년|올해', text):
            keep('annual_years','연간 통계 연도',annual['years'],text)
    else:
        period = daily_conditions.requested_period(text)
        if daily_conditions.MONTH.search(period) or daily_conditions.ISO.search(period) or daily_conditions.DAY_FOLLOW_UP.search(period) or YEAR.search(period):
            keep('daily_window','일별 조회 기간',{'start':daily['start'],'end':daily['end']},period)
        if any(pattern.search(text) for pattern in (daily_conditions.FURNACE,daily_conditions.FURNACE_PAIR,daily_conditions.ALL_FURNACES)):
            keep('furnaces','조회할 호기',daily['furnaces'],text)
        if keep_units := daily_conditions.KEEP_DUST_UNIT.search(text):
            keep('keep_units','굴뚝 먼지 공표 단위 유지',True,keep_units[0])
        elif daily_conditions.MEASURE_PATTERN.search(text):
            keep('measures','공표 농도 항목',daily.get('measures',[daily['measure']]),text)
        if match := daily_conditions.ZERO_SENSITIVITY.search(text):
            keep('zero_sensitivity','처리량 0톤 포함·제외 비교',True,match[0])
        if match := daily_conditions.SCOPE_CHANGE.search(text):
            keep('scope_comparison','이전 기간과 호기의 변경 확인',True,match[0])
        if match := daily_conditions.DAILY_VALUES.search(text):
            keep('daily_values','일별 공표값 보기',True,match[0])
    return proposals


def _scope_review(state, previous):
    daily = state['fields']['daily']
    result = previous.get('result')
    previous_revision = result_revision(previous)
    current = result and result['adapter_request']['fields'].get('daily')
    history = previous.get('history', [])
    candidates = ([dict(revision=previous_revision,result=result)] if current and current != daily else []) + list(reversed(history))
    for entry in candidates:
        fields = entry['result'].get('adapter_request', {}).get('fields', {})
        if fields.get('sites') != ['청주'] or (fields.get('annual') or {}).get('priority') or not fields.get('daily'):
            continue
        older = fields['daily']
        return _scope_lines(older,daily,f"이전 청주 일별 분석 #{entry['revision']}")
    period = f"{daily['start']} ~ {daily['end']}"
    prompt = '비교할 이전 청주 일별 계산을 이 대화에서 확인하지 못했습니다. 이전 기간과 호기를 알려주세요.'
    state['fields']['await_previous_scope'] = True
    state['clarification'] = dict(prompt=prompt,choices=[],reason='이전 기간·호기의 근거를 확인합니다.')
    return f"현재 조회는 {period}, {'·'.join(daily['furnaces'])}입니다. {prompt}"


def _scope_lines(older, current, description):
    return (f'{description}과 현재 조회 조건을 비교했습니다.\n\n'
            f"- 기간 · {older['start']} ~ {older['end']} → {current['start']} ~ {current['end']}\n"
            f"- 호기 · {'·'.join(older['furnaces'])} → {'·'.join(current['furnaces'])}")


def _confirmed_daily_inputs(text, daily, annual, config):
    proposals = _daily_proposals(text,daily,annual)
    if config is None or not proposals:
        return None
    grounded = select(text,proposals,'청주 소각시설 공개자료의 날짜, 호기, 농도 조회와 별도 연간 통계 요청을 구분하세요.',config)
    submitted = {row['key']: row['value'] for row in grounded}
    return dict(message=text,interpreter='compatible_llm',ai_updates=submitted,applied_fields=submitted,
                proposals=[dict(**row,status='accepted',reason='원문에서 확인한 조회 조건') for row in grounded])


def _previous_scope_reply(previous, text, config):
    date_token = daily_conditions.MONTH.search(text) or daily_conditions.ISO.search(text)
    furnace_token = any(pattern.search(text) for pattern in
                        (daily_conditions.FURNACE,daily_conditions.FURNACE_PAIR,daily_conditions.ALL_FURNACES))
    if not (date_token or furnace_token) or re.search(r'바꿔|바꾸|계산해|새\s*질문|다시\s*보여', text):
        return None
    state = deepcopy(previous)
    state.update(revision=previous['revision']+1,result_revision=result_revision(previous),view_request='대화')
    state['messages'] = [*state['messages'][-38:],dict(role='user',content=text)]
    state.pop('extraction',None)
    try:
        if not (date_token and furnace_token):
            raise ValueError('이전 날짜 범위와 호기를 같이 알려주세요. 예를 들어 2025년 1월 두 호기입니다.')
        current = previous['fields']['daily']
        older = daily_conditions.select(text,sorted({int(year) for year in YEAR.findall(text)}),current)
        extraction = _confirmed_daily_inputs(text,older,{'priority':False},config)
    except (ProviderError,ValueError) as error:
        prompt = '이전 기간과 호기를 다시 알려주세요.' if isinstance(error,ProviderError) else str(error)
        if isinstance(error,ProviderError):
            state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        state['clarification'] = dict(prompt=prompt,choices=[],reason='이전 기간·호기의 근거를 확인합니다.')
        state['messages'].append(dict(role='assistant',content=prompt))
        return state
    state['fields'].pop('await_previous_scope')
    state['clarification'] = None
    if extraction:
        state['extraction'] = extraction
    message = _scope_lines(older,current,'입력한 이전 청주 조회 조건')
    state['messages'].append(dict(role='assistant',content=message))
    return state


def try_respond(previous, text, today, *, config=None):
    from .policy_navigation import open_burning

    if open_burning(text):
        return None
    sites = list(dict.fromkeys(SITE.findall(text)))
    continuing = (previous or {}).get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    historical = bool(sites and SUBJECT.search(text))
    prior_fields = previous['fields'] if continuing else {}
    if prior_fields.get('await_previous_scope') and not (DIFFERENT_PLACE.search(text) or OTHER_POLICY.search(text) or HYPOTHETICAL.search(text)):
        if completed := _previous_scope_reply(previous,text,config):
            return completed
    if not HYPOTHETICAL.search(text) and not OTHER_POLICY.search(text):
        if finance := _financial_turn(previous, text, sites, prior_fields, today, config):
            return finance
    daily_followup = '청주' in (sites or prior_fields.get('sites', ())) and (
        daily_conditions.FOLLOW_UP.search(text) or daily_history_request(previous,text) or daily_conditions.DAILY_VALUES.search(text)
        or (prior_fields.get('annual') or {}).get('priority') and daily_conditions.WHOLE_FACILITY_COST.search(text))
    focus = next((kind for kind, pattern in RECORD_FOCUS if re.search(pattern, text)), None)
    if (sites or prior_fields.get('sites')) == ['양평'] and (
            '증설' in text and re.search(r'예산\s*현액|이월|(?:실제\s*)?지출', text)
            or prior_fields.get('focus') == 'capital_settlements' and re.search(r'회계\s*기록만|결산만|재정\s*기록만', text)):
        focus = 'capital_settlements'
    previous_payment = prior_fields.get('payment_months') or prior_fields.get('waiting_payment_range')
    payment_months = (sites or prior_fields.get('sites', ())) == ['영월'] and (
        MONTH.search(text) and ('위탁' in text and ('지급' in text or '비용' in text) or previous_payment)
        or previous_payment and (PAYMENT_DATE.search(text) or YEAR.search(text)))
    if ((sites or prior_fields.get('sites', ())) == ['양평']
            and re.search(r'월별|월\s*단위|달별|결측', text)
            and re.search(r'질소\s*산화물|NOx|굴뚝|배출구', text, re.I)
            and ('질소' in text or re.search(r'NOx', text, re.I) or prior_fields.get('focus') == 'monthly_nox')):
        focus = 'monthly_nox'
    followup = continuing and (sites or not DIFFERENT_PLACE.search(text)) and (
        FOLLOW_UP.search(text) or daily_followup or focus or payment_months)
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
                    daily_years = [] if fields.get('daily') else interval if requested == interval else requested[-1:]
                daily = daily_conditions.select(text, daily_years, fields.get('daily'))
                if sites == ['청주'] and config is not None and (extraction := _confirmed_daily_inputs(text,daily,annual,config)):
                    state['extraction'] = extraction
            except ProviderError as error:
                restored = deepcopy(previous or new_state())
                if restored.get('result') is not None:
                    restored['result_revision'] = result_revision(restored)
                restored.update(revision=state['revision'],messages=state['messages'],view_request='대화',
                                extraction=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={}))
                prompt = '조회 조건을 확인하지 못했습니다. 이번에 바꿀 기간·호기·농도 항목을 다시 알려주세요.'
                restored['clarification'] = dict(prompt=prompt,choices=[],reason='새 조회 조건을 확인합니다.')
                restored['messages'].append(dict(role='assistant',content=prompt))
                return restored
            except ValueError as error:
                if fields.get('daily'):
                    state['fields']['daily'] = fields['daily']
                if fields.get('annual'):
                    state['fields']['annual'] = fields['annual']
                state['clarification'] = dict(prompt=str(error),choices=[],reason='일별 조회 조건이 여러 가지로 해석됩니다.')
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
        if payment_months:
            explicit_dates = _explicit_payment_dates(text)
            explicit_months = {int(month) for month in MONTH.findall(text)}
            ranges = [(int(first), int(last)) for first, last in MONTH_RANGE.findall(text)]
            if explicit_dates == [] or explicit_dates is None and any(first > last for first, last in ranges):
                prompt = '지급월 범위의 시작과 끝을 연도·월까지 알려주세요. 예를 들어 2024년 12월~2025년 1월입니다.'
                state['fields']['waiting_payment_range'] = True
                state['clarification'] = dict(prompt=prompt, choices=[], reason='요청 범위의 첫 달과 마지막 달을 확인합니다.')
                state['messages'].append(dict(role='assistant', content=prompt))
                return state
            for first, last in ranges:
                explicit_months.update(range(first, last + 1))
            months = explicit_months or {int(month[5:]) for month in fields.get('payment_months', [])}
            if explicit_dates:
                state['fields']['payment_months'] = explicit_dates
                chosen_years = sorted({int(month[:4]) for month in explicit_dates})
                state['fields']['years'] = chosen_years
            elif len(chosen_years) != 1 or not months:
                prompt = '위탁 지급액을 비교할 연도를 알려주세요.'
                state['fields']['payment_months'] = [f'{year:04d}-{month:02d}' for year in chosen_years for month in sorted(months)]
                state['clarification'] = dict(prompt=prompt, choices=[], reason='같은 월의 다른 연도 장부를 합산하지 않습니다.')
                state['messages'].append(dict(role='assistant', content=prompt))
                return state
            else:
                state['fields']['payment_months'] = [f'{chosen_years[0]:04d}-{month:02d}' for month in sorted(months)]
        try:
            state['result'] = build(sites, chosen_years, text, daily=daily, annual=annual, focus=state['fields'].get('focus'),
                                    compare_maintenance=compare_maintenance, payment_months=state['fields'].get('payment_months'))
        except (OSError, ValueError, KeyError):
            message = '소각시설 공개 자료를 확인할 수 없습니다. 자료를 확인한 뒤 다시 조회해 주세요.'
        else:
            message = state['result']['summary']
            if sites == ['청주'] and not annual['priority']:
                if daily_conditions.SCOPE_CHANGE.search(text):
                    message = _scope_review(state, previous or new_state())
                if daily_conditions.ZERO_SENSITIVITY.search(text) and re.search(r'이전\s*(?:분석|계산)', text):
                    old = (previous or {}).get('result') or {}
                    old_fields = old.get('adapter_request',{}).get('fields',{})
                    old_daily = old_fields.get('daily') or {}
                    matched = not (old_fields.get('annual') or {}).get('priority') and all(
                        old_daily.get(key) == daily.get(key) for key in ('start','end','furnaces','measure'))
                    note = ('이전 분석의 기본 평균은 처리량 0톤 날짜를 제외했습니다. ' if matched else
                            '같은 조건의 이전 계산을 이 대화에서 확인하지 못했습니다. 현재 조건에서 두 집계 기준을 비교했습니다. ')
                    message = note + message
            if annual and annual['priority'] and (daily_conditions.WHOLE_FACILITY_COST.search(text) or '위탁' in text):
                message = ('시설 전체의 연간 공표값을 사용했습니다. 호기별 비용과 위탁 계약 예정액은 별도 자료가 필요합니다. ' + message)
            if annual and annual['priority'] and fields.get('daily') and '별도' in text:
                message += f" 앞서 확인한 일별 조회 {daily['start']} ~ {daily['end']}은 일별 탭에 따로 표시합니다."
    state['messages'].append(dict(role='assistant', content=message))
    return state


def _explicit_payment_dates(text):
    matches = [(int(year), int(month)) for year, month in re.findall(YEAR_MONTH, text)]
    if len(matches) < 2:
        return None
    if match := YEAR_MONTH_RANGE.search(text):
        year, month, end_year, end_month = map(int, match.groups())
        start, end = year*12+month-1, end_year*12+end_month-1
        return [f'{index//12:04d}-{index%12+1:02d}' for index in range(start, end+1)]
    return [f'{year:04d}-{month:02d}' for year, month in sorted(set(matches))]
