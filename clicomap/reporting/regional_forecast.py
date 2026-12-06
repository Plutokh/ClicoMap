"""Version4: regional evidence and retrospective threshold decisions."""
import csv
from datetime import date, timedelta
from html import escape
import io
import json

import pandas as pd

from clicomap.data_access.regional_forecast import load, METHODS, REGIONS, supports, START, END
from clicomap.planning import forecast_input_clock as clock
from clicomap.planning import regional_forecast_focus as focus_contract
from clicomap.planning import forecast_decision as decision_contract
from clicomap.planning.forecast_funding_schedule import immediate_releases, planned_accounts, shared_releases, validate_releases
from clicomap.planning.forecast_operating_days import describe, validate_operating_days
from clicomap.planning.documents import fingerprint
from .forecast_replay_coverage import require_common_days
from .forecast_review_summary import focused, metric
from . import forecast_clock_accuracy

VERSION = 'question_forecast_review_v4'
RULE_LABELS = {'point': '점예측', 'upper': '상한', 'lower': '하한'}
AUDIT_MATCH = ('평가일과 이전 이틀의 실제 관측이 있는 지역·날짜를 기준으로 보관 예보를 짝지었습니다. '
               '누락은 제외하고 0이나 보간값을 넣지 않았습니다.')
RUNTIME_SCOPE = ('- 모델 추론 시간 · 모델과 입력을 준비한 뒤 CPU에서 예측을 실행한 시간을 따로 측정했습니다. '
                 '예보 1건과 24건 묶음의 중앙값을 사용합니다.\n'
                 '- 전체 사용자 응답 시간 · 자료 조회, 입력 처리, 모델 로딩, 결과 검증·화면 표시까지 포함하는 시간입니다. '
                 '전체 구간을 측정한 기록은 현재 제공하지 않습니다.')
LIMITS = [
    '6지역은 산업·항만·발전 정책 맥락으로 선택한 사례이며 전국 대표 표본이 아닙니다. 서울 연구와 회귀 파라미터를 공유하지 않습니다.',
    '학습은2024-06-30까지, 범위 보정은2024년 하반기입니다. 이미 살펴본2025년·2026년1~4월의 후향 평가이며 블라인드 검증이 아닙니다. Timestral 사전학습 중복은 미확인입니다.',
    '자료 시점은 달력 제약 가정입니다. 당시 공개 시각·실시간 사용 가능 여부를 확인하지 못했습니다. 명시하지 않으면 전날까지의 관측을 사용합니다.',
    '2018~2025년은 최종 시간자료 기반 지역 일평균,2026년1~4월은 검토한 국내 공개본입니다. 후자의 최종 확정·시간별 완결성을 새로 입증하지 않았습니다.',
    '동일한 관측T·T−1·T−2가 있는 날짜만 비교하며 결측을0이나 인근 지역으로 채우지 않습니다. 매 평가일 이전 관측이 갱신되는 순차 예측입니다.',
    '기존 기상 선택은 전날 자료 기준의 저장 중심·잔차 범위를 재사용합니다. 다른4방법은 지역·방법·간격별2024년 하반기CQR입니다. 같은 구간 모형이라고 표시하지 않습니다.',
    '경보는 예측값이 질문의 임계조건을 만족했는지 되짚는 규칙입니다. 상한·하한은 초과확률이 아닙니다. 공식 발령·실제 정책 시행·건강편익을 재현한 것이 아닙니다.',
    '경보 미탐·오탐은 전체 평가 관측에서 계산합니다. 급상승일 미탐은 실제 이전 관측을 채점에만 사용하며 지연된 입력에 몰래 포함하지 않습니다.',
    '계산시간은 별도24질의·CPU6스레드·준비된 모델/입력 기준입니다. 로딩·자료 검증·특징 생성·보정·LLM·화면은 제외하며 실제 사용자 대기시간이나 원화 비용이 아닙니다.',
    '단일 날짜·적은 사건의 점수로 일반 성능을 단정하지 않습니다. 같은 날짜의 여러 지역은 독립 사건이 아니며 명목90% 범위의 조건부 포함률도 보장하지 않습니다.',
    '새 모델을 운영 기본값으로 승격하지 않았습니다. 예측의 정확도와 정책의 인과적 농도 감축·건강효과 검증은 별개입니다.',
]


def evaluation_conditions(document):
    """Describe the validated evaluation basis ahead of the method names."""
    setting = document['input_clock']
    clock_scope = '전날·이틀 전 관측 마감 비교' if 'clock_accuracy' in document else clock.label(setting)
    scope = [document['region_name'], f"{document['start']}~{document['end']}", clock_scope]
    if document['display_intent'] in ('decision', 'tradeoff'):
        event = document['decision']
        scope.append(f"PM2.5 {decision_contract.label(event)} · {RULE_LABELS[event['rule']]} 기준")
    else:
        scope.append(f"PM2.5 · {focus_contract.label(document['focus'])}")
    scope.append(f"공통 관측 {document['pairs']:,}지역·일")
    return '적용 조건 · ' + ' · '.join(scope)


def audit_details(document):
    """Link the exact judged sample and rule to the existing export fields."""
    d = document
    lineage = d['lineage']
    event = d['decision']
    if d['missing_pairs']:
        coverage = ('보관된 예보 방법은 같은 날짜로 채점했습니다. 제외된 날의 방법별 예보는 '
                    '이 자료에 없어, 그 날을 포함했을 때의 순위는 재현할 수 없습니다.')
    else:
        coverage = ('보관된 예보 방법은 같은 날짜로 채점했습니다. 이 기간에는 제외한 날이 없어 '
                    '누락 제외로 인한 순위 차이는 없습니다.')
    return [
        AUDIT_MATCH + f" {d['region_name']}의 요청 기간에 유효 {d['pairs']:,}지역·일, 제외 {d['missing_pairs']:,}지역·일입니다.",
        coverage,
        f"현재 채점 기준은 {focus_contract.label(d['focus'])}이고 경보 조건은 "
        f"PM2.5 {decision_contract.label(event)} · {RULE_LABELS[event['rule']]}입니다. "
        "이전 기준의 변경 여부는 비교할 이전 기록이 있어야 확인할 수 있습니다.",
        f"모델 적합 마감은 {lineage['local_fitting_end']}, 구간 보정 마감은 {lineage['calibration_end']}입니다. "
        "평가 관측으로 다시 적합하지 않았습니다.",
        "결과 표 CSV에 날짜별 관측·예측·입력 마감일과 지역별 학습 기준값이 있습니다. "
        "계산 조건 JSON에는 채점 조건과 관측(pm-daily.parquet), 원시 예측(raw-quantiles.parquet), "
        "구간 보정(calibration.json), 평가 쌍(paired-forecasts.parquet)의 확인값(SHA-256)이 있습니다.",
    ]


