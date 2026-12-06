import pytest
from assistant_support import regions
from clicomap.assistant.language import interpret
from clicomap.assistant.policies import DETAIL_KEYS, proposal_document


def test_gangnam_request_has_no_invented_date_or_strength():
    result = interpret('서울 강남구에서 차량통행을 이틀 간 규제할 때 비용과 건강 편익 알려줘', regions())
    assert result['policy_kind'] == 'vehicle_restriction'
    assert result['fields'] == dict(region='11680', region_name='서울특별시 강남구', days=2)
    assert {'start', 'restriction', 'compliance'} <= set(result['unresolved'])


def test_followup_changes_only_mentioned_condition():
    previous = interpret('서울 강남구 차량규제 2026-11-02부터 이틀 준수율 80%', regions())
    changed = interpret('나흘이면? 준수율을 70%로 바꾸면?', regions(), previous)
    assert changed['fields']['days'] == 4
    assert changed['fields']['compliance'] == 70.
    assert changed['fields']['start'] == '2026-11-02'


def test_ambiguous_district_and_multiple_regions_are_unresolved():
    assert 'region' not in interpret('중구 차량규제 이틀', regions())['fields']
    assert 'region' not in interpret('서울 강남구와 종로구 차량규제 이틀', regions())['fields']


def test_unsupported_policy_does_not_reuse_vehicle_action():
    previous = interpret('서울 강남구 차량규제 이틀 준수율80%', regions())
    changed = interpret('혼잡통행료를 올리고 대중교통을 증편하면?', regions(), previous)
    assert changed['policy_kind'] == 'proposal'
    assert 'compliance' not in changed['fields']
    assert not changed['fields']
    doc = proposal_document(changed['policy_text'], dict.fromkeys(DETAIL_KEYS, ''))
    assert doc['calculable'] is False
    assert doc['text'] == changed['policy_text']
    assert len(doc['required_evidence']) >= 5


@pytest.mark.parametrize('text', ['차량규제 31일', '차량규제 준수율 101%', '차량규제 2026-02-30', '', 'x'*4001])
def test_invalid_slots_rejected(text):
    with pytest.raises(ValueError):
        interpret(text, regions())


def test_explicit_slots_and_compound_policy():
    result = interpret('서울 강남구 차량 제한 2026-11-02 이틀 대상 비중30% 준수율70% 주행감소50% 6시부터 21시 시간대 활동 비중80%', regions())
    assert result['fields']['target_share'] == 30.
    assert result['fields']['restriction'] == 50.
    assert result['fields']['daily_end_hour'] == 21
    assert interpret('차량 규제와 사업장 가동제한', regions())['policy_kind'] == 'proposal'


@pytest.mark.parametrize('calendar',['2025년1월22일','2025 년 1 월 22 일','2025.1.22.','2025-01-22'])
def test_calendar_day_is_not_restriction_duration(calendar):
    result=interpret(f'서울 강남구에서 {calendar}부터 이틀 차량통행을 규제하면?',regions())
    assert result['fields']['start']=='2025-01-22' and result['fields']['days']==2
    only=interpret(f'서울 강남구 {calendar} 차량규제의 공고를 확인해줘',regions())
    assert only['fields']['start']=='2025-01-22' and 'days' not in only['fields']


def test_complete_calendar_ranges_and_conflicting_duration():
    result=interpret('서울 강남구 차량규제 2025년1월22일부터 2025년1월23일까지',regions())
    assert result['fields']['start']=='2025-01-22' and result['fields']['days']==2
    assert interpret('차량규제 2025.1.22.~2025.1.23.',regions())['fields']['days']==2
    for text in ('2025년1월22일부터2025년1월23일까지 사흘 차량규제','2025년1월23일부터2025년1월22일까지 차량규제','차량규제2025년2월30일'):
        with pytest.raises(ValueError):interpret(text,regions())


