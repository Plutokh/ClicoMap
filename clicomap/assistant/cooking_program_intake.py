"""Ground restaurant aid, activity and paired measurements in explicit units."""

import re

from clicomap.planning.cooking_program import DAYS, GROUPS, INPUTS

from .extraction_grounding import MONEY_NUM, number_value


SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
AMOUNT = rf'(?P<value>{MONEY_NUM})'
MONEY = AMOUNT+r'\s*원'
NUM_UNIT = rf'{AMOUNT}\s*'
PER_SITE = r'(?:점포|업소|업체|음식점|가게|개소|곳)\s*(?:당|마다)|1\s*(?:곳|개소)\s*당'
YEAR = r'(?:(?P<year>연간|연|1년간)\s*)?'
YEAR_UNIT = r'(?:\s*/\s*(?P<denominator>올해|년|연))?(?!\s*/)'
_SITE = re.compile(r'숯불\s*구이|직화\s*구이|음식점|식당|외식업|조리\s*시설')
_CONTROL = re.compile(r'저감\s*장치|집진(?:기|시설)|기름\s*연기|조리\s*매연|(?:미세먼지|악취)\s*방지|후드|조리\s*(?:기구|연기)')
FOLLOWUP = re.compile(r'집진|조리|예산|사업비|지원|보조|구비|설치비|필터|주말|평일|후드|덕트|보행자|노출|(?:분석|대상)\s*점포|제거율|PM[- ]?(?:2\.5|10)|초미세먼지', re.I)
OTHER_SCOPE = re.compile(r'세탁(?:기|소)|도장\s*공장|금속\s*세척|(?:버스|트럭)\s*(?:보조|저감)|굴뚝\s*(?:설치|교체)|'
                         r'현재가치|(?:장치|설비)\s*수명|철거\s*비용|할인율|필터\s*교체\s*주기')
_ELIGIBLE = re.compile(rf'(?:(?:지원|검토)?\s*대상\s*(?:점포|업소|음식점|가게)|(?:(?:숯불|직화)\s*구이\s*)?(?:음식점|점포|가게|식당|업소)){SEP}'
                       rf'{AMOUNT}\s*(?:곳|개소|점포|개)(?!\s*당)')
_POST_TARGET = re.compile(rf'{AMOUNT}\s*(?:곳|개소|점포)(?:에|을|까지)\s*(?:지원|보급)')
_BUDGET = re.compile(rf'(?P<scope>전체\s*공공\s*(?:지원(?:금|예산)?|예산)|공공\s*(?:지원금|지원\s*예산|예산)|'
                     rf'국비\s*[·+와]\s*시비(?:\s*합계)?|자치구\s*(?:부담|예산)|구비(?:\s*(?:만|예산))?|지원\s*(?:금|예산)|설치\s*예산|총\s*사업비|예산)'
                     rf'{SEP}{MONEY}')
_FUNDING_SCOPE = re.compile(r'(?P<public>국비\s*와\s*시비|(?:전체|총)\s*공공\s*(?:예산|지원금)|국비\s*[·+]\s*시비\s*합계)'
                            r'|(?P<district>구비\s*만|구청\s*(?:부담|예산)(?:만|입니다)?)')
FUNDING_REPLY = re.compile(r'(?:(?P<district>구비(?:\s*만)?|자치구\s*부담)|(?P<public>(?:전체\s*)?공공\s*(?:지원금|예산)))'
                          r'\s*(?:입니다|이에요|예요|이요|요)?[.!]?')
BARE_VALUE = re.compile(rf'\s*(?:연간|연|월간|매월|월)?\s*{AMOUNT}\s*(?:[a-zA-Z가-힣%㎍㎥³µμ]{{1,7}}'
                        r'(?:\s*/\s*[a-zA-Z가-힣㎥³·0-9]{1,7})?)?\s*(?:입니다|이에요|예요|이요|요)?[.!]?\s*')
REPLAY = '현재 음식점 저감장치와 점포 조건으로 다시 계산해줘'
_RULE = re.compile(r'(?:2026\s*년?\s*서울시?|서울시?\s*2026\s*년?)(?:의)?\s*(?:설치\s*지원\s*)?(?:공고|지원\s*기준)')
NOTICE_YEAR = re.compile(r'(?<!\d)(20\d{2})\s*년(?!\s*[0-9]+\s*월)')
NOTICE_ROUND = re.compile(r'(?P<second>(?<!\d)2\s*차)(?=\s*(?:공고|모집|요?[.?!]?$))'
                          r'|(?P<initial>최초\s*공고|당초\s*공고|변경\s*전|(?<!\d)1\s*차(?=\s*(?:공고|모집|요?[.?!]?$)))'
                          r'|(?P<amended>변경\s*공고)')
