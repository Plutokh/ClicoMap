"""Context support, signed source differences and non-causal activity transfers."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json
from pathlib import Path

import pytest

from clicomap.data_access.farm_interventions import load_farm_interventions
from clicomap.planning.farm_interventions import assess,example_request,ventilation_case
from clicomap.planning.documents import dumps
from clicomap.reporting.farm_interventions import html_report,csv_report
from clicomap.assistant.farm_flux import is_candidate


def transfer_request(**changes):
    return dict(example_request(),transfer=True,target_season='summer',heads=240,hours=336.,
                context_note='같은 계절 조건을240두·14일 유지하는 설명용 가정',**changes)


def test_sources_and_contexts_preserve_observed_reversal_n_and_conflicting_summaries():
    data=load_farm_interventions();cases={x['id']:x for x in data['records']['cases']}
    assert len(cases)==5 and data['audit']['daily_cases']==2 and data['audit']['ventilation_bins']==3
    assert cases['fall-daily']['control_n']==14 and cases['fall-daily']['treatment_n']==13
    assert cases['summer-daily']['control_mean']==25.9 and cases['summer-daily']['treatment_mean']==33.7
    assert cases['fall-daily']['other_reported_reduction']['abstract_mean_pct']==49.
    assert cases['fall-daily']['published_reduction_pct']==53.3
    assert cases['summer-daily']['published_reduction_pct']==-31.
    assert cases['summer-daily']['context']['recharge_liquid_day7']['nh4_n_mg_l']==1860
    assert data['records']['common']['actual_installation_paid_krw'] is None
    root=Path(__file__).resolve().parents[1]
    for s in data['manifest']['sources']:
        p=root/s['path']
        if p.exists():
            assert sha256(p.read_bytes()).hexdigest()==s['sha256']


def test_reference_only_signed_rates_and_no_hidden_period_total():
    data=load_farm_interventions();r=example_request();before=deepcopy(data)
    summer=assess(data,r);r['record_id']='fall-daily';fall=assess(data,r)
    assert summer['result']['difference_g_head_h']==pytest.approx(-7.8/24)
    assert fall['result']['difference_g_head_h']==pytest.approx(7.2/24)
    assert summer['result']['ratio_of_displayed_means_reduction_pct']==pytest.approx((1-33.7/25.9)*100)
    assert summer['result']['transfer_state']=='not_requested'
    assert summer['result']['difference_transfer_kg'] is None
    assert data==before
    assert summer['result']['health_benefit_krw'] is None
    assert fall['result']['whole_chain_nh3_reduction_kg'] is None


@pytest.mark.parametrize('flow,expected',[(20.,'fall-q20-25'),(25.,'fall-q20-25'),(50.,'fall-q50-55'),
    (55.,'fall-q50-55'),(70.,'fall-q70-78'),(78.,'fall-q70-78'),(0.,None),(30.,None),(60.,None),(125.,None),(None,None)])
def test_closed_bins_with_gaps_and_no_extrapolation(flow,expected):
    case=ventilation_case(load_farm_interventions(),flow)
    assert (None if case is None else case['id'])==expected


def test_activity_transfer_is_explicit_signed_linear_scaling_not_actual_total():
    data=load_farm_interventions();r=transfer_request();before=deepcopy(r)
    d=assess(data,r)
    assert d['result']['transfer_state']=='conditional_proxy'
    assert d['result']['control_transfer_kg']==pytest.approx(25.9*240*14/1000)
    assert d['result']['difference_transfer_kg']==pytest.approx(-26.208)
    r['heads']=480
    assert assess(data,r)['result']['difference_transfer_kg']==pytest.approx(d['result']['difference_transfer_kg']*2)
    assert d['request']==before
    assert d['result']['causal_policy_reduction_kg'] is None
    assert d['result']['actual_incremental_om_paid_krw'] is None


@pytest.mark.parametrize('changes',[{'target_season':'winter'},{'target_season':'autumn'},{'target_season':None},{'heads':None},{'hours':None}])
def test_unsupported_context_returns_reference_but_no_transferred_mass(changes):
    r=transfer_request();r.update(changes)
    d=assess(load_farm_interventions(),r)
    assert d['result']['transfer_state']=='outside_support'
    assert d['result']['difference_transfer_kg'] is None and d['issues']
    assert d['result']['treatment_reported_mean']==33.7


def test_bin_transfer_requires_same_selected_range_and_preserves_hour_units():
    data=load_farm_interventions();r=transfer_request()
    r.update(record_id='fall-q50-55',target_season='autumn',flow_m3_h_head=52.,heads=100,hours=2.)
    d=assess(data,r)
    assert d['result']['difference_transfer_kg']==pytest.approx((.63-.27)*100*2/1000)
    assert d['selected_case']['original_unit']=='g/두/h'
    for flow in [None,30.,70.,125.]:
        r['flow_m3_h_head']=flow
        blocked=assess(data,r)
        assert blocked['result']['difference_transfer_kg'] is None and blocked['issues']


@pytest.mark.parametrize('changes',[{'confirmed':False},{'transfer':1},{'record_id':'missing'},{'extra':1},
    {'heads':True},{'heads':1.5},{'hours':float('nan')},{'hours':8761.},{'hours':0.},
    {'flow_m3_h_head':-1.},{'target_season':'rainy'}])
def test_invalid_request(changes):
    r=example_request();r.update(changes)
    with pytest.raises(ValueError):
        assess(load_farm_interventions(),r)


def test_inactive_transfer_inputs_and_daily_flow_cannot_be_silently_used():
    data=load_farm_interventions();r=example_request();r['heads']=240
    with pytest.raises(ValueError,match='비워'):
        assess(data,r)
    r=transfer_request();r['flow_m3_h_head']=125.
    with pytest.raises(ValueError,match='단일 환기량'):
        assess(data,r)
    r=transfer_request();r['context_note']=''
    with pytest.raises(ValueError,match='전용 근거'):
        assess(data,r)


@pytest.mark.parametrize('scenario',[example_request(),transfer_request()])
def test_reports_replay_after_sorted_json_and_escape_untrusted_text(scenario):
    scenario=deepcopy(scenario);scenario['question']='=1+1 <script>alert(1)</script>'
    d=assess(load_farm_interventions(),scenario);restored=json.loads(dumps(d))
    assert html_report(d)==html_report(restored)
    assert csv_report(d)==csv_report(restored)
    assert '<script>alert(1)</script>' not in html_report(d)
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html_report(d)
    rows=list(csv.reader(io.StringIO(csv_report(d).removeprefix('\ufeff'))))
    assert json.loads(rows[1][2])==d
    assert all(not r[2].startswith(('=','+','-','@')) for r in rows[1:])


def test_export_replay_and_question_candidate():
    d=json.loads(Path('data/farm_interventions/2026-10-24/farm-intervention-review.json').read_text(encoding='utf-8'))
    assert assess(load_farm_interventions(),d['request'])==d
    assert is_candidate('액비순환의 계절별 암모니아 배출을 알려줘')
    assert is_candidate('액비 순환 설비 비용을 알려줘')
    assert is_candidate('피트 순환 설치 효과를 검토해줘')
    assert is_candidate('ATAD의 ammonia가 아니라 NH3 배출을 검토해줘')
    assert not is_candidate('암모니아 선박 연료 전환')
