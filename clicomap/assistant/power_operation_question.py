"""Bind operating conditions and independent weather labels to the comparison."""

from calendar import monthrange
from datetime import date
import re

from clicomap.planning.power_operation import SPECS

from .extraction_grounding import NEG, NUM, number_value
from .power_dispatch_question import OTHER_SCOPE, POLLUTANTS, TOPIC
from .shore_cost_boundary_question import ATTACH, TAIL


PART = r'출력\s*(?:제한|감소|감축)|감발|덜\s*발전|출력을?\s*(?:줄[일이여]|낮[추춰])'
STOP = r'하루\s*(?:멈추|정지|중단)|(?:가동|호기)\s*(?:완전\s*)?(?:정지|중단)|(?:전면|완전|종일)\s*정지|\d+\s*시간\s*정지'
DUST_FLAG = re.compile(r'황사\s*(?:목측\s*)?(?:일|날짜|날)?(?:만|은|는|도|을)?\s*(?:따로|별도|구분|표시|빼|제외)')
DUST_SOURCE = re.compile(r'(?:기상청\s*)?홍성\s*(?:177\s*)?(?:지점\s*)?(?:황사\s*)?(?:목측|황사\s*관측)')
DATE = r'20\d{2}-\d{2}-\d{2}'
PERIOD = re.compile(rf'(?:비교\s*기간\s*)?({DATE})\s*(?:~|∼|부터)\s*({DATE})(?:까지)?')
MONTH = re.compile(r'(20\d{2})\s*년\s*(1[012]|[1-9])\s*월(?!\s*\d+\s*일)')
INTEGER_UNIT = re.compile(r'(?:태안(?:발전본부)?\s*|대상\s*)?(?P<number>\d{1,2})\s*호기')
REMOVAL = re.compile(r'황사.{0,12}(?:계산에서\s*빼|시행(?:일|을|은)\s*제외|감축량에서\s*제외|제외한|뺀)')
MARK_ONLY = re.compile(r'황사.{0,10}(?:표시\s*만|표에만|따로\s*보여\s*주기만)')


def matches(text):
    return bool(TOPIC.search(text) and re.search(PART,text) and re.search(STOP,text) and not OTHER_SCOPE.search(text))


