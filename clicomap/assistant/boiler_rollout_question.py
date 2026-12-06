"""Ground household boiler program budgets, stage counts, and what-if inputs."""

from copy import deepcopy
from decimal import Decimal
import re

from clicomap.planning.boiler_rollout import FIELDS, KIND, STAGES
from clicomap.planning.boiler_rollout_effects import FIELDS as EFFECT_FIELDS, next_question as effect_question
from clicomap.reporting.boiler_rollout import CITY_NOTICE, DONGGU_EVIDENCE, build
from . import boiler_rollout_effects as effects
from .calendar_intake import NamedWindowYearRequired
from .capacity_intake import notice_regions
from .conversation_state import archive_result, retain_turn
from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
COUNT = r'\d{1,3}(?:,\d{3})+|\d+'
NUM = rf'(?:{COUNT})(?:\.\d+)?'
MONEY = rf'({MONEY_NUM})\s*원'
TARGET = re.compile(rf'(?:지원\s*대상(?:자|\s*가구)?|대상\s*가구){SEP}({COUNT})\s*가구|보일러\s*(?:설치\s*)?지원{SEP}({COUNT})\s*가구\s*중|'
                    rf'(?:보일러\s*)?(?:설치\s*)?지원\s*공고{SEP}({COUNT})\s*가구(?=\s*에)|'
                    rf'(?<![\d,])({COUNT})\s*가구\s*의\s*(?:(?:오래된|노후|기존)\s*)?보일러(?=\s*(?:를|을|교체|변경|전환))')
ACTUAL = {'applied':r'(?:실제\s*)?(?:신청자?|접수)\s*(?:가구)?', 'eligible':r'적격(?:\s*(?:확인|판정|가구))?',
          'installed':r'(?:실제\s*)?(?:설치|시공)\s*완료(?:한|\s*가구)?', 'paid':r'(?:실제\s*)?(?:보조금\s*)?지급(?:\s*완료|\s*가구)?'}
PRICES = {'city_budget_krw':r'시비\s*(?:예산|한도)', 'public_budget_krw':r'전체\s*공공\s*지원\s*(?:예산|한도)',
          'city_unit_krw':r'(?:가구|세대|대)\s*당\s*시비\s*(?:부담액|부담|지원금)?',
          'total_unit_krw':r'(?:가구|세대|대)\s*당\s*(?:전체|총)\s*(?:공공\s*)?지원금|(?:가구|세대|대)\s*당\s*공공\s*지원금',
          'install_price':r'(?:가구|세대|대)\s*당\s*설치(?:비용|비|\s*견적)|설치(?:비용|비)\s*(?:가구|세대|대)\s*당',
          'base_copay':r'(?:기준|기존|현재)\s*(?:가구당\s*)?자부담', 'after_copay':r'(?:변경\s*후|조정\s*후|대안)\s*(?:가구당\s*)?자부담'}
AFTER = r'(?:변경\s*후|조정\s*후|대안|인하\s*후|자부담을\s*줄인\s*뒤)'
SHARES = {'after_share':AFTER+r'\s*신청(?:률|율|\s*비율)?',
          'base_share':r'(?:(?:기준|기존|현재)\s*)?신청(?:률|율|\s*비율)?(?:이|은)?'}
RATE_LIST = re.compile(rf'신청(?:률|율|\s*비율){SEP}((?:{NUM}\s*(?:%|퍼센트)\s*(?:[,·/]|또는|과|와|및)\s*)+'
                       rf'{NUM}\s*(?:%|퍼센트))')
