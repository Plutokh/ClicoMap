"""Route requests about what the forecast and policy evidence can establish."""

from copy import deepcopy
import re

from clicomap.planning.forecast_review_focus import THRESHOLDS, interpret
from clicomap.reporting.policy_evidence_scope import KIND, build

from .conversation_state import archive_result
from .forecast_review_intake import OTHER_SPECIES, period, resolve_region
from .provider import ProviderError
from .region_intake import is_region_reply
from .source_selection import select


FORECAST = re.compile(r'예측|예보|하루\s*앞\s*전망|PM\s*2[.]5\s*전망', re.I)
HEALTH = re.compile(r'건강\s*(?:영향|편익)|역학')
CAUSAL = re.compile(r'(?:정책|조치)(?:의)?\s*(?:인과효과|인과\s*효과|효과)|(?:시행|적용).{0,8}(?:미시행|미적용)')
TRANSFER = re.compile(r'그대로\s*(?:쓸|사용)|대신\s*(?:쓸|사용)|인과효과|서로\s*구분')
HEALTH_ASSUMPTIONS = re.compile(r'인과\s*(?:가정|전제)|교란|노출\s*(?:오분류|측정\s*한계)|위험계수.{0,12}(?:한계|가정)')
LOCAL_SPLIT = re.compile(r'(?:학습|훈련)\s*(?:밖|외|제외)|(?:학습|훈련|보정|개발)\s*(?:기간|구간|자료)')
OVERLAP = re.compile(r'겹치|겹침|중복|기간\s*경계|분리')
CHAIN = re.compile(r'현재\s*(?:결과|분석).{0,28}추가.{0,16}(?:자료|증거|근거)')
VERSIONS = re.compile(r'(?:날짜|연도|기간).{0,28}(?:버전|판본|원장\s*정보|지문)|(?:버전|판본).{0,28}(?:날짜|연도|기간)')
DATE = re.compile(r'(?<!\d)(?:20\d{2}\s*년|20\d{2}[-./]\d|\d{1,2}\s*월)')
ENTIRE_ARCHIVE = re.compile(r'보유\s*(?:원장|자료|기간)(?:\s*.*?)(?:전체|전부|모두)|(?:전체|전부)\s*보유\s*기간')
ACCURACY = re.compile(r'정확도|오차|포함률|과소예측|과대예측')
CONTINUATION = re.compile(r'이\s*(?:기준|조건|기간|표본)|같은\s*(?:기준|조건|기간|표본)')


def _intent(text, base, prior):
    forecast = FORECAST.search(text)
    health = HEALTH.search(text)
    if (split := LOCAL_SPLIT.search(text)) and OVERLAP.search(text) and (forecast or base or re.search(r'관측|고농도',text)):
        return 'coverage', split[0]
    if (assumptions := HEALTH_ASSUMPTIONS.search(text)) and (health or base.get('intent')=='health_assumptions'):
        return 'health_assumptions', assumptions[0]
    if (transfer := TRANSFER.search(text)) and forecast and CAUSAL.search(text):
        return 'causality', transfer[0]
    if (chain := CHAIN.search(text)) and (forecast and health or base or prior):
        return 'evidence_chain', chain[0]
    if (versions := VERSIONS.search(text)) and (base or forecast and (health or LOCAL_SPLIT.search(text))):
        return 'versions', versions[0]
    return None, None


def _prior_state(previous, region):
    from .conversation_state import result_revision

    candidates = [dict(result=previous['result'],revision=result_revision(previous))] if previous.get('result') else []
    candidates.extend(reversed(previous.get('history', [])))
    for entry in candidates:
        if entry['result']['kind'] not in ('forecast','forecast_review','regional_iam'):
            continue
        document = entry['result']['document']
        request = document.get('request', {})
        code = document.get('region') or request.get('region')
        if region and code != region:
            continue
        saved = entry['result']
        rows = [['보관 기록',f"#{entry['revision']} · {saved['seal'][:12]}"]]
        if bounds := document.get('window'):
            if isinstance(bounds, (list, tuple)):
                rows.append(['평가 날짜','~'.join(bounds)])
        elif day := document.get('target_date'):
            rows.append(['대상일',day])
        elif 'start' in document and 'end' in document:
            rows.append(['평가 날짜',document['start']+'~'+document['end']])
        for row in saved['metrics'][:2]:
            if isinstance(row['value'], (int,float)):
                rows.append([row['label'],f"{row['value']:,.6g} {row['unit']}".strip()])
        return dict(title=saved['title'],rows=rows)
    return None


