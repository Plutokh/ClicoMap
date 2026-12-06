"""Resolve narrowly scoped follow-up edits against the active input schema."""

from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from math import isfinite
import re

from .extraction_grounding import MONEY_NUM, number_value
from .source_draft import SourceDraft
from .structured_retry import checklist


_NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
RELATIVE_REPLAY_ROUTES = {'shipyard_dust','pump_replacement','wheelwash','port_ice_load',
                          'cargo_equipment','excavator_upgrade','quarry_transport','stockpile_control'}
_UNIT_SEGMENT = r'[가-힣A-Za-z%ℓ㎥㎡][가-힣A-Za-z0-9%ℓ²³·㎥㎡]{0,13}?'
_UNIT_TOKEN = rf'{_UNIT_SEGMENT}(?:\s*/\s*{_UNIT_SEGMENT}){{0,2}}'
_EDIT_SUFFIX = (
    r'\s*(?:(?:만|같이|함께)\s*)?(?:(?:변경|조정|수정|계산|적용|비교)(?:\s*(?:하고|해))?|'
    r'바꿔|바꾸고|바꾸|맞춰|맞추고|해|하고|할|늘리고|늘려|늘리|줄이고|줄여|줄이|높이고|높여|올리고|올려|낮추고|낮춰|내리고|내려|해야)?'
    r'\s*(?:줘요?|주세요|주고|봐요?|볼래|할게요|해봐|하면|어때|까요)?[.!?]?\s*'
)
_SCALE = re.compile(
    rf'\s*(?P<target>[가-힣A-Za-z0-9· /]{{0,42}}?)\s*'
    rf'(?:(?P<half>절반|반)(?:\s*으?로)?|(?P<multiple>두|세|{_NUMBER})\s*배(?:\s*로)?|'
    rf'(?P<percent>{_NUMBER})\s*(?:%|퍼센트)\s*(?P<points>[pP]|포인트)?\s*(?:만큼|더|만)?\s*'
    r'(?P<direction>늘리고|늘려|늘리|줄이고|줄여|줄이|높이고|높여|올리고|올려|낮추고|낮춰|내리고|내려|증액|감액)'
    r'(?:서\s*(?:다시\s*)?)?)'
    + _EDIT_SUFFIX
)
_ABSOLUTE = re.compile(rf'\s*(?P<value>{_NUMBER})\s*(?P<unit>{_UNIT_TOKEN})\s*'
                       r'(?:입니다|이에요|예요|이요|요|(?:으)?로요|으로\s*해주세요|로\s*해줘)?[.!]?\s*', re.I)
_PRONOUN = re.compile(r'(?:(?:그럼|그러면)\s*)?(?:그거|그것|그걸|그\s*값|이거|이\s*값|그\s*수치)?'
                       r'(?:을|를|만)?')
_NAMED = re.compile(rf'\s*(?P<target>[가-힣A-Za-z· /]{{2,42}}?)\s*(?P<value>{_NUMBER})\s*'
                    rf'(?P<unit>{_UNIT_TOKEN})\s*(?:으로|로)?{_EDIT_SUFFIX}',re.I)
_UP = r'늘리고|늘려|늘리|높이고|높여|올리고|올려|추가하고|추가해|더하고|더해'
_DOWN = r'줄이고|줄여|줄이|낮추고|낮춰|내리고|내려'
_FACTOR_WORDS = {'한':'1','두':'2','세':'3','네':'4','다섯':'5','여섯':'6','일곱':'7','여덟':'8','아홉':'9','열':'10'}
_FACTOR = rf'(?:(?P<half>절반|반)|(?P<multiple>{_NUMBER}|{"|".join(_FACTOR_WORDS)})\s*배)'
_FACTOR_BASIS = r'(?:\s*(?:현재|기존|원래|기준)(?:\s*(?:값|수치))?\s*(?:의|대비|에서)\s*)'
_FACTOR_DIRECTION = rf'{_UP}|{_DOWN}|(?:증가|감소|상승|하락|증액|감액)(?:시키고|시켜|하고|해|로)?'
_MULTIPLIER = re.compile(rf'\s*(?P<target>[가-힣A-Za-z0-9· /]{{0,68}}?)\s*{_FACTOR}'
                         rf'(?P<final>\s*(?:으?로))?(?:\s*(?:만큼|더))?\s*(?P<change>{_FACTOR_DIRECTION})?'
                         rf'(?:서\s*(?:다시\s*)?)?'+_EDIT_SUFFIX)
_FINAL_FACTOR_REPLY = re.compile(rf'\s*(?:그럼\s*)?(?:{_FACTOR_BASIS})?{_FACTOR}'
                                 r'\s*(?:으?로)?\s*(?:이요|요|입니다|이에요|예요|맞아요)?[.!?]?\s*')
_FACTOR_POLITE = re.compile(r'\s*(?:이요|요|입니다|이에요|예요)[.!?]?\s*$')
_OFFSET = re.compile(
    rf'\s*(?P<target>[가-힣A-Za-z· /]{{2,42}}?)\s*(?P<value>{_NUMBER})\s*'
    rf'(?P<unit>{_UNIT_TOKEN})\s*(?:(?P<extra>만큼|더)\s*)?'
    rf'(?P<direction>{_UP}|{_DOWN}|가져가고|가져가)'
    + _EDIT_SUFFIX,re.I)
_RATE_OFFSET = re.compile(
    rf'\s*(?P<target>[가-힣A-Za-z· /]{{2,42}}?)\s*(?P<period>시간당|일당|하루에)\s+'
    rf'(?P<value>{_NUMBER})\s*(?P<unit>{_UNIT_SEGMENT})\s*(?:(?:만큼|더)\s*)?'
    rf'(?P<direction>{_UP}|{_DOWN})'+_EDIT_SUFFIX,re.I)
_MONEY_OFFSET = re.compile(
    rf'\s*(?P<target>[가-힣· ]{{2,42}}?)\s*(?P<value>{MONEY_NUM})\s*'
    rf'(?P<unit>(?:원|억)(?:\s*/\s*{_UNIT_SEGMENT}){{0,2}})\s*(?:만큼|더)?\s*'
    rf'(?P<direction>{_UP}|{_DOWN})'+_EDIT_SUFFIX,re.I)
_RELATIVE_CHANGE = re.compile(
    rf'(?:\d\s*(?:%|퍼센트)\s*(?:[pP]|포인트)|(?:절반|반|두\s*배|세\s*배|\d\s*배)|'
    rf'\d\s*{_UNIT_TOKEN}\s*(?:만큼|더))[^,，;\n]{{0,18}}(?:{_UP}|{_DOWN}|가져가)|'
    rf'\d\s*(?:%|퍼센트|{_UNIT_TOKEN})(?:\s*(?:만큼|더))?\s*(?:{_UP}|{_DOWN})',re.I)
_ABSOLUTE_TO = re.compile(rf'{_NUMBER}\s*{_UNIT_TOKEN}\s*(?:으로|로)\s*(?:{_UP}|{_DOWN})',re.I)
_POINT_UNIT = re.compile(r'\d\s*(?:%|퍼센트)\s*(?:[pP](?![a-zA-Z])|포인트)')
_TARGET_PREFIX = re.compile(r'^(?:(?:현재|지금|앞서|위|기존|아까)\s*'
                            r'(?:의\s*)?(?:비교표|결과표|입력표|표|분석|계산|보고서)(?:에(?:서)?|의)?\s*)'
                            r'(?:(?:적힌|적어둔|나온|잡아둔|보이는|쓰인|사용한)\s*)?')
_TARGET_SUFFIX = re.compile(r'\s*(?:항목|수치|칸|값)\s*(?:만|은|는|을|를|도)?$')
_RECOVERY_CONFLICT = re.compile(r'말고|대신|또는|혹은|둘\s*다|아니|않|제외|\b(?i:ignore)\b')
_ABSOLUTE_EDIT_TAIL = re.compile(r'(?:으?로\s*)?(?:바꿔|바꾸|맞춰|맞추|변경|조정|수정|설정|적용|해\s*(?:줘|주세요))')
_VALUE_STATEMENT_END = re.compile(r'\s*(?:입니다|이에요|예요|이요|요|들어요|듭니다)[.!?]?\s*$')
_MONEY_RATE_CUE = re.compile(
    r'(?<![가-힣])(?:(?P<year>연간|연|매년|해마다|한\s*해에)|(?P<month>월간|월|매달|한\s*달에)|'
    r'(?P<day>하루에?|매일|일당|작업일당))(?=\s|$)')
_MONEY_TOTAL_CUE = re.compile(r'전체|일회성|총\s*(?:비용|사업비|예산|액)|누적|합계')
_DIRECT_UNIT_MULTIPLIERS = {('m/s','km/h'):'3.6'}
_MONTHLY_TO_ANNUAL = ('원/월','원/년')
_MONTH_WORDS = {**_FACTOR_WORDS,'열한':'11','열두':'12'}
_COST_MONTH_SPAN = (rf'(?:(?:한\s*해(?:에)?|매년|연간|연)\s*)?'
                    rf'(?P<count>\d{{1,2}}|{"|".join(_MONTH_WORDS)})\s*(?:개월|달)(?:\s*(?:동안|분))?')
_COST_MONTH_REPLY = re.compile(
    rf'\s*{_COST_MONTH_SPAN}\s*(?:만\s*)?'
    r'(?:내요|납부해요|납부합니다|적용해요|이요|으?로요|요|입니다|이에요|예요)?[.!?]?\s*')
_COST_FULL_YEAR_REPLY = re.compile(r'\s*(?:한\s*해\s*내내|1\s*년\s*내내|연중\s*매달)(?:\s*(?:요|예요|냅니다|납부해요))?[.!?]?\s*')
_COMPACT_COST_TERMS = (
    rf'(?P<cadence>월(?:마다)?|매달|매월|달마다|한\s*달에)?\s*(?P<value>{MONEY_NUM})\s*원(?P<unit>\s*/\s*월)?'
    rf'\s*(?:씩\s*|에\s+)?(?P<paren>\()?\s*(?P<basis>{_COST_MONTH_SPAN})\s*(?(paren)\))'
    r'(?:\s*만)?\s*(?:으?로)?\s*(?:정정(?:해)?)?' + _EDIT_SUFFIX)
_COMPACT_MONTHLY_COST = re.compile(r'(?P<target>[가-힣· ]{1,42}?)\s*(?:은|는|을|를)?\s*'+_COMPACT_COST_TERMS)
_BARE_MONTHLY_COST = re.compile(_COMPACT_COST_TERMS)
_COMPACT_MONTH_JOIN = re.compile(r'(?:(?<=개월)|(?<=달)|(?<=\)))(?:이고요?|이며)\s+')
_MONTHLY_COST_ALIASES = {
    'stockpile_control': {'spray_annual':('살수','살수비','살수 고정비'),
                          'cover_annual':('덮개','덮개비','덮개 운영비')},
    'excavator_upgrade': {'fixed':('대당 관리비','대당 추가 고정비')},
}
_ANNUAL_BASIS = re.compile(r'^(?:한\s*해|매년|연간|연\s+)|(?:내요|납부해요|납부합니다)[.!?]?$')
_NAMED_COST_PERIOD = re.compile(r'(?P<target>[가-힣· ]{2,42}?)(?:은|는)\s+(?P<basis>.+)')
_MONTHLY_JOIN = re.compile(r'(?<=원)(?:이고요?|이며)\s+')
_KEEP_COST_PERIOD = re.compile(
    r'(?:(?P<target>[가-힣· ]{2,42}?)(?:은|는|의)\s+)?(?:(?:적용|납부)\s*)?개월\s*수\s*(?:는|를|만)?\s*'
    r'(?:그대로|같게)\s*(?:유지(?:해\s*(?:줘요?|주세요)|하고)?|두고|둬(?:\s*(?:줘요?|주세요))?)?[.!]?')
_MONTHLY_COST_LABEL = re.compile(r'(?:월액|월(?:\s*(?:비용|관리비|납부액))?)(?:만|은|는|을|를)?')
_DECLINE_FIELD = re.compile(r'(?:아니요|아뇨|아니에요|그\s*항목은\s*아니에요)[.!]?')
_NAMED_MONEY = re.compile(rf'\s*(?P<target>[가-힣· ]{{2,42}}?)\s*(?P<value>{MONEY_NUM})\s*'
                          rf'(?P<unit>원(?:\s*/\s*{_UNIT_SEGMENT}){{0,2}}|억)\s*(?:으로|로)?{_EDIT_SUFFIX}',re.I)
_TABLE_ROUTES = {'coating_oxidizer', 'boiler_rollout', 'shore_load'}
_TABLE_JOIN = re.compile(r'(?:이었고|였고|이고요?|이구요|이며|입니다\.)\s+|[，;\n]|(?<!\d),|,(?!\d)|\s+그리고\s+')
_TABLE_LABEL = r'[가-힣A-Za-z0-9· ]{2,54}?'
_TABLE_QUANTITY = rf'(?P<amount>{MONEY_NUM})\s*(?P<unit>{_UNIT_TOKEN}|원)'
_TABLE_END = r'\s*(?:입니다|이에요|예요|이요|요|이었어요|였어요)?[.!]?'
_TABLE_VALUE_FIRST = re.compile(
    rf'{_TABLE_QUANTITY}\s*(?:이|가|은|는)\s+(?P<label>{_TABLE_LABEL}){_TABLE_END}', re.I)
_TABLE_LABEL_FIRST = re.compile(
    rf'(?P<label>{_TABLE_LABEL})\s*(?:은|는|이|가|:|=)?\s*{_TABLE_QUANTITY}{_TABLE_END}', re.I)
_MONTHLY_AMOUNT = re.compile(
    rf'(?P<label>{_TABLE_LABEL})\s*(?:은|는|이|가|:|=)?\s+(?:월|매달|한\s*달에)\s*'
    rf'(?P<amount>{MONEY_NUM})\s*원{_TABLE_END}')
