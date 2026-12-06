"""Literal goal and deadline edits, preserving other declared constraints."""
import re

from .conversation_parse import SPECIES_PATTERNS
from .extraction_grounding import MONEY_NUM
from . import pathway_year_targets


DECLARED_OBJECTIVES = 'conversation_declared_objectives'
_PRIOR_DISCOUNT_RATE = 'pre_nominal_discount_rate'
_PRESENT_VALUE = re.compile(r'현재\s*가치|할인\s*(?:지출|비용|금액|기준)')
_COST = re.compile(r'사업\s*비|비용|지출|지원금|보조금|예산')
_COST_MINIMUM = re.compile(r'최소\s*(?:비용|지출|지원금)|(?:사업비|비용|지출|지원금).*최소|가장\s*적은\s*(?:공공지원금|지원금|비용|예산)')
_VALUE_CHANGE = re.compile(r'최소|가장\s*적게|제일\s*적게|가장\s*싸게|바꿔|변경해|전환해|다시\s*계산')
_PERCENT = r'(?P<percent>[-−+]?\d+(?:\.\d+)?)\s*%'
_DISCOUNT_RATE = re.compile(r'할인\s*율\s*(?:은|는|이|가|을|를|:|=)?\s*'+_PERCENT)
_FOLLOWUP_RATE = re.compile(r'(?:해주세요|해\s*줘|바꿔(?:\s*줘)?|해\s*주세요)[.!?]?\s+'+_PERCENT+r'\s*(?:로|이요|예요|입니다)?[.!?]?\s*$')
_PAST_NOMINAL = re.compile(r'명목(?:\s*(?:기준|비용|금액|지출|지원금|사업비))?\s*(?:은|는|이|가)?\s*(?:말고|대신|아니라)')


class TargetQuestion(ValueError):
    choices=['기한까지 누적 감축 목표', '마감 월 한 달의 감축 목표']


def comparison_direction(text):
    maximum=bool(re.search(r'감축.*최대|최대.*감축',text))
    minimum=bool(_COST_MINIMUM.search(text) or _PRESENT_VALUE.search(text) and _VALUE_CHANGE.search(text)
                 or _COST.search(text) and re.search(r'가장\s*적게\s*들게|제일\s*적게\s*들게',text))
    return maximum,minimum


def _rate_mentions(text):
    rates=list(_DISCOUNT_RATE.finditer(text))
    if not rates and _PRESENT_VALUE.search(text) and (trailing:=_FOLLOWUP_RATE.search(text)):
        rates.append(trailing)
    return rates


def _cost_discount(request,text,rates):
    explicit=float(rates[0]['percent'].replace('−','-'))/100 if rates else None
    if explicit is not None and not 0<=explicit<=1:
        raise ValueError('연 할인율은 0%에서 100% 사이의 한 값으로 알려주세요.')
    current=request['discount_rate']
    history=request['provenance']
    if '명목' in text:
        if _PRESENT_VALUE.search(text) or explicit not in (None,0):
            raise ValueError('명목 합계와 할인한 현재가치 중 하나를 비교 기준으로 알려주세요.')
        if current>0:
            history[_PRIOR_DISCOUNT_RATE]=current
        return 0.
    if explicit is not None:
        return explicit
    if _PRESENT_VALUE.search(text) and current==0:
        if previous:=history.get(_PRIOR_DISCOUNT_RATE):
            return previous
        raise ValueError('이 계획에 저장된 양의 할인율이 없습니다. 현재가치 계산에 쓸 연 할인율을 알려주세요. 예를 들어 연 할인율 3.5%라고 적어 주세요.')
    return current


def _mass_target(text):
    return bool(re.search(r'목표|최소|누적|이상',text) and re.search(r'\d\s*(?:kg|톤|t\b)',text,re.I))


def recognizes(text):
    return any(comparison_direction(text)) or _mass_target(text) or pathway_year_targets.recognizes(text)


def comparison_clauses(text):
    """Keep the names in a goal clause separate from the names in its floors."""
    parts=re.split(r'(?<=하되)\s+|(?<=하면서)\s+',text)
    return parts if len(parts)>1 and any(comparison_direction(parts[0])) else [text]


def _mode_key(plan):
    return f"pathway_objective:{plan['region']}:{plan['start']}"


