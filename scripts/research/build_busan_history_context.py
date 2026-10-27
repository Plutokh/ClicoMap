"""Freeze the reviewed public Busan body; HWP bytes are archived, not interpreted.

Run as a module. No network, model fitting, or overwriting frozen evidence.
"""
from pathlib import Path
import argparse
import hashlib
import json
from .build_policy_history_context import encoded,write_once

ROOT=Path(__file__).resolve().parents[2]
FOLDER=Path('data/policy_history/2026-10-25-busan')
URL='https://www.busan.go.kr/nbtnewsBU/1552493'
DOCUMENTS={
    'busan_1552493.rendered.html':('3206bbc267ee0bd36ab3843a48acc0bbfd7abde7a0b641a86d39bd68de1f1c6a','rendered_dom','body_reviewed'),
    'busan_1552493.visible.txt':('a3d778838dc3998ecbf0028b42ec06cbbd8b60d149fe9f9f86a3f6f66b6d78e0','rendered_visible_text','body_reviewed'),
    'busan_1552493.hwp':('52c2d99961e0acd004ea0e0235bf3d91bc1b93c592fa248c975b1aceaf22a655','downloaded_attachment','bytes_archived_content_not_reviewed'),
}
STAGE='official_narrative_implementation_and_plan_not_measured_effect'