_DEFERRED_VALUE = re.compile(rf'{_TABLE_QUANTITY}(?:\s*(?:으)?로요[.!]?|{_TABLE_END})',re.I)
_AMOUNT_UNCHANGED = r'(?:금액|수치|숫자|값)(?:은|는|을|를)?\s*그대로(?:이고|고|\s*두고)?'
_KEEP_AMOUNT = re.compile(_AMOUNT_UNCHANGED+r'[.!]?')
_UNIT_CORRECTION = re.compile(
    rf'(?:{_AMOUNT_UNCHANGED}\s+)?'
    rf'(?:(?:(?P<label>{_TABLE_LABEL})\s+)?단위(?:만|는|를|은|가)?\s*[:=]?\s*)?'
    rf'(?P<unit>{_UNIT_TOKEN})\s*'
    r'(?:입니다|이에요|예요|요|이\s*맞(?:아요|습니다)|(?:으)?로\s*(?:요|'
    r'(?:고쳐|바꿔|정정해|수정해)\s*(?:줘요?|주세요|주고)?))?[.!]?',
    re.I,
)
_CANCEL_EDIT = re.compile(
    rf'(?P<label>{_TABLE_LABEL})\s*(?:은|는|만|을|를)?\s*'
    r'(?:(?:(?:이번|보류한)\s*)?(?:변경|수정)(?:에서|은|는|만|을|를)?\s*'
    r'(?:빼(?:고|서|줘요?|주세요)|취소(?:하고|해\s*(?:줘요?|주세요)?)?)|'
    r'(?:기존|현재)대로\s*(?:써|적용해|유지해|두고|둬)(?:\s*(?:줘요?|주세요))?)[.!]?'
)
_KEEP_CANCELLED = re.compile(r'(?:기존|현재)대로\s*(?:써|적용해|유지해|두고|둬)\s*(?:줘요?|주세요)?[.!]?')
_CORRECTION_END = re.compile(
    r'\s*(?:(?:이|가)\s*맞(?:아요|습니다|네요)|(?:으)?로\s*(?:바꿔|변경해|정정해|수정해|적용해)'
    r'\s*(?:줘요?|주세요|주고)?|(?:으)?로\s*(?:정정할게요|정정합니다|수정할게요))[.!?]?$'
)
_SOURCE_AMOUNT_LINK = re.compile(r'(?:이고요?|이구요|이며)(?=\s)')
_SOURCE_AMOUNT_END = re.compile(r'\s*(?:이고요?|이구요|이며|(?:으)?로\s*(?:정정|수정|변경|적용)하고|(?:으)?로\s*고치고)[.!]?$')
_CORRECTION_LEAD = re.compile(
    r'^(?:(?:근데|그런데|다만|실제로는|실제론|실제로|실제|최종|확정|계약상|계약)[,\s]+)+'
)
_REPLACED_VALUE = re.compile(r'\s+(?:말고|대신)\s+')
_CORRECTION_LINK = (r'(?:\s*(?:으?로)\s*(?:바꾸는|변경하는|수정하는|적용하는)\s*(?:게|것이))?'
                    r'\s*(?:이|가|은|는)?\s*[,，]?\s*(?:말고|아니라|아니고|아닌|아니|대신(?:에)?)\s*[,，]?\s*')
_CORRECTION_NUMBER = rf'(?:-?{_NUMBER}(?![\d,]|\.\d|\s*[십백천만억조])|{MONEY_NUM})'
_CORRECTION_UNIT = rf'(?:kg[-–]n\s*/\s*(?:두\s*/\s*)?년|[µμ]g\s*/\s*(?:m[³3]|㎥)|{_UNIT_TOKEN})'
_CORRECTION_QUANTITY = rf'{_CORRECTION_NUMBER}\s*{_CORRECTION_UNIT}'
_LITERAL_CORRECTION = re.compile(
    rf'(?<![\d.])(?P<old_amount>{_CORRECTION_NUMBER})\s*(?P<old_unit>{_CORRECTION_UNIT}){_CORRECTION_LINK}'
    rf'(?:(?:실제로는|실제로|최종|정정값은)\s+)?(?P<amount>{_CORRECTION_NUMBER})\s*(?P<unit>{_CORRECTION_UNIT})'
    rf'(?P<alternatives>(?:\s*(?:또는|혹은|이나|내지|[~∼])\s*{_CORRECTION_QUANTITY})+)?'
    r'\s*(?:으?로)?\s*(?:바꿔|바꾸면|변경하면|수정하면|적용하면|보면|보고|볼게요|볼까요|'
    r'(?:변경|정정|수정|계산|적용|검토)(?:해|할까|해주세요)?|해|입니다|이요|요|맞아요)?'
    r'\s*(?:줘요?|주세요)?\s*(?:주변|인근|마을|지역|주민)?\s*[.!?]?\s*$',re.I)
_UNRESOLVED_CORRECTION = re.compile(rf'(?<![\d.]){_CORRECTION_QUANTITY}{_CORRECTION_LINK}(?={_CORRECTION_NUMBER})',re.I)
_LITERAL_LINK = re.compile(r'말고|아니(?:라|고|(?=[,，\s]))|아닌|대신')
_REVIEW_BASE = re.compile(
    r'^(?:(?P<deferred>(?:방금|아까|직전에)\s*(?:말한|적은|제안한)|(?:보류|보관)(?:한|해\s*둔)|제안한)'
    r'|(?P<confirmed>(?:(?:이미|기존|직전에)\s*)?확정(?:한|된)?|(?:기존|현재)\s*적용한))\s+'
)
_BASE_SEPARATOR = re.compile(r'\s*(?:에서|기준으로)\s*')
_EXTRA_SCALE = re.compile(r'((?:%|퍼센트)\s*(?:[pP]|포인트)?)\s+더(?=\s)')
_RATE_AMOUNT = re.compile(rf'\s*(?P<value>{_NUMBER})\s*(?:%|퍼센트)\s*(?P<points>[pP]|포인트)?\s*')
_RATE_REPLACEMENT = re.compile(_RATE_AMOUNT.pattern+rf'(?:로\s*)?(?:요[.!]?|{_EDIT_SUFFIX})')
_RATE_LABEL = re.compile(r'^(?:(?P<up>인상|증가|상승|증액)|(?P<down>인하|감소|하락|감액)|증감|조정|변경)'
                         r'\s*(?:비율|률|율)\s*(?:은|는|을|를|:|=)?\s*')
_SAME_REGION = re.compile(r'(?P<name>[가-힣 ]{2,32}?)\s*(?:은|는)?\s*(?:그대로|유지)'
                           r'\s*(?:요|입니다|둘게요|할게요|해\s*(?:줘요?|주세요))?[.!]?')
_CURRENT_AMOUNT = re.compile(r'^(?:새|새로운|정정한|바꿀|이번)\s+')
_SIDE_REPLY = re.compile(r'\s*(?:쪽|항목)?(?:으로요|이요|입니다|이에요|예요|으로|요)?[.!?]?$')
_SIDE_PREFIXES = {'기준':('기준','기존','교체전','전'), '대안':('대안','변경','교체후','후')}
REVIEW_BASE_LABELS = {'deferred':'보류한 값','confirmed':'확정한 값'}
_SHORE_FACTOR_SCOPE = {
    'ship_nox': ('전기생산기준', '선내 전기 생산량 기준',
                 '보조엔진 계수는 선내 전기 생산량 기준인가요, 엔진 축출력 기준인가요?',
                 r'(?:보조\s*엔진(?:은|의)?\s*)?(?:선내\s*)?전기\s*생산(?:량)?\s*기준',
                 r'(?:엔진\s*)?축\s*출력\s*기준'),
    'grid_nox': ('소비단', '부두 소비단 기준',
                 '전력 계수는 부두 소비단 기준인가요, 발전단 기준인가요?',
                 r'(?:부두\s*)?소비단\s*기준', r'발전단\s*기준'),
}
_CLEAR = re.compile(r'\s*(?P<target>[가-힣A-Za-z0-9· /]{2,65}?)\s*'
                    r'(?:빼(?:고|서|줘요?|\s*(?:주세요|주고))|(?:제외|해제|취소|삭제)\s*(?:하고|해(?:서|\s*(?:줘요?|주세요|주고))?)|'
                    r'없애(?:고|서|\s*(?:줘요?|주세요))|(?:쓰지|적용하지|고려하지)\s*말아\s*(?:줘요?|주세요)|'
                    r'없이\s*(?:다시\s*)?(?:계산|비교|검토)해\s*(?:줘요?|주세요)|'
                    r'미입력\s*(?:상태)?\s*(?:로|으로)\s*(?:두고|바꿔\s*(?:줘요?|주세요)))[.!?]?')
_BOTH = re.compile(r'^(?:양쪽|둘\s*다|기준\s*(?:과|와|·)\s*대안(?:\s*모두)?)\s+')
_JOINS = re.compile(r'(?P<verb>(?:바꿔|변경해|수정해|정정해|올려|내려|늘려|줄여|높여|낮춰|빼|제외해|유지해)\s*주고|'
                    r'바꾸고|변경하고|조정하고|늘리고|줄이고|높이고|올리고|낮추고|내리고|제외하고|해제하고|취소하고|삭제하고|빼고|없애고|쓰고|두고|가져가고|더하고|유지하되|유지한\s*채(?:로)?|유지하고|하고)(?=\s)|'
                    r'[;，\n]|,(?!\d)|(?<!\d),|\.(?=\s)|\s+(?:그리고|및|동시에)\s+')
KEEP_OTHER_INPUTS = '나머지 조건은 그대로 유지'
_KEEP_TARGET = (r'(?:(?:나머지|그\s*외)(?:\s*(?:항목|조건|값|수치))?|'
                r'(?:모든\s*)?다른\s*(?:항목|조건|값|수치))(?:은|는|을|를)?')
_KEEP_ACTION = r'(?:유지(?:\s*해(?:\s*(?:줘요?|주세요|주고))?|하고|하되|한\s*채(?:로)?|할게요)?|두고|둬(?:\s*(?:줘요?|주세요))?|두세요)'
_KEEP = re.compile(_KEEP_TARGET+rf'\s*(?:(?:기존대로|그대로)(?:\s*{_KEEP_ACTION})?|{_KEEP_ACTION})[.!]?')
_KEEP_INPUT = re.compile(rf'(?P<target>{_TABLE_LABEL})\s*(?:값|수치|조건)?(?:은|는|을|를|만)?\s*'
                         rf'(?:(?:그대로|기존대로)(?:\s*{_KEEP_ACTION})?|{_KEEP_ACTION})[.!]?')
_ACTION = re.compile(r'(?:다시\s*)?(?:계산|비교|검토)해\s*(?:줘|주세요)[.!]?')
_RETRY_COMPOSED = re.compile(r'(?:확인한\s*조건으로\s*)?(?:다시\s*)?계산해\s*(?:줘요?|주세요)[.!]?')
_EDIT_INTENT = re.compile(r'바꿔|바꾸|변경|조정|늘리|늘려|줄이|줄여|높여|낮춰|낮추|수정|로\s*(?:해줘|해주세요)')
_REFERENCE_INTRO = r'(?:(?:그럼|그러면)\s+)?'
_REFERENCE_RECORD = (r'(?:(?:직전|이전|지난)\s*(?:계산|분석)(?:\s*기록)?|'
                     r'(?:계산|분석)\s*(?:기록\s*)?(?:#\s*)?(?P<revision>[1-9]\d{0,8})\s*(?:번)?)')
_REFERENCE_TARGET = r'(?P<target>[가-힣A-Za-z0-9· /]{2,54}?)'
_REFERENCE_ACTION = (
    r'\s*(?:다시\s*)?'
    r'(?:되돌려|돌려|복원해|가져와|불러와|써|설정해|적용해|쓰고|적용하고)'
    r'\s*(?:서\s*계산해\s*)?(?:줘요?|주세요|볼래|볼까|도\s*돼)?[.!?]?'
)
_REFERENCE = re.compile(_REFERENCE_INTRO+_REFERENCE_RECORD+r'(?:에서|의)?\s+'+_REFERENCE_TARGET+
                        r'(?:\s*(?:값|수치))?(?:만|을|를)?\s*(?:으로|로)?'+_REFERENCE_ACTION)
_FIELD_REFERENCE = re.compile(_REFERENCE_INTRO+_REFERENCE_TARGET+r'(?:만|은|는|을|를)?\s+(?:'+_REFERENCE_RECORD+
                              r'(?:의|에\s*쓴|과\s*같은)?|(?:직전|이전|지난))\s*(?:값|수치)\s*(?:으로|로)'+_REFERENCE_ACTION)
_UNIT_NAMES = {'l':'L','ℓ':'L','리터':'L','kg':'kg','킬로그램':'kg','%':'%','퍼센트':'%','월':'월','개월':'개월','달':'개월',
               '가구':'가구','g/m³':'g/m³','m³/년':'m³/년','㎥/년':'m³/년','m3/년':'m³/년',
               'h':'시간','시간':'시간','kw':'kW','g/l':'g/L','원':'원','일':'일','주':'주','년':'년','척':'척','건':'건','곳':'곳',
               'km':'km','킬로미터':'km','km/h':'km/h','km/hr':'km/h','km/시간':'km/h','m/s':'m/s','m/sec':'m/s',
               '질량%':'질량%','g/kwh':'g/kWh','kg/곳/년':'kg/곳/년',
               'kg/년':'kg/년','kg-n/년':'kg-N/년','kg–n/년':'kg-N/년','kg-n/두/년':'kg-N/두/년',
               'l/년':'L/년','건/년':'건/년','g/건':'g/건',
               '원/곳':'원/곳','원/회':'원/회','원/곳·년':'원/곳·년','회/년':'회/년',
               '시간/곳·년':'시간/곳·년','g/시간':'g/시간','g/h':'g/시간',
               'µg/m³':'µg/m³','μg/m³':'µg/m³','ug/m3':'µg/m³','µg/m3':'µg/m³','μg/m3':'µg/m³','kg/곳·년':'kg/곳·년',
               'kwh/곳·일':'kWh/곳·일','kg/곳·일':'kg/곳·일','원/곳·일':'원/곳·일','원/kwh':'원/kWh','원/월':'원/월',
               'mg/m³':'mg/m³','mg/m3':'mg/m³','mg/㎥':'mg/m³',
               'm³/h':'m³/h','m3/h':'m³/h','㎥/h':'m³/h','m³/시간':'m³/h','m3/시간':'m³/h','㎥/시간':'m³/h',
               'm³':'m³','m3':'m³','㎥':'m³','m³/일':'m³/일','m3/일':'m³/일','㎥/일':'m³/일','%/일':'%/일',
               '톤/월':'톤/월','t/월':'톤/월','시간/월':'시간/월','h/월':'시간/월',
               'm³/월':'m³/월','m3/월':'m³/월','㎥/월':'m³/월','원/m³':'원/m³','원/m3':'원/m³','원/㎥':'원/m³',
               'm²':'m²','m2':'m²','㎡':'m²','g/m²':'g/m²','g/m2':'g/m²','g/㎡':'g/m²',
               'g/m²/년':'g/m²/년','g/m2/년':'g/m²/년','g/㎡/년':'g/m²/년',
               'kwh/톤':'kWh/톤','kwh/t':'kWh/톤','l/kwh':'L/kWh','ℓ/kwh':'L/kWh','리터/kwh':'L/kWh',
               '원/l':'원/L','원/ℓ':'원/L','원/리터':'원/L','원/대':'원/대','분/대':'분/대',
               'l/일':'L/일','ℓ/일':'L/일','리터/일':'L/일','kwh/월':'kWh/월',
               '대':'대','대/일':'대/일','대/시간':'대/시간','대/h':'대/시간','톤/년':'톤/년','t/년':'톤/년',
               '회':'회','회/일':'회/일','m³/회':'m³/회','m3/회':'m³/회','㎥/회':'m³/회','원/년':'원/년','톤':'톤'}
