"""Turn checked quantities into oil-to-heat-pump assessments or inventory calculations."""

from copy import deepcopy
import re

from clicomap.planning.kerosene_heatpump import FIELDS, HEATING_NOX, KIND, SEGMENTS, checked_number, reference_performance
from clicomap.reporting.kerosene_heatpump import build, field_label
from .conversation_state import archive_result
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


NUMBER = r'[-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
DEG = r'℃|°C|도'
PM = r'PM\s*(?:2[.]5|10)|초미세먼지|NO\s*[xXₓ]|질소산화물'
SPECIES = {'PM2.5':'PM2.5', '초미세먼지':'PM2.5', 'PM10':'PM10', 'NOX':'NOx', 'NOₓ':'NOx', '질소산화물':'NOx'}
RESET = re.compile(r'새\s*(?:질문|대화)|다른\s*정책으로|처음부터')
INVENTORY = re.compile(r'재고\s*정산|구매량.{0,22}(?:만\s*있|유효열|열량|난방열)|등유.{0,12}월별.{0,12}구매|월별.{0,14}등유.{0,8}구매')
RETURN = re.compile(r'(?:히트\s*펌프|전환|배출)\s*(?:비교|계산)(?:으)?로\s*돌아')
PUMP_REF = r'(?:LG\s*)?(?:Therma\s*V\s*)?HU091MR(?:\s*U44)?(?:\s*(?:공개|참고|자료|성능표|대용))*\s*(?:로|으로|를|을)?\s*(?:사용|적용|계산|쓸)'
OIL_REF = r'(?:국내|공표|법정|공개)\s*(?:실내)?등유\s*(?:난방시설\s*)?NOx\s*(?:배출)?계수\s*(?:를|로|을)?\s*(?:적용|사용|계산)'
FUEL_UNIT = r'L|리터'
FORMS = {
    'eta': (r'(?:(?:기존\s*)?(?:등유\s*)?보일러\s*(?:난방|열)?\s*효율)', r'%'),
    'boiler_kw': (r'(?:기존|보조)\s*(?:등유\s*)?보일러\s*(?:유효\s*)?(?:난방\s*)?(?:출력|용량)', r'kW'),
    'cold_days': (r'한파(?:\s*기간)?', r'일'), 'aux': (r'(?:추가\s*)?보조\s*전력', r'kWh'),
    'purchase': (r'(?:월별|월간|월)?\s*등유\s*구매량|(?:월별|월간|월)\s*구매량', FUEL_UNIT),
    'opening': (r'월초\s*(?:등유\s*)?재고', FUEL_UNIT), 'closing': (r'월말\s*(?:등유\s*)?재고', FUEL_UNIT),
    'nonheat': (r'난방\s*외\s*(?:등유\s*)?사용량', FUEL_UNIT),
    'oil_price': (r'(?:실내)?등유\s*(?:유효\s*)?(?:단가|가격)', r'원\s*/\s*(?:L|리터)'),
    'power_price': (r'(?:추가\s*)?(?:전기|전력)\s*(?:유효\s*)?(?:단가|요금)', r'원\s*/\s*kWh'),
    **{f'{slot}_{suffix}': (rf'{label}\s*{name}', unit) for slot,label in SEGMENTS.items()
       for suffix, name, unit in (('hours',r'(?:실제\s*)?(?:난방|가동)\s*시간',r'시간|h'),
                                  ('load',r'(?:평균\s*)?(?:난방)?\s*부하',r'kW'),
                                  ('kw',r'(?:히트\s*펌프\s*)?(?:난방\s*)?출력',r'kW'),
                                  ('cop',r'(?:유효\s*)?COP',r''),
                                  ('temperature',r'(?:실외|외기)\s*(?:온도)?',DEG),
                                  ('water',r'(?:출수|공급수)\s*(?:온도)?',DEG))},
}
GRID = re.compile(rf'(20\d{{2}})\s*년\s*(?:소비단\s*전력|전력\s*소비단)\s*({PM})?\s*(?:배출\s*)?(?:계수)?{SEP}'
                  rf'({NUMBER})\s*(?:g\s*/\s*kWh|kg\s*/\s*MWh)(?![A-Z0-9])', re.I)
OIL = re.compile(rf'(?:실내)?등유\s*({PM})?\s*(?:배출\s*)?계수{SEP}({NUMBER})\s*g\s*/\s*L(?![A-Z0-9])', re.I)


def _species(value):
    return SPECIES[re.sub(r'\s+', '', value.upper())] if value else None


