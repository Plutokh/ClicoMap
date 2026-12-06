"""Typed effect and pollutant edits when resuming a native short comparison."""

import re

from . import short_comparison as paired


OWNER_PROMPT='말씀하신 감축률은 차량, 사업장, 두 정책 모두 중 어디에 적용할까요?'
_EFFECT_OWNER=re.compile(r'(차량|자동차|도로|사업장|공장|산업|두\s*(?:정책|후보|대안)(?:\s*모두)?|양쪽|둘\s*다|모두)'
                         r'(?:\s*(?:에만|에|만요|만|으로요?|이요|요))?(?:\s*적용(?:해\s*줘|해주세요|해요|으로)?)?[.!?]?')


def supported(result):
    if result['kind']!='comparison':
        return False
    doc=result['document']
    if doc['kind']!='integrated_policy_comparison' or doc['request']['group']!='short':
        return False
    return (paired.active(result['adapter_request']['fields']) or
            {row['id'] for row in paired.requested_rows(doc['request'])}=={paired.VEHICLE,paired.INDUSTRY})


def intake(text,regions,today,expected,*,opening=False,selected=()):
    from .conversation_parse import LABELS,RATE_FIELDS,local,validate
    from .extraction_grounding import positive_species
    from .policy_assessment_pair_calendar import scoped_activity

    _,patch,issues=local(text,regions,today=today,traffic_context=True)
    activity,scoped_issues=scoped_activity(text)
    quotes={}
    for key,(value,quote) in activity.items():
        patch.setdefault(key,value)
        if patch[key]==value:
            quotes[key]=quote
    anchored,reply_issues=paired.bind_effect_reply(text,patch,expected)
    quotes.update(anchored)
    rates=RATE_FIELDS|{'activity_pct','vehicle_activity_pct','industrial_activity_pct','reduction_pct','industrial_reduction_pct'}
    errors=[str(issue) for issue in (*issues,*scoped_issues,*reply_issues)
            if rates&set(getattr(issue,'input_keys',()))]
    edited={key:patch[key] for key in patch.keys()&rates}
    unbound={}
    if len(selected)==2 and not paired.COMMON_EFFECT.search(text):
        unbound={key:edited.pop(key) for key in sorted(edited) if not key.startswith(('vehicle_','industrial_'))}
        if 'nox_pct' in unbound:
            unbound.pop('reduction_pct',None)
    if selected:
        edited={key:value for key,value in edited.items() if
                (not key.startswith('vehicle_') or paired.VEHICLE in selected) and
                (not key.startswith('industrial_') or paired.INDUSTRY in selected)}
    focus=patch.get('primary_pollutant') or paired.requested_pollutant(text)
    joint=patch.get('joint_review_species')
    if opening and not (focus or joint or edited):
        named=list(dict.fromkeys(positive_species(text)))
        if len(named)==1 and paired.PAIR.search(text):
            focus=named[0]
    if focus:
        edited['primary_pollutant']=focus
    if joint:
        edited['joint_review_species']=joint
    if errors:
        return [],[],errors[0]
    try:
        validate({**unbound,**edited},regions)
    except ValueError as error:
        return [],[],str(error)
    rows=[dict(key=key,value=edited[key],quote=quotes.get(key,text),label=LABELS.get(key,key)) for key in sorted(edited)]
    unlabeled=[dict(key=key,value=value,quote=quotes.get(key,text)) for key,value in unbound.items()]
    return rows,unlabeled,None


def bind_owner(text,rows,selected):
    from .conversation_parse import LABELS

    owner=_EFFECT_OWNER.fullmatch(text.strip())
    if not owner:
        return None
    named=owner[1]
    choices=({paired.VEHICLE} if named in ('차량','자동차','도로') else
             {paired.INDUSTRY} if named in ('사업장','공장','산업') else set(selected))
    if not choices or not choices<=set(selected):
        return []
    result=[]
    for candidate in selected:
        if candidate in choices:
            prefix='vehicle_' if candidate==paired.VEHICLE else 'industrial_'
            for row in rows:
                key=prefix+('nox_pct' if row['key']=='reduction_pct' else row['key'])
                result.append(dict(row,key=key,label=LABELS[key],scope_quote=text))
    return result


def apply(fields,meta,pending,selected):
    rows={row['key']:row for row in pending.get('effect_rows',[])}
    if not rows:
        return []
    effects={key:value['value'] for key,value in rows.items() if
             (not key.startswith('vehicle_') or paired.VEHICLE in selected) and
             (not key.startswith('industrial_') or paired.INDUSTRY in selected)}
    if 'primary_pollutant' in effects and 'joint_review_species' not in effects:
        fields.pop('joint_review_species',None)
    if 'joint_review_species' in effects:
        meta['pollutants']=effects['joint_review_species'].split('|')
    elif 'primary_pollutant' in effects:
        meta['pollutants']=[effects['primary_pollutant']]
    fields.update(effects)
    fields[paired.KEY]=paired.VERSION
    return [rows[key] for key in effects]
