"""Read a saved emissions ledger and amend only a confirmed pollutant input."""

from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.emission_review import FINANCIAL_ITEMS,changed_inputs,financial_columns,metric_ids,rows,scope_for,supports
from clicomap.reporting.worked_model import _n

from .comparison_basis import describe_basis, inventory_basis, question_kind
from .conversation_models import comparison, comparison_snapshot, validate_result
from .conversation_parse import SPECIES_KEYS, SPECIES_PATTERNS, species_rate_matches
from .conversation_state import archive_result, calculation_source, retain_turn, result_revision
from .extraction_grounding import NEG
from .policy_constraints import POLICIES
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


WHY = re.compile(r'왜|이유|어떤\s*(?:자료|근거).{0,12}(?:필요|없)|무슨\s*(?:자료|근거)')
BLANK = re.compile(r'비어|안\s*(?:나오|나왔|보이)|표시.{0,4}안|빈\s*칸|미\s*(?:평가|산출|입력)|빠[졌진]|누락|결과.{0,9}없')
CONCENTRATION = re.compile(r'농도|[µμu]g\s*/\s*m[³3]|㎍\s*/\s*m[³3]',re.I)
OUTCOME_CHANGE = re.compile(r'농도|노출|건강')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*정책')
MULTIPLE_INPUTS = re.compile(r'예산|일수|기간|할인율|초기비|운영비|절감액|기준연도|목표')
BARE_RATE = re.compile(r'(-?\d+(?:\.\d+)?)\s*%\s*(?:로|요|입니다|적용해\s*줘|로\s*계산해\s*줘)?[.!?]?')
INTENT = 'emission_intent'
DISPLAY = 'comparison_display'
VIEW = '저장된 결과 보기'
CRITERION = '비교 기준으로 바꾸기'
_LOOKUP = re.compile(r'보여|보고(?=\s|[,，]|$)|볼(?:래|게|\s*수)|봐\s*줘|알려|확인|열어|얼마')
_SAVED = re.compile(r'방금|앞선|직전|현재|아까|저장|기존|같은\s*계산')
_PAST_RECORD = re.compile(r'(?:직전|이전|앞선|아까|앞서|저장(?:한|된)?|방금)\s*.{0,18}(?:계산|결과|기록|분석)')
_RECORD_NUMBER = re.compile(r'(?:기록|분석|계산|결과)\s*#\s*(\d{1,5})')
_MUTATION = re.compile(r'다시\s*(?:계산|비교|산출)|재계산|바꿔|바꾸|옮기|옮겨|변경|전환|수정|정정|'
                       r'산출해|계산해|(?:가정|적용|입력)(?!한|했|됐)|최적|우선|최대|최소|더\s*(?:줄이|줄여)|추천')
_BRIEF = re.compile(r'(?:그럼|그러면|그리고|또|혹시)?\s*')
_ADDITIONAL = re.compile(r'(?:도|역시)\s*(?:요|방금|같이|함께|보여|알려|확인|보고|\?|$)')
_CANDIDATE_QUOTE = re.compile(r'(?:차량|자동차|도로|사업장|산업|공장)(?:\s*(?:쪽|후보|대안|정책))?'
                              r'(?:은|는|도|만|이요|요|도요|만요)?[.!?]?')
_OTHER_RESULT = re.compile(r'건강|노출|경제성|편익|절충|파레토|비용\s*효율|(?:톤|kg|t)당|실제\s*(?:집행|지급|결산|(?:총)?사업비)|보조금|공공지원',re.I)
_OUTCOME_NOUN = re.compile(r'결과|수치|감축량|저감량|직접\s*배출|증감')
_OTHER_PERIOD = re.compile(r'오늘|내일|어제|모레|작년|지난\s*(?:주|달|해|겨울)|다음\s*(?:주|달|해)|예보|예측|전망|관측|측정값')
_FINANCIAL_WORDS=re.compile(
    r'(?P<savings>(?:운영비\s*)?절감(?:액|분))|(?P<net>순\s*(?:현재\s*)?비용)'
    r'|(?P<investment>초기\s*(?:비용|투자비?|설치비|준비비)|초기비|설치비|준비비)'
    r'|(?P<operating>운영\s*(?:비용|비)|가동비|운전비)'
    r'|(?P<budget>예산(?:\s*한도)?|총지출\s*한도)|(?P<gross>총\s*(?:지출|사업비|비용)|사업비|지출)'
    r'|(?P<costs>비용)')
_FINANCIAL_EDIT=re.compile(r'전용\s*재원|예산\s*(?:한도)?\s*(?:을|를|이|가|은|는)?\s*(?:늘|줄|낮|높|증액|감액|설정|조정)')
_DISPLAY_CLAUSE=re.compile(r'[;!?，\n]|,(?!\d)|\.(?=\s|$)|(?:적용|반영|입력|사용)하지\s*(?:말고|않고)|'
                           r'(?:줄이|늘리|낮추|높이|바꾸|옮기|넣으|예산이\s*되)(?:면|고)|'
                           r'(?:변경|전환|조정|설정|수정|확인|계산|반영|적용)(?:하(?:고|면)|한\s*(?:뒤|다음|후(?:에)?(?=\s|[,.!?]|$))|해\s*서)|'
                           r'(?:바꾼|줄인|늘린|옮긴)\s*(?:뒤|다음|후(?:에)?(?=\s|[,.!?]|$))|(?:바꿔|줄여|늘려|옮겨)\s*(?:서|가며)')
_CRITERION_ROLE=r'(?:(?:비교|판단|평가|최적화)\s*)?기준(?:\s*물질)?|대표\s*물질'
_CRITERION_AFTER=re.compile(r'\s*(?:의\s*)?(?:(?:직접\s*)?(?:순\s*)?(?:배출|감축|저감)(?:량|효과|수치)?\s*)?'
                            r'(?:을|를|은|는|이|가)?\s*(?:'+_CRITERION_ROLE+r')(?:으로|로|은|는|을|를)?')
