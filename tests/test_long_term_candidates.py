from copy import deepcopy
import numpy as np
import pandas as pd
import pytest
from clicomap.planning.drafts import new_draft
from clicomap.planning.long_term_candidates import explore,apply
from clicomap.planning.comparison import calculate_project
from clicomap.planning.contracts import PlanningInputs


@pytest.fixture
def search_inputs():
    draft=new_draft('emissions','11110',2023,project_kind='long_term')
    draft.update(year=2024,end_year=2025)
    capss=pd.DataFrame(dict(sgg_code='11110',year=2023,sector=['도로이동오염원','에너지산업 연소','제조업 연소','생산공정'],nox_tpy=[100.,10.,20.,30.]))
    config=dict(kinds=['ev_transition','industrial_control'],budget=50.,full_costs=dict(ev_transition=100.,industrial_control=80.),source='synthetic period-total costs')
    return draft,capss,config


def test_grid_reconciles_physical_engine_and_does_not_mutate_plans(search_inputs):
    draft,capss,config=search_inputs;original=deepcopy(draft)
    result=explore(draft,capss,config,{})
    assert len(result['candidates'])==25 and draft==original
    best=next(r for r in result['candidates'] if r['candidate_id']==result['best_id'])
    assert best['public_outlay']<=50 and best['reduction_tonnes']==max(r['reduction_tonnes'] for r in result['candidates'] if r['feasible'])
    edges=pd.DataFrame({'source_sgg':pd.Series(dtype=str),'receptor_sgg':pd.Series(dtype=str),
        'distance_km':pd.Series(dtype=float),'bearing_deg':pd.Series(dtype=float),'adjacent':pd.Series(dtype=bool)})
    for row in [result['candidates'][6],result['candidates'][12],result['candidates'][-1]]:
        current=deepcopy(draft);current['plans']['A']=row['policies']
        records,_=calculate_project(current,PlanningInputs(('11110',),{},capss,edges,None))
        assert -records[0]['delta_emission_tonnes']==pytest.approx(row['reduction_tonnes'],abs=1e-10)
    b=apply(draft,result,best['candidate_id'],'B',capss,{})
    assert not b['plans']['A'] and b['b_enabled'] and b['plans']['B']
    assert b['decision_review']['budget_outlay']['B']==best['public_outlay']
    assert draft==original


def test_missing_cost_zero_budget_stale_and_tampered_results(search_inputs):
    draft,capss,config=search_inputs
    missing=deepcopy(config);missing['full_costs']['ev_transition']=None
    with pytest.raises(ValueError,match='공공 지출'):explore(draft,capss,missing)
    config['budget']=0.;result=explore(draft,capss,config)
    best=next(r for r in result['candidates'] if r['candidate_id']==result['best_id'])
    assert not best['policies'] and best['public_outlay']==best['reduction_tonnes']==0
    altered=deepcopy(result);altered['candidates'][0]['reduction_tonnes']=999.
    with pytest.raises(ValueError,match='원 계산'):apply(draft,altered,best['candidate_id'],'A',capss)
    draft['year']=2025
    with pytest.raises(ValueError,match='바뀌었습니다'):apply(draft,result,best['candidate_id'],'A',capss)
    draft,capss,config=search_inputs
    capss.loc[2,'nox_tpy']=np.nan
    with pytest.raises(ValueError,match='배출자료'):explore(draft,capss,config)
