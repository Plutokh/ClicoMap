"""Anchor terminal-equipment inputs to explicit quantities, units and inventory boundaries."""

from copy import deepcopy
import re

from clicomap.planning.cargo_equipment import INTEGERS, MASS_FIELDS, SPECS, SPECIES, WORKLOAD_INPUTS, missing
from clicomap.reporting.cargo_equipment import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_draft import covers_packet
from .source_selection import select


YARD = r'(?:야드\s*트랙터|터미널\s*트랙터|\bY/?T\b)'
FORK = r'지게차'
GRANT = r'보조금|지원금|전환\s*지원\s*사업|공고.{0,12}국비|국비.{0,15}항만공사'
SPEC = r'NOx|PM\s*2\.5|PM\s*10|CO[₂2]?|VOC'
SPEC_EDIT = re.compile(rf'(?P<old>{SPEC})\s*(?:(?:은|는|이|가|을|를)\s*)?'
                       rf'(?:말고|대신(?:에)?|제외하고|아니라)\s*(?P<new>{SPEC})',re.I)
PORT = r'항만|부두|군산시|부산항'
YEARS = {'2025':'2025년 공고','2026':'2026년 공고'}
CHOICES = {
    'scale_with_cargo':(('proportional','대상 지게차 연료·충전량이 하역량에 비례한다고 가정'),),
    'closed_fuel_book':(('matched','같은 기간·장비의 연료 원장이며 반출입이나 타 장비 주유 없음'),),
    'load_proxy':(('epa','EPA 경유 지게차 부하율 적용'),),
    'daily_proxy':(('8K','롱비치 8K 전기 지게차 참고값 적용'),('36K','롱비치 정격 유지 36K 전기 지게차 참고값 적용')),
}
ENERGY_UNITS = {'kwh':1,'mwh':1_000,'gwh':1_000_000}
ENERGY = r'(?:kWh|MWh|GWh)(?![A-Za-z])'
AFTER_CHARGE = (r'(?:하역(?:량|\s*물량)?\s*)?(?:감소\s*후|줄어든\s*뒤|변경\s*후)\s*(?:대상\s*)?지게차\s*'
                r'(?:연간\s*)?(?:충전기\s*(?:입력\s*)?계량(?:값|량)?|계량된\s*충전량)')
ACTIVITY_CUT = re.compile(rf'(?:야간\s*)?(?:하역(?:\s*물량|량)|작업\s*물량)(?:이|은|을)?\s*(?P<num>{NUM})\s*%\s*(?:줄|감소)')
PAIRED_CUTS = re.compile(rf'(?:지게차\s*)?(?:경유\s*)?연료(?:\s*사용량)?{ATTACH}(?P<fuel>{NUM})\s*%\s*[,·]\s*'
                         rf'(?:지게차\s*)?충전량{ATTACH}(?P<charge>{NUM})\s*%\s*(?:만\s*)?(?:줄어|줄여|감소)')
REJECT_INPUT = re.compile(r'\s*(?:인가요|인지|일까요|아니고|아닙니다|지\s*않)')
UNIT = {'대':r'대(?!당)','원':r'원(?!\s*/)', 'L/년':r'(?:L|ℓ|리터)\s*/\s*년',
        'g/L':r'g\s*/\s*(?:L|ℓ|리터)(?![A-Za-z])','시간/년':r'(?:시간|h)\s*/\s*년',
        'kW':r'kW(?!h|\s*/)', '%':r'%|퍼센트','g/kWh축':r'g\s*/\s*kWh\s*축',
        'g/시간':r'g\s*/\s*(?:시간|h)(?![A-Za-z])','kWh/년':rf'{ENERGY}\s*/\s*년',
        '대·일/년':r'대\s*[·⋅-]\s*일\s*/\s*년','원/kWh':r'원\s*/\s*kWh',
        'g/kWh':r'(?:g\s*/\s*kWh|kg\s*/\s*MWh)(?!\s*축|[A-Za-z])','톤/년':r'(?:톤|t)\s*/\s*년',
        'kg/년':r'kg\s*/\s*년','L':r'(?:L|ℓ|리터)(?![A-Za-z/]|\s*/)', '년':r'년'}
