"""Literal new-vintage response edits; never make up an existing-asset change."""
from copy import deepcopy
from functools import wraps
import re

from clicomap.planning.policy_pathways_v5 import legacy,preserve,response,wrap


class ScopeRequired(ValueError):
    choices=['신규 설치분만','변경 취소']


def preserve_response(function):
    """Apply an existing fiscal editor while retaining independent response data."""
    @wraps(function)
    def apply(request,*args,**kwargs):
        if request.get('schema')!=5:return function(request,*args,**kwargs)
        updated=function(legacy(request),*args,**kwargs)
        return preserve(request,updated) if updated is not None else None
    return apply


def edit_response(request,text):
    from .pathway_intake import TIMING
    from .pathway_edits import selected_policies,UnsplitChanges
    from clicomap.planning.pathway_service import months
    if re.search(r'효과\s*(?:지연|시차)|시간상수',text) and re.search(r'(?<!\d)[-−]\s*\d',text):
        raise ValueError('효과 지연·상승 시간상수는0 이상이어야 합니다. 음수의 부호를 제거하지 않았습니다.')
    if re.search(r'효과\s*(?:지연|시차)\s*(?:은|는|이|가|을|를|:)?\s*\d+\.\d+',text):
        raise ValueError('효과 지연은 정수 개월로 알려주세요. 소수의 일부를 적용하지 않았습니다.')
    matches=[(field,m) for field in ('lag_months','ramp_months') for m in re.finditer(TIMING[field],text)]
    if not matches:return None
    base=legacy(request) if request.get('schema')==5 else request
    policies=selected_policies(text,base)
    explicit=bool(re.search(r'신규\s*(?:설치분?|발주분?|지원분?|설비|자산)|새로\s*(?:설치|발주|지원)',text))
    ids={p['id'] for p in policies}
    scoped=explicit or base['frozen_months'] or any(p['existing'] for p in policies) or any(p['policy'] in ids for p in request.get('cohort_response',[]))
    if not scoped:return None
    if re.search(r'말고|아니라|취소|하지\s*마',text):raise ValueError('최종 적용할 신규 설치분의 조건만 다시 알려주세요. 이전 변경은 적용하지 않았습니다.')
    if (len(matches)!=len({field for field,_ in matches}) or any(re.search(TIMING[f],text) for f in TIMING if f not in ('lag_months','ramp_months'))
        or re.search(r'예산|가동률|참여율|지출|상한|적격\s*재고|설치\s*(?:중단|재개)|목표|최소|최대|이상|이하|약\s*\d|\d\s*(?:~|[-–])\s*\d|[-−]\s*\d',text)):
        raise UnsplitChanges('효과 지연·상승 조건과 다른 변경 또는 값의 범위는 나눠 알려주세요. 숫자·기존 설비 조건을 임의로 바꾸지 않았습니다.')
    clock=months(base['start'],base['months'])
    if not explicit:
        raise ScopeRequired('기존 설비와 확정 발주의 효과 조건을 유지하고 신규 설치분만 바꿀까요? 「신규 설치분만」을 선택하면 '+(clock[base['frozen_months']]+' 이후 발주분' if base['frozen_months']<len(clock) else '평가 기간 이후의 새 계획')+'부터 적용합니다. 다른 시작 월은 예: 2028년1월부터 신규 설치분만이라고 알려주세요.')
    if re.search(r'기존\s*(?:설비|장치|설치분|자산)?\s*(?:도|까지|포함|함께)|기존과\s*신규|신규와\s*기존|모든\s*설비',text):
        raise ValueError('기존 설비와 신규 설치분을 함께 바꾸지 않았습니다. 이번 변경은 기존 조건을 유지한 신규 발주분의 지연·상승 조건을 지원합니다.')
    dates=list(re.finditer(r'(20\d{2})\s*년\s*(\d{1,2})\s*월',text))
    if len(dates)>1 or re.search(r'매년|해마다|\d+\s*개월\s*마다|첫해|둘째|셋째|년차|부터.*까지|한\s*달만',text):
        raise ValueError('신규 발주분의 효과 조건이 바뀌기 시작하는 연도·월 하나를 알려주세요. 반복 월이나 한시 구간을 무기한 조건으로 바꾸지 않았습니다.')
    first=base['frozen_months']
    if dates:
        date=dates[0]
        if not re.match(r'\s*(?:부터|이후)',text[date.end():]):raise ValueError('해당 월만인가요, 그 월 이후 발주분인가요? 예: 2028년1월부터 신규 설치분만이라고 알려주세요.')
        label=f'{date[1]}-{int(date[2]):02d}'
        if label not in clock:raise ValueError('효과 조건의 적용 발주 월이 평가 기간 밖입니다.')
        first=clock.index(label)
    if first>=len(clock):raise ValueError('평가 기간 전체가 확정되어 있습니다. 새로운 발주분의 평가 기간부터 구분해 주세요.')
    if first<base['frozen_months']:raise ValueError('확정된 과거 발주분의 효과 조건을 소급 변경하지 않습니다. 이후 신규 발주 월을 알려주세요.')
    values={field:float(m[1]) if field=='ramp_months' else int(m[1]) for field,m in matches}
    original=deepcopy(request);profiles=deepcopy(request.get('cohort_response',[]))
    for policy in policies:
        before=response(original,policy,first) if original.get('schema')==5 else {k:policy[k] for k in ('lag_months','ramp_months')}
        quote='사용자 신규 발주 시나리오 · '+text
        for old in profiles:
            if old['policy']==policy['id'] and old['from_month']>first:
                old.update(values);old['basis']+=' / '+quote
        profiles=[p for p in profiles if (p['policy'],p['from_month'])!=(policy['id'],first)]
        profiles.append(dict(policy=policy['id'],from_month=first,**{**before,**values},basis=quote))
    r=wrap(base,sorted(profiles,key=lambda p:(p['policy'],p['from_month'])))
    note=clock[first]+' 이후 신규 발주분만: '+text+' / 기존 설비·이전 발주분의 조건 유지'
    r['provenance'].setdefault('conversation_assumptions',[]).append(note)
    return r,note
