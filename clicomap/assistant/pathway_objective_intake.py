"""Stage evaluation objectives until the initial planning contract is ready."""

from copy import deepcopy
import re

from . import pathway_year_targets as annual
from .extraction_grounding import ALIASES, MONEY_NUM
from .pathway_objectives import (TargetQuestion, comparison_clauses, comparison_direction, edit_objective,
                                 input_values, mode_label, verification_rows)


_SENTENCES = re.compile(r'[;\n]|(?<!\d)\.(?!\d)|\s+그리고\s+')
_START = re.compile(r'20\d{2}\s*년(?:\s*\d{1,2}\s*월)?\s*(?:부터|시작)')
_WON = re.compile(MONEY_NUM+r'\s*원')
_POLLUTANT = re.compile(r'(?<![A-Za-z])(?:'+'|'.join(ALIASES.values())+r')(?![A-Za-z0-9])',re.I)
_DEADLINE = re.compile(r'(?:계획|평가)\s*(?:종료|기간\s*말)(?:까지|로)?|20\d{2}\s*년\s*(?:\d{1,2}\s*월|말)(?:까지|로)?')
_CUMULATIVE = re.compile(r'(?:기한까지\s*)?누적(?:\s*감축\s*목표|으로|이야|이에요)?')
_MONTHLY = re.compile(r'(?:마감\s*월\s*한\s*달(?:의\s*감축\s*목표)?|당월|월간)(?:로|이야|이에요)?')
INITIAL_OBJECTIVES = 'initial_conversation_objectives'


class ObjectiveInputError(ValueError):
    def __init__(self,error,index):
        super().__init__(str(error))
        self.index=index
        self.choices=getattr(error,'choices',[])


def _requested(text):
    if any(comparison_direction(text)):
        return True
    mass=annual.MASS.search(text)
    goal=re.search(r'목표|최소|누적|이상',text)
    if mass and goal and (_POLLUTANT.search(text) or annual.recognizes(text) or '감축' in text):
        return True
    return bool(goal and '%' in text and _POLLUTANT.search(text) and '감축' in text)


def _quotes(text):
    for clause in (part for sentence in _SENTENCES.split(text) for part in comparison_clauses(sentence)):
        clause=clause.strip()
        if re.search(r'성과.{0,25}(?:이면|가정)|실측.{0,25}(?:이상이면|미만이면)|목표\s*(?:선|대비)\s*실적',clause):
            continue
        money=list(_WON.finditer(clause))
        if money:
            tail=clause[money[-1].end():].strip(' ,，')
            if _requested(tail) and not _requested(clause[:money[0].start()]):
                clause=tail
        if annual.recognizes(clause) and (start:=_START.search(clause)) and not _requested(clause[:start.start()]):
            clause=clause[start.end():].strip(' ,，')
        if _requested(clause) and not (not any(comparison_direction(clause)) and re.fullmatch(
                r'.+?\s*(?:매월|전체\s*기간\s*누적)\s*최소\s*0\s*kg',clause,re.I)):
            yield clause


def stage(draft,text):
    steps=draft.get('objective_steps',[])
    pending=draft.get('objective_pending') or {}
    index=pending.get('index')
    if type(index) is int and 0<=index<len(steps):
        reply=text.strip().rstrip('.!?。！？')
        canonical=None
        if pending.get('choices')==TargetQuestion.choices:
            if _CUMULATIVE.fullmatch(reply):canonical=TargetQuestion.choices[0]
            if _MONTHLY.fullmatch(reply):canonical=TargetQuestion.choices[1]
        elif _DEADLINE.fullmatch(reply):
            canonical='평가 종료' if re.match(r'계획|평가',reply) else reply
        if canonical:
            steps[index].setdefault('answers',[]).append(dict(quote=text,command=canonical))
            return
    for quote in _quotes(text):
        if not steps or steps[-1]['quote']!=quote:
            steps.append(dict(quote=quote))
    if steps:
        draft['objective_steps']=steps


