import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calculation_record import build
from fiscal_support import resources


INTRO = '경기 성남시입니다. 저소득층 보일러 사업의 시비 한도를 검토하고 있습니다. '
QUESTION = INTRO+'가구당 60만원, 시비 9천만원에서 물량을 계산해주세요.'
CORRECTION = '예산 9천만원이 아니라 1억2천만원이고 지원 단가는 같아요. 다시 보면 몇 가구인가요?'
COMPARE = '기준과 이번 결과의 예산과 지원대수 차이를 나란히 보고 싶어요.'


@pytest.fixture
def ask():
    r = resources()
    r['regions'] += [dict(code=code,name=name) for code,name in (
        ('41135','경기도 성남시분당구'),('41133','경기도 성남시중원구'),('30200','대전광역시 유성구'),
        ('44270','충청남도 당진시'),('30110','대전광역시 동구'),
    )]
    return lambda text,state=None,**options:respond(state,text,r,today='2026-11-21',**options)


def test_city_amount_confirmation_edits_and_read_only_stage_keep_saved_results(ask):
    pending = ask(QUESTION)
    assert pending['result'] is None and pending['fields']['city_budget_krw']==90_000_000
    assert '600,000원은 시비 부담액인가요' in pending['clarification']['prompt']
    base = ask('시비 부담액입니다.',pending)
    assert validate_result(base['result'])['metrics'][0]['value']==150
    staged = ask('신청이 아니라 완료 기준으로 정정할게요.',base)
    assert staged['result']==base['result'] and staged['result_revision']==base['revision']
    assert '150가구는 시비 기준 편성 상한' in staged['messages'][-1]['content']
    assert '완료일 또는 검수 기록' in staged['clarification']['prompt']
    alternative = ask(CORRECTION,staged)
    result = validate_result(alternative['result'])
    assert result['metrics'][0]['value']==200
    assert result['document']['total_unit_krw'] is None
    inputs,equations,outputs = build(result)
    assert any('600,000원/가구' in row.expression for row in inputs)
    assert '⌊120,000,000 ÷ 600,000⌋' in [row.expression for row in equations]
    assert '200 가구' in [row.expression for row in outputs]
    assert '⌊120,000,000 ÷ 600,000⌋' in exports(result)['html']
    review = ask(COMPARE,alternative)
    assert review['result']==result and review['result_revision']==alternative['revision']
    assert '| 시비 한도 | 90,000,000원 | 120,000,000원 | +30,000,000원 |' in review['messages'][-1]['content']
    assert '| 편성 가능 물량 | 150가구 | 200가구 | +50가구 |' in review['messages'][-1]['content']


def test_explicit_total_requires_its_own_share_and_rounds_down(ask):
    pending = ask(INTRO+CORRECTION)
    assert pending['fields']['city_budget_krw']==120_000_000 and pending['result'] is None
    rate = ask('가구당 전체 공공지원금 60만원이에요.',pending)
    assert rate['pending_recheck']['keys']==['city_share_pct']
    thirty = ask('30%요.',rate)
    doc = validate_result(thirty['result'])['document']
    assert (doc['city_unit_krw'],doc['conditional_quantity_upper'],doc['balance_krw'])==(180_000,666,120_000)
    corrected = ask('시비 분담률 30%가 아니라 40%입니다.',thirty)
    assert corrected['result']['document']['conditional_quantity_upper']==500
    for ambiguous in ('국비 예산 1억을 적용해줘.', '시비 1억원에서 2억원 범위일 때는?', '시비 예산 3억원은 아니에요.'):
        answer = ask(ambiguous,corrected)
        assert answer['result']==corrected['result'] and answer['fields']==corrected['fields']
        assert answer['clarification']


def test_matched_city_shares_apply_only_to_the_corresponding_notice(ask):
    question = '2025년 가정용 친환경 보일러 공고 기준으로 시비 한도 9천만원이면 몇 가구 지원 가능한가요?'
    daejeon = validate_result(ask('대전광역시 '+question)['result'])
    doc = daejeon['document']
    assert doc['city_unit_krw']==240_000 and doc['conditional_quantity_upper']==375
    assert doc['notice_city_budget_krw']==240_000_000
    assert '600,000 × 40 ÷ 100' in [row.expression for row in build(daejeon)[1]]
    assert '대전광역시 공고 제2025-130호' in exports(daejeon)['html']
    dangjin = validate_result(ask('당진시 '+question)['result'])['document']
    assert dangjin['conditional_quantity_upper']==72 and dangjin['applied_city_budget_krw']==17_280_000
    seongnam = ask('경기 성남시 '+question)
    assert seongnam['result'] is None and '시비 단독 분담' in seongnam['clarification']['prompt']
    assert ask('대전 유성구 '+question)['result'] is None


def test_local_notices_fill_rates_without_treating_partial_counts_as_program_caps():
    local = resources()
    local['regions'] += [dict(code=code,name=name) for code,name in (
        ('44210','충청남도 서산시'),('46150','전라남도 순천시'),('11410','서울특별시 서대문구'),
        ('11650','서울특별시 서초구'),
    )]
    question = '2025년 가정용 친환경 보일러 공고 기준으로 공공지원 예산 6천만원이면 몇 가구 지원 가능한가요?'
    for city,units in (('서산시',100),('순천시',15),('서대문구',100),('서초구',100)):
        state = respond(None,city+' '+question,local,today='2026-11-22')
        result = validate_result(state['result'])
        assert result['metrics'][0]['value']==units
        assert result['document']['rate']['value_krw']==600_000
        assert result['document']['rate']['basis']=='local_public_notice'
        assert '600,000원/대' in [row.expression for row in build(result)[0]]
        if city=='서산시':
            assert '2025-10-28 기준 공표된 잔여물량은 47대' in result['summary']
            assert '공고 보급물량' not in [entry['label'] for entry in result['inputs']]
    no_budget = respond(None,'서대문구 2025년 가정용 친환경 보일러 공고 기준으로 몇 가구 지원 가능한가요?',
                        local,today='2026-11-22')
    assert no_budget['result'] is None
    assert '대당 600,000원' in no_budget['clarification']['prompt']