APPLICATION_RATE = re.compile(rf'신청(?:률|율|\s*비율)?{SEP}{NUM}\s*(?:%|퍼센트)')
RATE_CORRECTION = re.compile(rf'\s*(?:(?:가|이|은|는)?\s*(?:아니라|말고|대신))\s*({NUM})\s*(?:%|퍼센트)')
STAGE_ASK = re.compile(r'설치\s*(?:실제\s*)?완료.{0,12}(?:세|보|집계|확인)|실제\s*완료한\s*가구|지원\s*대상.{0,18}신청.{0,18}설치|신청.{0,18}(?:적격|지급)|실제\s*설치\s*가구')
COST = re.compile(r'비용\s*만|설치\s*비.{0,15}비교|가스\s*사용량.{0,34}비용|가구\s*(?:당)?\s*부담.{0,10}비교')
COPAY = re.compile(r'자부담.{0,18}(?:줄|낮|인하|감면|바꿔)|자부담\s*감소')
RESET = re.compile(r'새\s*(?:대화|질문)|처음부터|다른\s*(?:사업|정책)')
PUBLIC_RATE = re.compile(r'(?:대전시\s*)?2025\s*년\s*(?:대전시\s*)?공고(?:의)?\s*(?:(?:전체|공공)\s*)?(?:지원\s*)?(?:단가|상한|보조금)(?:을|를)?\s*(?:적용|사용|써)')
PUBLIC_BUDGET = re.compile(r'2025\s*년\s*(?:대전\s*)?동구\s*(?:결산|성과보고서)(?:상|의)?\s*(?:사업\s*)?예산(?:을|를)?\s*(?:적용|사용|써)')
PUBLIC_PAID = re.compile(r'(?:공개|공표|보고된)\s*(?:20\d{2}\s*년\s*)?(?:보조금\s*)?지급\s*(?:실적|성과|자료)|결산\s*(?:지원\s*)?실적')
YEAR_REPLY = re.compile(r'(?:(?:평가\s*)?시작\s*연도\s*(?:는|은|:)?\s*)?(20\d{2})\s*년(?:도)?\s*(?:입니다|이에요|이요|요)?[.!?]?')


def _item(key,value,quote,label=None):
    return dict(key=key,value=value,quote=quote.strip(),label=label or (FIELDS.get(key) or EFFECT_FIELDS[key])[0])


def _unique(items,item):
    key = item['key']
    if key in items and items[key]['value']!=item['value']:
        raise ValueError(item['label']+'에 해당하는 최종 값 하나를 알려주세요.')
    items.setdefault(key,item)


def _amount(token,limit):
    value = number_value(token)
    if value is None or value < 0 or value > limit or int(value)!=value:
        raise ValueError('입력한 가구 수나 금액을 허용 범위 안의 정수로 알려주세요.')
    return int(value)


def cohort(text):
    result = {}
    for match in TARGET.finditer(text):
        token = next(group for group in match.groups() if group is not None)
        _unique(result,_item('target',_amount(token,10**7),match[0]))
    return result.get('target')


