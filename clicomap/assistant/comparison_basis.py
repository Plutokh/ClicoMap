"""Separate evidence questions from edits to a saved policy comparison."""

from math import isclose
import re

from clicomap.reporting.emission_review import FINANCIAL_ITEMS, financial_columns, metric_ids, rows
from clicomap.reporting.worked_model import _n

from .conversation_parse import SPECIES_KEYS, species_rate_matches
from .extraction_grounding import MONEY_NUM, money_amounts


_QUOTE = re.compile(
    r'(?:원문|(?:입력|작성|기록)한\s*(?:문장|문구)|대화\s*(?:문장|문구))'
    r'(?:은|는|가|이|를|을|도)?\s*(?:(?:각각|따로|그대로|직접)\s*)*'
    r'(?:인용|보여|알려|읽어|뭐|무엇|있(?:어|나)|[?？]|$)|'
    r'(?:뭐|무엇)라고\s*(?:입력|작성|기록|말|적)[가-힣]{0,8}')
_INVENTORY = re.compile(r'CAPSS|기준\s*배출(?:량|\s*재고)|공개\s*배출\s*(?:량|재고|통계)|배출\s*재고',re.I)
_RATE = re.compile(r'%|비율|감축률|저감률|감소율|활동량|가정')
_MARKDOWN = re.compile(r'([\\`*_{}\[\]<>()!|>~])')
_SOURCE = re.compile(
    r'(?:어디(?:에서|서)|(?:어떤|어느|무슨)\s*(?:공개\s*)?(?:자료|통계|기록|출처|근거))'
    r'.{0,25}(?:나[온왔]|가져|왔|구했|근거|참조|온|값|수치)|'
    r'(?:출처|근거|원문|어떤\s*가정)(?:은|는|가|이|를|을|도)?\s*'
    r'(?:(?:각각|따로|함께|같이|간단히|먼저|그대로)\s*)*'
    r'(?:가\s*뭐|뭐|무엇|어디|있(?:어|나)|보여|알려|설명|확인|찾아|궁금|[?？]|$)|'
    r'(?:실제\s*|현장\s*)?(?:실측|관측|측정|공표)(?:된|한|자료|수치|값|실적)?\s*'
    r'(?:인(?:가요|지|가)|이(?:야|에요|예요|에요|었는지)|입니까|맞(?:아|나|는지))|'
    r'(?:왜|어떻게)\s*(?:이\s*)?(?:값|수치|비율|금액)(?:을|를|이|가|이란)?\s*'
    r'(?:썼|정했|나왔|산정|계산|정해|잡았)')
_FEASIBILITY = re.compile(
    r'(?:현실적(?:으로|인)?|실현\s*가능|현장(?:에서|에)\s*가능|'
    r'(?:적용|달성|시행)\s*할\s*수\s*있(?:는지|을지|을까|나요))|'
    r'(?:가정|계수|비율|단가)(?:은|는|이|가)?\s*(?:타당|적절|가능)(?:한지|할까|한가)')
_INSPECT_ONLY = re.compile(
    r'(?:검토|확인|조회)만\s*(?:하고|해\s*(?:줘요?|주세요))|'
    r'(?:실제\s*)?(?:계산|입력|표|모형)(?:에|에는)\s*(?:반영|적용|넣)(?:하)?지\s*(?:말고|마|않)')
_CHANGE = re.compile(
    r'(?:바꿔|바꿔서\s*계산해|변경\s*해|수정\s*해|정정\s*해|조정\s*해|'
    r'적용\s*해|반영\s*해|입력\s*해|가정\s*해|설정\s*해|넣어)\s*(?:줘요?|주세요|주십시오|줄래)|'
    r'(?:바꿀게요|바꾸자|적용할게요|적용하겠습니다|반영할게요|반영하겠습니다)|'
    r'(?:바꾸|변경하|수정하|적용하|반영하)고\s+(?:다시\s*)?(?:계산|산출)')
_BARE_COST_CHANGE = re.compile(
    rf'(?:(?:이|그)\s*(?:금액|값|단가)(?:은|는|을|를|만)?\s*)?{MONEY_NUM}\s*(?:원|억)'
    r'\s*(?P<unit>/\s*(?:일|년))?\s*(?:으로|로)\s*'
    r'(?:바꿔|(?:변경|조정|정정|적용|반영)?\s*해)\s*(?:줘요?|주세요|주십시오)?[.!?]?')


