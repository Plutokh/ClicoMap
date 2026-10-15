"""One sharing panel over the displayed snapshot, retaining each export scope."""
from .evidence_notes import caption as evidence_caption
import streamlit as st
from clicomap.planning.documents import dumps
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.project_export import regional_results_csv, project_series_csv
from . import planning_exports


def render(calculation, inputs, names, *, stale=False, editing=False):
    blocked = stale or editing
    project = calculation['input'].get('project_kind') in ('long_term', 'short_term')
    reports, tables, daily = st.tabs(['보고서', '결과 CSV·모형 입력', '전체 지역 일별 원장'])
    with reports:
        evidence_caption('요약은 선택 지역의 비교와 주요 근거, 상세는 정책·가정·지역별 결과와 시계열을 포함합니다.')
        a, b = st.columns(2)
        a.download_button('요약 보고서 내려받기', report_html(calculation, names), 'clicomap-summary.html',
                          'text/html', disabled=blocked, key='pw_report', width='stretch')
        b.download_button('상세 보고서 내려받기', detailed_report_html(calculation, names, stale=stale),
                          'clicomap-detailed.html', 'text/html', disabled=blocked,
                          key='pw_detailed_report', width='stretch')
    with tables:
        evidence_caption('현재 계산 기록의 자료입니다. 지역 요약, 선택 지역 시계열, 분석별 근거의 범위를 구분해 받으세요.')
        st.download_button('지역별 결과 CSV', regional_results_csv(calculation, names), 'clicomap-results.csv',
                           'text/csv', disabled=blocked, key='pw_csv')
        if project and 'emission_analysis' not in calculation:
            st.download_button('시계열 CSV 내려받기', project_series_csv(calculation),
                               'clicomap-project-timeseries.csv', 'text/csv', disabled=blocked, key='pw_series_csv')
        if 'road_analysis' in calculation:
            from clicomap.reporting.road_comparison import sensitivity_csv
            st.download_button('준수율 민감도 CSV 내려받기', sensitivity_csv(calculation),
                               'clicomap-road-nox-sensitivity.csv', 'text/csv', disabled=blocked, key='pw_road_sensitivity_csv')
        if 'compound_analysis' in calculation:
            from clicomap.reporting.compound_comparison import export_csv
            for kind, label in [('evidence', '감축 근거 CSV'), ('costs', '집행비 근거 CSV'), ('sensitivity', '복합 민감도 CSV')]:
                st.download_button(label + ' 내려받기', export_csv(calculation, kind), f'clicomap-compound-{kind}.csv',
                                   'text/csv', disabled=blocked, key='pw_compound_csv_' + kind)
        if 'emission_analysis' in calculation:
            from clicomap.reporting.multi_species import ledger_csv
            from clicomap.planning.multi_species import joint_model_request
            st.download_button('다물질 일별 원장 CSV', ledger_csv(calculation), 'clicomap-multi-species.csv',
                               'text/csv', disabled=blocked, key='pw_multi_csv')
            st.download_button('공동 농도모형 전달 자료 JSON', dumps(joint_model_request(calculation)),
                               'clicomap-joint-model-request.json', 'application/json', disabled=blocked, key='pw_multi_request')
        if 'impact' in calculation:
            from clicomap.reporting.impact import impact_csv
            st.download_button('통합평가 CSV 내려받기', impact_csv(calculation), 'clicomap-impact.csv',
                               'text/csv', disabled=blocked, key='pw_impact_csv')
        if 'decision_review_result' in calculation:
            from clicomap.reporting.decision_review import review_csv
            st.download_button('판단 조건 검토 CSV 저장', review_csv(calculation), 'clicomap-decision-review.csv',
                               'text/csv', disabled=blocked, key='pw_review_csv')
    with daily:
        planning_exports.render(calculation, inputs, names, stale=stale, editing=editing)
