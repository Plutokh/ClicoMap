"""Independent criteria/model groups for the registered six-region evidence."""
from copy import deepcopy
import re

from . import forecast_review_focus as common

METHODS = {'timestral_pm': 'Timestral PM·연구 보정', 'boosted_pm': '6지역 PM 비선형 회귀·연구 보정',
           'ridge_pm': '지역별 PM 선형 회귀·연구 보정', 'persistence': '최신 관측 유지·연구 보정',
           'selected_weather': '기존 기상 선택·저장 범위'}

DEFAULT = dict(common.DEFAULT, reference='timestral_pm')


def validate(value): return common.validate(value, methods=METHODS)
def label(value): return common.label(value, methods=METHODS)
def mask(frame, value): return common.mask(frame, value, methods=METHODS)


def interpret(text, previous=None):
    f = deepcopy(DEFAULT); stated = set(); issues = {}
    if previous:
        old = deepcopy(previous)
        if old.get('reference') not in METHODS:
            issues['reference'] = '이전에 보던 방법은 이번6지역 원장의 방법과 다릅니다. Timestral PM, 비선형 회귀, 선형 회귀, 최신 관측 유지, 기존 기상 선택 중 기준 방법을 알려주세요.'
            old['reference'] = DEFAULT['reference']
        f = validate(old)
    if re.search(r'검토\s*기준\s*초기화', text):
        f = deepcopy(DEFAULT); issues = {}; stated.update(('reference', 'criteria', 'measure', 'view'))
    patterns = {'timestral_pm': r'Timestral(?:\s*PM\s*단독)?', 'boosted_pm': r'비선형(?:\s*분위수)?(?:\s*회귀)?',
        'ridge_pm': r'(?<!비)선형\s*회귀|Ridge|릿지', 'persistence': r'최신\s*관측\s*유지|관측값?\s*그대로\s*유지|전일\s*농도\s*그대로',
        'selected_weather': r'기존\s*기상(?:\s*선택)?(?:\s*모델)?|기상\s*선택\s*모델'}
    positive = lambda m: not re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|제외|아니|빼)', text[m.end():])
    named = [key for key, pattern in patterns.items() if any(positive(m) for m in re.finditer(pattern, text, re.I))]
    unknown = r'Chronos|TimesFM|LSTM|GRU|ARIMA|Prophet|TFT|N.?BEATS|N.?HiTS|PatchTST|출력부|미세조정|파인\s*튜닝|Timestral.{0,15}가스|비선형.{0,15}가스|기존\s*(?:예측\s*)?모델'
    if any(positive(m) for m in re.finditer(unknown, text, re.I)):
        issues['reference'] = '요청한 방법의 이번6지역 검증 원장이 없습니다. 다른 모델로 바꾸어 계산하지 않습니다. 지원하는 기준 방법을 알려주세요.'
    elif len(named) == 1:
        f['reference'] = named[0]; stated.add('reference'); issues.pop('reference', None)
    elif len(named) > 1:
        if '비교' in text: stated.add('reference'); issues.pop('reference', None)
        else: issues['reference'] = '요약 기준 방법 하나를 알려주세요. 비교 표에는 가능한 방법을 모두 유지합니다.'
    if '과소' in text and '과대' in text: f['measure'] = 'bias'; stated.add('measure')
    elif '과소' in text: f['measure'] = 'underprediction'; stated.add('measure')
    elif '과대' in text: f['measure'] = 'overprediction'; stated.add('measure')
    elif '편향' in text: f['measure'] = 'bias'; stated.add('measure')
    elif re.search(r'포함률|포함했|포함됐', text): f['measure'] = 'coverage'; stated.add('measure')
    elif re.search(r'구간\s*점수|범위\s*폭', text): f['measure'] = 'range'; stated.add('measure')
    elif re.search(r'평균\s*오차|정확도|오차', text): f['measure'] = 'error'; stated.add('measure')
    if re.search(r'그래프|시계열', text): f['view'] = 'series'; stated.add('view')
    elif re.search(r'표로|수치로', text): f['view'] = 'high' if f['subset'] != 'all' else 'summary'; stated.add('view')
    try:
        candidate, fields = common.interpret(text, f, methods=METHODS, default=DEFAULT, allow_clock=True, parse_reference=False)
        if {'subset', 'threshold', 'operator'} & fields:
            for key in ('subset', 'threshold', 'operator'): f[key] = candidate[key]
            stated.add('criteria')
            if 'view' not in stated: f['view'] = 'high' if f['subset'] != 'all' else 'summary'
    except common.FocusIssue as exc: issues['criteria'] = str(exc)
    return validate(f), stated, issues