_CRITERION_BEFORE=re.compile(r'(?:'+_CRITERION_ROLE+r')\s*(?:은|는|을|를|:|=)\s*$')
_DECLINED_CRITERION=re.compile(r'\s*(?:아닌|아니|말고|제외)|\s*(?:(?:하|삼|쓰|잡|두|보|정하|사용하)지\s*(?:않|말))')
_OWNER=re.compile(r'(?<![가-힣a-z0-9])(?:'+'|'.join(f'(?P<{key}>{pattern})' for key,pattern in POLICIES.items())
                  +r'|(?P<all>두\s*(?:정책|후보|대안|곳)|모든\s*(?:정책|후보|대안)|둘\s*다|양쪽)'
                  +r'|(?P<facility>(?:산업|사업장|공장)\s*(?:배출\s*)?방지\s*시설)'
                  +r'|(?P<industrial>사업장|산업|공장)|(?P<vehicle>차량|자동차|도로\s*교통))',re.I)
_SCOPE_JOIN=re.compile(r'\s*(?:그리고|반면(?:에)?|한편|별도로|(?:보여주|알려주|확인하)고|보고(?!서|\s*싶))\s*')
_KEEP=r'(?:(?:바꾸|건드리|손대|수정하|변경하|조정하)지\s*(?:말(?:고|아)|않고)|그대로\s*(?:두고|두세요|둬(?:요|줘|주세요)?|유지(?:하고|한\s*채|해(?:줘|주세요)?|하세요)))'
_FOLLOWUP_BOUNDARY=re.compile(
    r'(?P<hold>'+_KEEP+r')|(?P<verb>(?:바꾸|옮기|줄이|늘리|낮추|높이|올리|빼|넣으)(?:고|면)'
    r'|(?:바꿔|옮겨|줄여|늘려|낮춰|높여|올려|넣어)\s*주고'
    r'|(?:변경|수정|정정|전환|조정|설정|적용|반영|포함|제외|확인|검토|계산|선택)\s*(?:하(?:고|면)|해\s*주고)'
    r'|(?:바꾼|옮긴|변경한|수정한|조정한|적용한|반영한|제외한|포함한|확인한|알려준|보여준)'
    r'\s*(?:뒤|다음|후(?:에)?(?=\s|[,.!?]|$))'
    r'|(?:보여주|알려주|비교하|조회하|취소하|인용하|인용해\s*주)고|(?:출처|근거|원문)(?:을|를)?\s*보고'
    r'|(?:어디(?:에서|서)|(?:어떤|무슨)\s*(?:자료|통계|기록|근거)에서)'
    r'[^.,;!?，\n]{0,24}(?:가져\s*왔|나왔|구했|얻었|왔)고(?=\s)'
    r'|(?<=\s)하고(?=\s))|[;!?，\n]|,(?!\d)|\.(?=\s|$)|\s+(?:그리고|한편|별도로)\s+')
_ROSTER_ROLE=re.compile(r'(?:후보|대안|비교\s*(?:대상|후보)?)(?:\s*목록)?\s*(?:에서|에)')
_CHECK_RATE=re.compile(r'%\s*(?:가\s*맞|이\s*맞|맞|이었는지|였는지|인지)')
_CANCEL_PENDING=re.compile(
    r'(?:(?:이번|방금|앞서)\s*)?(?:(?P<pollutant>'+ '|'.join(SPECIES_PATTERNS.values())+r')\s*(?:의\s*)?)?'
    r'(?:(?P<subject>감축률|운영비|절감액)(?:\s*(?:변경|수정|입력))?|변경|수정|입력)'
    r'\s*(?:은|는|을|를)?\s*취소(?:하고|해\s*(?:줘요?|주세요)?|할게요?)?[.!?]?',re.I)


def _species_spans(text):
    return sorted((match.start(),match.end(),species,match[0]) for species, pattern in SPECIES_PATTERNS.items()
                  for match in re.finditer(r'(?<![a-z0-9])(?:'+pattern+r')(?![a-z0-9.])',text,re.I)
                  if not re.match(NEG,text[match.end():]))


def _mentions(text):
    return {species:quote for _,_,species,quote in _species_spans(text)}


def _financials(text):
    from .decision_context import declines_metric

    keys=[]
    for match in _FINANCIAL_WORDS.finditer(text):
        if not declines_metric(text,match.end()):
            keys.extend(('gross','net') if match.lastgroup=='costs' else (match.lastgroup,))
    return list(dict.fromkeys(keys))


def _has_candidate(text,*,include_all=True):
    return any(include_all or match.lastgroup!='all' for match in _OWNER.finditer(text))


def _has_edit(text):
    from .short_comparison import candidate_edit

    policy_names=[name.span() for name in _OWNER.finditer(text) if name.lastgroup in POLICIES]
    holds=[part.span() for part in re.finditer(_KEEP,text)]
    return (bool(_ROSTER_ROLE.search(text) and candidate_edit(text)) or any(
        not any(start<=action.start()<end for start,end in (*policy_names,*holds)) for action in _MUTATION.finditer(text)))


def _followup_parts(text):
    start=0
    for boundary in _FOLLOWUP_BOUNDARY.finditer(text):
        end=boundary.end() if boundary.lastgroup else boundary.start()
        if part:=text[start:end].strip():
            yield part,boundary.lastgroup=='hold'
        start=boundary.end()
    if part:=text[start:].strip():
        yield part,False


def _percentage_change(text):
    return '%' in _CHECK_RATE.sub('',text)


def is_basis_clause(text):
    kind=question_kind(text)
    anchored_quote=kind=='quote' and (text.lstrip().startswith(('원문','입력 원문','대화 원문')) or _has_candidate(text)
                                    or re.search(r'입력|(?:이|그)\s*원문|(?:^|\s)내가\s|기록\s*#',text))
    return bool(kind and (anchored_quote or _mentions(text) or _financials(text) or inventory_basis(text) or
                re.search(r'(?:이|그|해당|위의)\s*(?:값|수치|가정|비율|금액|조건)|입력값',text)))


