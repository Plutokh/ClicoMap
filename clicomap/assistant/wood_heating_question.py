"""Ground household heating alternatives without converting stove counts into fuel use."""

from copy import deepcopy
import re

from clicomap.planning.wood_heating import (
    FACTORS, FIELDS, INDOOR, K2DE, KIND, NAMES, PELLET_MIN_LHV, WOOD_MOISTURE_CEILINGS,
    uses_pellet_model_efficiency, validate_number, wood_lhv_from_moisture,
)
from clicomap.reporting.wood_heating import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
NUM = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
MASS = r'kg|㎏|톤|t'
LHV = r'MJ\s*/\s*kg|MJ/㎏'
PM = r'(?:PM\s*2\.5|초미세먼지)'
VOL = r'(?:m³|m3|㎥)'
CONC = r'(?:µg|μg|ug|㎍)\s*/\s*'+VOL
SOURCE = r'(?:µg|μg|ug|㎍)\s*/\s*(?:h|시간)'
HOURS = r'시간|h'
RATE = r'회\s*/\s*시간|1\s*/\s*h|h⁻¹|h-1|/h'
PELLET = re.compile(r'(?:목재\s*)?펠릿\s*(?:보일러|난방)')
ELECTRIC = re.compile(r'전기\s*(?:난방기?|저항\s*(?:난방기?|히터)|히터|온풍기)')
WOOD = re.compile(r'(?:장작|화목)\s*난로')
DIVERGE = re.compile(r'새\s*(?:대화|질문)|처음부터|다른\s*정책')
INDOOR_TOPIC = re.compile(r'집\s*안\s*노출|실내\s*(?:노출|PM\s*2\.5\s*(?:농도|감소)|농도)')
VILLAGE = re.compile(r'마을\s*(?:전체|의)\s*배출|동네\s*전체\s*배출')
NIGHT = re.compile(r'(?:야간|밤|22시).{0,15}(?:농도|PM\s*2\.5|초미세먼지)|(?:PM\s*2\.5|초미세먼지).{0,12}(?:야간|밤)')
COST = re.compile(r'연료비|난방\s*변동비|설치비|사업비|비용(?:도|만|을|은)')
MASS_TOPIC = re.compile(r'저감량|배출량|굴뚝\s*배출|마을\s*전체\s*배출')
RETAIN = re.compile(r'(?:기존|장작|추운\s*날|한파).{0,24}(?:계속\s*쓰|계속\s*공급|보조\s*(?:난방|사용)|병행|남겨|유지)')
FULL = re.compile(r'기존\s*(?:장작)?\s*난로(?:를|는)?\s*(?:완전히\s*)?(?:끄|철거|안\s*쓰)|완전\s*전환')
WIRING = re.compile(r'(?:전기\s*)?배선\s*증설비')
OBS = re.compile(r'빛가람동.{0,36}관측|관측.{0,24}빛가람동')
REFERENCE = re.compile(r'국내\s*(?:장작.{0,9}펠릿\s*)?(?:배출\s*)?실험\s*(?:의|계수|배출계수|값|자료)*(?:을|를)?\s*(?:적용|사용|써)')
LHV_REF = re.compile(r'(?:주거용\s*)?(?:목재)?\s*펠릿\s*(?:공개\s*)?(?:순발열량\s*)?(?:품질\s*)?하한(?:을|를)?\s*(?:적용|사용|써)')
PELLET_MODEL_REF = re.compile(r'\bK\s*[-–]?\s*2DE\s*(?:산림청\s*)?(?:등록\s*)?(?:참고값|보급가|보급가격|자료)?\s*(?:은|는|을|를|로)?\s*(적용|사용|써|해제|제외|빼)',re.I)
WOOD_MOISTURE_REF = re.compile(r'(?:장작|화목)\s*(?:KS\s*)?(A[12])\s*(?:등급\s*)?(?:습량\s*)?함수율\s*상한(?:을|으로)?\s*(?:적용(?!하지)|사용(?!하지)|써)',re.I)
JOINT_REF = re.compile(r'국내\s*(?:실험\s*)?(?:공동\s*물질|(?:다른|기타)\s*물질)\s*(?:공개\s*)?(?:참고\s*)?(?:배출\s*)?계수(?:를|로)?\s*(적용|사용|써|해제|제외|빼)')
RESISTANCE = re.compile(r'전기\s*저항\s*(?:난방기?|히터)(?:로|입니다|를|을|$)')