ALIASES = {
    'fork_count':r'(?<!전기\s)지게차(?:\s*보유)?',
    'yard_count':YARD+r'(?:\s*보유)?',
    'budget':r'(?:첫해|첫\s*해|1년차)\s*(?:합계\s*)?공공\s*예산',
    'fork_fuel':r'(?:대상|전동화할|전환할)\s*지게차\s*연간\s*(?:경유|연료)(?:\s*합계)?',
    'fork_fuel_factor':rf'지게차\s*(?:(?:{SPEC})\s*)?(?:연료\s*)?(?:배출\s*)?계수',
    'fork_shaft_factor':rf'지게차\s*(?:(?:{SPEC})\s*)?(?:축일\s*)?(?:배출\s*)?계수',
    'idle_factor':rf'(?:야드)?\s*트랙터\s*공회전\s*(?:(?:{SPEC})\s*)?(?:배출\s*)?계수',
    'grid':rf'소비단\s*전력\s*(?:(?:{SPEC})\s*)?(?:배출\s*)?계수',
    'charger_after':AFTER_CHARGE,
    'tariff':r'(?:전력량\s*(?:요금\s*)?(?:단가|요금)|전기\s*(?:료|요금|단가)|충전\s*단가)',
    'fuel_cut':r'(?:하역\s*감소\s*시\s*)?(?:지게차\s*)?(?:경유\s*)?연료\s*(?:사용량\s*)?감소율',
    'charge_cut':r'(?:하역\s*감소\s*시\s*)?(?:지게차\s*)?충전\s*(?:량|전력량)\s*감소율',
    'terminal_base':rf'같은\s*물동량의\s*부두\s*기준\s*(?:(?:{SPEC})\s*)?직접\s*배출',
    'grant_qty':rf'(?:국산\s*)?전기\s*{YARD}(?:\s*도입)?',
    'grant_unit':(rf'(?:(?:(?:국산\s*)?전기\s*{YARD}|장비)\s*)?'
                  r'(?:대당\s*(?:장비\s*)?(?:도입비|가격|견적|단가)|(?:도입비|가격|견적)(?:이|가|는|은)?\s*대당)'),
    'charger_cost':r'(?:민간\s*)?충전설비(?:\s*설치)?\s*(?:총\s*)?비용',
}
RESET = re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*(?:부두|터미널|항만)')
OUTSIDE = re.compile(r'육상\s*(?:전력|전원)|보일러|발전소|내일.{0,13}농도')


