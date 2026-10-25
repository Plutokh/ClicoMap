"""Read reviewed government activity reports as context, never model inputs."""
from copy import deepcopy
from datetime import date,datetime
from pathlib import Path
import json
import re
from urllib.parse import urlsplit

from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.utils.file_revision import file_revision
from .policy_history_busan import load_busan_context,FOLDER as BUSAN_FOLDER

FOLDER=Path('data/policy_history/2026-10-25')
EVENT='airkorea_1026'
FIELDS=('industrial_mandatory_reported','industrial_other_reported','construction_mandatory_reported',
        'construction_other_reported','cleaning_vehicle_count_reported','cleaning_km_reported')
SOURCE_IDS={'me_1721070_html','me_1721070_pdf','me_1721730_html','me_1721730_pdf'}
REGION_PREFIXES={'서울':'11','인천':'28','경기':'41','강원(영서)':None,'세종':'36','충북':'43','충남':'44','광주':'29','전북':'45'}
STAGE='official_retrospective_activity_report_not_measured_effect'


def revisions(repository=REPOSITORY):
    root=Path(repository)/FOLDER
    files=[root/name for name in ('catalog.json','validation.json','source_manifest.json')]
    files+=sorted((root/'raw').glob('*'))
    files.append(Path(__file__))
    busan=Path(repository)/BUSAN_FOLDER
    files += [busan/name for name in ('catalog.json','validation.json','source_manifest.json')]
    files += sorted((busan/'raw').glob('*'))
    files.append(Path(__file__).with_name('policy_history_busan.py'))
    return tuple(file_revision(path) for path in files)


def _date(value):
    if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
        raise ValueError('집행 맥락의 날짜를 확인하세요.')
    return date.fromisoformat(value)


def _verify_table(report,validation):
    rows=report['rows'];prefixes=[];names=[];checks={}
    for row in rows:
        prefix=row['application_sido_prefix'];names.append(row['region_name'])
        if prefix is not None:
            if not isinstance(prefix,str) or not re.fullmatch(r'\d{2}',prefix):raise ValueError('집행보고의 지역 범위를 확인하세요.')
            prefixes.append(prefix)
        if set(row['values'])!=set(FIELDS):raise ValueError('집행보고 표의 열을 확인하세요.')
        if any(value is not None and (type(value) is not int or value<0) for value in row['values'].values()):
            raise ValueError('집행보고의 수치와 미확보 셀을 확인하세요.')
        if row['vehicle_grade5_mark_reported']!='○' or row['public_vehicle_rotation_mark_reported']!='○':
            raise ValueError('집행보고의 원문 시행 표시를 확인하세요.')
    if len(names)!=len(set(names)) or len(prefixes)!=len(set(prefixes)) or not rows:
        raise ValueError('집행보고에 중복된 지역이 있습니다.')
    if {row['region_name']:row['application_sido_prefix'] for row in rows}!=REGION_PREFIXES:
        raise ValueError('원문 지역과 앱의 시도 범위 매칭을 확인하세요.')
    if set(report['totals_reported'])!=set(FIELDS):raise ValueError('집행보고의 발표 합계를 확인하세요.')
    for field in FIELDS:
        total=report['totals_reported'][field]
        if type(total) is not int or total<0:raise ValueError('집행보고 합계는 비음수 정수여야 합니다.')
        values=[row['values'][field] for row in rows];known=sum(v for v in values if v is not None)
        checks[field]=dict(published_total=total,sum_nonmissing=known,missing_cells=sum(v is None for v in values),sum_minus_published=known-total)
    if checks!=validation['table_checks']:raise ValueError('원문 합계·행합·미확보 셀 검산이 검수 기록과 다릅니다.')