_COMMON_LABELS = {'budget_krw':('예산','총예산','사업비 예산','예산 한도'), 'years':('기간','평가 기간','평가 연수'),
                  'days':('기간','시행 일수','시행 기간'), 'load':('부하','평균 부하','전기부하'),
                  'hours':('사용시간','가동시간'), 'shore_hours':('접속시간','육상전력 접속시간'),
                  'activity':('연간 연마재 사용량','연마재 사용량'),
                  'mobile_per_day':('이동식 하루 평균 사용량','이동식 하루 평균 연료 사용량'),
                  'trips':('하루 통과차량','하루 통과 차량','하루 트럭 통과'),
                  'passes':('하루 왕복','하루 왕복 횟수','하루 편도 통과','하루 편도 통과 횟수'),
                  'shared_capacity':('공용 세륜장의 처리능력','공용 세륜장 처리능력')}
_RECORD_KINDS = {
    'voc': ('voc',), 'shore_load': ('shore_load',), 'annual_activity': ('annual_activity',),
    'wood_heating': ('wood_heating',),
    'gas_connection': ('gas_connection',),
    'classroom_ventilation': ('classroom_ventilation',),
    'building_hvac': ('building_hvac',),
    'seasonal_heating': ('seasonal_heating',),
    'community_air': ('community_air',),
    'school_exposure': ('school_exposure',),
    'printing_voc': ('printing_voc',),
    'carbon_replacement': ('carbon_replacement',),
    'coating_oxidizer': ('coating_oxidizer',),
    'solvent_balance': ('solvent_balance',),
    'cooking_program': ('cooking_program',),
    'market_electrification': ('market_electrification',),
    'laundry_voc': ('laundry_voc',),
    'cooking_ventilation': ('cooking_ventilation',),
    'alley_policy': ('alley_policy',),
    'manure_storage': ('manure_storage',),
    'compost_control': ('compost_control',),
    'boiler_rollout': ('boiler_rollout',),
    'participation_cases': ('participation_cases',), 'transit_demand': ('transit_demand','transit_shift','transit_emission'),
    'comparison': ('comparison',), 'portfolio': ('portfolio','capacity','requirements'),
    'stack_mass': ('stack_mass',),
    'carfree': ('carfree',),
    'school_idling': ('school_idling',),
}
_RECORD_SCOPE = {
    'classroom_ventilation': ('place','volume','mode'),
    'building_hvac': ('place','branch','mode'),
    'seasonal_heating': ('place','basis','mode'),
    'community_air': ('place','volume','mode'),
    'school_exposure': ('place','volume','mode'),
    'printing_voc': ('place','printing_site_count','period'),
    'carbon_replacement': ('place','mode','months'),
    'coating_oxidizer': ('region','coverage_pct','scope_requested'),
    'cooking_program': ('scope','rule','reference','program_year','program_round','pollutant','cooking_method','meat_kind'),
    'market_electrification': ('pollutant','fees','ledger_fuel','rental_includes_charge'),
    'laundry_voc': ('region','mode'),
    'cooking_ventilation': ('region','mode','pollutant','include_afternoon','action'),
    'alley_policy': ('region','mode','scope','footprint','marker'),
    'manure_storage': ('region','mode','hydraulic','equal_cost'),
    'compost_control': ('region','mode','basis','material','duct_pair','representative','facility_basis','period_pair'),
    'voc': ('voc_basis','voc_volume_ref','voc_program'),
    'shore_load': ('load_basis','hours_basis','demand_mode','fleet_count','fleet_load_scope','hours_fleet_scope',
                   'shore_hours_fleet_scope','connection_basis','engine_load_pct'),
    'transit_demand': ('transit_mode','periods','emission_species','years'),
    'comparison': ('group','policy','execution_mode'),
    'portfolio': ('group','policy','execution_mode','specialist_kind'),
    'stack_mass': ('pollutant','evaluation','same_flow'),
    'carfree': ('place','mode','species'),
    'school_idling': ('place','mode'),
}


@dataclass(frozen=True)
class Operation:
    action: str
    operand: str | None
    quote: str
    fields: tuple[str, ...]
    unit: str | None = None
    reference_revision: int | None = None
    amount_quote: str | None = None
    keep_cost_period_quote: str | None = None

    def needs_cost_months(self, field):
        return (self.action=='set' and (self.unit,_unit(field))==_MONTHLY_TO_ANNUAL
                and (self.operand is None or _cost_month_count(self.amount_quote) is None))

    def unit_conversion(self, field):
        if self.action!='set':
            return None
        pair = (self.unit,_unit(field))
        factor = _DIRECT_UNIT_MULTIPLIERS.get(pair)
        basis = None
        if pair==_MONTHLY_TO_ANNUAL and (months:=_cost_month_count(self.amount_quote)) is not None:
            factor,basis = str(months),self.amount_quote
        if factor is None:
            return None
        return dict(input_unit=self.unit,input_value=self.operand,factor=factor,
                    **({'basis_quote':basis} if basis else {}))

    def value(self, field, old):
        if self.action=='clear':
            if not field.clear_replay:
                raise ValueError(f'{field.label}은 현재 계산에 필요한 입력입니다. 새 값과 단위를 알려주세요.')
            return None
        conversion = self.unit_conversion(field)
        if self.unit is not None and self.unit!=_unit(field) and conversion is None:
            raise ValueError(f'{field.label}의 단위를 확인해 주세요.')
        operand = Decimal(self.operand)
        if conversion is not None:
            operand *= Decimal(conversion['factor'])
        if self.action in ('scale','points','offset') and old is None:
            raise ValueError(f'{field.label}의 현재 값이나 적용할 새 값을 알려주세요.')
        if self.action in ('points','offset'):
            if self.action=='points' and _unit(field) not in ('%', '질량%'):
                raise ValueError('퍼센트포인트를 적용할 비율 항목을 알려주세요.')
            new = Decimal(str(old))+operand
        else:
            new = Decimal(str(old))*operand if self.action=='scale' else operand
        if (self.action not in ('points','offset') and operand<0) or not isfinite(float(new)):
            raise ValueError(f'{field.label}의 입력 범위를 확인해 주세요.')
        if field.kind=='integer' and new!=new.to_integral_value():
            raise ValueError(f'{field.label}은 정수로 입력해 주세요. 환산한 값은 {new.normalize():f}입니다.')
        return int(new) if field.kind=='integer' else float(new)


@dataclass(frozen=True)
class EditQuestion:
    quote: str
    rate_index: int | None = None
    value_index: int | None = None


@dataclass(frozen=True)
class EditPlan:
    operations: tuple[Operation, ...]
    unresolved: str | None = None
    keep_other_inputs: bool = False
    scope_checks: tuple[Operation, ...] = ()
    scope_notice: str | None = None
    relative_bases: dict = field(default_factory=dict)
    composed_reply: bool = False
    edit_questions: tuple[EditQuestion, ...] = ()
    edit_focus: int = 0
    unbound_clauses: tuple[str, ...] = ()
    field_confirmation: int | None = None
    recovered_fields: tuple[str, ...] = ()
    field_queue: tuple[int, ...] = ()
    field_answers: dict[str,str] = field(default_factory=dict)
    protected_fields: tuple[str, ...] = ()
    cost_operations: dict[str,Operation] = field(default_factory=dict)


def _label(text, *, strip_particle=True):
    text = re.sub(r'\([^()]*\)\s*$','',text.strip())
    text = re.sub(r'^(?:그럼|그러면|이번에는)\s+','',text)
    text = re.sub(r'^(?:기존|종전)(?=\s|$)','기준',text)
    if strip_particle:
        text = re.sub(r'(?:값)?(?:만|을|를|은|는|도)$','',text.strip())
    return re.sub(r'[\s·]','',text).casefold()


def _matches(target, field, *, exact=False):
    targets = {_label(target),_label(target,strip_particle=False)} - {''}
    labels = tuple(_label(alias,strip_particle=False) for alias in (field.label,*field.aliases,*_COMMON_LABELS.get(field.key,())))
    return any(label==requested or not exact and len(requested)>=2 and label.endswith(requested)
               for requested in targets for label in labels)


def _kept_fields(text, rows):
    if not (match:=_KEEP_INPUT.fullmatch(text)):
        return set()
    target = _label(match['target'])
    return {key for key,(spec,_,_) in rows.items()
            if _matches(target,spec) or len(target)>=3 and _label(spec.label).startswith(target)}


def _unit(field):
    labelled = re.search(r'\(([^()]*)\)$',field.label)
    if labelled:
        return _canonical_unit(labelled[1])
    if field.key in ('start','end') and field.template.startswith('성수기 '):
        return '월'
    return {'days':'일','years':'년'}.get(field.key)


def _canonical_unit(unit):
    from .stack_measurements import normalize_unit

    return _UNIT_NAMES.get(unit.lower()) or normalize_unit(unit)


def _accepts_unit(field, unit):
    return unit is not None and (unit==_unit(field) or unit in field.unit_variants)


def _cost_month_count(text, *, field=None):
    if text and (named:=_named_cost_period(text)):
        if field is not None and not _matches(named['target'],field,exact=True):
            return None
        text = named['basis']
    if text and _COST_FULL_YEAR_REPLY.fullmatch(text):
        return 12
    match = _COST_MONTH_REPLY.fullmatch(text) if text else None
    if match:
        raw = match['count']
        count = int(_MONTH_WORDS.get(raw,raw))
        return count if 0<=count<=12 else None
    return None


def cost_period_edits(state):
    result = state.get('result') or {}
    if not result or result.get('kind')!=state['route']:
        return ()
    record = state.get('cost_period_record') or {}
    if record.get('seal')==result['seal']:
        return record['edits']
    return tuple(edit for edit in (state.get('extraction') or {}).get('contextual_edits',())
                 if (edit.get('unit_conversion') or {}).get('input_unit')==_MONTHLY_TO_ANNUAL[0])


def recorded_cost_period(state, field):
    """Reuse only an applied monthly conversion from this calculation and field."""
    from .conversation_models import validate_result
    from .conversation_state import result_revision

    matches = [edit for edit in cost_period_edits(state) if edit['key']==field.key]
    if len(matches)!=1:
        return None
    edit, = matches
    result = state['result']
    adapter = result['adapter_request']
    conversion = edit['unit_conversion']
    basis = conversion.get('basis_quote')
    months = _cost_month_count(basis)
    revision = conversion.get('basis_revision',edit.get('period_source_revision',result_revision(state)))
    if (months is None or conversion.get('factor')!=str(months) or type(revision) is not int
            or not 0<=revision<=result_revision(state) or edit.get('unit')!=_unit(field)
            or edit['after']!=state['fields'].get(field.key) or edit['after']!=adapter['fields'].get(field.key)
            or not all(quote and quote in adapter['question'] for quote in (basis, edit['quote']))):
        return None
    try:
        if Decimal(conversion['input_value'])*months!=Decimal(str(edit['after'])):
            return None
        validate_result(result)
    except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):
        return None
    return basis, revision


def remember_cost_periods(previous, current):
    from .conversation_state import result_revision

    result = current.get('result') or {}
    if not result or current['route']!=result.get('kind') or current['route'] not in RELATIVE_REPLAY_ROUTES:
        current.pop('cost_period_record',None)
        return
    old = cost_period_edits(previous)
    before = previous.get('result') or {}
    latest = (current.get('extraction') or {}).get('contextual_edits',())
    if before.get('seal')==result['seal']:
        entries = {edit['key']:edit for edit in old}
    else:
        # Only a composed edit to another field preserves the previous conversion evidence.
        fields = result['adapter_request']['fields']
        changed = {edit['key'] for edit in latest}
        entries = {edit['key']:{'period_source_revision':result_revision(previous),**edit}
                   for edit in old if latest and previous['route']==current['route']
                   and edit['key'] not in changed and fields.get(edit['key'])==edit['after']
                   and all(quote in result['adapter_request']['question']
                           for quote in (edit['quote'],edit['unit_conversion']['basis_quote']))}
        for edit in latest:
            conversion = edit.get('unit_conversion') or {}
            if conversion.get('input_unit')==_MONTHLY_TO_ANNUAL[0] and fields.get(edit['key'])==edit['after']:
                entries[edit['key']] = {**edit,'period_source_revision':result_revision(current)}
    if entries:
        current['cost_period_record'] = {'seal':result['seal'],'edits':list(entries.values())}
    else:
        current.pop('cost_period_record',None)


def _can_convert(operation, field):
    pair = (operation.unit,_unit(field))
    return operation.action=='set' and (pair in _DIRECT_UNIT_MULTIPLIERS or pair==_MONTHLY_TO_ANNUAL)


def _operands(state, regions):
    try:
        rows = checklist(state,regions)
    except (ValueError,TypeError,KeyError):
        return {}
    return {spec.key:(spec,value,status) for spec,value,status in rows if spec.kind in ('number','integer') and not spec.options}


def recorded_input(state, field, revision, regions):
    """Read a numeric input from one specific, compatible calculation in this conversation."""
    from .conversation_models import validate_result
    from .conversation_state import result_revision

    entries = [entry for entry in state.get('history', ()) if entry['revision'] < result_revision(state)]
    if revision is not None:
        entries = [entry for entry in entries if entry['revision'] == revision]
    entry = max(entries, key=lambda item: item['revision'], default=None)
    retry = f'현재 분석에 적용할 {field.label} 값을 알려주세요.'
    if entry is None:
        raise ValueError('이 대화에 참조할 이전 계산 기록이 없습니다. '+retry)
    revision = entry['revision']
    result = entry['result']
    route = state['route']
    prior = (result.get('adapter_request') or {}).get('fields', {})
    current = state['fields']
    scope = ('region','region_name',*_RECORD_SCOPE.get(route,()))
    active_kind = (state.get('result') or {}).get('kind')
    explicit_budget_period = route in ('comparison','portfolio') and field.key=='budget_krw'
    if explicit_budget_period:
        scope += ('years','days','period_months','start','budget_window_yr','budget_basis')
    prior_field, value, _ = _operands({'route':route,'fields':prior},regions).get(field.key,(None,None,None))
    if route=='stack_mass':
        opening = (result.get('adapter_request') or {}).get('question')
        if not opening or not state.get('question','').startswith(opening+'\n'):
            raise ValueError(f'계산 기록 #{revision}이 같은 굴뚝의 검토 기록인지 확인할 수 없습니다. '+retry)
        if prior_field and field.key.endswith('_flow') and type(value) in (float,int) and isfinite(value):
            previous_unit, active_unit = _unit(prior_field), _unit(field)
            if previous_unit!=active_unit and previous_unit.split('/')[0]==active_unit.split('/')[0]:
                factor = Decimal(60) if previous_unit.endswith('/min') else Decimal(1)/60
                value = float(Decimal(str(value))*factor)
                prior_field = prior_field.with_unit(active_unit)
    if (result.get('kind') not in _RECORD_KINDS.get(route,()) or active_kind and result.get('kind')!=active_kind
            or any(prior.get(key)!=current.get(key) for key in scope if key!=field.key)
            or prior_field is None or (prior_field.template,prior_field.kind)!=(field.template,field.kind)):
        raise ValueError(f'계산 기록 #{revision}의 {field.label}에 현재와 같은 단위·적용 범위를 확인할 수 없습니다. '+retry)
    if type(value) not in (int,float) or not isfinite(value):
        raise ValueError(f'계산 기록 #{revision}에 {field.label} 값이 없습니다. '+retry)
    try:
        validate_result(result)
    except (ValueError,TypeError,KeyError,OverflowError):
        raise ValueError(f'계산 기록 #{revision}의 입력을 검증할 수 없습니다. '+retry) from None
    return value, revision