def model_tradeoffs(document):
    """Join validated scores and timing measurements at the requested horizon."""
    horizon = document['input_clock']['horizon']
    rule = document['decision']['rule']
    timings = {row['model']: row['single_median_ms'] for row in document['cost']['records']
               if row['horizon'] == horizon}
    alerts = {row['model']: row for row in document['alerts']
              if row['horizon'] == horizon and row['rule'] == rule}
    rows = []
    for score in document['focus_scores']:
        model = score['model']
        alert = alerts[model]
        rows.append(dict(model=model, horizon=horizon, n=score['n'], mae=score['mae'],
                         coverage=score['coverage'], hits=score['hits'], width=score['width'],
                         interval_score=score['interval_score'], events=alert['events'],
                         misses=alert['fn'], false_alarms=alert['fp'], onset_events=alert['onset_n'],
                         onset_misses=alert['onset_misses'], single_median_ms=timings.get(model)))
    return rows


def _tradeoff_summary(document, criterion):
    rows = document['tradeoffs']
    scope = f"{document['region_name']} {document['start']}–{document['end']} · {clock.label(document['input_clock'])}"
    parts = [scope]
    metrics = []
    objectives = [
        ('mae', '최저 평균절대오차', 'µg/m³', focus_contract.label(criterion)),
        ('interval_score', '최저 구간점수', 'µg/m³', '범위 폭과 벗어난 정도를 함께 반영'),
        ('single_median_ms', '최단 1건 추론시간', 'ms', document['cost']['scope']),
    ]
    for key, label, unit, basis in objectives:
        values = [row[key] for row in rows if row[key] is not None]
        best = min(values, default=None)
        methods = ', '.join(METHODS[row['model']] for row in rows if best is not None and row[key] == best)
        metrics.append(metric(label, best, unit, f'{methods} · {basis}' if methods else basis))
        if best is not None:
            amount = f'{best:.3g}' if key == 'single_median_ms' else f'{best:.2f}'
            parts.append(f'{label} {amount}{unit} ({methods})')
    if not rows[0]['n']:
        parts.append('질문 조건에 해당하는 관측이 없어 오차와 구간점수를 산출할 수 없습니다.')
    parts.append('모델·자료 시점 탭에서 범위 포함·폭과 경보 미탐·오탐도 같은 자료 시점으로 비교할 수 있습니다.')
    return '\n\n'.join(parts), metrics




REPLAY_NOTICE = '사용자가 정한 비용으로 보관 예측을 재현한 가상 일정입니다. 공식 발령 기록과 정책의 농도·건강 효과는 별도 근거가 필요합니다.'


def _replay_action_inputs(request,event):
    if 'actions' not in request:
        return [dict(label='하루 운영비',value=request['daily_cost_krw'],unit='원',
                     basis='매 대응일에 적용하는 비용 가정',source='질문 조건')]
    inputs=[dict(label='조치 구성',value=decision_contract.ALLOCATION_LABELS[request['allocation']],unit='',
                 basis='각 단독안과 조합안은 비교를 위해 같은 예산을 각각 사용',source='질문 조건')]
    if request['allocation']!='alternatives':
        inputs.append(dict(label='집행 우선순위',value=' → '.join(decision_contract.RESPONSE_ACTIONS[a['action']] for a in request['actions']),
                           unit='',basis='먼저 시행 가능한 조치부터 집행하고 부족한 조치는 건너뜀',source='질문 조건'))
    if 'releases' in request:
        inputs.append(dict(label='예산 지급',value=f"{len(request['releases'])}건 · 날짜별 지급",unit='',
                           basis='지급일부터 집행할 수 있고 남은 지급액은 이후 날짜로 이월',source='질문 조건'))
    if request.get('schedule_comparison')=='combined':
        inputs.append(dict(label='두 조건 동시 비교',value='시작일 전액 지급과 운영일 제한 해제',unit='',
                           basis='같은 조치·예보·경보·예산과 재원 배분을 적용',source='질문 조건'))
    if 'funding' in request:
        funding=request['funding']
        inputs.append(dict(label='전용 재원 부족 시',value='공통 예산으로 보충' if funding['top_up']=='shared' else '전용액만 집행',
                           unit='',basis='다른 조치가 남은 전용 재원을 사용할 수 없음',source='질문 조건'))
        for key,amount in funding['reserves_krw'].items():
            inputs.append(dict(label=decision_contract.RESPONSE_ACTIONS[key]+' · 전용 재원',value=amount,unit='원',
                               basis='조합안 총예산에서 먼저 떼어 둔 금액',source='질문 조건'))
    for action in request['actions']:
        name=decision_contract.RESPONSE_ACTIONS[action['action']]
        trigger=decision_contract.response_trigger_label(event,action)
        schedule=request.get('availability',{}).get(action['action'])
        if schedule:
            inputs.append(dict(label=name+' · 운영일',value=describe(schedule),unit='',
                               basis='해당 운영일에 예보 조건을 함께 충족할 때 집행',source='질문 조건'))
        inputs.append(dict(label=name+' · 하루 비용',value=action['daily_cost_krw'],unit='원',
                           basis='발동 기준 '+trigger,source='질문 조건'))
    return inputs


def replay_action_scope(request):
    keys=[a['action'] for a in request['actions']] if 'actions' in request else [request['action']]
    return '·'.join(decision_contract.RESPONSE_ACTIONS[key] for key in keys)


def policy_replay_action_rows(scenario):
    return [{'조치':decision_contract.RESPONSE_ACTIONS[item['action']], '발동일':item['eligible_days'],
             '시행일':item['response_days'], '예산 부족':item['budget_blocked'],
             **({'일별 한도 초과':item['daily_limit_blocked']} if 'daily_limit_blocked' in item else {}),
             **({'지급 전':item['release_blocked']} if 'release_blocked' in item else {}),
             **({'운영일 제외':item['calendar_blocked']} if 'calendar_blocked' in item else {}),
             '우선순위로 미시행':item['priority_blocked'], '가정 비용(원)':item['spent_krw']}
            for item in scenario['action_counts']]


