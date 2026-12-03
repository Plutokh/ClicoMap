import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.lez_window import OFFICIAL, REGISTER, source_data
from clicomap.reporting.lez_window import columns


REGIONS = [{'code':code,'name':f'경기도 수원시 {district}'}
           for code,district in zip(('41111','41113','41115','41117'),('장안구','권선구','팔달구','영통구'),strict=True)]
REGIONS += [{'code':'11680','name':'서울특별시 강남구'}]
INTRO = '경기 수원시입니다. 도심 저배출구역을 평일 전일에서 출퇴근 시간에만 운영하는 안을 검토합니다. '
QUESTION = '현행과 시간 제한 축소의 통행 변화와 감축량을 같은 구간에서 계산해주세요.'
HOURS = '시간 범위는 아침 7~9시와 저녁 5~7시입니다.'
SITE = '인계사거리 공개 교통량 적용'
RESPONSE = '대상 통행 비중 10%, 순미통과율 40%입니다.'
EMISSIONS = '같은 제한 구간 길이 2km, 규제 대상 평균 NOx 계수 5g/km입니다.'
EXCEPTION = '상업 차량을 예외로 두면 절감되는 통행 중 얼마나 빠지나요?'
CLASSES = '차종별 변화와 도로 전체 유량 차이를 함께 비교해주세요.'
BASIS = '자동차 등록자료만 있고 실제 주행 로그가 없을 때 적용한 가정을 보여주세요.'


def ask(*questions,state=None,**kwargs):
    for text in questions:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)
        assert state['route']=='lez_window'
    return state


def work(state):
    return state['result']['document']['work']


def test_observation_windows_and_direct_nox_are_separate_and_replayable():
    start = ask(INTRO+QUESTION)
    assert start['pending_recheck']['keys']==['peak']
    hours = ask(HOURS,state=start)
    assert SITE in hours['clarification']['choices']
    observed = ask(SITE,state=hours)
    assert work(observed)['counts']==dict(base=108163,peak=26253)
    assert observed['result']['metrics'][2]['value']==81910
    assert work(observed)['estimates']=={}
    checks = {field.key:(value,basis) for field,value,basis in checklist(observed,REGIONS)}
    assert checks['peak_count']==(26253,'공개 영상 관측의 해당 정각 구간 합계')
    assert checks['biz'][0] is None
    result = observed['result']
    assert {row['시작 시각'] for row in result['tables']['시간별 관측'] if row['출퇴근안 포함']}=={'07:00','08:00','17:00','18:00'}
    inputs,equations,results = columns(result)
    assert any('108,163 대' in row.expression and '26,253 대' in row.expression for row in inputs)
    assert equations[1].expression=='6,428 + 7,177 + 6,341 + 6,307 = 26,253 대'
    assert results[1].expression=='26,253 대'
    calculated = ask(RESPONSE,EMISSIONS,state=observed)
    data = work(calculated)
    assert data['estimates']['base']['nox']==pytest.approx(43.2652)
    assert data['estimates']['peak']['nox']==pytest.approx(10.5012)
    package = exports(calculated['result'])
    assert validate_result(json.loads(package['json']))==calculated['result']
    assert '1,050.12 × 2 × 5 ÷ 1,000' in package['html']
    official = ask(OFFICIAL,state=calculated)
    source = source_data()
    assert work(official)['counts']==dict(base=sum(source['sites']['인계사거리']['hourly'][6:21]),peak=26253)
    assert len(source['sites'])==13 and len(source['excluded'])==5
    assert any('공표 시간' in row['basis'] for row in official['result']['inputs'])


