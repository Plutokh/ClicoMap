"""Separate verified answer facts from known, authored interpretation notes.

This changes presentation only: saved answers, source checks and numerical
result documents remain byte-compatible. Required clarification is not hidden.
"""
import re

from clicomap.reporting.policy_portfolio import number


POLICY_COST_RESULTS = {'calendar', 'capacity', 'portfolio', 'requirements'}

NOTICES = (
    ('사용자가 정한 비용으로 보관 예측을 재현한 가상 일정입니다. 공식 발령 기록과 정책의 농도·건강 효과는 별도 근거가 필요합니다.',
     '입력한 비용과 과거 예측으로 가상의 일정을 비교했습니다. 실제 발령 기록과 농도·건강 효과는 별도 자료가 필요합니다.'),
    ('상한·하한을 고농도 확률로 사용하지 않으며 실제 공식 발령·정책 시행을 재현한 결과가 아닙니다.',
     '예측 범위는 고농도 발생 확률을 뜻하지 않습니다. 여기서 센 경보는 비교를 위한 기준이며 실제 발령 기록과는 다릅니다.'),
    ('이미 평가한 기간의 후향 비교이며 현재 예보·정책 인과효과 검증이 아닙니다.',
     '보유한 과거 자료로 비교한 결과입니다. 실시간 예보나 정책을 시행했을 때의 효과를 확인한 결과는 아닙니다.'),
    ('한 날짜의 사례로 일반적인 고농도 성능을 단정하지 않습니다.',
     '하루의 사례이므로 다른 고농도일에도 같은 성능을 보인다고 단정하기 어렵습니다.'),
    ('명시한 경우 중 최소 계산값이며 현장 효과·실행 적합성은 검증 전입니다.',
     '감축량은 설정한 경우 중 가장 작은 계산값입니다. 실제 현장 효과와 사업 적용 가능성은 별도로 확인해야 합니다.'),
    ('현장 효과·지원 적합성을 검증한 값이 아니며 정책 추천 순위와 구분합니다.',
     '지정한 물량을 계산한 결과입니다. 실제 효과나 지원 대상 적합성, 다른 정책보다 유리한지는 별도로 확인해야 합니다.'),
    ('명시한 공동 경계와 가정 범위의 비교이며 농도·건강편익은 별도 단계입니다.',
     '입력한 범위와 가정으로 비교했습니다. 배출 감축량이 지역 농도나 건강편익으로 바로 이어지는 것은 아닙니다.'),
    ('현재 관내 지원자격·재고·시공 가능성과 실제 전체 사업비는 확인 전입니다.',
     '실제 지원자격, 설치 가능 물량과 총사업비는 별도 확인이 필요합니다.'),
    ('연결한 후보·공개 계수·명시한 가정 안의 역산이며, 관내 적격 재고·시공 가능성과 실제 총사업비는 확인 전입니다.',
     '연결한 후보와 가정에서 산정한 지원예약액입니다. 실제 지원자격, 설치 가능 물량과 총사업비는 별도 확인이 필요합니다.'),
)


def sections(text):
    body=text;notes=[]
    for original,friendly in NOTICES:
        if original in body:
            body=body.replace(original,'');notes.append(friendly)
    body=body.strip().replace('후향 비교입니다.','과거 자료로 비교한 결과입니다.')
    # A caution that is itself the whole answer must remain the main response.
    if not body:return text,[]
    return body,notes


def wants_methods(question):
    return bool(re.search(r'Timestral|Grok|GPT|LLM|알고리즘|회귀|Ridge|모델|모형|(?:계산|예측)\s*(?:원리|방식|방법)|어떻게\s*(?:계산|예측)',question,re.I))