def policy_replay_funding_rows(scenario):
    return [{'재원':'공통 예산' if item['account']=='shared' else decision_contract.RESPONSE_ACTIONS[item['account']]+' 전용',
             '초기 배정액(원)':item['initial_krw'],'집행액(원)':item['spent_krw'],'잔액(원)':item['remaining_krw']}
            for item in scenario['funding_accounts']]


def policy_replay_release_rows(request):
    return [{'지급일':row['date'],
             '재원':'공통 예산' if row['account']=='shared' else decision_contract.RESPONSE_ACTIONS[row['account']]+' 전용',
             '지급액(원)':row['amount_krw']} for row in request['releases']]


def policy_replay_calendar_rows(request):
    conditions=request['availability']
    return [{'조치':decision_contract.RESPONSE_ACTIONS[action['action']],
             '운영 가능일':describe(conditions[action['action']]) if action['action'] in conditions else '비교 기간의 모든 날짜'}
            for action in request['actions']]


def _response_plans(request,start,end):
    plans=[]
    availability=request.get('availability')
    open_added=False
    if availability is not None:
        validate_operating_days(availability,[a['action'] for a in request['actions']],start=start,end=end)
    releases=request.get('releases')
    if releases is not None:
        validate_releases(releases,planned_accounts(request),start=start,end=end)
    for key,label,actions,mode in decision_contract.response_plans(request):
        funding=request.get('funding')
        if funding is not None and key!='joint_reserved':funding=dict(reserves_krw={},top_up='shared')
        calendar=shared_releases(releases) if releases is not None and key!='joint_reserved' else releases
        primary=not plans
        plans.append((key,label,actions,mode,funding,calendar,'dated',availability,'specified'))
        add_open=availability is not None and not open_added and any(action['action'] in availability for action in actions)
        if add_open:
            plans.append(('open_'+key,label,actions,mode,funding,calendar,'dated',{},'open'))
            open_added=True
        add_combined=add_open and request.get('schedule_comparison')=='combined'
        if releases is not None and (primary or add_combined):
            accounts=planned_accounts(dict(budget_krw=request['budget_krw'],funding=funding or {}))
            upfront=immediate_releases(start,accounts)
            if calendar!=upfront:
                plans.append(('upfront_'+key,label,actions,mode,funding,upfront,'upfront',availability,'specified'))
                if add_combined:
                    plans.append(('combined_'+key,label,actions,mode,funding,upfront,'upfront',{},'open'))
    if request.get('schedule_comparison')=='combined' and not any(plan[0].startswith('combined_') for plan in plans):
        raise ValueError('두 조건을 함께 비교하려면 시작일 전액과 다른 지급 일정과 조치별 운영일이 필요합니다.')
    return plans


def _calendar_models(request, horizon):
    models = request.get('models', [model for model in METHODS if horizon == 1 or model != 'selected_weather'])
    if 'selected_weather' in models and horizon == 2:
        raise ValueError('기존 기상 예측은 전날 관측까지 사용하는 경우의 기록만 있습니다. 자료 시점을 바꾸거나 다른 방법을 골라주세요.')
    return models


def _response_calendar(part,setting,event,request,start,end):
    horizon=setting['horizon']
    expected=pd.date_range(start,end)
    scenarios=[];daily=[]
    plans=_response_plans(request,start,end) if 'actions' in request else []
    models=_calendar_models(request,horizon)
    for model in models:
        name=METHODS[model]
        dates=part.loc[part.horizon.eq(horizon)&part.model.eq(model)].sort_values('date')
        if not pd.DatetimeIndex(dates.date).equals(expected):
            raise ValueError('선택한 기간에 비교할 예측·관측이 빠진 날짜가 있습니다. 대응하지 않은 날로 간주할 수 없어 완전한 기간을 다시 알려주세요.')
        for rule in request['rules']:
            if 'actions' in request:
                for key,plan,actions,mode,funding,releases,profile,availability,calendar_profile in plans:
                    stats,rows=decision_contract.replay_portfolio(dates,event,request['budget_krw'],rule,actions,mode,
                        funding=funding,releases=releases,availability=availability,per_alert_budget_krw=request.get('per_alert_budget_krw'))
                    scenario=dict(model=model,label=name,rule=rule,plan_id=key,plan=plan,**stats)
                    if releases is not None:scenario['release_profile']=profile
                    if availability is not None:scenario['calendar_profile']=calendar_profile
                    scenarios.append(scenario)
                    daily.extend(dict(model=model,rule=rule,plan_id=key,**row) for row in rows)
            else:
                stats,rows=decision_contract.replay_schedule(dates,event,request,rule)
                scenarios.append(dict(model=model,label=name,rule=rule,**stats))
                daily.extend(dict(model=model,rule=rule,**row) for row in rows)
    return dict(request=request,scenarios=scenarios,daily=daily)


def replay_reference_case(replay):
    """Select a displayed case for the requested plan before its optional comparators."""
    cases = [row for row in replay['scenarios'] if row.get('release_profile') != 'upfront'
             and row.get('calendar_profile') != 'open']
    request = replay['request']
    if 'actions' in request and request.get('allocation') != 'alternatives' and len(request['actions']) > 1:
        joint = 'joint_reserved' if 'funding' in request else 'joint'
        cases = [row for row in cases if row.get('plan_id') == joint]
    return max(cases, key=lambda row: row['events_served'], default=None)


