"""Read-only follow-ups about accuracy and operations in the same plan."""
import re

from clicomap.planning.regional_forecast_focus import METHODS
from clicomap.reporting.forecast_episode_response import summarize as episode_summary
from clicomap.reporting.forecast_operation_comparison import build, cash_days, groups, summary
from . import forecast_operation_cash_question as cash
from .forecast_policy_replay import MODEL_TEXT
from .forecast_uncertainty_intake import models


OPEN = '예보 정확도와 대응 차이 비교'
BASE = '저장된 시행안으로 예보 정확도와 대응 차이 비교'
BACK = '이전 대응 결과로 돌아가기'
DATES = '실제 대응이 달라진 날짜 보기'
SCORE = '예보 점수 차이와 추론시간 보기'
EPISODES = '고농도 대응 흐름 보기'
EDIT = re.compile(r'20\d{2}\s*(?:년|-)|\d{1,2}\s*월|'
                  r'(?:예산|기간|비용|지급|지역)(?:을|를|은|는)?\s*[^.?!]{0,28}(?:바꾸|변경|늘리|줄이|까지|으로)')
_REQUEST = re.compile(r'정확|오차|포함률|구간\s*점수')
_OPERATION = re.compile(r'대응|시행|집행')
_COMPARE = re.compile(r'비교|차이|더|같았|같아')
_GROUP = re.compile(r'(?:시행|운영)안\s*([1-9]\d?)\s*번(?:으로|이요|요)?[?!.]?')
_MODEL = '|'.join(MODEL_TEXT.values())
_ONLY_PAIR = re.compile(rf'(?:{_MODEL})(?:\s*(?:과|와|,|및|대|vs\.?)\s*(?:{_MODEL}))?\s*(?:이요|요)?[?!.]?', re.I)
_UNKNOWN = re.compile(r'Chronos|TimesFM|LSTM|GRU|ARIMA|Prophet|TFT|N.?BEATS|N.?HiTS|PatchTST', re.I)
_CHANGE = re.compile(r'새\s*질문|처음부터|다른\s*정책|비교(?:를|는)?\s*하지|비교\s*말고|'
                     r'바꿔|바꾸|변경(?:해|하면)|늘려|늘리|줄여|줄이|추가해|제외해|중단해')
_EPISODE = re.compile(r'첫\s*날|첫\s*고농도|처음|시작|(?:이틀|2\s*일)\s*(?:안|이내)|이어|지속|연속')
_READ = re.compile(r'비교|보여|알려|몇\s*(?:일|건)|얼마나|놓친|놓쳤|대응(?:은|했)|시행(?:은|했)')
_EPISODE_CHANGE = re.compile(r'앞당기|우선해|우선하면|줄이면|늘리면|때만|(?:대응|시행)해\s*줘')
_EPISODE_BUDGET = re.compile(r'최소\s*(?:총\s*)?예산|예산\s*(?:최소화|최적화)|'
                             r'필요한\s*(?:최소\s*)?(?:예산|금액)|얼마(?:가|를)?\s*(?:필요|써야|들어)|예산(?:이|은|는)?\s*얼마')
_IMPACT = re.compile(r'감축|저감|배출량|건강|농도\s*(?:변화|차이)|(?<!고)농도(?:가|는|를)\s*얼마나')


def episode_budget_request(text):
    return bool('고농도' in text and _EPISODE.search(text) and _EPISODE_BUDGET.search(text)
                and (_OPERATION.search(text) or re.search(r'\d+\s*(?:회|건|번|일)', text)))


def episode_request(text):
    if episode_budget_request(text) or any(pattern.search(text) for pattern in (EDIT, _CHANGE, _EPISODE_CHANGE, _IMPACT)):
        return False
    return (text == EPISODES or text.startswith(EPISODES + ' ') or
            bool('고농도' in text and _EPISODE.search(text) and _READ.search(text) and re.search(r'대응|시행|놓쳤|놓친', text)))