def _items(text,mode,pending):
    entries = {}

    def add(key,value,quote,label=None):
        if key in entries and entries[key]['value']!=value:
            raise ValueError(entries[key]['label']+'에 적용할 값을 하나로 알려주세요.')
        entries[key] = dict(key=key,value=value,quote=quote,label=label or SPECS[key][0])

    def number_value_for(key,match):
        value = number_value(match['num'])
        if key in ('charger_kwh','charger_after'):
            value *= ENERGY_UNITS[match['unit'].split('/')[0].strip().lower()]
        return int(value) if key in INTEGERS and value.is_integer() else value

    after_spans = []
    for key,(name,unit,_) in SPECS.items():
        if key=='grant_year' and mode!='grant' or mode=='grant' and not key.startswith('grant_') and key!='charger_cost':
            continue
        label = ALIASES.get(key,re.escape(name).replace(r'\ ',r'\s*'))
        if key=='grant_year':
            label = r'(?:공고\s*연도\s*)?'
        number = MONEY_NUM if unit.startswith('원') else NUM
        period = r'(?P<annual>연(?:간)?\s*)?' if key=='charger_after' else ''
        unit_pattern = rf'{ENERGY}(?:\s*/\s*년)?' if key=='charger_after' else UNIT[unit]
        for match in re.finditer(rf'(?:{label}){ATTACH}{period}(?P<num>{number})\s*(?P<unit>{unit_pattern})',text,re.I):
            tail = text[match.end():]
            if re.match(NEG,tail) or REJECT_INPUT.match(tail):
                continue
            if key=='charger_after':
                if not (match['annual'] or '연간' in match[0] or '/' in match['unit']):
                    raise ValueError('감소 후 충전기 계량값의 집계가 연간인지 확인해 주세요. 연간 값은 kWh/년 또는 MWh/년으로 입력할 수 있습니다.')
                after_spans.append(match.span())
            if key=='charger_kwh' and any(first<=match.start()<last for first,last in after_spans):
                continue
            if re.match(TAIL,tail):
                raise ValueError(name+'을 단일 값으로 알려주세요.')
            add(key,number_value_for(key,match),match[0])
    if len(pending)==1 and (key:=pending[0]) in SPECS and key not in entries:
        _,unit,_ = SPECS[key]
        number = MONEY_NUM if unit.startswith('원') else NUM
        if match:=re.fullmatch(rf'(?P<num>{number})\s*(?P<unit>{UNIT[unit]})\s*(?:입니다|이에요|예요|이요|요|로|으로)?[.?!]?',text,re.I):
            add(key,number_value_for(key,match),match[0])
    if mode=='workload':
        for match in ACTIVITY_CUT.finditer(text):
            if not REJECT_INPUT.match(text[match.end():]):
                add('work_cut',number_value(match['num']),match[0])
        if (response:=PAIRED_CUTS.search(text)) and not REJECT_INPUT.match(text[response.end():]):
            add('fuel_cut',number_value(response['fuel']),response[0])
            add('charge_cut',number_value(response['charge']),response[0])
    if match:=re.search(r'(?:NOx|PM\s*2\.5|PM\s*10|CO[₂2]?|VOC)(?:\s*(?:기준|만|부터|배출계수|계수))?',text,re.I):
        correction = SPEC_EDIT.search(text)
        source = text if correction is None else text[:correction.start()]+correction['new']+text[correction.end():]
        matches = re.findall(SPEC,source,re.I)
        names = {'NOX':'NOx','CO2':'CO₂'}
        normalized = {re.sub(r'\s+','',item).upper() for item in matches}
        values = {names.get(item,item) for item in normalized}
        if len(values)!=1:
            raise ValueError('먼저 검토할 배출물질 하나를 알려주세요. 물질을 바꾸면 해당 물질의 계수를 다시 확인합니다.')
        add('species',values.pop(),correction[0] if correction else match[0],'배출물질')
    ports = re.findall(r'(?<![가-힣])부산항(?:\s*항만구역)?|군산항|인천항|울산항|광양항|목포항|포항항',text)
    if len(set(ports))>1:
        raise ValueError('입력에 여러 항만이 있습니다. 공고나 장비 조건을 적용할 항만 한 곳을 알려주세요.')
    if ports:
        add('busan_port',ports[0].startswith('부산항'),ports[0],'부산항 항만구역')
    for key, options in CHOICES.items():
        for value,phrase in options:
            if phrase in text and not re.search(re.escape(phrase)+r'\s*(?:하지|말고|아니)',text):
                add(key, value if key=='daily_proxy' else True, phrase,phrase)
    if 'scale_with_cargo' in pending and (match:=re.search(r'물동량에?\s*비례(?:한다고|하게|해서|하는\s*조건)',text)):
        if not re.search(r'않|빼|아니',text[match.start():]):
            add('scale_with_cargo',True,match[0],'지게차 연료·충전량의 물동량 비례 가정')
    if match:=re.search(r'업체별로\s*(?:따로|별도로)',text):
        add('per_operator',True,match[0],'업체별 장비 원장')
    if match:=re.search(r'(?:기존|원래|기준)\s*물동량(?:으로|\s*기준)',text):
        add('work_base',True,match[0],'기준 물동량 복원')
    if match:=re.search(r'순\s*(?:NOx|PM\s*(?:2\.5|10)|감축|배출)|(?:전력망|발전)\s*배출\s*(?:까지\s*)?포함',text,re.I):
        add('net',True,match[0],'전력 생산 포함 범위')
        if mode=='workload':
            add('workload_net',True,match[0],'하역량 변화 후 순감축 표시')
    elif match:=re.search(r'(?:부두|현장)\s*직접\s*(?:배출|감축)|직접\s*(?:감축량|효과)\s*(?:만|으로)',text):
        add('net',False,match[0],'부두 직접배출 범위')
    return list(entries.values())


def _merge(fields,items):
    patch = {row['key']:row['value'] for row in items}
    if 'region' in patch and fields.get('region') not in (None,patch['region']):
        fields = {'mode':fields['mode']}
    if 'busan_port' in patch and fields.get('busan_port') not in (None,patch['busan_port']):
        fields = {'mode':fields['mode']}
    if 'species' in patch and fields.get('species') not in (None,patch['species']):
        fields = {key:value for key,value in fields.items() if key not in MASS_FIELDS}
    bases = {'fork_fuel_factor','fork_shaft_factor'}
    if bases<=patch.keys():
        raise ValueError('지게차의 기존 배출은 연료 기준과 축일 기준 중 한 가지를 선택해 주세요.')
    if bases&patch.keys():
        fields = {key:value for key,value in fields.items() if key not in bases}
    if 'daily_proxy' in patch and 'charger_kwh' not in patch:
        fields = {key:value for key,value in fields.items() if key!='charger_kwh'}
    if 'work_cut' in patch and fields.get('work_cut')!=patch['work_cut']:
        fields = {key:value for key,value in fields.items() if key not in WORKLOAD_INPUTS}
    if 'charger_after' in patch and 'charge_cut' not in patch:
        fields = {key:value for key,value in fields.items() if key!='charge_cut'}
    if 'charge_cut' in patch and 'charger_after' not in patch:
        fields = {key:value for key,value in fields.items() if key!='charger_after'}
    if patch.pop('work_base',False):
        fields = {key:value for key,value in fields.items() if key not in ('work_cut','scale_with_cargo',*WORKLOAD_INPUTS)}
    return {**fields,**patch}


def _grant_intent(text):
    return (re.search(GRANT,text) and re.search(YARD,text,re.I)
            and re.search(r'전기|전동화|무탄소|전환',text) and '공회전' not in text)


