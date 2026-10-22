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
