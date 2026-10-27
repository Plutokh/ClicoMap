"""Vehicle-question coverage v1; separate from the frozen road-ratio contract."""
from copy import deepcopy
from datetime import date,timedelta
import math,re

from .question_requirements import TARGETS,NEEDED,validate_targets,history_answer_scope

CODE=('clicomap/planning/cohort_question.py','clicomap/reporting/cohort_question.py',
      'clicomap/reporting/vehicle_cohort_report.py','clicomap/planning/question_requirements.py',
      'clicomap/reporting/question_requirements.py','clicomap/data_access/cohort_question.py')


def validate_source(source):
    if (not isinstance(source,dict) or type(source.get('contract_version')) is not int or source.get('contract_version')!=1 or
        not isinstance(source.get('code_sha256'),dict) or set(source['code_sha256'])!=set(CODE) or
        any(not isinstance(v,str) or not re.fullmatch('[a-f0-9]{64}',v) for v in source['code_sha256'].values())):
        raise ValueError('차량군 질문의 답변 범위 작성 근거를 확인하세요.')


def _request(context):
    region=context.get('region');start=context.get('start');days=context.get('days')
    if (not isinstance(region,str) or not re.fullmatch(r'\d{5}',region) or not isinstance(start,str) or
        type(days) is not int or not 1<=days<=1830):raise ValueError('차량군 질문의 지역·시작일·평가 일수를 확인하세요.')
    first=date.fromisoformat(start)
    if first.isoformat()!=start or (first+timedelta(days=days-1)).year!=first.year:
        raise ValueError('차량군 질문의 달력 날짜와 평가연도를 확인하세요.')
    return dict(region=region,start=start,days=days)


def _item(key,status,finding,boundary,refs=()):
    needed=deepcopy(NEEDED[key])
    if key=='emissions':needed+=['동일 차량군의 냉간시동·비배기 배출과 적용 계수 범위, 현장 배출 검증']
    return dict(target=key,label=TARGETS[key],status=status,finding=finding,boundary=boundary,
        required_evidence=needed,evidence_refs=list(refs))


def _observations(history,request):
    if history is None:
        return _item('observations','missing','아직 연결한 과거 관측 조회가 없습니다.',
            '위의 과거 관측·시계열 비교에서 지역·기간을 확인하고 조회하세요. 주행거리 통계나 배출계수는 도시대기 관측을 대신하지 않습니다.')
    from .question_history import checked
    checked(history)
    row=deepcopy(history_answer_scope(history,['observations'])['items'][0])
    matches=all(history['request'].get(k)==request[k] for k in request)
    if not matches:row['status']='context_only'
    row['boundary']=('차량군 계산과 관측 조회의 지역·기간이 일치합니다. ' if matches else
        '차량군 계산과 관측 조회의 지역 또는 기간이 다릅니다. 별도 참고 맥락입니다. ')+(
        '도시대기 PM2.5 배경이며 해당 차량군의 배출·도로변 노출·정책 효과 검증이 아닙니다.')
    row['evidence_refs']=['historical_context.windows[0]','historical_context.source_snapshot',
        'historical_context.content_hash='+history['content_hash']]
    return row


def _missing(key):
    finding={
        'ambient_pm25':'정책으로 인한 대기 PM2.5 변화는 미산출입니다. 배기관 PM2.5 감축 kg은 대기농도 변화 µg/m³가 아닙니다.',
        'public_cost':'차량군 계산에 같은 사업의 설치비·준비비·운영비를 연결하지 않아 비용은 미산출입니다. 미확보는 0이 아닙니다.',
        'health':'정책 건강편익은 미산출입니다. 배출 감축량이나 과거 관측 차이를 건강 효과로 자동 환산하지 않습니다.',
        'investment':'투자수익·사회적 순편익·B/C는 미산출입니다. 차량군 배출량만으로 투자성을 판정하지 않습니다.',
    }[key]
    boundary={
        'ambient_pm25':'기상·외부유입·동시 정책을 고려한 검증된 배출→농도 반응이 필요합니다.',
        'public_cost':'공공 집행비·차량 소유자 비용·민간 손실·전체 사회적 비용과 가격연도·평가기간을 구분해야 합니다.',
        'health':'검증된 정책 노출 변화·지역 인구·기준 발생률·적용 가능한 역학 근거가 필요합니다.',
        'investment':'투자자 현금흐름과 사회적 비용·편익의 관점, 수명·할인율·기준 대안을 먼저 확인해야 합니다.',
    }[key]
    return _item(key,'missing',finding,boundary)


