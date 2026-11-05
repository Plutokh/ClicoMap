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


def validate_request(request):return _engine(request).validate_request(request)


def assess(request):return _engine(request).assess(request)


def validate(document):return _engine(document.get('request')).validate(document)


def fiscal_schema(request):
    """Physical response version five preserves its declared fiscal contract."""
    return request.get('base_schema',1) if request.get('schema')==5 else request.get('schema',1)
