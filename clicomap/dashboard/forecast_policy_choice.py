"""Compare the same proposed policies across already calculated forecast methods."""
from html import escape

import streamlit as st

from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS, select_methods
from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.forecast_policy_choice import review


def _range(values,unit=''):
    a,b = values
    return f'{a:,}{unit}' if a==b else f'{a:,}–{b:,}{unit}'


def _million(values):
    a,b = values
    amounts = [f'{amount/1_000_000:,.6f}'.rstrip('0').rstrip('.') for amount in (a,b)]
    return amounts[0] if a==b else '–'.join(amounts)


def render(replay, scope, identity):
    try:
        selected_replay = select_methods(replay,scope)
    except ValueError as exc:
        st.info(str(exc))
        if not scope.get('exclusions'):
            _expand(identity)
        return
    rows = selected_replay['scenarios']
    models = {row['model'] for row in rows}
    if len(models)<2:
        st.info('현재 시행안을 예보 방법 하나로 계산했습니다. 같은 조건을 다른 예보에도 적용해 볼 수 있습니다.')
        if len(scope.get('models',[]))!=1:
            _expand(identity)
        return
    rules = replay['request']['rules']
    wanted = scope.get('rule')
    if wanted is not None and wanted not in rules:
        st.info('지정한 경보 기준의 계산이 없습니다. 대화에서 경보 기준을 추가해 주세요.')
        return
    rule = rules[0] if len(rules)==1 else st.selectbox('시행안을 비교할 경보 기준',rules,format_func=RESPONSE_RULES.get,
        index=rules.index(wanted) if wanted in rules else None,
        key='replay_choice_rule_'+identity,placeholder='경보 기준 하나 선택',label_visibility='collapsed')
    if rule is None:
        st.info('경보 기준을 선택하면 예보별 시행안 결과를 같은 기준에서 비교합니다.')
        return
    try:
        result = review(selected_replay,rule,scope.get('minimum'))
    except ValueError as exc:
        st.info(str(exc))
        return
    methods = len(result['methods'])
    st.caption(f'같은 {result["days"]}일 · 관측 기준 해당 {result["observed"]}일 · 예보 {methods}개 · {RESPONSE_RULES[rule]}')
    if scope.get('rank_evidence'):
        from .forecast_policy_rank_view import render as render_rank
        render_rank(selected_replay, result, identity)
        return
    target = result['minimum']
    if target is not None:
        amount = result['lowest_max_spending']
        st.caption(f'기준일 {target}일 이상 대응을 모든 예보에서 충족한 안 {result["eligible_count"]}개'
                   + (f' · 그중 가장 낮은 최대 가정 집행액 {amount:,}원' if amount is not None else ''))
    elif not result['common_best_response']:
        st.caption('모든 예보에서 공통으로 대응일이 가장 많은 안은 없습니다.')
    data = []
    for row in result['records']:
        item = {'시행안':row['label'],'기준일 대응':_range(row['served'],'일'),'기준 밖 대응':_range(row['ordinary'],'일'),
                '가정 집행액 (백만원)':_million(row['cost'])}
        if target is not None:
            item['목표 충족 예보'] = f'{row["models_meeting"]}/{methods}'+(' · 비용 최소' if row['id'] in result['leaders'] else '')
        else:
            item['비교 기준'] = '일부 기준에서 강점' if row['frontier'] else '다른 안이 모든 예보에서 같거나 우세'
        data.append(item)
    with st.container(key='cw_replay_choice_grid'):
        st.dataframe(data,height=150,row_height=23,hide_index=True,width='stretch')
    st.html(_mobile_table(data))
    st.caption('표의 범위는 선택한 예보별 가상 집행 결과의 최솟값과 최댓값입니다.')
    from clicomap.planning.forecast_policy_rank_evidence import reversals
    if reversals(result):
        from clicomap.assistant.forecast_policy_rank_question import RANK_DATES
        from .conversation_workspace import _queue
        st.button('순위가 바뀐 날짜와 이유', key='rank_replay_open_' + identity, on_click=_queue, args=(RANK_DATES,))


def _expand(identity):
    from .conversation_workspace import _queue
    st.button('연결된 예보 모두로 계산',key='replay_choice_expand_'+identity,on_click=_queue,
              args=(CONFIRM_METHODS,),width='stretch')


def _mobile_table(data):
    headers = ('시행안','기준일 / 기준 밖','집행액(백만원)', '목표 / 비교')
    heading = ''.join(f'<th scope="col">{escape(item)}</th>' for item in headers)
    lines = []
    for row in data:
        a,b,c,d,e = (escape(str(value)) for value in row.values())
        lines.append(f'<tr><th scope="row">{a}</th><td>{b}<br>{c}</td><td>{d}</td><td>{e}</td></tr>')
    return ('<div class="cw-tradeoff-mobile cw-replay-model-mobile cw-replay-choice-mobile"><table aria-label="예보별 시행안 비교">'
            f'<thead><tr>{heading}</tr></thead><tbody>{"".join(lines)}</tbody></table></div>')