FORMS = {
    'stoves':(r'(?:기존\s*)?(?:장작|화목)\s*난로(?:\s*수)?','대'),
    'households':(r'(?:동일\s*조건\s*적용\s*)?전환\s*(?:대상\s*)?(?:가구(?:\s*수)?\s*)?', '가구'),
    'wood_kg':(r'(?:가구당\s*)?(?:기준\s*)?(?:장작|화목)\s*(?:실제\s*)?(?:사용량|사용|소비량|투입량|연간|연)', MASS),
    'base_hours':(r'(?:가구당\s*)?(?:기준\s*)?장작(?:난로)?\s*(?:연간\s*)?가동시간',HOURS),
    'feed':(r'(?:기준\s*)?장작\s*시간당\s*투입량',r'kg\s*/\s*(?:h|시간)'),
    'wood_lhv':(r'장작(?:\s*사용\s*상태의)?\s*순발열량',LHV),
    'wood_moisture_wet':(r'(?:장작|화목)(?:의)?\s*(?:습량(?:\s*기준)?|습중량\s*기준)\s*(?:함수율|수분(?:함량)?)','%'),
    'wood_eta':(r'(?:장작|화목)\s*난로\s*(?:순발열량\s*기준\s*)?효율','%'),
    'pellet_lhv':(r'펠릿(?:\s*수령\s*상태의)?\s*순발열량',LHV),
    'pellet_eta':(r'펠릿\s*보일러\s*(?:순발열량\s*기준\s*)?효율','%'),
    'pellet_hhv':(r'펠릿(?:\s*수령\s*상태의)?\s*(?:총|고위)발열량',LHV),
    'electric_cop':(r'(?:전기\s*난방(?:기)?\s*)?(?:유효\s*)?COP',''),
    'retained_kg':(r'(?:가구당\s*)?(?:추운\s*날|한파)\s*(?:남기는|병행|보조)\s*장작(?:량)?',MASS),
    'retained_pct':(r'장작으로\s*(?:계속\s*)?공급할\s*(?:유효)?열\s*(?:비율)?|유효\s*난방열\s*중\s*장작\s*비율','%'),
    'cold_days':(r'장작\s*보조\s*(?:사용\s*)?일수|추운\s*날', '일'),
    'cold_hours':(r'추운\s*날\s*하루\s*(?:장작\s*)?가동시간|하루\s*장작\s*가동시간',r'시간(?:/일)?|h(?:/일)?'),
    'cold_feed':(r'추운\s*날\s*(?:장작\s*)?시간당\s*(?:장작\s*)?투입량',r'kg\s*/\s*(?:시간|h)'),
    'wood_factor':(rf'(?:장작|화목)\s*난로\s*{PM}\s*(?:배출\s*)?계수',r'g\s*/\s*kg'),
    'pellet_factor':(rf'펠릿\s*보일러\s*{PM}\s*(?:배출\s*)?계수',r'g\s*/\s*kg'),
    'grid_factor':(rf'(?:소비단\s*전력|전력\s*소비단)\s*{PM}\s*(?:배출\s*)?계수',r'g\s*/\s*kWh|kg\s*/\s*MWh'),
    'pellet_aux':(r'(?:가구당\s*)?펠릿\s*(?:보일러\s*)?보조전력','kWh'),
    'wood_price':(r'장작\s*단가',r'원\s*/\s*kg'), 'pellet_price':(r'펠릿\s*단가',r'원\s*/\s*kg'),
    'electric_price':(r'(?:추가\s*)?(?:전력|전기)\s*(?:유효\s*)?단가',r'원\s*/\s*kWh'),
    'pellet_capex':(r'(?:가구당\s*)?펠릿\s*보일러\s*설치비','원'),
    'electric_capex':(r'(?:가구당\s*)?전기\s*난방기?\s*(?:본체\s*)?설치비','원'),
    'wiring':(r'(?:가구당\s*)?(?:별도\s*)?(?:전기\s*)?배선\s*증설비','원'),
    'volume':(r'실내\s*체적',VOL), 'indoor_hours':(r'(?:동일한\s*)?실내\s*비교\s*시간',HOURS),
    'initial':(rf'(?:공통\s*)?초기\s*실내\s*{PM}',CONC), 'outside':(rf'공통\s*외기\s*{PM}',CONC),
    'air':(r'(?:공통\s*)?환기율',RATE), 'penetration':(r'(?:공통\s*)?(?:외기\s*)?입자\s*통과율','%'),
    'deposition':(r'(?:공통\s*)?(?:입자\s*)?침착률',RATE),
    'source_before':(rf'(?:기준|교체\s*전)\s*실내\s*{PM}\s*발생률',SOURCE),
    'source_after':(rf'(?:대안|교체\s*후)\s*실내\s*{PM}\s*발생률',SOURCE),
}


