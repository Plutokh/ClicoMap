"""Fixed-height regional evidence panels; question purpose chooses the tab."""
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.regional_forecast import METHODS, REGIONS
from clicomap.planning.forecast_input_clock import label as clock_label
from clicomap.planning.regional_forecast_focus import label as focus_label
from clicomap.planning.forecast_decision import label as event_label
from clicomap.reporting.regional_forecast import audit_details, evaluation_conditions, replay_reference_case, tradeoff_rows
from clicomap.reporting import forecast_clock_accuracy

SHORT = {'timestral_pm': 'Timestral PM', 'boosted_pm': 'PM 비선형 회귀', 'ridge_pm': 'PM 선형 회귀',
         'persistence': '최신 관측 유지', 'selected_weather': '기존 기상 선택'}
RULES = {'point': '점예측', 'upper': '상한', 'lower': '하한'}


def _mobile_tradeoffs(document, rows):
    onset = document['focus']['subset'] == 'onset'
    missed = '진입일 미탐 / 실제 진입' if onset else '미탐 / 실제 해당'
    headers = ('방법', 'MAE', '포함 · 폭/점수', '진입 미탐·오탐' if onset else '미탐·오탐', '추론(ms)')
    body = []
    for raw, shown in zip(document['tradeoffs'], rows):
        body.append('<tr>' + ''.join((
            f"<th scope='row'>{escape(SHORT[raw['model']])}</th>",
            f"<td>{escape(shown['평균절대오차'])}</td>",
            f"<td>{escape(shown['범위 포함'])}<br>{escape(shown['평균 폭 / 구간점수'])}</td>",
            f"<td>{escape(shown[missed])} · {shown['오탐']}</td>",
            f"<td>{escape(shown['1건 추론(ms)'])}</td>",
        )) + '</tr>')
    header = ''.join(f"<th scope='col'>{escape(name)}</th>" for name in headers)
    st.html("<div class='cw-tradeoff-mobile'><table aria-label='모델별 예측과 추론시간 비교'>"
            f'<thead><tr>{header}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def comparison_rows(rows, measure='error'):
    out = []
    for model, name in SHORT.items():
        values = {r['horizon']: r for r in rows if r['model'] == model}
        def number(h, key, rate=False):
            if h not in values: return '검증 원장 없음'
            value = values[h].get(key)
            if value is None: return '해당 관측 없음'
            return f'{value:.1%}' if rate else f'{value:.2f}'
        def covered(h):
            if h not in values: return '검증 원장 없음'
            r = values[h]
            return '해당 관측 없음' if not r['n'] else f"{r['hits']}/{r['n']} ({r['coverage']:.1%})"
        if measure in ('underprediction', 'overprediction', 'bias'):
            key, word = ('over_rate', '과대 비율') if measure == 'overprediction' else ('under_rate', '과소 비율')
            out.append({'방법': name, '전날 편향': number(1, 'bias'), '이틀 전 편향': number(2, 'bias'),
                        '전날 '+word: number(1, key, True), '이틀 전 '+word: number(2, key, True)})
        elif measure == 'range':
            out.append({'방법': name, '전날 구간점수': number(1, 'interval_score'), '이틀 전 구간점수': number(2, 'interval_score'),
                        '전날 범위 폭': number(1, 'width'), '이틀 전 범위 폭': number(2, 'width')})
        else:
            out.append({'방법': name, '전날 MAE': number(1, 'mae'), '이틀 전 MAE': number(2, 'mae'),
                        '전날 범위 포함': covered(1), '이틀 전 범위 포함': covered(2)})
    return out


def full_window_errors(document):
    horizon = document['input_clock']['horizon']
    return {row['model']: row['mae'] for row in document['scores']
            if row['horizon'] == horizon and row['subset'] == 'all'}


def decision_metric_cells(error, alert):
    return {
        '평균절대오차 (µg/m³)': '유효 관측 없음' if error is None else f'{error:.2f}',
        '미탐률': '기준 충족 관측 없음' if not alert['events'] else f"{alert['fn'] / alert['events']:.1%}",
    }


def decision_rows(document):
    setting = document['decision']; horizon = document['input_clock']['horizon']
    errors = full_window_errors(document)
    rows = []
    for r in document['alerts']:
        if r['horizon'] != horizon or r['rule'] != setting['rule']: continue
        row = {'방법': SHORT[r['model']], **decision_metric_cells(errors[r['model']], r),
               '미탐 / 실제 조건': f"{r['fn']}/{r['events']}", '오탐': r['fp'], '전체 경보': r['issued'],
               '경보 중 실제 조건': '경보 없음' if r['precision'] is None else f"{r['precision']:.1%}"}
        if document['focus']['subset'] == 'onset': row['진입일 미탐 / 실제 진입'] = f"{r['onset_misses']}/{r['onset_n']}"
        rows.append(row)
    if methods := document.get('decision_methods'):
        lookup = {row['방법']:row for row in rows}
        return [lookup[SHORT[model]] for model in methods]
    return rows


def decision_days(document):
    f, event = document['focus'], document['decision']; alert_key = 'alert_'+event['rule']
    rows = [r for r in document['daily'] if r['model'] == f['reference'] and r['horizon'] == document['input_clock']['horizon']]
    if event['view'] == 'false_alarms': rows = [r for r in rows if not r['event'] and r[alert_key]]
    else: rows = [r for r in rows if r['onset' if f['subset'] == 'onset' else 'event'] and not r[alert_key]]
    return [{'날짜': r['date'], '지역': REGIONS[r['region']], '관측': round(r['observed'], 2),
             '점예측': round(r['predicted'], 2), '하한': round(r['lower'], 2), '상한': round(r['upper'], 2),
             '마지막 입력 관측일': r['latest_observation_date']} for r in rows]


def series_figure(frame, *, highlight=None):
    if frame.region.nunique() != 1: raise ValueError('서로 다른 지역을 하나의 선으로 잇지 않습니다.')
    fig = go.Figure(); calendar = pd.date_range(frame.date.min(), frame.date.max())
    for h in sorted(frame.horizon.unique()):
        local = frame.loc[frame.horizon.eq(h)].set_index('date').reindex(calendar)
        color, fill = ('#277d79', 'rgba(39,125,121,.10)') if h == 1 else ('#8057ad', 'rgba(128,87,173,.10)')
        name = '전날 자료' if h == 1 else '이틀 전 자료'
        fig.add_scatter(x=calendar, y=local.lower, mode='lines', line=dict(width=0), showlegend=False, name=name+' 하한')
        fig.add_scatter(x=calendar, y=local.upper, mode='lines', line=dict(width=0), fill='tonexty', fillcolor=fill, showlegend=False, name=name+' 범위')
        fig.add_scatter(x=calendar, y=local.predicted, mode='lines+markers', name=name, line=dict(color=color), marker=dict(size=3))
        if len(calendar) == 1:
            fig.add_scatter(x=calendar, y=(local.lower+local.upper)/2, mode='markers', marker=dict(size=0),
                error_y=dict(type='data', array=(local.upper-local.lower)/2, color=color, visible=True), showlegend=False)
    actual = frame.loc[frame.horizon.eq(1)].set_index('date').reindex(calendar)
    fig.add_scatter(x=calendar, y=actual.observed, mode='lines+markers', name='실제 관측', line=dict(color='#c87120'), marker=dict(size=3))
    if 'selected' in actual and actual.selected.fillna(False).any() and not actual.selected.fillna(False).all():
        chosen=actual.loc[actual.selected.fillna(False)]
        fig.add_scatter(x=chosen.index,y=chosen.observed,mode='markers',name='질문 조건의 관측',marker=dict(color='#c87120',size=7,symbol='diamond'))
    if highlight:
        if highlight.get('view') not in ('misses','false_alarms') or highlight.get('rule') not in ('point','upper','lower'):
            raise ValueError('그래프의 경보 표시 조건을 확인하세요.')
        selected=frame.loc[frame.horizon.eq(highlight['horizon'])].set_index('date').sort_index()
        issued=selected['alert_'+highlight['rule']].astype(bool)
        if highlight['view']=='false_alarms':
            chosen=selected.loc[~selected.event.astype(bool)&issued];word='오탐'
        else:
            chosen=selected.loc[selected['onset' if highlight.get('onset') else 'event'].astype(bool)&~issued];word='조건 진입 미탐' if highlight.get('onset') else '미탐'
        clock='전날 자료' if highlight['horizon']==1 else '이틀 전 자료'
        fig.add_scatter(x=chosen.index,y=chosen.observed,mode='markers',name=clock+' '+word,marker=dict(color='#a23765',size=9,symbol='x'))
    fig.update_layout(height=145, margin=dict(t=2, b=2, l=3, r=3), yaxis_title='PM2.5 (µg/m³)', legend=dict(orientation='h', y=-.2))
    if len(calendar) == 1: fig.update_xaxes(type='category')
    return fig


def basis(result, height=180):
    with st.container(height=height, border=False):
        st.dataframe(result['inputs'], height=140, hide_index=True, width='stretch')
        for text in result['limitations']: st.caption(text.replace('~', '–'))


def render_replay(result, *, focus=None, comparison=None, choice=None, clock=None):
    from clicomap.assistant.forecast_replay_diagnostics import FILTERS, MISSED_REASONS, missed_rows, summarize
    from clicomap.planning.forecast_decision import ALLOCATION_LABELS, RESPONSE_ACTIONS, RESPONSE_RULES
    from clicomap.reporting.regional_forecast import (policy_replay_action_rows, policy_replay_funding_rows,
                                                       policy_replay_calendar_rows, policy_replay_release_rows,
                                                       policy_replay_rows, replay_action_scope)

    doc=result['document'];replay=doc['policy_replay'];request=replay['request']
    if (choice or {}).get('frontier_scope'):
        from .forecast_notice_frontier_view import render as render_frontier

        render_frontier(doc, choice, result['seal'])
        return
    if (choice or {}).get('clock_scope'):
        from .forecast_notice_clock_view import render as render_notice_clock

        render_notice_clock(doc, choice, result['seal'])
        return
    if (choice or {}).get('notice_scope'):
        from .forecast_notice_operation_view import render as render_notice_operation

        render_notice_operation(doc, choice, result['seal'])
        return
    if (choice or {}).get('forecast_operation_pair'):
        from .forecast_operation_view import render as render_operation

        context = f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}"
        render_operation(doc, choice, result['seal'], context)
        return
    if (choice or {}).get('response_weight'):
        from .forecast_response_weight_view import render as render_weights
        context = f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}"
        render_weights(doc, choice, result['seal'], context)
        return
    if (choice or {}).get('action_rule_review'):
        from .forecast_action_rule_view import render as render_action_rules
        context = f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}"
        render_action_rules(doc, choice, result['seal'], context)
        return
    if (choice or {}).get('forecast_vote'):
        from .forecast_vote_view import render as render_vote
        context = f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}"
        render_vote(doc, choice, result['seal'], context)
        return
    if (choice or {}).get('rule_comparison'):
        from .forecast_replay_rule_view import render as render_rules
        context = f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}"
        render_rules(replay, choice, result['seal'], context)
        return
    if (choice or {}).get('budget_goal'):
        from .forecast_policy_budget_view import render as render_budget
        context = f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}"
        render_budget(replay, choice, result['seal'], context)
        return
    if (choice or {}).get('rank_evidence'):
        from clicomap.assistant.forecast_policy_rank_question import RANK_OVERVIEW
        from clicomap.planning.documents import fingerprint
        from .conversation_workspace import _queue
        from .forecast_policy_choice import render as render_choice

        identity = result['seal'][:12] + '_rank_' + fingerprint(choice)[:8]
        heading, action = st.columns([3, 2], vertical_alignment='center')
        heading.subheader('시행안 순위가 바뀐 이유')
        action.button('시행안 요약', key='rank_replay_overview_' + identity, on_click=_queue,
                      args=(RANK_OVERVIEW,), width='stretch')
        st.caption(f"{doc['region_name']} · {doc['start']}–{doc['end']} · {event_label(doc['decision'])} · {clock_label(doc['input_clock'])}")
        render_choice(replay, choice, identity)
        return
    multi='actions' in request
    earmarked='funding' in request
    phased='releases' in request
    restricted='availability' in request
    daily_capped='per_alert_budget_krw' in request
    reference = replay_reference_case(replay) if daily_capped else None
    single_schedule=(phased or restricted) and len(request['actions'])==1
    show_actions=multi and not single_schedule
    model_review=replay.get('comparison')
    if model_review:
        st.subheader('같은 운영안의 예보 비교')
    else:
        from clicomap.assistant.forecast_policy_replay import COMPARE_REPLAY
        from .conversation_workspace import _queue
        heading,action=st.columns([3,2],vertical_alignment='center')
        heading.subheader('대응 일정과 비용')
        action.button('예보 방법 비교',key='policy_replay_models_'+result['seal'][:12],on_click=_queue,args=(COMPARE_REPLAY,),width='stretch')
    qualifier='공통 평가 ' if show_actions else ''
    st.caption(f"{doc['region_name']} · {doc['start']}–{doc['end']} · {replay_action_scope(request)} · "
               f"{qualifier}{event_label(doc['decision'])} · {clock_label(doc['input_clock'])}" +
               (f" · 일별 한도 {request['per_alert_budget_krw']:,}원" if daily_capped else ''))
    for col,metric in zip(st.columns(3),result['metrics']):
        col.metric(metric['label'],f"{metric['value']:,}{metric['unit']}",help=metric['basis'])
    titles=['대응 비교','날짜별 일정','조치별 집행','근거·가정'] if show_actions else ['대응 비교','날짜별 일정','근거·가정']
    if restricted:titles.insert(-1,'운영일')
    if phased:titles.insert(-1,'지급 일정')
    if earmarked:titles.insert(-1,'재원 잔액')
    if model_review:titles.insert(-1,'예보 비교')
    if phased or restricted or comparison:titles.insert(-1,'날짜별 차이')
    if clock:
        titles.insert(0,'자료 지연 비교')
        tab='자료 지연 비교'
        identity=result['seal'][:12]+'_clock_'+clock
    elif choice:
        from clicomap.planning.documents import fingerprint
        titles.insert(0,'시행안의 예보 차이')
        tab='시행안의 예보 차이'
        identity=result['seal'][:12]+'_choice_'+fingerprint(choice)[:8]
    elif comparison:
        from clicomap.planning.documents import fingerprint
        tab='날짜별 차이'
        identity=result['seal'][:12]+'_'+fingerprint(comparison)[:8]
    else:
        tab='날짜별 일정' if focus in FILTERS else '예보 비교' if model_review else '대응 비교'
        identity=result['seal'][:12]+('_'+focus if focus in FILTERS else '')
    if 'clock_review' in replay and not clock:titles.insert(-1,'자료 지연 비교')
    tabs=st.tabs(titles,default=tab,key='policy_replay_tabs_'+identity,on_change='rerun' if choice or clock else 'ignore')
    with tabs[titles.index('대응 비교')]:
        from clicomap.assistant.forecast_action_rule_question import OPEN as ACTION_RULES
        from clicomap.assistant.forecast_vote_question import START as VOTE_START
        from .conversation_workspace import _queue

        show_rules = multi and request['allocation'] != 'alternatives'
        show_vote = len({row['model'] for row in replay['scenarios']}) > 1
        from clicomap.assistant.forecast_response_weight_question import OPEN as WEIGHT_START

        actions = []
        if show_vote:
            actions.append((VOTE_START, VOTE_START, 'forecast_vote_start_'))
        if show_rules:
            actions.append((ACTION_RULES, ACTION_RULES, 'forecast_action_rules_start_'))
        if show_vote or len(request['rules']) > 1:
            actions.append(('부담 비교', WEIGHT_START, 'forecast_response_weight_start_'))
        columns = st.columns(len(actions)) if len(actions) > 1 else [st] * len(actions)
        for column, (label, prompt, key) in zip(columns, actions, strict=True):
            column.button(label, key=key + identity, on_click=_queue, args=(prompt,))
        if single_schedule:
            st.caption(f"총예산 {request['budget_krw']:,}원 · 하루 운영비 {request['actions'][0]['daily_cost_krw']:,}원 가정")
        elif multi:
            st.caption(f"예산 {request['budget_krw']:,}원 · {ALLOCATION_LABELS[request['allocation']]} · 각 시행안에 같은 예산을 별도로 적용")
        else:st.caption(f"예산 {request['budget_krw']:,}원 · 하루 운영비 {request['daily_cost_krw']:,}원 가정")
        if reference and reference.get('plan_id') in ('joint', 'joint_reserved'):
            st.caption(f"지정 조합 · {reference['label']} · {RESPONSE_RULES[reference['rule']]} · "
                       f"고농도일 대응 {reference['events_served']}일 · 전체 대응 {reference['response_days']}일 · "
                       f"가정 비용 {reference['spent_krw']:,}원")
        rows=policy_replay_rows(doc)
        column_order=None
        if restricted:
            open_cases=[row for row in replay['scenarios'] if row['calendar_profile']=='open']
            if len(open_cases)==1:
                comparator=open_cases[0]
                specified=next(row for row in replay['scenarios'] if row['plan_id']==comparator['plan_id'][5:])
                st.caption(f"{specified['plan']}의 고농도일 대응 · 지정 운영일 {specified['events_served']}일 · 기간 내 매일 {comparator['events_served']}일")
            else:
                st.caption('같은 조치·경보·예산에서 운영일 제한을 풀었을 때와 비교합니다.')
            first=['운영 기준']+(['지급 기준'] if phased else [])+['실제 해당일 대응','운영일로 놓침']
            first+=(['지급 전 놓침'] if phased else [])+['가정 비용(원)']
            column_order=first+[column for column in rows[0] if column not in first]
        elif phased:
            upfront=[row for row in replay['scenarios'] if row['release_profile']=='upfront']
            if len(upfront)==1:
                primary=replay['scenarios'][0]
                st.caption(f"{primary['plan']}의 실제 고농도일 대응 · 지정 일정 {primary['events_served']}일 · 시작일 전액 {upfront[0]['events_served']}일")
            else:
                st.caption('지급 전 미대응과 지급 후에도 예산이 부족한 날을 따로 표시합니다.')
            first=['지급 기준','실제 해당일 대응','지급 전 놓침','가정 비용(원)']
            column_order=first+[column for column in rows[0] if column not in first]
        st.dataframe(rows,column_order=column_order,height=170,row_height=23,hide_index=True,width='stretch')
    options={(row['model'],row['rule'],row.get('plan_id')): (row['plan']+' · ' if multi else '')+row['label']+' · '+RESPONSE_RULES[row['rule']]+
             (' · 기간 내 매일' if row.get('calendar_profile')=='open' else ' · 지정 운영일' if restricted else '')+
             (' · 시작일 전액' if row.get('release_profile')=='upfront' else ' · 지정 지급' if phased else '')
             for row in replay['scenarios']}
    with tabs[titles.index('날짜별 일정')]:
        case_col,filter_col=st.columns([3,2])
        default_case = list(options).index((reference['model'], reference['rule'], reference.get('plan_id'))) if reference else 0
        model,rule,plan=case_col.selectbox('날짜별로 볼 경우',list(options),format_func=options.get,
                                         index=default_case,label_visibility='collapsed',key='policy_replay_daily_'+identity)
        filters={'all':'전체 일정',**FILTERS}
        if not daily_capped:
            filters.pop('daily_limit')
        shown=filter_col.selectbox('일정에서 볼 날짜',list(filters),format_func=filters.get,
            index=list(filters).index(focus) if focus in filters else 0,label_visibility='collapsed',
            key='policy_replay_day_filter_'+identity)
        dates=[row for row in replay['daily'] if (row['model'],row['rule'],row.get('plan_id'))==(model,rule,plan)]
        if shown!='all':
            missed=missed_rows(dates,shown)
            observed=sum(row['observed_event'] for row in dates)
            st.caption(f'관측 기준 해당 {observed}일 중 {filters[shown]} {len(missed)}일. '+(summarize(dates) if shown=='missed' else ''))
            if missed:
                st.dataframe([{'날짜':row['date'],'관측 농도':row['observed'],'예측 기준값':row['forecast'],
                               '놓친 이유':MISSED_REASONS[row['reason']]} for row in missed],
                             height=154,row_height=23,hide_index=True,width='stretch')
            else:st.info('이 조건에 해당하는 날짜가 없습니다.')
        else:
            status={'responded':'대응','budget':'예산 부족','rule':'기준 미충족','release':'지급 전','calendar':'운영일 제외',
                    'daily_limit':MISSED_REASONS['daily_limit']}
            rows=[]
            for row in dates:
                detail={'시행 조치':' · '.join(RESPONSE_ACTIONS[key] for key,value in row['actions'].items() if value=='responded') or '없음'} if multi else {}
                if daily_capped:
                    detail.update({'당일 지출(원)':row['spent_krw'],'일별 한도 잔액(원)':row['daily_budget_remaining_krw']})
                    if multi:
                        detail['일별 한도로 제외한 조치']=' · '.join(RESPONSE_ACTIONS[key] for key,value in row['actions'].items()
                                                                if value=='daily_limit') or '없음'
                if phased:
                    detail.update({'당일 지급(원)':row['released_today_krw'],'집행 가능 잔액(원)':row['available_krw'],
                                   '미지급 예정액(원)':row['unreleased_krw']})
                if earmarked:
                    detail.update({'공통 잔액(원)':row['shared_remaining_krw'],'전용 잔액 합계(원)':sum(row['reserved_remaining_krw'].values())})
                rows.append({'날짜':row['date'],'예측 기준값':row['forecast'],'관측 농도':row['observed'],
                             '대응 판정':status[row['reason']],**detail,('총예산 미집행(원)' if phased else '예산 잔액(원)'):row['remaining_krw']})
            st.dataframe(rows,height=154,row_height=23,hide_index=True,width='stretch')
    if show_actions:
        with tabs[titles.index('조치별 집행')]:
            scenario=st.selectbox('집행 내역을 볼 시행안',replay['scenarios'],
                format_func=lambda row:options[row['model'],row['rule'],row['plan_id']],label_visibility='collapsed',
                key='policy_replay_actions_'+result['seal'][:12])
            st.caption(f"같은 날 둘 이상 시행한 날 {scenario['same_day_actions']}일 · 정책별 시행일은 아래 표에서 확인")
            st.dataframe(policy_replay_action_rows(scenario),height=142,row_height=23,hide_index=True,width='stretch')
    if restricted:
        with tabs[titles.index('운영일')]:
            st.caption('요일과 날짜를 함께 지정하면 두 조건을 모두 적용합니다. 공휴일도 해당 요일에 포함합니다.')
            st.dataframe(policy_replay_calendar_rows(request),height=154,row_height=23,hide_index=True,width='stretch')
    if phased:
        with tabs[titles.index('지급 일정')]:
            st.caption('지급일부터 집행하고, 남은 지급액은 이후 날짜로 이월합니다.')
            st.dataframe(policy_replay_release_rows(request),height=154,row_height=23,hide_index=True,width='stretch')
    if earmarked:
        with tabs[titles.index('재원 잔액')]:
            scenario=st.selectbox('재원 잔액을 볼 시행안',replay['scenarios'],
                format_func=lambda row:options[row['model'],row['rule'],row['plan_id']],label_visibility='collapsed',
                key='policy_replay_funds_'+result['seal'][:12])
            st.caption('전용 잔액은 지정한 조치에만 사용할 수 있습니다. 단독안은 전체 예산을 공통으로 적용한 기준선입니다.')
            st.dataframe(policy_replay_funding_rows(scenario),height=142,row_height=23,hide_index=True,width='stretch')
    if model_review:
        from .forecast_replay_comparison import render_comparison
        with tabs[titles.index('예보 비교')]:
            render_comparison(model_review,result['seal'][:12],budget_krw=request['budget_krw'])
    if '자료 지연 비교' in titles:
        with tabs[titles.index('자료 지연 비교')]:
            if 'clock_review' in replay:
                from .forecast_clock_policy_view import render as render_clock
                render_clock(replay['clock_review'],identity)
            else:
                from clicomap.assistant.forecast_clock_replay_question import MISSING
                st.info(MISSING)
    if choice:
        from .forecast_policy_choice import render as render_choice
        with tabs[titles.index('시행안의 예보 차이')]:
            render_choice(replay,choice,identity)
    if '날짜별 차이' in titles:
        from .forecast_replay_changes import render as render_changes
        with tabs[titles.index('날짜별 차이')]:
            render_changes(replay,comparison or {},identity)
    with tabs[-1]:
        with st.container(height=195,border=False):
            st.caption('가정한 하루 비용을 경보 날짜 순으로 배정했습니다. 실제 발령 기록과 정책의 감축·건강 효과는 별도 자료가 필요합니다.')
            st.caption('예측 상한·하한은 발생 확률과 구분합니다. 당시 실제 자료 공개 시각은 확인되지 않았습니다.')
            inputs=result['inputs']
            if phased or restricted or model_review:
                inputs=[{'항목':row['label'],'값':str(row['value']),'단위':row['unit'],'근거':row['basis'],'출처':row['source']}
                        for row in inputs]
            st.dataframe(inputs,height=150,row_height=23,hide_index=True,width='stretch')