def _response_summary(doc):
    replay=doc['policy_replay'];request=replay['request'];scenarios=replay['scenarios']
    action=replay_action_scope(request)
    event=decision_contract.label(doc['decision'])
    scope=f"{doc['region_name']} {doc['start']}–{doc['end']} · {action}"
    days=scenarios[0]['observed_events'];best=max(row['events_served'] for row in scenarios)
    spending=[row['spent_krw'] for row in scenarios]
    spend_label=f"{min(spending):,}원" if min(spending)==max(spending) else f"{min(spending):,}~{max(spending):,}원"
    summary=(f'{scope}\n\n관측 농도가 {event} 조건에 해당한 날은 {days}일이었습니다. 같은 예산에서 각 경우가 '
        f'대응한 실제 해당일은 최대 {best}일이고, 가정 비용 합계는 {spend_label}입니다. '
        '비교표에서 경보가 놓친 날과 예산이 부족해 대응하지 못한 날을 따로 볼 수 있습니다.\n\n'+REPLAY_NOTICE)
    if 'actions' in request:
        summary=summary.replace('비교표에서 경보가 놓친 날과 예산이 부족해 대응하지 못한 날을 따로 볼 수 있습니다.',
            '각 단독안과 조합안은 같은 예산을 각각 적용합니다. 하루에 두 조치를 시행해도 전체 대응일은 하루로 집계합니다. 조치별 시행 횟수와 비용은 별도로 볼 수 있습니다.')
    if 'funding' in request:
        summary=summary.replace('각 단독안과 조합안은 같은 예산을 각각 적용합니다.',
            '조합안에서만 총예산을 전용과 공통으로 나눴습니다. 같은 총예산을 전부 공통으로 쓰는 조합안과 단독안도 함께 비교합니다.')
    if 'releases' in request:
        dated=[row for row in scenarios if row['release_profile']=='dated']
        upfront=[row for row in scenarios if row['release_profile']=='upfront']
        best=max(row['events_served'] for row in dated)
        summary=(f'{scope}\n\n관측 기준 해당일 {days}일 중 지정한 지급 일정에서 최대 {best}일에 대응했습니다. '
                 '각 지급액은 지급일부터 사용하며, 지급 전 미대응과 총예산 부족을 나눠 집계했습니다.')
        if len(upfront)==1:
            summary+=f" 같은 조치·경보에서 지급 일정 적용은 {dated[0]['events_served']}일, 시작일 전액 지급은 {upfront[0]['events_served']}일에 대응했습니다."
        elif upfront:
            summary+=' 같은 주 시행안에 대해 시작일 전액 지급도 비교표에 표시합니다.'
        summary+='\n\n'+REPLAY_NOTICE
    if 'availability' in request:
        primary=[row for row in scenarios if row['calendar_profile']=='specified' and row.get('release_profile')!='upfront']
        best=max(row['events_served'] for row in primary)
        summary=(f'{scope}\n\n관측 기준 해당일 {days}일 중 지정한 운영일과 예산에서 최대 {best}일에 대응했습니다. '
                 '운영일 제한을 풀었을 때도 같은 예산과 경보를 적용해 비교했습니다.')
        if 'releases' in request:
            summary+=' 지급 전 미대응과 운영일 제외를 따로 집계했습니다.'
        summary+='\n\n'+REPLAY_NOTICE
    if 'per_alert_budget_krw' in request:
        cap=request['per_alert_budget_krw']
        summary=summary.replace('\n\n'+REPLAY_NOTICE,
            f' 발령일마다 조치비 합계에 {cap:,}원 한도를 적용했습니다. 비교표에서 한도 때문에 놓친 날과 남은 총예산이 부족한 날을 각각 확인할 수 있습니다.\n\n'+REPLAY_NOTICE)
    metrics=[metric('관측 조건 해당일',days,'일','보관한 당일 관측으로 평가'),
             metric('지정 운영안 최대 대응' if 'availability' in request else '지정 지급안 최대 대응' if 'releases' in request else '최다 해당일 대응',best,'일','선택한 경보 규칙과 모델 중 가장 많이 대응한 경우'),
             metric('비교한 경우',len(scenarios),'개','같은 지역·기간·자료 시점·예산')]
    return summary,metrics


def policy_replay_rows(document):
    return [{**({'시행안':row['plan']} if 'plan' in row else {}),
             **({'운영 기준':'기간 내 매일' if row['calendar_profile']=='open' else '지정 운영일'} if 'calendar_profile' in row else {}),
             **({'지급 기준':'시작일 전액' if row['release_profile']=='upfront' else '지정 일정'} if 'release_profile' in row else {}),
             '예측 방법':row['label'],'경보 기준':decision_contract.RESPONSE_RULES[row['rule']],
             '대응일':row['response_days'],'실제 해당일 대응':row['events_served'],
             '규칙 미탐':row['events_missed_by_rule'],
             **({'지급 전 놓침':row['events_missed_by_release']} if 'events_missed_by_release' in row else {}),
             **({'운영일로 놓침':row['events_missed_by_calendar']} if 'events_missed_by_calendar' in row else {}),
             **({'일별 한도로 놓침':row['events_missed_by_daily_limit']} if 'events_missed_by_daily_limit' in row else {}),
             '예산으로 놓침':row['events_missed_by_budget'],
             '조건 미해당일 대응':row['non_events_served'],'가정 비용(원)':row['spent_krw']}
            for row in document['policy_replay']['scenarios']]