def _number(match, key, text, unit):
    quote, token = match[0].strip(), match[1]
    tail = text[match.end():]
    if correction := re.match(rf'\s*에서\s*({NUMBER})\s*(?:{unit})(?:으)?로', tail, re.I):
        token = correction[1]
        quote = (match[0] + correction[0]).strip()
    elif re.match(r'\s*(?:~|–|[-−]\s*\d|이상|이하|또는|말고|에서\s*\d)', tail):
        raise ValueError(f'{field_label(key)}에 적용할 최종 값 하나를 알려주세요.')
    value = number_value(token.replace('−', '-'))
    checked_number(key, value)
    return value, quote


def _read(text, prior, place):
    rows = []

    def add(key, value, quote):
        row = dict(key=key,value=value,quote=quote,label=field_label(key))
        if duplicate := next((item for item in rows if item['key']==key),None):
            if duplicate['value'] != value:
                raise ValueError(f'{field_label(key)}에 적용할 값 하나를 알려주세요.')
        else:
            rows.append(row)

    if place:
        short = place.split()[-1]
        add('place',place,short if short in text else text)
    for key, (label, unit) in FORMS.items():
        for match in re.finditer(rf'(?:{label}){SEP}({NUMBER})\s*(?:{unit})(?![A-Z0-9]|\.\d)',text,re.I):
            add(key,*_number(match,key,text,unit))
    if not any(row['key']=='cold_temperature' for row in rows):
        if match := re.search(r'영하\s*(\d+(?:\.\d+)?)\s*(?:℃|°C|도)',text):
            value = -number_value(match[1]); checked_number('cold_temperature',value)
            add('cold_temperature',value,match[0])
    if match := re.search(r'(20\d{2})년\s*(1[0-2]|0?[1-9])월|(?<!\d)(20\d{2})-(1[0-2]|0[1-9])(?![\d-])',text):
        if prior.get('mode')=='inventory' or INVENTORY.search(text):
            year, month = match.groups()[:2] if match[1] else match.groups()[2:]
            add('month',f'{year}-{int(month):02}',match[0])
    for basis, name in (('lhv','저위'),('hhv','고위|총')):
        if match := re.search(rf'(?:{name})\s*발열량\s*기준',text):
            add('basis',basis,match[0])
    for value, action in ((False,r'없이|미가동|끄기|끄고|제외|가동하지\s*않'),(True,r'사용|켜|가동|운전|투입')):
        boiler = r'(?:기존\s*)?(?:등유\s*)?보일러\s*(?:를|는)?\s*'
        pattern = rf'(일반\s*난방\s*)?(?:{boiler}(?:보조(?:로)?\s*)?|보조\s*{boiler})(?:{action})'
        for match in re.finditer(pattern,text):
            if value and re.match(r'하지\s*않',text[match.end():]):
                continue
            add('regular_backup' if match[1] else 'backup',value,match[0])
    for slot, label in SEGMENTS.items():
        if match := re.search(rf'(?:{label}\s*){PUMP_REF}',text,re.I):
            rows.append(dict(key=f'{slot}_reference',value=True,quote=match[0],label=label+' 공개 기종 성능 대용'))
    pollutants = [m for m in re.finditer(PM,text,re.I)]
    species = {_species(m[0]) for m in pollutants}
    if len(species) > 1:
        raise ValueError('먼저 계산할 물질 하나를 골라 주세요. PM2.5, PM10 또는 NOx를 각각 평가할 수 있습니다.')
    if pollutants:
        add('pollutant',_species(pollutants[0][0]),pollutants[0][0])
    if ref := re.search(OIL_REF,text,re.I):
        if not re.search(r'(?:황|황함량)\s*0[.]001\s*%',text):
            raise ValueError('실내등유 난방시설 공표 NOx 계수는 황 0.001% 조건입니다. 해당 조건을 대용으로 적용할지 확인해 주세요.')
        rows.append(dict(key='oil_reference',value=True,quote=ref[0],label='국내 공표 저황 실내등유 NOx 계수 대용'))
    for match in OIL.finditer(text):
        add('oil_factor',number_value(match[2]),match[0])
    for match in GRID.finditer(text):
        if re.match(r'\s*(?:~|–|이상|이하|에서\s*\d|또는)',text[match.end():]):
            raise ValueError(f'{match[1]}년 소비단 전력 배출계수를 최종 값 하나로 알려주세요.')
        factor = number_value(match[3]); checked_number('grid',factor)
        year = match[1]
        existing = next((row for row in rows if row['key']=='grid_'+year),None)
        if existing and existing['value']!=factor:
            raise ValueError(f'{year}년 소비단 전력 배출계수를 최종 값 하나로 알려주세요.')
        if not existing:
            rows.append(dict(key='grid_'+year,value=factor,quote=match[0],label=year+'년 소비단 전력 배출계수'))
    return rows


