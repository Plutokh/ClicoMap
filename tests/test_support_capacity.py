"""Integer support capacity is a financial bound, not actual beneficiaries."""
from copy import deepcopy
import json,random
import pytest
from clicomap.data_access.policy_portfolio import load_portfolio
from clicomap.planning.support_capacity import assess,validate
from clicomap.planning.documents import fingerprint


def request(**patch):
    return dict(question='강남구 보일러 지원금5천만원으로 몇 가구?',region='11680',region_name='서울특별시 강남구',budget_krw=50_000_000,boiler_fund_krw=None,eligible_quantity_cap=None,applicant_quantity=None,requested_quantity=None,reference_scenario_confirmed=True,unit_support_krw=None,unit_support_basis='reference_2025_design')|patch


def test_minimal_reviewed_reference_count_replay_and_actuals_boundary():
    d=assess(load_portfolio(),request());assert validate(json.loads(json.dumps(d)))==d
    assert d['conditional_quantity_upper']==83 and d['public_support_at_upper_krw']==49_800_000
    assert d['fund_ledger'][0]['remainder_krw']==200_000
    assert 'vehicle' not in d['source_snapshot']['catalog'] and len(d['source_snapshot']['catalog']['sources'])==1
    assert not d['current_program_verified'] and not d['actual_eligibility_verified'] and not d['emission_effect_assessed']
    assert d['actual_supported_households'] is None and not {'start','end','years','minimum_tonnes'}&d['request'].keys()


def test_applicants_eligibility_plan_and_separate_fund_are_different_quantities():
    m=load_portfolio()
    assert assess(m,request(applicant_quantity=40))['conditional_quantity_upper']==83
    d=assess(m,request(eligible_quantity_cap=40,applicant_quantity=40,requested_quantity=100,boiler_fund_krw=20_000_000))
    assert d['conditional_quantity_upper']==33 and d['requested_plan']['quantity']==100
    assert d['requested_plan']['required_support_krw']==60_000_000
    assert [r['gap_krw'] for r in d['requested_plan']['fund_gaps']]==[10_000_000,40_000_000]
    assert d['requested_plan']['eligible_quantity_gap']==60 and not d['applications']['used_as_eligible_cap']


@pytest.mark.parametrize('key,value',[('budget_krw',-1),('eligible_quantity_cap',1.5),('applicant_quantity',True),('reference_scenario_confirmed',False),('unit_support_krw',600000)])
def test_invalid_or_conflicting_design_inputs_are_rejected(key,value):
    with pytest.raises(ValueError):assess(load_portfolio(),request(**{key:value}))


@pytest.mark.parametrize('change',['rate','year','region','source_hash','title','derived'])
def test_resealing_cannot_change_reviewed_reference_or_derived_numbers(change):
    d=assess(load_portfolio(),request())
    if change=='derived':d['conditional_quantity_upper']+=1
    elif change in ('source_hash','title'):d['source_snapshot']['catalog']['sources'][0]['sha256' if change=='source_hash' else 'title']='changed'
    else:d['source_snapshot']['catalog']['boiler']['support'][{'rate':'grant_krw','year':'year','region':'historic_region'}[change]]=1
    d.pop('seal');d['seal']=fingerprint(d)
    with pytest.raises(ValueError):validate(d)


@pytest.mark.parametrize('seed',range(80))
def test_small_declared_resource_bounds_match_independent_exhaustive_counts(seed):
    rng=random.Random(530500+seed);unit=rng.randint(1,900000);total=rng.randint(0,60)*unit+rng.randrange(unit)
    fund=None if seed%3==0 else rng.randint(0,60)*unit+rng.randrange(unit);cap=None if seed%4==0 else rng.randint(0,60)
    d=assess(load_portfolio(),request(budget_krw=total,boiler_fund_krw=fund,eligible_quantity_cap=cap,applicant_quantity=rng.randint(0,80),unit_support_krw=unit,unit_support_basis='user_unit_design'))
    feasible=[q for q in range(62) if q*unit<=total and (fund is None or q*unit<=fund) and (cap is None or q<=cap)]
    assert d['conditional_quantity_upper']==max(feasible)
    assert d['rate']['source_id']=='user_declared_design' and all(r['remainder_krw']>=0 for r in d['fund_ledger'])
