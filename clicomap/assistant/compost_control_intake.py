"""Ground the composting inputs in unit-bearing spans from the current turn."""

import re

from clicomap.planning.compost_control import INPUTS

from .active_reply import defer_duplicate, one_purpose
from .extraction_grounding import MONEY_NUM, number_value


REPLAY = '현재 공동 퇴비장 조건으로 다시 계산해줘'
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책|시설)')
SUBJECT = re.compile(r'퇴비\s*(?:장|화\s*시설|생산\s*시설)|가축분뇨\s*공동\s*자원화')
TECH = re.compile(r'세정|스크러버|밀폐')
PURPOSES = (
    ('incidence',re.compile(r'농가.{0,12}(?:피한\s*비용|회피비용|절감(?:한)?\s*비용|부담금).{0,15}(?:구분|따로|분리)|(?:처리장|시설).{0,22}(?:운영비|지출).{0,14}농가.{0,16}(?:피한\s*비용|회피비용|절감(?:한)?\s*비용)')),
    ('evidence',re.compile(r'수분.{0,18}(?:다른|달라).{0,18}(?:측정|농도|시기)|(?:이전|전후).{0,18}(?:농도|측정).{0,12}(?:비교|직접|검증)')),
    ('wastewater',re.compile(r'폐수\s*처리비.{0,24}(?:늘어나|늘면|증가|오르|달라|설치비|비교)|설치비만.{0,12}(?:비교|보면|봤|본|봤을)')),
    ('performance',re.compile(r'(?:건조|1톤당).{0,20}(?:감축|비용|NH[3₃]|암모니아)|(?:세정탑|세정\s*설비).{0,12}(?:저감|감축|제거).{0,15}(?:계산|얼마|효과)',re.I)),
)
PURPOSE_TARGETS = tuple((mode,re.compile(pattern,re.I)) for mode,pattern in (
    ('performance',r'건조\s*(?:톤당|퇴비량)|세정탑\s*(?:감축|제거량)|암모니아\s*감축(?:량)?|감축량'),
    ('wastewater',r'폐수\s*(?:의\s*)?처리\s*(?:비용|비|단가)|폐수\s*비용'),
    ('evidence',r'수분(?:율)?\s*(?:비교|차이)|농도\s*(?:측정|비교)|전후\s*관측'),
    ('incidence',r'농가(?:에서)?\s*(?:회피|아낀|피한|절감)\s*비용|농가\s*부담'),
))
UNITS = {
    '톤/월':r'(?:톤|t)\s*/\s*월', '%':r'(?:%|퍼센트)(?!\s*/)', 'mg/m³':r'mg\s*/\s*(?:m[³3]|㎥)',
    'm³/시간':r'(?:m[³3]|㎥)\s*/\s*(?:시간|h|hr)', '시간/월':r'(?:시간|h)\s*/\s*월',
    '원':r'원(?!\s*/)', '년':r'년', '원/월':r'원\s*/\s*월',
    'm³/월':r'(?:m[³3]|㎥)\s*/\s*월', '원/m³':r'원\s*/\s*(?:m[³3]|㎥)',
}
MONTHLY_WON = r'원(?:\s*/\s*월|(?!\s*/))'
NUM = r'\d[\d,]*(?:\.\d+)?'
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
UNCERTAIN = re.compile(r'^\s*(?:[~∼]|이상|이하|미만|초과|(?:이|가|은|는)?\s*(?:아니라|아니고|말고|아닙니다)|하지\s*않)')
NH3 = r'(?:NH[3₃]|암모니아)'
LABELS = {
    'mass':r'월\s*(?:완성\s*)?퇴비량|(?:월\s*)?완성(?:된)?\s*퇴비\s*(?:생산량|산출량)|(?:월\s*)?원료\s*반입량',
    'moisture':r'(?:(?:완성\s*퇴비|퇴비)\s*)?수분(?:율|함량)?',
    'in_c':rf'(?:세정탑|세정기)?\s*(?:유입|입구|전단)\s*{NH3}\s*농도',
    'out_c':rf'(?:세정탑|세정기)?\s*(?:유출|출구|후단)\s*{NH3}\s*농도',
    'in_q':r'(?:세정탑|세정기)?\s*(?:유입|입구|전단)\s*풍량',
    'out_q':r'(?:세정탑|세정기)?\s*(?:유출|출구|후단)\s*풍량',
    'hours':r'월\s*(?:대표\s*)?가동시간',
    'capture':r'(?:시설|설비|세정탑|밀폐)\s*포집률',
    'capex':r'(?:총|초기|일회)\s*설치비',
    'life':r'(?:설비|장비)\s*수명',
    'discount':r'실질\s*할인율',
    'capital_month':r'월\s*환산\s*설치비',
    'other':r'기타\s*월\s*운영비|폐수\s*제외\s*월\s*운영비',
    'operating_month':r'처리장\s*월\s*총\s*운영비',
    'water':r'(?:기준\s*)?월\s*폐수량',
    'rate':r'기준\s*폐수\s*처리\s*단가|폐수\s*처리\s*단가',
    'new_water':r'(?:변경|대안|새)\s*월\s*폐수량',
    'new_rate':r'(?:변경|대안|새)\s*폐수\s*처리\s*단가',
    'avoided':r'농가\s*(?:월\s*회피\s*비용|월에?\s*아낀\s*비용|월\s*비용\s*절감액)',
    'farm_before':r'농가\s*(?:기준|이전)\s*월\s*처리비',
    'farm_after':r'농가\s*(?:변경|이후)\s*월\s*처리비',
    'a_c':rf'(?:이전|기준)\s*{NH3}\s*농도',
    'b_c':rf'(?:이후|비교)\s*{NH3}\s*농도',
    'a_q':r'(?:이전|기준)\s*풍량',
    'b_q':r'(?:이후|비교)\s*풍량',
    'a_w':r'(?:이전|기준)\s*퇴비\s*수분(?:율|함량)',
    'b_w':r'(?:이후|비교)\s*퇴비\s*수분(?:율|함량)',
}
VALUES = {
    key:re.compile(rf'(?<!\w)(?:{expr}){SEP}(?P<number>{MONEY_NUM if unit.startswith("원") else NUM})\s*'
                   rf'{MONTHLY_WON if unit == "원/월" else UNITS[unit]}(?![\d/]|\.\d)',re.I)
    for key,expr in LABELS.items() for _,unit in (INPUTS[key],)
}
MASS = re.compile(rf'(?:퇴비(?:는|를|가|량은)?\s*)?월\s*(?P<number>{NUM})\s*(?:톤|t\b)\s*(?:정도\s*)?(?:처리(?:량|합|해|하)|생산(?:량|합|해|하)|$|[.,!?])',re.I)
_FINISHED = r'(?:완성(?:된)?|다\s*만들어진|생산된)\s*퇴비'
_MONTH = r'(?:한\s*달에|매달|달마다|월간|월\s*평균|월)'
_CUBE = r'(?:m[³3]|㎥|세제곱\s*미터)'
_FINISHED_MASS = re.compile(rf'{_FINISHED}{SEP}(?:{_MONTH}\s*)?(?P<number>{NUM})\s*(?:톤|t\b)(?!\s*/)',re.I)
_MONTHLY_WASTE = re.compile(rf'폐수(?:량)?{SEP}{_MONTH}\s*(?P<number>{NUM})\s*{_CUBE}(?!\s*/)',re.I)
_VOLUME_PRICE = re.compile(rf'(?<![\d.])(?:1\s*)?{_CUBE}\s*당\s*(?P<number>{MONEY_NUM})\s*원(?!\s*/)',re.I)
_ALT_PRICE = re.compile(r'변경|대안|인상|상승|새\s*단가|이후')
_BASE_PRICE = re.compile(r'기준|기존|현재')
_CLAUSE = re.compile(r'\n|[;!?]|(?<!\d)[,.]|[,.](?!\d)|\s+(?:그리고|및)\s+')
_OTHER_PERIOD = re.compile(r'(?:일주일에|지난\s*주|이번\s*주|주당|하루에|연간|매년|\d+\s*년치)')
QUALITATIVE = {
    'basis': (
        ('wet',r'습\s*중량(?:\s*기준|(?=\s*입니다|이에요|예요|[,.!\s]|$))|(?:물(?:까지|을)|수분(?:까지|을))\s*포함한\s*(?:무게|중량)'),
        ('dry',r'건조\s*중량(?:\s*기준|(?=\s*입니다|이에요|예요|[,.!\s]|$))'),
    ),
    'material': (
        ('finished',rf'{_FINISHED}(?:의)?(?:\s*(?:생산량|산출량|습중량|건조중량|중량)(?=입니다|예요|이에요|\W|$)|입니다|예요|이에요|(?=\s*{NUM}\s*(?:톤|t\b)))'),
        ('raw',r'원료\s*(?:반입량|투입량)(?:\s*기준|입니다|예요|이에요)?'),
    ),
    'duct_pair': (
        (False,r'세정탑\s*유입·?유출\s*측정\s*(?:조건|기준|시각)이\s*다(?:름|릅|르)'),
        (True,r'세정탑\s*유입·?유출(?:은|을)?\s*(?:동시|같은\s*시각)\s*측정.{0,24}(?:같은|동일한)\s*기체\s*기준'),
    ),
    'representative': (
        (False,r'시료가\s*월\s*가동을\s*대표하지\s*않'),
        (True,r'(?:같은|동일한)\s*(?:시료|측정|부하|운전)\s*조건이\s*월\s*(?:전체\s*)?가동을\s*대표'),
    ),
    'facility_basis': (
        (False,r'미포집\s*배출(?:이|도)\s*(?:바뀌|달라|변하)'),
        (True,r'기준은\s*무처리.{0,32}(?:발생량|발생부하).{0,14}(?:미포집|포집\s*밖)\s*배출이\s*(?:같|동일)'),
    ),
    'period_pair': (
        (False,r'(?:측정\s*(?:위치|방법)|부숙\s*단계)(?:이|가)\s*다(?:름|릅|르)'),
        (True,r'두\s*시기.{0,8}(?:같은|동일한)\s*측정\s*위치(?:\s*[·및]\s*방법|.{0,12}(?:같은|동일한)\s*측정\s*방법).{0,12}(?:같은|동일한)\s*부숙\s*단계'),
    ),
}
END = r'(?:입니다|이에요|예요|이요|요)?[.!]?'
FOLLOWUP = re.compile(r'^(?:그럼|그러면|이\s*퇴비장|현재\s*퇴비장|같은\s*퇴비장|같은\s*시설)')


