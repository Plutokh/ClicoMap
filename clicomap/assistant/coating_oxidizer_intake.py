"""Ground typed values and their units in coating-process questions."""

import re

from clicomap.planning.coating_oxidizer import FUEL_SPECIES, MATERIAL_INPUTS

from .extraction_grounding import MONEY_NUM, number_value


_NUMBER = rf'(?P<value>{MONEY_NUM})'
_AFTER = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_ANNUAL = r'(?:\s*(?:연간?|1년\s*기준|연평균)\s*)?'
_VOLUME = r'(?:L(?![A-Za-z])|ℓ|리터)'
_GAS = r'(?:m³|m3|㎥|세제곱미터)'
_YEAR = r'(?:\s*/\s*(?:년|연|yr))?'
_CHANGE = re.compile(r'\s*(?:~|∼|에서|이상|이하|사이|초과|미만|(?:이|가|은|는)?\s*(?:아니라|말고|대신))')
COATING = re.compile(r'도료|도장|코팅|페인트', re.I)
OXIDIZER = re.compile(r'(?:폐가스\s*|열\s*|VOC\s*)?산화\s*장치|열\s*산화\s*설비|\bRTO\b', re.I)
BOUNDARY = re.compile(r'성분\s*자료|일부\s*도료|대표(?:성|할)|전체\s*(?:배출을|공정을)')
GAS_WORD = re.compile(r'건조|보조\s*연료|가스|연료\s*배출|연소|배출\s*계수')
_STAGES = {'base': r'기존|기준', 'coating': r'도료만(?:\s*전환)?|수성도료만|전환\s*도료만',
           'both': r'동시(?:\s*도입)?|병행(?:\s*도입)?|둘\s*다', 'oxidizer_only': r'산화장치만(?:\s*도입)?'}


LABELS = {}
_PATTERNS = {}


def _input(key, label, unit, pattern):
    LABELS[key] = (label, unit)
    _PATTERNS[key] = re.compile(pattern, re.I)


for _side, _name, _words in (('base', '기존', r'기존|기준'), ('coating', '전환', r'전환|수성|대안')):
    _lead = rf'(?:{_words})\s*(?:도료|페인트)?\s*'
    _input(_side+'_generated_kg_y', _name+' 도료 방지 전 VOC', 'kg/년',
           rf'{_lead}(?:방지\s*전\s*VOC(?:\s*발생량)?|(?:연간?\s*)?VOC\s*발생량(?:\s*\(방지\s*전\))?){_AFTER}{_ANNUAL}{_NUMBER}\s*kg{_YEAR}(?!\s*/)')
    _input(_side+'_volume_l', _name+' 도료 사용량', 'L/년',
           rf'{_lead}(?:연간?\s*)?사용량{_AFTER}{_ANNUAL}{_NUMBER}\s*{_VOLUME}{_YEAR}(?!\s*/)')
    _input(_side+'_content_g_l', _name+' 도료 VOC 함유량', 'g/L',
           rf'{_lead}(?:VOC\s*)?(?:함유량|함량){_AFTER}{_NUMBER}\s*g\s*/\s*{_VOLUME}')
    _input(_side+'_release_pct', _name+' 도료 공기배출분율', '%',
           rf'{_lead}(?:(?:공기|대기)\s*(?:중\s*)?)?(?:배출|방출)\s*(?:률|분율|비율){_AFTER}{_NUMBER}\s*%')

