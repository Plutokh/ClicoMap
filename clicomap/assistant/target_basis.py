"""Preserve the time basis of an explicitly stated reduction target."""

import re
from decimal import Decimal

from .extraction_grounding import ALIASES, MONEY_NUM, number_value


AVERAGE_FIELDS={species:species.lower().replace('.','')+'_annual_average_tonnes' for species in ALIASES}
TOTAL_FIELDS={species:key.replace('_annual_average_tonnes','_minimum_tonnes') for species,key in AVERAGE_FIELDS.items()}
_AVERAGE_BY_TOTAL=dict(zip(TOTAL_FIELDS.values(),AVERAGE_FIELDS.values()))
TARGET_NAME=r'(?:최소\s*(?:감축\s*)?(?:기준|목표|요건)|감축\s*(?:하한|목표)|하한|목표)'
RATE_DENOMINATOR=re.compile(r'\s*(?:[/／]\s*(?:년|연|yr\b|year\b)|(?:년|연)\s*당)',re.I)
_SPECIES='|'.join(f'(?P<{key.replace(".","_")}>{alias})' for key,alias in ALIASES.items())
_SPEC=re.compile(rf'(?<![A-Za-z0-9])(?:{_SPECIES})(?![A-Za-z0-9.])',re.I)
_SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_EFFECT=rf'\s*(?:단위당\s*)?(?:직접\s*)?(?:순)?(?:감축(?:량)?\s*)?{_SEP}(?P<value>{MONEY_NUM})\s*(?P<unit>kg|㎏|킬로그램|톤|t)(?![A-Za-z0-9])'
_AMOUNT=re.compile(_EFFECT,re.I)
_AVERAGE=r'연\s*평균|연간\s*평균|(?:연도|해)\s*평균'
_ANNUAL=r'연간|매년|해마다|(?:연도|해)\s*(?:마다|별)|각\s*(?:연도|해)'
_TOTAL=r'(?:평가\s*)?기간\s*(?:전체\s*(?:누적|누계|합계)?|누적|누계|합계)|(?:전체|누적|누계)\s*(?:평가\s*)?기간|누적|누계'
_FRAME=rf'(?:{_AVERAGE}|{_ANNUAL}|{_TOTAL})'
_FRAME_PREFIX=re.compile(rf'(?P<frame>{_FRAME})\s*(?:의\s*)?(?:최소\s*)?$')
_HEAD=re.compile(rf'{_SEP}(?P<first>{_FRAME})?\s*(?:의\s*)?{_SEP}(?P<role>{TARGET_NAME}|최소)?{_SEP}'
                 rf'(?P<second>{_FRAME})?{_EFFECT}',re.I)
_DIRECTION=re.compile(r'\s*(?:이하|미만|초과|상한)(?=$|[\s.!?,;]|(?:으?로|입니|이에|이요|이야))')
_CONNECTOR=re.compile(r'\s*(?:또는|혹은|이나|나|와|과|,|및)\s*')
_INTENT_TAIL=re.compile(r'\s*(?:이상|미만|초과|이하|상한|씩|(?:을|를)\s*줄|(?:을|를)?\s*감축|(?:으?로)\s*(?:정|목표))')
_REPLY=re.compile(rf'(?P<frame>{_AVERAGE}|{_TOTAL})\s*(?:기준\s*)?(?:으?로)?\s*'
                  r'(?:요|이요|하고|하되|(?:(?:계산|평가|비교|적용)\s*)?해\s*(?:줘요?|주세요))?[.!?]?')


def _basis(frame):
    if re.fullmatch(_AVERAGE,frame):
        return 'average'
    if re.fullmatch(_ANNUAL,frame):
        return 'annual'
    return 'cumulative'


def goal_basis_reply(text):
    raw=_REPLY.fullmatch(text.strip())
    return _basis(raw['frame']) if raw else None


def goal_basis_prompt(species,frame):
    if frame=='annual':
        return (f'{species} 연간 목표의 뜻을 확인해 주세요. 연평균이면 “연평균으로”, '
                '기간 전체 목표면 “기간 누적으로”라고 답해 주세요. 매년의 최소 달성을 평가하려면 연도별 가동·성과 자료가 필요합니다.')
    if frame=='mixed':
        return (f'{species} 목표값에 기간 기준이나 후보가 섞여 있습니다. 평가기간 전체의 최소 감축량 '
                '또는 연평균 최소 감축량을 값과 함께 알려주세요.')
    return (f'{species} 목표 조건에서 이상·초과·이하 중 무엇을 뜻하나요? 이 조합은 기간 누적 '
            '또는 연평균의 최소 감축량(이상)을 적용할 수 있습니다.')