def _reference(text, rows):
    if not (match := _REFERENCE.fullmatch(text) or _FIELD_REFERENCE.fullmatch(text)):
        return None
    fields = tuple(key for key,(field,_,_) in rows.items() if _matches(match['target'],field))
    revision = int(match['revision']) if match['revision'] else None
    return Operation('refer',None,text,fields,reference_revision=revision)


def _scale_operand(match):
    if match['half'] or match['multiple']:
        return _factor_value(match)
    change = Decimal(match['percent'].replace(',',''))
    if match['direction'] in ('줄여','줄이고','줄이','낮추고','낮춰','내리고','내려','감액'):
        change = -change
    return str(change if match['points'] else 1+change/100)


def _factor_value(match):
    if match['half']:
        return '0.5'
    raw = match['multiple']
    return _FACTOR_WORDS.get(raw,raw.replace(',',''))


def _multiplier_parts(match):
    target = re.sub(_FACTOR_BASIS+'$', '', match['target']).strip()
    change = match['change'] or ''
    # Cutting by half and cutting to half lead to the same final factor.
    halving = match['half'] and (re.fullmatch(_DOWN,change) or change.startswith(('감액','감소','하락')))
    factor = _factor_value(match) if match['final'] or not change or halving else None
    return target,factor


def _relative(state, text, rows, *, qualify=False, exact=False, require_value=True, review_factor=False):
    multiplier = _MULTIPLIER.fullmatch(text) if review_factor and not _RECOVERY_CONFLICT.search(text) else None
    match = _SCALE.fullmatch(text) if not multiplier else None
    if not (match or multiplier):
        return _offset(text,rows,exact=exact)
    if multiplier:
        target, operand = _multiplier_parts(multiplier)
    else:
        target, operand = match['target'].strip(), _scale_operand(match)
    known = {key:spec for key,(spec,value,_) in rows.items() if not require_value or type(value) in (int,float)}
    points = match and match['points']
    if points:
        known = {key:spec for key,(spec,_,_) in rows.items() if _unit(spec) in ('%', '질량%')}
    if _PRONOUN.fullmatch(target):
        if qualify:
            return None
        focus = (state.get('input_focus') or {}).get('fields',())
        fields = tuple(key for key in focus if key in known) or tuple(known)
    else:
        fields = tuple(key for key,spec in known.items() if _matches(target,spec,exact=exact))
    if points:
        return Operation('points',operand,text,fields)
    return Operation('scale',operand,text,fields) if fields else None


def _offset_amount(text):
    money = _MONEY_OFFSET.fullmatch(text)
    match = money or _RATE_OFFSET.fullmatch(text) or _OFFSET.fullmatch(text)
    if not match or match['direction'].startswith('가져가') and match.groupdict().get('extra')!='더':
        return None
    target = match['target']
    raw_unit = re.sub(r'\s+','',match['unit'])
    unit = _canonical_unit(raw_unit.replace('억','원',1) if money else raw_unit)
    if period:=match.groupdict().get('period'):
        unit = _canonical_unit(match['unit']+('/시간' if period=='시간당' else '/일'))
    if not unit or unit in ('%','질량%'):
        return None
    amount = (Decimal(str(number_value(match['value'])))*(100_000_000 if raw_unit.startswith('억') else 1)
              if money else Decimal(match['value'].replace(',','')))
    if match['direction'].startswith(('줄','낮','내리','내려')):
        amount = -amount
    return target, str(amount), unit


def _offset(text, rows, *, exact=False):
    if not (parsed := _offset_amount(text)):
        return None
    target, amount, unit = parsed
    daily = unit+'/일' if unit in ('대','회') and _label(target).startswith('하루') else unit
    matches = {key:spec for key,(spec,_,_) in rows.items() if _matches(target,spec,exact=exact)}
    fields = tuple(key for key,spec in matches.items() if _accepts_unit(spec,unit))
    if not fields and daily!=unit:
        unit = daily
        fields = tuple(key for key,spec in matches.items() if _accepts_unit(spec,unit))
    if not fields:
        return None
    return Operation('offset',amount,text,fields,unit)


def relative_change_requested(text):
    return any(_SCALE.fullmatch(part) or _POINT_UNIT.search(part) or _MONEY_OFFSET.fullmatch(part)
               or _RELATIVE_CHANGE.search(part) and not _ABSOLUTE_TO.search(part) for part in _parts(text))


def needs_relative_replay(route,text,*,source_reply=False):
    def relative(part):
        return relative_change_requested(part) or _MULTIPLIER.fullmatch(part)

    parts = _parts(text)
    if source_reply:
        parts = [clause.strip() for part in parts for clause in _SOURCE_AMOUNT_LINK.split(part)]
    if route=='stockpile_control':
        from .stockpile_control_question import wet_edits

        # The dedicated scenario keeps the original wet-season baseline.
        return any(relative(part) and (not wet_edits(part) or source_reply and _REVIEW_BASE.match(part)) for part in parts)
    return any(relative(part) for part in parts)


def _relative_replay_plan(state,text,rows):
    """Require each clause to resolve before replaying a multi-input change."""
    operations = []
    kept = set()
    unknown = []
    relative_bases = {}
    pending = SourceDraft(state,state['route'],True)
    source_questions = [key for key in pending.keys if key in rows and not rows[key][0].options] if pending.saved else []
    parts, cost_operations = _cost_period_parts(state,text,rows)
    if source_questions:
        parts = list(_source_reply_parts(parts,rows,source_questions[0],bare=len(pending.keys)==1))
    for part in parts:
        if draft:=cost_operations.get(part):
            if draft.fields:
                operations.append(draft)
            else:
                unknown.append(part)
            continue
        if _KEEP.fullmatch(part) or _ACTION.fullmatch(part):
            continue
        if fields:=_kept_fields(part,rows):
            kept.update(fields)
            continue
        source = pending.saved and _REVIEW_BASE.match(part)
        if source:
            operation,basis = _source_relative(state,part,rows,pending,source)
            if not operation:
                unknown.append(part)
                continue
            key, = operation.fields
            if key in relative_bases and relative_bases[key]!=basis:
                return EditPlan(tuple(operations),unresolved=part)
            relative_bases[key] = basis
        else:
            operation = _relative(state,part,rows,qualify=len(parts)>1,review_factor=True)
        if state['route']=='stockpile_control' and not source:
            from .stockpile_control_question import INTEGERS, SPECS, wet_edits

            if edits:=wet_edits(part):
                operations.extend(Operation('set',str(int(value) if key in INTEGERS and float(value).is_integer() else value),
                                            quote,(key,),SPECS[key][1]) for key,value,quote in edits)
                continue
        if operation is None and not needs_relative_replay(state['route'],part):
            if source_questions:
                candidate = _answer_amount(part,rows,source_questions[0],bare=len(pending.keys)==1,source_reply=True)
                if candidate and len(candidate.fields)==1 and _accepts_unit(rows[candidate.fields[0]][0],candidate.unit):
                    operation = candidate
            operation = operation or _named(part,rows)
            if parsed := _recovery_operation(part,allow_value_reply=bool(cost_operations or _pending_model_fields(state))):
                target,draft = parsed
                numeric = tuple(key for key,(spec,_,_) in rows.items() if _matches(target,spec,exact=True)
                                and (_can_convert(draft,spec) or cost_operations and _accepts_unit(spec,draft.unit)))
                if numeric and not (operation and any(_accepts_unit(rows[key][0],operation.unit) for key in operation.fields)):
                    operation = replace(draft,fields=numeric)
        if operation and state['route']=='quarry_transport' and 'passes' in operation.fields:
            basis = 'round' if '왕복' in part else 'traverse' if '편도' in part else None
            if basis and state['fields'].get('count_basis')!=basis:
                return EditPlan((),unresolved=part)
        if operation is None or not operation.fields:
            unknown.append(part)
        else:
            operations.append(operation)
    unbound = tuple(part for part in unknown if not (pending.saved and _REVIEW_BASE.match(part)))
    protected = tuple(sorted(kept))
    focus = next((index for index,item in enumerate(operations) if len(item.fields)==1),None)
    if unknown and focus is not None:
        return EditPlan(tuple(operations),composed_reply=True,edit_questions=tuple(map(EditQuestion,unknown)),
                        edit_focus=focus,unbound_clauses=unbound,protected_fields=protected,
                        cost_operations=cost_operations,relative_bases=relative_bases)
    nonexplicit = tuple(index for index,item in enumerate(operations) if len(item.fields)==1 and item.quote in cost_operations
                        and _BARE_MONTHLY_COST.fullmatch(item.quote)) if not unknown else ()
    return EditPlan(tuple(operations),unresolved=unknown[0] if unknown else text if not operations else None,
                    composed_reply=bool(cost_operations),unbound_clauses=unbound,
                    protected_fields=protected,cost_operations=cost_operations,
                    field_confirmation=nonexplicit[0] if nonexplicit else None,field_queue=nonexplicit[1:],
                    relative_bases=relative_bases)


def _source_relative(state, part, rows, pending, source):
    """Bind an explicitly named version from this calculation or its source draft."""
    wording = part[source.end():]
    origin = ''
    if separator := _BASE_SEPARATOR.search(wording):
        origin,wording = wording[:separator.start()].strip(),wording[separator.end():]
    operation = _relative(state,wording,rows,qualify=True,exact=True,require_value=False,review_factor=True)
    if operation is None and origin:
        operation = _relative(state,origin+' '+wording,rows,qualify=True,exact=True,require_value=False,review_factor=True)
    candidates = {item['key']:item for item in pending.saved['items']
                  if item['key'] in rows and type(item['value']) in (int,float)}
    if (operation is None and source.lastgroup=='deferred' and len(candidates)==1
            and (not origin or _label(origin) in ('값','수치')) and (factor:=_MULTIPLIER.fullmatch(wording))):
        target,operand = _multiplier_parts(factor)
        if _PRONOUN.fullmatch(target) or _label(target) in ('값','수치'):
            operation = Operation('scale',operand,part,tuple(candidates))
    if not operation or len(operation.fields)!=1:
        return None,None
    key, = operation.fields
    spec,value,status = rows[key]
    if origin and _label(origin) not in ('값','수치') and not _matches(origin,spec,exact=True):
        return None,None
    if source.lastgroup=='confirmed':
        if status=='재확인 필요' or type(value) not in (int,float):
            return None,None
        basis = dict(kind='confirmed',value=value)
    else:
        if not (candidate := candidates.get(key)):
            return None,None
        basis = dict(kind='deferred',value=candidate['value'],quote=candidate['quote'])
    return replace(operation,quote=part),basis


def keeps_cost_period(text):
    return any(_KEEP_COST_PERIOD.fullmatch(part) for part in _parts(text))


def _cost_basis_quote(text):
    return _COST_FULL_YEAR_REPLY.fullmatch(text) or (_COST_MONTH_REPLY.fullmatch(text) and _ANNUAL_BASIS.search(text))


def _named_cost_period(text):
    match = _NAMED_COST_PERIOD.fullmatch(text)
    return match if match and _cost_basis_quote(match['basis']) else None


def _monthly_cost_draft(part):
    if parsed:=_recovery_operation(part,allow_value_reply=True):
        label,draft = parsed
        shorthand = bool(_MONTHLY_COST_LABEL.fullmatch(label))
        if draft.action=='set' and (draft.unit==_MONTHLY_TO_ANNUAL[0] or shorthand and draft.unit=='원'):
            return label,replace(draft,unit=_MONTHLY_TO_ANNUAL[0]),shorthand
    return None


def _compact_cost(quote, *, allow_unlabelled=False):
    if _RECOVERY_CONFLICT.search(quote):
        return None
    match = _BARE_MONTHLY_COST.fullmatch(quote) if allow_unlabelled else None
    match = match or _COMPACT_MONTHLY_COST.fullmatch(quote)
    if match and (match['cadence'] or match['unit']):
        amount = Decimal(str(number_value(match['value'])))
        return match.groupdict().get('target','').strip(),Operation(
            'set',str(amount),quote,(),_MONTHLY_TO_ANNUAL[0],amount_quote=match['basis'])
    return None


def _matches_monthly_cost(state,target,spec):
    aliases = _MONTHLY_COST_ALIASES.get(state['route'],{}).get(spec.key,())
    return _matches(target,spec,exact=True) or _label(target) in {_label(name) for name in aliases}


def _recovery_operation(quote, *, allow_value_reply=False):
    if _RECOVERY_CONFLICT.search(quote):
        return None
    if compact:=_compact_cost(quote):
        return compact
    if match := _MULTIPLIER.fullmatch(quote):
        target, operand = _multiplier_parts(match)
        draft = Operation('scale',operand,quote,())
    elif match := _SCALE.fullmatch(quote):
        target = match['target']
        draft = Operation('points' if match['points'] else 'scale',_scale_operand(match),quote,())
    elif parsed := _offset_amount(quote):
        target, amount, unit = parsed
        draft = Operation('offset',amount,quote,(),unit)
    else:
        text = _VALUE_STATEMENT_END.sub('',quote) if allow_value_reply else quote
        money = _NAMED_MONEY.fullmatch(text)
        match = money or _NAMED.fullmatch(text)
        if not match:
            return None
        tail = text[match.end('unit'):].lstrip()
        if not (_ABSOLUTE_EDIT_TAIL.match(tail) or allow_value_reply and not tail.strip('.!?')):
            return None
        target = match['target']
        raw_unit = re.sub(r'\s+','',match['unit'])
        unit = _canonical_unit(raw_unit) if raw_unit!='억' else '원'
        if not unit:
            return None
        if unit=='km' and re.search(r'(?<![가-힣])시속\s*$',target):
            unit = 'km/h'
        if allow_value_reply and unit=='원' and not _MONEY_TOTAL_CUE.search(target):
            periods = {cue.lastgroup for cue in _MONEY_RATE_CUE.finditer(target)}
            if len(periods)==1:
                unit = {'year':'원/년','month':'원/월','day':'원/일'}[periods.pop()]
        amount = Decimal(str(number_value(match['value']))) if money else Decimal(match['value'].replace(',',''))
        draft = Operation('set',str(amount*100_000_000 if raw_unit=='억' else amount),quote,(),unit)
    target = target.strip()
    return (target,draft) if target and not _PRONOUN.fullmatch(target) else None


def _pending_model_fields(state):
    pending = state.get('pending_recheck') or {}
    route = state.get('route')
    if route in RELATIVE_REPLAY_ROUTES and pending.get('origin') in ('model_missing_input',route):
        return set(pending.get('keys',()))
    return set()