def calculation_inputs(result):
    """Return short, labelled lines from the calculation record, in display order."""
    kind = result['kind']
    doc = result['document']
    if kind == 'voc' and doc['request']['mode'] == 'material_scenario' and len(doc['rows']) == 1:
        row = doc['rows'][0]
        base, policy = (row[key]['input_snapshot'] for key in ('base', 'policy'))

        def pair(key, units):
            return ' → '.join('확인 필요' if side[key] is None else f'{number(side[key])}{units[side["basis"]]}'
                              for side in (base, policy))

        lines = [('도료 사용량', pair('quantity', {'volume': 'L', 'mass': 'kg'})),
                 ('VOC 함유량', pair('content', {'volume': 'g/L', 'mass': '%'}))]
        if any(side['airborne_pct'] is not None for side in (base, policy)):
            lines.append(('공기배출분율', pair('airborne_pct', {'volume': '%', 'mass': '%'})+' · 입력 가정'))
        return lines
    if kind not in POLICY_COST_RESULTS:
        return []
    req = doc['request']
    lines = []
    if req['budget_krw'] is not None:
        lines.append(('공공지원 예산 한도', number(req['budget_krw'])+'원'))
    if kind == 'capacity':
        if req['boiler_fund_krw'] is not None:
            lines.append(('보일러 전용 재원', number(req['boiler_fund_krw'])+'원'))
        rate = doc['rate']
        basis = '사용자 지정' if rate['basis'] == 'user_unit_design' else '2025년 강남구 공개 참고값'
        lines.append(('보일러 공공지원금', f'대당 {number(rate["value_krw"])}원 · {basis}'))
        return lines
    if kind == 'calendar':
        lines.append(('평가기간', req['start']+' ~ '+req['end']))
    elif req.get('years') is not None:
        lines.append(('평가기간', number(req['years'])+'년'))
    unit = doc['unit_response']
    focus = req.get('policy_focus')
    if focus != 'boiler' and req.get('bus_quantity') != 0:
        support = unit['resolved']['support']
        lines.append(('버스 장치 지원금', f'대당 {number(support["grant_krw"])}원 + 유지관리 예약액 '
                      f'{number(support["maintenance_reserve_krw"])}원 · 공개 참고값'))
    if focus != 'vehicle' and req.get('boiler_quantity') != 0:
        boiler = next(action for action in unit['actions'] if action['id'] == 'lng_boiler')
        lines.append(('보일러 공공지원금', f'대당 {number(boiler["public_cost_krw"])}원 · 공개 참고값'))
        if req.get('gas_price_krw_m3') is not None:
            lines.append(('보일러 가스 변동단가', number(req['gas_price_krw_m3'])+'원/m³ · 사용자 지정'))
    return lines


def _bullets(lines):
    return '\n'.join(f'- **{label}** · {value}' for label, value in lines)


def _voc_sections(result, inputs):
    doc = result['document']
    values = doc['result']
    base, policy = (values[key+'_contained_voc_kg'] for key in ('base', 'policy'))
    rows = [('함유 VOC', f'**{number(base)}kg → {number(policy)}kg**')]
    change = values['conditional_air_voc_change_kg']
    if change is not None:
        base, policy = (values[key+'_conditional_air_voc_kg'] for key in ('base', 'policy'))
        direction = '변화 없음' if not change else f'{number(abs(change))}kg '+('감소' if change > 0 else '증가')
        rows.append(('공기방출 VOC', f'**{number(base)}kg → {number(policy)}kg** ({direction})'))
    body = _bullets(rows)+'\n\n**적용 변수** · 기준 → 대안\n\n'+_bullets(inputs)
    if change is None:
        body += '\n\n공기방출량도 비교하려면 기준과 대안의 배출분율을 알려주세요.'
    return body, ['입력한 사용량·함유량과 배출분율에 따른 계산입니다.'] if change is not None else []


