"""Local support-count purpose and monetary roles; no model parameters invented."""
import re
from clicomap.assistant.extraction_grounding import NUM,MONEY_NUM,number_value
from clicomap.assistant.scope_waivers import affirmative_tail

TEXT={'quantity_mode','quantity_basis','quantity_scope'}
NUMBERS={'unit_support_krw'}
LABELS={'quantity_mode':'지원 물량 질문의 계산 목적','quantity_basis':'신규 사업 설계의 단가 확인','quantity_scope':'기존 평가 기준과 지원 물량의 구분','unit_support_krw':'신규 설계 대당 공공지원금'}
REFERENCE='과거 지원단가로 신규 사업 물량 계산'
DESIGN_UNIT='입력한 지원단가로 신규 사업 물량 계산'
FINANCIAL_ONLY='원래 평가 기준과 별도로 지원 물량만 검토'
PUBLIC_EFFECT_COST='효과 계산과 지원금을 공개 지원표로 별도 검토'
NOTICE_SCOPE = re.compile(r'공고(?:문)?\s*(?:(?:를|에)\s*)?(?:기준|참고|대로|보급\s*물량|지원\s*물량)')
NOTICE_YEAR_EDIT = re.compile(
    r'(?:그럼\s+|그러면\s+)?(20\d{2})\s*년(?:도)?\s*(?:사업\s*)?공고(?:문)?\s*'
    r'(?:요|(?:로|기준으로)\s*(?:바꿔|변경해|다시\s*(?:계산해|봐))\s*(?:줘요?|주세요)?)\s*[.?!]?'
)
SUPPORT_COUNT = rf'({NUM})\s*(?:가구|대(?!당))'
PLAN_MENTIONS = (
    re.compile(rf'(?:지원\s*|보급\s*)?(?:계획|목표|예정)(?:\s*(?:물량|대수))?\s*'
               rf'(?:은|는|이|가|을|를|만|[:：])?\s*(?:총\s*)?{SUPPORT_COUNT}'),
    re.compile(rf'{SUPPORT_COUNT}\s*(?:를|을|에|씩)?\s*'
               r'(?:지원|보급|교체|설치)\s*(?:할|하기로\s*한|하는)\s*(?:계획|예정|목표)'),
)
PLAN_BOUND = re.compile(r'(?:최대|상한|최소|적어도)\s*(?:총\s*)?$')
UNIT_AMOUNT = re.compile(
    rf'(?:한\s*대당|대당|가구당|(?:공공\s*)?지원\s*단가)'
    rf'\s*(?:를|을|은|는|이|가|만|[:：])?\s*(?:공공\s*)?'
    rf'(?:(?:지원금|보조금)\s*(?:을|은|이|는|만|[:：])?\s*)?({MONEY_NUM})\s*원'
)
PAID_COUNT = re.compile(
    r'(?:실제(?:로)?(?:는)?|실적).{0,20}(?:몇\s*(?:대|가구|집)|지원\s*(?:대수|가구\s*수))'
    r'.{0,14}(?:지급|지원(?:했|됐|받)|설치(?:했|됐)|보급(?:했|됐))'
    r'|몇\s*(?:대|가구|집).{0,14}(?:지급\s*(?:완료|됐|했|되었)|실제\s*수혜|지원(?:했|됐|받았))'
)


def planned_support_mentions(text):
    """Identify the number span that belongs to a plan or target."""
    return [match for pattern in PLAN_MENTIONS for match in pattern.finditer(text)
            if not PLAN_BOUND.search(text[max(0,match.start(1)-12):match.start(1)])]


def asks_paid_count(text):
    return bool(PAID_COUNT.search(text) and not re.search(r'(?<![가-힣])(?:버스|화물차|트럭|전기차|청소차)',text))