NOTICE_SCOPE = re.compile(r'공고|모집|설치\s*지원|지원금|지원\s*예산|보조금|사업비')
_REFERENCE = re.compile(r'전기\s*집진(?:기|시설)?\s*(?:[+·와]\s*)?촉매(?:[^\n.!?]{0,18}?자동\s*세척(?:장치)?\s*포함)?')
_BASIS = re.compile(r'문헌|참고\s*(?:단가|비용|값)|충남\s*연구원')
DUCT_STUDY = re.compile(r'(?:공개|국내|문헌|논문|연구)(?:\s*(?:숯불\s*)?(?:직화\s*구이|조리매연|덕트))?\s*(?:(?:연구|문헌)\s*)?(?:배출\s*계수|덕트\s*계수)')
DUCT_ONLY = re.compile(r'현장\s*(?:실측|측정)(?:값|자료)?\s*만|가정\s*없이\s*실측|(?:배출계수|문헌|연구)(?:는|를|은|을)?\s*(?:적용하지\s*마|빼\s*줘|제외)')
DUCT_QUESTION = re.compile(r'덕트.{0,14}(?:감축|얼마나\s*줄|줄어|줄일)|집진(?:기|장치)?(?:를|가)?\s*.{0,12}(?:달면|바꾸면|교체).{0,18}(?:감축|줄|배출)')
CHARCOAL = re.compile(r'(?:숯불|참숯)\s*(?:석쇠|직화)(?:\s*구이)?|석쇠\s*(?:에|로)?\s*(?:숯불|참숯)')
OTHER_METHOD = re.compile(r'철판(?:구이|으로|을|을\s*쓰)|팬(?:으로|으로\s*굽)|전기\s*(?:그릴|철판)|가스\s*(?:불판|그릴)|튀김')
MEAT_TYPES = re.compile(r'(?P<beef_gut>소\s*내장구이|대창구이)|(?P<marinated_pork>돼지(?:고기)?\s*양념\s*구이|양념\s*돼지구이)|'
                        r'(?P<beef>소(?:고기)?\s*생\s*구이)|(?P<pork>돼지(?:고기)?\s*생\s*구이|(?<!양념\s)삼겹살)|'
                        r'(?P<duck>오리\s*생\s*구이)|(?P<chicken>닭(?:고기)?\s*생\s*구이)')