def try_respond(previous, text, resources, *, config=None):
    from .conversation import new_state
    from .conversation_state import result_revision

    previous = previous or {}
    active = previous.get('route')==KIND
    base = previous.get('fields', {}) if active else {}
    last = previous.get('result') or {}
    related = last.get('kind') in ('forecast','forecast_review','regional_iam')
    intent, quote = _intent(text,base,related)
    # Passing the verified sample to the ordinary accuracy path is a separate action.
    if not intent and base.get('intent')=='coverage' and ACCURACY.search(text) and CONTINUATION.search(text):
        return None
    regions = resources.get('regions', [])
    region, issue = resolve_region(text,regions)
    if not intent and base.get('intent')=='coverage' and (
        DATE.search(text) or ENTIRE_ARCHIVE.search(text) or region=='SEOUL25'
        or region and is_region_reply(text,region,regions)
        or issue and not base.get('region') or THRESHOLDS.search(text)
    ) and not re.search(r'정책을\s*시행|운행\s*제한|가동\s*조정|사업비|교체|설치',text):
        intent='coverage'
    if not intent:
        return None

    old = deepcopy(previous or new_state())
    current_revision = result_revision(old)
    archive_result(old)
    state = new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(message, pending=False):
        if pending:
            state['clarification']=dict(prompt=message,choices=[],reason='같은 물질·지역·대상일의 근거만 비교합니다.')
            state['view_request']='대화'
            if last:
                state.update(result=last,result_revision=current_revision)
        state['messages'].append(dict(role='assistant',content=message))
        return state

    if issue:
        return reply(str(issue),True)
    try:
        selected_region = region or base.get('region')
        name = ('서울 25개 구' if selected_region=='SEOUL25' else
                next((row['name'] for row in regions if row['code']==selected_region), None))
        window = base.get('window')
        focus, stated = interpret(text if intent=='coverage' else '',base.get('focus'))
        entered_window = None
        if intent=='coverage':
            if any(not re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|제외|아니|빼)',text[match.end():])
                   for match in OTHER_SPECIES.finditer(text)):
                return reply('이 예측 검증 원장은 PM2.5 범위입니다. 요청하신 물질의 검증 자료가 필요합니다. PM2.5를 기준으로 볼까요?',True)
            if ENTIRE_ARCHIVE.search(text):
                window = None
            elif DATE.search(text):
                entered_window, date_issue = period(text,window)
                if date_issue:
                    return reply(date_issue,True)
                if entered_window:
                    window = list(entered_window)
        prior = _prior_state(previous, selected_region) if intent=='evidence_chain' else None
        fields = dict(intent=intent,region=selected_region,region_name=name,window=window,focus=focus,prior=prior)
        items = []

        def propose(key, value, label, original):
            items.append(dict(key=key,value=value,label=label,quote=original))

        if quote:
            propose('evidence_intent',intent,'확인할 근거의 역할',quote)
        if region:
            propose('region',region,'검토 지역',text)
        if entered_window:
            propose('review_window',window,'평가 기간',text)
        if 'threshold' in stated:
            propose('observation_criteria', {key:focus[key] for key in ('subset','threshold','operator')}, '관측 표본 기준',text)
        if 'reference' in stated:
            propose('reference',focus['reference'],'대조할 예측 원장 모형',text)
        if ENTIRE_ARCHIVE.search(text):
            propose('review_window','entire_archive','날짜 범위','보유' if '보유' in text else text)
        if config is not None and items:
            approved = select(text,items,'사용자가 말한 근거의 역할·검토 지역·날짜만 확인하세요. 관측 조건의 초과와 이상을 그대로 보존하세요. 예측값과 정책 효과를 계산하지 마세요.',config)
            values = {row['key']:row['value'] for row in approved}
            state['interpreter']='compatible_llm'
            state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                reason='근거의 역할과 적용 범위를 원문과 대조') for row in approved])
        state['fields']=fields
        if intent=='coverage' and not selected_region:
            return reply('어느 시군구의 예측·관측 표본을 볼까요? 서울 25구 전체도 비교할 수 있습니다.',True)
        result = build(fields,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('이번 문장에서 확인할 범위를 확정하지 못했습니다. 지역·기간 또는 물어본 근거를 다시 알려주세요.',True)
    except (OSError,KeyError):
        return reply('연결된 근거 자료를 열 수 없습니다. 자료가 확인되어야 이 계산 기록을 표시할 수 있습니다.',True)
    except ValueError as error:
        return reply(str(error),True)
    state.update(result=result,result_revision=state['revision'])
    return reply(result['summary'])


def carry_accuracy_request(state, text):
    """Continue into the established accuracy calculation with verified scope inputs."""
    fields = state.get('fields', {})
    coverage = (state.get('result') or {}).get('document', {}).get('coverage')
    if fields.get('intent')!='coverage' or not coverage or not (ACCURACY.search(text) and CONTINUATION.search(text)):
        return None
    updated = deepcopy(state)
    updated.update(route='forecast',fields={},clarification=None,
                   forecast_context=dict(topic='review',region=fields['region'],
                                         review_window=coverage['requested'],review_focus=fields['focus']))
    return updated