def _document(context,targets,items,history,mode):
    request=_request(context)
    return dict(version=1,mode=mode,requested_targets=validate_targets(targets),request_scope=request,items=items,
        history_content_hash=None if history is None else history['content_hash'],
        history_scope_match=None if history is None else {k:history['request'].get(k)==v for k,v in request.items()},
        note='선택한 질문 항목과 현재 차량군 계산·과거 관측의 근거 범위를 대조합니다. 신뢰도 점수·정책 인과효과 검증이나 추가 비용·건강 모형이 아닙니다.')


def preflight(context,targets,history=None):
    targets=validate_targets(targets)
    # Empty form dates are expected here; scope will be validated at calculation.
    request={k:context.get(k) for k in ('region','start','days')}
    items=[]
    for key in targets:
        if key=='observations':item=_observations(history,request)
        elif key=='emissions':
            labels=dict(region='지역',start='시행 시작일',days='평가 일수',count='차량군 대수',model='제작연월',policy_km='정책 주행거리',note='주행·정책 가정 근거')
            if context.get('basis')=='도로 관측자료로 조건부 환산':
                labels.pop('count');labels.pop('policy_km');labels['policy_total']='정책 총 VKT'
            elif not context.get('proxy'):labels['km']='기준 주행거리'
            missing=[label for field,label in labels.items() if context.get(field) is None or context.get(field)=='']
            finding='아직 확인할 입력: '+', '.join(missing) if missing else '입력 조건과 배출계수 지원 범위는 계산 단계에서 검증합니다. 아직 결과가 산출된 상태가 아닙니다.'
            item=_item(key,'needs_inputs',finding,'실제/대용 주행량·VKT 가중 속도·제작연월·기온·장치 근거를 확인한 뒤 열간 배기관만 조건부 계산합니다.')
        else:item=_missing(key)
        items.append(item)
    return dict(version=1,mode='vehicle_cohort_preflight',requested_targets=targets,request_scope=request,items=items,
        note='계산 전 입력 안내이며 자료 확보·계수 지원·정책효과 검증을 보증하지 않습니다.')


def answer_scope(result,context,targets,history=None):
    targets=validate_targets(targets);request=_request(context)
    if history is not None:
        from .question_history import checked
        checked(history)
    if (result.get('scope')!='hot_tailpipe_only' or result.get('status')!='conditional' or
        result.get('policy_effect_validated') is not False or result.get('ambient_pm25_change') is not None or
        result.get('health_benefit') is not None or result.get('inventory_year')!=int(request['start'][:4])):
        raise ValueError('차량군 결과의 조건부 배기관 계산 범위를 확인하세요.')
    items=[]
    for key in targets:
        if key=='observations':item=_observations(history,request)
        elif key=='emissions':
            values=[]
            for p in ('NOx','PM2.5'):
                metrics=result['totals'][p]
                if any(type(metrics.get(k)) not in (int,float) or not math.isfinite(metrics[k]) for k in ('reference_kg','policy_kg','reduction_kg')):
                    raise ValueError('차량군 배출 총량은 유한한 수여야 합니다.')
                values.append(f"{p}: 기준 {metrics['reference_kg']:,.6g} → 정책 {metrics['policy_kg']:,.6g} kg, 차이(기준−정책) {metrics['reduction_kg']:+,.6g} kg")
            item=_item(key,'conditional',' / '.join(values),
                '선택 차량군·평가기간의 열간 배기관 조건부 산출입니다. 음수 차이는 배출 증가입니다. 냉간·비배기·2차생성·실제 준수/우회와 시군구 전체 정책효과는 포함하지 않습니다.',
                ['result.totals.NOx','result.totals.PM2.5','result.cohorts','factors'])
        else:item=_missing(key)
        items.append(item)
    return _document(context,targets,items,history,'vehicle_cohort_scenario')
