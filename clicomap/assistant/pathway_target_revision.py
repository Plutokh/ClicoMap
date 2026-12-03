"""Apply a target's new deadline and quantity as one validated change."""

import re

from . import pathway_target_adjustment as amounts, pathway_target_deadline as deadlines
from .dialogue_updates import _parts
from .pathway_target_removal import TargetScopeQuestion, label
from .pathway_year_targets import MASS, input_key


_JOIN = re.compile(r'(?:옮기고|당기고|앞당기고|미루고|늦추고|연장하고|옮겨서|당겨서|앞당겨서|미뤄서|늦춰서|'
                   r'옮기면서|당기면서|앞당기면서|바꾸면서|바꿔서|높이면서|낮추면서)(?=\s|[,，])')
_AMOUNT_LABEL = re.compile(r'목표\s*(?:량|값)|감축\s*량|하한|최소\s*감축')


def parts(text):
    if not deadlines.recognizes(text):
        return None
    start=0
    sentences=[]
    for join in _JOIN.finditer(text):
        sentences.append(text[start:join.end()])
        start=join.end()
    sentences.append(text[start:])
    clauses=[part for sentence in sentences for part in _parts(sentence)]
    if len(clauses)!=2:
        return None
    dates=[clause for clause in clauses if deadlines._DEADLINE.search(clause)]
    if len(dates)!=1:
        return None
    date,=dates
    amount=next(clause for clause in clauses if clause!=date)
    if not (MASS.search(amount) or amounts.relative_value(amount) or _AMOUNT_LABEL.search(amount)):
        return None
    return date,amount


def apply(plan,clause,pair,*,bound=None,today=None):
    date_text,amount_text=pair
    bound=bound or {}
    replies=bound.get('compound_replies',{})
    date_reply=replies.get('deadline',{})
    amount_reply=replies.get('amount',{})
    scope_quote=bound.get('quote')
    try:
        amount,description,recurring=amounts.describe_edit(amount_text,amount_reply.get('quote'))
        if recurring:
            raise TargetScopeQuestion('공통 연차 목표 대신 마감과 목표량을 함께 바꿀 개별 목표를 알려주세요.',clause)
        move=deadlines.resolve(plan,date_text,scope=bound.get('scope'),correction=date_reply.get('quote'),
                               today=today,scope_today=bound.get('scope_today'),correction_today=date_reply.get('today'),
                               other_description=description,earlier_part=bound.get('deadline_part'))
        old_amount=move.target['minimum_kg']
        new_amount=amounts.revised_amount(old_amount,amount,amount_text,amount_reply.get('quote'))
    except TargetScopeQuestion as error:
        error.clause=clause
        raise

    date_rows,date_note,date_key=deadlines.apply_move(plan,move,date_text,scope_quote=scope_quote,
                                                     correction=date_reply.get('quote'),minimum_kg=new_amount)
    notes=[date_note]
    amount_rows=[]
    amount_key=None
    if new_amount!=old_amount:
        changed={**move.target,'month':move.to_index,'minimum_kg':new_amount}
        name=label(plan,changed).rsplit(' 최소 ',1)[0]+' 최소 감축'
        amount_rows,note,amount_key=amounts.record(plan,input_key(plan,changed),name,amount,old_amount,new_amount,amount_text,
                                                   scope_quote=scope_quote,correction=amount_reply.get('quote'))
        notes.append(note)
    for rows,other,other_reply in ((date_rows,amount_text,amount_reply),(amount_rows,date_text,date_reply)):
        for row in rows:
            context=[*row.get('context_quotes',()),other]
            if other_reply:
                context.append(other_reply['quote'])
            row['context_quotes']=list(dict.fromkeys(context))
    return date_rows+amount_rows,notes,{key for key in (date_key,amount_key) if key}


def result_summary(before,document):
    """Report the recalculated result of the amended target in the same reply."""
    plan=document['request']
    originals={(input_key(before,row),row['minimum_kg']) for row in before['targets']}
    revised=[row for row in document['targets'] if (input_key(plan,row),row['minimum_kg']) not in originals]
    if len(revised)!=1:
        return None
    target,=revised
    name=label(plan,target)
    if target['value_kg'] is None:
        return f'{name} · 감축 효과 근거가 부족해 달성 여부를 판단하지 못했습니다.'
    status=f"{target['gap_kg']:,.3f}kg 부족" if target['gap_kg'] else '목표 충족'
    return f"{name} · 모의 감축량 {target['value_kg']:,.3f}kg · {status}"
