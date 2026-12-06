"""Separate municipal funding, the grant per home, and delivered work in dialogue."""

from copy import deepcopy
import re

from clicomap.planning.boiler_program_notices import notice_for
from clicomap.planning.city_boiler_capacity import CITY_SHARE_PCT
from clicomap.reporting.city_boiler_capacity import KIND, build

from .capacity_intake import NOTICE_SCOPE, notice_regions
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


CITY_AMOUNT = '앞서 입력한 가구당 금액은 시비 부담액입니다'
TOTAL_AMOUNT = '앞서 입력한 가구당 금액은 전체 공공지원금입니다'
_BOILER = re.compile(r'보일러')
_CITY = re.compile(r'시비|시청\s*부담|시\s*자체\s*재원')
_SCOPE = re.compile(r'시비|시청\s*부담|시\s*자체\s*재원|예산|(?:가구|세대|대)\s*당|분담률|공공\s*지원금|지원\s*단가|전액')
_OUTSIDE = re.compile(r'운행\s*제한|히트펌프|창호|단열|버스|화물차|사업장\s*방지|감축량|건강\s*편익|대기\s*농도|NOx|PM\s*2\.5|운영비|다년|연도별', re.I)
_OPEN_PURPOSE = re.compile(r'한도|예산|몇\s*(?:가구|대)|물량|대수|신청|설치\s*완료|공고|지원금')
_NEW = re.compile(r'새\s*대화|처음부터|다른\s*정책|다른\s*사업')
_STAGES = re.compile(r'(?:시공|설치)?\s*완료(?:한|된)?\s*(?:실적|기준|건수|가구|물량)|(?:지출|지급).{0,20}신청|(?:미지급|미집행).{0,15}(?:구분|확인)|(?:신청|완료|지급).{0,20}단계')
_COMPARE = re.compile(r'(?:기준|이전|직전|기존).{0,22}(?:이번|현재|변경|새|대안).{0,32}(?:나란히|비교|차이)|(?:예산|지원\s*대수).{0,18}(?:차이|나란히)')
_YEAR = re.compile(r'(?<!\d)(20\d{2})\s*년')
_MONEY = rf'(?P<amount>{MONEY_NUM})(?:\s*원|(?<=억)(?=\s|[,?.!]|으로|로|에서|은|는|이|을|까지|이면|$))'
_UNIT = re.compile(rf'(?P<prefix>(?:가구|세대|대)\s*당\s*(?:(?:시비\s*(?:부담액?|지원금)?|(?:전체|총)\s*(?:공공\s*)?지원금|보조금|지원\s*단가|지원금)\s*)?|'
                   rf'(?:전체\s*(?:공공\s*)?지원금|시비\s*부담액|지원\s*단가)\s*)(?:은|는|이|가|을|를|:|=)?\s*{_MONEY}')
_BUDGET = re.compile(rf'(?:(?P<city_scope>시비\s*(?:(?:예산|한도)\s*)?|시청\s*부담\s*한도\s*)|예산(?:만|은|을|을\s*기존)?\s*)'
                     rf'(?:은|는|이|가|을|를|:|=)?\s*{_MONEY}')
_CITY_BUDGET_CONTEXT = re.compile(r'시비\s*(?:예산|한도)(?:를|을|로)?\s*(?:검토|설정|잡아|정하|잡고|맞춰)')
_BUDGET_ROLE = re.compile(r'(?:(?P<city>시비(?:\s*(?:예산|한도))?)|(?P<total>전체\s*(?:사업비|예산|공공지원금)))'
                          r'\s*(?:입니다|이에요|으로|로)(?:\s*잡아\s*(?:주세요|줘))?[.!]?')
_CORRECTION = re.compile(rf'\s*(?:(?:이|가|은|는)\s*)?(?:아니라|아니고|말고|대신|에서)\s*{_MONEY}')
_RANGE = re.compile(rf'\s*(?:부터|~|∼|–)\s*{_MONEY}|(?:\s*사이|\s*범위)')
_OTHER_BUDGET = re.compile(rf'(?:국비|도비|군비|구비|지방비|민간부담|총\s*사업비|(?:전체|총)\s*(?:공공지원\s*)?예산|공공\s*지원금\s*합계|전체\s*공공지원금\s*예산)'
                           rf'\s*(?:예산|한도)?\s*(?:은|는|이|가|:)?\s*{_MONEY}')
