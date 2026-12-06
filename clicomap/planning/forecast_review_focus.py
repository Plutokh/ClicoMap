"""Provider-independent, explicit retrospective display and scoring criteria."""
from copy import deepcopy
import math
import re

LEGACY_METHODS={
    'hybrid_raw':'기존 중심·Timestral 원시 범위',
    'hybrid_cqr':'기존 중심·보정 범위',
    'head_cqr':'출력부 미세조정·보정',
    'timestral_pm':'Timestral PM 단독',
    'timestral_gas':'Timestral PM·가스',
    'boosted_pm':'비선형 회귀 PM·보정',
    'boosted_gas':'비선형 회귀 PM·가스·보정',
}
METHODS={**LEGACY_METHODS,'head_native':'Timestral 출력부 학습·원시','head_native_cqr':'Timestral 출력부 학습·보정'}
METHODS['head_cqr']='기존 중심·학습 범위·보정'
DEFAULT=dict(subset='all',threshold=None,operator=None,measure='error',reference='hybrid_cqr',view='summary')
ALL=r'전체\s*(?:관측|날짜|사례|오차|평균|포함률)|전체\s*기간(?:의)?\s*(?:오차|정확|과소|포함|범위|관측)|평균\s*(?:정확도|오차)|일반적인\s*날'
THRESHOLDS=re.compile(r'(?<![A-Za-z0-9.])(-?\d+(?:[.]\d+)?)\s*(?:µg\s*/\s*m(?:³|3)|μg\s*/\s*m(?:³|3)|ug\s*/\s*m3)?\s*(?:을|를|보다)?\s*(초과|이상|넘|미만|이하|높|낮)',re.I)
OPERATORS={'초과':'gt','넘':'gt','이상':'ge','미만':'lt','이하':'le','높':'gt','낮':'lt'}


class FocusIssue(ValueError):
    def __init__(self,message,keys):
        super().__init__(message);self.keys=list(keys)


def compare_count_request(text):
    matches=list(THRESHOLDS.finditer(text))
    if len(matches)!=2:
        return None
    first,second=matches
    if re.fullmatch(r'\s*(?:에서|대신|말고)\s*',text[first.end():second.start()]) and re.search(
            r'(?:관측|해당|초과|고농도|채점\s*대상)\s*(?:일\s*수|건수|개수|날짜\s*수)|몇\s*(?:일|건|개)',text[second.end():]):
        return dict(threshold=float(first[1]),operator=OPERATORS[first[2]])
    return None


def validate(value,*,methods=None):
    methods=METHODS if methods is None else methods
    if not isinstance(value,dict) or set(value)!=set(DEFAULT):raise ValueError('검토할 관측 기준·단위·지표·방법을 확인하세요.')
    f=deepcopy(value)
    for key in ('subset','measure','reference','view'):
        if not isinstance(f[key],str):raise FocusIssue('검토 기준·지표·예측 방법의 형식을 확인하세요. '+key,[key])
    if f['subset'] not in ('all','P80','absolute','onset'):raise FocusIssue('지원하는 관측 기준을 선택하세요.',['subset'])
    if f['measure'] not in ('error','underprediction','overprediction','bias','coverage','range'):raise FocusIssue('지원하는 지표를 선택하세요.',['measure'])
    if f['reference'] not in methods:raise FocusIssue('지원하는 예측 방법을 선택하세요.',['reference'])
    if f['view'] not in ('summary','high','series'):raise FocusIssue('표·고농도·그래프 보기 중 선택하세요.',['view'])
    if f['subset'] in ('absolute','onset'):
        if type(f['threshold']) not in (int,float) or not math.isfinite(f['threshold']) or not 0<=f['threshold']<=1000 or f['operator'] not in ('gt','ge','lt','le'):
            raise FocusIssue('농도 기준은0~1000µg/m³의 유한한 값과 초과/이상/미만/이하 조건으로 명시하세요.',['threshold','operator'])
        f['threshold']=float(f['threshold'])
    elif f['subset']=='P80':
        if f['threshold'] is not None or f['operator'] not in ('gt','ge','lt','le'):raise FocusIssue('과거P80 기준의 비교 방향을 명시하고 별도 절대 농도 기준을 섞지 않습니다.',['threshold','operator'])
    elif f['threshold'] is not None or f['operator'] is not None:raise ValueError('전체 관측 기준에 별도 농도 조건을 섞지 않습니다.')
    return f


