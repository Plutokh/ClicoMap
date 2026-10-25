"""Verified narrative context. Government field-inspection reports are not doses."""
from copy import deepcopy
from pathlib import Path
import json
import re
from urllib.parse import urlsplit,parse_qs
from .replay_predictions import digest,code_digest

FOLDER=Path('data/policy_history/2026-10-25-busan')
STAGE='official_narrative_implementation_and_plan_not_measured_effect'
SOURCES={
    'busan_1552493_rendered_html':('rendered_dom','body_reviewed'),
    'busan_1552493_visible_txt':('rendered_visible_text','body_reviewed'),
    'busan_1552493_hwp':('downloaded_attachment','bytes_archived_content_not_reviewed'),
}


def load_busan_context(region,event_id,repository):
    if event_id!='airkorea_755' or not isinstance(region,str) or not region.startswith('26'):return None
    if not re.fullmatch(r'\d{5}',region):raise ValueError('부산 맥락의 시군구를 확인하세요.')
    repository=Path(repository).resolve();root=repository/FOLDER
    catalog=json.loads((root/'catalog.json').read_text('utf-8'))
    validation=json.loads((root/'validation.json').read_text('utf-8'))
    manifest=json.loads((root/'source_manifest.json').read_text('utf-8'))
    if any(doc.get('version')!=1 for doc in (catalog,validation,manifest)):raise ValueError('부산 맥락 자료의 버전을 확인하세요.')
    for name in ('catalog.json','validation.json'):
        if digest(root/name)!=manifest['outputs'].get(name):raise ValueError('부산 맥락 검수 문서가 변경되었습니다.')
    sources=manifest['sources']
    if len(sources)!=3 or {source['id'] for source in sources}!=set(SOURCES):raise ValueError('부산 맥락 원문 목록을 확인하세요.')
    for source in sources:
        parsed=urlsplit(source['url']);kind,review=SOURCES[source['id']]
        if parsed.scheme!='https' or parsed.hostname!='www.busan.go.kr' or parsed.username or parsed.password:
            raise ValueError('부산시 공식 출처를 확인하세요.')
        expected_path='/comm/getFile' if kind=='downloaded_attachment' else '/nbtnewsBU/1552493'
        if parsed.path!=expected_path:raise ValueError('부산 보도자료의 문서 번호를 확인하세요.')
        if kind=='downloaded_attachment' and parse_qs(parsed.query)!={'srvcId':['BBSTY3'],'upperNo':['1552493'],'fileTy':['ATTACH'],'fileNo':['1']}:
            raise ValueError('부산 보도자료 첨부 번호를 확인하세요.')
        if (source['capture_kind']!=kind or source['content_review_status']!=review or source['publication_date']!='2023-01-06'):
            raise ValueError('부산 캡처·다운로드·내용 검수 범위를 확인하세요.')
        path=(repository/source['local_path']).resolve()
        if not path.is_relative_to((root/'raw').resolve()):raise ValueError('부산 원문 보관 경로를 확인하세요.')
        if (not re.fullmatch(r'[a-f0-9]{64}',source['sha256']) or digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']):
            raise ValueError('부산 원문이 검수한 바이트와 다릅니다.')
    if (catalog['event_id']!=event_id or catalog['event_date']!='2023-01-07' or catalog['context_kind']!='narrative' or
        catalog['evidence_stage']!=STAGE or catalog['application_sido_prefix']!='26' or catalog['region_name']!='부산' or
        catalog['automatic_numeric_policy_input'] is not False or catalog['policy_effect_validated'] is not False or
        catalog['actual_implementation_intensity'] is not None or catalog['causal_policy_effect'] is not None or
        catalog['activity_report'] is not None or catalog['release'] is not None):
        raise ValueError('부산 서술형 맥락의 사건·지역·정량 해석 범위를 확인하세요.')
    prior=catalog['prior_action'];report=catalog['narrative_report'];body_id='busan_1552493_rendered_html'
    if (prior['date']!='2023-01-06' or prior['application_sido_prefixes']!=['26'] or prior['source_id']!=body_id or
        prior['evidence_stage']!='government_reported_implementation' or report['source_id']!=body_id or
        report['publication_date']!='2023-01-06' or report['vehicle_restriction_on_event_day']!='not_operated_holiday'):
        raise ValueError('부산 전날 보고와 다음날 차량 예외의 날짜·출처를 확인하세요.')
    expected=[('2023-01-06','reported_field_inspection','소각시설','명지자원에너지센터'),
              ('2023-01-06','reported_field_inspection','도로 재비산먼지','부산항 인근 도로'),
              ('2023-01-07','planned','사업장·공사장','부산 전역'),
              ('2023-01-07','planned','도로 청소','부산 전역·학교 주변·공업단지 인근 도로')]
    if [tuple(row[key] for key in ('date','status','subject','location')) for row in report['activities']]!=expected:
        raise ValueError('부산 시행보고·현장점검과 향후 계획을 구분하세요.')
    if (validation['status']!='reviewed_narrative_no_quantified_activity' or validation['body_reviewed'] is not True or
        validation['attachment_content_reviewed'] is not False or validation['numeric_activity_available'] is not False):
        raise ValueError('부산 본문 검수와 미확보 정량자료의 경계를 확인하세요.')
    return deepcopy(catalog)|dict(requested_region=region,scope_level='sido_context_for_sgg_question',
        prior_action_unavailable_note=None,validation=deepcopy(validation),source_version=dict(
            catalog_sha256=digest(root/'catalog.json'),validation_sha256=digest(root/'validation.json'),
            manifest_sha256=digest(root/'source_manifest.json'),loader_sha256=code_digest(Path(__file__)),verified_sources=deepcopy(sources)))
