"""Money has a role; a fiscal question or retraction is not permission."""
from pathlib import Path
import json
import math
import pytest
from clicomap.assistant.funding_intake import extract,adjust_context,clarification,policy_caps,validate_fields
from clicomap.assistant.policy_focus import extract as focus

ROOT=Path(__file__).resolve().parents[1]/'data/evaluations/2026-10-29'
TRANSFER=json.loads((ROOT/'funding_transfer_holdouts.json').read_text('utf-8'))['questions']
AMOUNTS=json.loads((ROOT/'funding_amount_holdouts.json').read_text('utf-8'))['probes']


@pytest.mark.parametrize('item',TRANSFER,ids=lambda q:q['id'])
def test_only_explicit_affirmative_transfer_releases_policy_funds(item):
    f,_=extract('총 예산5천만원, 차량 전용3천만원, 보일러 전용2천만원. '+item['text'])
    assert (f.get('fund_transfer')=='allowed')==item['allow']
    if not item['allow']:assert policy_caps(f)=={'vehicle':30_000_000,'boiler':20_000_000}


@pytest.mark.parametrize('item',AMOUNTS,ids=lambda q:q['id'])
def test_fiscal_amount_roles_order_corrections_and_annual_basis(item):
    f,meta=extract(item['text']);validate_fields(f)
    if 'expected_total' in item:assert round(f['budget_million']*1_000_000)==item['expected_total']
    for name in ('vehicle','boiler'):
        if name in item:assert f[name+'_fund_krw']==item[name]
    if 'recheck' in item:assert ('aggregate' if item['recheck']=='aggregate' else item['recheck']+'_amount') in f['funding_pending']
    if 'pending' in item:assert item['pending'] in f['funding_pending']
    if item['id']=='R07':assert not meta['aggregate_present'] and 'budget_million' not in f


def test_retracting_transfer_needs_actual_caps_and_generic_followups_do_not_remove_pending_roles():
    old,_=extract('차량 전용3천만원, 보일러 전용2천만원')
    patch,_=extract('서로 전용할 수 있어.');a,b=adjust_context(old,patch);unrestricted=a|b
    assert not policy_caps(unrestricted) and unrestricted['advisory_vehicle_fund_krw']==30_000_000
    patch,_=extract('서로 전용할 수 없어.');a,b=adjust_context(unrestricted,patch);held=a|b
    assert 'restored_caps' in held['funding_pending']
    for patch in ({'budget_million':60},{'portfolio_basis':'references_confirmed'},{'region':'11620'}):
        a,b=adjust_context(held,patch);assert clarification(a|b)
    patch,_=extract('차량 예산3천만원, 보일러 예산2천만원을 각각 지켜줘');a,b=adjust_context(held,patch)
    assert not clarification(a|b) and policy_caps(a|b)==policy_caps(old)


def test_correction_only_clears_the_matching_fiscal_role_and_not_another_unresolved_amount():
    old,_=extract('차량 예산3천만원 또는 차량 예산2천만원, 보일러 예산2천만원')
    a,b=adjust_context(old,{'boiler_fund_krw':10_000_000});assert clarification(a|b)
    a,b=adjust_context(old,{'vehicle_fund_krw':10_000_000});assert not clarification(a|b)


@pytest.mark.parametrize('bad',[True,-1,.5,math.inf,math.nan,'30000000'])
def test_fund_limits_require_finite_integer_won(bad):
    with pytest.raises(ValueError):validate_fields({'vehicle_fund_krw':bad})


def test_one_time_support_question_is_not_a_declaration_of_an_annual_budget():
    f,_=extract('6개월간 보일러100대 공공지원금은 연간 지원액의 절반만 쓰나요?')
    assert 'annual_funds' not in f.get('funding_pending','')
    assert 'annual_funds' not in extract('연간 NOx 감축과 예산5천만원을 함께 봐줘')[0].get('funding_pending','')
    assert 'matching' not in extract('매칭 지방비1000만원을 확보했어')[0].get('funding_pending','')
    assert 'matching' in extract('매칭 지방비0원이야')[0]['funding_pending']


def test_compound_policy_and_source_budget_labels_do_not_become_aggregate_money():
    f,meta=extract('차량 전용 예산1천만원까지만 가능해')
    assert f['vehicle_fund_krw']==10_000_000 and 'budget_million' not in f and not meta['aggregate_present']
    f,meta=extract('구비 예산1천만원과 국비 한도3천만원을 각각 지켜줘')
    assert f['district_fund_krw']==10_000_000 and f['national_fund_krw']==30_000_000
    assert 'budget_million' not in f and 'source_shares' in f['funding_pending']


def test_negative_and_fractional_fiscal_inputs_are_preserved_for_validation_without_an_intake_exception():
    for text in ('차량 예산-5천만원','보일러 예산0.5원'):
        f,_=extract(text)
        with pytest.raises(ValueError):validate_fields(f)
    assert extract('예산1억 대신 예산5천만원으로')[0]=={}


@pytest.mark.parametrize('text',[
    '보일러에 2억 원을 예약하면',
    '재원에서 보일러 몫으로 적어도 2억원을 따로 남겨 두면',
    '보일러 사업에 2억원을 먼저 유보하고',
])
def test_reservation_phrasing_does_not_adopt_a_total_budget(text):
    fields,meta=extract(text)
    assert fields['boiler_reserve_krw']==200_000_000
    assert meta['reservation_present'] and not meta['aggregate_present']


def test_release_requires_an_affirmative_instruction():
    old,_=extract('총예산 7억원, 보일러에 2억원을 예약해줘')
    assert 'funding_release' not in extract('예약 조건을 취소하지 말아 주세요.')[0]
    assert 'boiler_reserve_krw' not in extract('보일러에 2억원을 예약하지 말아요.')[0]
    new,patch=adjust_context(old,extract('예약 조건을 취소해줘.')[0])
    assert (new|patch)['budget_million']==700 and 'boiler_reserve_krw' not in new|patch


@pytest.mark.parametrize('text,expected',[
    ('LNG 보일러 지원을 해서 NOx를 줄여줘','boiler'),('보일러 사업으로만 줄여줘','boiler'),
    ('버스 PMNOx 장치를 지원해줘','vehicle'),('보일러와 경유버스 장치를 비교해줘','both'),
    ('버스는 제외하고 보일러를 지원해줘','boiler'),('보일러에 쓰면 안 돼. 전액 차량 예산이야',None),
    ('차량 전용3천만원, 보일러 전용2천만원으로 정책 조합을 찾아줘',None),
    ('차량 사업 예산3천만원과 보일러 사업 예산2천만원으로 NOx를 줄여줘',None),
    ('보일러 예산은0원이고 전액 차량 예산이야',None),('차량3천만원과 보일러2천만원은 참고안이야',None),
    ('버스도 다시 포함해줘','both'),('화물차2대에 PMNOx 장치를 설치해줘',None),
    ('기름 보일러를 히트펌프로 바꿔줘',None),('보일러와 지역난방을 비교해줘',None),
])
def test_requested_technology_focus_is_not_just_a_financial_or_excluded_mention(text,expected):
    assert focus(text)==expected