def load_context(region,event_id,repository=REPOSITORY):
    """Return a province report only for the explicitly selected 2025 case.

    Missing/corrupt archive errors are left to the caller to label as unavailable.
    Unmatched cases are distinct from evidence that no other action happened.
    """
    if event_id!=EVENT:return load_busan_context(region,event_id,repository)
    if not isinstance(region,str) or not re.fullmatch(r'\d{5}',region):raise ValueError('집행 맥락의 시군구를 확인하세요.')
    repository=Path(repository).resolve();root=repository/FOLDER
    catalog=json.loads((root/'catalog.json').read_text('utf-8'))
    validation=json.loads((root/'validation.json').read_text('utf-8'))
    manifest=json.loads((root/'source_manifest.json').read_text('utf-8'))
    if any(doc.get('version')!=1 for doc in (catalog,validation,manifest)):
        raise ValueError('집행 맥락 자료의 버전을 확인하세요.')
    for name in ('catalog.json','validation.json'):
        if digest(root/name)!=manifest['outputs'].get(name):raise ValueError('집행 맥락의 검수 문서가 변경되었습니다.')
    sources=manifest['sources']
    if len(sources)!=4 or {source['id'] for source in sources}!=SOURCE_IDS:
        raise ValueError('집행 맥락의 원문 목록을 확인하세요.')
    for source in sources:
        parsed=urlsplit(source['url'])
        if parsed.scheme!='https' or parsed.hostname not in ('www.me.go.kr','me.go.kr','mcee.go.kr','www.mcee.go.kr'):
            raise ValueError('공식 집행보고의 웹 출처를 확인하세요.')
        path=(repository/source['local_path']).resolve()
        if not path.is_relative_to((root/'raw').resolve()):raise ValueError('집행보고 원문 경로가 보관 범위를 벗어납니다.')
        if (not re.fullmatch(r'[a-f0-9]{64}',source['sha256']) or digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']):
            raise ValueError('집행보고 원문이 검수한 파일과 다릅니다.')
        _date(source['publication_date'])
    by_id={source['id']:source for source in sources}
    if (catalog['event_id']!=event_id or catalog['evidence_stage']!=STAGE or catalog['policy_effect_validated'] is not False or
        catalog['automatic_numeric_policy_input'] is not False or catalog['actual_implementation_intensity'] is not None or catalog['causal_policy_effect'] is not None):
        raise ValueError('집행보고와 실제 이행강도·정책 효과의 경계를 확인하세요.')
    event=_date(catalog['event_date']);prior=catalog['prior_action'];report=catalog['activity_report'];release=catalog['release']
    if (event!=date(2025,1,22) or _date(prior['date'])!=date(2025,1,21) or
        set(prior['application_sido_prefixes'])!={'11','28','41','44'} or len(prior['application_sido_prefixes'])!=4):
        raise ValueError('전일 조치의 날짜·4개시도 범위를 확인하세요.')
    if (prior['source_id']!='me_1721070_pdf' or prior['page']!=2 or
        by_id[prior['source_id']]['publication_date']!=prior['date']):raise ValueError('전일 조치의 보고 출처를 확인하세요.')
    if (_date(report['start'])!=date(2025,1,21) or _date(report['end'])!=event or
        report['source_id']!='me_1721730_pdf' or report['page']!=4 or
        report['publication_date']!=by_id[report['source_id']]['publication_date'] or _date(report['publication_date'])<=event):
        raise ValueError('추진실적의 사건기간과 사후 게시일을 확인하세요.')
    if (release['reported_end']!='2025-01-22T21:00:00+09:00' or release['source_id']!='me_1721730_pdf' or
        release['page']!=1 or release['publication_date']!=report['publication_date']):
        raise ValueError('종료 보고의 시점과 출처를 확인하세요.')
    datetime.fromisoformat(release['reported_end'])
    if validation['status']!='reviewed_with_source_conflicts' or validation['date_conflict']['source_id']!='me_1721730_pdf':
        raise ValueError('집행보고의 원문 충돌 기록을 확인하세요.')
    _verify_table(report,validation)
    row=next((row for row in report['rows'] if row['application_sido_prefix']==region[:2]),None)
    if row is None:return None
    action=deepcopy(prior) if region[:2] in prior['application_sido_prefixes'] else None
    return dict(event_id=event_id,event_date=catalog['event_date'],requested_region=region,
        evidence_stage=STAGE,scope_level='sido_context_for_sgg_question',region_name=row['region_name'],
        prior_action=action,prior_action_unavailable_note=None if action else '검수한 전일 조치는 이 지역에 연결되지 않습니다. 다른 조치가 없었다는 뜻이 아닙니다.',
        activity_report={key:deepcopy(value) for key,value in report.items() if key not in ('rows','totals_reported')}|{'row':deepcopy(row)},
        release=deepcopy(release),validation=deepcopy(validation),limitations=deepcopy(catalog['limitations']),
        actual_implementation_intensity=None,causal_policy_effect=None,automatic_numeric_policy_input=False,
        source_version=dict(catalog_sha256=digest(root/'catalog.json'),manifest_sha256=digest(root/'source_manifest.json'),
            validation_sha256=digest(root/'validation.json'),loader_sha256=code_digest(Path(__file__)),verified_sources=deepcopy(sources)))