@pytest.mark.parametrize('partial',['1월22일','22일에','1월 22일부터'])
def test_incomplete_date_never_becomes_duration_or_reuses_old_date(partial):
    previous=interpret('서울 강남구 차량규제 2026-11-02 이틀 준수율80%',regions())
    result=interpret(f'{partial} 준수율70%로 바꾸면?',regions(),previous)
    assert result['fields']['compliance']==70 and 'start' not in result['fields'] and 'days' not in result['fields']
    assert any('완전하지 않은 날짜' in warning for warning in result['warnings'])
    explicit=interpret(f'서울 강남구 {partial} 이틀 차량규제',regions())
    assert explicit['fields']['days']==2 and 'start' not in explicit['fields']


def test_incomplete_date_is_not_completed_by_optional_llm(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'extract',lambda *a:dict(policy_kind='vehicle_restriction',fields=dict(start='2040-01-22',days=22,compliance=70.)))
    result=interpret('서울 강남구에서1월22일 차량규제 준수율70%',regions(),use_llm=True)
    assert result['fields']['compliance']==70 and 'start' not in result['fields'] and 'days' not in result['fields']


def test_observation_date_does_not_become_a_scenario_start_even_with_llm(monkeypatch):
    from clicomap.assistant import provider

    monkeypatch.setattr(provider,'extract',lambda *a:dict(policy_kind='vehicle_restriction',
                        fields=dict(start='2026-08-10',days=5)))
    opening='서울 강남구 승용차 운행제한 시행기간 5일. 교통량 측정일은 2026-08-10입니다.'
    pending=interpret(opening,regions(),use_llm=True)
    assert 'start' in pending['unresolved'] and 'start' not in pending['fields']
    assert pending['fields']['days']==5
    both=interpret(opening+' 시작일은 2027-01-04입니다.',regions(),use_llm=True)
    assert both['fields']['start']=='2027-01-04' and both['fields']['days']==5
    lookup=interpret('서울 강남구 차량규제 이후 실제 공고와 전후 관측을 확인해줘. 관측일 2026-08-10.',regions())
    assert lookup['question_goal']=='historical_review' and lookup['fields']['start']=='2026-08-10'


def test_bounded_historical_purpose_keeps_hypothetical_and_device_questions_separate():
    from clicomap.assistant.language import default_question_goal
    assert default_question_goal('2025년1월22일 비상저감조치의 실제 공고와 전후 관측 알려줘')=='historical_review'
    assert default_question_goal('과거 공고를 참고해서 강남구를 이틀 규제하면 비용은?')=='scenario'
    assert default_question_goal('실제 조리매연 장치의 관측과 포집 조건을 비교해줘')=='scenario'


def previous_scenario():
    return interpret('서울 강남구 2026-11-02부터 이틀 전체 차량 통행규제 대상 비중100% 주행 감소율20% 준수율80%',regions())


@pytest.mark.parametrize('wording',['비상저감조치의 실제 공고와 전후 관측','차량규제의 실제 공고와 전후 관측'])
def test_new_historical_question_does_not_inherit_duration_or_vehicle_assumptions(wording):
    old=previous_scenario()
    result=interpret('서울 강남구에서 2025년1월22일 '+wording+' 비용과 건강편익 알려줘',regions(),old)
    assert result['question_goal']=='historical_review' and result['context']['resolved_mode']=='new'
    assert result['fields']==dict(region='11680',region_name='서울특별시 강남구',start='2025-01-22')
    assert result['context']['inherited_fields']=={} and result['unresolved']==['days']


def test_complete_new_scenario_does_not_fill_gaps_from_an_older_one():
    result=interpret('서울 강남구에서 차량통행을 사흘 규제할 때 비용 알려줘',regions(),previous_scenario())
    assert result['context']['resolved_mode']=='new'
    assert result['fields']['days']==3 and 'start' not in result['fields'] and 'compliance' not in result['fields']


