"""Surface the two independent facts: registry presence and emission readiness."""
import streamlit as st
from .evidence_notes import caption
from clicomap.planning.policy_readiness import readiness_message


def render(reports, year, pollutant, context=None):
    if context and context.get('error'):
        caption('사업장 자료 검증 실패 · 배출자료만으로 판단하며 대상 부재를 추정하지 않습니다.')
    for report in reports:
        record = report['registry']
        if record:
            caption(f'사업장 자료 · {record["factory_as_of"]} 기준 확인된 등록공장 {record["factory_records"]:,}건 '
                f'(산업단지 입주 {record["inside_complex_factory_records"]:,}건). '
                '등록 여부는 이 정책의 대상·효율·물질별 배출량과 별도입니다.')
        message = readiness_message(report, year, pollutant)
        if report['status'] in ('absent', 'zero_emissions'):
            st.info(message)
        elif report['status'] in ('missing', 'invalid', 'conflict'):
            st.warning(message)
        else:
            caption(message)
