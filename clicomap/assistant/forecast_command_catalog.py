"""Enumerate source-grounded scalar operations before the LLM selects them."""
from fractions import Fraction

from .forecast_command_evidence import options, scalar
from .forecast_response_weight_question import caption


def build(text,previous,doc):
    from .forecast_weight_command import _budget

    quotes,bases,fragments=options(text)
    fields=['response_weight_ratio']+(['budget_krw'] if previous.get('notice_weight') else [])
    candidates=[]
    seen=set()
    for field in fields:
        for quote in quotes:
            for mode in ('absolute','scale'):
                for basis in (bases if mode=='scale' else ['']):
                    item=dict(field=field,mode=mode,quote=quote,basis_quote=basis)
                    try:
                        value,span=scalar(text,item)
                        if mode=='scale':
                            base=_budget(doc,previous) if field=='budget_krw' else previous.get('ratio')
                            if base is None:continue
                            value*=Fraction(base)
                        key=(field,mode,quote,value)
                        if key in seen:continue
                        seen.add(key)
                    except (ValueError,TypeError,KeyError,ZeroDivisionError):
                        continue
                    candidates.append(dict(id=f'change_{len(candidates)+1}',**item,
                        resulting_value=caption(value),unit='원' if field=='budget_krw' else '배'))
    return candidates,fragments


def expand(value,candidates,schema):
    from . import provider

    if not provider._matches_schema(value,schema):
        raise provider.ProviderError('schema_mismatch')
    selected=value['change_ids']
    if len(selected)!=len(set(selected)) or len(selected)>2:
        raise provider.ProviderError('schema_mismatch')
    by_id={row['id']:row for row in candidates}
    if any(identifier not in by_id for identifier in selected):
        raise provider.ProviderError('schema_mismatch')
    result={key:item for key,item in value.items() if key!='change_ids'}
    result['changes']=[{key:by_id[identifier][key] for key in ('field','mode','quote','basis_quote')} for identifier in selected]
    return result