def interpret(text,previous=None,*,methods=None,default=None,allow_clock=False,parse_reference=True):
    methods=METHODS if methods is None else methods
    default=DEFAULT if default is None else default
    reset=bool(re.search(r'검토\s*기준\s*초기화',text))
    f=deepcopy(default) if reset or previous is None else validate(previous,methods=methods)
    clock_release=bool(re.fullmatch(r'\s*(?:관측\s*자료|관측|자료)\s*지연\s*조건(?:을)?\s*'
        r'(?:해제|취소)(?:해줘|해주세요|하고\s*기존\s*관측\s*입력\s*기준으로\s*비교해줘)?\s*[.!]?\s*',text))
    clock_change=bool(re.search(
        r'(?:전날|전일).{0,15}(?:관측|자료).{0,20}(?:없|못|누락|결측|제외|빼)|'
        r'(?:이틀|[2-9]\s*일)\s*전.{0,18}(?:관측|자료|PM)|'
        r'(?:관측|자료|입력).{0,20}(?:하루|이틀|\d+\s*(?:일|시간)).{0,12}(?:늦|지연)|'
        r'(?:관측|자료).{0,12}지연',text,re.I))
    if clock_change and not clock_release and not allow_clock:
        raise FocusIssue('관측자료의 지연·제외 조건을 확인했습니다. 현재 대화의 비교 원장은 전날 관측을 사용하는 기준이며, 이 조건을 바꾼 연구 결과는 아직 이 답변에 연결되지 않았습니다. '
            '지연 조건을 생략한 정확도·포함률로 대신 답하지 않습니다. 기존 기준으로 보려면 “관측자료 지연 조건을 해제하고 기존 관측 입력 기준으로 비교해줘”라고 알려주세요.',['input_clock'])
    if re.search(r'(?:평일|주말|공휴일|[월화수목금토일]요일).{0,8}(?:만|제외|빼고)',text):raise FocusIssue('요일·공휴일의 선택 조건은 이번 채점 기준에 아직 연결되지 않았습니다. 이 조건을 생략해 계산하지 않습니다. 별도 날짜 범위를 정하거나 전체 관측을 보겠다고 알려주세요.',['subset'])
    unknown=re.search(r'LSTM|GRU|ARIMA|Prophet|Chronos|TimesFM',text,re.I)
    if unknown and parse_reference:raise FocusIssue(unknown[0]+'의 검증된 예측은 현재 비교 원장에 없습니다. 지원하는 예측 방법을 명시해 주세요.',['reference'])
    stated=set(DEFAULT) if reset else set()
    if clock_release:stated.add('input_clock')
    thresholds=list(THRESHOLDS.finditer(text))
    for match in thresholds:
        prefix=text[max(0,match.start()-25):match.start()]
        if re.search(r'표본|사례수|개수|건수|일수|비용|예산|참여율|확률',prefix) and not re.search(r'농도|PM\s*2[.]5|고농도',prefix,re.I):
            raise FocusIssue('관측 건수·비율 조건을 농도 임계값으로 사용하지 않습니다. 농도 기준과 자료 개수 조건을 구분해 주세요.',['threshold','operator'])
        if re.search(r'^\s*(?:(?:은|는|이|가)\s*)?(?:아닌|아니|않|지\s*않)',text[match.end():]):raise FocusIssue('부정 표현이 있는 농도 기준입니다. 원하는 초과/이상/미만/이하 조건을 직접 알려주세요.',['threshold','operator'])
    missing_direction=list(re.finditer(r'(?:농도|고농도)\s*(?:기준)?\s*(-?\d+(?:[.]\d+)?)(?![\d.])',text))
    if not thresholds and any(not re.match(r'\s*(?:년|월|일|[-./]\d)',text[m.end():]) for m in missing_direction):raise FocusIssue('농도값의 초과/이상/미만/이하 방향을 함께 알려주세요. 숫자만으로 채점 대상을 정하지 않습니다.',['threshold','operator'])
    declared={(float(m[1]),OPERATORS[m[2]]) for m in thresholds}
    if len(thresholds)==2:
        old,new=thresholds
        connector=text[old.end():new.start()]
        tail=text[new.end():]
        edit=re.match(r'\s*(?:(?:으)?로\s*)?(?:바꾸|바꿔|바꿀|변경|수정)',tail)
        if re.fullmatch(r'\s*(?:에서|대신|말고)\s*',connector) and edit and not re.match(r'\s*(?:하)?지\s*(?:않|말|마)',tail[edit.end():]):
            compare = compare_count_request(text)
            if compare and not 0<=compare['threshold']<=1000:
                raise FocusIssue('변경 전 농도 기준도 0~1000µg/m³로 알려주세요.',['threshold','operator'])
            if not compare and previous is not None and (f['threshold'],f['operator'])!=(float(old[1]),OPERATORS[old[2]]):
                raise FocusIssue('말씀하신 변경 전 농도 기준이 현재 조건과 다릅니다. 새로 적용할 농도 기준을 직접 알려주세요.',['threshold','operator'])
            declared={(float(new[1]),OPERATORS[new[2]])}
    p80=bool(re.search(r'P80(?!\d)',text,re.I));onset=bool(re.search(r'급상승|급하강',text));fall='급하강' in text
    if len(declared)>1:raise FocusIssue('서로 다른 농도 기준이 있습니다. 먼저 비교할 기준 하나를 알려주세요. 다른 기준을 생략하지 않습니다.',['threshold','operator'])
    if p80 and (declared or onset):raise FocusIssue('과거P80 초과와 절대 농도·급상승 기준을 구분해 주세요. 농도 기준의 교차는 명시한 절대 농도로 확인합니다.',['threshold','operator'])
    if declared:
        threshold,operator=next(iter(declared));f.update(subset='onset' if onset else 'absolute',threshold=threshold,operator=operator)
        stated.update(('subset','threshold','operator'))
        if onset and ((fall and operator in ('gt','ge')) or (not fall and operator in ('lt','le'))):raise FocusIssue('농도 기준과 상승/하강 방향이 다릅니다. 관측 조건을 다시 알려주세요.',['threshold','operator'])
    elif p80:
        direction=re.search(r'P80\s*(?:기준)?\s*(초과|이상|미만|이하)',text,re.I)
        f.update(subset='P80',threshold=None,operator={'초과':'gt','이상':'ge','미만':'lt','이하':'le'}[direction[1]] if direction else 'gt');stated.update(('subset','threshold','operator'))
    elif onset:
        if f['subset']=='P80':raise FocusIssue('P80 기준 급상승/급하강의 정의가 필요합니다. 절대 농도 기준을 알려주세요.',['threshold','operator'])
        direction=('lt','le') if fall else ('gt','ge')
        if f['threshold'] is not None and f['operator'] not in direction:raise FocusIssue('앞선 농도 기준과 상승/하강 방향이 다릅니다. 같은 임계값의 초과/이상/미만/이하 중 진입할 조건을 알려주세요.',['threshold','operator'])
        f.update(subset='onset',threshold=f['threshold'] if f['threshold'] is not None else 35.,operator=f['operator'] if f['threshold'] is not None else direction[0]);stated.add('subset')
    elif '고농도' in text:
        if f['subset'] not in ('absolute','P80'):f.update(subset='absolute',threshold=35.,operator='gt')
        stated.add('subset')
    elif re.search(ALL,text):f.update(subset='all',threshold=None,operator=None);stated.update(('subset','threshold','operator'))
    before=f['measure']
    if '과소' in text and '과대' in text:f['measure']='bias'
    elif '과소' in text:f['measure']='underprediction'
    elif '과대' in text:f['measure']='overprediction'
    elif '편향' in text:f['measure']='bias'
    elif re.search(r'포함|범위.*(?:안|밖)',text):f['measure']='coverage'
    elif re.search(r'구간\s*점수|평균\s*폭|구간\s*폭|범위\s*폭',text):f['measure']='range'
    elif re.search(r'오차|정확|얼마나.*맞',text):f['measure']='error'
    if f['measure']!=before or re.search(r'과소|과대|편향|포함|오차|정확|구간\s*점수|범위\s*폭',text):stated.add('measure')
    if re.search(r'그래프|시계열|날짜별|일별',text):f['view']='series';stated.add('view')
    elif 'subset' in stated or 'measure' in stated or re.search(r'표로|수치로',text):
        f['view']='high' if f['subset']!='all' else 'summary';stated.add('view')
    if not parse_reference:return validate(f,methods=methods),stated
    compact=re.sub(r'\s+','',text).lower();references=[key for key,label in methods.items() if re.sub(r'\s+','',label).lower() in compact]
    if re.search(r'Timestral.{0,15}가스',text,re.I):references.append('timestral_gas')
    elif re.search(r'Timestral.{0,15}(?:PM\s*단독|PM만|단독)',text,re.I):references.append('timestral_pm')
    if re.search(r'비선형.{0,15}가스',text):references.append('boosted_gas')
    if re.search(r'출력부\s*(?:미세조정|학습)|파인\s*튜닝|fine[- ]?tun',text,re.I):
        references.append('head_cqr' if re.search(r'기존\s*중심|중심\s*고정',text) else 'head_native_cqr' if '보정' in text else 'head_native')
    references=set(references)
    if len(references)>1:
        if '비교' not in text:raise FocusIssue('요약의 기준으로 삼을 예측 방법 하나를 선택해 주세요. 여러 방법의 표는 함께 제공합니다.',['reference'])
        f['reference']=default['reference']
    elif references:f['reference']=next(iter(references))
    if references:stated.add('reference')
    return validate(f,methods=methods),stated


def infer(text,previous=None):return interpret(text,previous)[0]


def label(f,*,methods=None):
    f=validate(f,methods=methods)
    if f['subset']=='all':return '전체 유효 관측'
    if f['subset']=='P80':return '과거 지역P80 '+{'gt':'초과','ge':'이상','lt':'미만','le':'이하'}[f['operator']]
    comparison={'gt':'초과','ge':'이상','lt':'미만','le':'이하'}[f['operator']];cut=f"{f['threshold']:g}µg/m³"
    previous={'gt':'이하','ge':'미만','lt':'이상','le':'초과'}[f['operator']]
    return ('전일 '+cut+' '+previous+' → 당일 '+cut+' '+comparison) if f['subset']=='onset' else '관측 '+cut+' '+comparison


def mask(part,f,*,methods=None):
    f=validate(f,methods=methods)
    if f['subset']=='all':return part.observed.notna()
    if f['subset']=='P80':return getattr(part.observed,f['operator'])(part.training_p80)
    crossed=getattr(part.observed,f['operator'])(f['threshold'])
    if f['subset']=='onset':crossed&=getattr(part.previous,{'gt':'le','ge':'lt','lt':'ge','le':'gt'}[f['operator']])(f['threshold'])
    return crossed