_SHARE = re.compile(r'(?:시비\s*(?:부담|분담)(?:률|\s*비율)?|시비\s*몫|시비)\s*(?:은|는|이|가|:)?\s*(\d{1,3})\s*(?:%|퍼센트)')
_SHARE_CORRECTION = re.compile(r'\s*(?:이|가|은|는)?\s*(?:아니라|아니고|대신|말고|에서)\s*(\d{1,3})\s*(?:%|퍼센트)')
_DIRECT_CITY = re.compile(r'(?:가구당|대당|세대당|금액|단가).{0,22}(?:시비\s*부담(?:액|금)?|시에서\s*부담)|시비\s*부담(?:액|금)?.{0,15}(?:가구당|대당|세대당|단가)')
_DIRECT_TOTAL = re.compile(r'(?:가구당|대당|세대당|단가).{0,22}(?:전체|총)\s*(?:공공\s*)?지원금|(?:전체|총)\s*(?:공공\s*)?지원금.{0,15}(?:가구당|대당|세대당|단가)')
_ALL_CITY = re.compile(r'전액\s*(?:을\s*)?시비|시비\s*(?:로\s*)?전액|모두\s*시비')
_NEGATION = re.compile(r'(?:인가요|인가|인지|말고|아닙니다|아니에요|아니다|아닌가|아닌지|아니라는|제외)')
_RETRACTED = re.compile(r'\s*(?:이|가|은|는)?\s*(?:아니|아닌|틀렸|말고|제외|취소)')
_BARE_MONEY = re.compile(rf'{_MONEY}\s*(?:입니다|이에요|이요|요|으로|로)?\s*[.?!]?')
_BARE_SHARE = re.compile(r'(\d{1,3})\s*(?:%|퍼센트)\s*(?:입니다|예요|요|로|으로)?\s*[.?!]?')
_BARE_CITY_UNIT = re.compile(r'(?:시비\s*(?:부담액?|몫)|시청에서\s*내는\s*금액)(?:이?에요|입니다|이\s*맞아요|이요)?\s*[.!]?')


def _item(key, label, value, quote):
    return dict(key=key, label=label, value=value, quote=quote.strip())


def _area(text, regions, region_is_reply):
    catalog = notice_regions(text,regions,{},funding=True)
    region, issue = resolve(text,catalog)
    if region:
        name = next(row['name'] for row in catalog if row['code']==region)
        if not region_is_reply or is_region_reply(text,region,catalog):
            aliases = [name, name.split()[-1], name.split()[-1].removesuffix('시'), name.split()[-1].removesuffix('광역시')]
            quote = next((alias for alias in aliases if alias in text),text)
            return _item('region_name','검토 지역',name,quote), region
    elif city := city_label(text,regions):
        name, quote = city
        if not region_is_reply or re.fullmatch(r'(?:(?:지역은|지역은요)\s*)?(?:[가-힣]+\s+)?'+re.escape(quote)+r'(?:입니다|요)?[.!?]?',text):
            return _item('region_name','검토 지역',name,quote), 'city:'+name
    if issue and not region_is_reply:
        raise ValueError(str(issue))
    return None, None


def _value(matches, description):
    values = {number_value(match['amount']) for match in matches}
    if len(values)>1:
        raise ValueError(description+'이 여러 값으로 읽힙니다. 적용할 금액을 하나만 알려주세요.')
    if values:
        value = values.pop()
        if not isinstance(value,(int,float)) or not 0<=value<=1_000_000_000_000 or not float(value).is_integer():
            raise ValueError(description+'을 허용 범위 내 정수 원 단위로 알려주세요.')
        return int(value)
    return None


