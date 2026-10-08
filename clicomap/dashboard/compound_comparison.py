"""End-user inputs and snapshot evidence for the bounded compound pilot."""
from copy import deepcopy
import pandas as pd
import plotly.express as px
import streamlit as st

from clicomap.planning.compound_comparison import defaults, validate_compound_comparison, VARIABLES, KEYS
from clicomap.reporting.compound_comparison import (VARIABLE_LABELS, POLICY_LABELS, evidence_frame,
    costs_frame, cases_frame, threshold_text, export_csv)
from . import theme


def render_inputs(draft):
    if draft.get('project_kind') != 'short_term':
        return
    with st.expander('차량＋사업장 · 복합 비용·감축 근거와 민감도', expanded=False):
        st.session_state.setdefault('pw_compound_enabled', 'compound_comparison' in draft)
        if not st.checkbox('복합 NOx 근거·민감도 비교 사용', key='pw_compound_enabled'):
            draft.pop('compound_comparison', None)
            st.session_state.pop('pw_compound_comparison', None)
            return
        config = deepcopy(draft.get('compound_comparison', st.session_state.get('pw_compound_saved', defaults(draft))))
        st.caption('단기·NOx·한 시군구 · 추가 대책 없는 기준. A/B 각각 차량 운행제한 1개와 사업장 임시 제한 1개를 등록하세요.')
        st.caption('비용 카드와 예산 판정에는 여기 입력한 공공 집행비를 사용합니다. 미입력은 미산출이며 0원으로 바뀌지 않습니다.')
        st.session_state.setdefault('pw_compound_price_year', config['price_year'])
        config['price_year'] = st.number_input('집행비 가격 기준연도', 2000, 2100, key='pw_compound_price_year')
        for tab, plan in zip(st.columns(2), ('A', 'B')):
            with tab:
                st.markdown(f'**{plan}안 집행비**')
                for key in KEYS:
                    st.markdown(f'**{POLICY_LABELS[key]}**')
                    a, b = st.columns(2)
                    entry = config['costs'][plan][key]
                    for field, column, label in [('fixed', a, '1회 고정비 (백만원)'), ('daily', b, '일 운영비 (백만원/일)')]:
                        widget = f'pw_compound_{plan}_{key}_{field}'
                        st.session_state.setdefault(widget, None if entry[field] is None else float(entry[field]))
                        entry[field] = column.number_input(f'{plan}안 {POLICY_LABELS[key]} · {label}',
                            min_value=0., max_value=1e9, step=.1, key=widget, placeholder='미입력')
                    widget = f'pw_compound_{plan}_{key}_source'
                    st.session_state.setdefault(widget, entry['source'])
                    entry['source'] = st.text_input(f'{plan}안 {POLICY_LABELS[key]} 비용 근거', key=widget, max_chars=2000,
                        placeholder='견적·예산항목·담당자 추정, 포함·제외 범위. 비용이 없으면 0과 근거를 입력하세요.')
        st.caption('고정비 1회＋일 운영비×예정 시행일. 공통 운영은 차량·사업장 시행일의 합집합에 한 번만 부과합니다. 민간 손실·편익은 별도 범위입니다.')
        st.markdown('**A/B에 함께 적용할 가정 범위**')
        st.caption('기준 1배는 등록한 정책 그대로입니다. 낮음·높음은 상대 배율이며 예측 신뢰구간이 아닙니다.')
        for variable in VARIABLES:
            low, high = st.columns(2)
            for index, column, suffix in [(0, low, 'low'), (2, high, 'high')]:
                widget = f'pw_compound_{variable}_{suffix}'
                st.session_state.setdefault(widget, float(config['ranges'][variable][index]))
                config['ranges'][variable][index] = column.number_input(
                    VARIABLE_LABELS[variable] + (' · 낮음 배율' if index == 0 else ' · 높음 배율'),
                    min_value=0. if index == 0 else 1., max_value=1. if index == 0 else 3., step=.1, key=widget)
        st.session_state.setdefault('pw_compound_source', config['source'])
        config['source'] = st.text_area('민감도 범위의 근거·가정', key='pw_compound_source', max_chars=2000)
        st.caption('참여·시행강도는 차량 참여 비율과 사업장 가동 감소 강도에 적용합니다. 차량 준수율과 사업장 효율은 각 정책 식에 따로 적용합니다. 활동량은 배출 재고의 상대 변화이며 상한 포화는 결과에 표시합니다.')
        draft['compound_comparison'] = config
        st.session_state['pw_compound_comparison'] = deepcopy(config)
        st.session_state['pw_compound_saved'] = deepcopy(config)
        try:
            validate_compound_comparison(draft)
        except ValueError as exc:
            st.warning(str(exc))