def _render_clock_accuracy(result):
    d=result['document']
    report=d['clock_accuracy']
    st.subheader(forecast_clock_accuracy.TITLE)
    st.caption(f"{d['region_name']} · {d['start']}–{d['end']} · {report['dates']}일 / {report['pairs']}개 지역·일 · {focus_label(d['focus'])}")
    summary, timeline=st.tabs(['시점별 성능','일별 예측·관측'],default='일별 예측·관측' if d['focus']['view']=='series' else '시점별 성능',
                              key='forecast_clock_accuracy_'+result['seal'][:12])
    with summary:
        st.dataframe(forecast_clock_accuracy.table(report),hide_index=True,width='stretch',row_height=27)
        st.caption('구간 점수는 범위가 넓거나 실제 관측이 벗어나면 커집니다. 변화는 반올림 전 점수로 계산했습니다.')
    with timeline:
        frame=pd.DataFrame(row for row in d['daily'] if row['model']==report['model'])
        if d['region']=='SIX_CASES':
            region=st.selectbox('시계열 지역',list(REGIONS),format_func=REGIONS.get,key='clock_accuracy_region_'+result['seal'][:12])
            frame=frame.loc[frame.region.eq(region)].copy()
        frame['date']=pd.to_datetime(frame.date)
        st.plotly_chart(series_figure(frame),width='stretch',key='clock_accuracy_series_'+result['seal'][:12])
    st.caption(forecast_clock_accuracy.NOTE)


