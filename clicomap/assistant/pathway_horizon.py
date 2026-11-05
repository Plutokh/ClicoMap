"""Explicit horizon changes; future monthly inputs require a declared scenario."""
from copy import deepcopy
import re


class HorizonQuestion(ValueError):
    choices=['추가 기간은 마지막 12개월 조건 반복', '기간 변경 취소']


def resize(request, text):
    match=re.search(r'(?:평가|계획)\s*기간(?:을|은|는)?\s*(\d+)\s*(년|개월)',text)
    if match is None:return None
    count=int(match[1])*(12 if match[2]=='년' else 1)
    if not 1<=count<=120:raise ValueError('평가기간은 1~120개월입니다.')
    old=request['months']
    if count==old:raise ValueError('현재와 같은 평가기간입니다. 바꿀 기간을 알려주세요.')
    if request.get('schema')==3:raise ValueError('기간을 바꾸려면 계정별 교부액·확정 지급·소멸 월을 새 기간에 맞춰 확인해야 합니다. 기존 재원 조건을 삭제하거나 반복하지 않았습니다. 사업 입력 파일에서 새 기간을 명시할 수 있습니다.')
    if count<request['frozen_months']:raise ValueError('확정된 과거보다 짧게 평가기간을 줄일 수 없습니다.')
    if count<old:
        if any(limit['through_month']>=count for limit in request.get('policy_spend_limits',[])):
            raise ValueError('줄일 기간 밖에 용도별 지출 상한이 있습니다. 상한 기간을 먼저 확인해 주세요. 기존 제약은 삭제하지 않았습니다.')
        if (any(t['month']>=count for t in request['targets'])
            or any(max(r['at_month'],r['from_month'])>=count for r in request['rules'])
            or any(o['month']>=count for o in request['observations'])):
            raise ValueError('줄일 기간 밖에 목표·성과 규칙·관측 기록이 있습니다. 먼저 해당 항목의 새 마감시점을 계획표에서 확인해 주세요. 기록은 삭제하지 않았습니다.')
    elif request.get('policy_spend_limits'):
        raise ValueError('추가 기간의 정책별 지출 상한을 별도로 확인해야 합니다. 사업 입력 파일에서 기간·상한을 명시해 주세요. 기존 상한을 반복하거나 해제하지 않았습니다.')
    elif not re.search(r'추가\s*기간은?\s*마지막\s*12개월\s*조건\s*반복',text):
        raise HorizonQuestion('추가 기간의 월별 예산·단가·설치 상한·참여율·가동률·고정 발주량·물리효과와 배출원 상한은 어떻게 둘까요? '
            '마지막 12개월을 반복하는 가정을 선택하거나 기간별 계획표에서 새 값을 입력할 수 있습니다. 성과 규칙·관측은 반복하지 않습니다.')
    if re.search(r'예산|설치|가동률|참여율',text):
        # Do not silently lose additional instructions in a duration sentence.
        raise ValueError('평가기간 변경을 먼저 확정하고 예산·설치 조건을 이어서 변경해 주세요.')
    def series(values):
        if count<=old:return values[:count]
        period=min(12,old)
        return values+[(values[-period:])[(i-old)%period] for i in range(old,count)]
    r=deepcopy(request)
    r['months']=count
    r['budget_krw']=series(r['budget_krw'])
    for p in r['policies']:
        for name in ('capacity','participation','capex_krw','opex_krw','duty','orders'):
            p[name]=series(p[name])
        if 'fixed_opex_krw' in p:p['fixed_opex_krw']=series(p['fixed_opex_krw'])
        if 'monthly_effects_kg' in p:
            p['monthly_activity']=series(p['monthly_activity'])
            for pollutants in p['monthly_effects_kg'].values():
                for species,values in pollutants.items():
                    if values is not None:pollutants[species]=series(values)
    for bound in r['source_limits']:bound['monthly_kg']=series(bound['monthly_kg'])
    for meta in r['provenance'].get('derived_delivery_bounds',{}).values():meta['capacity_mask']=series(meta['capacity_mask'])
    if count>old:
        r['provenance'].setdefault('conversation_assumptions',[]).append(
            f'{old}→{count}개월 연장: 마지막 {min(12,old)}개월의 월별 입력 반복을 사용자가 선택한 미래 가정. 재고·수명·효과 함수는 유지. 규칙·관측은 반복하지 않음.')
    return r
