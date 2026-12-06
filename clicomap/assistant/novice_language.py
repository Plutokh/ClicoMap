"""Conservative extractions from novice phrasing, with explicit ambiguity."""
import re
from .extraction_grounding import NUM,MONEY_NUM,money_amounts,number_value,find_money


class InputIssue(str):
    def __new__(cls,message,*keys):
        obj=super().__new__(cls,message);obj.input_keys=keys;return obj


def budget(text):
    """Return a single spending limit, never a fee or one of several amounts."""
    values=money_amounts(text)
    units=r'(?:가구|대|개소|기|업체|사업장|시설|구간)'
    unit_price=bool(re.search(rf'{units}\s*당|단가|원\s*/\s*{units}|원씩',text))
    if not unit_price and re.search(r'까지만|한도|상한|최대|만\s*쓰',text):
        support=find_money(text,r'(?:(?:공공\s*)?지원금(?:\s*합계)?|보조금(?:\s*합계)?)')
        if support is not None:return support
    if len(set(values)) == 1 and not unit_price:
        prospective = (r'(?:내년|올해|금년|다음\s*해)\s*(?:에\s*쓸\s*)?'
                       r'(?:대기\s*질\s*|미세먼지\s*|대기오염\s*)?사업\s*비')
        if not re.search(r'집행(?:액|한)|결산|실지급|국비|도비|시비|군비|구비|자부담', text):
            if (amount := find_money(text, prospective)) is not None:
                return amount
    from .funding_intake import reservations

    if reservations(text):
        return None
    spending=bool(re.search(r'쓸|쓰(?:려|는|면|고|기|지|겠|느)|투입|지원|배분|사업|계획|정책',text))
    if not spending or unit_price or re.search(r'전기요금|전기료|연료비|운영비|초기비|설치비|민간\s*부담|수입|수익|이자|단가|요금이',text):return None
    if len(values)==1 and re.search('('+MONEY_NUM+r')\s*(?:원|억)\s*(?:을|를|으로|짜리|까지|이하|만|에|투입|지원)',text):return values[0]
    return None


def budget_range_issue(text):
    if re.search('('+MONEY_NUM+r')\s*원\s*(?:에서|~|부터)\s*('+MONEY_NUM+r')\s*원\s*(?:사이|범위|까지)',text) and re.search(r'예산|쓸|투입|사업|계획',text):
        return InputIssue('예산을 범위로 말씀하셨습니다. 한 개의 예산 상한으로 비교할지, 하한·상한 두 시나리오를 비교할지 알려주세요. 범위 안의 한 금액을 임의로 선택하지 않습니다.','budget_million')
    return None


def negative_budget_issue(text):
    amount=r'(?:\d[\d,.]*|[영공일이삼사오육칠팔구십백천만억조]+)(?:\s*[영공일이삼사오육칠팔구십백천만억조\d,.]*)\s*(?:원|억)'
    negative=r'(?:마이너스|음수|[-−])\s*'+amount
    if re.search(r'(?:예산|총지출\s*한도)\s*(?:은|는|이|가|을|를|:)?\s*'+negative,text) or re.search(negative+r'\s*(?:의\s*)?(?:예산|총지출\s*한도)',text):
        return InputIssue('예산이 음수로 입력되었습니다. 실제로 사용할 0 이상의 예산 상한을 알려주세요.','budget_million')
    return None


def years(text):
    if re.search(r'\d+\.\d+\s*(?:년|일)|년\s*반(?=\s|동안|간|만|으로|로|기준|입니다|$)',text):return None
    m=re.search(r'(?<![\d.])('+NUM+r'|한|두|세|네|다섯)\s*년(?=\s|간|동안|입니다|이에요|예요|이고|기준|으로|로|짜리|투자|평가|안에|내에|$)',text)
    if not m:return None
    values={'한':1,'두':2,'세':3,'네':4,'다섯':5}
    value=values[m[1]] if m[1] in values else number_value(m[1])
    return value if abs(value)<100 else None


def period_issue(text):
    m=re.search(r'(?<!\d)-?\d+\.\d+\s*(년|일)',text)
    if m:return InputIssue('기간의 소수 부분을 잘라 계산하지 않습니다. 지원되는 정수 일수·연수 또는 검토할 실제 날짜 범위를 알려주세요.','years' if m[1]=='년' else 'days')
    if re.search(r'년\s*반(?=\s|동안|간|만|으로|로|기준|입니다|$)',text):
        return InputIssue('1년 반과 같은 기간을 1년으로 줄여 계산하지 않습니다. 월 단위 기간의 지원 범위를 확인하거나 평가기간을 다시 알려주세요.','years')
    return None


def budget_reply(text):
    m=re.fullmatch(r'\s*(?:(?:예산|한도|상한|최대)(?:은|는)?\s*)?('+MONEY_NUM+r')\s*(원|억)\s*(?:으로|로|입니다|이에요|이요|예요|요|이하|까지)?\s*[.!]?\s*',text)
    return None if m is None else number_value(m[1])*(100 if m[2]=='억' else 1e-6)


def broad_budget_policy(text):
    concrete=r'사업장|공장|산업단지|산단|발전소|소각|집진|공사장|살수|도로\s*청소|음식점|고깃집|항만|항구|육상전력|저유황|암모니아|축사|축산|히트펌프|전기차|전기버스|조기\s*폐차|혼잡통행료|건강|노출|사망|수익|수익률'
    if re.search(concrete,text):return False
    context=bool(re.search(r'미세먼지|대기질|대기오염|저감|NOx|질소산화물|PM2.5',text,re.I))
    purpose=bool(re.search(r'어디에?\s*쓰|가장\s*효과|최대한\s*줄|계획을?\s*짜|어떤\s*조합|어느\s*쪽|가성비\s*좋|(?:어떤|무슨|어느)\s*(?:정책|사업)',text))
    return context and purpose and bool(money_amounts(text) or re.search(r'예산|지원금|정책',text))