def read(text,put,opening,pending):
    named = [p for p,pattern in POLLUTANTS.items() if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():])]
    if named and (opening or re.search(r'물질\s*(?:선택|변경)|만\s*(?:보|계산|비교)',text)):
        put('dispatch_species',named,text,'굴뚝 배출 물질')
    if unit:=INTEGER_UNIT.search(text):
        if not re.match(NEG,text[unit.end():]):
            put('op_unit',int(unit['number']),unit[0],'대상 호기')
    if dust:=DUST_FLAG.search(text):
        put('op_dust',True,dust[0],'황사 목측일을 별도로 표시')
    if source:=DUST_SOURCE.search(text):
        if not re.match(NEG,text[source.end():]):
            put('op_dust',True,source[0],'황사 목측일을 별도로 표시')
            put('op_dust_source','hongseong_177',source[0],'홍성 177 목측을 인근 참고로 적용')
    exclude = REMOVAL.search(text)
    shown_only = MARK_ONLY.search(text)
    if period:=PERIOD.search(text):
        put('op_period',[date.fromisoformat(s).isoformat() for s in period.groups()],period[0],'관측을 대조할 비교 날짜')
    elif len(found := list(MONTH.finditer(text)))==1:
        year,month = map(int,found[0].groups())
        put('op_period',[date(year,month,1).isoformat(),date(year,month,monthrange(year,month)[1]).isoformat()],found[0][0],
            '관측을 대조할 비교 날짜')
    elif len(found)>1 and ('op_period' in pending or DUST_FLAG.search(text) or DUST_SOURCE.search(text)):
        raise ValueError('황사 목측을 대조할 비교 시작일과 종료일을 알려주세요.')
    entries = {
        'op_normal_mw':(r'(?:정상|기준)\s*(?:운전\s*)?(?:평균\s*)?출력',r'MW'),
        'op_cut_mw':(r'감발\s*(?:폭|출력)|(?:출력\s*)?감축\s*폭|줄이는\s*출력',r'MW'),
        'op_min_mw':(r'최소\s*(?:안정|유지|운전)\s*출력',r'MW'),
        'op_part_h':(r'(?:감발|출력\s*제한)\s*(?:합계\s*)?시간',r'시간|h'),
        'op_stop_h':(r'(?:완전\s*)?(?:정지|중단)\s*(?:합계\s*)?(?:시간|기간)',r'시간|h'),
    }
    for p,pattern in POLLUTANTS.items():
        for key,phase,unit in (('base','정상|기준',r'kg\s*/\s*(?:h|시간)'),('part',r'저부하|출력\s*제한',r'kg\s*/\s*(?:h|시간)'),
                               ('restart',r'재가동\s*추가|기동\s*초과','kg')):
            entries[f'op_{key}_{p}']=(rf'(?:{phase})\s*(?:{pattern})\s*(?:배출(?:량)?)?',unit)
    if len(pending)==1 and (spec:=entries.get(pending[0])):
        key = pending[0]
        if bare:=re.fullmatch(rf'({NUM})\s*(?:{spec[1]})\s*(?:입니다|이에요|에요|요)?[.!]?',text,re.I):
            put(key,number_value(bare[1]),bare[0],SPECS[key][0])
    supplied = set()
    for key,(label,unit) in entries.items():
        for match in re.finditer(rf'(?:{label}){ATTACH}({NUM})\s*(?:{unit})(?!\s*/|[A-Za-z])',text,re.I):
            if not re.match(NEG,text[match.end():]):
                if re.match(TAIL,text[match.end():]):
                    raise ValueError(f'{SPECS[key][0]}에 실제로 적용할 값 하나를 알려주세요.')
                put(key,number_value(match[1]),match[0],SPECS[key][0])
                supplied.add(key)
    cut = re.search(rf'({NUM})\s*MW\s*(?:만|를)?\s*(?:덜\s*발전|덜\s*가동|만큼\s*감발|줄[이여])',text,re.I)
    if cut and not re.match(NEG,text[cut.end():]):
        put('op_cut_mw',number_value(cut[1]),cut[0],'감발 폭')
    if stop:=re.search(rf'(하루|이틀|사흘|{NUM}[ \t]*일|{NUM}[ \t]*시간)[ \t]*(?:동안[ \t]*)?(?:멈추|정지|중단)',text):
        if not re.match(NEG,text[stop.end():]):
            duration = stop[1]
            days = {'하루':1,'이틀':2,'사흘':3}
            hours = days[duration]*24 if duration in days else number_value(re.match(NUM,duration)[0])*(24 if duration.endswith('일') else 1)
            put('op_stop_h',hours,stop[0],'정지 시간')
            supplied.add('op_stop_h')
    if shown_only:
        put('op_dust',True,shown_only[0],'황사 날짜 표시')
        put('op_dust_adjust','display',shown_only[0],'시행시간 조정 없음')
    elif exclude:
        scope = 'applied' if {'op_part_h','op_stop_h'}<=supplied else 'pending'
        put('op_dust',True,exclude[0],'황사 날짜 표시')
        put('op_dust_adjust',scope,text,'황사일을 제외한 두 안의 합계 시간')


def merge(fields,updates):
    kept = fields.copy()
    changed = {key for key in updates if key in fields and fields[key]!=updates[key]}
    for key in tuple(kept):
        measurements = key.startswith(('op_base_','op_part_','op_restart_')) and key not in ('op_part_h',)
        invalidate = (('region' in changed or 'op_unit' in changed) and (measurements or key in ('op_normal_mw','op_min_mw')) or
                      'op_normal_mw' in changed and key.startswith(('op_base_','op_part_')) and key!='op_part_h' or
                      'op_cut_mw' in changed and key.startswith('op_part_') and key!='op_part_h' or
                      'op_stop_h' in changed and key.startswith('op_restart_'))
        if invalidate or 'region' in changed and key=='op_dust_source':
            kept.pop(key)
    if 'region' in changed and 'op_unit' not in updates:
        kept.pop('op_unit',None)
    return {**kept,**updates}
