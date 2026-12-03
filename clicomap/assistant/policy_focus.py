"""Positive requested policy scope, independent of physical eligible stock."""
import re

TEXT={'execution_focus','execution_vehicle','execution_scope'}
LABELS={'execution_focus':'사용자가 비교하려는 정책 종류','execution_vehicle':'명시한 차량 종류','execution_scope':'자동 배분 두 후보와 다른 기술 요청'}
OTHER_TECH=r'화물차|트럭|히트펌프|열펌프|LPG|등유|화목|펠릿|연탄|지역난방|기름\s*보일러|전기\s*보일러|단열|창호|리모델링|공기정화|공기청정|정화시설|환기|전동화|전기차|전기버스|수소|조기\s*폐차|산업용|공장|공공청사|중앙\s*난방|살수|도로\s*청소|노면|조리|음식점|축산|축사|분뇨|비료|밑거름|추비|퇴비|항만|육상전력'

def outside_menu(text):
    from .scope_waivers import affirmative_tail
    return any(not affirmative_tail(text,m.end()) for m in re.finditer(OTHER_TECH,text,re.I))

def validate(fields):
    if fields.get('execution_focus') not in (None,'vehicle','boiler','both'):raise ValueError('비교할 정책 종류를 확인하세요.')
    if fields.get('execution_vehicle') not in (None,'truck'):raise ValueError('명시한 차량 종류를 확인하세요.')
    if fields.get('execution_scope') not in (None,'outside_supported_menu'):raise ValueError('질문한 기술과 자동 배분 후보의 범위를 확인하세요.')

def vehicle(text):
    for match in re.finditer('화물차|트럭',text):
        after=text[match.end():match.end()+20]
        if not re.match(r'\s*(?:은|는|을|를|이|가)?\s*(?:제외|말고|빼|아니라|아니고)',after):return 'truck'
    return None

def extract(text):
    if outside_menu(text):return None
    nouns={'boiler':r'(?:LNG\s*)?보일러','vehicle':r'버스(?!\s*(?:정류장|정류소|정거장|승강장|쉘터))|차량\s*장치|PM.?NOx\s*장치'}
    active=[]
    for key,pattern in nouns.items():
        for match in re.finditer(pattern,text,re.I):
            after=text[match.end():match.end()+24]
            if re.match(r'\s*(?:(?:지원|사업)\s*)?(?:예산|전용|지원금|재원)|\s*[\d,]+(?:천|백|십|만|억|조|원)',after):continue
            if re.match(r'\s*(?:은|는|을|를|이|가|에|에는)?\s*(?:제외|빼|말고|아니라|아니고|하지\s*말|쓰면\s*안|지원하지|사용하지)',after):continue
            active.append(key);break
    if not active:return None
    if len(set(active))==1 and re.search(r'다른\s*정책도|정책\s*조합|포트폴리오',text) and not re.search(r'(?:보일러|버스|차량\s*장치).{0,8}(?:만|단독)',text):return None
    if re.search(r'(?:버스|차량\s*장치|보일러)\s*(?:도|를|을)?\s*(?:다시\s*)?(?:포함|추가|허용)',text):return 'both'
    return 'both' if len(set(active))==2 else active[0]
