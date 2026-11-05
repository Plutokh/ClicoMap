"""Display the sealed fund constraints and diagnostic role without recalculation."""
from .policy_portfolio import number

LABELS={'vehicle_earmark':'차량 전용 재원','boiler_earmark':'보일러 전용 재원'}


def funds(doc):
    return [dict(대안=p['name'],재원=LABELS[row['id']],한도_원=row['limit'],사용예약액_원=row['amount'],잔여액_원=row['limit']-row['amount'],부족액_원=row['gap'],판정='조건 내 충족' if row['status']=='pass' else '미충족',
        근거='사용자가 입력한 목적별 한도와 공개 지원금·유지관리 예약액 단가 · 실제 잔여 재원 확인 전') for p in doc['candidates'] for row in p.get('resource_ledger',[])]


def summary(doc):
    p=next((p for p in doc['candidates'] if p['id']==doc['display_plan_id']),None);r=doc['request']
    if p is None:
        return ('필수 물질의 효과 근거가 부족해 판정을 보류합니다. 미평가 물질을0으로 두지 않습니다.' if doc['status']=='required_effect_unknown' else '현재 재원·목표·물량 조건을 충족하는 안을 찾지 못했습니다. 다른 모든 정책이 불가능하다는 뜻은 아닙니다.')
    diagnostic=doc.get('diagnostic_plan_id')==p['id']
    label='현재 재원에서 목표가 미달한 참고안' if diagnostic else {'fixed_effect':'지정한 실행안','min_cost':'선언한 재원 안에서 목표를 충족하는 최소 지원규모 안','max_reduction':'선언한 재원 안의 조건부 우선안'}[r['mode']]
    if not diagnostic and r['mode']=='min_cost' and p['constraint_flags']['budget']=='fail':label='현재 합계 예산을 초과하는 목표의 최소 필요 지원규모 안'
    text=label+'은 '+p['name']+'이며 지원예약액은 '+number(p['public_cost_krw']/10000)+'만원입니다. '
    if diagnostic:text+='목표 달성안이나 최소 필요 지원금으로 표시하지 않습니다. '
    failed=[k for k,v in p['constraint_flags'].items() if v=='fail']
    if failed:text+='입력한 '+', '.join({'budget':'합계 예산','quantity':'물량 상한','mix':'조합 제한','targets':'물질 목표','resources':'재원별 한도'}[k] for k in failed)+'을 충족하지 않습니다. '
    if doc.get('complete_menu_optimal') is False:text+='필수 효과 근거가 없는 후보를 제외해 전체 요청 후보의 최적안은 확인 전입니다. '
    focus=r.get('policy_focus')
    if focus in ('vehicle','boiler'):text+=('차량 장치' if focus=='vehicle' else 'LNG 보일러')+'를 검토하는 질문 범위에 한정했습니다. '
    else:text+='현재 연결한 대형 경유버스 장치와 LNG 보일러 두 후보 안의 비교입니다. '
    if doc['resource_limits']:text+='차량·보일러별 재원은 서로 전용하지 않고 각각 적용했습니다. '
    text+='실제 집행 적격·잔여 재원·전체 사업비는 확인 전입니다. '
    if r['budget_krw'] is None:text+='합계 예산을 임의로 만들지 않았습니다. '
    return text+'평가창 '+r['start']+'~'+r['end']+'의 준비 시차·계절별 활동량을 반영한 조건부 계산입니다.'


def supplement_plans(doc,rows):
    for p,row in zip(doc['candidates'],rows):
        row['재원별한도']='미설정' if not p['resource_ledger'] else '미충족' if any(v['status']=='fail' for v in p['resource_ledger']) else '조건 내 충족'
        row['결과역할']='목표 미달 참고안' if p['id']==doc.get('diagnostic_plan_id') else '지정 실행안' if doc['request']['mode']=='fixed_effect' and p['id']==doc['display_plan_id'] else ('목표 충족 우선안' if doc['request']['minimum_tonnes'] else '조건부 우선안') if p['id']==doc.get('best_id') else '비교 대안'
    return rows