for _key, _name, _phrase in (
    ('baseline_control_pct', '기존 공정 전체 저감률', r'(?:기존|기준)\s*(?:방지|공정)?\s*(?:총|전체)?\s*(?:저감률|처리율)'),
    ('coating_control_pct', '도료만 바꿀 때 기존 장치 전체 저감률', r'도료만(?:\s*전환)?\s*(?:할\s*때\s*)?(?:기존\s*장치\s*)?(?:총|전체)?\s*저감률'),
    ('capture_pct', '신설 장치 VOC 포집률', r'(?:신설\s*)?(?:VOC\s*)?(?:포집률|포집율)'),
    ('destruction_pct', '신설 장치 산화효율', r'(?:산화|분해|파괴)\s*(?:효율|율)'),
    ('online_pct', '장치 가동률', r'(?:산화\s*장치\s*)?(?:생산\s*중\s*)?(?:유효\s*)?가동률'),
    ('coverage_pct', '성분자료 포함 생산 비중', r'(?:성분\s*자료\s*(?:범위|포함\s*비중|비중)|자료\s*포함\s*(?:생산\s*)?비중|도료\s*자료\s*포함률)'),
):
    _input(_key, _name, '%', rf'{_phrase}{_AFTER}{_NUMBER}\s*(?:%|퍼센트)')

_input('reference_units', '기준 연간 생산량', '개', rf'(?:기준|기존)\s*(?:연간?\s*)?생산량{_AFTER}{_ANNUAL}{_NUMBER}\s*(?:개|대|제품)')
_input('growth_pct', '대안 생산량 변화', '%', rf'(?:대안\s*)?생산량(?:\s*변화율)?{_AFTER}{_NUMBER}\s*(?:%|퍼센트)\s*(?P<direction>늘|증가|줄|감소)?')
_PHASE_LABEL = (r'도료만\s*(?:(?:먼저\s*)?(?:쓰는|사용하는|적용하는|전환하는|시행하는)\s*)?기간'
                r'|(?:도료|페인트)\s*(?:선도입|단독\s*(?:시행|적용))\s*기간')
_input('phase_months', '연초 도료만 적용하는 기간', '개월', rf'(?:(?:도료만(?:\s*전환)?|{_PHASE_LABEL}){_AFTER}{_NUMBER}\s*개월(?!\s*/)|'
       rf'(?:도료만\s*)?(?P<delay>{MONEY_NUM})\s*개월\s*(?:뒤|후)(?:에)?\s*(?:산화\s*장치|RTO))')
_input('phase_output_share_pct','도료만 기간 생산 비중','%',
       rf'도료만(?:\s*(?:쓰는|적용하는|전환하는))?\s*기간(?:의)?\s*(?:연간\s*)?생산\s*비중{_AFTER}{_NUMBER}\s*%')

_GAS_TIME = r'(?:(?P<period>월간|매월|매달|월|연간|연평균|연)\s*(?:가동\s*기준\s*)?)?'
_GAS_VALUE = rf'{_AFTER}{_GAS_TIME}{_NUMBER}\s*{_GAS}(?:\s*/\s*(?P<denominator>년|연|월|개월|달))?(?!\s*/)'
for _stage, _words in _STAGES.items():
    _input(f'{_stage}_dryer_gas_y', ('기존' if _stage == 'base' else {'coating':'도료만','both':'병행','oxidizer_only':'산화만'}[_stage])+' 건조 가스',
           'm³/년', rf'(?:{_words})\s*(?:공정\s*)?건조(?:\s*공정)?\s*(?:가스|연료)(?:\s*사용량)?{_GAS_VALUE}')
for _stage in ('both', 'oxidizer_only'):
    _words = _STAGES[_stage]
    _ox = r'(?:산화\s*장치\s*)?(?:추가\s*)?(?:보조\s*)?(?:가스|연료)'
    _input('both_oxidizer_gas_y' if _stage == 'both' else 'oxidizer_only_gas_y',
           ('병행' if _stage == 'both' else '산화만')+' 신설 장치 보조가스', 'm³/년',
           rf'(?:{_words})\s*{_ox}(?:\s*사용량)?{_GAS_VALUE}')
