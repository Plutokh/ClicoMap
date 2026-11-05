"""Explicit target-date clock; no conversion of data age into forecast labels."""
from copy import deepcopy
import re

RELEASE=r'\s*(?:관측\s*자료|관측|자료)\s*지연\s*조건(?:을)?\s*(?:해제|취소)(?:해줘|해주세요|하고\s*기존\s*관측\s*입력\s*기준으로\s*비교해줘)?\s*[.!]?\s*'
DEFAULT=dict(horizon=2,assumption='calendar_availability',comparison_horizons=[1,2])


def validate(value):
    if not isinstance(value,dict) or set(value)!=set(DEFAULT) or type(value['horizon']) is not int or value['horizon'] not in (1,2) or value['assumption']!='calendar_availability' or value['comparison_horizons']!=[1,2]:
        raise ValueError('자료 시점은 전날 또는 이틀 전까지의 관측 조건으로 지정하세요.')
    return deepcopy(value)


def label(value):return '전날 관측까지' if validate(value)['horizon']==1 else '하루 지연 가정 · 이틀 전 관측까지'


def recognizes(text):
    return bool(re.search(r'(?:관측|자료).{0,24}(?:지연|늦)|(?:전날|전일).{0,12}(?:관측|자료).{0,16}(?:없|못|제외|누락|결측)|'
        r'(?:이틀|\d+\s*일)\s*전.{0,15}(?:관측|자료)|(?:하루|이틀|\d+\s*(?:일|시간))\s*(?:지연|늦)|'
        r'(?:지난\s*(?:주|달)|사흘|나흘|일주일|한\s*달).{0,15}(?:관측|자료)|'
        r'지연(?:이|은|는)?\s*(?:없|없이)',text))


def interpret(text,previous=None):
    """Return choice, explicitly stated flag, unresolved message; preserve old choice."""
    current=validate(previous) if previous else None
    if re.fullmatch(RELEASE,text):return dict(DEFAULT,horizon=1),True,None
    if re.search(r'지연\s*조건.{0,8}(?:해제|취소)',text):
        if re.search(r'하지\s*말|하지\s*않|안\s*(?:해|돼)|하지마',text):return current,False,None
        return current,False,'자료 지연 조건을 유지할지 해제할지 알려주세요. 질문·부정 표현만으로 기존 조건을 바꾸지 않습니다.'
    if recognizes(text) and re.search(r'아니|않|하지\s*말|안\s*(?:돼|되)',text):
        return current,False,'자료 시점에 부정 표현이 있어 마지막 사용 관측을 정할 수 없습니다. 전날까지인지 이틀 전까지인지 알려주세요.'
    if re.search(r'(?:지난\s*(?:주|달)|사흘|나흘|일주일|한\s*달).{0,15}(?:관측|자료)',text):
        return current,False,'그 시점의 입력으로 검증한 비교 원장은 없습니다. 전날 또는 이틀 전까지의 자료 조건을 선택해 주세요. 이전 조건으로 대신 계산하지 않습니다.'
    values=[]
    if re.search(r'지연(?:이|은|는)?\s*(?:없|없이)',text):values.append(1)
    for m in re.finditer(r'(하루|이틀|\d+)\s*(일|시간)?\s*(?:자료\s*)?(?:지연|늦)',text):
        amount={'하루':1,'이틀':2}.get(m[1],int(m[1]) if m[1].isdigit() else 0)
        if m[2]=='시간':
            if amount%24: return current,False,'일평균 자료의 비교입니다. 시간 단위 지연을 전날 또는 이틀 전 자료 사용 조건으로 다시 지정해 주세요.'
            amount//=24
        values.append(1+amount)
    for m in re.finditer(r'(이틀|하루|\d+\s*일)\s*전.{0,15}(?:관측|자료)',text):
        word=m[1].replace(' ','');values.append(2 if word=='이틀' else 1 if word=='하루' else int(word[:-1]))
    if re.search(r'(?:전날|전일).{0,12}(?:관측|자료).{0,16}(?:없|못|제외|누락|결측)',text):values.append(2)
    if re.search(r'(?:전날|전일)\s*(?:의\s*)?(?:관측(?:자료)?|자료)(?:을|를|만)?\s*(?:까지|사용(?:해|할))',text):values.append(1)
    if values:
        unique=set(values)
        if len(unique)>1:return current,False,'마지막 관측 시점이 서로 다르게 적혀 있습니다. 전날까지인지 이틀 전까지인지 하나로 알려주세요.'
        h=values[0]
        if h not in (1,2):return current,False,'현재 같은 날짜로 검증한 입력 시점은 전날까지와 이틀 전까지입니다. 그보다 오래된 자료의 점수로 대신 계산하지 않습니다. 하루 지연 또는 전날 관측까지 중 골라주세요.'
        return dict(DEFAULT,horizon=h),True,None
    if recognizes(text):return current,False,'얼마나 늦은 자료를 사용할까요? 하루 지연으로 이틀 전 관측까지 사용하거나, 전날 관측까지 사용하는 조건을 비교할 수 있습니다.'
    return current,False,None
