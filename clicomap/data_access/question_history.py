"""Read existing quality-scoped observations and verified retrospective model ledgers."""
from pathlib import Path
from copy import deepcopy
from datetime import date
import json
import re
from urllib.parse import urlsplit
import pandas as pd

from .paths import DataPaths, REPOSITORY
from .replay_predictions import digest, code_digest
from .v4_replay import revisions as model_revisions, load_window, ROOT as MODEL_ROOT
from clicomap.utils.file_revision import file_revision
from .policy_history_context import load_context,revisions as context_revisions
from .traffic_history import load_traffic,revisions as traffic_revisions
from .traffic_speed import load_speed,revisions as speed_revisions
from .traffic_clock import load_clock

CASE_FOLDER = Path('data/policy_history/2026-10-08')
CASE_CATALOG = Path('clicomap/data/static/emergency_events.json')
ANSWER_CODE = ('clicomap/planning/question_requirements.py','clicomap/reporting/question_requirements.py',
               'clicomap/reporting/assistant_report.py','clicomap/assistant/language.py','clicomap/reporting/question_context.py')
COMPARABILITY_CODE=('clicomap/planning/history_comparability.py','clicomap/reporting/history_comparability.py')


def answer_scope_source():
    return dict(contract_version=1,code_sha256={name:code_digest(REPOSITORY/name) for name in ANSWER_CODE})


def case_revisions(repository=REPOSITORY):
    repository=Path(repository)
    files=[repository/CASE_CATALOG,repository/CASE_FOLDER/'source_manifest.json']
    files+=sorted((repository/CASE_FOLDER/'raw').glob('*.html'))
    return tuple(file_revision(p) for p in files)


def load_policy_cases(region,repository=REPOSITORY):
    """Verify all three frozen announcements before offering a region-scoped case."""
    repository=Path(repository).resolve();catalog_path=repository/CASE_CATALOG
    manifest_path=repository/CASE_FOLDER/'source_manifest.json'
    catalog=json.loads(catalog_path.read_text('utf-8'));manifest=json.loads(manifest_path.read_text('utf-8'))
    if catalog.get('version')!=1 or not isinstance(catalog.get('events'),list):raise ValueError('공고 목록 형식을 확인하세요.')
    events=catalog['events'];sources=manifest['sources']
    if len({e['id'] for e in events})!=len(events) or len({s['id'] for s in sources})!=len(sources):raise ValueError('공고 또는 원본 출처 id가 중복되었습니다.')
    by_id={s['id']:s for s in sources};checks=[]
    for event in events:
        source=by_id.get(event['id'])
        if source is None or source['url']!=event['source_url'] or source['sha256']!=event['source_sha256']:
            raise ValueError('공고와 원본 출처 기록이 다릅니다.')
        parsed=urlsplit(source['url'])
        if parsed.scheme not in ('http','https') or not parsed.hostname:raise ValueError('공고의 웹 출처 주소를 확인하세요.')
        if not re.fullmatch(r'[a-f0-9]{64}',source['sha256']):raise ValueError('공고 원본 해시를 확인하세요.')
        raw=(repository/source['local_path']).resolve()
        if not raw.is_relative_to((repository/CASE_FOLDER/'raw').resolve()):raise ValueError('공고 원본 경로 범위를 확인하세요.')
        if digest(raw)!=source['sha256'] or raw.stat().st_size!=source['bytes']:raise ValueError('공고 원본이 검수 기록과 다릅니다.')
        if date.fromisoformat(event['date']).isoformat()!=event['date']:raise ValueError('공고 날짜를 확인하세요.')
        if (type(event['start_hour']) is not int or type(event['end_hour']) is not int or
            not 0<=event['start_hour']<event['end_hour']<=24):raise ValueError('공고 시간을 확인하세요.')
        if not event['sido_prefixes'] or any(not isinstance(p,str) or not re.fullmatch(r'\d{2}',p) for p in event['sido_prefixes']):
            raise ValueError('공고의 연결 가능한 지역 범위를 확인하세요.')
        checks.append(deepcopy(source))
    eligible=[deepcopy(e) for e in events if str(region)[:2] in e['sido_prefixes']]
    eligible.sort(key=lambda e:e['date'],reverse=True)
    return dict(events=eligible,coverage_note=catalog['coverage_note'],reviewed_on=catalog['reviewed_on'],
        catalog_sha256=digest(catalog_path),manifest_sha256=digest(manifest_path),
        retrieved_on=manifest['retrieved_on'],verified_sources=checks,
        evidence_stage='official_announcement_not_verified_execution',policy_effect_validated=False)


