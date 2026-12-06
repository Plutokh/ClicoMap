"""Independent focus groups: one unresolved group cannot erase another edit."""
from copy import deepcopy
import re

from . import forecast_review_focus as common

METHODS={'timestral_pm':'Timestral PM 단독·연구 보정','boosted_pm':'PM 비선형 회귀·연구 보정',
         'ridge_pm':'PM 선형 회귀·연구 보정','persistence':'최신 관측 유지·연구 보정'}

DEFAULT=dict(common.DEFAULT,reference='timestral_pm')


def validate(value):return common.validate(value,methods=METHODS)
def label(value):return common.label(value,methods=METHODS)
def mask(frame,value):return common.mask(frame,value,methods=METHODS)


def _positive(text,match):
    return not re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|제외|아니|빼)',text[match.end():])


def interpret(text,previous=None):
    f=deepcopy(DEFAULT);issues={};stated=set()
    if previous:
        old=deepcopy(previous)
        if old.get('reference') not in METHODS:
            issues['reference']='기존에 보던 방법은 자료 지연 연구에 포함되지 않았습니다. Timestral PM 단독, 비선형 회귀, 선형 회귀, 최신 관측 유지 중 선택해 주세요.'
            old['reference']=DEFAULT['reference']
        f=validate(old)
    if '검토 기준 초기화' in text:f=deepcopy(DEFAULT);issues={};stated.update(('criteria','measure','view','reference'))
    patterns={'timestral_pm':r'Timestral(?:\s*PM\s*단독)?','boosted_pm':r'비선형(?:\s*분위수)?(?:\s*회귀)?',
        'ridge_pm':r'(?<!비)선형\s*회귀|Ridge|릿지','persistence':r'최신\s*관측\s*유지|관측값?\s*그대로\s*유지|전일\s*농도\s*그대로'}
    named=[key for key,pattern in patterns.items() if any(_positive(text,m) for m in re.finditer(pattern,text,re.I))]
    unsupported=list(re.finditer(r'Chronos|TimesFM|LSTM|GRU|ARIMA|Prophet|기존\s*(?:예측\s*)?모델|기존\s*기상|기상\s*선택|출력부|미세조정|파인\s*튜닝|Timestral.{0,15}가스|비선형.{0,15}가스',text,re.I))
    if any(_positive(text,m) for m in unsupported):issues['reference']='요청한 방법의 자료 지연별 검증 원장이 없습니다. 지원하는 네 방법 중 골라주세요. 해당 요청을 다른 모델로 대신 계산하지 않습니다.'
    elif len(named)==1:f['reference']=named[0];stated.add('reference');issues.pop('reference',None)
    elif len(named)>1:
        if '비교' in text:stated.add('reference');issues.pop('reference',None)
        else:issues['reference']='요약 기준으로 삼을 방법 하나를 골라주세요. 표에는 네 방법을 함께 보여드립니다.'
    if '과소' in text and '과대' in text:f['measure']='bias';stated.add('measure')
    elif '과소' in text:f['measure']='underprediction';stated.add('measure')
    elif '과대' in text:f['measure']='overprediction';stated.add('measure')
    elif '편향' in text:f['measure']='bias';stated.add('measure')
    elif re.search(r'포함률|포함했|포함됐',text):f['measure']='coverage';stated.add('measure')
    elif re.search(r'구간\s*점수|범위\s*폭',text):f['measure']='range';stated.add('measure')
    elif re.search(r'평균\s*오차|정확도|오차',text):f['measure']='error';stated.add('measure')
    if re.search(r'그래프|시계열',text):f['view']='series';stated.add('view')
    elif re.search(r'표로|수치로',text):f['view']='high' if f['subset']!='all' else 'summary';stated.add('view')
    try:
        candidate,fields=common.interpret(text,f,methods=METHODS,default=DEFAULT,allow_clock=True,parse_reference=False)
        if {'subset','threshold','operator'}&fields:
            for key in ('subset','threshold','operator'):f[key]=candidate[key]
            stated.add('criteria')
            if 'view' not in stated:f['view']='high' if f['subset']!='all' else 'summary'
    except common.FocusIssue as exc:issues['criteria']=str(exc)
    return validate(f),stated,issues
