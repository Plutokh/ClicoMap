"""Resolve monthly rate settings and deltas against each selected saved rate."""

from dataclasses import asdict, dataclass
from decimal import Decimal
from math import isfinite
import re

from .pathway_target_adjustment import FACTOR, factor_amount, value_after


RATE_FIELDS={'가동률':'duty','참여율':'participation'}
RATE_VALUE=re.compile(r'(?<![\d.,])(?P<sign>[+−-])?\s*(?P<number>\d+(?:\.\d+)?)\s*(?:%|퍼센트)(?:\s*(?P<point>[pP]|포인트)(?![A-Za-z]))?')
_UP=r'(?:올려|올리|높여|높이|증가|상향|늘려|늘리|오르게)'
_DOWN=r'(?:낮춰|낮추|줄여|줄이|감소|하향|내려|내리|떨어지게)'
_DIRECTION=re.compile(rf'{_UP}|{_DOWN}')
_TO=re.compile(r'\s*(?:으로|로|까지|수준으로)')
_SHARE=r'(?:기존|현재|원래)(?:\s*(?:비율|가동률|참여율))?의\s*'
_BASE_SHARE=re.compile(_SHARE+r'$')
_UNCERTAIN=re.compile(r'대략|정도|초과|미만|이상|이하|약\s*\d|사이|또는|혹은|최소|최대|상한|하한|%\s*만큼만')
_RANGE_PREFIX=re.compile(r'\d+(?:\.\d+)?\s*(?:%|퍼센트|배)?\s*[~∼–-]\s*$')
_RESULT_QUESTION=re.compile(r'(?:올랐|내렸|늘었|줄었|높아졌|낮아졌|변경됐|변경했)(?:는지|나|어요|습니까)')
_RATE_REPLY_TAIL=re.compile(rf'\s*(?:(?:으로|로|까지|만큼|더)\s*)?(?:(?:{_UP}|{_DOWN}|바꿔|설정해|적용해)\s*)?(?:줘요?|주세요|이요|요|입니다|이에요)?\s*')


class RateQuestion(ValueError):
    def __init__(self,message,clause):
        super().__init__(message)
        self.clause=clause
        self.choices=['변경 취소']


@dataclass(frozen=True)
class RateChange:
    method: str
    amount: float
    direction: int = 0

    @property
    def relative(self):
        return self.method!='set'

    def record(self):
        return asdict(self)


def recognizes(text):
    number=RATE_VALUE.search(text)
    return bool(any(field in text for field in RATE_FIELDS) and (FACTOR.search(text) or number and
                (number['point'] or number['sign'] or _DIRECTION.search(text) or _BASE_SHARE.search(text[:number.start()]))))


def rate_reply(text):
    wording=text.strip().rstrip('.!?。！？')
    if prefix:=re.match(_SHARE,wording):
        wording=wording[prefix.end():]
    number=RATE_VALUE.match(wording) or FACTOR.match(wording)
    return bool(number and _RATE_REPLY_TAIL.fullmatch(wording[number.end():]))


def parse(text, clause):
    rates=list(RATE_VALUE.finditer(text))
    factors=list(FACTOR.finditer(text))
    if len(rates)+len(factors)!=1 or _UNCERTAIN.search(text) or _RESULT_QUESTION.search(text):
        raise RateQuestion('적용할 비율이나 변경 폭을 하나로 알려주세요. 예를 들어 “80%로”, “10%p 높여”, “10% 늘려”입니다.',clause)
    up,down=bool(re.search(_UP,text)),bool(re.search(_DOWN,text))
    if up and down:
        raise RateQuestion('비율을 올릴지 내릴지 하나로 알려주세요.',clause)
    direction=1 if up else -1 if down else 0
    operand=(rates or factors)[0]
    if _RANGE_PREFIX.search(text[:operand.start()]):
        raise RateQuestion('비율의 범위가 입력됐어요. 적용할 비율이나 변경 폭을 하나로 알려주세요.',clause)
    if factors:
        factor=factor_amount(factors[0])
        if not isfinite(factor) or factor<0:
            raise RateQuestion('0 이상의 배수 하나를 알려주세요.',clause)
        return RateChange('multiply',factor,direction)
    number=rates[0]
    amount=float(number['number'])
    signed=0 if not number['sign'] else 1 if number['sign']=='+' else -1
    destination=bool(_TO.match(text[number.end():]))
    if not isfinite(amount):
        raise RateQuestion('유한한 비율이나 변경 폭을 알려주세요.',clause)
    if number['point']:
        if destination or not (direction or signed) or direction and signed and direction!=signed:
            raise RateQuestion('퍼센트포인트는 기존 비율에 더하거나 뺄 차이입니다. 예를 들어 “10%p 높여”라고 입력해 주세요.',clause)
        return RateChange('add' if (direction or signed)>0 else 'subtract',amount,direction or signed)
    if _BASE_SHARE.search(text[:number.start()]):
        if signed:
            raise RateQuestion('기존 비율에 적용할 비중을 0 이상의 백분율로 알려주세요.',clause)
        return RateChange('set_percent',amount,direction)
    if destination or not direction and not signed:
        if signed or not 0<=amount<=100:
            raise RateQuestion('변경 후 적용할 비율을 0~100%로 알려주세요.',clause)
        return RateChange('set',amount,direction)
    if not direction or signed and signed!=direction:
        raise RateQuestion('기존 비율을 올릴지 내릴지, 또는 몇 %로 맞출지 알려주세요.',clause)
    return RateChange('increase_percent' if direction>0 else 'decrease_percent',amount,direction)


def adjusted_rate(before, edit):
    return value_after(Decimal(str(before))*100,edit['method'],edit['amount'])/100


def apply(policies, indices, field, change, clock, clause):
    edit=change.record()
    for policy in policies:
        for index in indices:
            old=policy[field][index]
            new=adjusted_rate(old,edit)
            if not 0<=new<=1:
                raise RateQuestion(f"{clock[index]} {policy['name']}의 기준 {old*100:g}%에서 적용하면 {new*100:g}%가 됩니다. 0~100% 범위에서 적용할 비율을 알려주세요.",clause)
            if change.direction*(new-old)<-1e-12:
                raise RateQuestion(f"{clock[index]} {policy['name']}의 기준은 {old*100:g}%입니다. 요청하신 증감 방향과 값이 달라 최종 비율을 확인해 주세요.",clause)
            policy[field][index]=new


def operand_label(edit):
    return {'add':'증가 폭 (%p)','subtract':'감소 폭 (%p)','increase_percent':'상대 증가율 (%)',
            'decrease_percent':'상대 감소율 (%)','multiply':'기존 비율의 배수','set_percent':'기존 비율 대비 비중 (%)'}[edit['method']]