def build(region, start, end, question, *, input_clock, focus=None, decision=None, display_intent='accuracy',
          policy_replay=None, contrast=None, conditions_first=False, decision_methods=None, data_audit=False):
    from .forecast_review import score
    if type(conditions_first) is not bool or type(data_audit) is not bool:
        raise ValueError('예보 결과의 표시 조건을 확인해 주세요.')
    if not supports(region): raise ValueError('검증한6지역 또는 검증한6지역 전체를 선택하세요. 다른 지역을 대입하지 않습니다.')
    setting = clock.validate(input_clock)
    if decision_methods is not None and (
            display_intent != 'decision' or not isinstance(decision_methods,list) or len(decision_methods) != 2
            or any(not isinstance(item,str) or item not in METHODS for item in decision_methods)
            or decision_methods[0] == decision_methods[1]
            or 'selected_weather' in decision_methods and setting['horizon'] != 1):
        raise ValueError('같은 관측 시점으로 비교할 수 있는 두 예보를 선택하세요.')
    if display_intent not in ('accuracy', 'compute_cost', 'decision', 'tradeoff', 'policy_replay', 'uncertainty', forecast_clock_accuracy.INTENT):
        raise ValueError('정확도·계산시간·경보·대응 일정 중 목적을 확인하세요.')
    if display_intent=='policy_replay':
        policy_replay=decision_contract.validate_replay(policy_replay)
        if region not in REGIONS:raise ValueError('대응 일정은 지역마다 별도로 계산합니다. 시군구 한 곳을 선택해 주세요.')
        if focus is None:focus=focus_contract.DEFAULT.copy()
    elif policy_replay is not None:raise ValueError('대응 일정과 다른 비교 조건을 구분해 주세요.')
    if focus is None:
        focus, _, issues = focus_contract.interpret(question)
        if issues: raise ValueError(next(iter(issues.values())))
    criterion = focus_contract.validate(focus)
    if decision_methods and criterion['reference'] != decision_methods[0]:
        raise ValueError('요약 기준과 비교할 예보의 순서를 확인해 주세요.')
    if decision is None: decision, _, issue = decision_contract.interpret(question, focus=criterion, criteria_stated=criterion['subset'] != 'all')
    else: issue = None
    event = decision_contract.validate(decision)
    if issue: raise ValueError(issue)
    if contrast is not None and display_intent != 'uncertainty':
        raise ValueError('예보 차이는 별도 비교로 요청해 주세요.')
    if policy_replay and (event['event']!='absolute' or event['basis']!='condition' or event['rule'] not in policy_replay['rules']):
        raise ValueError('대응 일정의 농도와 경보 기준을 명시해 주세요.')
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if a > b: raise ValueError('종료일이 시작일보다 빠릅니다.')
    if start < START or end > END: raise ValueError(f'이6지역은{START}~{END}만 보유합니다. 요청 기간을 잘라 계산하지 않습니다.')
    if criterion['reference'] == 'selected_weather' and setting['horizon'] == 2: raise ValueError('기존 기상 선택은 전날 자료 기준만 검증했습니다. 이틀 전 점수로 대신 계산하지 않습니다.')
    if criterion['reference'] == 'selected_weather' and display_intent == 'compute_cost': raise ValueError('기존 기상 선택의 이번 추론시간은 측정하지 않았습니다.')
    frame, lineage, cost = load(); part = frame.loc[frame.date.between(pd.Timestamp(a), pd.Timestamp(b))]
    if region != 'SIX_CASES': part = part.loc[part.region.eq(region)]
    if policy_replay:
        horizon = setting['horizon']
        models = _calendar_models(policy_replay, horizon)
        pairs = [(horizon, model) for model in models]
        if policy_replay.get('clock_comparison') == 'paired':
            pairs.extend((3-horizon, model) for model in models if model != 'selected_weather')
        require_common_days(part, start, end, pairs)
    if part.empty: raise ValueError('요청 지역·기간의 공통 예측·관측 쌍이 없습니다. 인근 날짜·지역으로 대체하지 않습니다.')
    scores, selected, daily, alerts = [], [], [], []
    compare_models=bool(policy_replay and policy_replay.get('model_comparison'))
    all_scores,event_scores={},{}
    for h in (1, 2):
        for model, name in METHODS.items():
            if h == 2 and model == 'selected_weather': continue
            local = part.loc[part.horizon.eq(h) & part.model.eq(model)]
            if local.empty: raise ValueError('같은 날짜의 비교 방법이 누락되었습니다.')
            wanted = focus_contract.mask(local, criterion); picked = local.loc[wanted]
            selected.append(dict(horizon=h, model=model, label=name, subset='requested', **score(local, wanted),
                over_rate=float(picked.predicted.gt(picked.observed).mean()) if len(picked) else None))
            for subset, mask in [('all', local.observed.notna()), ('P80', local.observed.gt(local.training_p80)),
                                 ('35', local.observed.gt(35)), ('onset35', local.observed.gt(35) & local.previous.le(35))]:
                score_values=score(local,mask)
                scores.append(dict(horizon=h, model=model, label=name, subset=subset, **score_values))
                if compare_models and h==setting['horizon'] and subset=='all':all_scores[model]=score_values
            flags = {}
            for rule in ('point', 'upper', 'lower'):
                alerts.append(dict(horizon=h, model=model, rule=rule, **decision_contract.score(local, event, rule)))
                flags[rule] = decision_contract.flags(local, event, rule)
            if compare_models and h==setting['horizon']:
                event_scores[model]=score(local,flags['point'][0])
            for i, row in enumerate(local.itertuples()):
                daily.append(dict(region=row.region, date=row.date.date().isoformat(), horizon=h, model=model,
                    observed=float(row.observed), previous=float(row.previous), training_p80=float(row.training_p80),
                    predicted=float(row.predicted), lower=float(row.lower), upper=float(row.upper),
                    latest_observation_date=(row.date.date()-timedelta(days=h)).isoformat(),
                    selected=bool(wanted.loc[row.Index]), error=float(row.predicted-row.observed), hit=bool(row.lower <= row.observed <= row.upper),
                    event=bool(flags['point'][0][i]), onset=bool(flags['point'][2][i]),
                    alert_point=bool(flags['point'][1][i]), alert_upper=bool(flags['upper'][1][i]), alert_lower=bool(flags['lower'][1][i])))
    ids = part.loc[part.horizon.eq(1) & part.model.eq('timestral_pm')]
    expected = (b-a).days+1
    if region == 'SIX_CASES': expected *= len(REGIONS)
    doc = dict(version=VERSION, region=region, region_name=REGIONS.get(region, '검증한6지역 전체'), start=start, end=end,
        input_clock=setting, focus=criterion, decision=event, display_intent=display_intent,
        pairs=len(ids), distinct_dates=int(ids.date.nunique()), expected_pairs=expected, missing_pairs=expected-len(ids),
        scores=scores, clock_scores=selected, focus_scores=[s for s in selected if s['horizon'] == setting['horizon']],
        daily=daily, alerts=alerts, lineage=lineage, cost=cost, policy_causal_effect_validated=False, live_forecast=False)
    point = next(x for x in doc['focus_scores'] if x['model'] == criterion['reference'])
    base = next(x for x in selected if x['model'] == criterion['reference'] and x['horizon'] == 1)
    doc['reference_comparison'] = dict(selected=point, baseline=base,
        difference={k: None if point[k] is None else point[k]-base[k] for k in ('mae', 'bias', 'coverage', 'width', 'interval_score')})
    summary, metrics = focused(doc, methods=METHODS, criterion_label=focus_contract.label)
    summary = clock.label(setting)+' · '+summary
    chosen = next(r for r in alerts if r['model'] == criterion['reference'] and r['horizon'] == setting['horizon'] and r['rule'] == event['rule'])
    doc['decision_selected'] = chosen
    if display_intent == 'policy_replay':
        doc['policy_replay'] = _response_calendar(part,setting,event,policy_replay,start,end)
        summary,metrics = _response_summary(doc)
        if policy_replay.get('clock_comparison')=='paired':
            from .forecast_replay_clock import build_clock_review
            replay=doc['policy_replay']
            replay['clock_review']=build_clock_review(part,setting,event,replay,start,end,cost,_response_calendar)
        if compare_models:
            from .forecast_replay_comparison import build_comparison, summary_note
            replay=doc['policy_replay']
            comparison=build_comparison(replay,horizon=setting['horizon'],all_scores=all_scores,event_scores=event_scores,
                                        cost=cost,action_name=replay_action_scope(policy_replay),view=policy_replay['model_comparison'])
            replay['comparison']=comparison
            main=comparison['groups'][0]
            best=max(case['served'] for case in main['cases'])
            summary=(f"{doc['region_name']} {start}–{end} · {main['scope']}\n\n"+summary_note(comparison)+' '
                     '같은 운영안에서 가정한 집행액, 기준 밖 대응, 예측범위와 CPU 추론시간도 함께 볼 수 있습니다.\n\n'+REPLAY_NOTICE)
            metrics=[metric('비교한 예보',len(comparison['methods']),'개','같은 운영안·경보·자료 시점'),
                     metric('관측 기준 해당일',main['event_days'],'일','질문의 농도 조건으로 관측 채점'),
                     metric('주 시행안 최다 대응',best,'일',main['scope'])]
    elif display_intent == 'uncertainty':
        from .forecast_paired_uncertainty import build as build_difference, summarize as summarize_difference

        difference = build_difference(doc, contrast)
        doc['paired_uncertainty'] = difference
        summary = summarize_difference(difference, criterion['measure'])
        metrics = [metric('비교한 지역·일', difference['pairs'], '지역·일', '두 예보의 동일 관측과 날짜'),
                   metric('관측 날짜', difference['dates'], '일', '같은 날짜의 지역은 함께 채점'),
                   metric('관측이 있는 주 묶음', difference['occupied_weeks'], '개', '비교 시작일부터 7일 단위')]
    elif display_intent == forecast_clock_accuracy.INTENT:
        pair=doc['clock_accuracy']=forecast_clock_accuracy.build(doc)
        summary=forecast_clock_accuracy.summary(pair,doc['region_name'],start,end)
        metrics=[metric('공통 채점 표본',pair['pairs'],'지역·일','같은 모형·지역·대상일·실제 관측')]
    elif display_intent == 'tradeoff':
        doc['tradeoffs'] = model_tradeoffs(doc)
        summary, metrics = _tradeoff_summary(doc, criterion)
    elif display_intent == 'decision':
        rule_name = {'point': '점예측', 'upper': '상한', 'lower': '하한'}[event['rule']]
        summary = (f"{doc['region_name']} {start}–{end} · {clock.label(setting)} · {METHODS[criterion['reference']]}의{rule_name}이 "
            f"{decision_contract.label(event)}이면 경보로 보는 후향 비교입니다. 전체{chosen['n']}개 관측에서 실제 조건{chosen['events']}건, 경보{chosen['issued']}건, "
            f"미탐{chosen['fn']}건, 오탐{chosen['fp']}건입니다. 조건 진입일은{chosen['onset_n']}건이며 이 중{chosen['onset_misses']}건을 놓쳤습니다. "
            '상한·하한을 고농도 확률로 사용하지 않으며 실제 공식 발령·정책 시행을 재현한 결과가 아닙니다.')
        onset = criterion['subset'] == 'onset'
        metrics = [metric('조건 진입일 미탐' if onset else '조건 미탐', chosen['onset_misses'] if onset else chosen['fn'], '지역·일',
                          f"실제 조건 진입{chosen['onset_n']}건" if onset else f"실제 조건{chosen['events']}건 중 놓침"),
                   metric('오탐 경보', chosen['fp'], '지역·일', '전체 기간에서 실제 조건을 만족하지 않았는데 경보한 횟수'),
                   metric('전체 경보 중 실제 조건', 100*chosen['precision'] if chosen['precision'] is not None else None, '%', f"실제 조건 포착{chosen['tp']} / 경보{chosen['issued']}")]
        if decision_methods:
            lines = []
            metrics = []
            for model in decision_methods:
                error = next(row for row in scores if row['model'] == model and row['horizon'] == setting['horizon'] and row['subset'] == 'all')
                alert = next(row for row in alerts if row['model'] == model and row['horizon'] == setting['horizon'] and row['rule'] == event['rule'])
                missed = (f"{alert['fn'] / alert['events']:.1%} ({alert['fn']}/{alert['events']}건)"
                          if alert['events'] else '기준 충족 관측 없음')
                lines.append(f"- {METHODS[model]} · 평균절대오차 {error['mae']:.2f} µg/m³ · 미탐률 {missed}")
                rate = 100*alert['fn']/alert['events'] if alert['events'] else None
                metrics.append(metric(f'{METHODS[model]} 미탐률',rate,'%',missed))
            summary = '\n'.join(lines)
            metrics.append(metric('기준 충족 공통 관측',chosen['events'],'지역·일',decision_contract.label(event)))
    elif display_intent == 'compute_cost':
        measured = next(r for r in cost['records'] if r['model'] == criterion['reference'] and r['horizon'] == setting['horizon'])
        summary = f"{METHODS[criterion['reference']]} · {clock.label(setting)}의 별도CPU 측정은1건 중앙값{measured['single_median_ms']:.2f}ms,24건 묶음{measured['batch_median_ms']:.2f}ms입니다. 요청 기간의 대기시간·금전적 운영비가 아니며 로딩·출처 검증·특징 생성·보정·LLM·화면은 제외합니다."
        metrics = [metric('1건 중앙 추론시간', measured['single_median_ms'], 'ms', cost['scope']),
                   metric('24건 묶음 중앙시간', measured['batch_median_ms'], 'ms', cost['scope']),
                   metric('질문 기준 평균절대오차', point['mae'], 'µg/m³', focus_contract.label(criterion))]
    inputs = [dict(label='자료 시점', value=clock.label(setting), unit='', basis='명시하지 않으면 전날까지 · 당시 공개 시각 미확인', source='질문·기본 연구 조건'),
        dict(label='비교 방법', value=METHODS[criterion['reference']], unit='', basis='미지정 시Timestral 기본 보기 · 운영모델 변경 아님', source='지역 근거 패키지'),
        dict(label='채점 조건', value=focus_contract.label(criterion), unit='', basis='관측을 기준으로 한 부분집합', source='질문·이전 확인'),
        dict(label='경보 조건', value=decision_contract.label(event)+' / '+event['rule'], unit='', basis='경보 미탐·오탐은 전체 기간 · 별도 명시 없으면35초과/점예측', source='질문 조건' if event['basis'] == 'condition' else '설명용 기본 연구 기준'),
        dict(label='학습·보정', value='2024-06-30까지 / 2024년 하반기', unit='', basis='서울 회귀와 파라미터를 공유하지 않는6지역 연구', source='등록 프로토콜')]
    result = dict(kind='forecast_review', title='지역별 예측·경보의 과거 관측 검토', summary=summary, metrics=metrics, rows=scores,
        inputs=inputs, document=doc, limitations=LIMITS.copy(), curve=[], adapter_request=dict(question=question,
        fields=dict(region=region, review_start=start, review_end=end, review_focus=criterion, input_clock=setting,
                    review_display=display_intent, review_decision=event, review_evidence='regional6')))
    if policy_replay:
        result['title']='같은 운영안의 예보 방법 비교' if compare_models else '과거 예측으로 대응 일정과 비용 비교'
        result['adapter_request']['fields']['review_policy_replay']=policy_replay
        methods=dict.fromkeys(row['label'] for row in doc['policy_replay']['scenarios'])
        inputs[1]=dict(label='비교 방법',value=' / '.join(methods),unit='',basis='같은 자료 시점에서 비교',source='지역 근거 패키지')
        inputs.extend([
            dict(label='대응 조치',value=replay_action_scope(policy_replay),unit='',basis='하루 단위의 가상 대응',source='질문 조건'),
            dict(label='총예산 상한',value=policy_replay['budget_krw'],unit='원',basis='후보마다 같은 한도',source='질문 조건'),
            *_replay_action_inputs(policy_replay,event),
            dict(label='대응 규칙',value=' / '.join(decision_contract.RESPONSE_RULES[r] for r in policy_replay['rules']),unit='',basis='경보가 난 날짜부터 순서대로 시행',source='질문·시뮬레이션 조건'),
        ])
        if 'per_alert_budget_krw' in policy_replay:
            inputs.append(dict(label='발령일별 예산 한도',value=policy_replay['per_alert_budget_krw'],unit='원',
                               basis='같은 날짜의 조치비 합계에 적용. 남은 일별 한도는 다음 날로 이월되지 않음',source='질문 조건'))
        if policy_replay.get('clock_comparison')=='paired':
            from .forecast_replay_clock import NOTICE
            result['limitations'].append(NOTICE)
        result['limitations'].append(REPLAY_NOTICE)
    if 'paired_uncertainty' in doc:
        from .forecast_paired_uncertainty import NOTE

        result['title'] = '같은 날짜에서 예보 차이 비교'
        result['adapter_request']['fields']['review_model_pair'] = difference['pair']
        result['limitations'].append(NOTE)
    if 'clock_accuracy' in doc:
        result['title']=forecast_clock_accuracy.TITLE
        result['inputs'][0]=dict(label='비교한 관측 입력 마감',value='전날까지 / 이틀 전까지',unit='',
                                 basis='하루 지연 가정 · 과거 실제 자료 입수 시각 미확인',source='같은 지역·모형의 보관 예측')
    if decision_methods:
        doc['decision_methods'] = decision_methods
        result['adapter_request']['fields']['review_decision_methods'] = decision_methods
        inputs[1] = dict(label='비교 방법',value=' / '.join(METHODS[model] for model in decision_methods),
                         unit='',basis='같은 지역·관측·기간의 비교',source='질문에서 지정')
    if conditions_first:
        doc['conditions_first'] = True
        result['adapter_request']['fields']['review_conditions_first'] = True
        result['summary'] = evaluation_conditions(doc)+'\n\n'+result['summary']
    if data_audit:
        doc['data_audit'] = True
        result['adapter_request']['fields']['review_data_audit'] = True
        result['summary'] = '\n'.join('- '+detail for detail in audit_details(doc))
        if conditions_first:
            result['summary'] = evaluation_conditions(doc)+'\n\n'+result['summary']
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    from .forecast_review_change import restore

    d = result['document']
    if d.get('version') != VERSION: raise ValueError('지역 예측 검토 버전이 다릅니다.')
    expected = build(d['region'], d['start'], d['end'], result['adapter_request']['question'], input_clock=d['input_clock'],
                     focus=d['focus'], decision=d['decision'], display_intent=d['display_intent'],
                     policy_replay=d.get('policy_replay',{}).get('request'), contrast=d.get('paired_uncertainty',{}).get('pair'),
                     conditions_first=d.get('conditions_first',False), decision_methods=d.get('decision_methods'),
                     data_audit=d.get('data_audit',False))
    if restore(expected,d) != result: raise ValueError('관측·예측·경보·표시 점수의 원자료 재생이 다릅니다.')
    return result


