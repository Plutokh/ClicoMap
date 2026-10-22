"""Capture policies whose mechanisms need a new model and evidence."""
from copy import deepcopy

POLICY_IDEAS = ['저배출구역', '혼잡통행료', '주차요금 조정', '대중교통 지원·증편',
                '화물차 시간제한', '재택근무', '도로청소', '사업장 가동 조정']
DETAIL_KEYS = {'name', 'objective', 'mechanism', 'target', 'schedule', 'exceptions', 'rebound', 'evidence'}


def proposal_document(text, details):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
        raise ValueError('추가 정책 설명을 1~4,000자로 입력해 주세요.')
    if not isinstance(details, dict) or details.keys() != DETAIL_KEYS or any(
            not isinstance(v, str) or len(v) > 2000 for v in details.values()):
        raise ValueError('정책 제안의 항목·길이를 확인해 주세요.')
    return dict(version=1, kind='policy_proposal', text=text, details=deepcopy(details),
        status='needs_model_and_evidence', calculable=False,
        required_evidence=[
            '지역·기간·대상과 기존 조치가 있는 기준 시나리오',
            '정책 수단이 실제 활동량·배출을 바꾸는 함수와 검증 근거',
            '차량군·시설별 기초 활동량·배출계수 및 정책 준수율',
            '면제·우회·대체 이동·반동효과와 대상 중복 여부',
            '같은 정책·기상 조건에 대응하는 검증된 일별 농도 변화',
            '지역 인구·단기 건강 발생률·적용 가능한 역학계수',
            '항목별 추가 공공·민간 비용 수량·단가·가격연도·출처'])
