"""Explain actual boundary checks, without treating them as semantic proof."""
from collections import Counter

WORKFLOW = [
    dict(단계='1 · 문장 해석',담당='LLM 또는 로컬 해석기',허용='지역·기간·예산 등 입력 후보와 원문 인용',차단='최종 효과·비용 숫자 생성, 도구·코드 실행'),
    dict(단계='2 · 입력 확인',담당='프로그램 검증기',허용='지원 항목·형식·원문·단위·범위·제약 대조',차단='근거 없는 후보·미확인 동의·모호한 조건의 계산 진행'),
    dict(단계='3 · 계산',담당='정책·예측 계산 모델',허용='확인한 입력과 버전이 정해진 자료로 산정',차단='LLM 문장을 계산식·실행 코드로 사용'),
    dict(단계='4 · 결과·보고서',담당='재현 검증기·정해진 표시 양식',허용='계산 기록과 다시 대조한 수치·요약·출처',차단='검증 불일치 결과의 표시·내보내기'),
]


def status(state):
    extraction=state.get('extraction') or {}
    mode=extraction.get('interpreter',state.get('interpreter','local'))
    if state.get('route')=='forecast':mode='local_forecast'
    labels={'compatible_llm':'AI 제안 + 로컬 검증','local_fallback':'AI 해석 실패 → 로컬 조건 검토',
            'local':'로컬 문장 해석','local_forecast':'로컬 날짜·지역 대조',
            'local_pathway':'로컬 실행계획 해석·조건 확인'}
    counts=Counter(p.get('status') for p in extraction.get('proposals',[]) if isinstance(p,dict))
    result=state.get('result')
    verification='아직 계산 결과 없음'
    if result:
        from .conversation_models import validate_result
        try:validate_result(result)
        except (ValueError,TypeError,KeyError,OSError,OverflowError):verification='결과 재현 확인 실패 · 사용 보류'
        else:verification='현재 기록의 재현 검사 통과'
    return dict(해석방식=labels.get(mode,'처리 기록 확인 필요'),
                AI제안검증통과=counts['accepted'],AI제안거절=counts['rejected'],AI제안미적용=counts['ignored'],
                로컬해석과충돌=len(extraction.get('conflicts',[])),
                조건확인='재확인 중' if state.get('clarification') or state.get('pending_recheck') else '현재 대화의 확인 대기 없음',
                결과검증=verification)