def result_sections(result,question=''):
    text=result['summary']
    if wants_methods(question):
        return sections(text)
    inputs = calculation_inputs(result)
    if result['kind'] == 'voc' and inputs and not result.get('tables', {}).get('명시 목표의 판정'):
        return _voc_sections(result, inputs)
    if inputs:
        body, notes = sections(text)
        first, *details = re.split(r'(?<=\.)\s+', body)
        if details:
            first += '\n\n'+'\n'.join('- '+part for part in details if part)
        return first+'\n\n**적용 변수**\n\n'+_bullets(inputs), notes
    if result.get('kind')!='forecast_review' or result['document'].get('display_intent') in ('tradeoff','policy_replay'):
        return sections(text)
    d=result['document'];f=d.get('focus')
    if not f or not d.get('focus_scores'):return sections(text)
    stat=next(r for r in d['focus_scores'] if r['model']==f['reference'])
    scope=f"{d['region_name']} · {d['start']}~{d['end']}"
    notes=['보유한 과거 자료로 비교한 결과입니다. 실시간 예보나 새 정책의 효과를 확인한 결과는 아닙니다.']
    if d.get('display_intent')=='decision':
        a=d['decision_selected'];e=d['decision']
        target='지역별 과거 P80' if e['event']=='P80' else f"{e['threshold']:g}µg/m³"
        direction={'gt':'초과','ge':'이상','lt':'미만','le':'이하'}[e['operator']]
        rule={'point':'예상값','upper':'예상 범위의 상한','lower':'예상 범위의 하한'}[e['rule']]
        body=scope+f"\n\n**확인한 조건: {target} {direction} · {rule} 기준**\n\n"
        if f['subset']=='onset':body+=f"- 새로 기준에 해당한 날을 놓친 경우: **{a['onset_misses']}건 / {a['onset_n']}건**\n"
        else:body+=f"- 놓친 경우(미탐): **{a['fn']}건 / 실제 해당 {a['events']}건**\n"
        body+=f"- 잘못 낸 경보(오탐): **{a['fp']}건 / 전체 경보 {a['issued']}건**"
        if not a['events']:body+='\n\n이 조건에 해당한 관측이 없어, 놓치는 정도를 평가하기는 어렵습니다.'
        notes=['상한·하한은 고농도 발생 확률을 뜻하지 않습니다. 여기서 비교한 경보는 실제 발령 기록과는 다릅니다.']
    elif d.get('display_intent')=='compute_cost':
        values=result['metrics'];body=scope+f"\n\n- 한 건 계산: **{values[0]['value']:.2f}ms**\n- 24건을 묶어 계산: **{values[1]['value']:.2f}ms**"
        notes=['계산 엔진만 잰 시간입니다. AI 응답, 자료 준비, 화면 표시까지의 대기시간은 포함하지 않습니다.']
    elif not stat['n']:
        body=scope+'\n\n질문한 조건에 해당하는 관측이 없습니다. 다른 날의 점수로 대신 답하지 않겠습니다.'
    elif f['measure'] in ('underprediction','overprediction','bias'):
        direction='낮게' if stat['bias']<0 else '높게'
        body=scope+f"\n\n예상값이 실제보다 평균 **{abs(stat['bias']):.2f}µg/m³ {direction}** 나왔습니다."
        if f['measure']=='overprediction':body+=f" 실제보다 높게 예상한 비율은 **{stat['over_rate']:.1%}**입니다."
        else:body+=f" 실제보다 낮게 예상한 비율은 **{stat['under_rate']:.1%}**입니다."
    elif f['measure']=='coverage':
        body=scope+f"\n\n예상 범위 안에 실제 관측이 **{stat['hits']}/{stat['n']}건({stat['coverage']:.1%})** 들어왔습니다."
    elif f['measure']=='range':
        body=scope+f"\n\n- 예상 범위의 평균 폭: **{stat['width']:.2f}µg/m³**\n- 구간 점수: **{stat['interval_score']:.2f}**(작을수록 양호)"
    else:
        body=scope+f"\n\n실제 관측과 예상값의 차이는 평균 **{stat['mae']:.2f}µg/m³**였습니다. 확인한 관측은 **{stat['n']}건**입니다."
    if stat['n'] and stat['dates']==1:notes.append('하루의 사례이므로 다른 날에도 같은 성능을 보인다고 단정하기 어렵습니다.')
    return body,notes


def message_sections(text,*,question='',result=None):
    if result is None or not text.endswith(result['summary']):
        body, notes = sections(text)
        if len(body) > 180 and body.endswith('할까요?') and ('설치' in body or '준비기간' in body or '지원예약액' in body):
            first, *details = re.split(r'(?<=\.)\s+', body)
            if len(details) > 1:
                body = first+'\n\n'+'\n'.join('- '+part for part in details[:-1])+'\n\n'+details[-1]
        return body, notes
    body,notes=result_sections(result,question)
    prefix=text[:-len(result['summary'])].strip()
    return body,([prefix] if prefix else [])+notes


def render(text,*,question='',result=None):
    import streamlit as st
    body,notes=message_sections(text,question=question,result=result)
    st.markdown(body)
    if notes:
        st.markdown('\n\n**주의사항**\n\n'+'\n'.join('- '+note for note in notes))


def render_calculation_inputs(result):
    import streamlit as st

    lines = calculation_inputs(result)
    if lines:
        with st.popover('적용 변수'):
            st.markdown(_bullets(lines))
