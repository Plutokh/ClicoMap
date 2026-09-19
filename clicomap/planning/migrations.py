"""Legacy file migration; never overwrite the original calculation record."""
from copy import deepcopy
from datetime import date
from .drafts import new_draft
from .documents import make_document

def migrate_v3(old, codes):
    """Keep legacy complete packages, dates and manual assumptions, without inventing results."""
    required = {'policies', 'reference_policies', 'base_year', 'evaluation_date', 'pollutant'}
    if not required <= set(old):
        raise ValueError('이전 형식 파일에 정책·기준연도·평가일·물질이 필요합니다.')
    targets = [c for p in old['policies'] for c in p['targets']]
    d = new_draft('emissions', targets[0] if targets else codes[0], old['base_year'])
    d['plans'].update(A=deepcopy(old['policies']), reference=deepcopy(old['reference_policies']))
    d['reference_mode'] = 'planned' if old['reference_policies'] else 'none'
    d['year'] = date.fromisoformat(old['evaluation_date']).year
    window = old.get('evaluation_period') or {'start': old['evaluation_date'], 'end': old['evaluation_date']}
    d.update(period_mode='custom', start=window['start'], end=window['end'])
    pathway = old.get('reference_pathway', {})
    d.update(activity=pathway.get('activity_growth_pct', 0.), factor=pathway.get('emission_factor_growth_pct', 0.))
    for old_key, key in [('pollutant', 'pollutant'), ('sensitivity', 'sensitivity'),
                         ('spillover_ratio', 'spill'), ('max_km', 'max_km'), ('decay_km', 'decay_km'),
                         ('background_case', 'background')]:
        if old_key in old:
            d[key] = old[old_key]
    return make_document(d)