def _view_request(text,parts):
    target='. '.join(parts)
    species=list(_mentions(target))
    financials=_financials(target)
    if species or financials:
        view=dict(species=species,financials=financials,target=target,quotes=[text])
        if basis:=[part for part in parts if is_basis_clause(part)]:
            view['basis_clauses']=basis
        return view
    return None


def _comparison_clauses(parts):
    changes=[]
    lookups=[]
    for part in parts:
        if is_basis_clause(part):
            lookups.append(part)
            continue
        if question_kind(part)=='inspection':
            continue
        view=bool((_LOOKUP.search(part) or _has_candidate(part)) and (_mentions(part) or _financials(part)))
        edit=bool(_has_edit(part) or _amount_changes(part) or _percentage_change(part))
        if not edit and _LOOKUP.search(part) and (_OTHER_RESULT.search(part) or _OTHER_PERIOD.search(part) or CONCENTRATION.search(part)):
            return None
        if view and not edit and not criterion_species(part):
            lookups.append(part)
        else:
            changes.append(part)
    return changes,lookups


def split_followup(text):
    """Separate independently stated model edits and result lookups."""
    if RESET.search(text) or not (clauses:=_comparison_clauses(part for part,held in _followup_parts(text) if not held)):
        return None
    changes,lookups=clauses
    compound_edits=(len(changes)>1 and any(_percentage_change(part) for part in changes)
                    and any(_financials(part) and _amount_changes(part) for part in changes))
    basis_and_changes=bool(changes and any(is_basis_clause(part) for part in lookups))
    if not compound_edits and not basis_and_changes and (not lookups or not any(
            _has_edit(part) or _amount_changes(part) or _percentage_change(part) for part in changes)):
        return None
    return dict(text='\n'.join(changes),commands=changes,view=_view_request(text,lookups))


def cancel_comparison_reply(state,text,turn,resources,*,config=None,today=None):
    """Drop the pending edit and retain any independently accepted changes."""
    from .conversation import _respond

    cleaned=deepcopy(state)
    cleaned.pop('pending_recheck',None)
    cleaned.pop(DISPLAY,None)
    cleaned['clarification']=None
    notice='보류 중이던 변경을 취소했습니다.'
    last=next((record for record in reversed(cleaned['history']) if supports(record['result'])),None)
    if not turn['text'] and last and cleaned['fields']==last['result']['adapter_request']['fields']:
        result=last['result']
        if not _is_sealed(result):
            return retain_turn(cleaned,text,notice+' 이전 계산 기록의 무결성을 확인할 수 없습니다.')
        cleaned.update(result=result,result_revision=last['revision'],question=result['adapter_request']['question'])
        if source:=last.get('calculation_input'):
            cleaned['calculation_input']=source
        if not turn['view']:
            return retain_turn(cleaned,text,notice+' 이전 계산을 열었습니다.')
        projection,missing=_projection(result,turn['view']['target'])
        answer=_saved_lookup(cleaned,text,result,resources['regions'],config,projection=projection,missing=missing)
    else:
        answer=_respond(cleaned,text,resources,use_llm=config is not None,config=config,today=today,comparison_turn=turn)
        if not answer.get('result') and answer.get('extraction',{}).get('failure_code'):
            return answer
    answer['messages'][-1]['content']=notice+'\n\n'+answer['messages'][-1]['content']
    return answer


def requested_display(text,patch):
    """Extract result fields to show after a separate model edit."""
    edited=bool(_has_edit(text) or _FINANCIAL_EDIT.search(text) or _amount_changes(text)
                or {'region','start','days','years'}&patch.keys())
    if not edited or not _LOOKUP.search(text) or RESET.search(text):
        return None
    clauses=[part.strip() for part in _DISPLAY_CLAUSE.split(text) if part.strip()]
    selected=[part for part in clauses if not _OTHER_RESULT.search(part) and (_LOOKUP.search(part)
              or _OWNER.search(part) and (_mentions(part) or _financials(part))
              and not (_has_edit(part) or _amount_changes(part) or '%' in part))]
    return _view_request(text,selected)


def criterion_species(text):
    """Resolve a species attached to a decision role in its own clause."""
    from .extraction_grounding import priority_species

    chosen=[]
    for clause in _DISPLAY_CLAUSE.split(text):
        chosen.extend(priority_species(clause,include_targets=False))
        for start,end,species,_ in _species_spans(clause):
            role=_CRITERION_AFTER.match(clause[end:])
            if role and not _DECLINED_CRITERION.match(clause[end+role.end():]):
                chosen.append(species)
            elif _CRITERION_BEFORE.search(clause[:start]) and not _DECLINED_CRITERION.match(clause[end:]):
                chosen.append(species)
    return list(dict.fromkeys(chosen))


def _amount_changes(text):
    from .extraction_grounding import MONEY_NUM,money_amounts

    if _FINANCIAL_WORDS.search(text):
        text=re.sub(r'(?:'+MONEY_NUM+r')\s*(?:원|억)(?=\s*(?:이었는지|였는지|인지|이\s*맞|맞는지))','',text)
    return bool(money_amounts(text))


def display_result(state,result,presentation,previous=None,*,previous_revision=None):
    if not supports(result):
        return None
    context=[]
    for clause in presentation.get('basis_clauses',()):
        if number:=_RECORD_NUMBER.search(clause):
            origin,revision=_comparison_record(state,clause)
            heading=f'계산 기록 #{number[1]}의 입력 근거'
        else:
            origin,revision=previous,previous_revision
            heading='변경 전 기록의 입력 근거'
        if supports(origin) and _is_sealed(origin):
            proof=calculation_source(state,origin,revision=revision)
            if detail:=describe_basis(origin,[clause],heading=heading,source=proof):
                context.append(detail)
        else:
            context.append('요청한 변경 전 입력의 근거를 저장된 비교 기록에서 찾지 못했습니다.')
    projection,missing=_projection(result,presentation['target'])
    if not projection:
        if context:
            return '\n\n'.join([*context,result['summary']])
        return '말씀하신 정책의 결과는 이번 계산에 없습니다.'
    scope=dict(seal=result['seal'],endpoint='direct',quotes=presentation['quotes'],**projection)
    if trace:=changed_inputs(previous,result,scope):
        scope['change_trace']=trace
    state['emission_review']=scope
    outcome=_describe(result,scope,missing)
    return '\n\n'.join([*dict.fromkeys(context),outcome])


