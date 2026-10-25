"""Question coverage must not turn observations or partial costs into policy effects."""
from copy import deepcopy
import pytest
from assistant_support import spec,inputs
from planning_support import synthetic_question_history
from clicomap.assistant.engine import evaluate_request
from clicomap.planning.question_requirements import (TARGETS,validate_targets,infer_targets,history_answer_scope,road_answer_scope,road_preflight)


@pytest.mark.parametrize('invalid',[[],['unknown'],['health','health'],'health',[None],None])
def test_targets_are_explicit_bounded_and_nonduplicated(invalid):
    with pytest.raises(ValueError):validate_targets(invalid)


def test_local_suggestions_are_not_complete_semantic_claims_or_foreign_word_matches():
    assert infer_targets('강남구 차량규제의 비용과 건강편익')==['public_cost','health']
    assert infer_targets('과거 실측과 정책 PM2.5 농도 및 B/C')==['observations','ambient_pm25','investment']
    assert infer_targets('ABC 장치')==['observations']
    assert validate_targets(['health','observations'])==['observations','health']


@pytest.mark.parametrize('valid,expected',[(4,'available'),(2,'partial'),(0,'missing')])
def test_history_is_only_a_context_for_requested_effects(valid,expected):
    history=synthetic_question_history(valid_days=valid);before=deepcopy(history)
    scope=history_answer_scope(history,list(TARGETS));items={row['target']:row for row in scope['items']}
    assert items['observations']['status']==expected
    assert all(items[key]['status']=='missing' for key in TARGETS if key!='observations')
    assert '인과효과' in items['ambient_pm25']['finding']
    assert '같은 사업의 비용' in items['public_cost']['finding']
    assert history==before and scope['request_scope']==dict(region='11680',start='2025-01-01',days=4)
    assert 'source_snapshot' in items['observations']['evidence_refs']
    assert '선택한 관측 조회' in items['observations']['boundary'] and '정책 요청과' not in items['observations']['boundary']


def test_real_result_zero_cost_is_conditional_not_missing_and_no_social_bc():
    request=spec()|dict(cost_fixed=0.,cost_daily=0.,cost_source='추가공공지출0의합성사유')
    result=evaluate_request(request,inputs());before=deepcopy(result)
    items={row['target']:row for row in road_answer_scope(result,list(TARGETS))['items']}
    assert items['emissions']['status']=='conditional' and '0.8 t' in items['emissions']['finding']
    assert items['public_cost']['status']=='conditional' and '0 백만원' in items['public_cost']['finding']
    assert '공공 집행비만' in items['public_cost']['boundary']
    assert items['health']['status']==items['ambient_pm25']['status']==items['investment']['status']=='missing'
    assert result==before


def test_health_reference_can_exist_without_a_validated_policy_response_or_bc():
    result=evaluate_request(spec()|dict(health_mode='illustrative'),inputs())
    items={row['target']:row for row in road_answer_scope(result,['health','ambient_pm25','investment'])['items']}
    assert items['health']['status']=='conditional' and '선형 농도환산 가정' in items['health']['boundary']
    assert items['ambient_pm25']['status']==items['investment']['status']=='missing'


@pytest.mark.parametrize('change',[{},dict(region='11110'),dict(start='2026-11-03'),dict(days=1)])
def test_history_scope_must_match_policy_scope_before_observation_is_attached(change):
    request=spec();history=synthetic_question_history(region=change.get('region',request['region']),
        start=change.get('start',request['start']),days=change.get('days',request['days']))
    row=road_answer_scope(evaluate_request(request,inputs()),['observations'],history)['items'][0]
    assert row['status']==('context_only' if change else 'available')
    assert ('일치합니다' in row['boundary'])==(not change)
    assert '정책 효과' in row['boundary']


def test_preflight_never_certifies_data_or_success_and_does_not_treat_zero_as_blank():
    request=spec()|dict(cost_fixed=0.,cost_daily=None,health_mode='none');before=deepcopy(request)
    rows={row['target']:row for row in road_preflight(request,list(TARGETS))['items']}
    assert rows['emissions']['status']=='needs_inputs'
    assert rows['public_cost']['status']=='needs_inputs'
    assert '일당 운영비' in rows['public_cost']['finding'] and '준비비' not in rows['public_cost']['finding']
    assert rows['health']['status']=='missing' and '선택되지' in rows['health']['finding']
    assert rows['ambient_pm25']['status']=='missing' and rows['investment']['status']=='missing'
    assert request==before


def test_answer_producer_is_in_the_historical_revision_and_source_contract():
    from clicomap.data_access.question_history import revisions,answer_scope_source,ANSWER_CODE
    paths={str(row[0]).replace('\\','/') for row in revisions()}
    assert all(any(path.endswith(name) for path in paths) for name in ANSWER_CODE)
    source=answer_scope_source()
    assert source['contract_version']==1 and set(source['code_sha256'])==set(ANSWER_CODE)
    assert all(len(value)==64 for value in source['code_sha256'].values())


@pytest.mark.parametrize('fault',['data_status','missing_status','negative','nonfinite','duplicate'])
def test_coverage_rejects_metrics_that_overstate_their_evidence(fault):
    result=evaluate_request(spec(),inputs());metric=next(m for m in result['metrics'] if m['key']=='public_cost')
    if fault=='data_status':metric['status']='data'
    if fault=='missing_status':metric['status']='missing'
    if fault=='negative':metric['value']=-1
    if fault=='nonfinite':metric['value']=float('inf')
    if fault=='duplicate':result['metrics'].append(deepcopy(metric))
    with pytest.raises(ValueError):road_answer_scope(result,['public_cost'])
