import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation_parse import local,llm_patch


@pytest.mark.parametrize('text',[
    'NOx를 최대한 줄이려면 뭐부터 해야 해?',
    '예산 안에서 가장 많이 줄여줘',
    'NOx 감축량을 최대화해줘',
])
def test_plain_maximum_reduction_phrases_have_explicit_objective(text):
    assert local(text,[])[1]['objective']=='max_reduction'


def test_wrong_live_observed_ai_cost_objective_is_still_rejected(monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:dict(route='portfolio',updates=[dict(key='objective',value='min_cost',quote='최대한 줄이려면')]))
    with pytest.raises(ValueError):llm_patch('NOx를 최대한 줄이려면 뭐부터 해야 해?',{},[],None)


def test_grounded_maximum_reduction_from_same_phrase_is_accepted(monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:dict(route='portfolio',updates=[dict(key='objective',value='max_reduction',quote='최대한 줄이려면')]))
    assert llm_patch('NOx를 최대한 줄이려면 뭐부터 해야 해?',{},[],None)[1]==dict(objective='max_reduction')


def test_budget_amount_alone_does_not_set_objective():
    assert 'objective' not in local('최대 예산은5억원이야',[])[1]


def test_year_only_start_is_clarified_without_using_todays_date():
    _,fields,issues=local('2027년부터 3년 동안이야.',[],today='2026-11-05',portfolio_context=True)
    assert fields['years']==3 and fields['year']==2027 and 'start' not in fields
    assert any('연·월·일' in str(issue) for issue in issues)


@pytest.mark.parametrize('text',['2027년 1월 1일부터 시작해줘.','2027년1월1일부터 2027-01-03까지'])
def test_korean_full_dates_are_grounded_calendar_inputs(text):
    _,fields,issues=local(text,[])
    assert fields['start']=='2027-01-01' and not issues
    if '까지' in text:assert fields['days']==3


def test_invalid_korean_date_is_not_filled_with_a_default():
    _,fields,issues=local('2027년2월30일부터 시작해줘',[])
    assert 'start' not in fields and any('달력에 없는 날짜' in str(issue) for issue in issues)


def test_preparation_particle_does_not_replace_three_year_evaluation_with_six_months():
    from clicomap.assistant.pathway_conversation import try_respond
    question='서울 강남구에서2027년1월부터 보일러 지원을3년간 첫해1억원, 둘째 해2억원, 셋째 해3억원으로 늘려줘. 설치 준비에6개월이 걸려.'
    state=try_respond(None,question,dict(regions=[dict(code='11680',name='서울특별시 강남구')]),today='2026-11-05')
    d=state['fields']['pathway_draft']
    assert d['years']==3 and d['timing']['lead_months']==6
    assert d['annual_budgets']=={0:100_000_000,1:200_000_000,2:300_000_000}