def notice_regions(text, regions, previous, *, funding=False):
    """Admit citywide programme boundaries for scoped financial calculations."""
    from clicomap.planning.boiler_program_notices import CITY_NOTICE_REGIONS
    from .region_intake import _belongs, _declared_provinces, _mentioned, _parts, resolve

    active = previous.get('quantity_basis') == 'official_notice_requested'
    new_notice = '보일러' in text and NOTICE_SCOPE.search(text) and extract(text)[1]['count_purpose']
    if not (active or new_notice or funding):
        return regions
    resolved, _ = resolve(text, regions)
    declared = _declared_provinces(text)
    matches = []
    for code, name in CITY_NOTICE_REGIONS.items():
        parts = _parts(name)
        province, city = parts[0], parts[-1]
        if declared and not _belongs(province, declared):
            continue
        alias = city.removesuffix('광역시').removesuffix('시')
        aliases = {city, alias, alias+'시'}
        address = '|'.join(re.escape(label) for label in sorted(aliases, key=len, reverse=True))
        if any(_mentioned(label, text) for label in aliases) or re.search(rf'(?<![가-힣])(?:{address})(?:와|과)\s', text):
            matches.append((code, name, address))
    if resolved is None and len(matches) == 1:
        code, name, address = matches[0]
        # A district can be named without its suffix even when the general catalogue cannot resolve it.
        prefix = code[:2] if len(_parts(name)) == 1 else code[:-1]
        children = [parts[-1].removesuffix('구') for row in regions if row['code'] != code
                    and row['code'].startswith(prefix)
                    and (parts := _parts(row['name']))[-1].endswith('구')]
        if any(_mentioned(child, text) for child in children) or re.search(
                rf'(?<![가-힣])(?:{address})\s+[가-힣]{{1,8}}(?:구|군)(?=에서|에|의|\s|[,?.!]|$)', text):
            return regions
    elif not matches and active and (code := previous.get('region')) in CITY_NOTICE_REGIONS:
        name = CITY_NOTICE_REGIONS[code]
    else:
        return regions
    return regions if any(row['code'] == code for row in regions) else [*regions, dict(code=code, name=name, boiler_notice_only=True)]


def current_program_query(text):
    return bool(re.search(r'지금\s*신청|현재\s*(?:신청|공고|지원\s*사업)|잔여\s*(?:재원|물량)|실제.{0,12}(?:수혜|지원받은|지원한)\s*(?:가구|대수)',text))


def unit_reply(text):
    match=re.fullmatch(r'\s*(?:(?:대당|가구당|지원\s*단가)\s*)?(?:지원금\s*)?('+MONEY_NUM+r')\s*원\s*(?:으로|로|입니다|이에요|예요)?\s*[.!]?\s*',text)
    return None if match is None else number_value(match[1])


def validate(fields):
    import math
    for key,allowed in [('quantity_mode',{'support_count_v1','effects_requested'}),('quantity_basis',{'design_confirmed','current_program_requested','official_notice_requested'}),('quantity_scope',{'financial_only_confirmed'})]:
        if key in fields and fields[key] not in allowed:raise ValueError('지원 물량 질문의 계산 범위를 확인하세요.')
    if 'unit_support_krw' in fields:
        value=fields['unit_support_krw']
        if type(value) not in (int,float) or not math.isfinite(value) or not float(value).is_integer() or not 0<value<=1_000_000_000:raise ValueError('대당 지원금은1~10억의 정수 원 단위입니다.')


def _active(text,pattern):
    for m in re.finditer(pattern,text,re.I):
        tail=text[m.end():m.end()+28]
        # A question merely mentioning a constraint is not its waiver.
        if affirmative_tail(text,m.end()):continue
        if re.match(r'\s*(?:은|는|을|를|이|가|도)?\s*(?:필요\s*없|묻지\s*않|말고|빼고|아니라|아니고)',tail):continue
        return True
    return False


