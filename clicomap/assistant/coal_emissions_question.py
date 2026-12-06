"""Bind coal handling, stack and receptor inputs to separate branches."""

from copy import deepcopy
import re

from clicomap.planning.power_dispatch import CONFIRM as DISPATCH_CONFIRM, INTENT as DISPATCH
from clicomap.planning.power_operation import INTENT as OPERATION
from clicomap.planning.power_replacement import INTENT as REPLACEMENT, METER as REPLACEMENT_METER, energy_mwh
from clicomap.reporting import power_maintenance as maintenance, power_stack_history as history
from . import (power_dispatch_question as dispatch_question, power_maintenance_question as maintenance_question,
               power_operation_question as operation_question,
               power_replacement_question as replacement_question)
from clicomap.reporting.coal_emissions import (
    FACILITIES, KIND, PERIOD, SIDES, SPECS, STACK_BASIS, TOTAL_BASIS, build, missing,
)

from .conversation_state import archive_result, result_revision, retain_turn
from .extraction_grounding import NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, RESET, TAIL
from .source_selection import select
from .stack_measurements import FIELDS as STACK_FIELDS, normalize_unit
from .turn_scope import _policy_signal


HANDLING = r'(?:석탄\s*|항만\s*)?하역|연료탄\s*(?:이송|취급)'
STACK = r'굴뚝|발전\s*(?:소|출력|감발)'
SIDE = {'before':r'기준|기존|시행\s*전|감축\s*전', 'after':r'대안|변경\s*후|시행\s*후|감축\s*후'}
PM = r'PM\s*(?:2\.5|10)|총\s*먼지|TSP'
SITE_PATTERNS = {
    'blue':r'삼척\s*블루\s*파워', 'light':r'삼척\s*(?:빛드림(?:본부)?|그린\s*파워)',
    'scenario':r'가상\s*시설', 'hadong':r'하동\s*(?:빛드림(?:본부)?|화력(?:발전소)?|발전소)',
    'namjeju':r'남제주빛드림본부\s*\(?\s*기력\)?|남제주\s*(?:기력|화력)',
    'taean':r'태안(?:\s*(?:화력(?:발전소)?|발전\s*(?:본부|소))|(?=\s*(?:#?\d{1,2}\s*호기|IGCC)))',
    'seo_incheon':r'서인천(?:\s*(?:발전\s*(?:본부|소)|복합)|(?=\s*#?\d{1,2}\s*호기))',
    'gunsan_power':r'군산\s*(?:발전\s*(?:본부|소)|복합)',
    'gimpo_power':r'김포\s*(?:발전\s*(?:본부|소)|열병합)',
    'pyeongtaek_power':r'평택\s*(?:발전\s*(?:본부|소)|화력|복합)',
}
HISTORY_REQUEST = r'(?:공개|공표)\s*(?:(?:굴뚝|대기\s*오염물질)\s*)?배출\s*(?:실적|자료|기록|량)|굴뚝\s*배출\s*(?:실적|기록)'
WESTERN_REQUEST = r'(?:공개|공표)\s*발전량|발전량과\s*(?:굴뚝\s*)?배출|발전량\s*실적'
HISTORY_PERIOD = re.compile(r'(?<![\d-])((?:19|20)\d{2})(?:\s*년(?:\s*(\d{1,2})\s*월)?|-(\d{1,2})(?!\d)|(?=\s*[.!?]?\s*$))(?!\s*\d*\s*일)')
HISTORY_LABEL = re.compile(r'(기준|비교)\s*기간(?:을|은|이|의)?\s*$')
MONTH_REPLY = re.compile(r'(?:(기준|비교)\s*기간(?:을|은)?\s*)?(\d{1,2})\s*월(?:로\s*(?:변경|바[꾸꿔][^.!?]*)|입니다|이에요|요)?[.!?]?')
HISTORY_NAMES = {'dust':r'총\s*먼지|TSP','nox':r'NO\s*x|질소산화물','sox':r'SO\s*x|황산화물',
                 'PM10':r'PM\s*10','PM2.5':r'PM\s*2\.5','CO₂':r'CO[2₂]|이산화탄소',
                 'SO₂':r'SO[2₂]|이산화황','NO₂':r'NO[2₂]|이산화질소','CO':r'\bCO\b|일산화탄소','NH₃':r'NH[3₃]|암모니아','VOC':r'VOC|휘발성유기화합물'}
