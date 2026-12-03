"""Derive command values from original spans, never from generated numbers."""
from fractions import Fraction
import re

from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import read_cost


WORDS={'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10,
       '일':1,'이':2,'삼':3,'사':4,'오':5,'육':6,'칠':7,'팔':8,'구':9,'십':10}
RATIO=re.compile(r'(?<![A-Za-z\d./])(?P<number>[+-]?\d+(?:\.\d+)?(?:\s*/\s*\d+)?|'+ '|'.join(WORDS)+r')\s*배')
MONEY=re.compile(r'(?P<number>'+MONEY_NUM+r')\s*(?:원|억)')
OTHER_NUMBER=re.compile(r'[+-]?\d[\d,.]*(?:\s*/\s*\d+)?\s*(?:년|개월|월|일|시간|대|회|%|µg|ug|kg|톤|km|원|억|배)')
NUMBER=re.compile(r'[+-]?\d[\d,]*(?:\.\d+)?(?:\s*/\s*\d+)?')
POLLUTANT=re.compile(r'PM\s*(?:2[.]5|10)|NO2|SO2|CO2',re.I)
OTHER_CHANGE=re.compile(r'(?=((?:환급|예약|공지|확정|지급일|분할\s*지급|운영일|요일|주말|평일|가동시간|운영비|일당|대수|발동\s*기준|농도\s*기준|평가기간)'
                        r'[^.!?;\n]{0,22}(?:바꾸|바꿔|변경|추가|앞당|늦추|줄여|늘려|중단|제외|빼줘|없애)))')
RELATIVE=re.compile(r'(?:지금|현재|기존|앞서|아까|이전)(?:의|에)?\s*(?:값|배수|가중치|비중|예산|금액|부담)|'
                    r'그\s*(?:비중|배수|가중치|예산)|(?:지금|현재|기존)(?:의|보다|대비)')


def quote_span(text,quote):
    if not isinstance(quote,str) or not quote or len(quote)>240:
        raise ValueError('원문 근거 문구를 확인하지 못했습니다.')
    found=[match.span() for match in re.finditer(re.escape(quote),text)]
    if len(found)!=1:
        raise ValueError('변경할 값을 원문의 한 구절로 확인해 주세요.')
    return found[0]


def scalar(text,change):
    """Return a grounded value and the exact numeric span inside its quote."""
    start,_=quote_span(text,change['quote'])
    quote=change['quote']
    if re.search(r'\d[eE][+-]?\d',quote):
        raise ValueError('지수 표기 대신 값과 단위를 풀어서 확인해 주세요.')
    mode=change['mode']
    ratio=change['field']=='response_weight_ratio' or mode=='scale'
    pattern=RATIO if ratio else MONEY
    matches=list(pattern.finditer(quote))
    half=ratio and quote.strip() in ('반','절반','반으로','절반으로')
    unitless=ratio and re.fullmatch(r'[+-]?\d+(?:\.\d+)?(?:\s*/\s*\d+)?',quote.strip())
    if half:
        value=Fraction(1,2);span=(start,start+len(quote))
        if mode=='absolute' and not re.search(r'평상시|평소|기준\s*밖',text[max(0,start-45):start]):
            raise ValueError('절반이 현재 비중의 절반인지 확인해 주세요.')
    elif unitless and re.search(r'가중치|비중|부담\s*배수',text[max(0,start-35):start+len(quote)+15]):
        value=Fraction(quote.strip().replace(' ',''));span=(start,start+len(quote))
    elif len(matches)==1:
        match=matches[0]
        if ratio:
            number=match['number'].replace(' ','')
            value=Fraction(WORDS[number]) if number in WORDS else Fraction(number)
        else:
            value,issue=read_cost('예산 '+match.group(),'예산')
            if issue or value is None:
                raise ValueError(issue or '예산 금액을 확인하지 못했습니다.')
            value=Fraction(value)
        span=(start+match.start(),start+match.end())
    else:
        raise ValueError('배수나 예산을 한 값으로 확인해 주세요.')
    # A broad quote cannot hide a second unsupported numeric edit.
    if any(not (span[0]<=start+m.start() and start+m.end()<=span[1]) for m in NUMBER.finditer(quote)):
        raise ValueError('한 입력값의 근거에 다른 수치 변경이 섞여 있습니다.')
    if mode=='scale':
        basis=change['basis_quote']
        basis_start,basis_end=quote_span(text,basis)
        if not RELATIVE.search(basis) or min(abs(basis_end-span[0]),abs(span[1]-basis_start))>80:
            raise ValueError('몇 배로 바꿀 기준이 현재 값인지 확인해 주세요.')
        if change['field']=='budget_krw' and not re.search(r'예산|금액|총액|돈',basis):
            raise ValueError('예산 배율의 기준 금액을 원문에서 확인해 주세요.')
        if change['field']=='response_weight_ratio' and re.search(r'예산|금액|총액|돈',basis) and not re.search(r'가중치|비중|배수|부담',basis):
            raise ValueError('예산과 부담 비중의 배율 기준을 구분해 주세요.')
        if unitless and not re.search(r'(?:의|보다|대비)\s*$',text[max(0,span[0]-30):span[0]]) and not re.search(r'곱|배',text[span[1]:span[1]+12]):
            raise ValueError('단위 없는 새 가중치와 현재 값에 곱할 계수를 구분해 주세요.')
        if re.search(r'평소|평상시|기준\s*밖',text[max(basis_end,span[0]-30):span[0]]):
            raise ValueError('평상시 시행 대비 배수는 현재 값에 곱하지 않고 absolute로 적용합니다.')
    elif mode!='absolute':
        raise ValueError('지원하는 변경 방식인지 확인해 주세요.')
    elif ratio and (not unitless or re.search(r'(?:의|보다|대비)\s*$',text[max(0,span[0]-50):span[0]])) and RELATIVE.search(text[max(0,span[0]-50):span[0]]) and not re.search(
            r'평상시|평소|기준\s*밖|말고|아니라',text[max(0,span[0]-50):span[0]]):
        raise ValueError('현재 값의 몇 배인지, 새 배수 자체인지 확인해 주세요.')
    if change['field']=='budget_krw' and re.search(r'일당|하루|운영비|단가|예약금|환급',text[max(0,span[0]-15):span[0]]):
        raise ValueError('총예산과 조치별 운영비를 구분해 주세요.')
    return value,span


