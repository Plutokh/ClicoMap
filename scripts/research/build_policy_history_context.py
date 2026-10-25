"""Freeze reviewed official activity reports without changing their conflicts.

Reads the four acquired documents; no network or model fitting. The transcribed
table was visually checked on page 4 of the January 23 reference PDF.
"""
from pathlib import Path
import argparse
import hashlib
import json

ROOT=Path(__file__).resolve().parents[2]
FOLDER=Path('data/policy_history/2026-10-25')
FIELDS=['industrial_mandatory_reported','industrial_other_reported','construction_mandatory_reported',
        'construction_other_reported','cleaning_vehicle_count_reported','cleaning_km_reported']
DOCUMENTS={
 'me_1721070.html':('9a48868bb26bde14cf127436062999c1168694527a0bab1171ef5255ae1ee85e','2025-01-21','1721070',None),
 'me_1721070.pdf':('073768f5ac0b6c65f1d0124877e512f8a3f02ee3949686a689141f1160a76060','2025-01-21','1721070','291516'),
 'me_1721730.html':('f943b1299f33563eb4817e14f74a642e6ac20c6fec53085ae6413ccbf31839c9','2025-01-23','1721730',None),
 'me_1721730.pdf':('17109adbcff6419f12dba2caa51c5a1c8df3ab10ae41204e2ca2bc84ba2b4696','2025-01-23','1721730','291704'),
}
TABLE=[
 ('서울','11',[43,49,1221,None,261,14449]),
 ('인천','28',[78,86,994,None,300,9000]),
 ('경기','41',[290,133,11534,81,408,14240]),
 ('강원(영서)',None,[11,168,611,168,9,41]),
 ('세종','36',[22,7,50,8,13,325]),
 ('충북','43',[28,5,646,37,45,373]),
 ('충남','44',[214,92,692,1782,43,1127]),
 ('광주','29',[13,51,376,67,25,314]),
 ('전북','45',[25,33,603,162,60,617]),
]
TOTALS=[724,622,16727,2305,1164,40486]


def encoded(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode('utf-8')


def write_once(path,body):
    if path.exists():
        if path.read_bytes()!=body:raise ValueError('기존 보관 파일과 다릅니다. 새 검수 없이 덮어쓰지 않습니다: '+str(path))
        return
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)