NORMALIZE = r'발전량\s*(?:당|기준|으로\s*나[누눠]|대비|과\s*함께)|kg\s*/\s*GWh|배출\s*원단위'
ASSUMPTION = r'(?:순\s*)?감축률'
DIR = {'북':0,'북동':45,'동':90,'남동':135,'남':180,'남서':225,'서':270,'북서':315}
DIR_WORD = '|'.join(sorted(DIR,key=len,reverse=True))
WIND_FROM = re.compile(rf'(?<![가-힣])({DIR_WORD})풍(?!향)')
RECEPTOR = re.compile(rf'(?:주거지|아파트)(?:는|가|의)?\s*(?:하역장\s*(?:의|기준)?|방향(?:은|이)?\s*)?\s*({DIR_WORD})쪽')
DIRECTION = r'풍향|동풍|서풍|남풍|북풍|하풍|불어오|바람|아파트|주거지\s*(?:방위|방향)'
COMMON_ANSWERS = {'same_period':PERIOD,'stack_basis':STACK_BASIS,'same_total':TOTAL_BASIS,
                  'dispatch_basis':DISPATCH_CONFIRM,'replacement_meter':REPLACEMENT_METER}


def _mode(text,previous):
    if re.search(HISTORY_REQUEST,text):
        return history.INTENT
    if re.search(r'(?:한\s*달|월별|\d+\s*개월).{0,15}관측|각\s*(?:영향|효과).{0,15}분리|관측\s*대조',text):
        return 'observations'
    if re.search(r'공통\s*지표|한\s*표.{0,28}지표|같은\s*지표',text):
        return 'metric'
    if re.search(DIRECTION,text) and (not previous or not re.search(r'하역.{0,25}(?:이송량|배출량|풍속)',text)):
        return 'wind'
    if re.search(HANDLING,text) and re.search(STACK,text) and re.search(r'주민\s*민원|노출\s*기여|농도\s*기여',text):
        return 'observations'
    if re.search(HANDLING,text) and re.search(STACK,text) and re.search(r'성분|직접\s*배출|배출량\s*비교',text):
        return 'compare'
    return previous or 'compare'


def _pollutant(raw):
    key = re.sub(r'\s+','',raw).upper()
    return '총먼지' if key=='TSP' else key