def question_kind(text):
    if _CHANGE.search(text):
        return None
    if _INSPECT_ONLY.search(text):
        return 'inspection'
    if _QUOTE.search(text):
        return 'quote'
    if _SOURCE.search(text):
        return 'source'
    if _FEASIBILITY.search(text):
        return 'feasibility'
    return None


def _percent(rate):
    return f'{_n(abs(rate),6)}%'+(' 증가' if rate<0 else '')


def _quoted_rates(clause, species):
    return {(-abs(float(match[2])) if '증가' in match[0] else float(match[2]))
            for match in species_rate_matches(clause,species)}


def _record_note(saved, asked, format_value):
    if len(asked)==1 and not isclose(next(iter(asked)),saved,rel_tol=1e-9,abs_tol=1e-9):
        return f' 질문에 적은 값({format_value(next(iter(asked)))})은 기록의 적용값과 다릅니다.'
    return ''


def inventory_basis(text):
    return bool(_INVENTORY.search(text) and not _RATE.search(text))


def _original_text(proof):
    if not proof:
        return '이 입력의 인용 가능한 사용자 원문은 계산 기록에 저장되어 있지 않습니다.'
    from .grounded_reply import choice_position

    def quote(text):
        return '“'+_MARKDOWN.sub(r'\\\1',text).replace('\n','\n  ')+'”'

    original=proof['quote']
    context=[text for text in dict.fromkeys(proof.get('context_quotes',())) if text!=original and text!=proof.get('scope_quote')]
    excerpts=['앞선 문맥 '+', '.join(map(quote,context))] if context else []
    label='확인 답변' if context and choice_position(original) else '입력 원문'
    excerpts.append(f'{label} {quote(original)}')
    if confirmation:=proof.get('scope_quote'):
        if confirmation!=original:
            excerpts.append('확인 답변 '+quote(confirmation))
    if origin:=proof.get('source_revision'):
        excerpts.append(f'최초 적용 기록 #{origin}')
    return ' · '.join(excerpts)


def _effect_key(result, row):
    from .conversation_models import comparison_effect_keys

    f=result['adapter_request']['fields']
    policy=row['candidate_id']
    rate,activity,legacy=comparison_effect_keys(f,policy,SPECIES_KEYS[row['pollutant']])
    if row['method']=='shared_activity':
        return None if f.get('traffic_scheme') and not policy.startswith('industrial') else activity
    if row['method']=='rate':
        return legacy if f.get(rate) is None and row['pollutant']=='NOx' else rate
    return None


def _financial_quotes(result, scope, proofs, candidates):
    from .conversation_models import comparison_cost_key

    fields=result['adapter_request']['fields']
    notes={}
    for item in scope['financials']:
        name=FINANCIAL_ITEMS[item]
        if item=='budget':
            notes[name]=_original_text(proofs.get('budget_million'))
            continue
        for candidate in metric_ids(scope,'financials',item):
            spec=candidates[candidate]
            label=spec['name']+' · '+name
            if item in ('gross','net'):
                notes[label]='기간과 비용을 대입해 산출한 값입니다. 원문은 초기비·운영비·절감액별로 확인할 수 있습니다.'
            else:
                key=comparison_cost_key(fields,spec['policy'],item,len(candidates))
                notes[label]=_original_text(proofs.get(key))
    return notes


