from copy import deepcopy

import pytest

from calendar_support import resources
from clicomap.dashboard.policy_pathway_workspace import _base_custom, _custom_rows, _merge_mixed
from clicomap.planning.mixed_pathways import combine
from clicomap.planning.pathway_evidence import public_request
from clicomap.planning.policy_pathways import SPECIES, assess


def custom_row():
    return {'사업ID':'custom_1', '사업':'산업 방지시설', '배출원':'산업 배출원',
        '적격 재고':5, '월 설치 상한':5, '대당 설치비_원':1_000_000,
        '대당 월운영비_원':0, '준비_개월':0, '효과지연_개월':0,
        '상승시간상수_개월':0., '수명_개월':36, '연성능저하_%':0.,
        **{s+'_kg/년':120. if s=='NOx' else None for s in SPECIES},
        '효과 근거':'계획 가정', '비용 근거':'공공지원 계획 가정'}


def mixed():
    public=public_request(resources(),'11680','2027-01',[10_000_000],focus='boiler')
    return combine(public,_base_custom(12,[custom_row()]))


def test_public_and_industry_share_budget_without_turning_assumptions_into_facts():
    r=mixed(); d=assess(r)
    assert d['solver']['status']=='optimal_within_declared_model'
    assert sum(d['orders']['custom_1'])==5
    assert d['nominal_spend_krw']<=10_000_000
    assert d['totals']['NOx']['low_kg']>=599.99
    assert d['totals']['SOx']['low_kg'] is None
    p=r['policies'][1]
    assert len(p['effects_annual_kg'])==6 and all(v['NOx']==120 for v in p['effects_annual_kg'].values())
    assert '사용자 제시·검증 전' in p['effect_basis'] and r['provenance']['kind']=='mixed_public_and_declared'


def test_incompatible_cost_scope_and_duplicate_ids_are_rejected():
    r=public_request(resources(),'11680','2027-01',[1_000_000],focus='boiler')
    p=_base_custom(12,[custom_row()])
    other=deepcopy(r);other['cost_scope']='project_cost'
    with pytest.raises(ValueError,match='공공지원'):combine(other,p)
    p[0]['id']='boiler'
    with pytest.raises(ValueError,match='ID'):combine(r,p)


def test_mixed_edit_preserves_detailed_plans_and_updates_all_declared_cases():
    saved=mixed();saved['policies'][1]['capacity'][3]=2
    saved['policies'][1]['existing']=[dict(quantity=1,age_months=1,activity_used=0)]
    rows=_custom_rows(saved,only_declared=True);rows[0]['NOx_kg/년']=100.
    req=deepcopy(saved);req['policies']=_base_custom(12,rows)
    merged=_merge_mixed(req,saved)
    assert merged['policies'][1]['capacity'][3]==2
    assert merged['policies'][1]['existing']==saved['policies'][1]['existing']
    assert all(v['NOx']==100 for v in merged['policies'][1]['effects_annual_kg'].values())
    assert merged['policies'][0]==saved['policies'][0]


def test_shared_source_needs_explicit_pollutant_limits():
    r=mixed();r['policies'][1]['pool']=r['policies'][0]['pool']
    with pytest.raises(ValueError,match='공동 물질별 월 상한'):assess(r)


def test_joint_target_does_not_treat_missing_industry_pm_as_zero():
    r=mixed();r['targets']=[dict(month=11,species='PM2.5',minimum_kg=0,kind='cumulative')]
    with pytest.raises(ValueError,match='산업 방지시설의 PM2.5 효과 근거'):assess(r)