def _extract(text, pending=None, *, city_context=False):
    items = {}
    if _OTHER_BUDGET.search(text):
        raise ValueError('시비 편성 물량에는 시비 한도만 적용합니다. 여러 재원을 함께 검토하려면 재원별 한도와 가구당 부담액을 구분해 주세요.')
    units = list(_UNIT.finditer(text))
    if units:
        if any(_CORRECTION.match(text,unit.end()) or _RANGE.match(text,unit.end()) or _RETRACTED.match(text,unit.end()) for unit in units):
            raise ValueError('시비 또는 전체 지원의 가구당 단가를 새 금액 하나로 적어 주세요.')
        unit = _value(units,'가구당 지원단가')
        if not 0 < unit <= 1_000_000_000:
            raise ValueError('가구당 지원단가는 1원에서 10억원 사이로 알려주세요.')
        items['stated_unit_krw'] = _item('stated_unit_krw','가구당 금액',unit,units[0][0])
    budgets = [match for match in _BUDGET.finditer(text) if not any(unit.start()<=match.start()<unit.end() for unit in units)]
    corrections = [_CORRECTION.match(text,match.end()) for match in budgets]
    if budgets:
        if any(not replacement and _RETRACTED.match(text,match.end()) for match,replacement in zip(budgets,corrections)):
            raise ValueError('정정 후 적용할 시비 한도를 알려주세요.')
        if any(_RANGE.match(text,(replacement or match).end()) or replacement and '에서' in replacement[0]
               and not re.search(r'올리|늘리|줄이|낮추|바꾸|바꿔|변경|수정|증액|감액',text[replacement.end():])
               for match,replacement in zip(budgets,corrections)):
            raise ValueError('두 예산 사이에서 하나를 임의로 고르지 않습니다. 적용할 시비 한도를 알려주세요.')
        value = _value([replacement or match for match,replacement in zip(budgets,corrections)],'시비 한도')
        quote = text[budgets[0].start():corrections[0].end()] if corrections[0] else budgets[0][0]
        scoped = city_context or _CITY_BUDGET_CONTEXT.search(text) or any(match['city_scope'] for match in budgets)
        key = 'city_budget_krw' if scoped else 'stated_budget_krw'
        label = '시비 한도' if scoped else '부담 주체를 확인할 예산'
        if corrections[0] and scoped:
            label = '변경 후 시비 한도'
        items[key] = _item(key,label,value,quote)
    for basis, pattern in (('all_city',_ALL_CITY),('city',_DIRECT_CITY),('total',_DIRECT_TOTAL)):
        if match := pattern.search(text):
            if not _NEGATION.search(text[match.start():match.end()+12]):
                items['unit_basis'] = _item('unit_basis','가구당 금액의 범위',basis,match[0])
                break
    shares = list(_SHARE.finditer(text))
    if shares:
        replacements = [_SHARE_CORRECTION.match(text,match.end()) for match in shares]
        if any(not replacement and _RETRACTED.match(text,match.end()) for match,replacement in zip(shares,replacements)):
            raise ValueError('정정 후 적용할 시비 분담률을 알려주세요.')
        values = {int((replacement or match)[1]) for match,replacement in zip(shares,replacements)}
        if len(values)!=1 or not 1<=next(iter(values))<=100 or any(replacement and '에서' in replacement[0]
                   and not re.search(r'바꾸|바꿔|변경|수정|정정',text[replacement.end():]) for replacement in replacements):
            raise ValueError('전체 공공지원금 중 시비 분담률을 1~100%에서 하나만 알려주세요.')
        quote = text[shares[0].start():replacements[0].end()] if replacements[0] else shares[0][0]
        items['city_share_pct'] = _item('city_share_pct','시비 분담 비율', values.pop(),quote)
    if NOTICE_SCOPE.search(text) or re.search(r'공고(?:문)?\s*(?:시비|재원|분담)|공고(?:문)?의?\s*기준',text):
        items['unit_basis'] = _item('unit_basis','해당 연도 사업 공고','notice',text)
    years = list(_YEAR.finditer(text))
    if years and (items.get('unit_basis',{}).get('value')=='notice' or re.fullmatch(r'.{0,6}20\d{2}\s*년(?:도|\s*공고|으로|입니다|요|[.!?\s])*',text)):
        if len({m[1] for m in years}) != 1:
            raise ValueError('시비 분담을 적용할 사업 공고 연도 하나를 알려주세요.')
        items['program_year'] = _item('program_year','공고 연도',int(years[0][1]),years[0][0])
    if pending in ('city_budget_krw','stated_unit_krw') and (amount := _BARE_MONEY.fullmatch(text)):
        label = '시비 한도' if pending=='city_budget_krw' else '가구당 금액'
        items[pending] = _item(pending,label,_value([amount],label),amount[0])
    if pending=='city_share_pct' and (share := _BARE_SHARE.fullmatch(text)):
        if not 1<=int(share[1])<=100:
            raise ValueError('시비 분담률을 1~100%에서 알려주세요.')
        items[pending] = _item(pending,'시비 분담 비율',int(share[1]),share[0])
    if pending=='unit_basis' and _BARE_CITY_UNIT.fullmatch(text):
        items[pending] = _item(pending,'앞서 적은 금액의 범위','city',text)
    if pending=='unit_basis' and re.fullmatch(r'전체\s*(?:공공)?\s*지원금(?:입니다|이에요|이요|이\s*맞아요)?[.!]?', text):
        items[pending] = _item(pending,'앞서 적은 금액의 범위','total',text)
    if pending=='budget_scope' and (role := _BUDGET_ROLE.fullmatch(text)):
        items[pending] = _item(pending,'앞서 적은 예산의 재원',role.lastgroup,role[0])
    return items


