"""Shared frozen coverage and historical appendix for new cohort records only."""
from html import escape
from clicomap.planning.question_requirements import STATUS


def summary_lines(record):
    cohorts=record['result']['cohorts'];basis=[]
    if any(c.get('activity_reference_provenance') for c in cohorts):
        basis.append('기준 VKT는2025년 시도 측정치 요약에 별도 대수·기간을 적용한 대용 계산입니다. 2024년까지의 가중 추정치와 방법이 다르며 원문 연간 총량·연식별 현장 관측이 아닙니다.')
    if any(c.get('speed_profile_provenance') for c in cohorts):
        basis.append('TOPIS 공개 시간대 속도를 조건부 전용했습니다. 실제 차량군 속도·VKT 분포가 아니며 가중치·기간 전용 가정을 보고서에 보존했습니다.')
    if any(c.get('road_observation_provenance') for c in cohorts):
        basis.append('도로 관측 기반 조건부 환산입니다. 선택 지점·방향·시간구간만 평가하며, 연료·연식별 실제 VKT나 시군구 전체 배출량이 아닙니다.')
    if not basis:basis.append('기준·정책 주행거리와 속도는 입력한 근거·가정에 따른 값입니다. 차량군 현장 실측 여부는 입력 원장과 별도로 확인해야 합니다.')
    return basis+[r['label']+' · '+STATUS[r['status']]+': '+r['finding']+' '+r['boundary'] for r in record['answer_scope']['items']]


def fragment(record):
    if 'answer_scope' not in record:return ''
    from .question_requirements import fragment as coverage
    body=coverage(record['answer_scope'])
    if record.get('historical_context') is not None:
        from .question_history import fragment as history_fragment
        match=all(record['answer_scope']['history_scope_match'].values())
        note='차량군 계산과 관측 조회의 지역·기간이 일치합니다.' if match else '차량군 계산과 관측 조회의 지역 또는 기간이 다릅니다. 별도 참고 맥락입니다.'
        body+='<details><summary>선택한 과거 관측·시계열 원장</summary><p>'+escape(note+' 정책 인과효과 검증이 아닙니다.')+'</p>'+history_fragment(record['historical_context'])+'</details>'
    return body


def csv_columns():
    return ['행유형','요청항목','현재상태','확인내용','적용범위','더필요한자료','관측기록해시']


def csv_rows(record):
    return [['답변 범위',row['label'],STATUS[row['status']],row['finding'],row['boundary'],
        '; '.join(row['required_evidence']),record['answer_scope']['history_content_hash'] or ''] for row in record['answer_scope']['items']]