def _extract(text):
    items = {}
    if target := cohort(text):
        items['target'] = target
    for match in effects.REPORT_DATE.finditer(text):
        _unique(items,_item('as_of',effects.report_date(match),match[0]))
    for match in re.finditer(r'(?:사업\s*연도|대상\s*연도)'+SEP+r'(20\d{2})\s*년',text):
        _unique(items,_item('program_year',int(match[1]),match[0]))
    for key,label in ACTUAL.items():
        for match in re.finditer(rf'(?:{label}){SEP}({COUNT})\s*가구',text):
            if re.match(r'\s*(?:예상|가정|목표|예정|~|–|또는|에서\s*\d)',text[match.end():]):
                continue
            _unique(items,_item(key,_amount(match[1],10**7),match[0]))
    if match := re.search(rf'자부담{SEP}{MONEY}\s*에서\s*{MONEY}(?:으)?로',text):
        for idx,key in enumerate(('base_copay','after_copay'),1):
            _unique(items,_item(key,_amount(match[idx],10**12),match[0]))
    for key,label in PRICES.items():
        for match in re.finditer(rf'(?:{label}){SEP}{MONEY}',text):
            if re.match(r'\s*(?:~|–|또는|이상|이하|에서\s*\d)',text[match.end():]):
                if key=='base_copay' and key in items:
                    continue
                raise ValueError(FIELDS[key][0]+'의 최종 값 하나를 알려주세요.')
            amount = _amount(match[1],10**12)
            if key.endswith('_unit_krw') and not amount:
                raise ValueError('가구당 지원액을 0원보다 크게 입력해 주세요.')
            _unique(items,_item(key,amount,match[0]))
    if not items.keys() & {'city_unit_krw','total_unit_krw'}:
        for match in re.finditer(rf'(?:가구|세대|대)\s*당\s*(?:보조금|지원(?:금|액)?)?{SEP}{MONEY}',text):
            amount = _amount(match[1],10**12)
            if not amount or re.match(r'\s*(?:에서\s*\d|~|또는)',text[match.end():]):
                raise ValueError('비교에 적용할 가구당 지원액을 한 값으로 알려주세요.')
            _unique(items,_item('unclear_unit',amount,match[0],'부담 범위를 확인할 가구당 지원액'))
    share_spans = []
    if match := RATE_LIST.search(text):
        rates = list(dict.fromkeys(number_value(token) for token in re.findall(NUM,match[1])))
        if not 2<=len(rates)<=12 or any(not 0<=rate<=100 for rate in rates):
            raise ValueError('비교할 신청률을 0~100% 범위에서 2~12개 값으로 적어 주세요.')
        items['application_cases'] = _item('application_cases',rates,match[0],'비교할 신청률')
        share_spans.append(match.span())
    for key,label in SHARES.items():
        for match in re.finditer(rf'(?:{label}){SEP}({NUM})\s*(?:%|퍼센트)',text):
            if any(start<=match.start()<end for start,end in share_spans):
                continue
            tail = text[match.end():]
            correction = RATE_CORRECTION.match(tail)
            stop = match.end()+(correction.end() if correction else 0)
            share = number_value(correction[1] if correction else match[1]); share_spans.append((match.start(),stop))
            if not 0 <= share <= 100 or re.match(r'\s*(?:~|–|또는|에서\s*\d|(?:가|이|은|는)?\s*(?:아니|말고|대신))',text[stop:]):
                raise ValueError(FIELDS[key][0]+'을 0~100%에서 한 값으로 알려주세요.')
            _unique(items,_item(key,share,text[match.start():stop]))
    for value,pattern in (('city',r'시비\s*추가\s*지원|시비로\s*(?:추가\s*)?부담'),
                          ('discount',r'(?:설치)?업체\s*할인|시공비\s*할인')):
        if match := re.search(pattern,text):
            if re.match(r'\s*(?:이|은)?\s*(?:아니|없이|말고|제외)',text[match.end():]):
                continue
            _unique(items,_item('payer',value,match[0]))
    if match := PUBLIC_RATE.search(text):
        items['public_rate_cap'] = _item('public_rate_cap',True,match[0],'대전시 2025년 공고 상한 적용')
    if match := PUBLIC_BUDGET.search(text):
        items['public_budget_reference'] = _item('public_budget_reference',True,match[0],'대전 동구 2025년 성과보고서 사업 예산 적용')
    if match := PUBLIC_PAID.search(text):
        years = set(re.findall(r'(?<!\d)(20\d{2})\s*년',text))
        if years-{'2025'}:
            raise ValueError('연결된 대전 동구의 결산 실적은 2025년입니다. 다른 연도는 해당 사업의 성과보고서나 집계를 알려주세요.')
        items['show_reference_paid'] = _item('show_reference_paid',True,match[0],'공개 지급 실적 조회')
    for key,pattern,mark in (('stages',STAGE_ASK,'실제 단계 확인'),('cost',COST,'설치비와 자부담 확인')):
        if match := pattern.search(text):
            items['focus'] = _item('focus',key,match[0],mark)
    if match := COPAY.search(text):
        items['change_copay'] = _item('change_copay',True,match[0],'자부담 인하 시나리오')
    return items


