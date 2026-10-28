"""Reasons are projections of recorded candidates, never a second optimizer."""
from copy import deepcopy
import json

from clicomap.data_access.policy_portfolio import load_portfolio
from clicomap.planning.policy_portfolio import assess
from clicomap.reporting.adaptive_results import build
from clicomap.reporting.adaptive_report import render
from municipal_support import context
from portfolio_support import request


def review(**updates):
    r=request(budget_krw=150_000_000)|updates
    doc=assess(load_portfolio(),r)
    result=dict(kind='portfolio',document=doc,adapter_request=dict(fields=dict(view_purpose='comparison'),question=r['question']),summary='조건부 산정 기록',inputs=[])
    return dict(result=result,observations=context())


def test_comparison_uses_existing_focus_and_records_more_mass_at_additional_cost():
    record=review();before=deepcopy(record);vm=build(record)
    selected=next(p for p in record['result']['document']['candidates'] if p['id']==vm['focus_id'])
    assert selected['quantities']==[3,60]
    alternatives=[p for p in record['result']['document']['candidates'] if p['quantities']==[3,0]]
    assert alternatives and alternatives[0]['feasible']
    reasons=vm['explanations'];text=' '.join(reasons)
    assert '최소 경우 순감축량을 최대화' in text
    assert '0.1049t 더 크고' in text and '3,600만원 더 큽니다' in text
    assert '원/t 비용효율 순위는 별도로' in text and '사회적 B/C 우위를 판정하지' in text
    assert all(n in vm['notices'] for n in reasons)
    assert record==before and vm['focus_id'] in record['result']['document']['best_ids']
    assert build(json.loads(json.dumps(record)))==vm
    assert all(n in render(record) for n in reasons)


def test_minimum_cost_reason_preserves_target_objective_and_existing_plan():
    record=review(mode='min_cost',minimum_tonnes={'NOx':.1})
    before=deepcopy(record);vm=build(record);text=' '.join(vm['explanations'])
    assert '최소 순감축 목표를 충족하면서 공공지원 예약액을 최소화' in text
    assert vm['focus_id']==record['result']['document']['best_ids'][0]
    assert record==before


def test_tradeoffs_no_winner_and_effect_view_no_unrequested_reason():
    record=review(goal='tradeoffs');vm=build(record)
    assert vm['focus_id'] is None and '종합 우승안을 선택하지' in ' '.join(vm['explanations'])
    record=review();record['result']['adapter_request']['fields']['view_purpose']='effects'
    assert build(record)['explanations']==[]


def test_fixed_comparison_reason_stays_about_requested_quantities():
    from clicomap.planning.fixed_policy import assess as fixed
    record=review();record['result']['document']=fixed(load_portfolio(),request(mode='fixed_effect',budget_krw=None)|dict(bus_quantity=3,boiler_quantity=60))
    vm=build(record)
    assert vm['focus_id']=='fixed_requested'
    assert '추천 순위로 해석하지' in ' '.join(vm['explanations'])
    assert '최대화' not in ' '.join(vm['explanations'])