def describe_basis(result, clauses, *, heading='저장된 입력의 근거', fallback=None, previous=None, source=None):
    from .emission_review_question import _projection

    request=result['document']['request']
    candidates={spec['id']:spec for spec in request['candidates'] if spec['id']!='baseline'}
    proofs={row['key']:row for row in (source or {}).get('confirmed_inputs',())}
    descriptions=[]
    for clause in clauses:
        scope,missing=_projection(result,clause,previous)
        if not scope and missing:
            continue
        scope=scope or fallback
        if not scope:
            continue
        kind=question_kind(clause)
        only_inventory=inventory_basis(clause)
        for row in rows(result,scope):
            label=f"{row['name']} · {row['pollutant']}"
            if only_inventory:
                stock=row['inventory_tpy']
                value=f'{_n(stock,6)} t/년' if stock is not None else '이 계산에 공표 소계가 없습니다.'
                descriptions.append(f'- **{label} 기준 배출량** CAPSS {request["base_year"]}년 · {value}')
                continue
            if row['rate'] is None:
                descriptions.append(f'- **{label}** {row["reason"]}. 저장된 물질별 적용 비율을 확인할 수 없습니다.')
                continue
            rate=row['rate']
            if row['method']=='shared_activity':
                basis='활동량 변화를 물질별 배출량에 같이 적용한 가정입니다.'
            elif result['adapter_request']['fields'].get('illustrative'):
                basis='사용자가 선택한 설명용 감축 가정입니다.'
            else:
                basis='이 시나리오에 입력한 감축 가정입니다.'
            detail=f" CAPSS {request['base_year']}년 공표값은 기준 배출량에 사용했습니다." if row['inventory_tpy'] is not None else ''
            mismatch=_record_note(rate,_quoted_rates(clause,row['pollutant']),_percent)
            if kind=='quote':
                detail+=' '+_original_text(proofs.get(_effect_key(result,row)))
            descriptions.append(f'- **{label}** 직접 배출 적용 비율 {_percent(rate)}. {basis}{detail}{mismatch}')
        quotes=_financial_quotes(result,scope,proofs,candidates) if kind=='quote' else {}
        for values in financial_columns(result,scope)[0]:
            excerpt=' '+quotes[values.label] if values.label in quotes else ''
            descriptions.append(f'- **{values.label}** {values.expression}.{excerpt}')
        if scope.get('financials') and len(money:=set(money_amounts(clause)))==1:
            operands={'investment','operating','savings'}&set(scope['financials'])
            if len(operands)==1:
                metric,=operands
                ids=metric_ids(scope,'financials',metric)
                stored={spec[metric] for spec in request['candidates'] if spec['id'] in ids}
                if len(stored)==1 and None not in stored:
                    mismatch=_record_note(next(iter(stored)),money,lambda value:f'{_n(value*100,6)}만원')
                    if mismatch:
                        descriptions.append(mismatch.strip())
        if kind=='feasibility':
            descriptions.append('가정의 현장 적용 가능성은 같은 활동 조건에서 측정한 배출과 시행 실적으로 확인할 수 있습니다.')
    return '\n'.join([f'**{heading}**',*dict.fromkeys(descriptions)]) if descriptions else ''


def inherited_changes(result, view, commands):
    """Bind a separately commanded bare replacement to the unique field just inspected."""
    from .comparison_rates import field_for, value_reply
    from .emission_review_question import _projection
    from clicomap.reporting.emission_review import metric_ids

    basis=view.get('basis_clauses',[])
    if not basis or not commands:
        return {},False
    source=basis[-1]
    wording=view['quotes'][-1]
    source_end=wording.find(source)+len(source)
    scope,_=_projection(result,source) if result else (None,[])
    updates={}
    unknown=False
    for command in commands:
        if not _CHANGE.search(command):
            continue
        rate=value_reply(command)
        cost=_BARE_COST_CHANGE.fullmatch(command)
        if rate is None and not cost:
            continue
        if wording.find(command,source_end)<0:
            unknown=True
            continue
        field=None
        if rate is not None and scope and len(scope['species'])==1:
            species,=scope['species']
            candidates=metric_ids(scope,'species',species)
            if len(candidates)==1:
                field=field_for(SPECIES_KEYS[species]+'_pct',candidates[0])
        elif cost and scope and len(scope['financials'])==1:
            metric,=scope['financials']
            candidates=metric_ids(scope,'financials',metric)
            short=result['document']['request']['group']=='short'
            unit=(cost['unit'] or '').replace(' ','')
            expected='/일' if short else '/년'
            if metric=='budget' and not unit:
                field='budget_million'
            elif metric in ('investment','operating','savings') and len(candidates)==1 and (
                    not unit or metric!='investment' and unit==expected):
                field=field_for(metric,candidates[0]).removeprefix('vehicle_')
        if field:
            value=rate if rate is not None else round(money_amounts(command)[0],6)
            if field in updates and value!=updates[field][0]:
                updates.pop(field)
                unknown=True
            else:
                updates[field]=(value,command,source)
        else:
            unknown=True
    return updates,unknown