def _kg(raw):
    return number_value(raw['value'])*(1000 if raw['unit'].lower() in ('t','톤') else 1)


def framed_targets(text):
    """Yield explicit policy goal masses in kg, keeping period and inequality roles."""
    for species in _SPEC.finditer(text):
        if not (raw:=_HEAD.match(text,species.end())):
            continue
        before=_FRAME_PREFIX.search(text[max(0,species.start()-35):species.start()])
        lead=bool(re.search(r'최소\s*$',text[max(0,species.start()-12):species.start()]))
        if not (raw['role'] or lead or _INTENT_TAIL.match(text,raw.end())):
            continue
        start=species.start()-(len(before[0]) if before else 0)
        end=raw.end()
        frames=[value for value in (before['frame'] if before else None,raw['first'],raw['second']) if value]
        bases={_basis(frame) for frame in frames}
        if denominator:=RATE_DENOMINATOR.match(text,end):
            end=denominator.end()
            if 'average' not in bases:
                bases.add('annual')
        bound=_DIRECTION.match(text,end)
        if bound:
            end=bound.end()
        amounts=[_kg(raw)]
        while (link:=_CONNECTOR.match(text,end)) and (other:=_AMOUNT.match(text,link.end())):
            end=other.end()
            if denominator:=RATE_DENOMINATOR.match(text,end):
                end=denominator.end()
                if 'average' not in bases:
                    bases.add('annual')
            if extra:=_DIRECTION.match(text,end):
                bound=bound or extra
                end=extra.end()
            amounts.append(_kg(other))
        if not bases and not bound:
            continue
        mixed=len(bases)>1 or len(amounts)>1 and (not frames or 'annual' in bases)
        status='bound' if bound else 'mixed' if mixed else next(iter(bases))
        yield species.lastgroup.replace('_','.'),(start,end),amounts,status


def mask_goal_spans(text,spans):
    masked=list(text)
    for start,end in spans:
        masked[start:end]=' '*(end-start)
    return ''.join(masked)


def legacy_average_rates(fields):
    """Return confirmed annual-average minima in tonnes per year."""
    return {species:fields[key] for species,key in AVERAGE_FIELDS.items() if key in fields}


def legacy_effective_minima(fields,period_years,minima):
    """Apply annual-average and cumulative goals to the same period constraint."""
    effective=dict(minima)
    for species,rate in legacy_average_rates(fields).items():
        effective[species]=max(effective.get(species,0),float(Decimal(str(rate))*period_years))
    return effective


def legacy_goal_companion(field):
    if field in _AVERAGE_BY_TOTAL:
        return _AVERAGE_BY_TOTAL[field]
    if field in AVERAGE_FIELDS.values():
        return field.replace('_annual_average_tonnes','_minimum_tonnes')
    return None


def merge_legacy_goals(fields,updates):
    """Replace a pollutant's former basis unless both bases were requested together."""
    merged={**fields,**updates}
    for key in updates:
        if (other:=legacy_goal_companion(key)) and other not in updates:
            merged.pop(other,None)
    return merged


def legacy_frame_inputs(text,labels):
    from .novice_language import InputIssue

    groups={}
    affected=set()
    spans=[]
    for species,span,amounts,frame in framed_targets(text):
        spans.append(span)
        affected.add(species)
        groups.setdefault((species,frame),[]).append((span,amounts))
    updates,issues,sources={},[],[]
    for (species,frame),entries in groups.items():
        field=AVERAGE_FIELDS[species] if frame=='average' else TOTAL_FIELDS[species]
        values=[amount/1000 for _,amounts in entries for amount in amounts]
        quote=text[entries[0][0][0]:entries[-1][0][1]].strip()
        if frame in ('average','cumulative') and len(set(values))==1:
            updates[field]=values[0]
            sources.append(dict(key=field,value=values[0],label=labels[field],quote=quote))
            continue
        explicit=frame in ('average','cumulative')
        if explicit:
            unit='kg/년' if frame=='average' else 'kg'
            names=', '.join(f'{value*1000:,.10g}{unit}' for value in values[:6])
            prompt=f'{labels[field]}에 적용할 값을 하나 알려주세요. 입력 순서는 {names}입니다.'
        else:
            prompt=goal_basis_prompt(species,frame)
        issue=InputIssue(prompt,field)
        issue.limit_conflict=True
        if explicit and len(values)<=6:
            issue.limit_options=dict(values=values,quote=quote,basis=frame)
        elif not explicit:
            issue.goal_basis=dict(species=species,frame=frame,quote=quote,
                                  **({'value':values[0]} if frame=='annual' and len(values)==1 else {}))
        issues.append(issue)
    return updates,issues,sources,spans,affected