def _working(fields, updates):
    values = deepcopy(fields)
    if 'region' in updates and 'region' in values and updates['region']!=values['region']:
        values = {}
    if any(key in updates and key in values and updates[key]!=values[key] for key in ('as_of','program_year')):
        for key in STAGES:
            values.pop(key,None)
    if 'program_year' in updates and updates['program_year']!=values.get('program_year') and 'as_of' not in updates:
        values.pop('as_of',None)
    for reference,key in (('public_rate_cap','total_unit_krw'),('public_budget_reference','public_budget_krw')):
        if key in updates or updates.get('program_year') not in (None,2025):
            if values.pop(reference,False) and key not in updates:
                values.pop(key,None)
    region = updates.get('region',values.get('region'))
    year = updates.get('program_year',values.get('program_year'))
    if updates.get('public_rate_cap'):
        if region not in ('30000','30110') or year not in (None,2025):
            raise ValueError('이 대전시 단가는 2025년 대전 사업의 공개값입니다. 적용 지역과 연도를 확인해 주세요.')
        if 'total_unit_krw' in updates:
            raise ValueError('가구당 전체 공공지원금은 공고 참고값과 직접 입력 중 하나를 골라 주세요.')
        values.update(program_year=2025,total_unit_krw=CITY_NOTICE['rate_krw'])
    if updates.get('public_budget_reference'):
        if region!='30110' or year not in (None,2025):
            raise ValueError('이 사업 예산의 공개 근거는 대전 동구 2025회계연도입니다. 적용 지역과 연도를 확인해 주세요.')
        if 'public_budget_krw' in updates:
            raise ValueError('전체 공공지원 예산은 결산 참고값과 직접 입력 중 하나를 골라 주세요.')
        values.update(program_year=2025,public_budget_krw=DONGGU_EVIDENCE['closed']['budget'])
    if updates.get('show_reference_paid') and region!='30110':
        raise ValueError('현재 연결된 2025년 보일러 결산 실적의 지역은 대전 동구입니다.')
    if updates.keys() & set(STAGES) and 'focus' not in updates:
        values['focus'] = 'stages'
    if updates.keys() & (EFFECT_FIELDS.keys()|{'effect_requested','effect_count_basis','apply_effect_reference'}):
        values['focus'] = 'effects'
    elif values.get('effect_requested') and updates.keys() & {'base_share','after_share','application_cases','target'}:
        values['focus'] = 'enrollment'
    if updates.keys() & {'city_unit_krw','total_unit_krw','public_rate_cap'}:
        values.pop('unclear_unit',None)
    if updates.keys() & {'city_budget_krw','public_budget_krw','prior_project_budget_krw','public_budget_reference'}:
        values.pop('unclear_budget',None)
    if 'effect_end' in updates:
        values.pop('effect_months',None)
    if 'effect_months' in updates:
        values.pop('effect_end',None)
    if not updates.get('show_reference_paid'):
        values.pop('show_reference_paid',None)
    values.update(updates)
    if values.get('as_of') and values.get('program_year') and values['as_of'] < f"{values['program_year']}-01-01":
        raise ValueError('실적 집계 기준일이 선택한 사업연도보다 앞섭니다.')
    return values


def _prior_effect_request(state,text):
    """Carry the identified cohort into a follow-up about expected applications."""
    fields = state.get('fields',{})
    if (state.get('route')!='portfolio' or fields.get('execution_focus')!='boiler' or not fields.get('region')
            or RESET.search(text) or not APPLICATION_RATE.search(text)
            or re.search(r'버스|차량|항만|방지시설|공사장|소각',text)):
        return None
    question = state.get('question') or ''
    if re.search(r'LPG|등유|히트펌프|전기\s*보일러',question,re.I):
        return None
    try:
        target = cohort(question)
    except ValueError:
        return None
    if target is None:
        return None
    interests = [label for label,pattern in [('연료비',r'연료\s*비|가스\s*비|난방\s*비'),('NOx',r'질소산화물|NOx'),
                                             ('미세먼지',r'PM\s*(?:2\.5|10)|미세먼지')] if re.search(pattern,question,re.I)]
    carried = dict(region=fields['region'],target=target['value'],effect_interest='·'.join(interests) or '교체 효과')
    carried.update(effects.carry_window(fields))
    if fields.get('budget_million') is not None:
        amount = Decimal(str(fields['budget_million']))*1_000_000
        if amount==int(amount):
            scope = {'local_only':'city_budget_krw','public_support_reserve':'public_budget_krw',
                     'total_project_cost':'prior_project_budget_krw'}.get(fields.get('budget_scope'),'unclear_budget')
            carried[scope] = int(amount)
    return carried