def _candidate_ids(result):
    return [row['id'] for row in result['document']['candidates'] if row['id']!='baseline']


def _owner_ids(result,matches):
    candidates=_candidate_ids(result)
    names={'industrial_control' if match.lastgroup=='facility' else match.lastgroup for match in matches}
    return [key for key in candidates if key in names or 'all' in names
            or ('industrial' if key.startswith('industrial') else 'vehicle') in names]


def _view_chunks(text):
    for clause in _DISPLAY_CLAUSE.split(text):
        for segment in _SCOPE_JOIN.split(clause):
            start=0
            previous=None
            for owner in _OWNER.finditer(segment):
                if previous and (between:=segment[previous.end():owner.start()]) and (_mentions(between) or _financials(between)):
                    yield segment[start:owner.start()]
                    start=owner.start()
                previous=owner
            yield segment[start:]


def _metric_scope(result,assignments):
    if not any(assignments.values()):
        return None
    candidates=_candidate_ids(result)
    used={candidate for group in assignments.values() for key,ids in group.items() if key!='budget' for candidate in ids}
    ids=[candidate for candidate in candidates if candidate in used] or candidates
    view=dict(ids=ids)
    for group,items in assignments.items():
        view[group]=list(items)
        override={key:values for key,values in items.items() if key!='budget' and values!=ids}
        if override:
            view[group+'_candidates']=override
    return view


def _projection(result,text,previous=None,*,extend=False,filter_only=False):
    """Resolve each requested output against its clause's policy, using saved clauses only for continuations."""
    all_ids=_candidate_ids(result)
    prior={group:{key:metric_ids(previous,group,key) for key in previous.get(group,[])} if previous else {}
           for group in ('species','financials')}
    assignments={group:dict(items) if extend else {} for group,items in prior.items()}
    if filter_only:
        owners=list(_OWNER.finditer(text))
        ids=_owner_ids(result,owners) if owners else previous['ids']
        if not ids:
            return None,[]
        if extend or any(owner.lastgroup=='all' for owner in owners):
            return _metric_scope(result,{group:{key:[candidate for candidate in all_ids if candidate in set(existing)|set(ids)]
                                               for key,existing in items.items()} for group,items in prior.items()}),[]
        matches={group:{key:[candidate for candidate in ids if candidate in existing]
                        for key,existing in items.items() if key=='budget' or any(candidate in existing for candidate in ids)}
                 for group,items in prior.items()}
        if not any(matches.values()):
            matches={group:dict.fromkeys(items,ids) for group,items in prior.items()}
        return _metric_scope(result,matches),[]

    active=None
    unavailable=[]
    missing=[]
    for chunk in _view_chunks(text):
        owners=[owner for owner in _OWNER.finditer(chunk) if not re.match(NEG,chunk[owner.end():])]
        if owners:
            active=_owner_ids(result,owners)
            unavailable=[owner[0] for owner in owners if not _owner_ids(result,[owner])]
        for group,keys in (('species',_mentions(chunk)),('financials',_financials(chunk))):
            for key in keys:
                if key!='budget' and unavailable:
                    label=FINANCIAL_ITEMS[key] if group=='financials' else key
                    missing.extend(owner+' · '+label for owner in unavailable)
                ids=(all_ids if key=='budget' else active if active is not None
                     else prior[group].get(key,previous['ids'] if previous else all_ids))
                if not ids:
                    continue
                requested=set(ids)|set(assignments[group].get(key,[]))
                assignments[group][key]=[candidate for candidate in all_ids if candidate in requested]
    return _metric_scope(result,assignments),list(dict.fromkeys(missing))


def _selected_ids(result, text):
    candidates = [row['id'] for row in result['document']['candidates'] if row['id']!='baseline']
    named = [key for key,pattern in POLICIES.items() if re.search(pattern,text,re.I)]
    if not named:
        if re.search(r'사업장|산업|공장',text):
            named += [key for key in candidates if key.startswith('industrial')]
        if re.search(r'차량|자동차',text):
            named += [key for key in candidates if not key.startswith('industrial')]
    return [key for key in candidates if key in named] if named else candidates


def _reply(state, text):
    from .conversation import _say

    return _say(state,text)


def _open(state, text):
    from .conversation import new_state

    changed = deepcopy(state or new_state())
    if changed.get('result'):
        changed['result_revision'] = result_revision(changed)
        previous = changed.get('extraction') or {}
        if previous.get('applied_fields')==changed['result'].get('adapter_request',{}).get('fields'):
            steps = [*changed.get('extraction_history',[]), {key:value for key,value in previous.items() if key!='prior_steps'}]
            changed['extraction_history'] = steps[-12:]
    changed['revision'] += 1
    changed['view_request'] = '대화'
    changed['messages'].append(dict(role='user', content=text))
    changed.pop('ai_reply',None)
    changed['extraction'] = dict(message=text, interpreter='local', ai_updates={}, applied_fields={})
    return changed


