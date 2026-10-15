"""Scope, missingness, transfers and unit checks for evidence-backed costs."""
import pytest
from clicomap.planning.evidence_costs import evaluate_cost_ledger, quantity_cost


def row(category, amount, **extra):
    return dict(id=category,overlap_group=category,category=category,amount_krw=amount,
        region='11110',period='2025-01-22',price_year=2025,basis='incremental_total',
        source='synthetic test evidence',stage='settlement',**extra)


def evaluate(entries,required=None):
    return evaluate_cost_ledger(entries,region='11110',period='2025-01-22',price_year=2025,
        required_categories=required or ['public_resource','public_transfer','private_resource','time_loss'])


def test_fiscal_and_resource_totals_exclude_transfer_double_counting():
    result=evaluate([row('public_resource',100),row('public_transfer',50),
        row('private_resource',200,subsidy_basis='gross_resource'),row('time_loss',30)])
    assert result['fiscal_outlay_krw']==150
    assert result['covered_resource_cost_krw']==330
    assert result['social_welfare_total_krw'] is None
    assert result['complete_declared_scope']


def test_missing_is_not_zero_and_budget_is_not_actual_payment():
    public=row('public_resource',100);public['stage']='budget'
    result=evaluate([public,row('public_transfer',0,zero_reason='No transfer in this test'),row('time_loss',None)])
    assert result['fiscal_outlay_krw']==100
    assert result['covered_resource_cost_krw'] is None and result['missing']
    assert result['categories_krw']['private_resource'] is None
    assert result['categories_krw']['time_loss'] is None
    assert result['actual_public_payment_only'] is False
    with pytest.raises(ValueError,match='Zero'):evaluate([row('public_resource',0)])


@pytest.mark.parametrize('field,value',[('region','26110'),('period','2025'),('price_year',2023),('basis','annual_budget')])
def test_incompatible_scope_and_unstated_allocation_are_rejected(field,value):
    entry=row('public_resource',100);entry[field]=value
    with pytest.raises(ValueError):evaluate([entry])


def test_overlap_and_net_subsidy_resource_cost_are_rejected():
    entry=row('public_resource',100)
    with pytest.raises(ValueError,match='overlapping'):evaluate([entry,entry])
    with pytest.raises(ValueError,match='gross'):evaluate([row('private_resource',100,subsidy_basis='net_of_subsidy')])
    with pytest.raises(ValueError,match='units'):quantity_cost(10,23528,quantity_unit='person_hour',rate_unit='vehicle_hour')
    assert quantity_cost(10,23528,quantity_unit='vehicle_hour',rate_unit='vehicle_hour')==235280


def test_settlement_can_establish_outlay_without_proving_resource_classification():
    result=evaluate([row('public_unclassified',214000000)],required=['public_unclassified'])
    assert result['fiscal_outlay_krw']==214000000
    assert result['covered_resource_cost_krw'] is None
    assert result['actual_public_payment_only']
    assert 'public_resource_vs_transfer_classification' in result['missing']
