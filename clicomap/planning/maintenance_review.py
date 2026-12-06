"""Evaluate shared maintenance costs, observation coverage and budget protection."""

from math import isfinite


KIND = 'maintenance_review'
KEEP_FIXED = '이탈 후 공동 고정비 유지'
EQUAL_SHARE = '활성 참여 업체가 고정비 균등 분담'
MATCHED = '같은 업체·기간의 서로 겹치지 않는 기록'
SPECIES = ('NOx','SO2','PM2.5','PM10','총먼지','CO','VOC')
INPUTS = {
    'business_count':('처음 참여 업체 수','곳',1,100_000),
    'exits':('중도 이탈 업체 수','곳',0,100_000),
    'months':('평가 기간','개월',1,120),
    'completed':('이탈 전 완료 개월 수','개월',0,120),
    'fixed':('월 공동 정비 고정비','원/월',0,1e12),
    'fixed_after':('이탈 후 월 공동 정비 고정비','원/월',0,1e12),
    'variable':('공통 업체당 월 변동비','원/곳·월',0,1e12),
    'down_before':('기준 업체당 월평균 설비 정지일','일/곳·월',0,31),
    'down_after':('이탈 후 업체당 월평균 설비 정지일','일/곳·월',0,31),
    'checked':('점검표 있는 가동 업체·일','곳·일',0,1e9),
    'unchecked':('점검표 없는 가동 업체·일','곳·일',0,1e9),
    'checked_mean':('점검표 있는 날 평균 배출량','kg/곳·일',0,1e7),
    'unchecked_mean':('점검표 없는 날 평균 배출량','kg/곳·일',0,1e7),
    'unchecked_low':('점검표 없는 날 평균 하한','kg/곳·일',0,1e7),
    'unchecked_high':('점검표 없는 날 평균 상한','kg/곳·일',0,1e7),
    'eligible':('적격 소규모 업체 수','곳',0,100_000),
    'budget':('지원 가능 공공예산','원',0,1e13),
    'floor':('소규모 업체당 최소 보장액','원/곳',1,1e12),
    'limit_krw':('업체당 지원 한도','원/곳',0,1e12),
}
COHORT = ('business_count','exits','months','completed','fixed','fixed_after','variable','down_before','down_after')
SAMPLING = ('checked','unchecked','checked_mean','unchecked_mean','unchecked_low','unchecked_high')
SUPPORT = ('eligible','budget','floor','limit_krw')


def dropout(fields):
    work = {}
    count = fields.get('business_count')
    exits = fields.get('exits')
    months = fields.get('months')
    completed = fields.get('completed') if exits else months if exits==0 else None
    if None in (count,exits):
        return work
    remaining = count-exits
    work['remaining'] = remaining
    if None in (months,completed):
        return work
    after = months-completed
    work.update(before_months=completed,after_months=after)
    fixed = fields.get('fixed')
    fixed_after = fields.get('fixed_after',fixed if fields.get('keep_fixed') else None)
    variable = fields.get('variable')
    if None not in (fixed,variable) and (not after or fixed_after is not None):
        fixed_after = fixed if not after else fixed_after
        work['old_program'] = months*(fixed+count*variable)
        work['new_program'] = completed*(fixed+count*variable)+after*(fixed_after+remaining*variable)
        if fields.get('equal_share'):
            old_per_month,new_per_month = fixed/count+variable,fixed_after/remaining+variable
            old_per_firm = months*old_per_month
            new_per_firm = completed*old_per_month+after*new_per_month
            work.update(old_per_month=old_per_month,new_per_month=new_per_month,
                        old_per_firm=old_per_firm,new_per_firm=new_per_firm,cost_difference=new_per_firm-old_per_firm)
    down_before,down_after = fields.get('down_before'),fields.get('down_after')
    if down_before is not None and (not after or down_after is not None):
        rate_after = down_before if not after else down_after
        before_days = months*down_before
        after_days = completed*down_before+after*rate_after
        work.update(old_downtime=before_days,new_downtime=after_days,downtime_difference=after_days-before_days,
                    cohort_downtime_difference=remaining*(after_days-before_days))
    return work


def sampling(fields):
    first,second = fields.get('checked'),fields.get('unchecked')
    if None in (first,second) or not first+second:
        return {}
    total = first+second
    work = dict(checked=first,unchecked=second,coverage=100*first/total)
    if not fields.get('matched') or not fields.get('species'):
        return work
    checked = fields.get('checked_mean')
    unchecked = fields.get('unchecked_mean')
    if (not first or checked is not None) and (not second or unchecked is not None):
        weighted = (first*(checked or 0)+second*(unchecked or 0))/total
        work['weighted'] = weighted
        if first:
            work['bias'] = checked-weighted
    elif first and checked is not None and {'unchecked_low','unchecked_high'}<=fields.keys():
        low,high = fields['unchecked_low'],fields['unchecked_high']
        work['weighted_range'] = [(first*checked+second*value)/total for value in (low,high)]
        work['bias_range'] = [checked-value for value in reversed(work['weighted_range'])]
    return work


