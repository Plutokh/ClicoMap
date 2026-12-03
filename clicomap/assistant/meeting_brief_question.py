"""Open a read-only meeting summary from the exact calculation the user named."""

from copy import deepcopy
import re

from .conversation_state import result_revision
from .provider import ProviderError
from .source_selection import select


VIEW = '회의용 한 장'
OPEN = '이 계산의 회의용 한 장 보기'
SHEET = re.compile(r'한\s*(?:장|쪽|페이지)|1\s*(?:장|쪽|페이지)|요약\s*본|회의\s*(?:자료|용)|인쇄\s*용')
PURPOSE = re.compile(r'계산\s*(?:기록|과정|순서|흐름)|'
                     r'사업비|비용|가동|배출|(?:정책|분석|결과|조건|대안)의?\s*(?:요약|한\s*장)')
ACTION = re.compile(r'보여|보게|보기|정리|설명|요약|만들|뽑아|출력|인쇄|내려받|PDF|한\s*(?:장|쪽)(?:으로|짜리)', re.I)
EDIT = re.compile(r'새\s*질문|처음부터|새로\s*계산|다른\s*정책|다시\s*계산|재계산|'
                  r'(?:바꿔|늘려|줄여|높여|낮춰|올려|내려|되돌려|복원해)\s*(?:서|주세요|주고|줘|다음|(?=[.!?,;\n]|$))|'
                  r'(?:바꾸|늘리|줄이|높이|낮추|올리|내리)(?:고|면|되)|'
                  r'(?:변경|수정|조정|추가|제외|가정|적용|연장|단축)(?:해|하고|한\s*뒤|하면|\s*다음)|빼고')
RECORD = re.compile(r'(?:(?:계산|분석)\s*기록\s*(?:#|번호\s*)?|기록\s*#)(\d{1,9})\s*(?:번|호)?|'
                    r'(?<!\d)(\d{1,9})\s*번\s*(?:계산|분석)(?:\s*기록)?')
_PAST = re.compile(r'(?:이전|과거|예전|지난|직전)\s*(?:계산|분석|정책안)')
_BEFORE_EDIT = re.compile(r'(?:바꾸기\s*전|변경\s*전)\s*(?:의\s*)?(?:계산|분석|결과)')
_SUBJECT = r'(?:(?:계산|분석|검토)\s*(?:과정|결과|기록|흐름|요약)?|결과|조건|대안|사업비)'
_PRESENTATION = re.compile(
    r'(?:(?:그\s*(?:다음|뒤)|이어서|이번에는)\s*,?\s*)?'
    r'(?:(?:회의|발표|보고)\s*(?:용|자료)(?:으로|로)?\s*)?'
    r'(?:(?:그|새|새로운|이번|바뀐|바꾼|갱신한|변경된|이전|과거|예전|지난|직전|'
    r'(?:바꾸기|변경)\s*전(?:의)?)\s*)?'
    rf'(?:{_SUBJECT}(?:\s*의\s*{_SUBJECT})?)?'
    r'(?:를|을|도|만|은|는)?\s*(?:(?:회의|발표|보고)\s*용(?:으로)?\s*)?'
    r'(?:한\s*(?:장|쪽|페이지)|1\s*(?:장|쪽|페이지)|요약\s*본)\s*(?:으로|로)?\s*'
    r'(?:보여\s*(?:줘요?|주세요|주고)|(?:정리|설명|요약|만들어|뽑아)\s*(?:해\s*)?(?:줘요?|주세요|주고)|'
    r'(?:정리|설명|요약)할\s*수\s*있어(?:요)?)[.!?]?$')
_ATTACHED = re.compile(r'(?:바꿔|늘려|줄여|높여|낮춰|올려|내려|변경해|수정해|조정해|적용해|되돌려|복원해)서(?=\s)')
_VIEW_THEN_EDIT = re.compile(r'(?:보여|정리해|설명해|요약해)\s*주고(?=[\s,，])')


def requested(text, state=None):
    wording = text.strip()
    context = (state or {}).get('result') and re.search(r'회의\s*(?:용|자료)|보고\s*(?:용|서)|기록\s*#',wording)
    return wording==OPEN or bool(SHEET.search(wording) and (PURPOSE.search(wording) or context) and ACTION.search(wording))


def read_only(text,state=None):
    return requested(text,state) and not EDIT.search(text)