def exports(result):
    validate_result(result); d = result['document']; esc = lambda x: escape(str(x), quote=True)
    def table(rows):
        if not rows: return ''
        columns = list(rows[0])
        return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in columns)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(row[k])+'</td>' for k in columns)+'</tr>' for row in rows)+'</table>'
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    comparison = ''
    if 'clock_accuracy' in d:
        comparison='<h2>'+esc(forecast_clock_accuracy.TITLE)+'</h2><p>'+esc(forecast_clock_accuracy.NOTE)+'</p>'+table(forecast_clock_accuracy.table(d['clock_accuracy']))
    if 'policy_replay' in d:
        replay=d['policy_replay']
        comparison = '<h2>대응 일정 비교</h2>'+table(policy_replay_rows(d))
        if 'clock_review' in replay:
            from .forecast_replay_clock import NOTICE, report_rows
            comparison += '<h2>같은 시행안의 자료 지연 비교</h2><p>'+esc(NOTICE)+'</p>'+table(report_rows(replay['clock_review']))
            if replay['clock_review']['omitted']:
                comparison += '<p>전날 기록만 보유한 예보 '+esc(', '.join(replay['clock_review']['omitted']))+'</p>'
        if 'comparison' in replay:
            from .forecast_replay_comparison import CRITERIA, INTERVAL_SCOPE, TIMING_SCOPE, comparison_rows
            model_review=replay['comparison']
            comparison+='<h2>같은 운영안의 예보 비교</h2><p>'+esc(CRITERIA)+'</p>'
            for group in model_review['groups']:
                comparison+='<h3>'+esc(group['scope'])+'</h3>'+table(comparison_rows(model_review,group,'decision'))
            comparison+='<h3>오차와 예측범위</h3><p>'+esc(INTERVAL_SCOPE)+'</p>'+table(comparison_rows(model_review,model_review['groups'][0],'accuracy'))
            comparison+='<h3>별도 CPU 추론 측정</h3><p>'+esc(TIMING_SCOPE)+'</p>'+table(comparison_rows(model_review,model_review['groups'][0],'runtime'))
        if 'releases' in replay['request']:
            comparison += '<h2>지급 일정과 재원</h2>'+table(policy_replay_release_rows(replay['request']))
        if 'availability' in replay['request']:
            comparison += '<h2>조치별 운영일</h2>'+table(policy_replay_calendar_rows(replay['request']))
        def plan_label(row):
            label=row['plan']
            if 'calendar_profile' in row:label+=' · 기간 내 매일' if row['calendar_profile']=='open' else ' · 지정 운영일'
            if 'release_profile' in row:label+=' · 시작일 전액' if row['release_profile']=='upfront' else ' · 지정 지급'
            return label
        if 'actions' in replay['request']:
            by_action=[{'시행안':plan_label(row),'예측 방법':row['label'],'경보 기준':decision_contract.RESPONSE_RULES[row['rule']],**item}
                       for row in replay['scenarios'] for item in policy_replay_action_rows(row)]
            comparison += '<h2>조치별 집행</h2>'+table(by_action)
            if 'funding' in replay['request']:
                funds=[{'시행안':plan_label(row),'예측 방법':row['label'],'경보 기준':decision_contract.RESPONSE_RULES[row['rule']],**item}
                       for row in replay['scenarios'] for item in policy_replay_funding_rows(row)]
                comparison += '<h2>재원별 집행과 잔액</h2>'+table(funds)
        elif 'comparison' not in replay:comparison += '<h2>날짜별 대응·예산</h2>'+table(replay['daily'])
    if d.get('tradeoffs'):
        comparison = '<h2>같은 자료 시점의 모델 비교</h2>'+table(tradeoff_rows(d))
    if 'paired_uncertainty' in d:
        from .forecast_paired_uncertainty import NOTE, table as difference_table

        comparison = '<h2>예보 차이 범위</h2><p>'+esc(NOTE)+'</p>'+table(difference_table(d['paired_uncertainty']))
    header = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>'+esc(result['title'])+'</title><style>body{font:14px/1.6 system-ui;max-width:1400px;margin:32px auto}table{border-collapse:collapse}td,th{padding:6px;border:1px solid #ccc}pre{white-space:pre-wrap}</style><h1>'+esc(result['title'])+'</h1><p>'+esc(result['summary'])+'</p><h2>질문 조건</h2>'+table(result['inputs'])+comparison
    replay=d.get('policy_replay',{})
    if 'actions' in replay.get('request',{}) or 'comparison' in replay:
        models={row['model'] for row in d['policy_replay']['scenarios']}
        forecast_scores=[row for row in d['focus_scores'] if row['model'] in models]
        html=(header+'<h2>같은 자료 시점의 예측 점수</h2>'+table(forecast_scores)
              +'<h2>한계</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul>'
              +'<p>전체 일별 대응과 잔액은 결과 표 CSV에, 재현 입력과 수치는 계산 조건 JSON에 있습니다.</p>'
              +'<p>계산 기록 식별자 '+esc(result['seal'])+'</p></html>')
    else:
        html=header+comparison+'<h2>같은 대상의 자료 시점 비교</h2>'+table(d['clock_scores'])+'<h2>전체 기간의 경보 미탐·오탐</h2>'+table(d['alerts'])+'<h2>한계</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul><h2>일별 관측·예측·경보</h2>'+table(d['daily'])+'<details><summary>재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    daily = d['policy_replay']['daily'] if 'policy_replay' in d else d['daily']
    if 'clock_review' in replay:
        paired=replay['clock_review']
        h=paired['primary_horizon']
        daily=[{'자료_시점':h,'시점_비교_포함':row['model'] in paired['quality'],**row} for row in daily]+[
            {'자료_시점':3-h,'시점_비교_포함':True,**row} for row in paired['other_daily']]
    nested={key for key in ('actions','reserved_remaining_krw') if key in daily[0]}
    if nested:daily=[dict(row,**{key:json.dumps(row[key],ensure_ascii=False) for key in nested}) for row in daily]
    buf = io.StringIO(newline=''); writer = csv.DictWriter(buf, fieldnames=list(daily[0])); writer.writeheader(); writer.writerows(daily)
    return dict(html=html, json=payload, csv=buf.getvalue().encode('utf-8-sig'))


def tradeoff_rows(document):
    rows = []
    onset = document['focus']['subset'] == 'onset'
    missed = '진입일 미탐 / 실제 진입' if onset else '미탐 / 실제 해당'
    for row in document['tradeoffs']:
        timing = row['single_median_ms']
        rows.append({
            '방법': METHODS[row['model']],
            '평균절대오차': '해당 관측 없음' if row['mae'] is None else f"{row['mae']:.2f}",
            '범위 포함': '해당 관측 없음' if row['coverage'] is None else f"{row['hits']}/{row['n']} ({row['coverage']:.1%})",
            '평균 폭 / 구간점수': '해당 관측 없음' if row['width'] is None else f"{row['width']:.2f} / {row['interval_score']:.2f}",
            missed: f"{row['onset_misses']}/{row['onset_events']}" if onset else f"{row['misses']}/{row['events']}",
            '오탐': row['false_alarms'],
            '1건 추론(ms)': '미측정' if timing is None else f'{timing:.3g}',
        })
    return rows
