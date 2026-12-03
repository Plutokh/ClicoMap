from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.emission_review_question import CRITERION,VIEW
from clicomap.assistant.provider import Connection
from clicomap.assistant.short_comparison import INDUSTRY,VEHICLE
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.emission_review import columns,scope_for
from test_comparison_focus_return import FOCUS,case
from test_pair_assessment_calendar import accepted,scenario


@pytest.fixture
def saved(case,accepted):
    original,resources=case
    state=ask(resources,'사업장 PM2.5 10%를 적용해줘.',original,llm=True)
    assert state['result'] and state['result']['document']['primary_pollutant']=='NOx'
    return state,resources


def ask(resources,text,previous=None,*,llm=False):
    return respond(previous,text,resources,today='2026-12-03',use_llm=llm,
                   config=Connection('','','') if llm else None)


@pytest.mark.parametrize('text',[
    'PM2.5 결과도 보여줘.',
    'PM2.5 직접 배출 감축량도 같이 보고 싶어.',
    '방금 계산의 PM2.5 감축량만 보여줘.',
    'PM2.5 수치만요.',
])
def test_clear_lookup_reads_the_same_sealed_record_without_running_the_solver(saved,accepted,monkeypatch,text):
    before,resources=saved
    original=deepcopy(before)

    def forbidden(*args,**kwargs):
        pytest.fail('A lookup must not run the calculation engine')

    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',forbidden)
    after=ask(resources,text,before,llm=True)
    assert after['interpreter']=='compatible_llm' and after['extraction']['read_only']
    assert after['extraction']['applied_fields']=={}
    for key in ('fields','result','history','question'):
        assert after[key]==original[key]
    assert after['result_revision']==original['revision']
    assert calculation_source(after)==calculation_source(original)
    assert scope_for(after,after['result'])['species']==['PM2.5']
    assert '600kg' in after['messages'][-1]['content'] and '1,000kg' in after['messages'][-1]['content']


def test_lookup_can_add_a_pollutant_and_filter_the_candidate_after_reload(saved,accepted):
    before,resources=saved
    viewed=ask(resources,'PM2.5 결과도 보여줘.',before,llm=True)
    history=HistoryStore()
    owner,thread=new_id(),new_id()
    history.save(owner,thread,viewed,{},viewed['messages'])
    viewed=history.load(owner,thread)['state']
    both=ask(resources,'NOx도요.',viewed,llm=True)
    one=ask(resources,'사업장만요.',both,llm=True)
    assert one['result']==before['result'] and one['result_revision']==before['revision']
    assert one['interpreter']=='compatible_llm'
    scope=scope_for(one,one['result'])
    assert scope['ids']==[INDUSTRY] and scope['species']==['PM2.5','NOx']
    inputs,equations,outputs=columns(one['result'],scope)
    assert [entry.label for entry in inputs]==[entry.label for entry in equations]==[entry.label for entry in outputs]
    assert '1,095 × (2/365) × 10 ÷ 100' in equations[0].expression
    assert outputs[0].expression=='0.6 t' and outputs[1].expression=='0.9 t'


@pytest.mark.parametrize(('choice','changed'),[('첫 번째로요.',False),('두 번째로요.',True),(VIEW,False),(CRITERION,True)])
def test_short_ambiguous_turn_requires_the_role_and_keeps_the_original_meaning(saved,accepted,choice,changed):
    before,resources=saved
    request='그럼 PM2.5로요.'
    focused=ask(resources,request,before,llm=True)
    assert focused['result']==before['result']
    assert focused['clarification']['choices']==[VIEW,CRITERION]
    history=HistoryStore()
    owner,thread=new_id(),new_id()
    history.save(owner,thread,focused,{},focused['messages'])
    result=ask(resources,choice,history.load(owner,thread)['state'],llm=True)
    assert not result['clarification'] and result['interpreter']=='compatible_llm'
    if changed:
        assert result['result']['document']['primary_pollutant']=='PM2.5'
        proof={row['key']:row for row in calculation_source(result)['confirmed_inputs']}
        assert proof['primary_pollutant']['quote']==request
        assert proof['primary_pollutant']['context_quotes']==[choice]
    else:
        assert result['result']==before['result']
        assert scope_for(result,result['result'])['species']==['PM2.5']