def mode_label(plan):
    if plan['mode']=='min_cost':
        scope='공공지원금' if plan['cost_scope']=='public_support' else '전체 사업비'
        return ('명목 ' if not plan['discount_rate'] else '할인 ') + scope + ' 최소화'
    if plan['mode']=='evaluate':
        return '지정 실행계획의 비용·감축 계산'
    return plan['goal']+' 누적 직접 감축 최대화'


def input_values(plan):
    from .pathway_target_removal import input_values as removed_inputs
    from .pathway_target_adjustment import input_values as adjusted_inputs
    from .pathway_target_deadline import input_values as deadline_inputs

    values={_mode_key(plan):mode_label(plan), **removed_inputs(plan), **adjusted_inputs(plan), **deadline_inputs(plan)}
    if plan['mode']=='min_cost':
        values[_mode_key(plan)+'_basis']=plan['discount_rate']
    return values


def verification_rows(before, after, quote, *, scope_quote=None):
    rows=pathway_year_targets.verification_rows(before,after,quote,scope_quote=scope_quote)
    if any(comparison_direction(quote)):
        row=dict(key=_mode_key(after),value=mode_label(after),label='비교 기준',quote=quote)
        if scope_quote:row.update(scope_quote=scope_quote,basis_confirmation=True)
        rows.append(row)
        if after['mode']=='min_cost' and (mention:=_rate_mentions(quote)):
            rows.append(dict(key=_mode_key(after)+'_basis',value=after['discount_rate'],label='연 할인율',quote=mention[0][0]))
    return rows