def split_request(text):
    """Keep the mutation and the requested presentation in separate source spans."""
    if not EDIT.search(text):
        return None
    from .dialogue_updates import _parts

    def is_view(clause):
        normal = RECORD.sub('계산 기록',clause)
        normal = re.sub(r'계산 기록(?:(?:과|와|랑)\s*계산 기록)+','계산 기록',normal)
        return _PRESENTATION.fullmatch(normal)

    parts = _parts(text)
    if len(parts)>1 and is_view(parts[-1]):
        edit = text[:text.rfind(parts[-1])].rstrip(' ,，;\n')
        if EDIT.search(edit):
            return edit,parts[-1]
    if len(parts)>1 and is_view(parts[0]):
        edit = text[len(parts[0]):].lstrip(' .,，;\n')
        if EDIT.search(edit):
            return edit,parts[0]
    for join in _ATTACHED.finditer(text):
        clause = text[join.end():].strip()
        if is_view(clause):
            return text[:join.end()-1],clause
    for join in _VIEW_THEN_EDIT.finditer(text):
        clause = text[:join.end()]
        edit = text[join.end():].lstrip(' ,，;\n')
        if is_view(clause) and EDIT.search(edit):
            return edit,clause
    return None


def _show_result(answer, revision, result):
    answer['meeting_brief'] = dict(revision=revision,seal=result['seal'])
    answer['view_request'] = VIEW


def finish_turn(previous, answer, text):
    """Carry the output request only while the same input change is being resolved."""
    from .conversation_state import _SCOPE_FIELDS, _extends_request, _unchanged

    pending = (previous.get('meeting_brief') or {}).get('pending')
    if pending and (pending.get('route')!=previous.get('route') or
                    pending.get('revision')!=(result_revision(previous) if previous.get('result') else None)):
        pending = None
    split = split_request(text)
    selection = answer.get('meeting_brief') or {}
    if 'pending' in selection:
        answer.pop('meeting_brief',None)
        selection = {key:selection[key] for key in ('revision','seal') if key in selection}
        if selection:
            answer['meeting_brief'] = selection
    result = answer.get('result')
    prior = previous.get('result')
    if not (split or pending):
        # Preserve presentation follow-ups with a less constrained subject description.
        if result and result!=prior and not answer.get('clarification') and requested(text,previous) and EDIT.search(text):
            if RECORD.search(text) or _PAST.search(text) or _BEFORE_EDIT.search(text):
                answer['messages'][-1]['content'] += (
                    '\n\n회의용으로 열 과거 기록을 특정하지 못했습니다. 계산 기록 번호를 넣어 보기를 요청해 주세요.')
            else:
                _show_result(answer,result_revision(answer),result)
        return answer
    same_route = answer.get('route')==previous.get('route')
    same_scope = same_route and all(_unchanged(previous['fields'],answer['fields'],name) for name in _SCOPE_FIELDS)
    unresolved = answer.get('input_disambiguation') or answer.get('pending_recheck')
    waiting = unresolved and answer.get('clarification')
    if selection.get('seal') and answer.get('view_request')==VIEW:
        if pending and same_scope and waiting:
            answer['meeting_brief'] = {**selection,'pending':pending}
        return answer
    if result and result!=prior and not answer.get('clarification') and (
            split or same_scope and _extends_request(previous,answer,text)):
        source = split[1] if split else pending.get('output','')
        previous_revision = result_revision(previous) if prior else None
        before = previous_revision if split else pending.get('before',previous_revision)
        selected, notice = _resolve_record(answer,source,before=before)
        if selected:
            _show_result(answer,*selected)
            if selected[0]!=result_revision(answer):
                answer['messages'][-1]['content'] += (
                    f'\n\n현재 조건은 계산 기록 #{result_revision(answer)}에 반영했습니다. '
                    f'요청하신 과거 계산 기록 #{selected[0]}을 회의용으로 열었습니다.')
        else:
            answer.pop('meeting_brief',None)
            answer['messages'][-1]['content'] += '\n\n'+notice
        return answer
    continuing = same_scope and (answer.get('question')==previous.get('question')
                                 or _extends_request(previous,answer,text))
    if waiting and (split or pending and continuing):
        revision = result_revision(answer) if result else None
        output = (dict(output=split[1],before=result_revision(previous) if prior else None) if split else
                  {key:pending[key] for key in ('output','before') if key in pending})
        answer['meeting_brief'] = {**selection,'pending':dict(route=answer['route'],revision=revision,**output)}
    return answer