def _extract(text, prior, place, place_quote):
    items={}

    def add(key,value,quote,label=None):
        if key in items and items[key]['value']!=value:
            raise ValueError((label or FIELDS[key][0])+'에 적용할 최종 값을 하나만 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote.strip(),label=label or FIELDS[key][0])

    if place:
        add('place',place,place_quote)
    for key,(label,unit) in FORMS.items():
        num = MONEY_NUM if unit.startswith('원') else NUM
        for m in re.finditer(rf'(?:{label}){SEP}({num})\s*({unit})(?![A-Za-z0-9]|\.\d)',text,re.I):
            quote, amount, suffix = m[0], m[1], m[2]
            tail = text[m.end():]
            if (key in ('wood_kg','retained_kg','base_hours') and re.match(r'\s*/',tail)
                    or key=='base_hours' and re.search(r'하루\s*$',text[:m.start()])
                    or key=='feed' and re.search(r'추운\s*날\s*$',text[:m.start()])):
                continue
            if correction := re.match(rf'\s*에서\s*({num})\s*({unit})(?:으)?로',tail,re.I):
                amount, suffix = correction.groups()
                quote += correction[0]
            elif re.match(r'\s*(?:~|–|에서\s*\d|또는|이상|이하|말고)',tail):
                raise ValueError(FIELDS[key][0]+'에 적용할 최종 값을 하나만 알려주세요.')
            value = number_value(amount)*(1000 if suffix in ('톤','t','T') else 1)
            validate_number(key,value)
            add(key,value,quote)
    if m := REFERENCE.search(text):
        add('experiment',True,m[0],'국내 장작난로·펠릿 보일러 1차 PM2.5 실험계수 선택')
    if m := LHV_REF.search(text):
        add('pellet_lhv_ref',True,m[0],'주거용 펠릿의 품질 하한 선택')
    if m := WOOD_MOISTURE_REF.search(text):
        add('wood_grade',m[1].upper(),m[0],'장작 KS 등급별 습량 함수율 상한 선택')
    if m := PELLET_MODEL_REF.search(text):
        negated = re.match(r'\s*(?:하지|하지는|않)',text[m.end():])
        add('pellet_model_ref',m[1] in ('적용','사용','써') and not negated,
            m[0]+(negated[0] if negated else ''),'산림청 K-2DE 등록 기준 선택')
    if m := JOINT_REF.search(text):
        negated = re.match(r'\s*하지',text[m.end():])
        add('joint_experiment',m[1] in ('적용','사용','써') and not negated,
            m[0]+(negated[0] if negated else ''),'국내 난방기기 시험의 물질별 굴뚝 대용계수 선택')
    if m := RESISTANCE.search(text):
        add('resistance',True,m[0],'실내 전기저항 난방')
    if m := FULL.search(text) or RETAIN.search(text):
        add('retain',FULL.search(text) is None,m[0],'추운 날 장작 병행 여부')
    elif items.keys() & {'retained_pct','retained_kg','cold_hours','cold_feed','cold_days'}:
        row = next(items[k] for k in ('retained_pct','retained_kg','cold_hours','cold_feed','cold_days') if k in items)
        add('retain',True,row['quote'],'추운 날 장작 병행 여부')
    if m := WIRING.search(text):
        exclude = re.match(r'\s*(?:는|를|은|을)?\s*(?:제외|빼)',text[m.end():])
        add('include_wiring',not bool(exclude),m[0],'배선 증설비 포함 여부')
    if m := VILLAGE.search(text):
        add('want_village',True,m[0],'전환 가구의 마을 집계 요청')
    if m := NIGHT.search(text):
        add('want_night',True,m[0],'야간 관측 또는 야간 농도 요청')
    if m := OBS.search(text):
        if not re.search(r'2024\s*(?:년\s*12\s*월|[-.]12\b)',text):
            raise ValueError('현재 연결된 빛가람동의 시간별 자료는 2024년 12월입니다. 그 관측을 볼지 알려주세요.')
        add('observations',True,text,'빛가람동 2024년 12월 야간 관측 조회')
    if m := re.search(r'실내\s*(?:비교\s*)?(?:대안|조건)(?:은|을|:)?\s*(펠릿|전기)',text):
        add('indoor_alt','pellet' if m[1]=='펠릿' else 'electric',m[0],'실내 비교 대안')
    if m := INDOOR_TOPIC.search(text):
        add('focus','indoor',m[0],'실내 노출 비교')
    elif 'indoor_alt' in items:
        add('focus','indoor',items['indoor_alt']['quote'],'실내 노출 비교')
    elif 'observations' in items:
        add('focus','night',items['observations']['quote'],'별도 야간 관측 조회')
    elif m := RETAIN.search(text):
        add('focus','retained',m[0],'추운 날 장작 병행 비교')
    elif m := COST.search(text) or WIRING.search(text):
        add('focus','cost',m[0],'난방비 또는 사업비 비교')
    elif m := MASS_TOPIC.search(text):
        add('focus','mass',m[0],'직접 배출량 비교')
    if not prior.get('alternatives'):
        for alt,pattern in (('pellet',PELLET),('electric',ELECTRIC)):
            if m := pattern.search(text):
                add('use_'+alt,True,m[0],NAMES[alt]+' 비교 대안')
    return list(items.values())


def _merge(prior, rows):
    updates={r['key']:r['value'] for r in rows}
    fields=deepcopy(prior)
    if 'place' in fields and updates.get('place',fields['place'])!=fields['place']:
        fields={k:v for k,v in fields.items() if k in ('alternatives','focus','retain','want_night','want_village','include_wiring')}
    if 'indoor_alt' in updates and updates['indoor_alt']!=fields.get('indoor_alt'):
        fields.pop('source_after',None)
    for alt in NAMES:
        if updates.pop('use_'+alt,False):
            fields.setdefault('alternatives',[]).append(alt)
    fields.setdefault('alternatives',list(NAMES))
    if 'wood_moisture_wet' in updates:
        updates.pop('wood_grade',None)
        fields.pop('wood_grade',None)
        fields.pop('wood_moisture_wet_ref',None)
    elif updates.get('wood_grade') and ('wood_moisture_wet' not in fields or fields.get('wood_moisture_wet_ref')):
        updates['wood_moisture_wet']=WOOD_MOISTURE_CEILINGS[updates['wood_grade']]
        fields['wood_moisture_wet_ref']=True
    elif updates.get('wood_grade'):
        updates.pop('wood_grade')
    if 'wood_lhv' in updates:
        fields.pop('wood_lhv_ref',None)
    elif 'wood_moisture_wet' in updates and ('wood_lhv' not in fields or fields.get('wood_lhv_ref')):
        fields['wood_lhv']=wood_lhv_from_moisture(updates['wood_moisture_wet'])
        fields['wood_lhv_ref']=True
    if updates.get('pellet_model_ref'):
        if 'pellet' not in fields['alternatives']:
            raise ValueError('K-2DE는 펠릿 보일러 대안에서 적용합니다. 비교 대안을 확인해 주세요.')
        if 'pellet_capex' not in updates and 'pellet_capex' not in fields:
            fields['pellet_capex']=K2DE['deployment_price_krw']
            fields['pellet_capex_ref']=True
    if 'pellet_capex' in updates:
        fields.pop('pellet_capex_ref',None)
    if updates.get('pellet_model_ref') is False and fields.pop('pellet_capex_ref',False):
        fields.pop('pellet_capex',None)
    if updates.get('experiment'):
        if updates.keys() & FACTORS.keys():
            raise ValueError('국내 실험 대용과 직접 입력한 배출계수 중 하나를 선택해 주세요.')
        for key,value in FACTORS.items():
            fields.update({key:value,key+'_ref':True})
    for key in FACTORS:
        if key in updates:
            fields.pop(key+'_ref',None)
    if updates.get('pellet_lhv_ref'):
        if 'pellet_lhv' in updates:
            raise ValueError('펠릿 순발열량에 품질 하한과 직접 입력 중 하나를 선택해 주세요.')
        fields['pellet_lhv']=PELLET_MIN_LHV
    elif 'pellet_lhv' in updates:
        fields.pop('pellet_lhv_ref',None)
    if updates.get('resistance') and 'electric_cop' not in updates:
        fields['electric_cop']=1.
    elif 'electric_cop' in updates:
        if updates.get('resistance') and updates['electric_cop']!=1:
            raise ValueError('전기저항 난방과 별도 COP 조건 중 어느 대안을 적용할지 알려주세요.')
        fields.pop('resistance',None)
    if 'wood_kg' in updates and updates.keys() & {'base_hours','feed'}:
        raise ValueError('기준 장작량은 실제 사용량 또는 가동시간과 투입량 중 하나의 방법으로 알려주세요.')
    if 'wood_kg' in updates:
        for key in ('base_hours','feed'):
            fields.pop(key,None)
    elif updates.keys() & {'base_hours','feed'}:
        fields.pop('wood_kg',None)
    forms = ({'retained_pct'},{'retained_kg'},{'cold_days','cold_hours','cold_feed'})
    chosen = [keys for keys in forms if keys & updates.keys()]
    if len(chosen)>1:
        raise ValueError('추운 날 장작 사용량은 가구당 kg, 유효열 비율 또는 일수·가동시간·투입량 중 하나로 정해 주세요.')
    if chosen:
        for key in set.union(*forms)-chosen[0]:
            fields.pop(key,None)
    if updates.get('observations') and updates.get('place',fields.get('place'))!='전라남도 나주시':
        raise ValueError('빛가람동 관측은 전라남도 나주시 측정소 자료입니다. 대상 지역을 확인해 주세요.')
    fields.update(updates)
    return fields


def _prompt(fields,work):
    focus=fields.get('focus','cost')
    if focus=='night' and fields.get('observations'):
        return None
    if focus=='indoor' and not work['indoor']:
        if not fields.get('indoor_alt'):
            return '실내 비교 대안을 펠릿 보일러와 전기 난방 중 하나로 정해 주세요. 마을 배출량 계산과는 다른 입력을 사용합니다.'
        pending = [key for key in INDOOR if key not in fields]
        labels = ' · '.join(FIELDS[key][0] for key in pending[:4])
        return f'같은 주택과 시간대의 실내 계산에 {labels}을(를) 알려주세요. 외기·환기 조건은 두 안에 공통 적용합니다.'
    if fields.get('include_wiring') and ('wiring' not in fields or 'electric_capex' not in fields):
        return '전기 배선 증설비를 포함하겠습니다. 같은 가구의 전기 난방기 설치비와 견적에서 별도인 전기 배선 증설비를 알려주세요.'
    if work['wood'] is None:
        advice = '난로 수로는 연료 사용량이 정해지지 않습니다. 가구당 같은 동절기의 장작 사용량(kg)이나 기준 장작 가동시간과 장작 시간당 투입량(kg/시간)을 알려주세요.'
        if fields.get('want_night') and fields.get('place')=='전라남도 나주시':
            advice += ' 야간 관측은 ‘빛가람동 2024년 12월 야간 관측’을 요청하면 볼 수 있습니다.'
        return advice
    if fields.get('retain') and work['retained'] is None:
        return '추운 날 남기는 가구당 장작량(kg), 장작으로 계속 공급할 유효열 비율, 또는 장작 보조 사용 일수·추운 날 하루 가동시간·시간당 투입량을 알려주세요.'
    if fields.get('want_village') and 'households' not in fields:
        return '마을 참여 가구의 배출량을 합산하려면 같은 평균 조건을 적용할 실제 전환 가구 수를 알려주세요.'
    if focus!='cost' and ('wood_factor' not in fields or 'pellet' in fields['alternatives'] and 'pellet_factor' not in fields):
        return '장작난로와 펠릿 보일러의 PM2.5 배출계수를 g/kg으로 알려주세요. ‘국내 실험계수 적용’으로 시험 장비의 공개값을 대용할 수 있습니다.'
    if focus!='cost' and work['arms'] and all(r['site'] is not None for r in work['arms'].values()):
        return None
    if work['heat'] is None:
        if 'wood_lhv' not in fields:
            return ('동일한 난방열을 비교하려면 장작 사용 상태의 순발열량(MJ/kg)과 순발열량 기준 난로 효율(%)이 필요합니다. '
                    '발열량 대신 ‘장작 습량 기준 함수율 20%’처럼 알려주시면 공개 산식으로 추정합니다. '
                    '등급을 확인했다면 ‘장작 A1 함수율 상한 적용’도 가능합니다.')
        return '동일한 난방열을 비교하려면 장작난로의 순발열량 기준 효율(%)을 알려주세요.'
    if 'pellet' in fields['alternatives']:
        if uses_pellet_model_efficiency(fields) and 'pellet_hhv' not in fields:
            return 'K-2DE의 등록 효율 84.2%는 총발열량 기준입니다. 사용할 펠릿의 수령 상태 총발열량(MJ/kg)을 알려주세요.'
        if not uses_pellet_model_efficiency(fields) and not {'pellet_lhv','pellet_eta'}<=fields.keys():
            return '펠릿 수령 상태의 순발열량과 순발열량 기준 보일러 효율을 알려주세요. ‘주거용 펠릿 품질 하한 적용’으로 순발열량 하한을 사용할 수 있습니다.'
    if focus=='cost':
        if 'electric' in fields['alternatives'] and 'electric_cop' not in fields:
            return '전기 난방의 유효 COP를 알려주세요. 실내 전기저항 난방기를 쓴다면 그 종류를 확인해 주세요.'
        if any(r['savings'] is None for r in work['arms'].values()):
            return '같은 기간의 장작·펠릿 단가, 추가 전력 유효단가와 펠릿 보일러 보조전력을 알려주세요. 해당 대안에 필요한 값만 입력하면 됩니다.'
    return None


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    active=old.get('route')==KIND and not DIVERGE.search(text)
    if not (active or WOOD.search(text) and (PELLET.search(text) or ELECTRIC.search(text))):
        return None
    prior=deepcopy(old['fields']) if active else {}
    state=deepcopy(old)
    code,issue=resolve(text,regions)
    place=next((row['name'] for row in regions if row['code']==code),None)
    if place and active and not (is_region_reply(text,code,regions) or WOOD.search(text) or re.search(r'지역|대상|시로\s*바꿔',text)):
        place=None
    quote=place.split()[-1] if place and place.split()[-1] in text else text
    try:
        ideas=_extract(text,prior,place,quote)
        if active and (mass_reply := re.fullmatch(rf'({NUM})\s*({MASS})\s*(?:요|이요|입니다|으로|로)?[.!]?',text,re.I)):
            prompt=(old.get('clarification') or {}).get('prompt','')
            key = ('retained_kg' if prompt.startswith('추운 날 남기는') else 'wood_kg' if '가구당 같은 동절기의 장작 사용량' in prompt else None)
            if not key:
                raise ValueError('그 장작량은 기준 가구당 사용량인가요, 추운 날에 남겨 쓰는 양인가요?')
            value=number_value(mass_reply[1])*(1000 if mass_reply[2].lower() in ('톤','t') else 1)
            validate_number(key,value)
            ideas.append(dict(key=key,value=value,quote=mass_reply[0],label=FIELDS[key][0]))
        if not ideas and not issue:
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        changes=_merge(prior,ideas)
        selected=select(text,ideas,'명시된 장작·펠릿·전력 대안과 물리·비용 단위, 이용자가 선택한 대용값 및 실내·실외 범위를 대조해 주세요.',config) if config else []
        question=((((old.get('question') or '')+'\n추가 조건: ') if active else '')+text)[-4000:]
        result=build(changes,question)
    except (ValueError,ProviderError) as exc:
        message=str(exc) if isinstance(exc,ValueError) else 'AI에서 이번 조건을 확인하지 못했습니다. 적용할 입력을 다시 알려주세요.'
        revision=result_revision(state) if state.get('result') else None
        state.update(route=KIND,fields=prior,revision=old['revision']+1,result_revision=revision,view_request='대화',
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=message)],
                     clarification=dict(prompt=message,choices=[],reason='같은 기간과 난방 조건을 재확인합니다.'))
        interpreter='llm_rejected' if isinstance(exc,ProviderError) else 'local'
        state['interpreter']=interpreter
        state['extraction']=dict(message=text,interpreter=interpreter,read_only=True,applied_fields={})
        if isinstance(exc,ProviderError):
            state['extraction']['failure_code']=exc.code
        return state
    archive_result(state)
    interpreter='compatible_llm' if selected else 'local'
    updates={row['key']:row['value'] for row in ideas}
    state.update(route=KIND,fields=changes,revision=old['revision']+1,question=question,result=result,interpreter=interpreter,
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    for key in ('view_request','pending_recheck'):
        state.pop(key,None)
    state['extraction']=dict(message=text,interpreter=interpreter,applied_fields=updates,**(
        {'ai_updates':updates,'proposals':[dict(key=r['label'],value=r['value'],quote=r['quote'],status='accepted',reason='원문과 단위 확인') for r in selected]}
        if selected else {'local_updates':updates}))
    prompt=_prompt(changes,result['document']['work'])
    state['clarification']=dict(prompt=prompt,choices=[],reason='대안과 같은 난방열 및 자료의 범위를 확인합니다.') if prompt else None
    state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt)))))
    return state
