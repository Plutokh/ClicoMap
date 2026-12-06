"""Read a single health sensitivity input from the user's actual wording."""

import math
import re


LABELS = {'exposure': '연평균 인구가중 PM2.5 변화', 'risk': 'PM2.5 10µg/m³당 위험비',
          'valuation': '2024년 가격의 통계적 사망위험 가치', 'reset': '공개 사례 가정으로 복원'}
_NUM = r'(?<![\d.,+\-−])(?P<value>[+\-−]?\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|[.,]\d)'
_PM_UNIT = r'(?:µ|μ|u)g\s*/\s*m(?:³|\^?3)|㎍\s*/\s*㎥'
_TOWARD = r'(?:감소|감축|줄어|줄면|줄이|내려|하락|증가|늘어|늘면|올라|상승)'
_VALUE_NAME = r'(?:통계적\s*)?(?:사망\s*(?:위험\s*)?가치|생명\s*가치|VSL)(?:\s*\(\s*VSL\s*\))?'
_RISK_NAME = r'위험비|\bHR\b'
_RESET = re.compile(r'(?:원래|기존|공개\s*사례|기준)\s*(?:값|가정|입력|값과\s*가정)(?:으로|로)?\s*(?:복원|돌려|되돌|돌아)',re.I)
_EDIT = re.compile(r'민감도|가정|변경|바꿔|다시\s*계산|달라|줄면|줄어|늘면|늘어|감소하면|증가하면|어떻게\s*되', re.I)
_EXPOSURE = re.compile(r'PM\s*2[.]5|초미세먼지',re.I)
_DELTA = re.compile(rf'{_NUM}\s*(?:{_PM_UNIT})(?:\s*(?P<direction>{_TOWARD}))?',re.I)
_RISK = re.compile(rf'(?:{_RISK_NAME})(?:는|을|를|이|가|만|:)?\s*(?:PM\s*2[.]5\s*)?(?:10\s*(?:{_PM_UNIT})\s*(?:당|기준)\s*)?{_NUM}\s*배?',re.I)
_VALUATION = re.compile(rf'{_VALUE_NAME}(?:\s*\(\s*2024\s*년\s*가격\s*\))?(?:는|을|를|이|가|만|:)?\s*(?:명당\s*)?{_NUM}\s*(?P<currency>억\s*원|백만\s*원|만\s*원|원)(?:\s*/\s*명)?',re.I)
_SCOPE_CONFLICT = re.compile(r'(?<!\d)(?:[2-9]|[1-9]\d)\s*년\s*(?:간|동안)|(?:이틀|사흘|\d+\s*(?:일|주|개월))(?:간|동안|정책|효과)?|어린이|아동|전체\s*주민|전\s*연령|오존|\b(?:NOx|SOx|O3|NH3|VOC)\b|예산|지원금|B/C|\d+\s*%',re.I)
_PRICE = re.compile(r'(20\d{2})\s*년(?:도)?\s*(?:의\s*)?(?:가격|기준\s*가격|기준)')
_RISK_INCREMENT = re.compile(rf'(\d+(?:\.\d+)?)\s*(?:{_PM_UNIT})\s*(?:당|증가)',re.I)
_HEDGED = re.compile(r'\s*(?:이상|이하|초과|미만|[~～∼]|(?:에서|,|와|과|및|또는)\s*\d|말고|아니라)')
_NEGATIVE = re.compile(r'(?:으로|로|가|이|는|은|이라고)?\s*(?:바꾸지|변경하지|가정하지|적용하지|쓰지|사용하지|않|아니)')


def _float(text):
    value=float(text.replace(',','').replace('−','-'))
    if not math.isfinite(value):
        raise ValueError('비교에 쓸 숫자 하나를 알려주세요.')
    return value


