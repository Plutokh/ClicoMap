"""Purpose-prioritized municipal panels over one validated calculation record."""
from html import escape
import json
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.reporting.municipal_brief import validate,REFERENCES
from clicomap.reporting.adaptive_results import build,STATUS_LABELS
from clicomap.reporting.policy_portfolio import UPTAKE_TITLE,number
from .municipal_result_board import _heading,_line
from .theme import palette,style_fig


def _display(value):
    if value is None:return '미입력·근거 확인 필요'
    if type(value) is bool:return '예' if value else '아니오'
    if type(value) in (int,float):return number(value)
    if isinstance(value,(dict,list)):return json.dumps(value,ensure_ascii=False,sort_keys=True)
    return str(value)


def _table(rows,*,height=None,row_height=None,column_config=None):
    if not rows:
        return
    if height is not None:
        row_height = row_height or 22
        # Allow the grid to size short tables itself. Reserve room for its header and borders.
        if len(rows) * row_height + 40 <= height:
            height = None
    data = pd.DataFrame([{key: _display(value) for key, value in row.items()} for row in rows])
    st.dataframe(data, hide_index=True, width='stretch', height=height or 'auto', row_height=row_height,
                 column_config=column_config)


def render_portfolio_summary(plan, request, pollutant, low, high, *, quantity_label='추천 대수 / 후보 상한'):
    effect_label = f'{pollutant} 순감축 추정'
    if low is None or high is None:
        estimate, basis = '전체 효과 미산정', '효과를 확인할 근거가 필요합니다.'
    elif low == high:
        estimate, basis = f'{number(low)} t', '평가 기간 누적 · 계산에 적용한 가정 기준'
    else:
        effect_label += ' 범위'
        estimate, basis = f'{number(low)} ~ {number(high)} t', '평가 기간 누적 · 가정별 최솟값~최댓값'
    quantities = []
    for label, amount, key in zip(('경유버스 저감장치', 'LNG 보일러'), plan['quantities'],
                                  ('bus_capacity', 'boiler_capacity')):
        cap = request.get(key)
        limit = f'{cap:,}대' if cap is not None else '상한 미입력'
        quantities.append(f'<span>{label} <strong>{amount:,}대 / {limit}</strong></span>')
    st.html(
        '<dl class="cw-portfolio-outcome" aria-label="우선 검토안 요약">'
        f'<div><dt>{escape(effect_label)}</dt><dd><strong>{escape(estimate)}</strong>'
        f'<small>{escape(basis)}</small></dd></div>'
        f'<div><dt>{escape(quantity_label)}</dt><dd class="cw-portfolio-quantities">'
        + ''.join(quantities) + '</dd></div></dl>'
    )