def extract(text,*,context=False):
    if text in (REFERENCE,DESIGN_UNIT,FINANCIAL_ONLY):
        key,value=('quantity_basis','design_confirmed') if text in (REFERENCE,DESIGN_UNIT) else ('quantity_scope','financial_only_confirmed')
        return {'quantity_mode':'support_count_v1',key:value},dict(count_purpose=True,leave_count=False,past=False,joint_request=False)
    quantity=bool(re.search(r'몇\s*(?:가구|대|집|곳)|(?:지원\s*)?가능\s*(?:가구|물량|대수)|지원\s*가능\s*가구\s*수|얼마나\s*많은\s*(?:가구|집)|최대\s*물량',text))
    count_purpose=quantity and bool(re.search(r'지원|교체|도입|보조|장치|신청|도울|보일러|사업\s*예산',text))
    count_purpose=count_purpose or context and bool(re.search(r'신청|적격|계획|지원\s*단가|대당|가구당|예산|지원금',text))
    past=bool(re.search(r'작년|지난해|지난\s*사업|실제로?\s*몇|몇\s*가구를?\s*지원했|과거',text)) and not re.search(r'(?:신규|새)\s*사업.{0,20}설계|과거.{0,20}단가.{0,20}(?:참고|사용)',text)
    effects=_active(text,r'감축량|순감축|몇\s*(?:kg|톤)|NOx|PM\s*2\.5|SOx|B/C|건강\s*편익|사회적\s*편익|효과')
    # A later request for physical effects leaves the count-only purpose.
    leave=bool(context and effects and not count_purpose)
    if past or effects or not count_purpose:return {},dict(count_purpose=False,leave_count=leave,past=past,joint_request=quantity and effects)
    fields={'quantity_mode':'support_count_v1'}
    if NOTICE_SCOPE.search(text):fields['quantity_basis']='official_notice_requested'
    elif current_program_query(text):fields['quantity_basis']='current_program_requested'
    # These are user-designed public support amounts; an installation price
    # and an existing program entitlement are never inferred from them.
    matches=list(UNIT_AMOUNT.finditer(text))
    values=[number_value(m[1]) for m in matches]
    ambiguous=len(set(values))>1 or any(re.match(r'\s*(?:이|가)?\s*(?:아니고|아니라|대신|말고|→)',text[m.end():m.end()+16]) or re.search(r'모르|맞는지|맞나요|불확실',text[m.end():m.end()+22]) for m in matches)
    if values and not ambiguous:fields['unit_support_krw']=values[0]
    budget_ambiguity=bool(re.search('('+MONEY_NUM+r')\s*(?:원)?\s*(?:~|에서|부터)\s*('+MONEY_NUM+r')\s*원',text))
    if not ambiguous and not budget_ambiguity:
        # Remove only explicitly labelled unit-price spans before looking for
        # one separate spending amount, never treating the unit price as total.
        remaining=text
        for m in reversed(matches):remaining=remaining[:m.start()]+' '+remaining[m.end():]
        from clicomap.assistant.novice_language import budget
        from clicomap.assistant.funding_intake import extract as fiscal_extract
        _,roles=fiscal_extract(text)
        total=budget(re.sub(r'원\s*이면','원으로',remaining))
        if total is not None and (not roles['money_roles'] or roles['aggregate_present']):fields['budget_million']=total
    role_rechecks=[]
    from .report_attachment import selected_rows, support_plan_candidates, support_report_year

    report_rows = selected_rows(text)
    plan_text = text.partition('\n\n')[2] if report_rows else text
    eligible = re.finditer(r'(?:지원\s*)?적격\s*(?:가구|대수|보일러)?\s*(?:상한|최대)?\s*(?:는|은|가|이|을|를)?\s*('+NUM+r')\s*(?:가구|대|집)',text)
    applicants = re.finditer(r'(?:신청|참여)\s*(?:가구\s*수|가구|대수)?\s*(?:는|은|가|이|을|를)?\s*('+NUM+r')\s*(?:가구|집|대)',text)
    plan_mentions = planned_support_mentions(plan_text)
    for key,mentions in [('boiler_capacity',eligible),('boiler_quantity',plan_mentions),('boiler_applicants',applicants)]:
        roles=list(mentions);values=[number_value(m[1]) for m in roles]
        if len(set(values))>1 or any(re.match(r'\s*(?:에서|~|말고|아니라|아니고|대신|→)',m.string[m.end():m.end()+18]) for m in roles):role_rechecks.append(key)
        elif values:fields[key]=values[0]
    if report_rows and not plan_mentions and len(support_plan_candidates(report_rows, support_report_year(text))) > 1:
        role_rechecks.append('boiler_quantity')
    if 'boiler_applicants' in fields:fields['uptake_basis']='needs_recheck'
    return fields,dict(count_purpose=True,leave_count=False,past=False,joint_request=False,unit_ambiguity=ambiguous,budget_ambiguity=budget_ambiguity,role_rechecks=role_rechecks)


def guard(fields,question,*,notice=False):
    """Explain unsupported meanings before asking a boiler quantity horizon."""
    if not notice and current_program_query(question):
        return '현재 신청 가능한 사업과 잔여 재원은 확인 전입니다. 과거 단가를 신규 사업 설계의 참고값으로 쓰는 예산상 물량 계산은 별도로 가능합니다.'
    if fields.get('portfolio_menu')!='supported' and re.search(r'단열|창호|등유|전기\s*보일러|중앙\s*보일러|화물차|트럭|전기버스|히트펌프|공기\s*정화',question):
        return '요청한 기술·시설 또는 결합 사업을 가정용 LNG 보일러 지원단가로 대체하지 않습니다. 해당 사업의 대당 지원 범위와 단가가 필요합니다.'
    if fields.get('budget_scope') in ('total_project_cost','local_only') or re.search(r'국비\s*매칭',question) or fields.get('budget_scope')!='public_support_reserve' and re.search(r'운영비\s*포함',question):
        return '전체 설치·운영비 또는 재원 분담 조건을 공공지원금 단가와 혼동하지 않도록 비용 범위를 먼저 확인해야 합니다.'
    return None