def command(text):
    """Return the one explicit sensitivity field, or ask for the missing measure."""
    if match:=_RESET.search(text):
        if _SCOPE_CONFLICT.search(text):
            raise ValueError('공개 사례의 입력으로 돌아갈지, 새 대상·기간의 평가 자료를 정리할지 알려주세요.')
        return dict(key='reset',value=None,quote=match[0])
    concern = bool(_EDIT.search(text) or _DELTA.search(text) or _VALUATION.search(text) or _RISK.search(text))
    wants_exposure = _EXPOSURE.search(text) and re.search(r'연평균|인구\s*가중|노출|농도',text)
    requested = [kind for kind,mentioned in (('exposure',wants_exposure),('risk',re.search(_RISK_NAME,text,re.I)),
                                             ('valuation',re.search(_VALUE_NAME,text,re.I))) if mentioned]
    if not requested or not concern:
        return None
    # Risk's dose unit may also name PM2.5; only a signed exposure change counts
    # as an additional requested variable in this case.
    if 'exposure' in requested and len(requested)>1 and not any(m['direction'] for m in _DELTA.finditer(text) if not re.match(r'\s*당',text[m.end():])):
        requested.remove('exposure')
    if _SCOPE_CONFLICT.search(text) or any(age!='65' or suffix!='이상' for age,suffix in re.findall(r'(\d+)\s*세\s*(이상|이하|미만)?',text)):
        raise ValueError('이 비교의 연간·65세 이상 뇌혈관 사망 범위를 유지해, 바꿀 입력 하나와 값을 알려주세요.')
    if len(requested)!=1:
        raise ValueError('어느 입력 하나를 바꿀까요? 연평균 PM2.5 변화, 위험비, 2024년 가격의 사망위험 가치를 따로 비교할 수 있습니다.')
    key=requested[0]
    pattern={'exposure':_DELTA,'risk':_RISK,'valuation':_VALUATION}[key]
    candidates=list(pattern.finditer(text))
    if len(candidates)!=1 or any(_HEDGED.match(text,m.end()) for m in candidates):
        examples={'exposure':'연평균 PM2.5 1.5µg/m³ 감소로 가정', 'risk':'위험비를 1.04로 변경',
                  'valuation':'사망위험 가치를 10억원/명으로 변경'}
        raise ValueError('비교에 쓸 값과 단위를 하나 알려주세요. 예 · '+examples[key]+'.')
    candidate=candidates[0]
    if _NEGATIVE.match(text[candidate.end():]):
        raise ValueError('그 값을 적용할지, 공개 사례 값으로 돌아갈지 알려주세요.')
    value=_float(candidate['value'])
    if key=='exposure':
        if not re.search(r'연\s*평균|연간\s*노출',text):
            raise ValueError('이 건강식에 적용할 연평균 PM2.5 변화인지 확인해 주세요.')
        direction=candidate['direction'] or ''
        if direction:
            if candidate['value'].startswith(('+','-','−')):
                raise ValueError('부호가 있는 농도차와 증감 표현 중 하나로 알려주세요.')
            value=-value if re.search(r'감소|감축|줄|내려|하락',direction) else value
        elif value!=0 and not candidate['value'].startswith(('+','-','−')):
            raise ValueError('농도가 오르는지 내려가는지 함께 알려주세요.')
    elif key=='risk':
        if any(float(amount)!=10 for amount in _RISK_INCREMENT.findall(text)):
            raise ValueError('PM2.5 10µg/m³당 위험비를 알려주세요.')
    else:
        if any(year!='2024' for year in _PRICE.findall(text)):
            raise ValueError('2024년 가격으로 환산한 사망위험 가치를 알려주세요.')
        if re.match(r'\s*/',text[candidate.end():]):
            raise ValueError('통계적 사망 위험 1명 감소에 해당하는 2024년 가격의 가치를 알려주세요.')
        units={'원':1e-6,'만원':0.01,'백만원':1,'억원':100}
        value*=units[re.sub(r'\s','',candidate['currency'])]
    return dict(key=key,value=value,quote=candidate[0])