def _confirm(state, text, values, config, *, changing=False):
    if config is None:
        return True
    try:
        accepted = select(text,values,(
            '이번 답변은 저장한 정책의 한 물질에 적용할 직접 배출 순감축률만 확인합니다. 음수는 증가입니다. 농도나 다른 물질의 조건은 바꾸지 마세요.'
            if changing else '저장된 결과에서 확인하려는 물질, 비용 항목과 정책 후보를 확인하세요. 예산 한도, 운영비, 총지출, 순현재비용은 서로 다른 항목입니다.'
        ),config)
    except ProviderError as error:
        state['extraction'].update(interpreter='llm_rejected' if changing else 'local_fallback',
                                   failure_code=error.code,read_only=not changing)
        state['interpreter']='local' if changing else 'local_fallback'
        return False
    applied = {row['key']:row['value'] for row in accepted}
    state['interpreter'] = 'compatible_llm'
    state['extraction'].update(interpreter='compatible_llm', ai_updates=applied, applied_fields=applied if changing else {},
        read_only=not changing,
        proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                        reason='요청의 물질·지표 또는 명시 비율을 원문과 대조') for row in accepted])
    return True


def _is_sealed(result):
    from clicomap.planning.documents import fingerprint

    return fingerprint({key:value for key,value in result.items() if key!='seal'})==result['seal']


def _saved_lookup(old,text,result,regions,config,*,projection,quotes=(),record_revision=None,missing=(),basis=()):
    from .policy_dates import FULL_DATE
    from clicomap.planning.integrated_policy import window
    from .source_draft import evidenced_quotes,with_evidence

    state=retain_turn(old,text,'')
    request=result['document']['request']
    place,issue=resolve(text,regions)
    if issue or place and place!=request['region']:
        state['messages'][-1]['content']=(str(issue) if issue else
            '열어 본 계산은 '+request['region_name']+'의 기록입니다. 요청하신 지역의 계산 기록을 선택해 주세요.')
        return state
    first,last=window(request)
    try:
        days=[date(int(year),int(month or named_month),int(day or named_day))
              for year,month,day,named_month,named_day in FULL_DATE.findall(text)]
    except ValueError:
        state['messages'][-1]['content']='조회할 날짜의 연·월·일을 확인해 주세요.'
        return state
    if any(not first<=day<=last for day in days):
        state['messages'][-1]['content']=f'열어 본 계산의 기간은 {first}~{last}입니다. 요청하신 날짜의 계산 기록을 선택해 주세요.'
        return state
    if days and first!=last and set(days)!={first,last} and not (
            len(days)==1 and (days[0]==first and re.search(r'시작|부터',text)
                             or days[0]==last and re.search(r'종료|까지',text))):
        state['messages'][-1]['content']=f'이 기록에는 {first}~{last} 전체의 합계가 있습니다. 조회할 기간 전체나 날짜별 기록을 선택해 주세요.'
        return state
    years={int(value) for value in re.findall(r'(?<!\d)(20\d{2})\s*년',text)}
    available=set(range(first.year,last.year+1))
    if re.search(r'CAPSS|기준연도|배출\s*재고',text,re.I):
        available.add(request['base_year'])
    if years-available:
        state['messages'][-1]['content']=f'열어 본 계산의 기간은 {first}~{last}입니다. 요청하신 연도의 계산 기록을 선택해 주세요.'
        return state
    if not projection:
        state['messages'][-1]['content']='말씀하신 정책의 결과는 현재 계산 기록에 없습니다.'
        return state
    if not _is_sealed(result):
        state['messages'][-1]['content']='저장된 계산 기록의 무결성을 확인할 수 없습니다. 다른 기록을 열어 주세요.'
        return state
    endpoint='concentration' if CONCENTRATION.search(text) and '배출' not in text else 'both' if CONCENTRATION.search(text) else 'direct'
    authored=evidenced_quotes([*quotes,text],state['messages'])
    prior=evidenced_quotes(quotes,state['messages'])
    viewed=dict(seal=result['seal'],endpoint=endpoint,quotes=authored[-6:],**projection)
    if _CHECK_RATE.search(text):
        viewed['show_rates']=True
    evidence=dict(quote=text,**({'context_quotes':prior} if prior else {}))
    candidates=[]
    species=viewed['species']
    financials=viewed.get('financials',[])
    if species:
        candidates.extend([dict(key='emission_review_species',value=species,label='저장 결과에서 조회할 물질',**evidence),
                           dict(key='emission_review_endpoint',value=endpoint,label='조회할 지표',**evidence)])
    if financials:
        viewed['financials']=list(financials)
        candidates.append(dict(key='emission_review_financials',value=[FINANCIAL_ITEMS[item] for item in financials],
                               label='저장 결과에서 조회할 비용 항목',**evidence))
    if basis:
        candidates.append(dict(key='emission_review_basis',value=[question_kind(part) for part in basis],
                               label='비율·금액의 출처, 가정 근거 또는 저장 원문 조회',**evidence))
    mappings={group:viewed[group+'_candidates'] for group in ('species','financials') if group+'_candidates' in viewed}
    if mappings or viewed['ids']!=_candidate_ids(result):
        selection=dict(default_candidates=viewed['ids'],**mappings) if mappings else viewed['ids']
        candidates.append(dict(key='emission_review_candidates',value=selection,label='물질·비용 항목별로 조회할 정책 후보',**evidence))
    question=with_evidence(text,prior,state['messages']) if prior and config is not None else text
    confirmed=_confirm(state,question,candidates,config)
    state['extraction']['message']=text
    state['emission_review']=viewed
    content=_describe(result,viewed,missing)
    if basis:
        proof=calculation_source(old,result,revision=record_revision)
        if detail:=describe_basis(result,basis,fallback=projection,previous=scope_for(old,result),source=proof):
            content=detail+'\n\n'+content
    if record_revision is not None:
        state['extraction']['saved_result_view']=dict(revision=record_revision,seal=result['seal'])
        content=f'저장된 계산 기록 #{record_revision}을 확인했습니다.\n\n'+content
    if not confirmed:
        content='AI 확인을 완료하지 못해 저장된 계산과 원문에서 확인한 항목으로 안내합니다.\n\n'+content
    state['messages'][-1]['content']=content
    return state


def _clear_intent(state):
    draft=state.pop(INTENT,None)
    if draft and (state.get('clarification') or {}).get('choices')==[VIEW,CRITERION]:
        state['clarification']=draft.get('prior_clarification')