def allocation(fields):
    cap = fields.get('limit_krw')
    floor = fields.get('floor')
    count = fields.get('eligible')
    money = fields.get('budget')
    work = {}
    if floor is None or count is None:
        return work
    reserve = floor*count
    work['reserve'] = reserve
    cap_conflict = bool(count and cap is not None and cap<floor)
    if money is not None:
        work['shortfall'] = max(0,reserve-money)
        if cap is not None:
            work['covered'] = 0 if cap_conflict else min(count,money//floor)
        else:
            work['affordable'] = min(count,money//floor)
    if cap is not None:
        work['cap_conflict'] = cap_conflict
    return work


def assess(fields):
    for key,(label,unit,lower,upper) in INPUTS.items():
        if key not in fields:
            continue
        value = fields[key]
        integer = unit in ('곳','개월','곳·일') or unit.startswith('원')
        if type(value) not in (int,float) or not isfinite(value) or not lower<=value<=upper or integer and value!=int(value):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if fields['mode']=='dropout':
        if 'business_count' in fields and fields.get('exits',0)>=fields['business_count']:
            raise ValueError('남은 업체의 비용을 비교하려면 이탈 후 업체가 한 곳 이상이어야 합니다.')
        if 'months' in fields and fields.get('completed',0)>fields['months']:
            raise ValueError('이탈 전 개월 수가 평가 기간을 넘습니다.')
        return dropout(fields)
    if fields['mode']=='sampling':
        if fields.get('species') not in (None,*SPECIES):
            raise ValueError('점검표 유무별로 같은 물질을 지정하세요.')
        if fields.get('unchecked_low',0)>fields.get('unchecked_high',1e7):
            raise ValueError('비점검 평균의 하한과 상한을 확인해 주세요.')
        return sampling(fields)
    if fields['mode']=='access':
        if 'business_count' in fields and fields.get('eligible',0)>fields['business_count']:
            raise ValueError('이번 참여 업체 중 적격 업체 수를 알려주세요. 처음 참여 업체 수를 넘을 수 없습니다.')
        return allocation(fields)
    raise ValueError('중도 이탈, 점검 기록, 최소 지원 예산 중 비교할 범위를 확인해 주세요.')


def missing(fields):
    if fields['mode']=='dropout':
        keys = [key for key in ('business_count','exits','months') if key not in fields]
        if fields.get('exits') and 'completed' not in fields:
            keys.append('completed')
        if not keys:
            after = fields.get('exits') and fields['completed']<fields['months']
            keys = [key for key in ('fixed','variable','down_before') if key not in fields]
            if after and not fields.get('keep_fixed') and 'fixed_after' not in fields:
                keys.append('fixed_after')
            if after and 'down_after' not in fields:
                keys.append('down_after')
            if not fields.get('equal_share'):
                keys.append('equal_share')
        choices = ([KEEP_FIXED] if 'fixed_after' in keys else []) + ([EQUAL_SHARE] if 'equal_share' in keys else [])
    elif fields['mode']=='sampling':
        if fields.get('checked')==fields.get('unchecked')==0:
            return ['checked','unchecked'],'가동 업체·일이 모두 0이라 전체 평균을 구할 수 없습니다. 비교 기간과 가동 기록을 확인해 주세요.',[]
        keys = [key for key in ('checked','unchecked','species') if key not in fields]
        if fields.get('checked',1)>0 and 'checked_mean' not in fields:
            keys.append('checked_mean')
        if fields.get('unchecked',1)>0 and 'unchecked_mean' not in fields and not {'unchecked_low','unchecked_high'}<=fields.keys():
            keys.append('unchecked_mean')
        if {'checked','unchecked'}<=fields.keys() and not fields.get('matched'):
            keys.append('matched')
        choices = [MATCHED] if 'matched' in keys else []
    else:
        keys = [key for key in SUPPORT if key not in fields]
        choices = []
    if not keys:
        return [],None,[]
    labels = {'species':'대상 배출물질', 'equal_share':'활성 업체의 고정비 분담 규칙', 'matched':'동일 업체·기간과 기록의 중복 여부'}
    names = ', '.join(labels[key] if key in labels else f'{INPUTS[key][0]} ({INPUTS[key][1]})' for key in keys)
    return keys, f'확인할 입력은 {names}입니다.',choices