def names_project(text):
    return bool(SUBJECT.search(text) and TECH.search(text))


def opening(text, active=False):
    if active and (intent:=one_purpose(text,PURPOSE_TARGETS)):
        return intent
    if not (names_project(text) or active and (SUBJECT.search(text) or FOLLOWUP.search(text))):
        return None
    return next(((name,match[0]) for name,pattern in PURPOSES if (match:=pattern.search(text))),None)


def extract(text, pending=None, old=None, *, infer_purpose=True, questions=None):
    out = {}
    old = old or {}

    def add(key,value,quote):
        if key in INPUTS and defer_duplicate(out,key,value,quote,INPUTS[key][0],questions):
            return
        if key in out and out[key]['value'] != value:
            raise ValueError('같은 항목에 두 값이 있습니다. 적용할 값과 단위를 확인해 주세요.')
        if key == 'life' and isinstance(value,float) and value.is_integer():
            value = int(value)
        out[key] = dict(key=key,value=value,quote=quote.strip(),
                        label=INPUTS[key][0] if key in INPUTS else key)

    if pending in INPUTS:
        unit = INPUTS[pending][1]
        amount = MONEY_NUM if unit.startswith('원') else NUM
        if match:=re.fullmatch(rf'\s*({amount})\s*{UNITS[unit]}\s*{END}\s*',text,re.I):
            add(pending,number_value(match[1]),match[0])
            return out
    if infer_purpose and (intent:=opening(text, bool(old))):
        add('mode',*intent)
    mode = out.get('mode',{}).get('value',old.get('mode'))
    for key, pattern in VALUES.items():
        for match in pattern.finditer(text):
            # Avoid reading the suffix of a different period or cost component as a second field.
            lead = text[max(0,match.start()-20):match.start()]
            if (key in ('rate','water') and re.search(r'(?:변경|대안|새)\s*$',lead)
                    or key=='moisture' and re.search(r'(?:이전|이후|기준|비교)\s*$',lead)
                    or UNCERTAIN.match(text[match.end():])):
                continue
            add(key,number_value(match['number']),match[0])
    if (match:=MASS.search(text)) and not UNCERTAIN.match(text[match.end():]):
        add('mass',number_value(match['number']),match[0])
    if mode!='evidence' and pending in ('material','basis','moisture') and 'mass' in old and not _OTHER_PERIOD.search(text):
        if (match:=_FINISHED_MASS.search(text)) and not UNCERTAIN.match(text[match.end():]):
            add('mass',number_value(match['number']),match[0])
    if mode in ('wastewater','incidence','performance'):
        waste = _MONTHLY_WASTE.search(text)
        if waste and not UNCERTAIN.match(text[waste.end():]):
            add('water',number_value(waste['number']),waste[0])
        if '폐수' in text or pending in ('rate','new_rate'):
            for price in _VOLUME_PRICE.finditer(text):
                if UNCERTAIN.match(text[price.end():]):
                    continue
                start = max((separator.end() for separator in _CLAUSE.finditer(text,0,price.start())),default=0)
                scope = text[start:price.start()]
                if _ALT_PRICE.search(scope):
                    key = 'new_rate'
                elif _BASE_PRICE.search(scope):
                    key = 'rate'
                else:
                    key = 'new_rate' if pending=='new_rate' else 'rate'
                add(key,number_value(price['number']),text[start:price.end()])
    for key, choices in QUALITATIVE.items():
        if key in ('basis','material') and mode=='evidence':
            continue
        for value,pattern in choices:
            for match in re.finditer(pattern,text):
                if not UNCERTAIN.match(text[match.end():]):
                    add(key,value,match[0])
    return out