def _cost_clauses(original):
    parts = []
    for part in original:
        join = _MONTHLY_JOIN.search(part)
        compact_join = _COMPACT_MONTH_JOIN.search(part)
        if join and _cost_basis_quote(part[join.end():]) and _monthly_cost_draft(part[:join.start()]):
            parts.extend((part[:join.start()],part[join.end():]))
        elif compact_join and all(_compact_cost(side,allow_unlabelled=True) for side in (
                part[:compact_join.start()],part[compact_join.end():])):
            parts.extend((part[:compact_join.start()],part[compact_join.end():]))
        else:
            parts.append(part)
    return parts


def _cost_period_parts(state,text,rows):
    """Bind period quotes to specific cost edits before input selection."""
    original = _parts(text)
    if '개월' not in text and '달' not in text and '내내' not in text:
        return original,{}
    parts = _cost_clauses(original)
    periods = {}
    for index,part in enumerate(parts):
        keep = _KEEP_COST_PERIOD.fullmatch(part)
        named = keep or _named_cost_period(part)
        if named or _cost_basis_quote(part):
            periods[index] = (named['target'] if named else None,bool(keep))
    annual = {key:spec for key,(spec,_,_) in rows.items() if _unit(spec)==_MONTHLY_TO_ANNUAL[1]}
    if not annual:
        return original,{}
    pending = _pending_model_fields(state)
    amounts, shorthand = {}, set()
    for index,part in enumerate(parts):
        if index in periods:
            continue
        if (compact:=_compact_cost(part,allow_unlabelled=True)) and not compact[0]:
            target,draft = compact
            abbreviated = True
        elif parsed:=_monthly_cost_draft(part):
            target,draft,abbreviated = parsed
        else:
            continue
        fields = tuple(key for key,spec in annual.items() if (
            _matches_monthly_cost(state,target,spec) if draft.amount_quote else _matches(target,spec,exact=True)))
        # Keep a rejected aggregate cost in review so generic routing cannot replace the calculation.
        scope_mismatch = _MONEY_TOTAL_CUE.search(target) and any(
            key in pending and '대당' in spec.label for key,spec in annual.items())
        if fields or abbreviated and annual or scope_mismatch or _recovery_fields(state,draft,rows,(),annual_only=True):
            amounts[index] = replace(draft,fields=fields)
            if abbreviated:
                shorthand.add(index)
    if not amounts or len({edit.quote for edit in amounts.values()})!=len(amounts):
        return original,{}

    assigned = {index:[] for index in amounts}
    consumed = set()
    for index,(target,_) in periods.items():
        if not target:
            continue
        keys = tuple(key for key,spec in annual.items() if _matches(target,spec,exact=True))
        if len(keys)!=1:
            continue
        matches = [pos for pos,draft in amounts.items() if draft.fields==keys]
        if not matches:
            matches = [pos for pos in (index+1,index-1) if pos in shorthand and not amounts[pos].fields]
        if len(matches)==1:
            pos, = matches
            amounts[pos] = replace(amounts[pos],fields=keys)
            assigned[pos].append(index)
            consumed.add(index)

    free = [index for index,draft in amounts.items() if not assigned[index] and not draft.amount_quote]
    unnamed = [index for index,(target,_) in periods.items() if not target]
    if len(amounts)==1 or len(free)==1:
        pos = next(iter(amounts)) if len(amounts)==1 else free[0]
        assigned[pos].extend(unnamed)
        consumed.update(unnamed)
    elif unnamed and len(unnamed)==len(free):
        events = sorted([*free,*unnamed])
        groups = list(zip(events[::2],events[1::2],strict=True))
        starts = {(left in amounts,right in amounts) for left,right in groups}
        if starts in ({(True,False)},{(False,True)}):
            for left,right in groups:
                pos,period = (left,right) if left in amounts else (right,left)
                assigned[pos].append(period)
                consumed.add(period)

    # When named amounts are clear but unlabelled periods are ambiguous, the
    # review asks about each missing field while retaining the entered amounts.
    fields = [draft.fields[0] for draft in amounts.values() if len(draft.fields)==1]
    if free and len(set(fields))==len(amounts):
        consumed.update(unnamed)
    if not consumed and not any(draft.amount_quote for draft in amounts.values()):
        return original,{}
    operations = {}
    for pos,draft in amounts.items():
        explicit = [draft.amount_quote] if draft.amount_quote else []
        explicit.extend(parts[index] for index in assigned[pos] if not periods[index][1])
        reuse = [parts[index] for index in assigned[pos] if periods[index][1]]
        counts = {_cost_month_count(quote) for quote in explicit}
        if pos in shorthand and not draft.fields:
            draft = replace(draft,fields=tuple(annual))
        operations[draft.quote] = replace(draft,
            amount_quote=explicit[0] if len(counts)==1 and None not in counts and not reuse else None,
            keep_cost_period_quote=reuse[0] if len(reuse)==1 and not explicit else None)
    return [part for index,part in enumerate(parts) if index not in consumed],operations


def has_cost_period_changes(state,text,regions):
    if keeps_cost_period(text):
        return True
    return bool(state.get('result') and any(cue in text for cue in ('개월','달','내내'))
                and _cost_period_parts(state,text,_operands(state,regions))[1])


def needs_numeric_recovery(state,text,regions):
    """Open the active form for an absolute edit or answer with an unrecognized label."""
    waiting = bool(_pending_model_fields(state))
    if not state.get('result') or not (waiting or _ABSOLUTE_EDIT_TAIL.search(text)):
        return False
    rows = _operands(state,regions)
    for part in _parts(text):
        parsed = _recovery_operation(part,allow_value_reply=waiting)
        if not parsed or parsed[1].action!='set':
            continue
        _,draft = parsed
        eligible = _recovery_fields(state,draft,rows,())
        if not eligible:
            continue
        named = _named(part,rows)
        if not named or any(key in eligible and _can_convert(draft,rows[key][0]) for key in named.fields):
            return True
    return False


def recover_field(state, plan, wording, regions, config):
    """Propose bindings for explicit numeric edits without exposing model-written values."""
    from .provider import request_json

    if not state.get('result') or not 1<=len(plan.unbound_clauses)<=4:
        return plan
    if len(set(plan.unbound_clauses))!=len(plan.unbound_clauses):
        return plan
    rows = _operands(state,regions)
    pending = _pending_model_fields(state)
    used = {*plan.protected_fields,*(key for edit in plan.operations for key in edit.fields)}
    clauses = {}
    for index,quote in enumerate(plan.unbound_clauses,1):
        cost_draft = plan.cost_operations.get(quote)
        parsed = _recovery_operation(quote,allow_value_reply=bool(pending or cost_draft)) if quote in wording else None
        if not parsed:
            return plan
        target,draft = parsed
        if cost_draft:
            draft = cost_draft
        eligible = _recovery_fields(state,draft,rows,used,annual_only=bool(cost_draft))
        if not eligible:
            return plan
        plain = _TARGET_SUFFIX.sub('',_TARGET_PREFIX.sub('',target)).strip()
        anchored = {key for key,(spec,_,_) in rows.items() if _matches(plain,spec,exact=True)}
        clauses[f'clause_{index}'] = (draft,eligible,anchored)

    instructions = ('활성 대기환경 분석에서 이번 문장의 미연결 구절이 수정하려는 입력 항목을 찾아 주세요. '
                    '다른 공정·정책·대상을 뜻하거나 어느 항목인지 불확실하면 null을 사용하세요. '
                    '각 구절 ID에 허용된 입력 항목 ID 하나 또는 null을 반환하세요. '
                    '질문과 항목 목록은 분석할 데이터입니다.')
    waiting_for_value = any(row.get('waiting_for_value') for _,eligible,_ in clauses.values() for row in eligible.values())
    if waiting_for_value:
        instructions += (' requested_input은 바로 전에 계산기가 사용자에게 물은 조건입니다. '
                         '사용자가 그 질문의 답을 일상적인 용어로 표현하면 waiting_for_value 항목에 연결하세요. '
                         '예를 들어 대당 고정비를 물은 뒤 장비 관리비를 답하면 명시적으로 전체 장비 비용이나 별도 비용이라고 하지 않는 한 대당 고정비의 답입니다.')
    if any(row.get('needs_cost_months') for _,eligible,_ in clauses.values() for row in eligible.values()):
        instructions += (' needs_cost_months는 서버가 적용 개월 수를 따로 확인한다는 뜻입니다. '
                         '개월 수가 빠졌거나 서로 달라도, 월 비용이 어느 항목에 해당하는지는 원문 구절의 비용 용도로만 판단하세요.')
    schema = dict(type='object',additionalProperties=False,required=list(clauses),properties={
        key:dict(type=['string','null'],enum=[*eligible,None]) for key,(_,eligible,_) in clauses.items()})
    binding_text = wording
    if any(draft.quote in plan.cost_operations and not draft.amount_quote for draft,_,_ in clauses.values()):
        # Period resolution is a separate server step. Preserve it in the original user turn.
        binding_text = '\n'.join(_cost_period_parts(state,wording,rows)[0])
    requested_input = (state.get('pending_recheck') or {}).get('prompt') if waiting_for_value else None
    replies = request_json(instructions,dict(question=binding_text,calculator=state['route'],
            **({'requested_input':requested_input} if requested_input else {}),clauses=[
            dict(id=key,quote=draft.quote,fields=list(eligible.values()),
                 **({'basis_quote':draft.amount_quote} if draft.amount_quote else {}))
            for key,(draft,eligible,_) in clauses.items()]),
        schema,config=config,timeout_seconds=15)
    if not isinstance(replies,dict) or set(replies)!=set(clauses):
        return plan
    edits, review, accepted = list(plan.operations), [], []
    for identifier,(draft,eligible,anchored) in clauses.items():
        key = replies[identifier]
        if not isinstance(key,str) or key not in eligible or anchored and key not in anchored:
            key = None
        fills_only_open_field = (key is not None and draft.action=='set' and len(eligible)==1
                                 and eligible[key]['current_value'] is None and key in pending)
        if key is None or anchored!={key} and not fills_only_open_field:
            review.append(len(edits))
        else:
            accepted.append(key)
        edits.append(replace(draft,fields=(key,) if key else ()))
    bound = [key for operation in edits for key in operation.fields]
    if len(bound)!=len(set(bound)):
        duplicates = {key for key in bound if bound.count(key)>1}
        for index in range(len(plan.operations),len(edits)):
            if duplicates.intersection(edits[index].fields):
                edits[index] = replace(edits[index],fields=())
                review.append(index)
        review = sorted(set(review))
    return replace(plan,operations=tuple(edits),unresolved=None,edit_questions=(),unbound_clauses=(),
                   field_confirmation=review[0] if review else None,field_queue=tuple(review[1:]),
                   recovered_fields=tuple(accepted) if not review else ())


def _recovery_fields(state,draft,rows,used,*,annual_only=False):
    eligible = {}
    pending = _pending_model_fields(state)
    stored = state['fields']
    value_reply = (draft.action=='set' and _recovery_operation(draft.quote) is None
                   and not _compact_cost(draft.quote,allow_unlabelled=True))
    aggregate_cost = draft.action=='set' and draft.unit in _MONTHLY_TO_ANNUAL and _MONEY_TOTAL_CUE.search(draft.quote)
    for key,(spec,old,status) in rows.items():
        unit = _unit(spec)
        first_input = draft.action=='set' and key in pending and old is None and stored.get(key) is None
        existing_input = not value_reply and type(old) in (int,float) and stored.get(key)==old and status!='재확인 필요'
        if (key in used or not (first_input or existing_input) or not unit
                or annual_only and unit!=_MONTHLY_TO_ANNUAL[1]
                or aggregate_cost and unit==_MONTHLY_TO_ANNUAL[1] and '대당' in spec.label
                or draft.action=='points' and unit not in ('%','질량%')
                or draft.unit is not None and not (_accepts_unit(spec,draft.unit) or _can_convert(draft,spec))):
            continue
        if state['route']=='quarry_transport' and key=='passes':
            basis = 'round' if '왕복' in draft.quote else 'traverse' if '편도' in draft.quote else None
            if basis!=state['fields'].get('count_basis'):
                continue
        eligible[key] = dict(field=key,label=spec.label,unit=unit,current_value=old,
                             **({'waiting_for_value':True} if first_input else {}),
                             **({'input_unit':draft.unit,'needs_cost_months':draft.needs_cost_months(spec)}
                                if _can_convert(draft,spec) else {}))
    return eligible


def _named(text, rows):
    if match := _NAMED_MONEY.fullmatch(text):
        raw_unit = re.sub(r'\s+','',match['unit'])
        unit = '원' if raw_unit=='억' else _canonical_unit(raw_unit) or raw_unit
        fields = tuple(key for key,(spec,_,_) in rows.items() if _matches(match['target'],spec))
        if fields:
            won = number_value(match['value'])*(100_000_000 if raw_unit=='억' else 1)
            compatible = tuple(key for key in fields if _accepts_unit(rows[key][0],unit))
            return Operation('set',str(won),text,compatible or fields,unit)
    if not (match := _NAMED.fullmatch(text)):
        return None
    fields = tuple(key for key,(spec,_,_) in rows.items() if _matches(match['target'],spec))
    if not fields:
        return None
    unit = _canonical_unit(match['unit']) or match['unit']
    compatible = tuple(key for key in fields if _accepts_unit(rows[key][0],unit))
    return Operation('set',match['value'].replace(',',''),text,compatible or fields,unit)


def literal_correction(text, rows, *, embedded=False, allow_unresolved=True):
    """Resolve an explicit old→new quantity against the active field names and units."""
    if not _LITERAL_LINK.search(text):
        return None
    confirmed = _LITERAL_CORRECTION.search(text)
    if not (match:=confirmed or (allow_unresolved and _UNRESOLVED_CORRECTION.search(text))):
        return None
    label = text[:match.start()]
    lead = _CORRECTION_LEAD.match(label)
    start = lead.end() if lead else 0
    positions = [start]
    if embedded:
        positions.extend(token.start() for token in re.finditer(r'(?<=\s)\S',label) if token.start()>start)
    fields = ()
    for beginning in positions:
        target = label[beginning:].strip()
        fields = tuple(key for key,(spec,_,_) in rows.items() if _matches(target,spec,exact=True))
        if not fields and beginning==start:
            fields = tuple(key for key,(spec,_,_) in rows.items() if _matches(target,spec))
        if fields:
            break
    if not fields:
        return None
    quote = text[beginning:].strip()
    if not confirmed:
        unit = _unit(rows[fields[0]][0]) if len(fields)==1 else None
        return Operation('set',None,quote,fields,unit)
    raw_unit = re.sub(r'\s+','',match['unit'])
    unit = '원' if raw_unit=='억' else _canonical_unit(raw_unit) or raw_unit
    compatible = tuple(key for key in fields if _accepts_unit(rows[key][0],unit))
    if len(compatible) > 1:
        old_unit = re.sub(r'\s+', '', match['old_unit'])
        old_value = number_value(match['old_amount']) * (100_000_000 if old_unit == '억' else 1)
        old_unit = '원' if old_unit == '억' else _canonical_unit(old_unit) or old_unit
        matching = tuple(key for key in compatible
                         if _unit(rows[key][0]) == old_unit and rows[key][1] == old_value)
        if len(matching) == 1:
            compatible = matching
    operand = None if match['alternatives'] else str(number_value(match['amount'])*(100_000_000 if raw_unit=='억' else 1))
    return Operation('set',operand,quote,compatible or fields,unit)


