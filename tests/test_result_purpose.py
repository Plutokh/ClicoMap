from copy import deepcopy
import pytest
from clicomap.reporting.result_purpose import resolve,PANELS,PURPOSES


def result(*,kind='portfolio',request=None,fields=None,question='예산 조건으로 실행 대안 비교'):
    return dict(kind=kind,document=dict(kind='municipal_policy_portfolio',request=request or {},best_ids=['computed_a','computed_b']),
        adapter_request=dict(fields=fields or {},question=question))


@pytest.mark.parametrize('purpose',PURPOSES)
def test_explicit_display_purpose_controls_layout_only(purpose):
    r=result(request=dict(budget_krw=100_000_000),fields=dict(view_purpose=purpose));before=deepcopy(r)
    p=resolve(r)
    assert p['purpose']==purpose and set(p['panels'])==set(PANELS) and len(p['panels'])==5
    assert p['focus_id']=='computed_a' and p['calculation_mode']=='optimized'
    assert r==before
    assert set(p)=={'purpose','label','title','lead_label','lead_note','panels','focus_id','calculation_mode'}


def test_fixed_request_keeps_requested_focus_when_display_is_budget():
    r=result(fields=dict(view_purpose='budget'))
    r['document'].update(kind='fixed_policy_effects',model='fixed_execution_effects_v1',requested_plan_id='fixed_requested',best_ids=[])
    p=resolve(r)
    assert p['purpose']=='budget' and p['calculation_mode']=='fixed' and p['focus_id']=='fixed_requested'
    assert '지정한 실행 대수' in p['lead_note'] and '최적안으로 추천하지 않습니다' in p['lead_note']
    assert p['panels'][0]=='allocation'


def test_fixed_without_display_field_leads_with_effects_even_when_budget_exists():
    r=result(request=dict(budget_krw=10_000_000));r['document'].update(kind='fixed_policy_effects',requested_plan_id='fixed_requested')
    assert resolve(r)['purpose']=='effects'
    assert resolve(r)['panels'][:2]==['effects','physics']


def test_minimum_cost_goal_leads_with_target_not_budget():
    p=resolve(result(request=dict(mode='min_cost',budget_krw=100_000_000)))
    assert p['purpose']=='target' and p['panels'][0]=='allocation'


def test_legacy_comparison_and_generic_result_are_graceful():
    r=result(kind='comparison',request=dict(objective='min_cost',budget_million=20))
    r['document']['kind']='policy_demo_comparison'
    p=resolve(r);assert p['purpose']=='target' and p['calculation_mode']=='candidate_comparison'
    r['document']['request']=dict(budget_million=0)
    assert resolve(r)['purpose']=='budget'
    assert resolve({})['purpose']=='effects' and resolve({})['focus_id'] is None
    assert resolve(None)['calculation_mode']=='other'
    assert resolve(dict(kind='voc',document=None))['calculation_mode']=='other'


def test_tradeoffs_never_get_an_arbitrary_focused_winner():
    for fields in ({},dict(view_purpose='budget')):
        p=resolve(result(request=dict(goal='tradeoffs',budget_krw=100_000_000),fields=fields))
        assert p['focus_id'] is None
        assert p['purpose']==('budget' if fields else 'comparison')
    assert resolve(result(request=dict(goal='tradeoffs')))['panels'][:2]==['allocation','effects']


@pytest.mark.parametrize('q',[
    '효과의 근거와 가정을 확인하고 싶어',
    '이전 관측 자료와 비교해서 효과가 있는지 검증해줘',
    '과거 시계열을 보여줘',
    'NOx 감축량이 얼마나 정확한지 알려줘',
])
def test_evidence_or_history_request_leads_with_its_own_panels(q):
    p=resolve(result(request=dict(budget_krw=100_000_000),question=q))
    assert p['purpose']=='evidence' and p['panels'][:2]==['evidence','history']


def test_inherited_parameter_assumption_does_not_override_budget_intent():
    p=resolve(result(request=dict(budget_krw=100_000_000),question='기존 효율80% 가정에서 예산에 맞는 대안을 비교해줘'))
    assert p['purpose']=='budget'
    assert resolve(result(fields=dict(view_purpose='unknown'),request=dict(budget_krw=0)))['purpose']=='budget'
