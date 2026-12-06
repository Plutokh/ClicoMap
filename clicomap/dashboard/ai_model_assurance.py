"""One-screen explanation of interpretation, calculation and residual risks."""
import streamlit as st

from clicomap.assistant.assurance import WORKFLOW,status


def render(state, regions=(), *, current=False):
    from .policy_process_cases import render as render_cases

    st.subheader('모형 검증과 계산 근거')
    st.caption('서비스에 쓰는 모형을 실제 관측과 대조하고, 정책 계산은 공개 사례와 함께 확인합니다.')
    adopted,cases,workflow,current_tab,limits,research=st.tabs(
        ['채택 모형','공개 사례','작동 흐름','이번 질문 검토','보장 범위·한계','연구 비교'],
        default='이번 질문 검토' if current else '채택 모형',
        key='cw_current_evidence_tabs' if current else 'cw_model_evidence_tabs',on_change='rerun')
    if adopted.open:
        with adopted:
            from .adopted_model_view import render_overview

            render_overview(regions, state.get('fields', {}).get('region'))
    with cases:
        render_cases()
    if research.open:
        with research:
            from .llm_comparison_view import render as render_comparison

            render_comparison()
    with workflow:
        st.dataframe(WORKFLOW,hide_index=True,width='stretch',height=215)
        st.info('AI 제안은 원문·단위·지원 범위를 확인한 뒤 사용합니다. 검증 불일치나 필수 조건 누락을 찾으면 계산을 보류하고 다시 묻습니다.')
    with current_tab:
        report=status(state)
        st.dataframe([dict(항목=k,상태=str(v)) for k,v in report.items()],hide_index=True,width='stretch',height=300,row_height=26)
        st.caption('식별값은 재현 입력·계산 기록의 지문이며 정확성 인증이 아닙니다. AI 제안 통과 건수도 최종 채택 건수와 다를 수 있습니다. 충돌하면 로컬 확인값을 우선합니다.')
    with limits:
        st.markdown('**차단하는 경로** · AI 응답의 실행 코드·도구 호출, 미지원 입력, 원문·단위가 맞지 않는 제안, 검증에 불일치한 결과 표시.')
        st.markdown('**남는 불확실성** · 의도 해석·분야 선택의 오류, 자료의 정확성·최신성, 계수·대용값·모델의 한계. 같은 기록의 재현과 실제 정책효과의 정확성은 다릅니다.')
        st.markdown('**확률 모형** · 농도 예측 범위는 실제 미래의 불확실성을 표현합니다. 목표 90% 범위가 특정 날짜의 고농도 확률 90%를 뜻하지 않습니다.')
        st.caption('AI 해석을 사용하면 질문과 일부 이전 조건이 설정한 AI 서비스로 전송됩니다. 설정의 API 키는 인증에 쓰며 대화·계산 기록의 저장 대상이 아닙니다. 서비스 제공자의 보관 정책은 별도입니다.')
        st.warning('“환각이 전혀 없다”는 보장은 하지 않습니다. 검증한 입력·계산·표시의 경계를 명시하고, 확인하지 못한 내용은 근거가 있는 결과와 구분합니다.')