def render(result):
    from .verified_export_cache import forecast_bundle
    from .forecast_review_answer import change_caption,metric_value
    from .answer_presentation import wants_methods,render as render_answer
    forecast_bundle(result); d = result['document']; f = d['focus']; event = d['decision']
    conditions_first = d.get('conditions_first',False)
    if conditions_first:
        st.caption(evaluation_conditions(d))
    if d['display_intent']=='policy_replay':return render_replay(result)
    if 'clock_accuracy' in d:return _render_clock_accuracy(result)
    if 'paired_uncertainty' in d:
        from clicomap.assistant.forecast_uncertainty_intake import BACK
        from clicomap.reporting.forecast_paired_uncertainty import NOTE, table
        from .conversation_workspace import _queue
        from .forecast_policy_budget_view import _table

        heading, action = st.columns([3, 2], vertical_alignment='center')
        heading.subheader('예보 차이의 불확실성')
        action.button('기존 점수 보기', on_click=_queue, args=(BACK,), key='uncertainty_back_'+result['seal'][:12])
        pair = d['paired_uncertainty']
        names = ' − '.join(SHORT[model] for model in pair['pair'])
        st.caption(f"{d['region_name']} · {d['start']}–{d['end']} · {clock_label(d['input_clock'])} · {focus_label(f)}")
        st.caption(f'{names} · {pair["pairs"]:,}지역·일 / {pair["dates"]}날짜')
        _table(table(pair), label='같은 날짜에서의 예보 점수 차이')
        st.caption(NOTE)
        return
    methods_requested=wants_methods(result['adapter_request']['question'])
    st.subheader('과거 자료로 예측 확인')
    method=(' · '+SHORT[f['reference']]) if methods_requested else ''
    if not conditions_first:
        st.caption(f"{d['region_name']} · {d['start']}–{d['end']} · {clock_label(d['input_clock'])}{method} · {focus_label(f)}")
    change_caption(d)
    for col, m in zip(st.columns(3), result['metrics']):
        value = f"{m['value']:.3g} ms" if d['display_intent'] == 'tradeoff' and m['unit'] == 'ms' else metric_value(m)
        col.metric(m['label'], value, help=m['basis'])
    purpose_tabs = {'tradeoff': '모델·자료 시점', 'decision': '미탐·오탐', 'compute_cost': '근거·계산시간'}
    default = purpose_tabs.get(d['display_intent'])
    if d.get('data_audit'):
        default = '근거·계산시간'
    if default is None:
        if f['view'] == 'series':
            default = '예측·관측'
        elif f['subset'] != 'all' or not methods_requested:
            default = '질문 조건'
        else:
            default = '모델·자료 시점'
    general, focused, decisions, series, evidence = st.tabs(['모델·자료 시점', '질문 조건', '미탐·오탐', '예측·관측', '근거·계산시간'], default=default, key='regional_tabs_'+result['seal'][:12])
    with general:
        if d['display_intent'] == 'tradeoff':
            st.caption(f"{d['focus_scores'][0]['n']}지역·일 채점 · 경보 {event_label(event)} · {RULES[event['rule']]} 기준 · 오탐은 전체 기간")
            rows = tradeoff_rows(d)
            with st.container(key='cw_tradeoff_grid'):
                st.dataframe(rows, height=159, row_height=23, hide_index=True, width='stretch')
            _mobile_tradeoffs(d, rows)
            st.caption('오차·평균 폭은 µg/m³, 구간점수는 작을수록 양호 · 별도 CPU 추론 측정')
        else:
            st.caption(f"전체 {d['pairs']:,}지역·일 / {d['distinct_dates']}날짜 · 누락 {d['missing_pairs']}쌍 제외 · 기존 기상은 전날 기준만 검증")
            rows = d['clock_scores'] if f['subset'] == 'all' else [r for r in d['scores'] if r['subset'] == 'all']
            st.dataframe(comparison_rows(rows, f['measure'] if f['subset'] == 'all' else 'error'), height=159, row_height=23, hide_index=True, width='stretch')
    with focused:
        r = d['reference_comparison']['selected']
        st.caption(f"질문 기준: {focus_label(f)} · {r['n']}지역·일 / {r['dates']}날짜 · 범위 포함률은 사건 확률이 아닙니다.")
        if not r['n']: st.info('이 기준에 해당한 관측이 없습니다. 다른 날의 점수나0%·100%로 대신 답하지 않습니다.')
        elif methods_requested: st.dataframe(comparison_rows(d['clock_scores'], f['measure']), height=159, row_height=23, hide_index=True, width='stretch')
        else:
            with st.container(height=180,border=False):render_answer(result['summary'],question=result['adapter_request']['question'],result=result)
    with decisions:
        st.caption(f"{event_label(event)} · {RULES[event['rule']]} 기준 · 전체 기간 미탐·오탐 · 실제 공식 발령 아님")
        if event['view'] == 'summary':
            st.caption('평균절대오차는 전체 유효 관측의 점예측 오차입니다. 미탐률은 관측이 기준을 충족한 날 중 경보를 놓친 비율입니다.')
            if methods_requested or conditions_first or d.get('decision_methods'):rows=decision_rows(d)
            else:
                error = full_window_errors(d)[f['reference']]
                rules={'point','upper' if event['operator'] in ('gt','ge') else 'lower',event['rule']}
                rows=[{'경보 기준':RULES[r['rule']], **decision_metric_cells(error, r),
                       '놓친 경우 / 실제 해당':f"{r['fn']}/{r['events']}",'잘못 낸 경보':r['fp'],'전체 경보':r['issued']} for r in d['alerts']
                      if r['model']==f['reference'] and r['horizon']==d['input_clock']['horizon'] and r['rule'] in rules]
            st.dataframe(rows, height=159, row_height=23, hide_index=True, width='stretch')
            if not (methods_requested or conditions_first or d.get('decision_methods')):
                with st.expander('예보 방법별 평균오차와 미탐률'):
                    st.dataframe(decision_rows(d), height=159, row_height=23, hide_index=True, width='stretch')
        else:
            rows = decision_days(d)
            if rows: st.dataframe(rows, height=159, row_height=23, hide_index=True, width='stretch')
            else: st.info('선택한 규칙·날짜 조건에 해당하는 사례가 없습니다. 전체 조건과 비교 표는 대화로 바꿔 볼 수 있습니다.')
    with series:
        a, b = st.columns(2) if d['region'] == 'SIX_CASES' else (st.container(), None)
        with a: model = st.selectbox('그래프 방법', list(METHODS), index=list(METHODS).index(f['reference']), format_func=SHORT.get, label_visibility='collapsed', key='regional_graph_model_'+result['seal'][:12])
        data = pd.DataFrame([r for r in d['daily'] if r['model'] == model]); data['date'] = pd.to_datetime(data.date)
        if b is not None:
            with b: region = st.selectbox('그래프 지역 · 점수는6사례 전체', list(REGIONS), format_func=REGIONS.get, label_visibility='collapsed', key='regional_graph_region_'+result['seal'][:12])
            data = data.loc[data.region.eq(region)]
        highlight=None
        if event['view'] in ('misses','false_alarms') and d['input_clock']['horizon'] in set(data.horizon):
            highlight=dict(view=event['view'],rule=event['rule'],horizon=d['input_clock']['horizon'],onset=f['subset']=='onset')
        if data.empty:
            st.info('선택한 지역·기간의 예측과 관측 쌍이 없습니다.')
        else:
            st.plotly_chart(series_figure(data,highlight=highlight), width='stretch', key='regional_graph_'+result['seal'][:12])
    with evidence:
        with st.container(height=190, border=False):
            if d.get('data_audit'):
                for detail in audit_details(d):
                    st.caption(detail)
            rows = []
            for model, name in SHORT.items():
                values = {r['horizon']: r for r in d['cost']['records'] if r['model'] == model}
                def number(horizon, key):
                    return '미측정' if horizon not in values else f'{values[horizon][key]:.3g}'
                rows.append({'방법': name, '전날 1건(ms)': number(1, 'single_median_ms'), '이틀 전 1건(ms)': number(2, 'single_median_ms'),
                             '전날 24건(ms)': number(1, 'batch_median_ms'), '이틀 전 24건(ms)': number(2, 'batch_median_ms')})
            st.caption('별도CPU6스레드·준비된 모델/입력만 · 자료/모델 로딩·보정·LLM·화면 제외 · 지역·기간별 실측 대기시간 아님')
            st.dataframe(rows, height=159, row_height=23, hide_index=True, width='stretch')
            for text in result['limitations']: st.caption(text.replace('~', '–'))