def edit_objective(request,text,*,allow_empty_goal=False):
    maximum,minimum=comparison_direction(text)
    yearly=pathway_year_targets.recognizes(text)
    target=_mass_target(text)
    if not (maximum or minimum or target or yearly):return None
    from .pathway_target_adjustment import relative_value

    if relative_value(text):
        raise ValueError('증감이나 배수는 기준이 되는 기존 감축 목표가 있어야 합니다. 해당 목표와 범위를 알려주세요.')
    if re.search(r'(?<![A-Za-z])CO(?:2|₂)(?!\d)|이산화탄소|탄소당량',text,re.I):
        raise ValueError('CO₂ 감축 목표를 평가하려면 별도 온실가스 배출계수가 필요합니다. 현재 실행계획에서는 직접 대기오염물질의 목표를 kg 또는 톤으로 설정할 수 있어요.')
    if re.search(r'생애|사회적|건강|편익|B/C|순현재|형평|취약|농도|µg|μg',text,re.I):
        raise ValueError('이 실행계획은 평가창 안의 직접 배출과 재정 지출을 비교합니다. 요청한 생애비용·농도·건강·형평 기준은 별도 근거와 계산으로 구분해야 하므로 기존 목표를 바꾸지 않았습니다.')
    rates=_rate_mentions(text) if minimum else []
    if len(rates)>1:
        raise ValueError('비교에 적용할 연 할인율 하나만 알려주세요.')
    target_text=text if not rates else text[:rates[0].start()]+' '+text[rates[0].end():]
    if '%' in target_text:
        raise ValueError('비율 목표에는 같은 범위의 기준 배출량이 필요합니다. 이번 계획의 최소 감축 목표는 kg·톤과 마감 월로 알려주세요.')
    if re.search(r'지원금|보조금|공공\s*예산',text) and request['cost_scope']!='public_support':
        raise ValueError('현재 단가는 전체 사업비 범위입니다. 지원금 비율·한도 근거를 확인한 공공지원금 계획과 구분해야 합니다.')
    if minimum and re.search(r'총\s*사업비|민간\s*부담|전체\s*(?:사업비|비용)',text) and request['cost_scope']=='public_support':
        raise ValueError('전체 사업비를 최소화하려면 설치비와 운영비를 확인해야 합니다. 공개 참고의 공공지원금으로 전체 사업비를 대신 계산할 수 없어요.')
    cost_text=_PAST_NOMINAL.sub('',text) if minimum and _PRESENT_VALUE.search(text) else text
    if re.search(r'말고|아니라|제외|취소|하지\s*마',cost_text):
        raise ValueError('최종 적용할 목표 조건을 알려주세요. 기존 목표는 유지했습니다.')
    species=[s for s,pattern in SPECIES_PATTERNS.items() if re.search(r'(?<![A-Za-z])(?:'+pattern+r')(?![A-Za-z0-9])',text,re.I)]
    annual_updates,annual_defaults=pathway_year_targets.parse(request,text) if yearly else ({},{})
    if yearly and not species:species=list(dict.fromkeys([*(s for s,_,_ in annual_updates),*annual_defaults]))
    if not species and not (yearly or target) and (allow_empty_goal or minimum and request['targets']):
        species=[request['goal']]
    if not species:raise ValueError('목표 물질을 알려주세요. NOx·SOx·PM2.5 등 연결한 9종을 구분합니다.')
    if re.search(r'(?<![A-Za-z\d.])'+MONEY_NUM+r'\s*원',text):
        raise ValueError('목표 전환을 먼저 확인하고 예산 금액을 별도 문장으로 변경해 주세요.')
    if maximum and minimum:raise ValueError('예산 내 감축 최대화와 목표 달성 최소비용 중 이번 비교의 기준을 알려주세요.')
    if maximum and len(species)!=1:raise ValueError('최대화할 우선 물질 하나를 알려주세요. 다른 물질은 최소 감축 목표로 함께 제약할 수 있습니다.')
    if yearly:
        pathway_year_targets.apply(request,annual_updates,annual_defaults)
    elif target:
        from .pathway_edits import month_indices
        cumulative=bool(re.search(r'누적|기한까지',text))
        monthly=bool(re.search(r'마감\s*월\s*한\s*달|월간|당월',text))
        if cumulative==monthly:raise TargetQuestion('목표량은 기한까지의 누적 감축인가요, 마감 월 한 달의 감축인가요?')
        if re.search(r'매월|매년',text):raise ValueError('반복 목표는 각 마감 월을 나눠 입력해 주세요. 연간 합계와 전체 누적을 구분합니다.')
        calendar=re.sub(r'(20\d{2})\s*년\s*말',r'\1년 12월',text)
        indices=[request['months']-1] if re.search(r'계획\s*종료|평가\s*종료|마지막\s*달',text) else month_indices(calendar,request)
        if len(indices)!=1:raise ValueError('목표의 마감 월 하나를 알려주세요.')
        if indices[0]<request['frozen_months']:raise ValueError('확정된 과거 목표를 변경하지 않습니다. 미래 마감 월을 지정해 주세요.')
        found=[]
        for s in species:
            pattern=r'(?:'+SPECIES_PATTERNS[s]+r')\s*(?:을|를|은|는)?\s*(?:누적|월간|당월)?\s*(?:최소\s*)?(?:감축\s*)?(?:목표\s*)?(-?\d+(?:\.\d+)?)\s*(kg|톤|t\b)'
            values=list(re.finditer(pattern,text,re.I))
            if len(values)!=1:raise ValueError(s+' 목표량 하나를 kg 또는 톤 단위로 알려주세요.')
            mass=float(values[0][1])*(1 if values[0][2].lower()=='kg' else 1000)
            if mass<0:raise ValueError('최소 순감축 목표는 0kg 이상입니다. 증가 허용량은 별도 배출원 조건에서 확인해 주세요.')
            found.append(dict(month=indices[0],species=s,minimum_kg=mass,kind='cumulative' if cumulative else 'monthly'))
        if len(re.findall(r'-?\d+(?:\.\d+)?\s*(?:kg|톤|t\b)',text,re.I))!=len(found):
            raise ValueError('목표 질량이 여러 개입니다. 각 물질의 최종 목표량 하나를 알려주세요.')
        for update in found:
            request['targets']=[t for t in request['targets'] if (t['species'],t['month'],t['kind'])!=(update['species'],update['month'],update['kind'])]
            request['targets'].append(update)
    if minimum:
        if not request['targets'] and not allow_empty_goal:raise ValueError('최소비용 비교에는 목표 물질·감축량·마감 월이 필요합니다.')
        request['mode']='min_cost'
        request['discount_rate']=_cost_discount(request,cost_text,rates)
    elif maximum:request['mode']='max_reduction'
    if (maximum or minimum) and len(species)==1:request['goal']=species[0]
    request['provenance'][DECLARED_OBJECTIVES]=True
    return request