def _short_species(text,mentions):
    if len(mentions)!=1:
        return None,''
    species,quote=next(iter(mentions.items()))
    tail=re.fullmatch(_BRIEF.pattern+re.escape(quote)+r'\s*(로요?|으로요?|도요?|만요|요|이요)?[.!?]?',text,re.I)
    return (species,tail[1] or '') if tail else (None,'')


def _comparison_record(state,text):
    current=state.get('result')
    if explicit:=_RECORD_NUMBER.search(text):
        from .meeting_brief_question import find_record

        found=find_record(state,int(explicit[1]))
        if found and supports(found[1]):
            return found[1],None if current and result_revision(state)==found[0] else found[0]
        return None,None
    scope=state.get('emission_review') or {}
    view=(state.get('extraction') or {}).get('saved_result_view') or {}
    if scope.get('seal') and scope['seal']==view.get('seal') and not re.search(r'현재|이번\s*계산|지금\s*계산',text):
        from .meeting_brief_question import find_record

        found=find_record(state,view['revision'])
        if found and supports(found[1]) and found[1]['seal']==view['seal']:
            return found[1],None if current and result_revision(state)==found[0] else found[0]
    if supports(current):
        return current,None
    for record in reversed(state.get('history',[])):
        result=record['result']
        if not supports(result):
            continue
        if _PAST_RECORD.search(text):
            return result,record['revision']
    return None,None


def basis_dialogue(old,text,resources,*,config=None):
    """Open input evidence without treating numbers in the question as proposed inputs."""
    if not old or old.get('route') not in ('comparison','regional_iam') or RESET.search(text):
        return None
    clauses=_comparison_clauses(part for part,held in _followup_parts(text) if not held)
    if not clauses:
        return None
    changes,lookups=clauses
    if changes or not (basis:=[part for part in lookups if is_basis_clause(part)]):
        return None
    result,record_revision=_comparison_record(old,text)
    if not result and not _RECORD_NUMBER.search(text):
        last=next((entry for entry in reversed(old['history']) if supports(entry['result']) and
                   entry['result']['document']['request']['region']==old['fields'].get('region')),None)
        if last:
            result,record_revision=last['result'],last['revision']
    if not result:
        return retain_turn(old,text,'입력값의 근거를 확인할 수 있는 비교 기록을 열어 주세요.')
    previous=scope_for(old,result)
    projection,missing=_projection(result,'. '.join(lookups),previous)
    if not projection and previous and not (_mentions(text) or _financials(text)):
        projection,missing=_projection(result,text,previous,filter_only=True)
    if not projection and not missing:
        return retain_turn(old,text,'근거를 확인할 정책과 감축률 또는 비용 항목을 알려주세요.')
    return _saved_lookup(old,text,result,resources['regions'],config,projection=projection,record_revision=record_revision,
                         missing=missing,basis=basis)


def saved_dialogue(old,text,resources,*,config=None,today=None):
    """Route a saved ledger view and ask when the same phrase could change the objective."""
    from .grounded_reply import choice_position

    if not old or old.get('route') not in ('comparison','regional_iam') or RESET.search(text):
        return None
    if inquiry:=basis_dialogue(old,text,resources,config=config):
        return inquiry
    result,record_revision=_comparison_record(old,text)
    if not result:
        if (_RECORD_NUMBER.search(text) and _LOOKUP.search(text) and (_mentions(text) or _financials(text))
                and not (_has_edit(text) or _amount_changes(text))):
            return retain_turn(old,text,'요청하신 번호의 배출 비교 기록을 찾지 못했습니다. 기록에서 비교할 계산을 선택해 주세요.')
        return None
    if (record_revision is None and (draft:=old.get(INTENT)) and draft.get('seal')==result['seal']
            and draft.get('revision')==result_revision(old)):
        pos=choice_position(text)
        if pos in (1,2) or re.fullmatch(r'결과만(?:\s*(?:보여\s*줘|볼게요|요))?[.!?]?|기준(?:으로|을)(?:\s*(?:바꿔\s*줘|할게요|요))?[.!?]?',text) or text in (VIEW,CRITERION):
            saved=deepcopy(old)
            _clear_intent(saved)
            if pos==2 or text==CRITERION or text.startswith('기준'):
                from .conversation import _respond

                row=dict(key='primary_pollutant',value=draft['species'],label='변경할 비교 기준 물질',
                         quote=draft['quote'],context_quotes=[text])
                if pos:
                    row.update(option_number=pos,scope_quote=text)
                return _respond(saved,text,resources,use_llm=config is not None,config=config,today=today,comparison_focus=row)
            return _saved_lookup(saved,text,result,resources['regions'],config,
                                 projection=dict(species=[draft['species']],ids=_candidate_ids(result)),quotes=[draft['quote']])
        if pos or re.fullmatch(r'(?:네|예|응|맞아요|그렇게요|좋아요|둘\s*다)[.!?]?',text):
            return retain_turn(old,text,old['clarification']['prompt'])
    view_text='\n'.join(part for part,held in _followup_parts(text) if not held) if re.search(_KEEP,text) else text
    mentions=_mentions(view_text)
    species,suffix=_short_species(view_text,mentions)
    scope=scope_for(old,result)
    if record_revision is None and species and suffix in ('로','로요','으로','으로요') and not old.get('clarification'):
        prompt=f'{species}의 저장 결과를 볼까요, 아니면 비교 기준을 {species}로 바꿀까요?'
        state=retain_turn(old,text,prompt)
        state[INTENT]=dict(seal=result['seal'],revision=result_revision(old),species=species,quote=text,
                           prior_clarification=old.get('clarification'))
        state['clarification']=dict(prompt=prompt,choices=[VIEW,CRITERION],reason='조회와 기준 변경 중 원하는 작업을 확인합니다.')
        return state
    if (_has_edit(view_text) or _FINANCIAL_EDIT.search(view_text) or _amount_changes(view_text) or _percentage_change(view_text)
            or _OTHER_RESULT.search(view_text) or _OTHER_PERIOD.search(view_text) or
            CONCENTRATION.search(view_text) and not _SAVED.search(text)):
        return None
    viewing=not old.get('clarification') or record_revision is not None
    candidate=bool(scope and _CANDIDATE_QUOTE.fullmatch(text) and viewing)
    brief=bool(scope and species and suffix not in ('로','로요','으로','으로요') and viewing)
    finance=_financials(view_text)
    lookup=bool(_LOOKUP.search(view_text) or (finance or mentions and _OUTCOME_NOUN.search(view_text))
                and re.search(r'(?:만요?|도요?|은요|는요|이요)[.!?]?$',view_text))
    whole_scope=bool(scope and any(owner.lastgroup=='all' for owner in _OWNER.finditer(text)))
    if not ((mentions or finance or scope and _OUTCOME_NOUN.search(text) or whole_scope) and lookup or candidate or brief):
        return None
    projection,missing=_projection(result,view_text,scope,extend=bool(scope and _ADDITIONAL.search(view_text)),
                                   filter_only=bool(scope and not (mentions or finance)))
    saved=deepcopy(old)
    _clear_intent(saved)
    return _saved_lookup(saved,text,result,resources['regions'],config,projection=projection,
                         quotes=scope.get('quotes',[]) if scope else (),record_revision=record_revision,missing=missing)


