"""Do not turn an unspecified vehicle improvement into a restriction."""
import re

VEHICLE=r'차량|자동차|관용차|공용차|업무용\s*차|버스|화물차|경유차|승용차|(?<![가-힣])택시|(?:전기|개인|법인|일반|영업용)\s*택시'
OTHER=r'전기\s*차|전기\s*버스|수소\s*(?:차|버스)|폐차|저감\s*장치|배출가스\s*(?:저감\s*)?(?:장치|설비)|PM.?NOx\s*장치'
IMPROVEMENT=r'개선|친환경|교체|전환|개조|정비|저감|오염.{0,8}줄|배출.{0,8}(?:줄|감축)'
REPAIR_SITE=re.compile(r'(?:자동차|차량)\s*(?:(?:종합|전문)\s*)?정비\s*(?:소|공장|업체|사업장|센터)')
COATING_SITE=re.compile(r'(?:자동차|차량)\s*(?:(?:보수|수리)\s*)?도장(?:실|장|공장|시설|업체|작업)?')
NO_REDUCTION=r'(?:(?:차량|자동차)\s*(?:의\s*)?)?(?:통행|운행)\s*(?:을|를|은|는)?\s*(?:줄이지|감축하지|제한하지|규제하지)\s*(?:않|말)'


def forbids_reduction(text):
    for match in re.finditer(NO_REDUCTION,text):
        # "줄이지 않으면 안 된다" expresses the opposite of a prohibition.
        if not re.match(r'으면\s*(?:안|어렵|곤란|불가)',text[match.end():]):return True
    return False


def explicit_restriction(text):
    from .policy_constraints import POLICIES,policy_actions
    excluded,_=policy_actions(text)
    if 'vehicle_restriction' in excluded or forbids_reduction(text):return False
    return bool(re.search(POLICIES['vehicle_restriction'],text,re.I) or
        re.search('(?:'+VEHICLE+r').{0,24}(?:운행|통행).{0,16}(?:규제|제한)',text,re.I))


def unspecified_improvement(text):
    from .portfolio_parse import MENU
    if text==MENU:return False
    text=COATING_SITE.sub('도장 작업장',REPAIR_SITE.sub('작업장',text))
    negated=re.search(r'(?:차량|자동차|관용차|공용차).{0,12}(?:개선|전환|교체|개조)(?:은|는|을|를)?\s*(?:빼|제외|말고|하지\s*말)',text)
    generic_device=bool(re.search(r'(?:차량|자동차|관용차|공용차).{0,35}(?:배출가스\s*)?(?:저감\s*)?(?:장치|설비)',text) and
        not re.search(r'버스|화물차|트럭|경유|디젤|전기차|수소',text))
    return bool(re.search(VEHICLE,text) and not negated and not explicit_restriction(text) and
        (generic_device or re.search(IMPROVEMENT,text) and not re.search(OTHER,text,re.I)))


def explicit_selection(text):
    from .scope_waivers import affirmative_tail
    from .portfolio_parse import MENU
    if text==MENU:return True
    if unspecified_improvement(text):return False
    if explicit_restriction(text):return True
    return any(not affirmative_tail(text,m.end()) for m in re.finditer(OTHER,text,re.I))


def scrappage_requested(text):
    from .scope_waivers import affirmative_tail
    return any(not affirmative_tail(text,m.end()) for m in re.finditer(r'(?:조기\s*)?폐차',text))