def build(staging,repository=ROOT):
    staging=Path(staging);repository=Path(repository);output=repository/FOLDER;sources=[]
    acquisitions=json.loads((staging/'fetch_manifest.json').read_text('utf-8'))
    acquisitions+=json.loads((staging/'pdf_fetch_manifest.json').read_text('utf-8'))
    for filename,(expected,published,board,file_id) in DOCUMENTS.items():
        body=(staging/filename).read_bytes()
        if hashlib.sha256(body).hexdigest()!=expected:raise ValueError('시각 검수한 원문 SHA와 다릅니다: '+filename)
        key=filename.replace('.','_')
        acquisition=next(item for item in acquisitions if item.get('sha256')==expected)
        source=dict(id=key,url='https://www.me.go.kr/home/web/newsRead.do?boardId='+board+'&boardMasterId=939&menuId=10607',
            local_path=(FOLDER/'raw'/filename).as_posix(),sha256=expected,bytes=len(body),publication_date=published,
            retrieved_at=acquisition['retrieved_at'],media_type='application/pdf' if file_id else 'text/html',
            review_note='공식 원문·게시일·보도시점·사건 범위를 대조. PDF 배포란과 표의 충돌은 validation에 보존.')
        if file_id:source.update(attachment_file_id=file_id,attachment_sequence=2)
        sources.append(source);write_once(repository/source['local_path'],body)
    rows=[dict(region_name=name,application_sido_prefix=prefix,values=dict(zip(FIELDS,values)),
               vehicle_grade5_mark_reported='○',public_vehicle_rotation_mark_reported='○') for name,prefix,values in TABLE]
    totals=dict(zip(FIELDS,TOTALS));checks={}
    for key,total in totals.items():
        values=[row['values'][key] for row in rows];known=sum(value for value in values if value is not None)
        checks[key]=dict(published_total=total,sum_nonmissing=known,missing_cells=sum(value is None for value in values),
                        sum_minus_published=known-total)
    validation=dict(version=1,status='reviewed_with_source_conflicts',table_checks=checks,
        date_conflict=dict(source_id='me_1721730_pdf',page=1,distribution_date_raw='2023.1.23.(목)',
            publication_and_release_header_date='2025-01-23',resolution='게시일·보도시점·사건 연도는2025로 대조하되 배포란의 원문 충돌을 보존. 원문 수정 없음.'),
        limitations=[
            '사업장 비의무 발표합622와 행합624가2개소 다릅니다. 발표합과 행합을 보존하고 이 합계를 자동 계산 입력으로 확정하지 않습니다.',
            '서울·인천 공사장 비의무의 –는 미확인입니다. 비결측 합이 발표합과 같아도 이 셀을0으로 바꾸지 않습니다.',
            '청소차 대수의 고유 차량·일별 중복·누적 집계 방식은 미확인입니다. 거리는 보고기간·시도 범위이며 구별·일별 VKT로 나누지 않습니다.',
            '○는 정부 표의 시행보고 표시입니다. 대상대수·준수율·실제 주행 감소·감축량이 아닙니다.',
            '기관 자체보고에 대한 원문 검수이며 제3자 현장 검증이나 정책 인과효과 검증이 아닙니다.'])
    catalog=dict(version=1,reviewed_on='2026-10-25',event_id='airkorea_1026',event_date='2025-01-22',
        evidence_stage='official_retrospective_activity_report_not_measured_effect',policy_effect_validated=False,
        prior_action=dict(date='2025-01-21',application_sido_prefixes=['11','28','41','44'],
            source_id='me_1721070_pdf',page=2,evidence_stage='government_reported_implementation',
            description='수도권·충남4개시도의 비상저감조치 시행 보고. 직전3일은 정책이 없던 비처리 대조기간이 아닙니다.',
            reported_scope='수도권·충남4개시도 합계. 시군구별·시도별 배분과 작성시각·완결 집계 여부 미확인.',
            reported_activities=dict(coal_generation_limited_units=2,construction_sites_hours_adjusted=7285,cleaning_vehicles=833)),
        release=dict(reported_end='2025-01-22T21:00:00+09:00',publication_date='2025-01-23',source_id='me_1721730_pdf',page=1),
        activity_report=dict(start='2025-01-21',end='2025-01-22',publication_date='2025-01-23',source_id='me_1721730_pdf',page=4,
            scope='표에 표시된1.21~22의 시도 수준 추진실적. 날짜×지역별 이행량과 고유/누적 집계 방식은 미확인.',
            classification_labels=['사업장 가동조정 의무*','사업장 가동조정 비의무','공사장 가동조정 의무*','공사장 가동조정 비의무','도로청소 대수','도로청소 운영거리(km)'],
            footnote_raw='* 자발적협약 체결 사업장 등',rows=rows,totals_reported=totals),
        limitations=[
            'Jan21 시행보고는 수도권·충남4개시도에만 연결합니다. 사후 총괄의9개시도 이틀간 표현을 모든 지역의 양일 시행으로 확대하지 않습니다.',
            '구 단위 질문에는 같은 시도 수준의 집행 맥락만 제공합니다. 해당 구의 실적·활동량·실제 이행강도를 뜻하지 않습니다.',
            '강원영서 경계는 앱의 도 전체 코드로 자동 매칭하지 않습니다. 부산·다른 연도 사례에 전용하지 않습니다.',
            '게시일Jan23은 새로운 조치 시행일이 아닙니다. Jan22 21시 종료는 사후 보고된 종료 시각입니다.',
            '관측·기상·모델 오차를 바꾸거나 배출감축·준수율·비용·건강편익으로 변환하지 않습니다.'],
        actual_implementation_intensity=None,causal_policy_effect=None,automatic_numeric_policy_input=False)
    catalog_body=encoded(catalog);validation_body=encoded(validation)
    manifest=dict(version=1,retrieved_on='2026-10-25',sources=sources,
        outputs={'catalog.json':hashlib.sha256(catalog_body).hexdigest(),'validation.json':hashlib.sha256(validation_body).hexdigest()},
        acquisition_note='me.go.kr에서공식mcee.go.kr로이동한응답을수집. 실제요청/최종URL상세기록은연구staging의fetch_manifest.json/pdf_fetch_manifest.json에보존. 원문과기존archive불변.')
    write_once(output/'catalog.json',catalog_body);write_once(output/'validation.json',validation_body)
    write_once(output/'source_manifest.json',encoded(manifest))
    readme='''# 실제 조치의 전후 맥락 자료

2026-10-25 검수. 환경부2025-01-21 공고와2025-01-23 사후 집행보고의 HTML/PDF를 보관했다. 원문은 기존 raw 제외 규칙에 따라 로컬에만 보존한다. source_manifest의 출처·SHA·첨부 파일번호로 확인한다. 생성기는 scripts/research/build_policy_history_context.py이며 네트워크 없이 검수한 원문만 읽는다.

Jan21 시행보고는 수도권·충남4개시도다. Jan22 공고의 직전 기간을 정책이 없던 대조군으로 해석하지 않는다. 시도별 표는1.21~22라고 표시된 정부 자체보고이며, 시군구·날짜별 실제 활동량이나 제3자 감축 검증이 아니다. 청소대수는 고유/누적 집계 방식이 미확인이고 운영거리를 구별·일별 VKT로 나누지 않는다. ○를 준수율로 읽지 않는다.

원문 충돌: 사업장 비의무 발표합622 vs행합624, 서울·인천 공사장 비의무의–2셀, PDF 배포란2023 vs게시/보도시점2025. 발표·재합산·누락을 validation에 보존하고 자동 수정·0대체·총합 계산 입력으로 확정하지 않는다. PDF4쪽 표와1쪽 날짜는 렌더링해 확인했다. 각주 및 의무*/비의무 분류는 원문을 보존하고 법적 의미를 추가하지 않는다.

실제 이행강도·주행 감소·정책 인과효과·감축질량·비용·건강은 미확보다. 이 자료는 기존 관측과 모델 값을 바꾸지 않는 집행 맥락이다. 부산2023-01-06 자료는 검색 후보만 있고 원문 미확보로 연결하지 않았다.
'''
    write_once(output/'README.md',readme.encode('utf-8'))
    return dict(output=str(output),sources=len(sources),regions=len(rows),validation_status=validation['status'],checks=checks)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--staging',type=Path,default=ROOT/'tmp/planning/question_case_context/staging')
    args=parser.parse_args();print(json.dumps(build(args.staging),ensure_ascii=False,indent=2))