def _describe(result,scope,missing=()):
    from clicomap.reporting.capss_basis import INDEX, RELEASES

    title = result['document']['request']
    data = [] if scope['endpoint']=='concentration' else rows(result,scope)
    from clicomap.planning.integrated_policy import window

    first,last=window(title)
    details=[f"{title['region_name']} · {first}~{last}"]
    if scope['species']:
        details[0]+=f" · CAPSS {title['base_year']}년"
    for row in data[:8]:
        value, stock, period = row['reduction_tonnes'],row['inventory_tpy'],row['period_tonnes']
        label = (row['name']+' · ' if len(scope['ids'])>1 else '')+row['pollutant']
        baseline = f'기준 {_n(stock, 6)}t/년' if stock is not None else '기준 배출 미확보'
        if value is not None:
            change = '직접 증가량' if value < 0 else '직접 감축량'
            rate = f" 적용 비율 {_n(row['rate'], 6)}%." if scope.get('show_rates') and row['rate'] is not None else ''
            details.append(f"- **{label} {change}** {_n(abs(value)*1000, 3)}kg. {row['reason']}.{rate}")
        elif period is not None and row['method']!='activity_factors':
            details.append(f"- **{label}** {baseline}, 연중 균등 환산으로 시행일 기준 {_n(period*1000, 3)}kg. {row['reason']}.")
        else:
            details.append(f"- **{label}** {row['reason']}.")
    if scope['endpoint']!='direct':
        details.append(f"- **지역 대기농도** {title['region_name']}의 같은 기간·기상에서 정책 적용 전후의 대기 확산·화학반응 자료가 필요합니다.")
    if scope.get('financials'):
        for entry in financial_columns(result,scope)[2]:
            details.append(f'- **{entry.label}** {entry.expression}')
    if len(data)>8:
        details.append('전체 후보와 물질별 결과는 분석의 공동 배출 원장에서 확인할 수 있습니다.')
    if missing:
        details.append('요청한 정책이 이 기록에 없어 함께 표시하지 못한 항목이 있습니다. '+' · '.join(missing))
    paragraphs=[details[0],'\n'.join(details[1:])]
    if scope['species']:
        source=RELEASES.get(title['base_year'], ('', INDEX))[1]
        paragraphs.append(f'[CAPSS 공개 배출량 통계]({source})')
    return '\n\n'.join(paragraphs)


def _apply(state,text,result,scope,candidate,species,value,config):
    doc = result['document']
    prefix = 'industrial_' if candidate.startswith('industrial') else 'vehicle_'
    key = prefix+SPECIES_KEYS[species]+'_pct'
    label = next(row['name'] for row in doc['candidates'] if row['id']==candidate)
    targeted = dict(species=[species], ids=[candidate])
    item = rows(result,targeted)[0]
    fields = result['adapter_request']['fields']
    if fields.get('traffic_scheme') and prefix=='vehicle_':
        return _reply(state,'이 차량 계산은 2부제 참여·면제·주행 조건에서 공통 활동 변화를 계산합니다. 직접 감축률을 적용하려면 비교 방법을 바꿔 주세요.')
    if item['inventory_tpy'] is None or item['method'] not in ('rate','unassessed','shared_activity'):
        return _reply(state,'이 방식으로 직접 감축률을 적용할 기준 배출 소계를 확인할 수 없습니다. '+item['reason']+'.')
    if not -1000<=value<=100 or text.count('%')!=1:
        return _reply(state,'한 가지 직접 배출 변화를 알려주세요. 이 계산의 범위는 감축 0~100%, 증가 0~1,000%입니다.')
    supplied = [dict(key=key, value=value, label=f'{label} {species} 직접 배출 순감축률(%)', quote=text)]
    if not _confirm(state,text,supplied,config,changing=True):
        return _reply(state,'이번 비율을 AI가 확인하지 못했습니다. 기존 계산을 유지했습니다. 물질과 직접 배출 순감축률을 다시 알려주세요.')
    old = result['adapter_request']
    f = {**fields,key:value}
    question = (old['question']+'\n추가 조건: '+text)[-4000:]
    calculated = comparison(f,comparison_snapshot(doc),question,old['today'])
    validate_result(calculated)
    scopes={group:{item:metric_ids(scope,group,item) for item in scope.get(group,[])} for group in ('species','financials')}
    assigned=set(scopes['species'].get(species,[]))|{candidate}
    scopes['species'][species]=[key for key in _candidate_ids(calculated) if key in assigned]
    scope={key:value for key,value in scope.items() if key not in ('species_candidates','financials_candidates','change_trace')}
    scope.update(seal=calculated['seal'],**_metric_scope(calculated,scopes))
    archive_result(state)
    state.update(fields=f,result=calculated,question=question,emission_review=scope,clarification=None)
    state['extraction'].update(local_updates={key:value},applied_fields=deepcopy(f),
                               prior_steps=deepcopy(state.get('extraction_history',[])))
    for field in ('view_request','pending_recheck','policy_tradeoff','explanation'):
        state.pop(field,None)
    mass = next(row['reduction_tonnes'] for row in calculated['document']['species_ledger']
                if row['candidate_id']==candidate and row['pollutant']==species)
    change = '증가' if value < 0 else '감축'
    return _reply(state,f'**{label}의 {species} 직접 {change}율 {_n(abs(value),3)}%**를 적용해 {_n(abs(mass)*1000,3)}kg을 계산했습니다. 기존 배출 기준·평가기간·비용 조건을 유지했습니다.\n\n'+
                  _describe(calculated,scope))