def _lineage(review):
    trace=review.get('interpretation')
    if not trace:
        st.caption('이전 기록에는 별도 AI 전달 기록이 없습니다. 아래의 실제 계산 입력·근거를 확인하세요.');return
    method={'local':'문장 해석','compatible_llm':'AI 추출 + 원문 대조','local_fallback':'AI 대조 실패 후 문장 해석'}[trace['interpreter']]
    previous=trace.get('steps',[])[:-1]
    if trace['interpreter']=='compatible_llm' and not trace.get('ai_updates'):method='AI 응답 수신 · 채택할 조건 없음 · 문장 해석 사용'
    if trace['interpreter']=='local' and any(s.get('ai_updates') for s in previous):method='앞선 AI 추출 + 후속 조건 확인'
    elif trace['interpreter']=='local' and any(s.get('interpreter')=='compatible_llm' for s in previous):method='AI 응답 수신 · 채택할 조건 없음 · 로컬 조건 확인'
    elif trace['interpreter']=='local' and any(s.get('interpreter')=='local_fallback' for s in trace.get('steps',[])[:-1]):method='앞선 AI 해석 실패 + 로컬 문장·조건 확인'
    st.caption(method+' → 해석값·단위 환산 → 모델 전달값 → 이 계산 기록의 결과. AI 신뢰도 점수가 아닙니다.')
    _table([dict(항목=r['항목'],질문해석=_display(r['해석값'])+' '+r.get('해석단위',''),
        모델에전달=_display(r['계산전달값'])+' '+r['계산단위'],근거=r['입력근거']) for r in trace['rows']])
    if trace['conflicts']:st.warning('AI와 문장 대조가 다른 조건은 문장에 명시된 값을 사용했습니다. 아래 대조 기록과 실제 전달값을 확인하세요.')
    proposals=[p for step in trace.get('steps',[]) for p in step.get('proposals',[])] if trace.get('steps') else trace['proposals']
    if proposals:
        with st.expander('AI가 제시한 원문·값의 대조 기록'):
            _table([dict(필드=p.get('key',''),원문=p.get('quote',''),제시값=p.get('value'),
                대조결과={'accepted':'원문 대조 통과','ignored':'적용하지 않음','rejected':'대조 불일치',
                      'omitted':'AI가 입력을 누락함'}.get(p.get('status'),p.get('status','')),
                이유=p.get('reason','')) for p in proposals])