def _comparison(state):
    current = state.get('result')
    if not current or current['kind'] != KIND:
        return '아직 같은 사업의 시비 계산 두 건이 없습니다. 기준과 이번 시비 한도, 각 경우에 적용할 가구당 시비 부담액을 알려주세요.'
    now = current['document']
    region, year = (now['request'][key] for key in ('region','program_year'))
    if region != state['fields'].get('region'):
        return '새로 지정한 지역의 시비 기록을 먼저 계산해 주세요. 같은 지역의 기준과 대안 기록으로 비교합니다.'
    saved = next((entry for entry in reversed(state.get('history',())) if entry['result']['kind']==KIND
                  and entry['revision']>=state.get('city_funding_started_revision',0)
                  and entry['result']['document']['request']['region']==region
                  and entry['result']['document']['request']['program_year']==year),None)
    if not saved:
        return '비교할 같은 사업의 이전 계산이 필요합니다. 기준안의 시비 한도를 알려주시면 기록을 남겨 두 안을 비교할 수 있습니다.'
    base = saved['result']['document']
    rows = [f"| {label} | {base[key]:,}{unit} | {now[key]:,}{unit} | {now[key]-base[key]:+,}{unit} |"
            for label,key,unit in [('시비 한도','applied_city_budget_krw','원'),('가구당 시비','city_unit_krw','원'),
                                   ('편성 가능 물량','conditional_quantity_upper','가구')]]
    return '\n'.join([f"기준 계산 #{saved['revision']}과 이번 계산 #{result_revision(state)}의 비교입니다.", '',
                       '| 항목 | 기준 | 이번 | 차이 |','|---|---:|---:|---:|',*rows])


def _stage_message(state):
    result = state.get('result')
    lead = ''
    if result and result['kind']==KIND and result['document']['request']['region']==state['fields'].get('region'):
        lead = f"현재 기록의 {result['document']['conditional_quantity_upper']:,}가구는 시비 기준 편성 상한입니다. "
    return (lead+'같은 사업·기준일의 신청번호로 접수, 적격 확인, 설치 완료, 지급을 구분합니다. '
            '신청 건 중 아직 지급되지 않은 건은 지급일과 지급액이 있는 건을 신청 명부에서 대조해 집계합니다. '
            '설치 완료 가구 수에는 완료일 또는 검수 기록이 필요합니다.')