def find_record(state, revision=None):
    current = state.get('result')
    if current:
        active = result_revision(state)
        if revision is None or revision==active:
            return active,current
    if revision is not None:
        return next(((row['revision'],row['result']) for row in reversed(state.get('history',[]))
                     if row['revision']==revision),None)
    return None


def selected_record(state):
    selection = state.get('meeting_brief') or {}
    if not selection.get('seal'):
        return find_record(state)
    found = find_record(state,selection.get('revision'))
    return found if found and found[1]['seal']==selection.get('seal') else None


def _resolve_record(state, text, *, before=None):
    references = {int(match[1] or match[2]) for match in RECORD.finditer(text)}
    if len(references)>1:
        return None,'회의용 한 장에 넣을 계산 기록을 하나 골라 주세요. 여러 기록의 차이는 “저장된 분석 비교”에서 볼 수 있습니다.'
    revision = next(iter(references),None)
    if revision is None and _BEFORE_EDIT.search(text):
        revision = before
    if revision is None and (_PAST.search(text) or _BEFORE_EDIT.search(text)):
        return None,'어느 기록을 사용할까요? 기록 메뉴에서 지난 분석을 열고 다시 요청하거나 대화에 계산 기록 번호를 적어 주세요.'
    if saved := find_record(state,revision):
        return saved,None
    notice = (f'이 대화에서 계산 기록 #{revision}을 찾지 못했습니다.'
              if revision is not None else '회의용으로 정리할 계산이 아직 열려 있지 않습니다.')
    return None,notice+' 기록 메뉴에서 제출할 분석을 열거나 정책 조건을 알려 계산을 시작해 주세요.'


def respond(state,text,regions,*,config=None):
    from .conversation import new_state, _say
    from .region_intake import resolve

    updated = deepcopy(state or new_state())
    if updated.get('result'):
        updated['result_revision'] = result_revision(updated)
        prior = updated.get('extraction') or {}
        if prior.get('applied_fields')==updated['result'].get('adapter_request',{}).get('fields') and not prior.get('read_only'):
            steps = [*updated.get('extraction_history',[]),{key:value for key,value in prior.items() if key!='prior_steps'}]
            updated['extraction_history'] = steps[-12:]
    updated['revision'] += 1
    updated['view_request'] = '대화'
    updated['messages'].append(dict(role='user',content=text))
    updated['extraction'] = dict(message=text,interpreter='local',ai_updates={},applied_fields={},read_only=True)
    updated.pop('ai_reply',None)
    saved, notice = _resolve_record(updated,text)
    if saved is None:
        return _say(updated,notice)
    revision,result = saved
    place,issue = resolve(text,regions)
    document = result['document']
    region = (document.get('request') or {}).get('region') or document.get('region')
    if isinstance(region,dict):
        region = region.get('code')
    if issue or place and place!=region:
        return _say(updated,str(issue) if issue else '요청하신 지역과 열린 계산의 지역을 대조할 수 없습니다. 해당 지역의 기록을 먼저 열어 주세요.')
    if config is not None and text!=OPEN:
        items = [dict(key='meeting_brief_view',value='one_page',label='기존 계산의 회의용 한 장',quote=(SHEET.search(text) or ACTION.search(text))[0])]
        if match := RECORD.search(text):
            items.append(dict(key='meeting_brief_revision',value=revision,label='읽을 계산 기록 번호',quote=match[0]))
        try:
            chosen = select(text,items,'이미 저장된 계산을 설명할 보기와 기록 번호만 고르세요. 입력·계수·결과를 수정하지 마세요.',config)
        except ProviderError as error:
            updated['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
            return _say(updated,'AI가 정리 범위를 확인하지 못했습니다. 계산 기록은 유지했습니다. “'+OPEN+'”를 선택하면 현재 기록을 열 수 있습니다.')
        applied = {row['key']:row['value'] for row in chosen}
        updated['extraction'].update(interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                            reason='계산에 손대지 않는 읽기 요청을 원문과 대조') for row in chosen])
    _show_result(updated,revision,result)
    return _say(updated,f'계산 기록 #{revision}을 회의용 한 장으로 열었습니다. 입력, 숫자를 대입한 식, 원래 분석 결과를 나란히 볼 수 있습니다.')