def try_respond(state,text,regions,*,config=None):
    if RESET.search(text):
        return None
    old = state or {}
    result = old.get('result')
    comparison_ready = supports(result) and old.get('route')=='comparison'
    scope = scope_for(old,result) if comparison_ready else None
    mentions = _mentions(text)
    concentration = CONCENTRATION.search(text)
    explain = bool(WHY.search(text) and (BLANK.search(text) or scope and concentration)
                   and (mentions or scope or comparison_ready and concentration))
    explicit = [(species,match) for species in mentions for match in species_rate_matches(text,species)]
    bare = BARE_RATE.fullmatch(text) if scope and scope['endpoint']!='concentration' else None
    non_emission_edit = bool(comparison_ready and (scope or mentions) and OUTCOME_CHANGE.search(text)
                             and '%' in text and not MULTIPLE_INPUTS.search(text)
                             and re.search(r'넣|적용|변경|바꿔|가정|입력',text))
    edit = bool(comparison_ready and (bare or non_emission_edit or explicit and not MULTIPLE_INPUTS.search(text)
               and re.search(r'직접\s*배출|순\s*감축률|배출량?\s*(?:감축률|감소)',text)))
    if not (explain or edit) or edit and not explain and criterion_species(text):
        return None
    changed = _open(old,text)
    if not comparison_ready:
        if old.get('result') or not mentions:
            return None
        note = ('배출량과 주변 대기농도는 따로 확인합니다. 직접 배출량에는 대상 지역의 기준 배출과 정책별 감축 근거가 필요합니다. '
                '대기농도는 같은 지역·기간의 기상과 대기화학 반응에 따라 달라집니다. '
                '확인할 분석 기록을 열어 주시면 무엇이 비어 있는지 그 계산에서 확인할 수 있습니다.')
        candidates = [dict(key='emission_review_species',value=list(mentions),label='확인할 물질',quote=text)]
        _confirm(changed,text,candidates,config)
        return _reply(changed,note)
    doc = result['document']
    place, issue = resolve(text,regions)
    if issue or place and place!=doc['request']['region']:
        return _reply(changed,str(issue) if issue else
                      '열어 본 계산은 '+doc['request']['region_name']+'의 기록입니다. 요청하신 지역의 계산 기록을 선택해 주세요.')
    ids = _selected_ids(result,text)
    if not ids:
        return _reply(changed,'말씀하신 정책은 현재 계산의 후보에 없습니다. 검토할 후보의 분석 기록을 선택해 주세요.')
    validate_result(result)
    if not explain and edit:
        proposed = dict(scope) if scope else dict(seal=result['seal'], species=list(mentions), ids=ids, endpoint='direct')
        if non_emission_edit or concentration or (len(explicit)!=1 and not bare):
            return _reply(changed,'직접 배출과 지역 농도에 적용할 값은 다릅니다. 직접 배출 순감축률을 물질 하나와 함께 알려주세요.')
        if bare:
            pending = [(row['candidate_id'],row['pollutant']) for row in rows(result,proposed)
                       if row['method']=='unassessed' and row['inventory_tpy'] is not None]
            if len(pending)!=1:
                return _reply(changed,'어느 후보의 어느 물질에 적용할 직접 배출 순감축률인지 알려주세요.')
            if float(bare[1])<0:
                return _reply(changed,'배출 증가를 뜻한다면 물질과 양의 비율에 “증가”를 붙여 주세요.')
            candidate,species = pending[0]
            return _apply(changed,text,result,proposed,candidate,species,float(bare[1]),config)
        species, match = explicit[0]
        if len(ids)>1 and scope and not _has_candidate(text):
            ids = metric_ids(scope,'species',species)
        if len(ids)!=1:
            labels = [row['name'] for row in doc['candidates'] if row['id'] in ids]
            return _reply(changed,'직접 감축률을 적용할 정책을 하나 골라주세요. 후보는 '+' · '.join(labels)+'입니다.')
        value = float(match[2])
        if value<0 or re.match(NEG,text[match.end():]) or re.search(r'%\s*(?:이하|이상|~|부터)',text):
            return _reply(changed,'이번 비교에 적용할 직접 배출의 감축 또는 증가 비율을 하나만 알려주세요.')
        return _apply(changed,text,result,proposed,ids[0],species,-value if '증가' in match[0] else value,config)
    endpoint = ('concentration' if concentration and '배출' not in text
                else 'both' if concentration or 'PM2.5' in mentions and '배출' not in text else 'direct')
    selected = list(mentions) or (scope['species'] if scope else ['PM2.5'])
    accepted = [dict(key='emission_review_species',value=selected,label='확인할 물질',quote=text),
                dict(key='emission_review_endpoint',value=endpoint,label='확인할 지표',quote=text)]
    scope = dict(seal=result['seal'],species=selected,ids=ids,endpoint=endpoint)
    confirmed = _confirm(changed,text,accepted,config)
    changed.update(emission_review=scope,clarification=None)
    content = _describe(result,scope)
    if not confirmed:
        content = 'AI 확인을 완료하지 못해 저장된 계산과 원문에서 확인한 물질로 안내합니다.\n\n'+content
    return _reply(changed,content)