def test_exception_is_pending_until_scope_compatible_inputs_are_supplied():
    calculated = ask(INTRO+QUESTION,HOURS,SITE,RESPONSE,EMISSIONS)
    pending = ask(EXCEPTION,state=calculated)
    assert pending['pending_recheck']['keys']==['biz']
    assert REGISTER in pending['clarification']['choices']
    for arm in work(pending)['estimates'].values():
        assert {'nox','road_after','after_exception'}.isdisjoint(arm)
    assert any('예외 적용 전' in row['label'] for row in pending['result']['metrics'])
    applied = ask(REGISTER,state=pending)
    data = work(applied)
    expected_share = 38293/601037
    assert data['biz']==pytest.approx(expected_share)
    assert data['estimates']['peak']['business_loss']==pytest.approx(1050.12*expected_share)
    assert data['estimates']['peak']['nox_exception']==pytest.approx(10.5012*(1-expected_share))
    classes = ask(CLASSES,state=applied)
    table = classes['result']['tables']['차종별 통행과 도로 합계']
    assert '등록 비중' in work(classes)['share_basis']
    assert table[0]['시간 축소에 따른 통행 증가']==pytest.approx(3276.4*(1-expected_share))
    assert sum(row['시간 축소에 따른 통행 증가'] for row in table[1:])==pytest.approx(table[0]['시간 축소에 따른 통행 증가'])
    direct = ask('해당 구간을 피할 통행 중 사업용 비중 25%. 승용 통행 비중 70%, 승합 통행 비중 10%, 화물 통행 비중 18%, 특수 통행 비중 2%.',state=classes)
    assert work(direct)['share_basis']=='직접 입력 통행 비중'
    assert work(direct)['estimates']['base']['business_loss']==pytest.approx(4326.52*.25)


def test_registry_explanation_does_not_apply_the_proxy_automatically():
    explained = ask(INTRO+BASIS)
    assert work(explained)['biz'] is None and not work(explained)['share']
    assert explained['result']['metrics'][0]['value']==pytest.approx(100*38293/601037)
    assert any('601,037 대' in row.expression and '38,293 대' in row.expression for row in columns(explained['result'])[0])
    assert '등록 구성' in explained['clarification']['prompt']
    selected = ask(REGISTER,state=explained)
    assert selected['pending_recheck']['keys']==['peak']
    after_counts = ask(BASIS,state=ask(INTRO+QUESTION,HOURS,SITE))
    assert after_counts['result']['metrics'][0]['value']==pytest.approx(100*38293/601037)
    assert after_counts['pending_recheck']['keys']==['composition']


def test_missing_or_inconsistent_observations_require_two_same_site_counts():
    no_place = ask(INTRO.split('. ',1)[1]+QUESTION)
    assert no_place['pending_recheck']['keys']==['place']
    located = ask('경기 수원시',HOURS,state=no_place)
    assert SITE in located['clarification']['choices']
    conflict = ask('벌터교차로 공개 교통량 적용',state=located)
    assert work(conflict)['counts']=={} and '표와 본문' in conflict['clarification']['prompt']
    one = ask('기준안 통행량 500대.',state=conflict)
    assert work(one)['counts']=={} and one['pending_recheck']['keys']==['peak_count']
    both = ask('120대',state=one)
    assert work(both)['counts']==dict(base=500,peak=120)
    assert work(both)['source']=='direct'
    shifted = ask('출퇴근안 시간 오전 8~10시와 오후 5~7시.',state=both)
    assert 'base_count' in shifted['fields'] and 'peak_count' not in shifted['fields']
    assert work(shifted)['counts']=={}
    region = ask('서울 강남구로 변경해줘.',state=ask(SITE,REGISTER,state=located))
    assert region['fields']['place']['code']=='11680'
    assert not {'site','register'}&region['fields'].keys()
    assert not work(region)['counts'] and not region['clarification']['choices']
    district = ask('경기 수원시 영통구로 바꿔줘.',state=located)
    assert not district['clarification']['choices']
    bad_site = ask(SITE,state=district)
    assert '수원시 범위' in bad_site['clarification']['prompt'] and 'site' not in bad_site['fields']


def test_invalid_time_edit_and_unconfirmed_llm_cannot_replace_prior_result(monkeypatch):
    from clicomap.assistant import provider

    observed = ask(INTRO+QUESTION,HOURS,SITE)
    invalid = ask('출퇴근안 시간 오전 7~9시와 오전 8~10시.',state=observed)
    assert '겹칩니다' in invalid['clarification']['prompt']
    assert invalid['fields']==observed['fields'] and invalid['result']==observed['result']
    seen = []

    def choose(_,payload,_schema,**_options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        seen.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']][:-1]}

    monkeypatch.setattr(provider,'request_json',choose)
    held = ask(RESPONSE,state=observed,use_llm=True,config=object())
    assert 'validation_feedback' in seen[1]
    assert held['extraction']['interpreter']=='llm_rejected'
    assert held['fields']==observed['fields'] and held['result']==observed['result']