def test_2025_new_boiler_references_match_region_target_group_and_scope():
    local = resources()
    local['regions'] += [dict(code=code,name=name) for code,name in (
        ('11200','서울특별시 성동구'),('42780','강원특별자치도 철원군'),('46230','전라남도 광양시'),
    )]
    question = '2025년 취약계층 가정용 친환경 보일러 공고 기준으로 몇 가구 지원 가능한가요?'
    for region, units, rate in (('철원군',10,600_000),('서울 성동구',60,700_000)):
        result = validate_result(respond(None,region+' '+question,local,today='2026-11-22')['result'])
        assert result['metrics'][0]['value']==units
        assert result['document']['rate']['value_krw']==rate
        assert result['document']['rate']['basis']=='local_public_notice'
    unavailable = respond(None,'광양시 '+question,local,today='2026-11-22')
    assert unavailable['result'] is None and '대당 600,000원' in unavailable['clarification']['prompt']
    supported = respond(unavailable,'공공지원 예산은 6천만원입니다.',local,today='2026-11-22')
    assert supported['result']['metrics'][0]['value']==100
    assert '공고 보급물량' not in [entry['label'] for entry in supported['result']['inputs']]
    general = respond(None,'서울 성동구 '+question.replace('취약계층','일반 가구'),local,today='2026-11-22')
    assert general['result'] is None


def test_new_local_boiler_notices_fill_only_confirmed_region_year_and_field():
    local = resources()
    local['regions'] += [dict(code=code,name=name) for code,name in (
        ('11680','서울특별시 강남구'), ('41480','경기도 파주시'), ('41190','경기도 부천시'),
        ('26380','부산광역시 사하구'), ('26530','부산광역시 사상구'), ('28237','인천광역시 부평구'),
    ) if not any(row['code']==code for row in local['regions'])]
    question = ' 취약계층 가정용 친환경 보일러 공고 기준으로 몇 가구 지원 가능한가요?'
    for city, year, count in (('서울 강남구',2024,80),('파주시',2025,107),('부천시',2025,70)):
        result = validate_result(respond(None,f'{city} {year}년'+question,local,today='2026-11-22')['result'])
        assert result['metrics'][0]['value'] == count
        assert result['document']['rate']['value_krw'] == 600_000
        assert '600,000원/대' in [row.expression for row in build(result)[0]]
    for city in ('부산 사하구','부산 사상구'):
        state = respond(None,city+' 2025년'+question,local,today='2026-11-22')
        assert state['result'] is None and '대당 600,000원' in state['clarification']['prompt']
        result = respond(state,'공공지원 예산 6천만원입니다.',local,today='2026-11-22')['result']
        assert result['metrics'][0]['value'] == 100
        assert '공고 보급물량' not in [item['label'] for item in result['inputs']]
    for city in ('부산 사상구','인천 부평구'):
        state = respond(None,city+' 2026년'+question,local,today='2026-11-22')
        assert state['result'] is None and '0대' in state['clarification']['prompt']
        assert '[지자체 종료 안내](https://' in state['clarification']['prompt']
    unmatched = respond(None,'부산 사하구 2026년'+question,local,today='2026-11-22')
    assert unmatched['result'] is None and '0대' not in unmatched['clarification']['prompt']


def test_city_funding_review_and_provider_rejection_do_not_edit_previous_record(ask,monkeypatch):
    base = ask('가구당 시비 부담액입니다.',ask(QUESTION))

    def refuse(*args,**kwargs):
        raise provider.ProviderError('output_format')

    monkeypatch.setattr(provider,'request_json',refuse)
    refused = ask(CORRECTION,base,use_llm=True,config=object())
    assert refused['result']==base['result'] and refused['fields']==base['fields']
    assert refused['extraction']['interpreter']=='llm_rejected'
    standalone = ask(INTRO+'지출이 아직 안 된 신청을 어떻게 구분하죠?')
    assert standalone['result'] is None and '지급일과 지급액' in standalone['messages'][-1]['content']
    assert ask(INTRO+COMPARE)['result'] is None


def test_general_budget_cannot_be_applied_as_city_funds(ask):
    query = ('대전 동구입니다. 저소득층 노후 보일러 지원 180가구 중 신청이 늦는 곳이 많습니다. '
             '예산 1억2천만원으로 대당 60만원을 지급하면 시비 한도와 실제 지원 가능 가구가 각각 얼마인가요?')
    first = ask(query)
    assert first['pending_recheck']['keys']==['budget_scope']
    assert first['fields']['stated_budget_krw']==120_000_000 and 'city_budget_krw' not in first['fields']
    completed = ask('설치는 실제 완료한 가구만 세주세요.',first)
    assert completed['result'] is None and completed['fields']==first['fields']
    assert '검수 기록' in completed['clarification']['prompt']
    confirmed = ask('시비 한도입니다.',completed)
    assert confirmed['fields']['city_budget_krw']==120_000_000
    assert confirmed['pending_recheck']['keys']==['unit_basis']