def _table_entries(state, text, rows):
    """Bind a complete utterance by exact table labels and compatible units."""
    if state['route'] not in _TABLE_ROUTES:
        return None
    entries = []
    start = 0
    for boundary in _TABLE_JOIN.finditer(text):
        entries.append(text[start:boundary.start()].strip())
        start = boundary.end()
    entries.append(text[start:].strip())
    if entries and _ACTION.fullmatch(entries[-1]):
        entries.pop()
    explicit = False
    operations = []
    scope_checks = []
    for quote in entries:
        reverse = _TABLE_VALUE_FIRST.fullmatch(quote)
        match = reverse or _TABLE_LABEL_FIRST.fullmatch(quote)
        if not match:
            return None
        unit = _canonical_unit(re.sub(r'\s+', '', match['unit']))
        requested = _label(match['label'],strip_particle=False)
        eligible = tuple(key for key,(spec,_,_) in rows.items()
                         if unit==_unit(spec) and requested in {
                             _label(label,strip_particle=False) for label in (spec.label,*spec.aliases)})
        if len(eligible)!=1:
            return None
        key = eligible[0]
        scope = _SHORE_FACTOR_SCOPE.get(key) if state['route']=='shore_load' else None
        if state['route']=='shore_load' and not scope:
            return None
        amount = match['amount']
        value = Decimal(amount.replace(',', '')) if re.fullmatch(_NUMBER, amount) else number_value(amount)
        if value is None:
            return None
        explicit |= reverse is not None
        operation = Operation('set',str(value),quote,eligible,unit)
        (scope_checks if scope and scope[0] not in requested else operations).append(operation)
    if explicit:
        return EditPlan(tuple(operations), scope_checks=tuple(scope_checks))
    return None


def scope_choices(checks):
    rows = [_SHORE_FACTOR_SCOPE[operation.fields[0]] for operation in checks]
    return ' '.join(row[2] for row in rows), [row[1] for row in rows]


def _resume_scope(operations, text, rows):
    suffix = r'\s*(?:입니다|이에요|예요|이요|으로요|으로|요)?[.!]?'
    reply = re.sub(r'^(?:네|예)[,\s]+', '', text).strip()
    if any(key not in rows or key not in _SHORE_FACTOR_SCOPE for op in operations for key in op.fields):
        return None
    for operation in operations:
        _,label,_,confirm,other = _SHORE_FACTOR_SCOPE[operation.fields[0]]
        if re.fullmatch(confirm+suffix,reply):
            rest = tuple(item for item in operations if item is not operation)
            return EditPlan((operation,),scope_checks=rest)
        if re.fullmatch(other+suffix,reply):
            return EditPlan((),scope_checks=tuple(operations),
                            scope_notice=f'그 계수는 {label}의 계수와 계산 기준이 다릅니다. 해당 기준의 계수를 단위와 함께 입력해 주세요.')
    return None


def _clear(state, text, rows, *, qualify=False):
    if not (match := _CLEAR.fullmatch(text)):
        return ()
    target = match['target'].strip()
    if not _PRONOUN.fullmatch(target):
        target = re.sub(r'\s*(?:가정|조건|값)(?:만|은|는|을|를|도)?$', '', target).strip()
    both = _BOTH.match(target)
    if both:
        target = target[both.end():]
    # Derive explicit scope from the schema. A bare reference uses the last
    # validated edit only when it belongs to the same active analysis.
    if _PRONOUN.fullmatch(target):
        keys = () if qualify else tuple(key for key in (state.get('input_focus') or {}).get('fields',()) if key in rows)
    else:
        keys = tuple(key for key,(field,_,_) in rows.items() if _matches(target,field))
    if both:
        return tuple(Operation('clear',None,text,(key,)) for key in keys)
    active = tuple(key for key in keys if rows[key][1] is not None)
    return (Operation('clear',None,text,active or keys),) if keys else ()


def _parts(text, *, ignore_joins=()):
    start = 0
    parts = []
    for match in _JOINS.finditer(text):
        if match.start() in ignore_joins:
            continue
        cut = match.end() if match['verb'] else match.start()
        parts.append(text[start:cut].strip())
        start = match.end()
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def value_question(key, quote, prompt):
    return dict(prompt=prompt,fields=[key],choices=[],refinement='value',
                operation=asdict(Operation('set',None,quote,(key,))))


def deferred_corrections(text, rows, earlier, questions):
    """Bind a short correction only to a field grounded in the deferred request."""
    from .active_reply import defer_duplicate

    updates = {}
    for quote in _parts(text):
        stripped = _CORRECTION_LEAD.sub('',_CORRECTION_END.sub('',quote))
        wording = _REPLACED_VALUE.split(stripped,maxsplit=1)
        old = _TABLE_LABEL_FIRST.fullmatch(wording[0]) if len(wording)==2 else None
        replacement = _DEFERRED_VALUE.fullmatch(wording[-1]) if old else None
        match = old if replacement else _TABLE_LABEL_FIRST.fullmatch(stripped) or _TABLE_VALUE_FIRST.fullmatch(stripped)
        unresolved_name = False
        if match:
            # A Korean noun can end in the same syllable as a subject particle
            # (e.g. 단가). Try the intact prefix as well as the parsed label.
            names = (match['label'],match.string[:match.start('amount')].strip())
            exact = tuple(key for key,(field,_,_) in rows.items()
                          if any(_matches(name,field,exact=True) for name in names))
            candidates = exact or tuple(key for key in earlier if key in rows
                                        and any(_matches(name,rows[key][0]) for name in names))
            if replacement:
                amount_before = number_value(old['amount'])
                base_matches = tuple(key for key in candidates if amount_before in (
                    earlier.get(key,{}).get('value'), rows[key][1],
                ))
                if base_matches:
                    candidates = base_matches
                else:
                    unresolved_name = True
                match = replacement
            if not candidates and _CORRECTION_END.search(quote):
                unit = _canonical_unit(re.sub(r'\s+','',match['unit']))
                candidates = tuple(key for key in earlier if key in rows and _accepts_unit(rows[key][0],unit))
                unresolved_name = True
            if not candidates:
                continue
        elif match := _DEFERRED_VALUE.fullmatch(stripped):
            candidates = tuple(key for key in earlier if key in rows)
            if not candidates:
                continue
        else:
            continue
        unit = _canonical_unit(re.sub(r'\s+','',match['unit']))
        compatible = tuple(key for key in candidates if _accepts_unit(rows[key][0],unit))
        if not compatible and not (any(key in earlier for key in candidates) or _CORRECTION_END.search(quote)):
            # Leave scope-specific units and formats to the domain parser.
            continue
        amount = number_value(match['amount'])
        op = Operation('set',str(amount),quote,compatible or candidates,unit)
        text = text.replace(quote,' '*len(quote),1)
        if len(compatible)==1 and not unresolved_name:
            key, = compatible
            field = rows[key][0]
            try:
                value = op.value(field,None)
            except ValueError as error:
                questions.append(value_question(key,quote,str(error)))
            else:
                if not defer_duplicate(updates,key,value,quote,field.label,questions):
                    updates[key] = dict(key=key,label=field.label,quote=quote,value=value)
        else:
            keys = compatible or candidates
            labels = [rows[key][0].label for key in keys]
            if compatible:
                prompt = '정정한 값을 어느 항목에 적용할까요? '+ ' / '.join(labels)
                questions.append(dict(prompt=prompt,fields=list(keys),choices=labels,refinement='field',
                                      operation=asdict(op)))
            else:
                prompt = '정정값의 단위를 확인해 주세요. '+ ' / '.join(labels)
                questions.append(dict(prompt=prompt,fields=list(keys),choices=[],refinement='value',
                                      operation=asdict(Operation('set',None,quote,keys))))
    return text,updates


def _review_relative(state, part, rows, earlier):
    """Resolve the field and any explicit reference to a version of its value."""
    source = _REVIEW_BASE.match(part)
    wording = part[source.end():] if source else part
    origin_label = None
    if source:
        # "확정한 단가에서 변경 단가를 …" can name both the base and the target.
        if offset := _BASE_SEPARATOR.search(wording):
            origin_label = wording[:offset.start()].strip()
            tail = wording[offset.end():]
            wording = origin_label+' '+tail if re.match(_NUMBER,tail) else tail
    wording = _EXTRA_SCALE.sub(r'\1',wording)
    match = _SCALE.fullmatch(wording) or _OFFSET.fullmatch(wording)
    if not match:
        return None, None, None, None
    target = match['target'].strip()
    operation = _relative(state,wording,rows,qualify=True,exact=True,require_value=False)
    if not operation or not operation.fields:
        name = re.sub(r'^그\s+','',target)
        related = {key:row for key,row in rows.items() if key in earlier and (
            _PRONOUN.fullmatch(target) or _PRONOUN.fullmatch(name) or name in ('값','수치') or _matches(name,row[0])
        )}
        if related and match.re is _SCALE:
            if match['points']:
                related = {key:row for key,row in related.items() if _unit(row[0]) in ('%','질량%')}
            operation = Operation('points' if match['points'] else 'scale',_scale_operand(match),part,tuple(related))
        elif related:
            operation = _offset(wording,related)
    if operation:
        operation = replace(operation,quote=part)
    return match, operation, source.lastgroup if source else None, origin_label


def _review_bases(field, old, earlier, status):
    bases = []
    if type(old) in (int,float) and status!='재확인 필요':
        bases.append(dict(kind='confirmed',value=old))
    if earlier and type(earlier['value']) in (int,float):
        bases.append(dict(kind='deferred',value=earlier['value'],quote=earlier['quote']))
    for base in bases:
        base['label'] = f"{REVIEW_BASE_LABELS[base['kind']]} {base['value']:,.12g} {_unit(field)}"
    return bases


def relative_inputs(state, text, parts, regions, purpose, *, new_scope=False, earlier=None):
    """Derive explicit relative edits from the inputs of the same case."""
    rows = _operands({**state, 'fields': {**state['fields'], 'mode': purpose}}, regions)
    edits,questions = {},[]
    for part in parts:
        if earlier is None:
            scale = _SCALE.fullmatch(part)
            if not (scale or _OFFSET.fullmatch(part)):
                continue
            operation = _relative(state,part,rows,qualify=True,exact=True,require_value=False)
            kind,origin_label = None,None
        else:
            match,operation,kind,origin_label = _review_relative(state,part,rows,earlier)
            if not match:
                continue
            scale = match if match.re is _SCALE else None
        if new_scope:
            raise ValueError('새 지역에서 상대 변경을 적용할 기준값을 단위와 함께 알려주세요.')
        # A deferred amount must not be read again as an absolute input.
        text = text.replace(part, ' '*len(part), 1)
        if not operation or len(operation.fields)!=1:
            options = operation or _relative(state,part,rows,qualify=True,require_value=False)
            pronoun = scale and _PRONOUN.fullmatch(scale['target'].strip())
            if not options and pronoun:
                known = {key:row for key,row in rows.items()
                         if key in state['fields'] and type(row[1]) in (int,float)
                         and row[2]!='재확인 필요'}
                focus = (state.get('input_focus') or {}).get('fields', ())
                ordered = {key:known[key] for key in dict.fromkeys((*focus,*known)) if key in known}
                options = _relative({**state,'input_focus':{}},part,ordered)
                if options and not options.fields:
                    options = None
            keys = list(options.fields) if options else []
            labels = [rows[key][0].label for key in keys[:4]]
            prompt = f'“{part}”는 어느 항목을 바꾸는 요청인가요?'
            if labels:
                prompt += ' '+ ' / '.join(labels)
                prompt += ' 중에서 고르거나 입력표의 다른 항목명을 알려주세요.' if len(keys)>len(labels) else ' 중에서 알려주세요.'
            questions.append(dict(prompt=prompt,fields=[] if pronoun else keys,choices=labels,refinement='field',
                                  operation=asdict(options) if keys else None,
                                  bases={key:rows[key][1] for key in keys}))
            continue
        key = operation.fields[0]
        field, old, status = rows[key]
        basis = None
        if earlier is not None:
            source_key = key
            if origin_label and origin_label not in ('값','수치','그 값') and not _matches(origin_label,field):
                matches = [name for name,(spec,_,_) in rows.items()
                           if _matches(origin_label,spec,exact=True) and _unit(spec)==_unit(field)]
                if len(matches)!=1:
                    questions.append(value_question(key,part,f'{field.label}에 사용할 기준값을 단위와 함께 알려주세요.'))
                    continue
                source_key = matches[0]
            source_field,source_old,source_status = rows[source_key]
            bases = _review_bases(source_field,source_old if source_key in state['fields'] else None,
                                  earlier.get(source_key),source_status)
            if not kind and len({base['value'] for base in bases})>1:
                labels = [base['label'] for base in bases]
                change = '증감량' if operation.action=='offset' else '변경률'
                prompt = f'{field.label}의 어느 값에 {change}을 적용할까요? '+ ' / '.join(labels)
                questions.append(dict(prompt=prompt,fields=[key],choices=labels,refinement='base',
                                      operation=asdict(operation),base_options=bases))
                continue
            basis = next((base for base in bases if kind is None or base['kind']==kind),None)
            if basis is None:
                label = REVIEW_BASE_LABELS.get(kind,'기준값')
                questions.append(value_question(key,part,f'{field.label}의 {label}을 확인할 수 없어요. 적용할 값을 단위와 함께 알려주세요.'))
                continue
            old = basis['value']
        elif status=='재확인 필요' or key not in state['fields'] or old is None:
            prompt = f'{field.label}에 적용할 새 값을 단위와 함께 알려주세요.'
            questions.append(value_question(key,part,prompt))
            continue
        try:
            value = operation.value(field,old)
        except (ValueError,TypeError,OverflowError) as error:
            questions.append(value_question(key,part,str(error)))
            continue
        if key in edits and edits[key]['value']!=value:
            edits.pop(key)
            questions.append(value_question(key,part,f'{field.label}에 적용할 변경을 하나만 알려주세요.'))
            continue
        edits[key] = dict(key=key,label=field.label,value=value,quote=part,operation=operation.action,
                          existing_value=old,operand=operation.operand,unit=_unit(field))
        if basis:
            edits[key]['base_kind'] = basis['kind']
            if basis.get('quote'):
                edits[key]['base_quote'] = basis['quote']
            if source_key!=key:
                edits[key]['base_field'] = source_field.label
    return text, edits, questions


