"""Pure document transitions; callers own session and widget synchronization."""
from copy import deepcopy
from .contracts import PLAN_KEYS, PlanningRequest, PlanKey
from .drafts import document_mode


def copy_alternative(draft: PlanningRequest, source: PlanKey, target: PlanKey) -> PlanningRequest:
    if source not in PLAN_KEYS or target not in ('A', 'B'):
        raise ValueError('기준/A/B에서 A 또는 B로 복사해 주세요.')
    result = deepcopy(draft)
    active = source != 'reference' or draft['reference_mode'] == 'planned'
    if draft['workflow'] == 'research':
        result['reductions'][target] = draft['reductions'][source] if active else 0.
    else:
        result['plans'][target] = deepcopy(draft['plans'][source]) if active else []
        if 'multi_species' in result:
            result['multi_species']['profiles'][target] = deepcopy(draft['multi_species']['profiles'][source]) if active else []
    if target == 'B':
        result['b_enabled'] = True
    return result


def replace_document(documents, document):
    """Replace only the imported mode; the caller validates the file first."""
    result = deepcopy(documents)
    result[document_mode(document['draft'])] = deepcopy(document)
    return result


def update_draft(document, draft: PlanningRequest):
    """Keep the previous calculation as an explicit, potentially stale snapshot."""
    result = deepcopy(document)
    result['draft'] = deepcopy(draft)
    return result