def revisions(paths=None):
    paths = paths or DataPaths.from_environment()
    files = [paths.processed/'pm25_sgg_daily.parquet', paths.processed/'weather_sgg_daily.parquet']
    files += [REPOSITORY/f'clicomap/{part}/question_history.py' for part in ('data_access','planning','reporting')]
    files += [REPOSITORY/name for name in ANSWER_CODE]
    files += [REPOSITORY/name for name in COMPARABILITY_CODE]
    return tuple(file_revision(p) for p in files) + model_revisions(paths.data_root) + case_revisions() + context_revisions() + traffic_revisions() + speed_revisions()


def load_history(region, paths=None, event_id=None, speed_link_id=None, bus_route_name=None, operator_id=None, ghcnh_reference=False):
    if type(ghcnh_reference) is not bool or ghcnh_reference and not event_id:
        raise ValueError('후속 지상 참고는 실제 공고를 선택한 뒤 명시적으로 요청하세요.')
    paths = paths or DataPaths.from_environment()
    obs_path, met_path = [paths.processed/name for name in ('pm25_sgg_daily.parquet','weather_sgg_daily.parquet')]
    observed = pd.read_parquet(obs_path, filters=[('sgg_code','==',region)])
    weather = pd.read_parquet(met_path, filters=[('sgg_code','==',region)]) if met_path.exists() else pd.DataFrame()
    source = dict(observations=dict(file=obs_path.name,sha256=digest(obs_path),
        description='AirKorea 확정 도시대기 시간자료: 일18시간 이상 측정소의 일평균을 시군구 내 등가 평균. 인구가중 노출 아님.'),
        weather=None if not met_path.exists() else dict(file=met_path.name,sha256=digest(met_path),
            description='보유 KST 일별 기상. 품질·24시간·비보간 조건 확인. 재분석은 당시 예보와 구분.'),
        code_sha256={str(p.relative_to(REPOSITORY)).replace('\\','/'):code_digest(p)
            for p in [REPOSITORY/f'clicomap/{part}/question_history.py' for part in ('data_access','planning','reporting')]+[REPOSITORY/name for name in ANSWER_CODE]})
    predictions = pd.DataFrame()
    source['model_status'] = '이 지역에 관측 기록이 없어 모델 대조를 준비하지 않았습니다.'
    if not observed.empty:
        try:
            predictions, meta = load_window(paths.data_root,[region],observed.date.min(),observed.date.max())
            source['model_status'] = '동결 v4 대조 원장의 출처·학습/보정 시점 확인. 당일 확정 기상을 포함한 회고 재현.'
            source['model'] = dict(version=meta['version'],selected_point=meta['selected_point'],
                evaluation_sha256=digest(MODEL_ROOT/'evaluation.json'),
                ledger_sha256=meta['outputs']['predictions.parquet']['sha256'],
                production_enabled=False,policy_effect_validated=False)
        except (OSError,ValueError,KeyError) as exc:
            source['model_status'] = '모델 대조 원장이 없거나 출처를 확인하지 못해 관측만 제공합니다: '+str(exc)
    result=dict(observed=observed,weather=weather,predictions=predictions,source=source)
    if bus_route_name is not None:
        from .bus_operations import load_operations
        bus=load_operations(region,bus_route_name)
        result['bus_operations_data']=bus
        source['bus_operations']=deepcopy(bus['source_version'])
    if operator_id is not None:
        from .operator_finance import load_reference
        finance=load_reference(operator_id)
        result['operator_finance_data']=finance
        source['operator_finance']=deepcopy(finance['source_version'])
    source['comparability']=dict(version=2,code_sha256={name:code_digest(REPOSITORY/name) for name in COMPARABILITY_CODE})
    if speed_link_id is not None:
        try:
            speed=load_speed(region,speed_link_id)
            if speed is not None:
                result['speed_data']=speed;source['traffic_speed']=deepcopy(speed['source_version'])
                source['traffic_speed_status']='선택 링크의 공개 시간대 속도를 연결했습니다. 공식 일평균·차량군 VKT·정책효과와 구분합니다.'
            else:source['traffic_speed_status']='이 지역의 같은 날짜 링크별 속도 원장은 미확보입니다. 다른 지역으로 대신 채우지 않습니다.'
        except (OSError,ValueError,TypeError,KeyError) as exc:
            source['traffic_speed_status']='속도 원본·검수 기록을 확인하지 못해 속도 비교는 미확보로 남겼습니다. 도시대기 관측 비교는 유지합니다.'
            source['traffic_speed_error']=type(exc).__name__+': '+str(exc)
    try:
        traffic=load_traffic(region)
        if traffic is not None:
            result['traffic_data']=traffic
            source['traffic_history']=deepcopy(traffic['source_version'])
            source['traffic_history_status']='검수한 서울 TOPIS 지점 통과량을 연결했습니다. 확보 월과 고정 지점 완결성을 따로 확인하며 차량군 VKT·정책 인과효과로 전용하지 않습니다.'
        else:source['traffic_history_status']='이 지역의 같은 날짜 교통 활동량 원장은 아직 연결하지 못했습니다. 미확보는 무통행이 아니며 시도 평균으로 대신 채우지 않습니다.'
    except (OSError,ValueError,TypeError,KeyError) as exc:
        source['traffic_history_status']='교통 원본·검수 기록을 확인하지 못해 활동량 비교는 미확보로 남겼습니다. 도시대기 관측 비교는 유지합니다.'
        source['traffic_history_error']=type(exc).__name__+': '+str(exc)
    if event_id is not None:
        cases=load_policy_cases(region)
        selected=next((e for e in cases['events'] if e['id']==event_id),None)
        if selected is None:raise ValueError('선택 지역에 연결한 검증 공고를 확인할 수 없습니다.')
        result['selected_case']=selected
        source['policy_case_catalog']={k:deepcopy(v) for k,v in cases.items() if k!='events'}
        try:
            context=load_context(region,event_id)
            if context is not None:
                result['policy_context']=context
                source['policy_context']=dict(evidence_stage=context['evidence_stage'],**deepcopy(context['source_version']))
                source['policy_context_status']=('공식 본문의 전일 현장점검 보고와 다음날 계획을 구분해 연결했습니다. 정량 집행량·구별 실제 이행강도·정책 인과효과는 미확보입니다.' if context.get('context_kind')=='narrative' else
                    '검수한 정부 집행보고를 시도 수준의 맥락으로 연결했습니다. 구별 실제 이행강도·정책 인과효과는 미확보입니다.')
            else:
                source['policy_context_status']='이 사례·지역의 인접일 조치·집행 맥락은 미확보입니다. 다른 조치가 없었다는 뜻이 아닙니다.'
        except (OSError,ValueError,TypeError,KeyError) as exc:
            source['policy_context_status']='집행 맥락 원문·검수 기록을 확인하지 못해 미확보로 남겼습니다. 기존 관측 조회는 유지합니다.'
            source['policy_context_error']=type(exc).__name__+': '+str(exc)
        first,last=selected.get('start_hour'),selected.get('end_hour')
        if not region.startswith('11'):
            source['traffic_clock_status']='선택 지역의 같은 시간대 교통 원장은 아직 연결하지 못했습니다. 서울 자료나 시도 평균으로 대신 채우지 않습니다.'
        elif type(first) is not int or type(last) is not int or not 0<=first<last<=24:
            source['traffic_clock_status']='이 공고의 같은 날짜 정시 시작·종료를 확인하지 못해 시간대 비교는 미확보입니다. 자정을 넘는 구간을 임의로 환산하지 않습니다.'
        elif 'traffic_data' not in result:
            source['traffic_clock_status']='기준 고정 지점의 전일 원장을 확인하지 못해 시간대 비교를 연결하지 않았습니다. 도시대기 관측 조회는 유지합니다.'
        else:
            try:
                clock=load_clock(region)
                if clock is not None:
                    result['traffic_clock_data']=clock;source['traffic_clock']=deepcopy(clock['source_version'])
                    source['traffic_clock_status']='같은 고정 지점의 원문 한 시간 셀을 공고 시각 범위로 대조했습니다. 실제 이행·주행감소·정책효과와 구분합니다.'
            except (OSError,ValueError,TypeError,KeyError) as exc:
                source['traffic_clock_status']='시간 셀 원문·검수 원장을 확인하지 못해 해당 시간대 비교는 미확보로 남겼습니다. 기존 도시대기·24시간 교통 조회는 유지합니다.'
                source['traffic_clock_error']=type(exc).__name__
        if type(first) is not int or type(last) is not int or not 0<=first<last<=24:
            source['pm_clock_status']='공고의 같은 날짜 정시 범위를 확인하지 못해 PM 시간대 비교는 미확보입니다. 기존 일평균 조회는 유지합니다.'
        else:
            try:
                from .pm_clock_catalog import load_current_pm_clock
                pm=load_current_pm_clock(region)
                base=next(s for s in pm['source_version']['verified_dependencies'] if s['id']=='base_pm_daily')
                if base['sha256']!=source['observations']['sha256']:raise ValueError('PM 시간 원장과 기존 일평균 버전이 다릅니다.')
                result['pm_clock_data']=pm;source['pm_clock']=deepcopy(pm['source_version'])
                source['pm_clock_status']='원문 종료시각을 검증한 도시대기 PM을 공고 시각 범위로 대조했습니다. 고정 측정소·자료 완결성은 기존 지역 일평균과 구분합니다.'
                if pm.get('history_status'):source['pm_history_status']=pm['history_status']
                if pm.get('catalog_status'):source['pm_catalog_status']=pm['catalog_status']
            except (OSError,ValueError,TypeError,KeyError) as exc:
                source['pm_clock_status']='PM 시간 원문·검수 기록을 확인하지 못해 같은 시각 PM 비교는 미확보로 남겼습니다. 기존 도시대기 일평균·교통 조회는 유지합니다.'
                source['pm_clock_error']=type(exc).__name__
        if type(first) is not int or type(last) is not int or not 0<=first<last<=24:
            source['weather_clock_status']='공고의 같은 날짜 정시 범위를 확인하지 못해 기상 시간대 비교는 미확보입니다. 기존 일별 기상은 유지합니다.'
        else:
            try:
                from .weather_clock import load_clock as load_weather_clock
                weather_clock=load_weather_clock(region)
                if source['weather'] is None or weather_clock['source_version']['base_weather_sha256']!=source['weather']['sha256']:
                    raise ValueError('같은 시각 기상 원장과 기존 일별 기상의 버전이 다릅니다.')
                result['weather_clock_data']=weather_clock;source['weather_clock']=deepcopy(weather_clock['source_version'])
                source['weather_clock_status']='같은 공고 시각의 재분석 기상 배경을 연결했습니다. 현장 관측·당시 예보·기상보정·정책효과와 구분합니다.'
            except (OSError,ValueError,TypeError,KeyError) as exc:
                source['weather_clock_status']='기상 시간 원본·검수 또는 기존 일별 기상과의 연결을 확인하지 못해 같은 시각 기상은 미확보로 남겼습니다. 기존 PM·일별 기상 조회는 유지합니다.'
                source['weather_clock_error']=type(exc).__name__
        try:
            from .surface_reference import load_reference
            surface=load_reference(region)
            if surface is None:
                source['surface_reference_status']='선택 지역에 검수한 지상 보관 보고의 참고 지점 연결이 없습니다. 다른 도시나 재분석으로 지상 관측을 채우지 않습니다.'
            else:
                result['surface_reference_data']=surface;source['surface_reference']=deepcopy(surface['source_version'])
                source['surface_reference_status']='서울·부산의 지상 보관 보고를 광역 참고 지점으로 연결했습니다. 보고 시각·품질·현재 장비정보·과거 유효성은 별도로 확인합니다.'
        except (OSError,ValueError,TypeError,KeyError) as exc:
            source['surface_reference_status']='지상 보관 보고·수집 영수증·검수 지문을 확인하지 못해 지상 참고는 미확보로 남겼습니다. 기존 관측 비교는 유지합니다.'
            source['surface_reference_error']=type(exc).__name__
        if ghcnh_reference:
            try:
                from .ghcnh_reference import load_reference as load_ghcnh
                successor=load_ghcnh(region)
                if successor is None:
                    source['ghcnh_reference_status']='선택 지역에는 검수한 GHCNh 후속 참고 지점이 없습니다. 다른 도시로 채우지 않습니다.'
                else:
                    result['ghcnh_reference_data']=successor;source['ghcnh_reference']=deepcopy(successor['source_version'])
                    source['ghcnh_reference_status']='별도로 선택한 GHCNh 원천223 참고입니다. 기본 ISD·재분석과 구분하고 계산표시·다른 품질·정시 외 보고를 평균에 섞지 않습니다.'
            except (OSError,ValueError,TypeError,KeyError) as exc:
                source['ghcnh_reference_status']='후속 지상 원문·수집 기록·검수 지문을 확인하지 못해 해당 참고는 미확보로 남겼습니다. 기존 관측 비교는 유지합니다.'
                source['ghcnh_reference_error']=type(exc).__name__
    return result