def render(review,*,compact=False,open_tradeoff=None,emission_scope=None,open_policy=None,details_only=False):
    validate(review);b=build(review);p=palette();result=review['result'];doc=result['document'];descriptor=b['purpose']
    fixed=b['fixed'];portfolio=result['kind']=='portfolio'
    uptake=result['tables'].get(UPTAKE_TITLE)
    effect_lookup={(r['plan_id'],r['pollutant']):r for r in b['effects']}
    focus=next((r for r in b['allocation_rows'] if r['focused']),None)
    portfolio_summary=(doc.get('kind')=='municipal_policy_portfolio' and focus is not None
                       and focus['quantities'] is not None)
    def show(rows,**options):_table(rows,height=130 if compact else None,**options)
    def selection_basis():
        from clicomap.reporting.portfolio_selection import explain

        detail=explain(result)
        if not detail:
            st.caption('목표·제약 판정에서 선택한 대안과 비교한 후보를 확인할 수 있습니다.')
            return
        show([{'사업': row['name'],'실행 대수':row['quantity'],'대당 지원액 (원)':row['unit_cost'],
               '배분액 (원)':row['cost'],detail['primary']+' 기여 (kg)':row['contribution_kg'],
               '추가 실행 조건':' · '.join(detail['constraints'][row['id']]) or '대안 간 효율·제약 비교'}
              for row in detail['rows']])
        st.caption(f"예산 잔액 {detail['remaining']:,}원 · 같은 가정에서 각 사업의 감축 기여를 합산했습니다.")
    def other_policies():
        from clicomap.assistant.portfolio_options import options

        for index,plan in enumerate(options(result)):
            label,action=st.columns([5,2],vertical_alignment='center')
            label.markdown('**'+plan['name']+'** · '+plan['output'])
            label.caption(plan['needs'])
            if open_policy:
                action.button('검토하기',key=f'cw_policy_option_{index}_{result["seal"][:12]}',
                              on_click=open_policy,args=(plan['question'],),width='stretch')
    def allocation():
        if not compact:_heading('A','지정 실행안의 비용·제약' if fixed else '예산·목표에 따른 실행 대안',descriptor['lead_note'])
        effect_column = b['primary']+(' 순감축 추정 하한 (t)' if portfolio else ' 순감축 추정 (t)')
        effect_help = '비교한 가정 중 가장 작은 순감축 추정치입니다.' if portfolio else '입력한 가정으로 계산한 순감축 추정치입니다.'
        column_config = {effect_column: st.column_config.TextColumn(help=effect_help)}
        rows=[]
        for r in b['allocation_rows']:
            effect=effect_lookup.get((r['id'],b['primary']),{})
            rows.append(dict(대안=r['label'],**{effect_column:number(effect.get('minimum_tonnes'))},
                실행계획=r['quantity_text'],
                **{'지원예약액_만원' if portfolio else '총지출_만원':'근거 필요' if r['cost_krw'] is None else number(r['cost_krw']/10000)},
                예산잔액_만원='한도 미입력' if r['remaining_budget_krw'] is None else number(r['remaining_budget_krw']/10000),
                제약=STATUS_LABELS.get(r['status'],r['status']),
                표시='지정한 실행량' if r['requested'] else '우선 검토안' if r['focused'] else '비교안'))
        def target_table(rows):
            show([dict(대안=r['plan'],제약='별도 최소 감축 기준' if r['constraint']=='물질별 최소 목표' else r['constraint'],
                **{'적용 기준':'미설정' if r['status']=='not_set' and r['required'] is None else r['required']},
                계산값=r['calculated'],단위=r['unit'],판정=STATUS_LABELS.get(r['status'],r['status']),설명=r['note']) for r in rows])
        if compact:
            target=descriptor['purpose']=='target'
            choices=['우선안 목표','실행 대안','모든 목표·제약'] if target else ['실행 대안','목표·제약 판정']
            if portfolio:
                choices.extend(('배분 근거','다른 사업 검토'))
            for tab,label in zip(st.tabs(choices,key='cw_allocation_tabs_'+result['seal'],default=choices[0]),choices):
                with tab:
                    if label=='실행 대안':show(rows,column_config=column_config)
                    elif label=='배분 근거':selection_basis()
                    elif label=='다른 사업 검토':other_policies()
                    elif label=='우선안 목표':
                        focused=[r for r in b['target_rows'] if r['plan_id']==b['focus_id']] or b['target_rows']
                        target_table(sorted(focused,key=lambda r:not ('순감축' in r['constraint'] and r['status']!='not_set')))
                    else:target_table(b['target_rows'])
            return
        show(rows,column_config=column_config)
        st.caption('비용 범위: '+('공공지원금 합계 + 표시된 유지관리 예약액. 실제 총사업비·지자체 자체재원·사회적 B/C와 별도입니다.' if portfolio else '초기비·운영비의 총지출. 순현재비용과 사회적 B/C를 구분합니다.'))
        if fixed:st.caption('지정 수량을 고정했습니다. 예산·상한을 넘더라도 수량을 줄이거나 다른 정책으로 바꾸지 않습니다.')
        if b['target_rows']:
            if descriptor['purpose']=='target':
                st.markdown('**우선안의 목표·제약 판정**')
                target_table([r for r in b['target_rows'] if r['plan_id']==b['focus_id']] or b['target_rows'])
            else:
                with st.expander('예산·물량·물질별 목표 판정'):target_table(b['target_rows'])
        tradeoffs()
    def tradeoffs():
        if portfolio:
            fig=go.Figure()
            for row in b['allocation_rows']:
                x=effect_lookup.get((row['id'],'NOx'),{}).get('minimum_tonnes');y=effect_lookup.get((row['id'],'PM2.5'),{}).get('minimum_tonnes')
                if x is not None and y is not None:fig.add_scatter(x=[x],y=[y],mode='markers',name=row['name'],marker=dict(size=11 if row['focused'] else 8),hovertemplate='NOx %{x:.4g}t<br>직접 PM2.5 %{y:.4g}t<extra>%{fullData.name}</extra>')
            fig.update_layout(height=155 if compact else 190,showlegend=False,margin=dict(l=5,r=10,t=5,b=5),xaxis_title='NOx 순감축 (t)',yaxis_title='직접 PM2.5 순감축 (t)')
            st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_portfolio_tradeoffs',config={'displayModeBar':False})
            st.caption('지정안·기준안의 계산값입니다. 최적 조합 탐색 결과와 다릅니다.' if fixed else '대표 대안의 설정 경우별 최소값. 전체 파레토 곡선·통계적 하한이 아닙니다.')
        else:
            known=[r for r in b['allocation_rows'] if r['cost_krw'] is not None]
            if known:
                fig=go.Figure(go.Bar(y=[r['name'] for r in known],x=[r['cost_krw']/1e6 for r in known],orientation='h',marker_color=p['accent'],name='총지출'))
                if b['budget_krw'] is not None:fig.add_vline(x=b['budget_krw']/1e6,line_dash='dot',annotation_text='예산')
                fig.update_layout(height=155 if compact else 180,margin=dict(l=5,r=10,t=15,b=5),xaxis_title='총지출 (백만원)',yaxis=dict(autorange='reversed'))
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_board_cost_chart',config={'displayModeBar':False})
    def effects():
        focused=[r for r in b['effects'] if r['plan_id']==b['focus_id']]
        if compact:
            rows=[dict(물질=r['pollutant'],최소경우_t=r['minimum_tonnes'],최대경우_t=r['maximum_tonnes'],상태=STATUS_LABELS.get(r['status'],r['status'])) for r in focused] if focused else b['matrix']
            _table(rows,height=194,row_height=18)
            return
        _heading('B','지정 물량의 물질별 효과' if fixed else '공동 배출 변화','조건부 산정값 · 증가·부분 산정·미평가를 모두 표시')
        if focused:
            show([dict(물질=r['pollutant'],최소경우_t=r['minimum_tonnes'],최대경우_t=r['maximum_tonnes'],
                상태=STATUS_LABELS.get(r['status'],r['status'])) for r in focused])
        else:show(b['matrix'])
        effect_details(focused)
    def effect_details(focused):
        if focused:
            partial=[r for r in focused if r['status'] in ('partial','unknown')]
            if partial:
                with st.expander('부분만 산정된 효과와 필요한 추가 근거'):
                    _table([dict(물질=r['pollutant'],알려진구성_최소_kg=r['known_component_min_kg'],알려진구성_최대_kg=r['known_component_max_kg'],
                        산정구성=r['known_actions'],미평가구성=r['unknown_actions']) for r in partial])
                    st.caption('부분 합계는 전체 효과나 하한이 아니며 목표 충족에 사용하지 않습니다.')
            with st.expander('모든 대안의 9종 물질 함께 비교'):_table(b['matrix'])
        st.caption('물질별 톤수를 더하지 않습니다. PM 입경·BC는 중첩될 수 있습니다. 설정한 경우의 범위는 실측 인과효과·통계적 신뢰구간과 다릅니다.')
        if fixed and b.get('contribution_effects'):
            with st.expander('각 정책의 지정 물량별 직접 배출 기여',expanded='각각' in result['adapter_request']['question']):
                _table([dict(정책=c['name'],지정대수=c['quantity'],물질=c['pollutant'],최소경우_t=c['minimum_tonnes'],최대경우_t=c['maximum_tonnes'],상태=STATUS_LABELS.get(c['status'],c['status'])) for c in b['contribution_effects']])
                st.caption('같은 요청 대수와 경우의 직접 배출 귀속입니다. 배출 합산과 화학반응·건강편익을 구분합니다.')
    def physics():
        if not compact:
            _heading('C','무엇을 계산했는지 확인','실행량·기간·활동량·계수·유지 범위')
        if focus:
            effect=effect_lookup.get((focus['id'],b['primary']),{})
            minimum,maximum=effect.get('minimum_tonnes'),effect.get('maximum_tonnes')
            impact='효과 근거 필요'
            if minimum is not None and maximum is not None:
                impact=number(minimum)+' t' if minimum==maximum else f'{number(minimum)} ~ {number(maximum)} t'
            cost=focus['cost_krw']
            steps=[(focus['cost_label'], '비용 근거 필요' if cost is None else number(cost/10000)+'만원'),
                   ('실행 조건',focus['quantity_text']),
                   (b['primary']+' 순감축',impact)]
            st.html('<ol class="cw-policy-flow" role="list" aria-label="실행안 계산 흐름">' + ''.join(
                f'<li><span>{escape(label)}</span><strong>{escape(value)}</strong></li>'
                for label,value in steps) + '</ol>')
        if portfolio:st.caption('지정 물량은 그대로 산정합니다. 예산 대안 선택은 정수계획(MILP)으로 계산합니다. 차량 속도함수·열화와 보일러 동일 열서비스 연료량을 반영합니다.')
        for label,rows in b['physics_tables'].items():
            with st.expander(label):_table(rows)
        if compact:effect_details([r for r in b['effects'] if r['plan_id']==b['focus_id']])
        st.caption(doc.get('assessment_boundary','입력된 정책 시나리오의 배출량 계산입니다. 농도·건강편익의 검증과 구분합니다.'))
    def replay_controls():
        region=b['history'].get('region')
        if region:
            identity=(result['seal'],region)
            if st.session_state.get('_cw_history_replay_identity')!=identity:
                st.session_state['_past_evidence_open']=False
                st.session_state['_cw_history_replay_identity']=identity
            from .history_replay import render as render_history_replay
            render_history_replay(region,{region:b['region']})
    def history():
        if not compact:_heading('D','지역의 과거 관측','이전 관측 시계열은 정책 예상 효과와 별도의 맥락 자료')
        h=b['history'];months=h.get('monthly',[])
        if compact:
            note,button=st.columns([3,1])
            note.caption(f"유효 {sum(m['valid_days'] for m in months):,}/{sum(m['expected_days'] for m in months):,}일 · 과거 관측과 정책 인과효과는 별도입니다.")
            with button:replay_controls()
        if h.get('available'):
            fig=go.Figure(go.Scatter(x=[m['month']+'-01' for m in months],y=[m['pm25'] for m in months],mode='lines+markers',connectgaps=False,line=dict(color=p['accent'],width=2),name='관측 월평균'))
            fig.update_layout(height=145 if compact else 210,margin=dict(l=5,r=10,t=5,b=5),yaxis_title='PM2.5 (µg/m³)')
            st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_portfolio_history_chart' if portfolio else 'cw_board_history_chart',config={'displayModeBar':False})
            if compact:return
            st.caption(f"유효 {sum(m['valid_days'] for m in months):,}/{sum(m['expected_days'] for m in months):,}일. 결측을 보간하지 않으며 기상·측정소 차이를 정책 인과효과로 해석하지 않습니다.")
            with st.expander('관측 완결성·출처'):_table(months);st.json(h.get('source',{}),expanded=False)
        else:st.info(h.get('reason') or '해당 지역의 관측 자료를 확인하세요.')
        # The detailed replay is an independent exploration of the same region.
        # Never carry an open dialog into a different frozen calculation.
        if not compact and h.get('region'):
            st.caption('과거 사례·농도·기상·모델 재현을 별도로 살펴볼 수 있습니다. 현재 정책의 효과나 미래 농도를 검증한 결과는 아닙니다.')
            replay_controls()
    def evidence():
        _heading('E','질문 해석·효과 근거·가정','AI 추출값과 계산 전달값을 구분하고 미확보 자료의 영향을 확인')
        if compact:
            st.write(b['summary'])
            for note in b['notices']:st.caption(note)
            with st.expander('지역 과거 관측의 완결성·출처'):
                _table(b['history'].get('monthly',[]));st.json(b['history'].get('source',{}),expanded=False)
                for note in b['history'].get('notes',[]):st.caption(note)
        _lineage(review)
        with st.expander('모든 실제 계산 입력과 가정'):_table(b['evidence_rows'])
        with st.expander('효과가 연결되는 단계와 남은 자료'):_table(b['stages'])
        for link in b['source_links']:st.link_button(link['title'],link['url'])
        with st.expander('해석 범위와 추가 확인 항목'):
            for note in b['limits']:st.caption(note)
            if portfolio:
                from clicomap.reporting.portfolio_evidence import diagnostics
                gaps=diagnostics(doc)
                if fixed:gaps[0]['현재근거']='지정한 계산 대수 · 가용·지원 적합 물량 확인과 별도'
                _table(gaps)
            for title,url in REFERENCES:st.link_button(title,url)
            st.json(doc.get('versions',{}),expanded=False)
    panels=dict(allocation=allocation,effects=effects,physics=physics,history=history,evidence=evidence)
    def compact_tabs():
        labels=dict(allocation='목표 달성' if descriptor['purpose']=='target' else '실행 대안',effects='공동 물질',physics='계산 조건',history='과거 관측',evidence='근거·가정')
        order=descriptor['panels']
        tabs=st.tabs([labels[key] for key in order]+['비용·효과 그래프'],key='cw_adaptive_tabs_'+result['seal'],default=labels[order[0]])
        for tab,key in zip(tabs,order):
            with tab,st.container(height=205,border=False):panels[key]()
        with tabs[-1],st.container(height=205,border=False):tradeoffs()

    if details_only:
        compact_tabs()
        return
    if compact:
        with st.container(key='cw_adaptive_board'):
            pair_fields = result.get('adapter_request',{}).get('fields',{})
            species = pair_fields.get('joint_review_species','').split('|')
            short_pair = pair_fields.get('short_pair_scope')=='road_industry_v1' and 1<len(species)<=4
            board_title = UPTAKE_TITLE if uptake else '단기 정책의 직접 배출과 비용' if short_pair else descriptor['title']
            if open_tradeoff:
                title, choice = st.columns([3, 2], vertical_alignment='center')
                title.subheader(b['region']+' · '+board_title)
                choice.button('감축·비용 비교', on_click=open_tradeoff, key='cw_open_policy_tradeoff')
            else:
                st.subheader(b['region']+' · '+board_title)
            status=next((STATUS_LABELS.get(r['status'],r['status']) for r in b['allocation_rows'] if r['focused']),'대안별 조건 확인')
            if short_pair:
                from clicomap.reporting.short_comparison import overview
                from clicomap.assistant.short_comparison import money_text

                condition = doc['request']
                cap = condition['budget_million']
                st.caption(f"{b['period']} · {condition['days']}일 · CAPSS {condition['base_year']}년 · "
                           f"총지출 한도 {money_text(cap) if cap is not None else '미설정'} · 입력 조건에 따른 감축 추정")
                with st.container(key='cw_short_pair'):
                    rows = overview(doc,species)
                    heading = ''.join('<th scope="col">'+escape(key)+'</th>' for key in rows[0])
                    body = ''.join('<tr>'+''.join('<td>'+escape(value)+'</td>' for value in row.values())+'</tr>' for row in rows)
                    st.html('<table style="width:100%"><thead><tr>'+heading+'</tr></thead><tbody>'+body+'</tbody></table>')
            elif uptake:
                stage=next((row['value'] for row in result['inputs'] if row['label']=='확인한 보일러 실행량의 근거'),'사용자 확인 실행 조건')
                st.caption(b['period']+' · '+stage)
                _table([{'항목':row['항목'], '단위':row['단위'], '당초 계획':row['당초계획'],
                         '확인 실행':row['확인실행'], '변화':row['변화']} for row in uptake],row_height=22)
                st.caption('변화는 확인 실행안에서 당초 계획안을 뺀 값입니다. 순감축이 음수이면 해당 안에서 배출이 증가합니다.')
            elif portfolio_summary:
                st.caption(b['period']+' · '+status+' · 입력 후보 안의 조건부 비교')
                effect = effect_lookup.get((focus['id'],b['primary']),{})
                render_portfolio_summary(focus,doc['request'],b['primary'],
                                         effect.get('minimum_tonnes'),effect.get('maximum_tonnes'))
            else:
                st.caption(b['period']+' · '+b['headline']+' · '+status+' · '+('지정 물량 유지' if fixed else '입력 후보 안의 조건부 비교'))
            tiles = b['tiles']
            if portfolio_summary:
                summarized = {'실행량', '평가할 실행량', b['primary']+' 조건부 순감축'}
                tiles = [tile for tile in tiles if tile[0] not in summarized]
            if emission_scope:
                from clicomap.reporting.emission_review import rows as reviewed_emissions
                from clicomap.reporting.worked_model import _n

                focus = []
                entries = reviewed_emissions(result,emission_scope)[:2]
                for entry in entries:
                    name = (entry['name']+' · ' if len(emission_scope['ids'])>1 else '')+entry['pollutant']
                    mass = entry['reduction_tonnes']
                    focus.append((name+' 직접 감축', '산정 보류' if mass is None else f'{_n(mass, 6)} t', entry['reason']))
                species = tuple(entry['pollutant']+' ' for entry in entries)
                remaining = [tile for tile in tiles if not tile[0].startswith(species) and tile[1]!='실행량 미연결']
                tiles = [*focus,*remaining[:max(0, len(tiles)-len(focus))]]
            if not (short_pair or uptake):
                with st.container(key='cw_compact_summary'):
                    for col,(label,value,note) in zip(st.columns(len(tiles)),tiles):col.metric(label,value,help=note+' · '+value)
            compact_tabs()
        return
    with st.container(key='cw_adaptive_board'):
        st.markdown('<div class="cw-board-top"><div><span class="cw-board-kicker">'+escape(descriptor['label'])+'</span><div role="heading" aria-level="2" class="cw-board-title">'+escape(b['region'])+' <span>'+escape(descriptor['title'])+'</span></div></div><span class="cw-record">계산 기록 '+escape(b['record_id'])+'</span></div>',unsafe_allow_html=True)
        st.markdown('<div class="cw-context-strip"><span>평가기간 <b>'+escape(b['period'])+'</b></span><span>계산 방식 <b>'+('지정 물량 고정' if fixed else '입력 제약에서 대안 비교')+'</b></span><span>화면 우선순위 <b>'+escape(descriptor['label'])+'</b></span></div>',unsafe_allow_html=True)
        st.markdown('<div class="cw-decision"><div class="cw-decision-label">'+escape(descriptor['lead_label'])+' <span class="cw-assumption-tag">조건부 산정 · 실제 자료·대용값·가정 구분</span></div><strong>'+escape(b['headline'])+'</strong><p>'+escape(b['summary'])+'</p></div>',unsafe_allow_html=True)
        st.markdown('<div class="cw-board-tiles">'+''.join('<div><span>'+escape(a)+'</span><strong>'+escape(v)+'</strong><small>'+escape(n)+'</small></div>' for a,v,n in b['tiles'])+'</div>',unsafe_allow_html=True)
        if b['notices']:
            if fixed and any(r['focused'] and r['status'] in ('fail','unknown') for r in b['allocation_rows']):st.warning('지정 실행안의 제약에 미충족 또는 근거 확인이 필요한 항목이 있습니다. 대수는 바꾸지 않았습니다.')
            with st.expander('선택 이유와 해석할 때 확인할 점',expanded=descriptor['purpose']=='comparison' and '왜' in result['adapter_request']['question']):
                for notice in b['notices']:st.write(notice)
        order=descriptor['panels']
        with st.container(border=True,key='cw_adaptive_panel_'+order[0]):panels[order[0]]()
        for i in range(1,len(order),2):
            columns=st.columns(2,gap='small')
            for column,key in zip(columns,order[i:i+2]):
                with column,st.container(border=True,key='cw_adaptive_panel_'+key):panels[key]()