def _revision(prior, rows):
    updates = {row['key']:row['value'] for row in rows}
    working = deepcopy(prior)
    if 'place' in prior and updates.get('place',prior['place']) != prior['place']:
        working = {}
    if 'month' in updates and updates['month'] != working.get('month'):
        for key in ('purchase','opening','closing','nonheat'):
            working.pop(key,None)
    if 'basis' in updates and 'basis' in working and updates['basis'] != working['basis']:
        working.pop('eta',None)
    if 'cold_days' in updates and ('cold_days' in working and updates['cold_days'] != working['cold_days']):
        working.pop('cold_hours',None)
        working.pop('annual_confirmed',None)
    if 'pollutant' in updates and 'pollutant' in working and updates['pollutant'] != working['pollutant']:
        for key in ('oil_factor','oil_reference','grid'):
            working.pop(key,None)
    if updates.get('oil_reference') and 'oil_factor' in updates:
        raise ValueError('등유 배출계수는 공표 참고값과 직접 입력 중 하나를 골라 주세요.')
    if updates.get('oil_reference'):
        working['oil_factor'] = HEATING_NOX
    elif 'oil_factor' in updates:
        working.pop('oil_reference',None)
    for slot in SEGMENTS:
        ref = slot+'_reference'
        direct = {slot+'_kw',slot+'_cop'}
        if updates.get(ref) and direct & updates.keys():
            raise ValueError(f'{SEGMENTS[slot]} 성능은 공개 기종과 직접 입력 중 하나를 골라 주세요.')
        if updates.get(ref) or direct & updates.keys() and working.get(ref):
            for key in direct | {ref}:
                working.pop(key,None)
    grid = {key.removeprefix('grid_'): updates.pop(key) for key in list(updates) if re.fullmatch(r'grid_20\d{2}',key)}
    if grid:
        if not (updates.get('pollutant') or working.get('pollutant')):
            raise ValueError('전력 배출계수와 등유 배출계수가 어떤 물질인지 알려주세요.')
        working.setdefault('grid',{}).update(grid)
    working.update(updates)
    if 'oil_factor' in working:
        checked_number('oil_factor',working['oil_factor'])
        if not working.get('pollutant'):
            raise ValueError('등유 배출계수에 해당하는 물질을 함께 알려주세요.')
    for slot in SEGMENTS:
        if working.get(slot+'_reference') and all(slot+'_'+key in working for key in ('temperature','water')):
            reference_performance(slot,working[slot+'_temperature'],working[slot+'_water'])
    return working