def test_user_can_choose_fresh_or_followup_without_converting_a_different_mechanism():
    old=previous_scenario()
    fresh=interpret('나흘이면?',regions(),old,context_mode='new')
    assert fresh['fields']=={'days':4} and fresh['context']['inherited_fields']=={}
    changed=interpret('차량규제를 나흘로',regions(),old,context_mode='followup')
    assert changed['fields']['start']=='2026-11-02' and changed['fields']['days']==4
    assert changed['context']['inherited_fields']['compliance']==80.
    other=interpret('혼잡통행료와 대중교통 증편',regions(),old,context_mode='followup')
    assert other['policy_kind']=='proposal' and other['context']['resolved_mode']=='new' and not other['fields']
    with pytest.raises(ValueError):interpret('나흘이면?',regions(),context_mode='followup')
    with pytest.raises(ValueError):interpret('나흘이면?',regions(),old,context_mode='invalid')


@pytest.mark.parametrize('text,field,value',[('종로구로 바꾸면?','region','11110'),('화물차로 바꾸면?','target_group','화물차')])
def test_changed_scope_drops_incompatible_unstated_ratios(text,field,value):
    result=interpret(text,regions(),previous_scenario())
    assert result['context']['resolved_mode']=='followup' and result['context']['scope_changed']
    assert result['fields'][field]==value and result['fields']['start']=='2026-11-02'
    assert not {'target_share','restriction','compliance'}&result['fields'].keys()
    assert {'target_share','restriction','compliance'}<=set(result['context']['discarded_inherited_fields'])
    ambiguous=interpret('중구로 바꾸면? 사흘',regions(),previous_scenario())
    assert 'region' not in ambiguous['fields'] and 'compliance' not in ambiguous['fields']


def test_historical_followup_only_inherits_calendar_scope_and_supports_longer_windows():
    old=interpret('서울 강남구 2025년1월1일 실제 비상저감조치 전후 관측90일',regions())
    assert old['fields']['days']==90
    old['fields']['compliance']=80.  # An irrelevant field must not become a historical input.
    result=interpret('나흘이면?',regions(),old)
    assert result['question_goal']=='historical_review' and result['context']['resolved_mode']=='followup'
    assert result['fields']==dict(region='11680',region_name='서울특별시 강남구',start='2025-01-01',days=4)
    assert set(result['context']['inherited_fields'])=={'region','region_name','start'}
    assert interpret('비교기간366일로 변경',regions(),old)['fields']['days']==366
    with pytest.raises(ValueError):interpret('비교기간367일로 변경',regions(),old)
    partial=interpret('1월22일 나흘이면?',regions(),old)
    assert 'start' not in partial['fields'] and partial['fields']['days']==4


def test_optional_llm_gets_no_previous_conditions_for_a_new_historical_question(monkeypatch):
    from clicomap.assistant import provider
    seen=[]
    def extract(text,available,previous):
        seen.append(previous)
        return dict(policy_kind='vehicle_restriction',fields=dict(start='2040-01-22',days=22,compliance=80.))
    monkeypatch.setattr(provider,'extract',extract)
    result=interpret('서울 강남구 2025년1월22일 실제 비상저감조치의 전후 관측 알려줘',regions(),previous_scenario(),use_llm=True)
    assert seen==[None] and result['interpreter']=='openai'
    assert result['fields']['start']=='2025-01-22' and 'days' not in result['fields'] and 'compliance' not in result['fields']


def test_optional_llm_cannot_change_unmentioned_followup_slots(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'extract',lambda *a:dict(policy_kind='vehicle_restriction',fields=dict(days=4,start='2040-01-01',compliance=10.)))
    result=interpret('나흘이면?',regions(),previous_scenario(),use_llm=True)
    assert result['fields']['days']==4 and result['fields']['start']=='2026-11-02' and result['fields']['compliance']==80.