for _fuel, _word in (('oxidizer', r'(?:신설\s*)?산화\s*장치(?:\s*(?:보조가스|연료))?'), ('dryer', r'건조(?:\s*공정)?(?:\s*(?:가스|연료))?')):
    for _species, _aliases in (('CO2', r'CO[2₂]|이산화탄소'), ('NOx', r'NOx|질소산화물'), ('CO', r'CO(?![2₂])|일산화탄소')):
        _input(f'{_fuel}_{_species}_g_m3', ('산화장치' if _fuel == 'oxidizer' else '건조 버너')+' '+_species+' 계수', 'g/m³',
               rf'{_word}\s*(?:{_aliases})\s*(?:배출\s*)?계수{_AFTER}{_NUMBER}\s*(?P<mass>kg|g)\s*/\s*{_GAS}')

_FLAG_PATTERNS = {
    'phase_requested': ('도입 순서 비교', re.compile(r'먼저|단계별|순서|순차|시차')),
    'fuel_requested': ('연료 배출 검토', re.compile(r'(?<!폐)(?<!배기)가스(?!\s*산화)|연료|NOx|CO₂|CO2|일산화탄소', re.I)),
    'intensity_requested': ('제품당 VOC 비교', re.compile(r'제품\s*당|원단위|생산량')),
    'scope_requested': ('성분자료 범위 검토', BOUNDARY),
    'dryer_separate': ('건조 가스 별도 계량', re.compile(r'건조[^.!?\n]{0,20}(?:가스|연료)[^.!?\n]{0,14}(?:따로|별도)')),
}
LABELS.update({key: (label, '') for key, (label, _) in _FLAG_PATTERNS.items()})
_ZERO_BASELINE = re.compile(r'(?:기존|기준)\s*(?:VOC\s*)?(?:방지|저감|처리)\s*(?:장치|설비)?\s*(?:는|가|이)?\s*(?:없(?:음|습니다|어요|다)|미설치)')
_NORMAL_ONLY = re.compile(r'(?:생산\s*내내\s*정상\s*가동|우회\s*없이\s*(?:항상|계속)\s*가동)')
_YEAR_GIVEN = re.compile(r'연간|연평균|1년\s*기준|(?:^|\s)연\s+|/\s*(?:년|연|yr)', re.I)
_TYPED_VALUE = re.compile(r'(?<![\d.])[-+]?\d[\d,.]*\s*(?:%|퍼센트|kg(?:\s*/\s*년)?|[gL]\s*/\s*(?:L|년|m³)|L|ℓ|리터|개월|[mM][³3]|㎥|개|대)(?![A-Za-z])', re.I)
_PHASE_REPLY = re.compile(rf'\s*(?:네[,.]?\s*)?{_NUMBER}\s*개월(?:이요|입니다|로(?:\s*(?:해|바꿔)\s*(?:주세요|줘))?)?[.!]?\s*')
REPLAY='확인한 도장 조건으로 다시 계산'