def apply(plan,draft,*,sources=None):
    steps=draft.get('objective_steps',())
    if not steps:
        return plan
    plan=deepcopy(plan)
    bindings={}
    for index,step in enumerate(steps):
        quote=step['quote']
        answers=step.get('answers',())
        command=' '.join((quote,*(row['command'] for row in answers)))
        before=deepcopy(plan) if sources is not None else None
        try:
            if edit_objective(plan,command,allow_empty_goal=True) is None:
                raise ValueError('감축 목표의 물질·기준 기간과 질량을 kg 또는 톤으로 알려주세요.')
        except ValueError as error:
            raise ObjectiveInputError(error,index) from error
        if sources is not None:
            scope=answers[-1]['quote'] if answers else None
            bindings.update((row['key'],row) for row in verification_rows(before,plan,quote,scope_quote=scope))
    if plan['mode']=='min_cost' and not plan['targets']:
        raise ObjectiveInputError(ValueError('최소비용 비교의 목표 물질과 감축량, 적용 기간을 알려주세요.'),None)
    plan['provenance'][INITIAL_OBJECTIVES]=True
    if sources is not None:
        actual=annual.input_values(plan)|input_values(plan)
        sources.extend(row for key,row in bindings.items() if actual.get(key)==row['value'])
    return plan


def inspect(draft):
    if not draft.get('objective_steps') or not draft.get('start') or not 1<=draft.get('years',0)<=5:
        return None
    outline=dict(start=draft['start'],months=draft['years']*12,targets=[],provenance={},
                 frozen_months=0,goal=draft.get('goal','NOx'),mode='max_reduction',discount_rate=.045,cost_scope='public_support')
    return apply(outline,draft)


def summary(plan):
    rows=[]
    for target in plan['targets'][:6]:
        period=f"{(target['month']+1)//12}년차" if target['kind']=='yearly' else f"계획 시작 후 {target['month']+1}개월 {'누적' if target['kind']=='cumulative' else '당월'}"
        rows.append(f"- {period} {target['species']} 최소 {target['minimum_kg']:g}kg")
    if len(plan['targets'])>6:rows.append(f"- 그 외 목표 {len(plan['targets'])-6}건")
    return '\n'.join([f'비교 기준은 {mode_label(plan)}입니다.',*rows])


def verify(text,rows,messages,config):
    if not rows or config is None:
        return None
    from .source_draft import evidenced_quotes
    from .source_selection import select, SelectionError, reference_quotes

    quotes=list(dict.fromkeys(quote for row in rows for quote in reference_quotes(row)))
    if evidenced_quotes(quotes,messages)!=quotes:
        raise SelectionError('source_mismatch')
    selected=select('\n'.join([*quotes,text]),rows,
                    '실행계획에서 사용자가 정한 목표·비교 기준과 실행 월·변경값을 확인하세요. 날짜는 원문과 표시된 기준 날짜의 대응을 확인합니다. '
                    '비용별 지급처는 기존 계정, 대상 정책, 비용 항목, 적용 월, 전액 여부를 각각 확인합니다. '
                    '확인 답변은 연결된 항목의 기준만 확정합니다.',config)
    values={row['key']:row['value'] for row in selected}
    return dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                proposals=[dict(row,status='accepted',reason='계산에 들어갈 실행계획 입력을 원문과 대조') for row in selected])


def verify_edit(text,rows,messages,config,*,prior_quote=None):
    if not rows:
        return None
    authored=[*messages,dict(role='user',content=text)]
    if prior_quote:
        from .source_draft import evidenced_quotes

        pieces=[row['content'] for row in messages if row['role']=='user' and row['content'] in prior_quote]
        ground=evidenced_quotes(pieces,messages)
        for index,row in enumerate(rows):
            quote=row['quote']
            if quote in text:
                continue
            prefix=quote.removesuffix(' '+text).strip()
            original=next((item for item in ground if prefix==annual.confirm_partial_year(item)),None)
            if original is None and any(prefix in item for item in ground):
                original=prefix
            if original:
                edited=dict(row,quote=original,scope_quote=text,basis_confirmation=True)
                if prior_scope:=row.get('scope_quote'):
                    if prior_scope!=text:
                        edited['context_quotes']=[*row.get('context_quotes',()),prior_scope]
                rows[index]=edited
    return verify(text,rows,authored,config)