def _mode(text,previous):
    if _grant_intent(text):
        return 'grant'
    if re.search(r'연료\s*(?:구매|원장|재고)|기초\s*연료\s*재고|장비\s*일지\s*사용량',text):
        return 'fuel'
    if re.search(r'톤\s*당|부두\s*전체\s*배출|부두\s*기준\s*.*직접\s*배출',text):
        return 'intensity'
    if re.search(r'하역(?:\s*물량|량).{0,20}(?:줄|감소)|야간\s*하역량\s*감소율',text):
        return 'workload'
    if re.search(r'첫해\s*공공\s*예산|예산.{0,18}(?:비교|다시)',text):
        return 'compare'
    return previous


def binds_explicit_packet(state,text,parts):
    """Keep a fully labelled multi-clause reply on the equipment intake path."""
    pending = (state.get('pending_recheck') or {}).get('keys',())
    mode = _mode(text,state['fields'].get('mode','compare'))
    try:
        quotes = [row['quote'] for row in _items(text,mode,pending)]
    except ValueError:
        return False
    return covers_packet(parts,quotes)


def try_respond(previous,text,regions,*,today,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    paired = re.search(YARD,text,re.I) and re.search(FORK,text) and re.search(
        rf'{PORT}|전동화|공회전|연료 구매|하역량',text)
    requested_grant = _grant_intent(text)
    if OUTSIDE.search(text) or not (paired or requested_grant or active):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = deepcopy(saved['fields']) if active else {}
    mode = _mode(text,fields.get('mode','compare'))
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = []
            for key in keys:
                choices.extend(label for _,label in CHOICES.get(key,()))
            if 'fork_fuel_factor' in keys:
                choices.extend(label for _,label in CHOICES['load_proxy'])
            if 'charger_kwh' in keys:
                choices.extend(label for _,label in CHOICES['daily_proxy'])
            if 'grant_year' in keys:
                choices.extend(YEARS.values())
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 부두·기간·배출물질로 계산합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(message):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        pending = old.get('pending_recheck') or {}
        return reply('',tuple(pending.get('keys',())),message)

    try:
        pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
        items = _items(text,mode,pending)
        if mode!=fields.get('mode'):
            items.append(dict(key='mode',value=mode,quote=text,label='검토할 항목'))
        region,issue = resolve(text,regions)
        if region and (paired or requested_grant or is_region_reply(text,region,regions)):
            name = next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region',value=name,quote=text,label='대상 지역'))
            if mode=='grant' and not name.startswith('부산') and not any(item['key']=='busan_port' for item in items):
                items.append(dict(key='busan_port',value=False,quote=text,label='공고 적용 지역'))
            elif mode=='grant' and not name.startswith('부산') and any(item['key']=='busan_port' and item['value'] for item in items):
                return hold('공고를 적용할 대상이 부산항 항만구역인지 먼저 확인해 주세요.')
        elif issue and re.search(r'지역은|어느\s*지역',text):
            return hold(str(issue))
        if not items:
            if active and old.get('result') and re.search(r'장비|공회전|전동화|업체별|연료|공개\s*참고값|지게차|야드',text):
                result = old['result']
                keys,prompt = missing(fields,result['document']['work'],today)
                state.update(result=result,result_revision=result_revision(old))
                return reply('',keys,prompt or '어느 장비의 어떤 조건을 바꿀지 단위와 함께 알려주세요.')
            return None
        proposed = _merge(fields or {'mode':mode},items)
        confirmed = select(text,items,'장비 대수, 합산 연간 가동·공회전 시간, 같은 물질의 계수, 첫해 공공지출을 구분하세요. '
                           '감소 후 연간 계량값은 변경 전 충전량과 구분합니다. MWh를 kWh로 환산하며 kg/MWh는 g/kWh와 같습니다. '
                           '공개 대용값은 명시된 선택과 조건만 인정합니다.',config) if config is not None else []
        result = build(proposed,question,today)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 장비와 값의 단위를 확인해 주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))

    state.update(fields=proposed,result=result)
    if confirmed:
        values = {item['key']:item['value'] for item in confirmed}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='이번 원문의 대상·수치·단위를 대조') for item in confirmed])
    summary = result['summary']
    if ('work_cut' in proposed and 'work_cut' in fields and proposed['work_cut']!=fields['work_cut']
            and any(key in fields and key not in proposed for key in WORKLOAD_INPUTS)):
        summary += ' 이전 하역량 조건에 입력한 개별 감소율·계량값은 별도 기록에 두었습니다. 달라진 하역량 조건에 맞는 값으로 다시 입력할 수 있습니다.'
    return reply(summary,*missing(proposed,result['document']['work'],today))