class InputError(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def explicit_growth(text):
    return any(not re.search(r'(?:기존|기준)\s*(?:연간?\s*)?$',text[:match.start()])
               for match in _PATTERNS['growth_pct'].finditer(text))


def numeric_template(key):
    if key=='phase_months':
        return '도료만 {0:g}개월'
    if key=='both_oxidizer_gas_y':
        return '병행 산화장치 보조가스 {0:g}m³/년'
    if key=='oxidizer_only_gas_y':
        return '산화장치만 도입 보조가스 {0:g}m³/년'
    if key=='oxidizer_only_dryer_gas_y':
        return '산화장치만 도입 건조 가스 {0:g}m³/년'
    if key=='coating_control_pct':
        return '도료만 기존 장치 전체 저감률 {0:g}%'
    if key=='destruction_pct':
        return '산화효율 {0:g}%'
    name, unit=LABELS[key]
    return f'{name} {{0:g}}{unit}'


def numeric_reply(text, key):
    if key not in _PATTERNS:
        return None
    unit=LABELS[key][1]
    variants={'kg/년':r'kg\s*/\s*년', 'L/년':rf'{_VOLUME}\s*/\s*년', 'g/L':rf'g\s*/\s*{_VOLUME}',
              'm³/년':rf'{_GAS}\s*/\s*(?:년|월)', 'g/m³':rf'(?:g|kg)\s*/\s*{_GAS}',
              '%':r'%|퍼센트', '개월':'개월','개':'개|대'}
    if not (match:=re.fullmatch(rf'{_NUMBER}\s*(?P<unit>{variants[unit]})(?:입니다|이에요|이요|요)?[.!]?',text,re.I)):
        return None
    number=number_value(match['value'])
    if unit=='m³/년' and match['unit'].endswith('월'):
        number*=12
    elif unit=='g/m³' and match['unit'].lower().startswith('kg'):
        number*=1000
    return dict(key=key,label=LABELS[key][0],value=number,quote=match[0])


def extract(text, *, phase_context=False, confirmed_field=None):
    if record:=numeric_reply(text,confirmed_field):
        return {confirmed_field:record}
    candidates, used = {}, []

    def keep(key, value, match):
        quote = match[0].strip()
        if key in candidates and candidates[key]['value'] != value:
            raise InputError(key,LABELS[key][0]+' 값이 둘 이상입니다. 적용할 값 하나를 알려주세요.')
        candidates[key] = dict(key=key, label=LABELS[key][0], value=value, quote=quote)
        used.append(match.span())

    for key, pattern in _PATTERNS.items():
        for match in pattern.finditer(text):
            if _CHANGE.match(text, match.end()):
                raise InputError(key,LABELS[key][0]+'의 새 값과 단위를 하나씩 알려주세요.')
            groups = match.groupdict()
            value = number_value(groups['value'] or groups.get('delay'))
            if key.endswith(('_generated_kg_y', '_volume_l', 'reference_units')) and not _YEAR_GIVEN.search(match[0]):
                raise InputError(key,LABELS[key][0]+'에 연간 기준을 명시해 주세요.')
            if key.endswith('_gas_y'):
                period, denominator = groups['period'], groups['denominator']
                monthly = ('월', '월간', '매월', '매달', '개월', '달')
                if period and denominator and ((period in monthly) != (denominator in monthly)):
                    raise InputError(key,LABELS[key][0]+'의 월·연간 단위를 확인해 주세요.')
                if not (period or denominator):
                    raise InputError(key,LABELS[key][0]+'에 월 또는 연간 계량 기간을 붙여 주세요.')
                if (period or denominator) in monthly:
                    value *= 12
            elif key == 'growth_pct' and groups['direction'] in ('줄', '감소'):
                value = -abs(value)
            elif groups.get('mass') == 'kg':
                value *= 1000
            keep(key, value, match)
    if match := _ZERO_BASELINE.search(text):
        keep('baseline_control_pct', 0, match)
    if match := _NORMAL_ONLY.search(text):
        keep('online_pct', 100, match)
    if phase_context and (match := _PHASE_REPLY.fullmatch(text)):
        keep('phase_months', number_value(match['value']), match)
    for match in _TYPED_VALUE.finditer(text):
        if not any(a <= match.start() and match.end() <= b for a, b in used):
            raise ValueError('단위가 붙은 값의 적용 범위를 확인해 주세요. 기존·전환 도료, 공정별 가스 또는 물질별 계수 중 해당 항목명을 붙이면 함께 적용할 수 있습니다.')
    for key, (_, pattern) in _FLAG_PATTERNS.items():
        if key=='fuel_requested' and _FLAG_PATTERNS['dryer_separate'][1].search(text) and not (
                any(k.endswith(('_gas_y','_g_m3')) for k in candidates) or re.search(r'연료\s*배출|배출\s*계수|가스.{0,20}(?:비교|산정|계산|감축)',text)):
            continue
        if match := pattern.search(text):
            keep(key, True, match)
    return candidates