def build(staging,repository=ROOT):
    repository=Path(repository);output=repository/FOLDER;sources=[]
    for filename,(expected,kind,review) in DOCUMENTS.items():
        body=(Path(staging)/filename).read_bytes()
        if hashlib.sha256(body).hexdigest()!=expected:raise ValueError('확보·검수한 자료와 다릅니다: '+filename)
        source=dict(id=filename.replace('.','_'),url=URL,publication_date='2023-01-06',
            acquired_on='2026-10-25',local_path=(FOLDER/'raw'/filename).as_posix(),bytes=len(body),sha256=expected,
            capture_kind=kind,content_review_status=review,
            license='공공누리 제4유형: 출처표시+상업적 이용금지+변경금지')
        if kind=='downloaded_attachment':source['url']='https://www.busan.go.kr/comm/getFile?srvcId=BBSTY3&upperNo=1552493&fileTy=ATTACH&fileNo=1'
        write_once(repository/source['local_path'],body);sources.append(source)
    source_id='busan_1552493_rendered_html'
    activities=[
        dict(date='2023-01-06',status='reported_field_inspection',subject='소각시설',location='명지자원에너지센터',
            description='시가 소각시설의 배출 감축 현장을 확인했다고 보고했습니다.'),
        dict(date='2023-01-06',status='reported_field_inspection',subject='도로 재비산먼지',location='부산항 인근 도로',
            description='시가 도로 먼지 제거 현장을 확인했다고 보고했습니다.'),
        dict(date='2023-01-07',status='planned',subject='사업장·공사장',location='부산 전역',
            description='배출사업장과 공사장의 가동률·가동시간 조정 계획입니다.'),
        dict(date='2023-01-07',status='planned',subject='도로 청소',location='부산 전역·학교 주변·공업단지 인근 도로',
            description='분진 청소차 운행 확대와 도로 청소 확대 계획입니다.'),
    ]
    catalog=dict(version=1,reviewed_on='2026-10-25',event_id='airkorea_755',event_date='2023-01-07',
        context_kind='narrative',evidence_stage=STAGE,region_name='부산',application_sido_prefix='26',
        automatic_numeric_policy_input=False,policy_effect_validated=False,actual_implementation_intensity=None,causal_policy_effect=None,
        prior_action=dict(date='2023-01-06',application_sido_prefixes=['26'],source_id=source_id,source_locator='본문 제3문단',
            evidence_stage='government_reported_implementation',
            description='전날에도 비상저감조치가 시행되었고 시가 두 현장의 이행사항을 확인했다고 보고했습니다.'),
        narrative_report=dict(publication_date='2023-01-06',source_id=source_id,source_locator='부제 및 본문 제1~4문단',
            scope='부산시 전체의 전일 현장점검 보고와 다음날 조치 계획. 구별 활동량·노출 자료가 아닙니다.',
            vehicle_restriction_on_event_day='not_operated_holiday',activities=activities),
        activity_report=None,release=None,
        limitations=[
            '2023-01-06 현장 확인은 부산시의 서술형 보고입니다. 제3자 검증·감축량 측정·대상 전체의 이행 확인이 아닙니다.',
            '2023-01-07 사업장·공사장 조정과 청소 확대는 이 문서 작성 당시의 계획입니다. 다음날 실제 집행량으로 확정하지 않습니다.',
            '1월7일은 토요일이므로 이 문서도 5등급 차량 제한 미시행을 명시합니다. 이를 차량 규제 시행 효과로 해석하지 않습니다.',
            '명지자원에너지센터·부산항 주변 점검을 선택 구의 현장점검이나 노출 변화로 바꾸지 않습니다.',
            '청소 거리·차량 대수·가동 감소율·배출 감축량·준수율·설치비·운영비는 이 자료에서 확보하지 못했습니다. 미확보를0으로 채우지 않습니다.',
            '공고 전3일에도 조치가 있어 비처리 대조기간이 아닙니다. 관측 차이를 비용·건강편익·인과효과로 변환하지 않습니다.'])
    validation=dict(version=1,status='reviewed_narrative_no_quantified_activity',
        body_reviewed=True,attachment_content_reviewed=False,numeric_activity_available=False,
        capture_note='브라우저에 표시된 공식 본문과 게시일을 대조했습니다. HTML은 렌더링 DOM이며 서버 원응답 바이트와 구분합니다. HWP는 내려받은 원본 바이트만 보존했으며 내용 해석·검수는 하지 않았습니다.',
        limitations=['동일 본문의 DOM·표시 텍스트는 독립된 두 출처가 아닙니다. 자료 한 건의 재현용 캡처입니다.'])
    outputs={}
    for name,doc in [('catalog.json',catalog),('validation.json',validation)]:
        body=encoded(doc);write_once(output/name,body);outputs[name]=hashlib.sha256(body).hexdigest()
    manifest=dict(version=1,sources=sources,outputs=outputs)
    write_once(output/'source_manifest.json',encoded(manifest))
    write_once(output/'README.md',('''# 부산 2023년 연속 비상저감조치 맥락

2026-10-25 확보·검수. 부산시 보도자료 1552493(2023-01-06)의 공개 본문에서 전일 시행·현장확인 보고와 다음날 계획을 구분했다. 기존 2026-10-08 공고 및 2026-10-25 정부 정량보고 보관본은 변경하지 않았다.

raw는 로컬 보관이다. rendered.html은 브라우저 렌더링 DOM, visible.txt는 같은 페이지 표시 텍스트로 서버 원응답과 다르다. HWP는 실제 다운로드 바이트이며 내부 내용은 검수하지 않았다. 모델에 연결하는 사실의 근거는 공개 본문이다. 두 캡처와 HWP를 독립 출처 3건으로 세지 않는다. 원문 공공누리4유형 조건을 manifest에 기록했다. 재배포나 원문 변경은 하지 않는다.

부산26 지역의 airkorea_755를 명시 선택한 경우만 연결한다. 1월6일 현장점검 보고와 1월7일 계획·휴일 차량제한 미시행을 분리한다. 시 전체 자료를 해운대 등 구의 실제 집행량·노출로 배분하지 않는다. 정량 감축·이행강도·비용·건강은 미확보다. 생성: python -m scripts.research.build_busan_history_context --staging <확보 폴더>. 검수한 SHA와 같을 때만 보관하며 기존 파일을 덮어쓰지 않는다.
''').encode('utf-8'))
    return dict(output=str(output),sources=len(sources),status=validation['status'])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--staging',type=Path,default=ROOT/'tmp/planning/busan_policy_context/staging')
    print(json.dumps(build(parser.parse_args().staging),ensure_ascii=False,indent=2))
