"""Version routing: old plans keep their original numerical contract."""
from . import policy_pathways as v1

months=v1.months
SPECIES=v1.SPECIES


def _engine(request):
    if isinstance(request,dict) and request.get('schema')==5:
        from . import policy_pathways_v5
        return policy_pathways_v5
    if isinstance(request,dict) and request.get('schema')==4:
        from . import policy_pathways_v4
        return policy_pathways_v4
    if isinstance(request,dict) and request.get('schema')==3:
        from . import policy_pathways_v3
        return policy_pathways_v3
    if isinstance(request,dict) and request.get('schema')==2:
        from . import policy_pathways_v2
        return policy_pathways_v2
    return v1


def _check_support_windows(request):
    provenance=request.get('provenance') if isinstance(request,dict) else None
    windows=provenance.get('support_windows') if isinstance(provenance,dict) else None
    if not windows:return request
    clock=months(request['start'],request['months'])
    for policy in request['policies']:
        if policy['id'] not in windows:continue
        opened=set(windows[policy['id']]['months'])
        for index,month in enumerate(clock):
            if index>=request['frozen_months'] and month not in opened and (policy['capacity'][index] or policy['orders'][index]):
                raise ValueError(f"{policy['name']} {month}은 신규 지원이 닫힌 월입니다. 지원 가능 월부터 바꿔 주세요.")
    return request


def validate_request(request):return _check_support_windows(_engine(request).validate_request(request))


def assess(request):return _engine(request).assess(_check_support_windows(request))


def validate(document):return _engine(_check_support_windows(document.get('request'))).validate(document)


def fiscal_schema(request):
    """Physical response version five preserves its declared fiscal contract."""
    return request.get('base_schema',1) if request.get('schema')==5 else request.get('schema',1)