def complete(text,spans):
    pollutant_spans=[m.span() for m in POLLUTANT.finditer(text)]
    for match in NUMBER.finditer(text):
        if any(a<=match.start() and match.end()<=b for a,b in spans):
            continue
        if any(a<=match.start() and match.end()<=b for a,b in pollutant_spans):
            continue
        # Old values in an explicit correction are references, not new inputs.
        if re.match(r'\s*(?:배|원|억원|만원)?\s*(?:이|가|은|는)?\s*(?:말고|아니라|에서)',text[match.end():]):
            continue
        # One-day normalization defines the preference unit, not a schedule edit.
        if match.group()=='1' and re.match(r'\s*일',text[match.end():]) and re.search(r'평상시|평소|미대응|놓치|시행',text):
            continue
        raise ValueError(f'원문의 수치 “{match.group()}”가 변경 또는 유지 근거에 연결되지 않았습니다. 배수·예산 변경이면 changes에 포함하고, 다른 조건이면 unsupported_changes에 해당 구절을 넣으세요.')
    for match in OTHER_CHANGE.finditer(text):
        if re.search(r'그대로|유지|바꾸지|변경하지',match[1]):
            continue
        raise ValueError('기간·예약·운영 조건도 함께 바꾸려는지 확인해 주세요.')


def references(text,budget,weight):
    """An explicitly unchanged amount still has to match the saved model input."""
    spans=[]
    for match in MONEY.finditer(text):
        prefix=text[max(0,match.start()-15):match.start()]
        tail=text[match.end():match.end()+20]
        if not re.search(r'예산|총액',prefix) or not re.search(r'그대로|유지|바꾸지',tail):
            continue
        amount,issue=read_cost('예산 '+match.group(),'예산')
        if issue or amount!=budget:
            raise ValueError('유지한다고 적은 예산과 현재 확정 예산이 다릅니다.')
        spans.append(match.span())
    return spans


def options(text):
    """Closed source spans for model arguments; no generated paraphrase is needed."""
    quotes=[]
    spans=[]
    for pattern in (RATIO,MONEY):
        for match in pattern.finditer(text):
            quotes.append(match.group());spans.append(match.span())
    for match in re.finditer(r'절반|반으로',text):
        quotes.append(match.group())
    for match in NUMBER.finditer(text):
        if any(a<=match.start() and match.end()<=b for a,b in spans):
            continue
        if re.search(r'가중치|비중|부담\s*배수',text[max(0,match.start()-35):match.end()+15]):
            quotes.append(match.group())
    bases=list(dict.fromkeys(match.group() for match in RELATIVE.finditer(text)))
    clauses=[piece.strip() for piece in re.split(r'[，;]|,(?=\s)|[.!?](?=\s|$)',text) if piece.strip()]
    fragments=list(dict.fromkeys([text[:160],text[-160:],*[piece for piece in clauses if len(piece)<=160]]))
    return list(dict.fromkeys(quotes)),bases,fragments
