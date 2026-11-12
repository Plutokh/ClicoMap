"""Explain actual boundary checks, without treating them as semantic proof."""
from collections import Counter

MODEL_LABELS = {
    'forecast':'기존 중심 예측 + Timestral 결합 범위 · 과거 재현',
    'forecast_review':'동결 예측과 실제 관측의 학습 밖 비교',
    'comparison':'정책 후보의 배출·비용 계산',
    'portfolio':'다물질 정책 조합 최적화',
    'indoor':'실내 농도 질량수지 계산',
    'voc':'VOC 공개 근거·제품 전환 계산',
    'shore':'육상전력 공개 기록 계산',
    'regional_iam':'지역 대기·건강 공개 사례 및 연결 검토',
    'industry_reference':'공개 방지시설 설치 기록과 가동조건별 감축 환산',
    'incinerator_reference':'소각시설의 공표 관측과 월별 비용 집계',
}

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
    model='계산 전';input_id='없음';record_id='없음'
    if result:
        from .conversation_models import validate_result
        try:validate_result(result)
        except (ValueError,TypeError,KeyError,OSError,OverflowError):
            verification='결과 재현 확인 실패 · 사용 보류';model='검증 보류'
        else:
            from clicomap.planning.documents import fingerprint
            verification='현재 기록의 재현 검사 통과'
            model=result['document']['model'] if result['kind']=='pathway' else MODEL_LABELS.get(result['kind'],'분야별 계산 기록')
            if result['kind']=='forecast_review':model=f"동결 예측{len({x['model'] for x in result['document']['scores']})}종과 실제 관측의 학습 밖 비교"
            input_id=fingerprint(result['adapter_request'])[:16]
            record_id=result['seal'][:16]
    return dict(해석방식=labels.get(mode,'처리 기록 확인 필요'),
                AI제안검증통과=counts['accepted'],AI제안거절=counts['rejected'],AI제안미적용=counts['ignored'],
                로컬해석과충돌=len(extraction.get('conflicts',[])),
                조건확인='재확인 중' if state.get('clarification') or state.get('pending_recheck') else '현재 대화의 확인 대기 없음',
                결과검증=verification,수치계산모델=model,재현입력식별=input_id,계산기록식별=record_id)