def edit_amount_candidates(text, updates, previous):
    """Confirm changes using the clauses that name their support role."""
    from .dialogue_updates import _parts
    from .extraction_grounding import find_money

    labels = {'boiler_quantity':'지원 계획 대수','unit_support_krw':'대당 지원금','budget_million':'지원 사업의 총예산'}
    keys={key for key in labels if key in updates and updates[key]!=previous.get(key)}
    if not keys:
        return []
    matched={}
    for clause in _parts(text):
        roles,_=extract(clause,context=True)
        roles['budget_million'] = find_money(clause,r'총\s*예산|예산|공공\s*지원금\s*(?:합계|총액)')
        for key,label in labels.items():
            if key not in keys or roles.get(key) != updates[key]:
                continue
            matched[key]=dict(key=key,value=updates[key],label=label,quote=clause)
    return list(matched.values()) if keys==matched.keys() else []


def transition(old_fields,patch,text,previous_recheck,prior_result):
    """A physical follow-up keeps declared quantities without claiming installation."""
    from copy import deepcopy
    old=deepcopy(old_fields);patch=deepcopy(patch)
    if 'boiler_applicants' in patch:patch.setdefault('uptake_basis','needs_recheck')
    if previous_recheck and previous_recheck.get('origin')=='capacity_effect_quantity' and 'boiler_quantity' in patch:
        patch.update(quantity_mode='effects_requested',view_purpose='effects',execution_mode='fixed',bus_quantity=0.)
    if old.get('quantity_mode')!='support_count_v1' or patch.get('quantity_mode')=='support_count_v1':return old,patch,None
    if old.get('quantity_basis') == 'official_notice_requested' and (year := NOTICE_YEAR_EDIT.fullmatch(text)):
        return old, {'year':int(year[1]), 'quantity_mode':'support_count_v1'}, None
    extra,meta=extract(text,context=True)
    if current_program_query(text) and not meta['leave_count'] and not meta['past']:patch.update(quantity_basis='current_program_requested',quantity_mode='support_count_v1')
    if meta['count_purpose']:
        labels={'unit_support_krw':'대당 공공지원금','budget_million':'지원금 예산 상한','boiler_capacity':'지원 적격 가구 상한','boiler_quantity':'당초 지원 계획의 가구 수','boiler_applicants':'신청 가구 수'}
        key='unit_support_krw' if meta.get('unit_ambiguity') else 'budget_million' if meta.get('budget_ambiguity') else next(iter(meta.get('role_rechecks',[])),None)
        if key is None and not ({*labels}&(extra.keys()|patch.keys())):
            key=next((field for pattern,field in [(r'적격','boiler_capacity'),(r'계획|목표','boiler_quantity'),(r'신청|참여','boiler_applicants'),(r'단가|대당|가구당','unit_support_krw')] if re.search(pattern,text)),None)
        if key:
            return old,patch,dict(prompt=labels[key]+'을 하나의 정수 값과 단위로 확인해 주세요. 이전 값을 새 입력에 적용된 것처럼 다시 계산하지 않습니다.',choices=[],reason='상충·범위·누락된 입력은 같은 역할의 값으로 재확인합니다.',field=key,origin='capacity_data_recheck')
        patch={**extra,**patch}
        if 'unit_support_krw' in extra and not re.search(r'전력단가|전기요금',text):patch.pop('tariff',None)
        return old,patch,None
    if not meta['leave_count'] or meta['past']:return old,patch,None
    patch['quantity_mode']='effects_requested';patch.setdefault('view_purpose','effects')
    explicit=re.search(r'(?:그\s*)?('+NUM+r')\s*(?:가구|대|집)',text)
    if explicit:
        patch.update(boiler_quantity=number_value(explicit[1]),bus_quantity=0.,execution_mode='fixed')
    elif re.search(r'그만큼|그\s*가구|그\s*대수|위\s*물량|이\s*물량',text) or not meta['joint_request'] and not any(k.endswith('_minimum_tonnes') or k=='minimum_tonnes' for k in patch):
        doc=prior_result.get('document',{}) if prior_result and prior_result.get('kind')=='capacity' else {}
        quantities=[doc.get('conditional_quantity_upper'),doc.get('requested_plan',{}).get('quantity')]
        choices=['보일러 정확히'+str(q)+'대의 효과로 검토' for q in dict.fromkeys(q for q in quantities if q is not None)]
        old.pop('boiler_quantity',None);old.pop('bus_quantity',None)
        return old,patch,dict(prompt='예산상 지원 상한과 당초 계획은 다를 수 있습니다. 효과를 계산할 설치 시나리오의 대수를 알려주세요. 실제 설치됐다고 간주하지 않습니다.',choices=choices,reason='지원금으로 편성할 수 있는 수량과 효과 평가에 사용할 실행량을 구분합니다.')
    elif meta['joint_request']:patch['execution_mode']='optimize'
    return old,patch,None