def _read_history(text,pending,put,opening,previous):
    named = [(key,match[0]) for key,pattern in HISTORY_NAMES.items() if (match:=re.search(pattern,text,re.I))
             and not re.match(NEG,text[match.end():])]
    if len(named)>1 and {key for key,_ in named}<=history.POLLUTANTS.keys():
        put('history_pollutant','all',text,'공표 물질 전체')
    elif named:
        key,quote = next(((key,quote) for key,quote in named if key not in history.POLLUTANTS),named[0])
        put('history_pollutant',key,quote,'공표 물질')
    elif match:=re.search(r'세\s*물질|모든\s*물질|공표\s*물질\s*전체',text):
        put('history_pollutant','all',match[0],'공표 물질 전체')
    if match:=re.search(r'배출량만|원단위\s*(?:없이|제외)',text):
        put('history_normalize',False,match[0],'원단위 제외')
    elif (match:=re.search(NORMALIZE,text,re.I)) and not re.match(NEG,text[match.end():]):
        put('history_normalize',True,match[0],'공시 발전량으로 나누어 비교')

    dates = list(HISTORY_PERIOD.finditer(text))
    date_range = r'(?:년|월|\d)\s*(?:~|～|부터|까지|–|—)|\d{4}-\d{1,2}-\d{1,2}|\d+\s*월\s*\d+\s*일'
    if len(dates)>2 or re.search(date_range,text):
        raise ValueError('달력의 한 달 또는 한 해씩 조회합니다. 각 기간을 “2025년 12월”처럼 하나씩 지정해 주세요.')
    if len(dates)==1 and re.search(r'년\s*\d+\s*월과\s*\d+\s*월',text):
        raise ValueError('두 월의 연도를 각각 알려주세요. “2025년 1월과 2025년 2월”처럼 입력하면 됩니다.')
    if not dates and (month_reply:=MONTH_REPLY.fullmatch(text)):
        side,month = month_reply[1],int(month_reply[2])
        if not 1<=month<=12:
            raise ValueError('월은 1월부터 12월 사이로 알려주세요.')
        if not side and 'history_compare' in previous:
            raise ValueError('기준 기간과 비교 기간 중 어느 쪽을 바꿀까요? “비교 기간 11월”처럼 알려주세요.')
        key = 'history_compare' if side=='비교' else 'history_base'
        if key not in previous or len(previous[key])!=7:
            raise ValueError('조회할 월의 연도도 알려주세요. “2025년 11월”처럼 입력하면 됩니다.')
        put(key,f'{previous[key][:4]}-{month:02}',month_reply[0],'기존 연도에서 조회할 월 변경')
    for index,match in enumerate(dates):
        month = match[2] or match[3]
        if month and not 1<=int(month)<=12:
            raise ValueError('월은 1월부터 12월 사이로 알려주세요.')
        label = HISTORY_LABEL.search(text[:match.start()])
        choose_compare = label[1]=='비교' if label else index==1 or (len(dates)==1 and 'history_compare' in pending)
        key = 'history_compare' if choose_compare else 'history_base'
        put(key,f'{match[1]}-{int(month):02}' if month else match[1],match[0],'비교 기간' if choose_compare else '기준 기간')
    if match:=re.search(rf'{ASSUMPTION}{ATTACH}({NUM})\s*%',text):
        if not re.match(NEG,text[match.end():]):
            if re.match(TAIL,text[match.end():]):
                raise ValueError('한 계산에 적용할 감축률 하나를 알려주세요.')
            put('history_rate',number_value(match[1]),match[0],'사용자 가정 감축률')
    if match:=re.search(r'기준\s*기간만|한\s*기간만|비교\s*기간\s*(?:삭제|제외)|실적만',text):
        put('history_drop_compare',True,match[0],'비교 기간 제거')
        if '실적만' in match[0]:
            put('history_drop_rate',True,match[0],'시나리오 제거')
    elif match:=re.search(r'감축률\s*(?:삭제|제외)|가정\s*없이',text):
        put('history_drop_rate',True,match[0],'시나리오 제거')
    if opening and len(dates)<2 and not re.search(rf'{ASSUMPTION}{ATTACH}{NUM}\s*%',text):
        if match:=re.search(r'비교해|비교할|비교\s*기간',text):
            put('history_compare_requested',True,match[0],'두 기간 비교 요청')


def _read_western_unit(text,site,put):
    if site not in history.WESTERN_FACILITIES:
        return
    patterns = ((r'전체\s*(?:호기|사업장)|발전소\s*전체',lambda _: 'all'),
                (r'IGCC',lambda _: 'IGCC'),(r'복합\s*(\d*)\s*CC',lambda m: '복합 '+m[1]+'CC'),
                (r'열병합',lambda _: '열병합'),(r'(기력\s*)?(\d{1,2})\s*호기',
                lambda m: f'복합 {m[2]}CC' if site=='seo_incheon' else ('기력 ' if m[1] else '')+m[2]+'호기'))
    for pattern,decode in patterns:
        if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():]):
            put('history_unit',decode(match),match[0],'자료의 호기')


