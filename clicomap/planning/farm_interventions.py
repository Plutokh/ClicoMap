"""Discrete evidence contexts and gated constant-rate activity transfers."""
from copy import deepcopy
import math

VERSION = 'farm-intervention-v1'
SEASONS = {'spring':'봄', 'summer':'여름', 'autumn':'가을', 'winter':'겨울'}
KEYS = {'question','record_id','transfer','target_season','heads','hours',
        'flow_m3_h_head','context_note','confirmed'}


def _number(x, label, high, positive=False, integer=False):
    if x is None:
        return
    if type(x) not in (int,float) or not math.isfinite(x) or x<0 or x>high or (positive and x==0) or (integer and int(x)!=x):
        raise ValueError(label+'의 유한한 값·단위를 확인하세요.')


def _text(x, label, required=True):
    if not isinstance(x,str) or len(x)>4000 or (required and not x.strip()):
        raise ValueError(label+'의 설명을4,000자 이내로 입력하세요.')


def ventilation_case(data, flow):
    """Exact closed-bin lookup; gaps and extrapolation return no evidence."""
    _number(flow,'두당 환기량 m³/h/두',1e6)
    if flow is None:
        return None
    matches = [x for x in data['records']['cases'] if x['kind']=='ventilation_bin'
               and x['ventilation_range_m3_h_head'][0]<=flow<=x['ventilation_range_m3_h_head'][1]]
    if len(matches)>1:
        raise ValueError('실증 환기구간 중복')
    return deepcopy(matches[0]) if matches else None


def assess(data, request):
    if not isinstance(request,dict) or set(request)!=KEYS:
        raise ValueError('실증 조건 입력 항목을 확인하세요.')
    r = deepcopy(request)
    if r['confirmed'] is not True:
        raise ValueError('실증 조건·전용 가정·전체 공정 경계를 확인하세요.')
    if type(r['transfer']) is not bool:
        raise ValueError('활동량 전용 여부를 확인하세요.')
    _text(r['question'],'질문')
    _text(r['context_note'],'대상 조건·전용 근거',required=r['transfer'])
    if r['target_season'] not in (*SEASONS,None):
        raise ValueError('대상 계절을 확인하세요.')
    _number(r['heads'],'대상 두수',1e9,positive=True,integer=True)
    _number(r['hours'],'평균배출속도 전용 시간 h',8760,positive=True)
    _number(r['flow_m3_h_head'],'두당 환기량 m³/h/두',1e6)
    cases = [x for x in data['records']['cases'] if x['id']==r['record_id']]
    if len(cases)!=1:
        raise ValueError('검토할 실제 관측 조건을 선택하세요.')
    case = deepcopy(cases[0])
    if case['kind']=='daily' and r['flow_m3_h_head'] is not None:
        raise ValueError('일평균 사례는 단일 환기량으로 적합성을 검증하지 않습니다. 환기범위별 조회에서 입력하세요.')
    if not r['transfer'] and any(r[k] is not None for k in ('heads','hours','target_season','flow_m3_h_head')):
        raise ValueError('원문 조회만 할 때는 활동량 전용 입력을 비워 주세요.')
    issues = []
    if r['transfer']:
        if r['heads'] is None or r['hours'] is None:
            issues.append('전용할 두수와 시간이 모두 필요합니다. 연구의240두·14일을 대상에 자동 입력하지 않습니다.')
        if r['target_season'] is None:
            issues.append('대상 계절을 명시해야 합니다.')
        elif r['target_season'] != case['context']['season']:
            issues.append('선택한 관측과 대상 계절이 다릅니다. 봄·겨울 또는 다른 계절로 자동 전용하지 않습니다.')
        if case['kind']=='ventilation_bin':
            match = ventilation_case(data,r['flow_m3_h_head'])
            if match is None or match['id']!=case['id']:
                issues.append('대상 환기량이 선택한 가을 관측구간에 들지 않거나 미입력입니다. 공백·범위 밖·다른 구간을 보간하지 않습니다.')
    unit_hours = case['original_hours_per_unit']
    base = case['control_mean']/unit_hours
    treated = case['treatment_mean']/unit_hours
    supported = r['transfer'] and not issues
    factor = r['heads']*r['hours']/1000 if supported else None
    result = dict(control_reported_mean=case['control_mean'], treatment_reported_mean=case['treatment_mean'],
        original_unit=case['original_unit'], difference_original_unit=case['control_mean']-case['treatment_mean'],
        published_reduction_pct=case['published_reduction_pct'],
        ratio_of_displayed_means_reduction_pct=(1-case['treatment_mean']/case['control_mean'])*100,
        control_g_head_h=base, treatment_g_head_h=treated, difference_g_head_h=base-treated,
        transfer_state='not_requested' if not r['transfer'] else 'outside_support' if issues else 'conditional_proxy',
        control_transfer_kg=None if factor is None else base*factor,
        treatment_transfer_kg=None if factor is None else treated*factor,
        difference_transfer_kg=None if factor is None else (base-treated)*factor,
        causal_policy_reduction_kg=None, whole_chain_nh3_reduction_kg=None,
        actual_installation_paid_krw=None, actual_incremental_om_paid_krw=None,
        secondary_pm25_reduction_kg=None, health_benefit_krw=None, full_net_benefit_krw=None)
    return dict(schema=VERSION, request=r, result=result, issues=issues,
        selected_case=case, common_snapshot=deepcopy(data['records']['common']),
        context_comparison_snapshot=deepcopy(data['records']['cases']),
        source_snapshot=deepcopy(data['manifest']), data_versions=deepcopy(data['versions']),
        limitations=deepcopy(data['records']['limitations']),
        method='선택한5개 실증 조건의 관측 기술통계 조회입니다. 원문 평균의 차이와 비율을 계산하며 감소가 음수인 사례를 보존합니다. '
               '선택한 활동량 전용은 관측 평균배출속도×두수×시간의 비례 계산입니다. '
               '일반 계절·기상·질소반응을 예측하는 함수나 학습모델이 아니며 조건 사이를 보간하지 않습니다.')


def example_request(question='돈사 액비순환의 계절별 실제 암모니아 효과를 검토해줘'):
    return dict(question=question,record_id='summer-daily',transfer=False,target_season=None,
                heads=None,hours=None,flow_m3_h_head=None,context_note='',confirmed=True)