def try_respond(previous, text, resources, *, today, config=None):
    from .boiler_rollout_question import cohort, from_city, from_public_budget
    from .conversation import _say, new_state

    previous = previous or {}
    active = previous.get('route') == KIND and not _NEW.search(text)
    opening = bool(_BOILER.search(text) and _CITY.search(text) and _OPEN_PURPOSE.search(text))
    if _OUTSIDE.search(text) or not (opening or active):
        return None
    stage = _STAGES.search(text)
    compare = _COMPARE.search(text)
    pending = next(iter((previous.get('pending_recheck') or {}).get('keys',())),None) if active else None
    if pending=='project_stage_counts':
        prior = previous['fields']
        if 'stated_budget_krw' in prior and 'city_budget_krw' not in prior:
            pending = 'budget_scope'
        elif 'stated_unit_krw' in prior and 'unit_basis' not in prior:
            pending = 'unit_basis'
    bare_reply = (pending in ('city_budget_krw','stated_unit_krw') and _BARE_MONEY.fullmatch(text)
                  or pending=='city_share_pct' and _BARE_SHARE.fullmatch(text))
    if not (opening or stage or compare or _SCOPE.search(text) or _YEAR.search(text) or bare_reply):
        area, _ = _area(text,resources['regions'],True)
        if not area:
            return None
    state = deepcopy(previous or new_state())
    fields = deepcopy(state['fields']) if active else {}
    if state.get('result'):
        if active:
            state['result_revision'] = result_revision(state)
        else:
            archive_result(state)
            state['result'] = None
    history = state.get('extraction_history',[])
    prior_step = state.get('extraction') or {}
    if active and prior_step and not prior_step.get('read_only'):
        history = [*history,{key:value for key,value in prior_step.items() if key!='prior_steps'}]
    state.update(route=KIND,fields=fields,revision=state['revision']+1,view_request='대화',interpreter='local',
                 question=((previous.get('question','')+'\n') if active else '')+text)
    if not active:
        state['city_funding_started_revision'] = state['revision']
    state['question'] = state['question'][-4000:]
    state['messages'].append(dict(role='user',content=text))
    state['extraction_history'] = history[-12:]
    state['extraction'] = dict(message=text,interpreter='local',local_updates={},ai_updates={},applied_fields={},prior_steps=history[-12:])

    def reply(prompt, choices=(), pending=None):
        state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='시비 단가·한도와 실제 집행 단계를 각각 확인합니다.') if pending else None
        if pending:
            state['pending_recheck'] = dict(keys=[pending],prompt=prompt,origin=KIND)
        else:
            state.pop('pending_recheck',None)
        return _say(state,prompt)

    try:
        items = _extract(text,pending,city_context=active and (fields.get('city_budget_krw') is not None or pending=='city_budget_krw'))
        if target := cohort(text):
            items['rollout_target'] = _item('rollout_target',target['label'],target['value'],target['quote'])
        area, region = _area(text,resources['regions'],False)
        if area:
            items['region_name'] = area
            if fields.get('region') and region!=fields['region']:
                fields = {}
        if stage or compare:
            key = 'review_stages' if stage else 'compare_budgets'
            items[key] = _item(key,'요청한 확인 범위',True,(stage or compare)[0])
        selected = select(text,list(items.values()),'시비 예산과 전체 지원단가, 설치·지급 확인, 저장 기록 비교를 각각 구분하세요.',config) if config is not None and items else list(items.values())
    except ProviderError as error:
        state['interpreter'] = 'llm_rejected'
        state['extraction'].update(interpreter='llm_rejected',failure_code=error.code,read_only=True)
        return reply('이번 입력을 AI에서 확인하지 못했습니다. 적용할 시비 조건을 다시 알려주세요.',pending='city_budget_krw')
    except ValueError as error:
        state['extraction']['read_only'] = True
        return reply(str(error),pending='city_budget_krw')
    updates = {row['key']:row['value'] for row in selected}
    if 'region_name' in updates:
        updates['region'] = region
    if config is not None and selected:
        state['interpreter'] = 'compatible_llm'
        state['extraction'].update(interpreter='compatible_llm',ai_updates=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                            reason='현재 문장의 원문과 재원 역할 확인') for row in selected])
    else:
        state['extraction']['local_updates'] = updates
    changes = {key:value for key,value in updates.items() if key not in ('review_stages','compare_budgets')}
    if (stage or compare) and not (changes.keys()-{'region','region_name'}):
        state['extraction'].update(read_only=True,applied_fields={})
        state['question'] = (previous.get('question') or text) if active else text
        state['fields'] = fields | changes
        if region and active and region!=previous['fields'].get('region'):
            state['city_funding_started_revision'] = state['revision']
            archive_result(state)
            state['result'] = None
        if compare and not stage:
            return reply(_comparison(state))
        return reply(_stage_message(state), pending='project_stage_counts' if stage and '완료' in stage[0] else None)
    updates = changes
    budget_scope = updates.pop('budget_scope',None)
    if budget_scope=='city' and fields.get('stated_budget_krw') is not None:
        updates['city_budget_krw'] = fields.pop('stated_budget_krw')
    elif budget_scope=='total' and 'rollout_target' in fields and fields.get('stated_budget_krw') is not None:
        updates['public_budget_krw'] = fields.pop('stated_budget_krw')
        state['extraction'].update(read_only=False)
    elif budget_scope=='total':
        fields.pop('stated_budget_krw',None)
    if region and active and region!=previous['fields'].get('region'):
        state['city_funding_started_revision'] = state['revision']
        state['question'] = text
    if not updates and state.get('result'):
        state['extraction']['read_only'] = True
        return reply('바꿀 시비 한도 또는 가구당 시비 부담액을 알려주세요. 지금까지 확인한 조건은 유지했습니다.',pending='city_budget_krw')
    if fields.get('unit_basis') == 'notice' and {'stated_unit_krw','city_share_pct','unit_basis'}&updates.keys() and updates.get('unit_basis')!='notice':
        if updates.get('unit_basis') not in ('city','total','all_city'):
            return reply('공고 분담률을 바꾸면 사용자 조건으로 계산합니다. 가구당 시비 부담액 또는 가구당 전체 지원금과 새 시비 분담률을 함께 알려주세요.',pending='unit_basis')
        fields.pop('program_year',None)
    if 'stated_unit_krw' in updates and 'unit_basis' not in updates:
        fields.pop('unit_basis',None)
        fields.pop('city_share_pct',None)
    if updates.get('unit_basis') == 'notice' and 'stated_unit_krw' not in updates:
        fields.pop('stated_unit_krw',None)
        fields.pop('city_share_pct',None)
    if updates.get('unit_basis') in ('city','all_city') and 'city_share_pct' not in updates:
        fields.pop('city_share_pct',None)
    fields.update(updates)
    state['fields'] = fields
    state['extraction']['applied_fields'] = deepcopy(fields)
    if updates:
        archive_result(state)
        state['result'] = None
    if not fields.get('region'):
        return reply('어느 시의 보일러 사업 시비를 검토할까요?', pending='region')
    basis, year, unit, ceiling = (fields.get(k) for k in ('unit_basis','program_year','stated_unit_krw','city_budget_krw'))
    if ceiling is None and (amount := fields.get('stated_budget_krw')) is not None:
        return reply(f'입력한 {amount:,}원은 시비 한도인가요, 국비 등을 포함한 전체 예산인가요?',
                     ('시비 한도입니다','전체 예산입니다'),pending='budget_scope')
    if ceiling is None and fields.get('public_budget_krw') is not None and unit and basis in ('total','all_city'):
        return from_public_budget(state)
    if basis == 'notice':
        if year is None:
            return reply('어느 연도의 공고와 시비 분담률을 적용할까요?',pending='program_year')
        if not CITY_SHARE_PCT.get((fields['region'],year)):
            notice = notice_for(fields['region'],year)
            disclosed = f"공개된 전체 지원금은 대당 {notice['rate_krw']:,}원입니다. " if notice and notice['published']<=today else ''
            return reply(disclosed+'해당 지역·연도 공고의 시비 단독 분담을 확인하려면 가구당 시비 부담액이나 전체 지원금 중 시비 비율을 알려주세요.',pending='unit_basis')
    elif unit is None:
        lead = f'시비 한도 {ceiling:,}원을 반영했습니다. ' if ceiling is not None else ''
        return reply(lead+'가구당 시비 부담액 또는 가구당 전체 지원금과 시비 분담률을 알려주세요.',pending='stated_unit_krw')
    elif basis is None:
        lead = f'시비 한도 {ceiling:,}원을 기록했습니다. ' if ceiling is not None else ''
        return reply(lead+f'가구당 {unit:,}원은 시비 부담액인가요, 국비 등을 포함한 전체 공공지원금인가요?',
                     (CITY_AMOUNT,TOTAL_AMOUNT),pending='unit_basis')
    elif basis=='total' and fields.get('city_share_pct') is None:
        return reply(f'가구당 전체 지원금 {unit:,}원 가운데 시비 부담 비율은 몇 %인가요?',pending='city_share_pct')
    if ceiling is None and basis!='notice':
        return reply('이 사업에 쓸 수 있는 시비 한도는 얼마인가요?',pending='city_budget_krw')
    request = {key:fields.get(key) for key in ('region','region_name','city_budget_krw','stated_unit_krw','unit_basis','city_share_pct','program_year')}
    try:
        state['result'] = build(request,state['question'],today)
    except ValueError as error:
        return reply(str(error),pending='unit_basis')
    if 'rollout_target' in fields:
        return from_city(state,state['result'])
    if stage or compare:
        detail = _stage_message(state) if stage else _comparison(state)
        return reply(state['result']['summary']+'\n\n'+detail)
    state.pop('view_request',None)
    return reply(state['result']['summary'])
