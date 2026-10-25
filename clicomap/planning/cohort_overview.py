"""Frozen concise presentation v1; no new numerical or causal model."""
from copy import deepcopy
from datetime import date,timedelta
import math,re
from .documents import fingerprint
from .question_requirements import validate_targets

CODE=('clicomap/planning/cohort_overview.py','clicomap/reporting/cohort_overview.py')
SHORT=dict(observations='과거 관측',emissions='배출 감축량',ambient_pm25='정책 대기 PM2.5',
    public_cost='비용',health='건강편익',investment='투자성')


def validate_source(source):
    if (not isinstance(source,dict) or type(source.get('version')) is not int or source.get('version')!=1 or
        not isinstance(source.get('code_sha256'),dict) or set(source['code_sha256'])!=set(CODE) or
        any(not isinstance(v,str) or not re.fullmatch('[a-f0-9]{64}',v) for v in source['code_sha256'].values())):
        raise ValueError('차량군 짧은 답변의 작성 근거를 확인하세요.')


def _observation(history,match):
    if history is None:return '과거 관측: 아직 연결한 조회가 없습니다.'
    w=history['windows'][0];value=w['observed_full_mean'];partial=False
    if value is None:value=w['observed_partial_mean'];partial=True
    mean='평균 미산출' if value is None else ('유효일 부분평균 ' if partial else '전기간 평균 ')+f'{value:,.4f} µg/m³'
    relation='지역·기간 일치' if all(match.values()) else '별도 참고: '+history['request']['region_name']+' '+w['start']+'~'+w['end']
    return f"과거 관측: {w['valid_days']}/{w['expected_days']}일, {mean} ({relation}; 도시대기 배경)."


def _basis(result,context):
    cohorts=result['cohorts'];notes=[]
    def prefix(key):
        n=sum(bool(c.get(key)) for c in cohorts)
        return '' if len(cohorts)==1 else f'{n}/{len(cohorts)}개 차량군: '
    if any(c.get('activity_reference_provenance') for c in cohorts):
        notes.append(prefix('activity_reference_provenance')+'2025년 시도 측정치 요약을 전용한 주행 대용값입니다. 2024년까지와 산출방식이 다르고 연간 총량·연식별 현장 관측이 아닙니다.')
    elif context.get('proxy'):
        notes.append('시도 평균 주행거리의 차량군 전용 대용값이며 해당 지역·연식의 현장 VKT가 아닙니다.')
    if any(c.get('road_observation_provenance') for c in cohorts):
        notes.append(prefix('road_observation_provenance')+'선택 지점·방향·시간의 도로 관측을 조건부 환산했습니다. 차량군 실측 VKT·시군구 전체 총량이 아닙니다.')
    if any(c.get('speed_profile_provenance') for c in cohorts):
        notes.append(prefix('speed_profile_provenance')+'TOPIS 시간대 속도를 가중치·기간 가정으로 전용했으며 실제 차량군 속도 분포는 미확보입니다.')
    if notes and len(cohorts)>1 and any(not any(c.get(k) for k in ('activity_reference_provenance','road_observation_provenance','speed_profile_provenance')) for c in cohorts):
        notes.append('그 밖의 차량군 주행·속도는 입력 근거·가정을 따릅니다.')
    if not notes:notes.append('주행·속도는 입력한 근거·가정에 따른 값이며 차량군 현장 실측 여부는 별도 확인이 필요합니다.')
    return ' '.join(notes)


def build(result,context,scope,history=None):
    targets=validate_targets(scope['requested_targets'])
    if scope.get('version')!=1 or scope.get('mode')!='vehicle_cohort_scenario' or [r['target'] for r in scope['items']]!=targets:
        raise ValueError('짧은 답변과 차량군 질문 범위를 확인하세요.')
    if scope['history_content_hash']!=(None if history is None else history['content_hash']):
        raise ValueError('짧은 답변의 관측 원장과 상세 근거가 다릅니다.')
    rows={r['target']:r for r in scope['items']};request=scope['request_scope']
    first=date.fromisoformat(request['start']);last=first+timedelta(days=request['days']-1)
    paragraphs=[f"{first}~{last} · {request['days']}일 · 열간 배기관 조건부 계산. "+_basis(result,context)]
    if 'emissions' in rows:
        if rows['emissions']['status']!='conditional':raise ValueError('차량군 배출 답변 상태가 다릅니다.')
        values=[]
        for p in ('NOx','PM2.5'):
            v=result['totals'][p]['reduction_kg']
            if type(v) not in (int,float) or not math.isfinite(v):raise ValueError('짧은 답변의 배출 변화는 유한한 수여야 합니다.')
            values.append(f'{p} {abs(v):,.6g} kg '+('감축' if v>0 else '증가' if v<0 else '변화 없음'))
        paragraphs.append('정책의 배출 감축량: '+', '.join(values)+'.')
    if 'observations' in rows:
        paragraphs.append(_observation(history,scope['history_scope_match']))
    missing=[SHORT[k] for k in targets if k!='observations' and rows[k]['status']=='missing']
    if missing:paragraphs.append('미산출: '+'·'.join(missing)+'. 같은 정책·기간의 추가 근거가 필요하며 미확보를0으로 계산하지 않습니다.')
    paragraphs.append('관측 차이와 조건부 배출량은 정책 인과효과·건강 검증이 아닙니다. 상세 근거에서 적용 범위를 확인하세요.')
    return dict(version=1,paragraphs=paragraphs,scope_hash=fingerprint(scope),
        requested_statuses=[dict(target=k,status=rows[k]['status']) for k in targets],
        history_hash=scope['history_content_hash'],request_scope=deepcopy(request))


def preflight_lines(scope):
    """Brief guidance; every original item remains in the expandable detail."""
    lines=[];missing=[]
    for r in scope['items']:
        if r['status']=='needs_inputs':lines.append(SHORT[r['target']]+': '+r['finding'])
        elif r['target']=='observations':lines.append('과거 관측: '+r['finding']+' '+r['boundary'])
        elif r['status']=='missing':missing.append(SHORT[r['target']])
    if missing:lines.append('현재 경로에서 미산출: '+'·'.join(missing)+'. 필요한 추가 자료는 상세 안내에서 확인하세요.')
    return lines