def requested(text, previous=None):
    if episode_budget_request(text):
        return None
    old = (previous or {}).get('forecast_operation_pair')
    if old is not None:
        if not previous.get('notice_scope') and (focus := cash.requested(text, old.get('cash_focus'))):
            return dict(old, view='cash', cash_focus=focus)
        if text == BACK:
            return {'back': True}
        if text in (DATES, '달라진 날짜도 보여줘', SCORE):
            return dict(old, view='dates' if text != SCORE else 'skill')
        if group := _GROUP.fullmatch(text):
            return dict(old, index=int(group[1])-1)
    episode = episode_request(text)
    if EDIT.search(text) or (not episode and (re.search(r'변경', text) or _CHANGE.search(text))):
        return None
    asks = episode or text in (OPEN, BASE) or (_REQUEST.search(text) and _OPERATION.search(text) and _COMPARE.search(text))
    if asks:
        previous_pair = (old or {}).get('models', ())
        pair, issue = models(text, previous_pair)
        if episode and len(previous_pair) == 2 and len(pair) == 1 and pair[0] in previous_pair:
            pair, issue = list(previous_pair), None
        if _UNKNOWN.search(text):
            pair, issue = [], '질문에 이 시행안에 연결되지 않은 예보가 있습니다. 계산된 두 예보를 골라 주세요.'
        scope = dict(old or {}) if episode else {}
        index = scope.get('index', 0) if pair == previous_pair else 0
        return dict(scope, models=pair, issue=issue, index=index, view='episodes' if episode else 'overview',
                    from_base=text == BASE)
    if old is not None and _ONLY_PAIR.fullmatch(text):
        pair, issue = models(text, old.get('models', ()))
        if pair:
            return dict(old, models=pair, issue=issue, index=0)
    return None


def review(doc, scope):
    replay = doc['policy_replay']
    options = tuple(dict.fromkeys(row['model'] for row in replay['scenarios']))
    if len(options) < 2:
        return dict(prompt='이 시행안에는 예보 한 가지가 계산돼 있습니다. 같은 운영 조건에서 예보 비교를 먼저 열어 주세요.',
                    expand=True)
    if scope['issue']:
        return dict(prompt=scope['issue'], options=options, proposed=scope['models'])
    pair = scope['models']
    choices = groups(replay, pair)
    if not choices:
        missing = ' · '.join(METHODS[key].split('·')[0] for key in pair if key not in options)
        prompt = f'{missing}의 계산 결과가 이 시행안에 없습니다.' if missing else '같은 시행안과 경보의 공통 기록이 필요합니다.'
        return dict(prompt=prompt, options=options, proposed=[])
    index = scope['index']
    if not 0 <= index < len(choices):
        return dict(prompt='표시된 시행안 번호를 골라 주세요.', groups=choices)
    if scope['view'] == 'cash':
        checked = cash_days(doc, pair, choices[index])
        return dict(cash=cash.review(checked, choices[index], replay['request']['budget_krw'], scope['cash_focus']))
    return dict(report=build(doc, pair, index), groups=choices)


def summarize(doc, scope):
    try:
        value = review(doc, scope)
    except ValueError as exc:
        return str(exc)
    if 'cash' in value:
        return cash.summarize(value['cash'])
    if 'prompt' in value:
        return value['prompt']
    report = value['report']
    if scope['view'] == 'episodes':
        labels = {row['model']: row['name'] for row in report['cases']}
        return f'{report["group"]} · 총예산 {report["budget"]:,}원\n\n' + episode_summary(report['episodes'], labels)
    if scope['view'] == 'dates':
        a, b = report['cases']
        return (f'고농도일 중 {a["name"]}만 대응한 날은 {report["first_only"]}일, '
                f'{b["name"]}만 대응한 날은 {report["second_only"]}일입니다. 날짜별 모의 시행 기록을 열었습니다.')
    return summary(report)