def try_respond(previous, text, regions, *, config=None):
    from .conversation import new_state

    old = previous or new_state()
    opening = bool(re.search(r'등유',text) and re.search(r'히트\s*펌프',text))
    active = old.get('route')==KIND and not RESET.search(text)
    if not (opening or active):
        return None
    if active and not opening and re.search(r'셔틀|도로\s*청소|여과집진|육상전력|전기\s*버스|차량\s*우회|도시가스\s*보일러',text):
        return None
    code, issue = resolve(text,regions)
    place = next((row['name'] for row in regions if row['code']==code),None)
    prior = deepcopy(old['fields']) if active else {}
    state = deepcopy(old)
    archive_result(state)
    state.update(route=KIND,fields=prior,revision=old['revision']+1,result=None,clarification=None,
                 interpreter='local',extraction={},question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    for key in ('view_request','pending_recheck'):
        state.pop(key,None)

    def reply(note='', prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='난방열과 배출의 비교 범위를 먼저 맞춥니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    if issue and not (place or prior.get('place')) and opening:
        return reply(prompt=str(issue))
    try:
        rows = _read(text,prior,place)

        def mark(key,value,match,label):
            rows.append(dict(key=key,value=value,quote=match[0],label=label))

        if match := INVENTORY.search(text) or RETURN.search(text):
            mark('mode','inventory' if INVENTORY.search(text) else 'dispatch',match,'계산 범위')
        elif opening and not prior:
            mark('mode','dispatch',re.search(r'히트\s*펌프',text),'등유 전환 계산')
        if match := re.search(r'(?:연간\s*(?:난방\s*)?(?:순배출|비용|배출|효과|비교|전체)|1년\s*(?:간|동안)|한파와\s*일반\s*난방)',text):
            mark('annual',True,match,'연간 평가')
        if match := re.search(r'(?:한파와\s*일반\s*난방|두\s*구간)(?:\s*시간)?(?:이|은|는)?\s*(?:연간\s*난방\s*전체|1년\s*난방\s*전체)',text):
            mark('annual_confirmed',True,match,'연간 난방시간의 전체 포함 확인')
        if match := re.search(r'(?:한파\s*구간|한파\s*기간)\s*(?:만|한정)',text):
            mark('annual',False,match,'한파 구간만 평가')
        if match := re.search(r'난방\s*(?:변동)?비|전기\s*요금|등유\s*단가',text):
            mark('want_cost',True,match,'가구 난방 변동비 비교')
        if match := re.search(r'전력\s*(?:공급|발전)\s*(?:부문)?',text):
            mark('want_power',True,match,'전력 공급부문 추가 배출을 별도로 표시')
        if match := re.search(rf'{PM}|미세먼지|순배출|배출계수',text,re.I):
            mark('want_emissions',True,match,'배출 비교')
        years = sorted(set(re.findall(r'(20\d{2})\s*년',text)))
        if len(years)>1 and (match := re.search(r'전력\s*배출\s*계수',text)):
            mark('grid_years',years,re.search(r'20\d{2}\s*년',text),'질문에서 요청한 전력계수 연도들')
        if not rows:
            return None
        working = _revision(prior,rows)
        working.setdefault('mode','dispatch')
        selected = select(text,rows,'등유 난방 전환·재고 정산에 쓰려는 이번 변경 조건과 단위를 검토해 주세요.',config) if config else []
        result = build(working,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply(str(error),'적용하려는 조건을 대화나 입력 체크리스트에서 알려주세요.')
    except ValueError as error:
        return reply(prompt=str(error))
    state.update(fields=working,result=result)
    if selected:
        updates = {row['key']:row['value'] for row in selected}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
             proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',reason='원문·변수·단위 대조') for row in selected])
    work = result['document']['work']
    if work.get('issue'):
        return reply(result['summary'],work['issue'])
    if not work['missing']:
        return reply(result['summary'])
    prompts = {
        'place':'어느 시도·시군구의 등유 난방을 평가할까요?',
        'month':'재고와 연료 구매를 정산할 달을 알려주세요. 예를 들어 2025년 1월입니다.',
        'purchase':'같은 달의 등유 구매량, 월초·월말 재고, 난방 외 사용량을 L로 알려주세요. 없었던 항목은 0 L로 적어 주세요.',
        'eta':'기존 등유 보일러 효율(%)과 그 효율의 고위 또는 저위발열량 기준을 알려주세요. 국내 공표 발열량은 자동으로 연결합니다.',
        'basis':'기존 등유 보일러 효율은 고위발열량 기준인가요, 저위발열량 기준인가요?',
        'boiler_kw':'기존 등유 보일러의 유효 난방출력(kW)과 전환 후 보조 가동 여부를 알려주세요.',
        'backup':'전환 후 한파일에 기존 등유 보일러를 보조로 가동할까요?',
        'regular_backup':'일반 난방 구간에도 히트펌프 출력이 부족합니다. 일반 난방 보조 등유 보일러를 가동할까요?',
        'aux':'선택한 난방시간 동안 히트펌프 성능 수치에 포함되지 않는 추가 보조전력(kWh)을 알려주세요. 없으면 0 kWh입니다.',
        'annual_confirmed':'한파와 일반 난방의 실제 가동시간·평균 부하를 각각 알려주세요. 두 구간에 연간 난방 전체가 포함되는지도 확인해 주세요.',
        'cold_hours':'한파 구간의 실제 난방시간(h)과 평균 난방부하(kW)를 알려주세요. 같은 한파 기간에도 가동시간에 따라 소비량이 달라집니다.',
        'cold_kw':'한파 시 히트펌프 난방출력(kW)과 유효 COP를 알려주세요. 참고 시나리오는 한파 HU091MR 공개 성능표 적용과 외기온도·출수 35℃를 지정해 주세요.',
        'pollutant':'배출 기준을 PM2.5, PM10, NOx 중 어느 것으로 비교할까요?',
        'grid':'비교할 연도의 같은 물질 소비단 전력 배출계수를 g/kWh 또는 kg/MWh로 알려주세요. 예를 들어 2027년 소비단 전력 NOx 배출계수입니다.',
        'oil_factor':'선택한 물질의 등유 배출계수(g/L)를 알려주세요. NOx는 황 0.001% 조건의 국내 실내등유 계수를 대용으로 선택할 수 있습니다.',
        'oil_price':'등유 단가(원/L)와 난방 전력에 대한 추가 전력 유효단가(원/kWh)를 알려주세요.',
    }
    key = work['missing'][0]
    return reply(result['summary'],prompts.get(key) or f'{field_label(key)}을(를) 알려주세요.')