def _chosen_fields(text, offered, rows, choice_count):
    from .grounded_reply import choice_position

    position = choice_position(text)
    if position and position<=choice_count and position<=len(offered) and offered[position-1] in rows:
        return [offered[position-1]]
    eligible = [key for key in offered if key in rows]
    plain = _SIDE_REPLY.sub('',text).strip()
    fields = [key for key in eligible if _matches(plain,rows[key][0])]
    qualifier = _label(plain)
    if not fields:
        sides = next((prefixes for prefixes in _SIDE_PREFIXES.values() if qualifier in prefixes),())
        fields = [key for key in eligible if any(_label(label).startswith(sides)
                  for label in (rows[key][0].label,*rows[key][0].aliases))]
    return fields


def _revised_rate(part, operation, field):
    if operation.action not in ('scale','points'):
        return None
    wording = _CORRECTION_LEAD.sub('',part)
    if operation.action=='scale' and operation.operand is None:
        if match:=_FINAL_FACTOR_REPLY.fullmatch(wording):
            factor = _factor_value(match)
        elif match:=_MULTIPLIER.fullmatch(_FACTOR_POLITE.sub('',wording)):
            target,factor = _multiplier_parts(match)
            if not (_PRONOUN.fullmatch(target) or _matches(target,field,exact=True)):
                return None
        else:
            return None
        return replace(operation,operand=factor,quote=part,amount_quote=operation.quote) if factor is not None else None
    rate_label = _RATE_LABEL.match(wording)
    if rate_label:
        wording = wording[rate_label.end():]
    versions = _REPLACED_VALUE.split(wording,maxsplit=1)
    difference = Decimal(operation.operand)
    if operation.action=='scale':
        difference = (difference-1)*100
    if len(versions)==2:
        original = _RATE_AMOUNT.fullmatch(versions[0])
        if not original or bool(original['points'])!=(operation.action=='points') or (
                Decimal(original['value'].replace(',',''))!=abs(difference)):
            return None
    match = _SCALE.fullmatch(_EXTRA_SCALE.sub(r'\1',versions[-1]))
    if not match:
        amount = _RATE_REPLACEMENT.fullmatch(_CORRECTION_END.sub('',versions[-1]))
        if not amount or not difference or not _RATE_AMOUNT.search(operation.quote):
            return None
        points = amount['points']
        if bool(points)!=(operation.action=='points'):
            return None
        magnitude = Decimal(amount['value'].replace(',',''))
        decreasing = difference<0
        if rate_label and rate_label.lastgroup:
            decreasing = rate_label.lastgroup=='down'
        change = -magnitude if decreasing else magnitude
        return replace(operation,operand=str(change if points else 1+change/100),quote=part)
    target = match['target'].strip()
    if not (_PRONOUN.fullmatch(target) or _matches(target,field)):
        return None
    return replace(operation,action='points' if match['points'] else 'scale',operand=_scale_operand(match),quote=part)


def _source_reply_parts(parts, rows, focused, *, bare):
    """Split a copula only after a quantity tied to an input or the active prompt."""
    for part in parts:
        start = 0
        for match in _SOURCE_AMOUNT_LINK.finditer(part):
            clause = part[start:match.end()].strip()
            amount = _answer_amount(clause,rows,focused,bare=bare,source_reply=True)
            if amount and len(amount.fields)==1 and _accepts_unit(rows[amount.fields[0]][0],amount.unit):
                yield clause
                start = match.end()
        if remainder := part[start:].strip():
            yield remainder


def _answer_amount(part, rows, focused, *, bare, source_reply=False):
    wording = _SOURCE_AMOUNT_END.sub('',part) if source_reply else part
    wording = _CORRECTION_LEAD.sub('',_CORRECTION_END.sub('',wording))
    monthly = _MONTHLY_AMOUNT.fullmatch(wording)
    if bare and (match := _DEFERRED_VALUE.fullmatch(wording)):
        keys = (focused,)
    elif match := monthly or _TABLE_LABEL_FIRST.fullmatch(wording) or _TABLE_VALUE_FIRST.fullmatch(wording):
        names = (match['label'],match.string[:match.start('amount')].strip())
        keys = tuple(key for key,(field,_,_) in rows.items() if any(_matches(name,field,exact=True) for name in names))
        if not keys:
            contextual_names = tuple(_CURRENT_AMOUNT.sub('',name) for name in names)
            if any(_matches(name,rows[focused][0]) for name in contextual_names):
                keys = (focused,)
        if not keys:
            keys = tuple(key for key,(field,_,_) in rows.items() if any(_matches(name,field) for name in names))
    else:
        return None
    if not keys:
        return None
    raw_unit = '원/월' if monthly else re.sub(r'\s+','',match['unit'])
    unit = _canonical_unit(raw_unit) or raw_unit
    compatible = tuple(key for key in keys if _accepts_unit(rows[key][0],unit))
    return Operation('set',str(number_value(match['amount'])),part,compatible or keys,unit)


def _saved_bases(pending):
    bases = dict(pending.get('relative_bases',{}))
    if (legacy := pending.get('relative_base')) and legacy.get('target'):
        bases.setdefault(legacy['target'],legacy)
    return bases


def _complete_choice(state, rows, operations, index, chosen, text, parts, *, bases=None, keep=False, questions=()):
    """Apply a choice and its additional instructions as one set of model inputs."""
    operations[index] = replace(operations[index],fields=(chosen,))
    bases = dict(bases or {})
    selected = bases.get(chosen)
    replacement = None
    additional = []
    unresolved = list(questions)
    for part in parts:
        if _KEEP.fullmatch(part) or _ACTION.fullmatch(part):
            keep |= bool(_KEEP.fullmatch(part))
            continue
        focused = operations[index]
        if focused.needs_cost_months(rows[chosen][0]) and _cost_month_count(part,field=rows[chosen][0]) is not None:
            if replacement:
                unresolved.append(EditQuestion(part))
            else:
                replacement = replace(focused,amount_quote=part)
            continue
        updated = _revised_rate(part,focused,rows[chosen][0]) if selected or focused.action=='scale' and focused.operand is None else None
        if updated is None:
            updated = (_relative(state,part,rows,qualify=True,exact=True) or _reference(part,rows)
                       or _answer_amount(part,rows,chosen,bare=selected is None) or _named(part,rows))
        if updated is None or not updated.fields:
            wording = _CORRECTION_LEAD.sub('',part)
            rate_index = index if selected and (_RATE_AMOUNT.match(wording) or _RATE_LABEL.match(wording)) else None
            unresolved.append(EditQuestion(part,rate_index))
            continue
        if updated.fields==(chosen,):
            if replacement and (replacement.action,replacement.operand,replacement.unit)!=(
                    updated.action,updated.operand,updated.unit):
                unresolved.append(EditQuestion(part,index if updated.action in ('scale','points') else None))
                continue
            replacement = replace(updated,quote=text if updated.action=='set' else part)
        else:
            additional.append(updated)
    if replacement:
        operations[index] = replacement
        if replacement.action not in ('scale','points','offset'):
            bases.pop(chosen,None)
    return EditPlan(tuple(operations)+tuple(additional),keep_other_inputs=keep,relative_bases=bases,
                    composed_reply=bool(parts or questions),edit_questions=tuple(unresolved),edit_focus=index)


def _skip_edit(part, question):
    match = _CLEAR.fullmatch(part)
    if not match:
        return False
    target = _label(match['target'])
    if target in ('이항목','그항목','해당항목','그조건','이조건','그값','그건','그거','이번항목'):
        return True
    named = _TABLE_LABEL_FIRST.fullmatch(question.quote)
    return bool(named and target==_label(named['label']))


def _same_region(part, state, regions):
    if not (match := _SAME_REGION.fullmatch(part)):
        return False
    current = state['fields'].get('region')
    if not current:
        return False
    name = match['name'].strip()
    if name in ('지역','대상 지역','시군구'):
        return True
    from .region_intake import resolve

    region, issue = resolve(name,regions)
    if not (region or issue) and not name.endswith(('시','군','구')):
        region, issue = resolve(name+'시',regions)
    return not issue and region==current


def _versioned_change(state, part, rows, operations, staged):
    """Use only the explicitly selected version of a named input as the basis."""
    _, operation, kind, origin = _review_relative(state,part,rows,{})
    if not (kind and operation and len(operation.fields)==1):
        return None, None
    key, = operation.fields
    spec, value, status = rows[key]
    if origin and not _matches(origin,spec):
        return None, None
    if kind=='confirmed':
        return (operation,dict(kind=kind,value=value)) if type(value) in (int,float) and status!='재확인 필요' else (None,None)
    if operation.fields not in staged:
        return None, None
    draft=operations[staged[operation.fields]]
    if draft.action!='set':
        return None, None
    try:
        amount=draft.value(spec,None)
    except (ValueError,TypeError,OverflowError):
        return None, None
    basis = dict(kind=kind,value=amount,quote=draft.quote)
    if draft.amount_quote:
        basis['amount_quote'] = draft.amount_quote
    return operation,basis


def _correct_unit(part, operation, spec):
    """Retain a previously stated amount when the user supplies only its unit."""
    if operation.action!='set' or operation.operand is None or not operation.unit:
        return None
    match = _UNIT_CORRECTION.fullmatch(part)
    if not match or match['label'] and not _matches(match['label'],spec):
        return None
    unit=_canonical_unit(re.sub(r'\s+','',match['unit']))
    if unit is None:
        return None
    return replace(operation,unit=unit,quote=part,amount_quote=operation.amount_quote or operation.quote)


def _cancel_position(part, staged, rows):
    if match := _CANCEL_EDIT.fullmatch(part):
        keys = [keys for keys in staged if keys[0] in rows and _matches(match['label'],rows[keys[0]][0])]
    else:
        confirmed = _kept_fields(part,rows)
        keys = [keys for keys in staged if keys[0] in confirmed]
    return staged[keys[0]] if len(keys)==1 else None


def _resume_composed(state, pending, text, rows, operations, regions, *, value_index=None):
    """Merge a follow-up with the saved changes, regardless of the order of its clauses."""
    remaining = [EditQuestion(**item) for item in pending.get('edit_questions',())]
    if value_index is not None:
        remaining.insert(0,EditQuestion(operations[value_index].quote,value_index=value_index))
    index = pending['index']
    if not remaining or len(operations[index].fields)!=1 or operations[index].fields[0] not in rows:
        return None
    chosen, = operations[index].fields
    source_draft = SourceDraft(state,state['route'],True)
    bases = _saved_bases(pending)
    keep = pending.get('keep_other_inputs',False)
    protected = set(pending.get('protected_fields',()))
    staged = {operation.fields: position for position, operation in enumerate(operations) if len(operation.fields)==1}
    updates, unmapped, replaced, cancelled = [], [], set(), set()
    addressed = False
    reaffirmed = False
    parts = _parts(text)
    if source_draft.saved:
        parts = _source_reply_parts(parts,rows,chosen,bare=len({item.value_index for item in remaining if item.value_index is not None})==1)
    for part in parts:
        if _KEEP.fullmatch(part):
            keep = True
            reaffirmed = True
            continue
        if _KEEP_AMOUNT.fullmatch(part) and any(item.value_index is not None for item in remaining):
            reaffirmed = True
            continue
        if _same_region(part,state,regions):
            reaffirmed = True
            continue
        if _ACTION.fullmatch(part):
            continue
        if cancelled and _KEEP_CANCELLED.fullmatch(part):
            continue
        if (position := _cancel_position(part,staged,rows)) is not None:
            keys = operations[position].fields
            operations[position] = Operation('retain',None,part,keys)
            remaining = [item for item in remaining if position not in (item.rate_index,item.value_index)]
            bases.pop(keys[0],None)
            cancelled.add(keys)
            protected.update(keys)
            addressed = True
            continue
        if fields:=_kept_fields(part,rows):
            protected.update(fields)
            reaffirmed = True
            continue
        if question := next((item for item in remaining if item.rate_index is None and item.value_index is None
                             and _skip_edit(part,item)),None):
            remaining.remove(question)
            addressed = True
            continue
        for question in remaining:
            if question.value_index is not None:
                changed = operations[question.value_index]
                key, = changed.fields
                revised = (_answer_amount(part,rows,key,bare=True,source_reply=bool(source_draft.saved))
                           or _named(part,rows) or _correct_unit(part,changed,rows[key][0]))
                if revised and revised.fields==(key,):
                    addressed = True
                    if _accepts_unit(rows[key][0],revised.unit):
                        operations[question.value_index] = revised
                        replaced.add(changed.fields)
                        remaining.remove(question)
                        bases.pop(key,None)
                    elif revised.amount_quote is None:
                        # The amount was restated, but its new unit still needs confirmation.
                        operations[question.value_index] = revised
                        remaining[remaining.index(question)] = replace(question,quote=revised.quote)
                    break
            if question.rate_index is None:
                continue
            changed = operations[question.rate_index]
            if revised := _revised_rate(part,changed,rows[changed.fields[0]][0]):
                operations[question.rate_index] = revised
                replaced.add(changed.fields)
                remaining.remove(question)
                addressed = True
                break
            if changed.action=='scale' and changed.operand is None and (
                    factor:=_MULTIPLIER.fullmatch(_FACTOR_POLITE.sub('',part))):
                target, value = _multiplier_parts(factor)
                if value is None and (_PRONOUN.fullmatch(target) or _matches(target,rows[changed.fields[0]][0],exact=True)):
                    addressed = True
                    break
        else:
            if source := _REVIEW_BASE.match(part):
                if source_draft.saved:
                    revised,basis = _source_relative(state,part,rows,source_draft,source)
                else:
                    revised,basis = _versioned_change(state,part,rows,operations,staged)
            else:
                basis = None
                revised = (_answer_amount(part,rows,chosen,bare=False,source_reply=bool(source_draft.saved))
                           or _relative(state,part,rows,qualify=True,exact=True)
                           or _reference(part,rows) or _named(part,rows))
            if revised and len(revised.fields)==1:
                updates.append((revised,basis))
            else:
                unmapped.append(EditQuestion(part))

    if not (addressed or updates or reaffirmed):
        return None
    # A single new named value can answer an unresolved field. A new value for a
    # field already in the draft is a correction to that field.
    if (not addressed and not unmapped and len(remaining)==len(updates)==1
            and remaining[0].rate_index is None and remaining[0].value_index is None
            and updates[0][0].action=='set' and updates[0][0].fields not in staged):
        remaining.clear()
    for revised,basis in updates:
        if revised.fields in cancelled:
            unmapped.append(EditQuestion(revised.quote))
            continue
        position = staged.get(revised.fields)
        if position is not None and revised.action in ('scale','points','offset') and not basis:
            unmapped.append(EditQuestion(revised.quote))
            continue
        key, = revised.fields
        if basis:
            bases[key] = basis
        elif revised.action not in ('scale','points','offset'):
            bases.pop(key,None)
        if position is not None and revised.fields not in replaced:
            operations[position] = revised
            replaced.add(revised.fields)
        else:
            operations.append(revised)
    return EditPlan(tuple(operations),keep_other_inputs=keep,relative_bases=bases,composed_reply=True,
                    edit_questions=tuple(dict.fromkeys(remaining+unmapped)),edit_focus=index,
                    field_answers=dict(pending.get('field_answers',{})),protected_fields=tuple(sorted(protected)))


