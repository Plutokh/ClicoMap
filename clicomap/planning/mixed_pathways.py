"""Combine public reference policies and declared policies without inventing data."""
from copy import deepcopy


def combine(public_request, declared_policies):
    request = deepcopy(public_request)
    if request['cost_scope'] != 'public_support':
        raise ValueError('공개 참고 후보와 함께 비교하려면 같은 공공지원 지출 범위가 필요합니다.')
    if not declared_policies:
        raise ValueError('직접 설계할 사업을 하나 이상 입력하세요.')
    public_ids = {p['id'] for p in request['policies']}
    cases = list(request['policies'][0]['effects_annual_kg'])
    for raw in declared_policies:
        p = deepcopy(raw)
        if p['id'] in public_ids or p.get('domain') != 'user_design':
            raise ValueError('직접 설계 사업의 ID는 공개 후보와 달라야 합니다.')
        if set(p['effects_annual_kg']) != {'declared'}:
            raise ValueError('직접 입력 후보에는 명시한 단일 효과값이 필요합니다.')
        # A single user-declared value is held fixed in each public reference
        # case; it does not acquire the public candidate's uncertainty range.
        values = p['effects_annual_kg']['declared']
        p['effects_annual_kg'] = {case: deepcopy(values) for case in cases}
        p['effect_basis'] += ' / 직접 입력한 효과는 모든 공개 참고 경우에서 동일하다는 가정; 자체 불확실성 미평가.'
        p['cost_basis'] += ' / 다른 후보와 같은 공공지원 지출 범위로 입력한 값.'
        request['policies'].append(p)
        public_ids.add(p['id'])
    request['provenance']['kind'] = 'mixed_public_and_declared'
    request['provenance']['mixed_note'] = '공개 참고 후보와 사용자가 제시한 미검증 후보를 결합. 직접 입력 수치는 공개자료가 아니며 경우별 동일 가정.'
    return request