def next_prompt(fields, result):
    work = result['document']['work']
    if fields.get('show_reference_paid') and fields.get('region')=='30110':
        return None
    if any(key in fields for key in STAGES) and 'as_of' not in fields:
        return '같은 사업의 단계별 집계 기준일을 알려주세요. 예를 들어 기준일 2025-11-30입니다.'
    if fields.get('focus')=='stages' and 'installed' not in work['counts']:
        lead = ('공개된 동구 지급·계획 근거는 별도 표로 연결했습니다. ' if fields.get('region')=='30110' else '')
        return lead+'같은 사업에서 실제 설치가 완료된 가구 수와 기준일을 알려주세요. 설치 확인서 또는 검수 기록을 사용합니다.'
    if fields.get('focus')=='cost' and work['base_copay'] is None:
        return '가스 사용량 없이 설치비와 자부담을 먼저 비교할 수 있습니다. 가구당 설치비와 전체 공공지원금을 알려주세요.'
    if fields.get('change_copay') and fields.get('after_share') is None:
        return '자부담을 줄인 뒤 신청률은 얼마나 될 것으로 볼까요? 아직 근거가 없으면 변경 후 신청 가구 수는 보류합니다.'
    if fields.get('change_copay') and work['delta'] is None:
        return '가구당 기준 자부담과 변경 후 자부담을 알려주세요. 감소분을 시비로 보전하는지 설치업체가 할인하는지도 구분해 주세요.'
    if work['delta'] and not fields.get('payer'):
        return '자부담 감소분은 시비 추가지원인가요, 설치업체가 받는 설치비가 줄어드나요?'
    if 'unclear_unit' in fields:
        return f"가구당 {fields['unclear_unit']:,}원은 시비 부담액인가요, 전체 공공지원금인가요?"
    if 'unclear_budget' in fields:
        return f"앞서 입력한 예산 {fields['unclear_budget']:,}원의 범위를 골라 주세요. 시비 한도, 전체 공공지원 예산, 전체 사업비 한도 중 어느 쪽인가요?"
    if work['missing_money']:
        label = FIELDS[work['missing_money'][0]][0]
        return f'입력한 재원의 한도까지 적용하려면 {label}을 알려주세요.'
    if (fields.get('base_share') is not None or fields.get('application_cases')) and work['target'] is None:
        return '신청률을 적용할 지원 대상 가구 수를 알려주세요.'
    if fields.get('effect_interest') and work['projected'] is not None:
        if not work['city_unit'] and not work['total_unit']:
            return '신청자 전부를 지원하는 경우의 소요액도 보려면 가구당 전체 공공지원금이나 시비 부담액을 알려주세요.'
        return None
    if (fields.get('change_copay') or fields.get('base_share') is not None or fields.get('application_cases')) and work['upper'] is None:
        return '지원 가능 가구 수를 계산하려면 전체 공공지원 예산과 가구당 전체 공공지원금 또는 시비 한도와 가구당 시비 부담액을 알려주세요.'
    if fields.get('application_cases') and work['total_unit'] is None and work['city_unit'] is not None:
        return '시비 지출은 비교했습니다. 국비 등을 포함한 전체 공공 지출도 보려면 가구당 전체 공공지원금을 알려주세요.'
    return None


def _reply(state, result):
    state['result'] = result
    fields = state['fields']
    prompt, choices = (effect_question(fields,result['document']['work'])
                       if fields.get('focus')=='effects' and not fields.get('show_reference_paid') else (None,[]))
    if prompt:
        state['clarification'] = dict(prompt=prompt, choices=choices, reason='신청 수와 설치 대수를 분리해 같은 열서비스의 효과를 비교합니다.')
        state['messages'].append(dict(role='assistant',content=result['summary']+'\n\n'+prompt))
        return state
    prompt = next_prompt(state['fields'],result)
    needs_unit_role = prompt and prompt.startswith('가구당 ') and 'unclear_unit' in state['fields']
    needs_budget_role = prompt and prompt.startswith('앞서 입력한 예산') and 'unclear_budget' in state['fields']
    choices = (['시비 부담액입니다.','전체 공공지원금입니다.'] if needs_unit_role else
               ['시비 한도입니다.','전체 공공지원 예산입니다.','전체 사업비 한도입니다.'] if needs_budget_role else [])
    state['clarification'] = dict(prompt=prompt,choices=choices,reason='대상과 실제 집행 단계를 같은 기준으로 맞춥니다.') if prompt else None
    state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt)))))
    return state


def from_city(state, city_result):
    doc = city_result['document']
    values = dict(target=state['fields']['rollout_target'],region=doc['request']['region'],region_name=doc['request']['region_name'],
                  city_budget_krw=doc['applied_city_budget_krw'],city_unit_krw=doc['city_unit_krw'],focus='stages')
    if doc['total_unit_krw'] is not None:
        values['total_unit_krw'] = doc['total_unit_krw']
    if doc['notice']:
        values.update(notice_cap=doc['notice']['announced_units'],program_year=doc['request']['program_year'])
    state.update(route=KIND,fields=values)
    state.pop('view_request',None)
    state.pop('pending_recheck',None)
    return _reply(state,build(values,state['question']))