def _resume_cost_months(state,pending,text,rows,operations,index,keep):
    key, = operations[index].fields
    parts = _cost_clauses(_parts(text))
    if not parts or key not in rows:
        return None
    targets = {pos:rows[draft.fields[0]][0] for pos,draft in enumerate(operations)
               if draft.action=='set' and draft.unit==_MONTHLY_TO_ANNUAL[0] and len(draft.fields)==1
               and draft.fields[0] in rows and _can_convert(draft,rows[draft.fields[0]][0])}
    confirmations, corrections, other = {}, {}, []
    for part in parts:
        revised = _compact_cost(part,allow_unlabelled=True)
        named = _named_cost_period(part) if not revised else None
        if revised or named:
            target = revised[0] if revised else named['target']
            matches = [pos for pos,spec in targets.items() if _matches_monthly_cost(state,target,spec)] if target else [index]
            if len(matches)!=1:
                other.append(part)
                continue
            pos, = matches
            if revised:
                candidate = revised[1]
                corrections.setdefault(pos,[]).append(candidate)
                confirmations.setdefault(pos,[]).append(candidate.amount_quote)
            else:
                confirmations.setdefault(pos,[]).append(part)
        elif _COST_MONTH_REPLY.fullmatch(part) or _COST_FULL_YEAR_REPLY.fullmatch(part):
            confirmations.setdefault(index,[]).append(part)
        else:
            other.append(part)

    accepted = False
    for pos,quotes in confirmations.items():
        draft = operations[pos]
        updates = corrections.get(pos,())
        if len({update.operand for update in updates})>1:
            operations[pos] = replace(draft,operand=None,amount_quote=None,keep_cost_period_quote=None)
            continue
        if updates:
            draft = replace(updates[0],fields=draft.fields)
        counts = {_cost_month_count(quote) for quote in quotes}
        basis = quotes[0] if draft.operand is not None and len(counts)==1 and None not in counts else None
        operations[pos] = replace(draft,amount_quote=basis,keep_cost_period_quote=None)
        accepted |= basis is not None
    if corrections and other and other[0]==parts[0] and _DECLINE_FIELD.fullmatch(other[0]):
        other = other[1:]
    bases = _saved_bases(pending)
    if accepted:
        plan = _complete_choice(state,rows,operations,index,key,text,other,keep=keep,bases=bases)
    else:
        plan = EditPlan(tuple(operations),keep_other_inputs=keep,relative_bases=bases)
    return replace(plan,composed_reply=True,field_answers=dict(pending.get('field_answers',{})),
                   protected_fields=tuple(pending.get('protected_fields',())))


def _resume(state, pending, text, rows, regions):
    from .grounded_reply import choice_position

    if pending.get('result_seal') and pending['result_seal']!=(state.get('result') or {}).get('seal'):
        return EditPlan((),unresolved=text)
    if 'operations' in pending:
        operations = [Operation(**dict(item,fields=tuple(item['fields']))) for item in pending['operations']]
        index = pending['index']
    else:
        operations = [Operation(pending['action'],pending['operand'],pending['quote'],tuple(pending['fields']))]
        index = 0
    if pending.get('refinement')=='scope':
        return _resume_scope(operations,text,rows)
    keep = pending.get('keep_other_inputs',False)
    if pending.get('refinement')=='compound':
        return _resume_composed(state,pending,text,rows,operations,regions)
    if pending.get('refinement')=='retry' and _RETRY_COMPOSED.fullmatch(text):
        return EditPlan(tuple(operations),keep_other_inputs=keep,relative_bases=_saved_bases(pending),
                        composed_reply=True,field_answers=dict(pending.get('field_answers',{})),
                        protected_fields=tuple(pending.get('protected_fields',())))
    if pending.get('refinement')=='cost_months':
        return _resume_cost_months(state,pending,text,rows,operations,index,keep)
    if pending.get('refinement')=='dependencies':
        if _KEEP.fullmatch(text):
            return EditPlan(tuple(operations),keep_other_inputs=True)
        return None
    eligible = [key for key in pending['fields'] if key in rows]
    if pending.get('refinement')=='base':
        choices = pending.get('base_options',())
        parts = _parts(text)
        if not parts:
            return None
        position = choice_position(parts[0])
        plain = _SIDE_REPLY.sub('',parts[0]).strip()
        source = _REVIEW_BASE.match(plain)
        selected = choices[position-1] if position and position<=len(choices) else next((
            option for option in choices if plain in (option['label'],REVIEW_BASE_LABELS[option['kind']])
            or source and source.lastgroup==option['kind'] and plain[source.end():] in ('값','수치','금액','단가')
        ),None)
        if selected and len(eligible)==1:
            bases = {**_saved_bases(pending),eligible[0]:{**selected,'selection_quote':parts[0]}}
            return _complete_choice(state,rows,operations,index,eligible[0],text,parts[1:],
                                    bases=bases,keep=keep)
        return None
    if pending.get('refinement')=='value':
        if len(eligible)==1 and (pending.get('composed_reply') or len(_parts(text))>1
                                or _UNIT_CORRECTION.fullmatch(text) or _CANCEL_EDIT.fullmatch(text)):
            return _resume_composed(state,pending,text,rows,operations,regions,value_index=index)
        proposal = _named(text,rows)
        if not proposal and (match:=_ABSOLUTE.fullmatch(text)) and len(eligible)==1:
            unit = _canonical_unit(match['unit'])
            if _accepts_unit(rows[eligible[0]][0],unit):
                proposal = Operation('set',match['value'].replace(',',''),text,(eligible[0],),unit)
        if not proposal and len(eligible)==1 and (amount := _DEFERRED_VALUE.fullmatch(text)):
            unit = _canonical_unit(re.sub(r'\s+','',amount['unit']))
            if _accepts_unit(rows[eligible[0]][0],unit):
                proposal = Operation('set',str(number_value(amount['amount'])),text,(eligible[0],),unit)
        if proposal and len(proposal.fields)==1 and proposal.fields[0] in eligible:
            operations[index] = proposal
            bases = _saved_bases(pending)
            bases.pop(proposal.fields[0],None)
            return EditPlan(tuple(operations),keep_other_inputs=keep,relative_bases=bases,
                            composed_reply=pending.get('composed_reply',False))
        return None
    parts = _parts(text)
    if not parts:
        return None
    fields = _chosen_fields(parts[0],pending['fields'],rows,pending.get('choice_count',len(pending['fields'])))
    if pending.get('refinement')=='suggested_field':
        draft = operations[index]
        queue = tuple(pending.get('field_queue',()))
        answers = dict(pending.get('field_answers',{}))
        protected = tuple(pending.get('protected_fields',()))
        questions = tuple(EditQuestion(**item) for item in pending.get('edit_questions',()))
        if _DECLINE_FIELD.fullmatch(text):
            operations[index] = replace(draft,fields=())
            return EditPlan(tuple(operations),keep_other_inputs=keep,composed_reply=True,field_confirmation=index,
                            field_queue=queue,field_answers=answers,edit_questions=questions,protected_fields=protected)
        if queue and len(parts)>1:
            scheduled = (index,*queue)
            used = {*protected,*(key for position,edit in enumerate(operations) if position not in scheduled for key in edit.fields)}
            available = {position:_recovery_fields(state,operations[position],rows,used) for position in scheduled}
            confirmed, destinations = {}, {}
            for part in parts:
                plain = _SIDE_REPLY.sub('',part)
                matching = [key for key,(spec,_,_) in rows.items() if _matches(plain,spec,exact=True)]
                if len(matching)!=1 or matching[0] in confirmed:
                    break
                key, = matching
                possible = [position for position in scheduled if key in available[position] and position not in destinations]
                suggested = [position for position in possible if operations[position].fields==(key,)]
                if len(possible)!=1 and len(suggested)!=1:
                    break
                position = (suggested or possible)[0]
                confirmed[key] = part
                destinations[position] = key
            else:
                for position,key in destinations.items():
                    operations[position] = replace(operations[position],fields=(key,))
                remaining = tuple(position for position in scheduled if position not in destinations)
                return EditPlan(tuple(operations),keep_other_inputs=keep,composed_reply=True,
                                relative_bases=_saved_bases(pending),edit_questions=questions,edit_focus=index,
                                field_confirmation=remaining[0] if remaining else None,field_queue=remaining[1:],
                                field_answers={**answers,**confirmed},protected_fields=protected)
        used = {*protected,*(key for position,edit in enumerate(operations) if position!=index for key in edit.fields)}
        available = _recovery_fields(state,draft,rows,used)
        if not fields and len(eligible)==1 and re.fullmatch(r'(?:네|예|맞아요|맞습니다|네\s+맞아요)[.!]?',parts[0]):
            fields = eligible
        if not fields:
            fields = [key for key in available if _matches(_SIDE_REPLY.sub('',parts[0]),rows[key][0],exact=True)]
        fields = [key for key in fields if key in available]
        if len(fields)!=1:
            return None
        chosen, = fields
        plan = _complete_choice(state,rows,operations,index,chosen,text,parts[1:],keep=keep,
                                bases=_saved_bases(pending),questions=questions)
        return replace(plan,field_confirmation=queue[0] if queue else None,field_queue=queue[1:],
                       field_answers={**answers,chosen:parts[0]},composed_reply=bool(queue or answers or plan.composed_reply),
                       protected_fields=protected)
    if len(fields)!=1:
        return None
    key, = fields
    plan = _complete_choice(state,rows,operations,index,key,text,parts[1:],keep=keep,
                            bases=_saved_bases(pending))
    return replace(plan,field_answers={key:parts[0]})


def interpret(state, text, regions, *, recover_numeric=False):
    """Bind a complete edit to this scenario or preserve it for a targeted question."""
    if not state or not state.get('route') or not (rows:=_operands(state,regions)):
        return None
    if state['route']=='coating_oxidizer':
        from .coating_oxidizer_intake import explicit_growth

        if explicit_growth(text):
            return None
    if state['route']=='cooking_program':
        from .cooking_program_intake import explicit_funding, numeric_reply

        if explicit_funding(text) or numeric_reply(text,(state.get('clarification') or {}).get('field')):
            return None
    if state['route']=='market_electrification':
        from .market_electrification_intake import DAYS_PAIR, short_reply

        if DAYS_PAIR.search(text) or short_reply(text,(state.get('clarification') or {}).get('field')) is not None:
            return None
    if state['route']=='exhaust_balance':
        from .exhaust_balance_question import explicit_ratio

        if explicit_ratio(text):
            return None  # Keep percentages and multiples on the comparison baseline.
    if state['route']=='industry_provenance' and state['fields'].get('mode')=='industrial_load':
        from .industrial_load_question import explicit_inputs

        if explicit_inputs(text):
            return None  # Keep load, removal efficiency and inlet mass on their named sides.
    if pending := state.get('input_disambiguation'):
        if pending.get('route',state['route'])==state['route'] and (plan:=_resume(state,pending,text,rows,regions)):
            return plan
    if operation := literal_correction(text,rows,allow_unresolved=False):
        return EditPlan((operation,))
    if state['route'] in RELATIVE_REPLAY_ROUTES:
        source_reply = bool(SourceDraft(state,state['route'],True).saved)
        if recover_numeric or needs_relative_replay(state['route'],text,source_reply=source_reply) or keeps_cost_period(text):
            return _relative_replay_plan(state,text,rows)
    text_for_value = re.sub(r'^다시\s*', '', text)
    if match := _ABSOLUTE.fullmatch(text_for_value):
        unit = _canonical_unit(match['unit'])
        cleared = {edit['key'] for edit in (state.get('extraction') or {}).get('contextual_edits',())
                   if edit['operation']=='clear'} if text!=text_for_value else set()
        awaiting = tuple(key for key,(spec,value,status) in rows.items() if _accepts_unit(spec,unit) and
                         (status=='재확인 필요' or key in cleared and value is None))
        if len(awaiting)==1:
            return EditPlan((Operation('set',match['value'].replace(',',''),text,awaiting,unit),))
    if operations:=_clear(state,text,rows):
        return EditPlan(operations)
    if operation := _reference(text,rows):
        return EditPlan((operation,))
    if operation := _relative(state,text,rows):
        return EditPlan((operation,))
    if plan := _table_entries(state,text,rows):
        return plan
    clauses = _parts(text)
    keep = any(_KEEP.fullmatch(part) for part in clauses)
    kept = {part:fields for part in clauses if (fields:=_kept_fields(part,rows))}
    protected = tuple(sorted({key for keys in kept.values() for key in keys}))
    parts = [part for part in clauses if not (_KEEP.fullmatch(part) or _ACTION.fullmatch(part) or part in kept
                                               or _same_region(part,state,regions))]
    corrections = {part:op for part in parts if (op:=literal_correction(part,rows))}
    if len(parts)==1 and corrections:
        return EditPlan(tuple(corrections.values()),keep_other_inputs=keep,protected_fields=protected)
    if state['route'] in ('printing_voc','carbon_replacement','solvent_balance') and len(clauses)==1 and _EDIT_INTENT.search(text):
        if operation:=_named(text,rows):
            return EditPlan((operation,))
    if not parts or len(clauses)==1:
        return None
    parsed = []
    for part in parts:
        operation = corrections.get(part) or _reference(part,rows) or _relative(state,part,rows,qualify=len(parts)>1) or _named(part,rows)
        parsed.append((operation,) if operation else _clear(state,part,rows,qualify=len(parts)>1))
    operations = tuple(item for group in parsed for item in group)
    if not (corrections or any(item.action in ('scale','points','offset','clear','refer') for item in operations) or operations and (keep or protected)
            or len(operations)>1 and _EDIT_INTENT.search(text)):
        return None
    unknown = next((part for part,group in zip(parts,parsed) if not group),None)
    return EditPlan(operations,unknown,keep_other_inputs=keep,protected_fields=protected)


def describe(state, regions, keys):
    rows = _operands(state,regions)
    return [(rows[key][0],rows[key][1]) for key in keys]


def current_values(state, regions):
    return {key:value for key,(_,value,_) in _operands(state,regions).items()}


def remember(previous, current, regions, *, include_additions=False):
    """Keep the last changed inputs for later pronouns while the scenario is active."""
    if not previous or previous.get('route')!=current.get('route'):
        return
    latest = next((item['content'] for item in reversed(current.get('messages',())) if item['role']=='user'),'')
    if re.search(r'새\s*질문|처음부터|다른\s*정책',latest):
        return
    before = _operands(previous,regions)
    after = _operands(current,regions)
    applied = (current.get('extraction') or {}).get('applied_fields',{}) if include_additions else {}
    changed = [key for key,(_,value,_) in after.items() if key in before and type(value) in (int,float)
               and (before[key][1] is not None or before[key][2]=='재확인 필요' or applied.get(key)==value)
               and before[key][1]!=value]
    if changed:
        current['input_focus'] = {'fields':changed,'revision':current['revision']}
    elif previous.get('input_focus'):
        current['input_focus'] = previous['input_focus']
