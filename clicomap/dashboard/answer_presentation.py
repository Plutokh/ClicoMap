"""Separate verified answer facts from known, authored interpretation notes.

This changes presentation only: saved answers, source checks and numerical
result documents remain byte-compatible. Required clarification is not hidden.
"""
import re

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


def result_sections(result,question=''):
    text=result['summary']
    if result.get('kind')!='forecast_review' or result['document'].get('display_intent') in ('tradeoff','policy_replay') or wants_methods(question):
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
    if result is None or not text.endswith(result['summary']):return sections(text)
    body,notes=result_sections(result,question)
    prefix=text[:-len(result['summary'])].strip()
    return body,([prefix] if prefix else [])+notes


def render(text,*,question='',result=None):
    import streamlit as st
    body,notes=message_sections(text,question=question,result=result)
    st.markdown(body)
    if notes:
        st.markdown('\n\n**주의사항**\n\n'+'\n'.join('- '+note for note in notes))