def test_view_does_not_clear_an_unresolved_model_input_or_invent_a_matching_record(saved):
    before,resources=saved
    resources['regions'].append(dict(code='26350',name='부산광역시 해운대구'))
    before={**before,'clarification':dict(prompt='대안의 일 운영비를 알려주세요.',choices=[],reason='운영비 확인 중'),
            'pending_recheck':dict(keys=['operating'],prompt='대안의 일 운영비를 알려주세요.',origin='model_missing_input')}
    for text,expected in [('PM2.5 결과도 보여줘.','600kg'),
                         ('부산 해운대구 PM2.5 결과를 보여줘.','요청하신 지역의 계산 기록'),
                         ('2028년 1월 5일 PM2.5 수치를 알려줘.','요청하신 날짜의 계산 기록'),
                         ('2026-11-16 PM2.5 수치를 알려줘.','전체의 합계')]:
        state=ask(resources,text,before)
        assert state['result']==before['result']
        assert state['clarification']==before['clarification'] and state['pending_recheck']==before['pending_recheck']
        assert expected in state['messages'][-1]['content']


def test_pollutant_and_rate_changes_still_use_the_calculation_path(saved,accepted):
    before,resources=saved
    changed=ask(resources,'PM2.5를 기준으로 바꾸고 사업장 PM2.5 직접 배출 순감축률은 12%로 적용해줘.',before,llm=True)
    assert not changed['clarification']
    assert changed['result']['document']['primary_pollutant']=='PM2.5'
    assert changed['result']['document']['candidates'][1]['reductions']['PM2.5']==pytest.approx(.72)
    assert changed['result']['document']['candidates'][0]['id']==VEHICLE
    assert changed['result']!=before['result']


def test_timeout_still_allows_lookup_of_validated_saved_values(saved,monkeypatch):
    before,resources=saved
    def fail(*args,**kwargs):
        raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',fail)
    after=ask(resources,'PM2.5 감축량만 보여줘.',before,llm=True)
    assert after['interpreter']=='local_fallback'
    assert after['result']==before['result']
    assert '600kg' in after['messages'][-1]['content']


def test_lookup_from_history_does_not_replace_a_pending_criterion_calculation(case,accepted,monkeypatch):
    from clicomap.assistant.grounded_reply import saved_result_projection

    original,resources=case
    pending=ask(resources,FOCUS,original,llm=True)
    assert not pending['result'] and pending['pending_recheck']['keys']==['industrial_pm25_pct']
    with monkeypatch.context() as scoped:
        scoped.setattr('clicomap.planning.integrated_policy.assess',lambda *args,**kw:pytest.fail('Old record was recalculated'))
        view=ask(resources,'직전 계산의 NOx 감축량만 보여줘.',pending,llm=True)
        assert not view['result'] and view['fields']==pending['fields']
        assert view['clarification']==pending['clarification'] and view['pending_recheck']==pending['pending_recheck']
        assert view['interpreter']=='compatible_llm'
        assert '900kg' in view['messages'][-1]['content']
        assert saved_result_projection(view)['result']==original['result']
        filtered=ask(resources,'사업장만요.',view,llm=True)
        assert filtered['clarification']==pending['clarification']
        assert scope_for(filtered,original['result'])['ids']==[INDUSTRY]
    done=ask(resources,'10%로요.',filtered,llm=True)
    assert done['result']['document']['primary_pollutant']=='PM2.5'
    assert done['result']['document']['candidates'][1]['reductions']['PM2.5']==pytest.approx(.6)


def test_explicit_record_number_filters_that_record_even_if_another_calculation_is_current(saved,accepted):
    from clicomap.assistant.grounded_reply import saved_result_projection

    original,resources=saved
    current=ask(resources,FOCUS,original,llm=True)
    assert current['result']['document']['primary_pollutant']=='PM2.5'
    revision=original['revision']
    viewed=ask(resources,f'계산 기록 #{revision} PM2.5 결과만 보여줘.',current,llm=True)
    assert viewed['result']==current['result']
    assert saved_result_projection(viewed)['result']==original['result']
    additional=ask(resources,'NOx도요.',viewed,llm=True)
    assert scope_for(additional,original['result'])['species']==['PM2.5','NOx']
    absent=ask(resources,'계산 기록 #99999 PM2.5 결과만 보여줘.',current,llm=True)
    assert absent['result']==current['result'] and '찾지 못했습니다' in absent['messages'][-1]['content']