_KEEP = re.compile(r'조리\s*기구(?:는|를|가)?\s*(?:그대로|유지|교체\s*(?:하지\s*않|없이)|안\s*바꾸)')
_OLD_NONE = re.compile(r'기존\s*(?:후처리|집진|제거|저감)\s*장치(?:가|는)?\s*없(?:음|습니다|어요|다)')
FLAGS = {
    'effect_requested': ('조리매연 질량 비교', re.compile(r'총\s*배출\s*(?:감소|변화)|배출\s*감축|주말\s*장사|주말\s*(?:영업|형)|조리\s*발생량|포집률')),
    'observations': ('덕트와 보행자 농도 검토', re.compile(r'보행자|주민\s*노출|골목.*도시\s*전체|덕트\s*(?:에서\s*재|농도)|공개\s*(?:농도|관측)')),
    'split_requested': ('지자체·점주 비용 분리', re.compile(r'점주|필터비|필터\s*교체|자부담')),
    'capacity_requested': ('예산으로 가능한 설치 수', re.compile(r'몇\s*곳|몇\s*개소|지원\s*가능|설치\s*가능')),
}
_PM = re.compile(r'(?P<PM25>PM\s*2\.5|초미세먼지)|(?P<PM10>PM\s*10)', re.I)
_CHANGE = re.compile(r'\s*(?:에서\s*(?=\d)|[~∼]|이상|이하|초과|미만|(?:은|이|가)?\s*(?:아니라|말고|대신))')
_BARE = re.compile(r'(?<![A-Za-z\d.])[-+]?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_SAFE_YEARS = re.compile(r'(?<!\d)(?:2026|1)\s*년')
_FILTER_TIME = r'(?:연간|연|매월|월간|월)'
_FILTER_Y = re.compile(rf'(?:(?:점주|점포\s*당)\s*)?(?:(?P<prefix>{_FILTER_TIME})\s*(?:필터비|필터\s*비용){SEP}|'
                       rf'(?:필터비|필터\s*비용){SEP}(?P<suffix>{_FILTER_TIME})\s*){MONEY}')


def starts(text):
    return bool(_SITE.search(text) and (_CONTROL.search(text) or DUCT_STUDY.search(text)) and not OTHER_SCOPE.search(text))


def explicit_funding(text):
    return (FUNDING_REPLY.fullmatch(text.strip()) or _FUNDING_SCOPE.search(text)
            or any(re.search(r'구비|자치구|지원|공공|국비|사업비',raw['scope']) for raw in _BUDGET.finditer(text)))


def label(key):
    if key in INPUTS:
        return INPUTS[key][0]
    if key in FLAGS:
        return FLAGS[key][0]
    return {'scope':'예산의 부담 주체', 'rule':'2026년 서울 공고', 'reference':'공개 설치비 참고 기술',
            'program_year':'공개 공고 연도', 'program_round':'공고 회차·개정판',
            'keep_cookers':'조리기구 유지', 'region_name':'검토 지역', 'pollutant':'입자 구분',
            'duct_study':'국내 연구 덕트 배출계수', 'cooking_method':'조리 방식', 'meat_kind':'육종·조리 유형',
            'duct_reduction_requested':'덕트 감축 검토', 'duct_site_only':'현장 측정으로 검토',
            'duct_all_particles':'PM2.5와 PM10 개별 질량 검토'}.get(key,key)


def _value(phrase, unit):
    return re.compile(rf'(?:{phrase}){SEP}{NUM_UNIT}{unit}', re.I)


def _money(phrase, ending=''):
    return re.compile(rf'(?:{phrase}){SEP}{MONEY}{ending}', re.I)


_PATTERNS = {
    'unit_install': _money(rf'(?:{PER_SITE})\s*(?:인정\s*|순\s*)?설치비|(?:인정\s*|순\s*)?설치\s*단가'),
    'unit_grant': _money(rf'(?:{PER_SITE})\s*(?:공공\s*)?(?:지원금|보조금)|지원\s*단가'),
    'unit_district': _money(rf'(?:{PER_SITE})\s*(?:구비|구청\s*부담(?:금)?)'),
    'rate_pct': _value(r'지원\s*비율|보조\s*(?:율|비율)', r'(?:%|퍼센트)'),
    'max_krw': _money(rf'(?:{PER_SITE})\s*(?:지원|보조)\s*(?:상한|한도)|보조금\s*상한'),
    'filter_y': _FILTER_Y,
    'filter_each': _money(r'(?:필터\s*)?교체\s*(?:1\s*)?회\s*당\s*(?:비용|필터비)?|(?:필터\s*비용|필터비)\s*(?:1\s*)?회당'),
    'filter_times': _value(r'(?:연간|연)\s*(?:필터\s*)?교체\s*(?:횟수)?|필터\s*연간\s*교체', r'회'),
    'effect_sites': _value(r'(?:배출\s*(?:비교|분석)|감축량\s*산정|분석)\s*(?:점포|업소)?', r'(?:곳|개소)'),
    'capture_pct': _value(r'(?:후드\s*)?포집률', r'(?:%|퍼센트)'),
    'delivery_pct': _value(r'덕트\s*(?:질량\s*)?전달률', r'(?:%|퍼센트)'),
    'old_pct': _value(r'기존\s*(?:장치\s*)?질량\s*(?:제거율|효율)', r'(?:%|퍼센트)'),
    'new_pct': _value(r'(?:새\s*|신설\s*|대안\s*)?(?:장치|집진기)\s*질량\s*(?:제거율|효율)', r'(?:%|퍼센트)'),
    'duct_in': _value(r'덕트\s*입구\s*(?:농도)?', r'mg\s*/\s*(?:m³|m3|㎥)'),
    'duct_out': _value(r'덕트\s*출구\s*(?:농도)?', r'mg\s*/\s*(?:m³|m3|㎥)'),
    'street_base': _value(r'보행자(?:\s*높이)?\s*(?:시행\s*전|기준)\s*(?:농도)?', r'(?:[µμu]g|㎍)\s*/\s*(?:m³|m3|㎥)'),
    'street_after': _value(r'보행자(?:\s*높이)?\s*(?:시행\s*후|대안)\s*(?:농도)?', r'(?:[µμu]g|㎍)\s*/\s*(?:m³|m3|㎥)'),
}
for _group, _prefix in (('base', r'일반(?:\s*대상|형)?|기존\s*(?:점포군|대상)|기준'), ('weekend', r'주말형|주말\s*영업\s*대상|대안')):
    for _day, _desc in DAYS.items():
        _PATTERNS[f'{_group}_{_day}_hours'] = re.compile(
            rf'(?:{_prefix})\s*{_desc}\s*(?:조리\s*)?(?:시간)?{SEP}{YEAR}{AMOUNT}\s*시간{YEAR_UNIT}', re.I)
for _day, _desc in DAYS.items():
    _PATTERNS[_day+'_rate'] = _value(rf'{_desc}\s*(?:조리\s*)?(?:발생률|발생\s*원단위)', r'g\s*/\s*(?:시간|h)')


MEAT_MASS = r'(?:원육\s*)?(?:조리량|사용량|투입량|구이량)'
_MEAT_MASS = {
    'site_annual_meat_kg': re.compile(rf'(?:{PER_SITE})\s*{YEAR}{MEAT_MASS}{SEP}{AMOUNT}\s*(?P<mass_unit>kg|톤|t){YEAR_UNIT}', re.I),
    'annual_meat_kg': re.compile(rf'(?:전체|총)\s*{YEAR}{MEAT_MASS}{SEP}{AMOUNT}\s*(?P<mass_unit>kg|톤|t){YEAR_UNIT}', re.I),
}


def numeric_template(key):
    title, unit = INPUTS[key]
    titles = {'budget':'설치 예산','eligible':'지원 대상 점포','filter_y':'연간 필터비',
              'filter_each':'필터 교체 1회당 비용','filter_times':'연간 필터 교체 횟수',
              'effect_sites':'배출 비교 점포','unit_district':'점포당 구비'}
    units = {'원/곳':'원','원/곳·년':'원','원/회':'원','회/년':'회','시간/곳·년':'시간/년','kg/곳·년':'kg/년'}
    return f'{titles.get(key,title)} {{0:g}}{units.get(unit,unit)}'


def numeric_reply(text, key):
    if key not in INPUTS:
        return None
    if key=='old_pct' and re.fullmatch(r'없(?:음|습니다|어요|다)[.!]?',text.strip()):
        return dict(key=key,label=label(key),value=0,quote=text.strip())
    unit = INPUTS[key][1]
    units = {'곳':r'(?:곳|개소|점포)', '%':r'(?:%|퍼센트)', '회/년':r'회(?:/년)?',
             '시간/곳·년':r'(?:시간|h)(?:\s*/\s*(?:곳[·/]?)?년)?',
             'g/시간':r'g\s*/\s*(?:시간|h)', 'mg/m³':r'mg\s*/\s*(?:m³|m3|㎥)',
             'µg/m³':r'(?:[µμu]g|㎍)\s*/\s*(?:m³|m3|㎥)',
             'kg/년':r'(?P<mass_unit>kg|t|톤)(?:/년)?','kg/곳·년':r'(?P<mass_unit>kg|t|톤)(?:/년)?'}
    money_unit = unit.startswith('원')
    period = r'(?P<period>연간|연|매월|월간|월)?\s*' if key=='filter_y' else r'(?:연간|연)?\s*' if '년' in unit else ''
    measure = r'원(?:\s*/\s*(?:곳|년|회|월|곳·년))?' if key=='filter_y' else r'원' if money_unit else units[unit]
    raw = re.fullmatch(rf'{period}{AMOUNT}\s*{measure}\s*(?:입니다|이에요|예요|이요|요)?[.!]?',text.strip(),re.I)
    if not raw:
        return None
    value = number_value(raw['value'])
    if key=='filter_y' and (raw['period'] in ('매월','월간','월') or re.search(r'원\s*/\s*월',raw[0])):
        value *= 12
    if unit.startswith('kg') and raw['mass_unit'].lower()!='kg':
        value *= 1000
    return dict(key=key,label=label(key),value=value,quote=text.strip())


def extract(text, *, duct_mode=False, notice_mode=False, confirmed_field=None):
    if record := numeric_reply(text, confirmed_field):
        return {confirmed_field: record}
    if confirmed_field=='scope' and (raw := FUNDING_REPLY.fullmatch(text.strip())):
        return {'scope':dict(key='scope',label=label('scope'),value=raw.lastgroup,quote=raw[0])}
    fields, used = {}, []

    def keep(key,value,raw):
        quote = raw[0].strip()
        if key in fields and fields[key]['value'] != value:
            raise ValueError(label(key)+' 값이 두 가지로 읽힙니다. 사용할 값을 하나만 알려주세요.')
        fields[key] = dict(key=key, label=label(key), value=value, quote=quote)
        used.append(raw.span())

    use_study = DUCT_STUDY.search(text)
    duct_mode = duct_mode or bool(use_study)
    patterns = {'eligible':_ELIGIBLE,'budget':_BUDGET, **_PATTERNS}
    if duct_mode:
        patterns.update(_MEAT_MASS)
    candidates = [(raw,key) for key,pattern in patterns.items() for raw in pattern.finditer(text)]
    candidates.extend((raw,'eligible') for raw in _POST_TARGET.finditer(text))
    occupied = []
    for raw,key in sorted(candidates,key=lambda pair:(pair[0].start(),-len(pair[0][0]))):
        if any(raw.start()<end and raw.end()>start for start,end in occupied):
            continue
        groups = raw.groupdict()
        if _CHANGE.match(text,raw.end()):
            raise ValueError(label(key)+'에 사용할 값 하나만 적어 주세요.')
        if (key.endswith('_hours') or key in _MEAT_MASS) and not (groups.get('year') or groups.get('denominator')):
            raise ValueError(label(key)+('을 연간 시간으로 알려주세요.' if key.endswith('_hours') else '을 연간 kg으로 알려주세요.'))
        amount = number_value(groups['value'])
        if key in _MEAT_MASS and groups['mass_unit'].lower() != 'kg':
            amount *= 1000
        if key == 'filter_y' and (groups['prefix'] or groups['suffix']) in ('매월','월간','월'):
            amount *= 12
        keep(key,amount,raw)
        if key == 'budget':
            wording = groups['scope']
            if re.search(r'구비|자치구',wording):
                keep('scope','district',raw)
            elif re.search(r'지원|공공|국비',wording):
                keep('scope','public',raw)
            elif '사업비' in wording.replace(' ',''):
                keep('scope','unknown',raw)
        occupied.append(raw.span())
    for raw in _FUNDING_SCOPE.finditer(text):
        keep('scope',raw.lastgroup,raw)
    if raw := _RULE.search(text):
        if _CHANGE.match(text,raw.end()):
            raise ValueError('서울 공고 기준을 적용할지, 직접 입력한 보조조건을 적용할지 알려주세요.')
        keep('rule','seoul2026',raw)
    elif notice_mode:
        for raw in NOTICE_YEAR.finditer(text):
            keep('program_year',int(raw[1]),raw)
        for raw in NOTICE_ROUND.finditer(text):
            keep('program_round',raw.lastgroup,raw)
    if _BASIS.search(text) and (raw := _REFERENCE.search(text)):
        if _CHANGE.match(text,raw.end()):
            raise ValueError('적용할 공개 설치 참고 기술을 한 가지 알려주세요.')
        selector = 'esp-catalyst-autoclean' if re.search(r'자동\s*세척',raw[0]) else 'esp-catalyst'
        keep('reference',selector,raw)
    if raw := _KEEP.search(text):
        keep('keep_cookers',True,raw)
    if raw := _OLD_NONE.search(text):
        keep('old_pct',0,raw)
    particles = list(_PM.finditer(text))
    both = duct_mode and len({raw.lastgroup for raw in particles}) == 2
    if both and {'old_pct','new_pct'}.intersection(fields):
        raise ValueError('집진기 제거율이 적용되는 물질을 PM2.5 또는 PM10 중 하나로 알려주세요.')
    for raw in particles:
        keep('duct_all_particles',True,raw) if both else keep('pollutant',raw.lastgroup,raw)
    if duct_mode:
        if use_study and not DUCT_ONLY.search(text):
            keep('duct_study',True,use_study)
        if raw := DUCT_ONLY.search(text):
            keep('duct_site_only',True,raw)
        if raw := DUCT_QUESTION.search(text):
            keep('duct_reduction_requested',True,raw)
        methods = [(raw,kind) for pattern,kind in ((CHARCOAL,'charcoal'), (OTHER_METHOD,'other')) if (raw:=pattern.search(text))]
        if len(methods)>1 or len(list(MEAT_TYPES.finditer(text)))>1:
            raise ValueError('배출계수를 적용할 조리 방식과 육종은 각각 한 종류로 알려주세요.')
        for raw,kind in methods:
            keep('cooking_method',kind,raw)
        if raw := MEAT_TYPES.search(text):
            keep('meat_kind',raw.lastgroup,raw)
    for key, (_,pattern) in FLAGS.items():
        if raw := pattern.search(text):
            keep(key,True,raw)
    covered = used + [raw.span() for raw in _SAFE_YEARS.finditer(text)]
    for raw in _BARE.finditer(text):
        if not any(a<=raw.start() and raw.end()<=b for a,b in covered):
            raise ValueError('숫자에 예산·점포당 비용·활동량·측정값 중 어떤 항목인지와 단위를 붙여 주세요.')
    return fields