def render_results(calculation, stale=False):
    a = calculation.get('compound_analysis')
    if a is None:
        return
    with st.expander('복합 NOx · 비용·감축 근거와 선택 조건', expanded=False):
        if stale:
            st.warning('이전 계산의 복합 비교입니다. 현재 입력으로 다시 계산하세요.')
        st.caption(f'{a["start"]}~{a["end"]} · {a["price_year"]}년 가격 · 공공 집행비만 포함')
        st.markdown('**차량·사업장 감축량은 어디서 나왔나요?**')
        frame = evidence_frame(a)
        st.dataframe(frame[['안', '정책', '배출 재고 (t/년)', '시행 예정일', 'NOx 감축 (t)', '정책 근거']], hide_index=True, width='stretch')
        st.caption('도로이동과 산업 3개 부문의 질량을 따로 계산해 합칩니다. 연간 재고는 365/366일 균등 배분이며 시설별 실측 감축량은 아닙니다.')
        with st.expander('적용 비율·배출 부문·날짜별 계산식'):
            st.dataframe(frame, hide_index=True, width='stretch')
            st.json({f'{r["plan"]}안 {POLICY_LABELS[r["key"]]}': r['daily'] for r in a['policy_evidence']}, expanded=False)
        st.markdown('**예산으로 지출할 금액의 근거**')
        st.dataframe(costs_frame(a), hide_index=True, width='stretch')
        st.markdown('**같은 낮음·기준·높음 가정에서 A/B 비교**')
        st.dataframe(cases_frame(a), hide_index=True, width='stretch')
        st.caption('감축량 큰 안과 감축 1t당 비용 작은 안을 각각 표시합니다. 비용 미입력 또는 감축량 0은 비용효율 판단을 보류합니다.')
        caps = [dict(가정=case['case'], 안=r['plan'], 정책=POLICY_LABELS[r['key']],
                     적용비율=r['reduction_pct'], 적용준수율=r['compliance_fraction'], 적용효율=r['efficiency'])
                for case in a['cases'] for r in case['applied'] if r['participation_capped'] or r['compliance_capped'] or r['efficiency_capped']]
        if caps:
            st.info('일부 가정은 100% 상한에 도달했습니다. 배율만큼 감축량이 계속 늘어나지 않습니다.')
            with st.expander('100% 상한에 도달한 실제 적용값'):
                st.dataframe(pd.DataFrame(caps), hide_index=True, width='stretch')
        variable = st.selectbox('어떤 가정이 선택을 바꾸나요?', list(VARIABLES), format_func=VARIABLE_LABELS.get, key='pw_compound_chart_variable')
        metric = st.radio('민감도 비교 기준', ['reduction_tonnes', 'cost_per_tonne'],
            format_func=lambda x: 'NOx 감축량 (t) · 클수록 좋음' if x == 'reduction_tonnes' else '감축 1t당 집행비 (백만원/t) · 작을수록 좋음',
            horizontal=True, key='pw_compound_chart_metric')
        chart = pd.DataFrame([r for r in a['chart'] if r['variable'] == variable])
        if chart[metric].notna().any():
            fig = px.line(chart, x='factor', y=metric, color='plan',
                labels={'factor': VARIABLE_LABELS[variable] + ' 공통 배율', 'plan': '대안',
                        metric: '기간 NOx 감축 (t)' if metric == 'reduction_tonnes' else '백만원 / NOx t'})
            fig.add_vline(x=1., line_dash='dot', annotation_text='등록한 기준 1배')
            st.plotly_chart(theme.style_fig(fig), width='stretch')
        else:
            st.info('비용 근거를 모두 입력하고 감축량이 양수일 때 비용효율 곡선을 확인할 수 있습니다.')
        for row in a['break_even']:
            if row['variable'] == variable:
                st.write(threshold_text(row))
        st.caption('위 곡선은 선택한 변수만 바꾸고 나머지는 기준 1배로 고정합니다. 표의 세 가정은 여러 변수를 동시에 바꿉니다. 동률과 순위 역전은 구분합니다.')
        with st.expander('범위·근거·해석 한계'):
            for condition in a['conditions']:
                st.write(condition)
            st.write(calculation['input']['compound_comparison']['source'])
        for kind, label in [('evidence', '감축 근거 CSV'), ('costs', '집행비 근거 CSV'), ('sensitivity', '복합 민감도 CSV')]:
            st.download_button(label + ' 내려받기', export_csv(calculation, kind), f'clicomap-compound-{kind}.csv',
                               'text/csv', key='pw_compound_csv_' + kind, disabled=stale)