def _read(text,pending,place,opening,intent,explicit_site,previous):
    items = {}

    def put(key,value,quote,label=None):
        if key in items and items[key]['value']!=value:
            raise ValueError((label or SPECS[key][0])+'의 기준과 값을 하나로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label or SPECS[key][0])

    if place:
        name,quote = place
        put('region',name,quote,'검토 지역')
    if opening or re.search(DIRECTION,text) or re.search(r'공통\s*지표|관측\s*대조',text):
        put('intent',intent,text,'검토 목적')
    if intent==REPLACEMENT:
        replacement_question.read(text,put,opening,pending)
        return list(items.values())
    if intent==OPERATION:
        operation_question.read(text,put,opening,pending)
        return list(items.values())
    sites = {}
    for key,pattern in SITE_PATTERNS.items():
        if (match:=re.search(pattern,text)) and not re.match(NEG,text[match.end():]):
            sites[key] = match[0]
    if intent==DISPATCH:
        dispatch_question.read(text,put,previous,opening)
        return list(items.values())
    if len(sites)>1:
        raise ValueError('계산에 쓸 하역장·굴뚝 자료가 어느 사업장인지 하나씩 확인해 주세요.')
    if sites:
        found,quoted = next(iter(sites.items()))
        put('facility',found,quoted,'자료의 사업장')
    if intent==maintenance.INTENT:
        maintenance_question.read(text,put,previous)
        return list(items.values())
    if intent==history.INTENT:
        _read_history(text,pending,put,explicit_site,previous)
        site = next(iter(sites),previous.get('facility'))
        _read_western_unit(text,site,put)
        if site in history.WESTERN_FACILITIES:
            only = re.search(r'(?:발전량|MWh)\s*만',text,re.I)
            if not only and re.search(WESTERN_REQUEST,text) and not re.search(rf'배출|{NORMALIZE}|{PM}|NOx|SOx',text,re.I):
                only = re.search(WESTERN_REQUEST,text)
            if only:
                put('history_generation_only',True,only[0],'공표 발전량만 조회')
            elif match:=re.search(rf'배출|{NORMALIZE}|{PM}|NOx|SOx',text,re.I):
                if previous.get('history_generation_only'):
                    put('history_generation_only',False,match[0],'굴뚝 배출도 조회')
        return list(items.values())
    for code,pattern in (('open',r'노출\s*(?:낙하|이송)|야외\s*(?:낙하|이송)'),('enclosed',r'밀폐\s*(?:형\s*)?(?:하역|이송|설비)')):
        if match:=next((m for m in re.finditer(pattern,text) if not re.match(NEG,text[m.end():])),None):
            put('transfer',code,match[0],'하역 방식')
    for code,pattern in (('handling',HANDLING),('stack',r'굴뚝|배출구')):
        for match in re.finditer(rf'(?:{pattern})\s*(?:자료(?:의)?\s*|먼지\s*입경\s*|입경\s*|은\s*|는\s*|과\s*)*({PM})',text,re.I):
            if not re.match(NEG,text[match.end():]):
                put(code+'_pm',_pollutant(match[1]),match[0],('하역' if code=='handling' else '굴뚝')+' 입경')
    if shared:=re.search(rf'(?:둘\s*다|같은\s*입경(?:인)?|두\s*자료\s*모두)\s*({PM})',text,re.I):
        if not re.match(NEG,text[shared.end():]):
            for code,label in (('handling','하역'),('stack','굴뚝')):
                put(code+'_pm',_pollutant(shared[1]),shared[0],label+' 입경')
    if len(pending)==1 and pending[0] in ('handling_pm','stack_pm'):
        if standalone:=re.fullmatch(rf'({PM})\s*(?:입니다|이에요|요)?[.!]?',text,re.I):
            put(pending[0],_pollutant(standalone[1]),standalone[0],'확인할 먼지 입경')
    if match:=re.search(r'(?:하역과\s*굴뚝을\s*)?같은\s*평가\s*기간(?:으로\s*맞췄습니다|입니다|이에요|으로\s*비교)',text):
        if not re.match(NEG,text[match.end():]):
            put('same_period',True,match[0],'하역·굴뚝의 평가기간을 일치')
    elif match:=re.search(r'(?:평가\s*)?기간(?:은|이|는)?\s*(?:서로\s*)?다(?:릅|르|르다|른|라)',text):
        put('same_period',False,match[0],'하역·굴뚝의 평가기간 불일치')
    if match:=re.search(r'(?:굴뚝\s*)?농도와\s*유량의\s*(?:온도[· ,]+압력[· ,]+수분[· ,]+산소\s*)?기준이\s*(?:같습니다|같아요|동일합니다)',text):
        if not re.match(NEG,text[match.end():]):
            put('stack_basis',True,match[0],'굴뚝 농도·유량 측정 기준')
    elif match:=re.search(r'(?:굴뚝\s*)?(?:농도와\s*유량.{0,14})?기준(?:이|은|는)\s*(?:서로\s*)?(?:다릅니다|달라요|다릅)',text):
        if not re.search(r'총먼지\s*채취',text[:match.start()]):
            put('stack_basis',False,match[0],'굴뚝 농도·유량 측정 기준 불일치')
    if match:=re.search(r'(?:하역과\s*굴뚝의\s*)?총먼지\s*채취\s*(?:및|와|·)\s*보고\s*기준(?:이|은)?\s*(같습니다|같아요|다릅니다|달라요)',text):
        put('same_total',match[1] in ('같습니다','같아요'),match[0],'하역과 굴뚝 총먼지 채취 기준')
    if match:=WIND_FROM.search(text):
        if not re.match(NEG,text[match.end():]):
            put('wind_from',DIR[match[1]],match[0])
    if match:=RECEPTOR.search(text):
        if not re.match(NEG,text[match.end():]):
            put('receptor_bearing',DIR[match[1]],match[0])

    numeric = {
        'speed': (r'하역\s*(?:지점\s*)?(?:평균\s*)?풍속',r'm/s'),
        'moisture': (r'(?:석탄\s*)?수분(?:\s*함량)?',r'%'),
        'silt': (r'(?:석탄\s*)?미세분\s*함량',r'%'),
        'wind_from': (r'(?:바람이\s*불어오는\s*방위|풍향)',r'도|°'),
        'receptor_bearing': (r'(?:하역장에서\s*)?(?:아파트|주거지)(?:로\s*향하는)?\s*(?:방위|방향)',r'도|°'),
        'receptor_speed': (r'주거지\s*(?:검토\s*시간의\s*)?풍속|(?<!하역\s)풍속',r'm/s'),
    }
    # A mass token must name its source and its evaluation side.
    for side,phase in SIDE.items():
        numeric[f'handling_{side}_mass'] = (rf'(?:{HANDLING})\s*(?:{PM}\s*)?(?:{phase})\s*(?:{PM}\s*|먼지\s*)?(?:배출량|질량)',r'kg|톤|t(?![A-Za-z])')
        numeric[f'handling_{side}_tonnes'] = (rf'(?:{HANDLING})\s*(?:{phase})\s*(?:석탄\s*)?(?:이송량|하역량|작업량)',r'톤|t(?![A-Za-z])')
        numeric[f'stack_{side}_mass'] = (rf'굴뚝\s*(?:{PM}\s*)?(?:{phase})\s*(?:{PM}\s*|먼지\s*)?(?:배출량|질량)',r'kg|톤|t(?![A-Za-z])')
        for key,(label,unit,_,_) in STACK_FIELDS.items():
            numeric[f'{side}_{key}'] = (rf'굴뚝\s*(?:{PM}\s*)?(?:{phase})\s*(?:{PM}\s*|먼지\s*)?{label}',unit)
    for key,(label,unit) in numeric.items():
        if key=='receptor_speed' and intent!='wind' or key=='receptor_speed' and 'speed' in items and '주거지' not in text:
            continue
        for match in re.finditer(rf'(?:{label}){ATTACH}(?P<n>{NUM})\s*(?P<u>{unit})(?![A-Za-z/])',text,re.I):
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if re.match(TAIL,tail):
                raise ValueError(SPECS[key][0]+'에 적용할 단일 값을 알려주세요.')
            value = number_value(match['n'])
            if key.endswith('_mass') and match['u'].lower() in ('톤','t'):
                value *= 1000
            put(key,value,match[0])
            if key.endswith(('_concentration','_flow')):
                put(key+'_unit',normalize_unit(match['u']),match[0],SPECS[key][0]+' 단위')
                oxygen = re.match(r'\s*\(\s*산소\s*보정\s*(전|후)\s*\)',tail)
                if oxygen:
                    put(key+'_oxygen','before' if oxygen[1]=='전' else 'after',match[0]+oxygen[0],SPECS[key][0]+' 산소보정')
    return list(items.values())


def _merge(fields,updates,intent):
    if intent==OPERATION:
        return operation_question.merge(fields,{**updates,'intent':intent})
    if intent==REPLACEMENT:
        proposed = fields.copy()
        if 'region' in updates and fields.get('region') not in (None,updates['region']):
            for key in ('local_NOx','local_SOx','replacement_mwh','replacement_mw','replacement_hours','replacement_meter'):
                proposed.pop(key,None)
        if 'replacement_fuel' in updates and fields.get('replacement_fuel') not in (None,updates['replacement_fuel']):
            for key in ('factor_NOx','factor_SOx','replacement_proxy'):
                proposed.pop(key,None)
        if 'replacement_mwh' in updates and not {'replacement_mw','replacement_hours'} & updates.keys():
            proposed.pop('replacement_mw',None)
            proposed.pop('replacement_hours',None)
        elif {'replacement_mw','replacement_hours'} & updates.keys() and 'replacement_mwh' not in updates:
            proposed.pop('replacement_mwh',None)
        proposed.update(updates,intent=intent)
        if proposed.pop('replacement_recurring',False) and 'replacement_hours' not in updates:
            proposed.pop('replacement_hours',None)
        prior = energy_mwh(fields)
        local_keys = ('local_NOx','local_SOx')
        recheck = set(fields.get('replacement_local_recheck',()))
        if prior is not None and prior!=energy_mwh(proposed):
            recheck.update(key for key in local_keys if key in proposed)
        if proposed.pop('replacement_keep_local',False):
            recheck.clear()
        proposed['replacement_local_recheck'] = [key for key in local_keys if key in recheck and key not in updates and key in proposed]
        if proposed.get('replacement_proxy')=='':
            proposed.pop('replacement_proxy')
        return proposed
    if intent==DISPATCH:
        scope = ('region','dispatch_site','dispatch_unit','dispatch_year')
        kept = fields
        if any(key in updates and key in fields and updates[key]!=fields[key] for key in scope):
            kept = {key:value for key,value in fields.items() if not re.fullmatch(r'dispatch_\d+_\w+_(?:before|after)|dispatch_basis',key)}
            if 'dispatch_site' not in updates and 'region' in updates and fields.get('region') not in (None,updates['region']):
                kept = {key:value for key,value in kept.items() if key not in ('dispatch_site','dispatch_unit')}
            if 'dispatch_site' in updates and fields.get('dispatch_site') not in (None,updates['dispatch_site']):
                kept = {key:value for key,value in kept.items() if key!='dispatch_unit'}
        return {**kept,**updates,'intent':intent}
    if any(key in updates and fields.get(key) not in (None,updates[key]) for key in ('region','facility')):
        keep = ('intent',) if intent==history.INTENT and 'facility' in updates else ('intent','region')
        fields = {key:fields[key] for key in keep if key in fields}
    proposed = {**fields,**updates,'intent':intent}
    if intent==history.INTENT:
        if proposed.pop('history_drop_compare',False):
            proposed.pop('history_compare',None)
            proposed.pop('history_compare_requested',None)
        if proposed.pop('history_drop_rate',False):
            proposed.pop('history_rate',None)
        if proposed.get('history_generation_only'):
            for key in ('history_pollutant','history_rate','history_normalize'):
                proposed.pop(key,None)
        return proposed
    for source in ('handling','stack'):
        field = source+'_pm'
        if field in updates and fields.get(field) not in (None,updates[field]):
            for key in tuple(fields):
                stack_measurement = source=='stack' and (key.startswith(('before_','after_')) or key=='stack_basis')
                if key not in updates and (stack_measurement or key.startswith(source+'_') and key!=field):
                    proposed.pop(key,None)
    if ('stack_basis' not in updates and any(key.startswith(('before_','after_'))
            and re.search(r'concentration|flow',key) and key in fields and updates[key]!=fields[key] for key in updates)):
        proposed.pop('stack_basis',None)
    return proposed


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    western_site = any(re.search(SITE_PATTERNS[site],text) for site in history.WESTERN_FACILITIES)
    public = bool(re.search(HISTORY_REQUEST,text) or re.search(NORMALIZE,text,re.I) and any(re.search(p,text) for p in SITE_PATTERNS.values()))
    historical = (public and (active or western_site or re.search(r'삼척|하동|남제주',text))
                  or western_site and re.search(WESTERN_REQUEST,text))
    dispatch_opening = dispatch_question.matches(text)
    previous_intent = old.get('fields',{}).get('intent') if active else None
    replacement_opening = replacement_question.matches(text) or previous_intent in (DISPATCH,OPERATION) and replacement_question.crosses_boundary(text)
    operation_opening = operation_question.matches(text)
    named_history = historical and (western_site or any(re.search(SITE_PATTERNS[site],text) for site in history.FACILITIES))
    replacement = replacement_opening or previous_intent==REPLACEMENT and not (
        operation_opening or dispatch_opening or maintenance_question.matches(text) or named_history)
    operation = not replacement and (operation_opening or previous_intent==OPERATION and not (
        dispatch_opening or maintenance_question.matches(text) or named_history))
    dispatching = not (replacement or operation) and (dispatch_opening or previous_intent==DISPATCH and not maintenance_question.matches(text))
    if dispatching and not dispatch_opening and (dispatch_question.OTHER_SCOPE.search(text) or historical and
            (western_site or any(re.search(SITE_PATTERNS[site],text) for site in history.FACILITIES))):
        dispatching = False
        if not historical and dispatch_question.OTHER_SCOPE.search(text):
            return None
    planned = maintenance_question.matches(text) or (active and old.get('fields',{}).get('intent')==maintenance.INTENT and not western_site
              and not re.search(r'삼척|하동|남제주',text))
    opening = bool(replacement_opening or operation_opening or dispatch_opening or historical or maintenance_question.matches(text) or
                   (re.search(HANDLING,text) and re.search(STACK,text) and re.search(r'석탄|연료탄',text)))
    if not (opening or active):
        return None
    code,problem = resolve(text,regions)
    place = (next(row['name'] for row in regions if row['code']==code),text) if code and (opening or is_region_reply(text,code,regions)) else None
    if active and not opening and re.search(r'보일러|운행\s*제한|버스\s*교체|육상\s*전력',text):
        return None
    fields = old.get('fields',{}) if active else {}
    intent = (REPLACEMENT if replacement else OPERATION if operation else DISPATCH if dispatching else
              maintenance.INTENT if planned else history.INTENT if historical else _mode(text,fields.get('intent')))
    if intent in (DISPATCH,REPLACEMENT,OPERATION) and fields.get('intent')!=intent:
        fields = {key:fields[key] for key in ('region','dispatch_species') if key in fields}
    if intent==maintenance.INTENT and fields.get('intent')!=intent:
        fields = {}
    elif intent==history.INTENT and fields.get('intent')!=intent:
        fields = {} if fields.get('intent')==maintenance.INTENT else {key:fields[key] for key in ('region','facility') if key in fields}
    pending = (old.get('pending_recheck') or {}).get('keys',()) if active else ()
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=deepcopy(fields),revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            reason = ('정상·저부하·정지·재가동의 굴뚝 배출과 별도의 황사 목측 날짜를 확인합니다.' if intent==OPERATION else
                      '같은 시간대 송전단 전력량으로 석탄 감축과 대체 발전의 배출을 비교합니다.' if intent==REPLACEMENT else
                      '같은 호기와 달의 기준·감발 적용 질량을 비교합니다.' if intent==DISPATCH else
                      '같은 호기·기간의 공표 배출량과 발전량을 확인합니다.' if intent==history.INTENT else
                      '공표 계획과 실제 운전을 분리하고, 호기별 정지·재가동 조건을 확인합니다.' if intent==maintenance.INTENT else
                      '하역·굴뚝의 입경과 평가기간, 기상과 주거지 관측을 구분합니다.')
            state['clarification'] = dict(prompt=prompt,choices=[COMMON_ANSWERS[keys[0]]] if len(keys)==1 and keys[0] in COMMON_ANSWERS else [],
                                         reason=reason)
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(fields=deepcopy(old['fields']),result=old['result'],result_revision=result_revision(old))
        return reply('',tuple(pending),prompt)

    try:
        if problem and (opening or re.search(r'지역|구입니다',text)):
            return hold(str(problem))
        if intent=='wind' and re.search(r'(?:굴뚝|발전소)\s*(?:기준|에서).{0,26}(?:아파트|주거지)',text):
            return hold('현재 방향 선별은 하역장에서 주거지까지의 방위를 사용합니다. 굴뚝 위치가 다르면 굴뚝과 주거지의 방향을 따로 평가해야 합니다.')
        if (intent==history.INTENT and len(HISTORY_PERIOD.findall(text))==1 and 'history_compare' in fields
                and 'history_compare' not in pending and not re.search(r'기준\s*기간|비교\s*기간|한\s*기간만|실적만',text)):
            return hold('기준 기간과 비교 기간 중 어느 쪽을 바꿀까요? “비교 기간 2025년 11월”처럼 알려주세요.')
        items = _read(text,pending,place,intent!=fields.get('intent') or opening and intent not in (history.INTENT,maintenance.INTENT),intent,historical,fields)
        if not items:
            if intent in (DISPATCH,REPLACEMENT,OPERATION) and active and not _policy_signal(text,False,regions):
                prompt = (old.get('clarification') or {}).get('prompt')
                return retain_turn(old,text,'발전 감발 비교 조건은 그대로입니다. '+(prompt or '바꿀 시행 월, 호기, 배출량을 말씀해 주세요.'))
            return None
        updates = {item['key']:item['value'] for item in items}
        proposed = _merge(fields,updates,intent)
        if intent==maintenance.INTENT:
            proposed = maintenance_question.merge(fields,{**updates,'intent':intent})
            if proposed.get('region') and not proposed['region'].endswith('옹진군'):
                raise ValueError('이 정비 사례의 사업장은 인천 옹진군 영흥발전본부입니다. 해당 일정을 검토하는지 확인해 주세요.')
        if intent==history.INTENT and proposed.get('facility') in history.PUBLIC_FACILITIES and 'region' in proposed:
            if not proposed['region'].endswith(history.PUBLIC_FACILITIES[proposed['facility']][1]):
                raise ValueError('입력한 지역과 공개 배출자료의 사업장 소재지가 다릅니다. 지역과 사업장을 확인해 주세요.')
        rule = ('출력 제한 시간과 정지 시간을 구분하세요. 정상·저부하 배출률은 kg/h, 재가동 추가 배출은 kg입니다. 황사일 표시를 배출 감축으로 바꾸지 마세요.' if intent==OPERATION else
                '감발 출력 MW와 전력량 MWh를 구분하고 명시한 대체 비율, 같은 시간대 송전단, 국내 감축 질량, 대체 발전원과 계수만 확인하세요.' if intent==REPLACEMENT else
                '발전소·호기·시행 월·배출 물질과 월별 기준·감발 적용 질량을 대조하세요. 명시한 월 제외를 지키고 출력 감소율에서 질량을 유추하지 마세요.' if intent==DISPATCH else
                '대안·호기·날짜·정지 일수와 재가동 추가배출을 명시한 항목만 대조하세요. 값을 생성하지 마세요.' if intent==maintenance.INTENT else
                '질문에 명시된 발전소·달력 기간·물질·감축률만 대조하세요. 공개 실적 수치를 추정하거나 입력하지 마세요.' if intent==history.INTENT else
                '하역과 굴뚝을 분리하고 먼지 입경과 전후 단위를 확인하세요. 풍향은 불어오는 방위와 주거지로 향하는 방위를 나누세요.')
        confirmed = select(text,items,rule,
                           config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 문장의 입력을 AI가 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문과 단위가 일치')
                       for row in confirmed])
    if intent==history.INTENT:
        keys,prompt = result['document']['history_pending']
        return reply(result['summary'],tuple(keys),prompt)
    if intent==maintenance.INTENT:
        keys,prompt = result['document']['maintenance_pending']
        return reply(result['summary'],tuple(keys),prompt)
    if intent==DISPATCH:
        keys,prompt = result['document']['dispatch_pending']
        return reply(result['summary'],tuple(keys),prompt)
    if intent==REPLACEMENT:
        keys,prompt = result['document']['replacement_pending']
        return reply(result['summary'],tuple(keys),prompt)
    if intent==OPERATION:
        keys,prompt = result['document']['operation_pending']
        return reply(result['summary'],tuple(keys),prompt)
    return reply(result['summary'],*missing(proposed,result['document']['rows']))