def from_public_budget(state):
    fields = state['fields']
    values = dict(target=fields['rollout_target'],region=fields['region'],region_name=fields['region_name'],
                  public_budget_krw=fields['public_budget_krw'],total_unit_krw=fields['stated_unit_krw'])
    state.update(route=KIND,fields=values)
    state.pop('view_request',None)
    state.pop('pending_recheck',None)
    response = _reply(state,build(values,state['question']))
    prompt = '시비 한도를 함께 비교하려면 별도 시비 한도와 가구당 시비 부담액을 알려주세요.'
    response['messages'][-1]['content'] += '\n\n'+prompt
    response['clarification'] = dict(prompt=prompt,choices=[],reason='전체 사업 예산과 시비 한도를 구분합니다.')
    return response


def try_respond(previous, text, regions, *, config=None, resources=None):
    from .conversation import new_state
    from .portfolio_parse import extract as portfolio_inputs

    old = previous or new_state()
    active = old.get('route')==KIND and not RESET.search(text)
    if (active and old.get('fields',{}).get('effect_requested') and '보일러' not in text
            and re.search(r'운행\s*제한|전기차|폐차|도로\s*청소|공사장\s*먼지|육상전력|대기\s*방지시설|소각장',text)):
        return None
    carried = None if active else _prior_effect_request(old,text)
    stage_review = STAGE_ASK.search(text) or PUBLIC_PAID.search(text)
    cost_review = COST.search(text) or COPAY.search(text)
    opening = bool(re.search(r'보일러',text) and re.search(r'지원|보조금',text) and
                   (stage_review or cost_review or
                    re.search(r'신청(?:률|율|이|비율)',text) and re.search(r'가구',text)) and
                   not re.search(r'시비\s*(?:예산|한도).{0,24}(?:얼마|몇|계산)',text))
    if not (opening or active or carried):
        return None
    if opening and not active:
        prior_uptake = old.get('route')=='portfolio' and 'boiler_planned_quantity' in old.get('fields',{})
        _, proposed = portfolio_inputs(text,boiler_uptake_context=prior_uptake)
        if prior_uptake and 'boiler_execution_stage' in proposed:
            return None
        if 'boiler_planned_quantity' in proposed and (
                not (stage_review or cost_review) or re.search(r'효과|감축|얼마나\s*달라',text)):
            return None
    catalog = notice_regions(text,regions,{},funding=True)
    code, issue = resolve(text,catalog)
    place = next((row['name'] for row in catalog if row['code']==code),None)
    state = deepcopy(old)
    prior = deepcopy(old['fields']) if active else dict(carried or ())
    if carried:
        prior['region_name'] = next((row['name'] for row in regions if row['code']==prior['region']),prior['region'])
    year_draft = old.get('pending_recheck') or {}
    saved_window = year_draft.get('window_message') if (active and year_draft.get('origin')==KIND
                    and year_draft.get('result_seal')==(old.get('result') or {}).get('seal')) else None
    year_reply = YEAR_REPLY.fullmatch(text) if saved_window and any(
        turn['role']=='user' and saved_window in turn['content'] for turn in old['messages']) else None
    input_text = saved_window if year_reply else text
    confirmation = input_text+'\n시작 연도 확인: '+text if year_reply else text
    if year_reply:
        catalog = notice_regions(input_text,regions,{},funding=True)
        code, issue = resolve(input_text,catalog)
        place = next((row['name'] for row in catalog if row['code']==code),None)
    try:
        items = _extract(input_text)
        if active or carried:
            special = {'effect_requested':'연료·배출 효과 요청','effect_count_basis':'효과 계산의 설치 대수 범위',
                       'apply_effect_reference':'일반 LNG와 콘덴싱 LNG 공개 계수 적용','effect_interest':'연료 변동비 검토'}
            for key,value,quote in effects.input_rows(input_text,prior,items,confirmed_year=year_reply[1] if year_reply else None):
                items[key] = _item(key,value,confirmation if year_reply and key in ('effect_start','effect_end') else quote,special.get(key))
        if active and 'unclear_unit' in prior:
            roles = {'city_unit_krw':r'(?:가구당\s*)?시비\s*(?:부담액|몫)',
                     'total_unit_krw':r'(?:가구당\s*)?(?:전체|총)\s*(?:공공)?\s*지원(?:금|액)'}
            for key, label in roles.items():
                if match := re.fullmatch(rf'{label}\s*(?:입니다|이에요|이요|으로|요)?[.!]?',text):
                    items[key] = _item(key,prior['unclear_unit'],match[0])
        if active and 'unclear_budget' in prior:
            roles = {'city_budget_krw':r'(?:시비|구비)\s*(?:한도|예산)',
                     'public_budget_krw':r'전체\s*(?:공공\s*)?지원\s*예산',
                     'prior_project_budget_krw':r'전체\s*사업비(?:\s*한도)?'}
            for key, label in roles.items():
                if match := re.fullmatch(rf'{label}\s*(?:입니다|이에요|이요|으로|요)?[.!]?',text):
                    items[key] = _item(key,prior['unclear_budget'],match[0])
        if active and prior.get('change_copay') and 'after_share' not in prior:
            if match := re.fullmatch(rf'({NUM})\s*(?:%|퍼센트)\s*(?:요|로|입니다)?[.!]?',text):
                rate = number_value(match[1])
                if not 0<=rate<=100:
                    raise ValueError('변경 후 신청률을 0~100%에서 알려주세요.')
                items['after_share'] = _item('after_share',rate,match[0])
        if active and prior.get('focus')=='stages' and 'installed' not in prior:
            if match := re.fullmatch(rf'({COUNT})\s*가구\s*(?:요|입니다)?[.!]?',text):
                items['installed'] = _item('installed',_amount(match[1],10**7),match[0])
        if place and (opening or items or is_region_reply(text,code,catalog)):
            short = place.split()[-1]
            items['region_name'] = _item('region_name',place,short if short in input_text else input_text)
        elif opening and issue and not prior.get('region'):
            raise ValueError(str(issue))
        if not items:
            return None
        selected = select(confirmation,list(items.values()),'이번 문장의 가구 수, 재원별 금액과 실제 집계 또는 시나리오 여부를 확인하세요. '
                          '시작·종료 월은 시작 연도와 같은 해·다음 해 표현으로 날짜를 결정합니다.',config) if config else list(items.values())
        updates = {row['key']:row['value'] for row in selected}
        if 'region_name' in updates:
            updates['region'] = code
        fields = _working(prior,updates)
        if fields.pop('apply_effect_reference',False):
            found = effects.packet(resources or {})
            if not found:
                raise ValueError('가정용 보일러 시험 계수 또는 전국 월별 가스 자료를 읽을 수 없습니다. 출처를 연결한 뒤 다시 적용할 수 있습니다.')
            fields['effect_reference'] = found
        question = (((old.get('question') or '')+'\n추가 조건: ') if active or carried else '')+confirmation
        result = build(fields,question[-4000:])
    except NamedWindowYearRequired as error:
        message = str(error)
        state = retain_turn(old,text,message)
        state.update(route=KIND,fields=prior,clarification=dict(prompt=message,choices=[],reason='평가 시작 연도를 확인합니다.'),
                     pending_recheck=dict(keys=['effect_start_year'],prompt=message,origin=KIND,window_message=text,
                                          result_seal=(old.get('result') or {}).get('seal')))
        return state
    except (ProviderError, ValueError) as error:
        message = str(error) if isinstance(error,ValueError) else 'AI에서 이번 입력을 확인하지 못했습니다. 수정할 조건을 다시 알려주세요.'
        state.update(route=KIND,fields=prior,revision=old['revision']+1,view_request='대화',
                     clarification=dict(prompt=message,choices=[],reason='조건 확인을 마친 값부터 사용합니다.'))
        state['messages'] = [*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=message)]
        state.update(interpreter='local',extraction=dict(message=text,read_only=True,interpreter='local',applied_fields={}))
        if isinstance(error,ProviderError):
            state['interpreter'] = 'llm_rejected'
            state['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return state
    archive_result(state)
    state.update(route=KIND,fields=fields,revision=old['revision']+1,question=question[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)],interpreter='compatible_llm' if config else 'local')
    for key in ('view_request','pending_recheck'):
        state.pop(key,None)
    state['extraction'] = dict(message=text,interpreter=state['interpreter'],applied_fields=updates,
                              **({'ai_updates':updates,'proposals':[dict(key=row['label'],value=row['value'],quote=row['quote'],
                                  status='accepted',reason='원문과 집계·재원 단위를 대조했습니다.') for row in selected]} if config else {'local_updates':updates}))
    return _reply(state,result)
