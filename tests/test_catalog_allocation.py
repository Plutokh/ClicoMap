"""Cross-sector allocation, with a brute-force oracle independent of the MILP."""
from copy import deepcopy
from itertools import product
from math import fsum

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access.allocation_catalog import load
from clicomap.planning.catalog_allocation import assess
from clicomap.planning.portfolio_optimizer import solve
from clicomap.reporting.joint_targets_record import columns

RESOURCES = {'regions':[{'code':'11680','name':'서울특별시 강남구'},
                        {'code':'31140','name':'울산광역시 남구'}]}
QUERY = '서울 강남구에서 1년간 예산 1억원으로 전체 정책 중 직접 PM10을 가장 많이 줄일 조합을 추천해줘. 단일 사업과도 비교해줘.'


def ask(state,question):
    return respond(state,question,RESOURCES)


def plan(state):
    return state['result']['document']['work']['plans'][0]


@pytest.fixture(scope='module')
def initial():
    return ask(None,QUERY)


def test_all_reviewed_and_verified_against_enumeration(initial):
    result = initial['result']
    validate_result(result)
    work = result['document']['work']
    assert len(work['review'])==47 and len(work['rows'])>=13
    p, single = work['plans']
    assert '경유버스 저감장치' in p['omitted']
    assert p['bounds']['low']['NOx'] is None
    assert p['totals']['PM10']>single['totals']['PM10']
    rows = [work['rows'][k] for k in p['eligible']]
    # Negative PM10 has no benefit when no minima or quotas apply.
    rows = [r for r in rows if r['effects']['PM10']>0]
    def candidates():
        for q in product(*(range(r['capacity']+1) for r in rows)):
            spend = sum(x*r['cost'] for x,r in zip(q,rows))
            if spend<=100_000_000:
                yield fsum(x*r['effects']['PM10'] for x,r in zip(q,rows)), -spend
    assert max(candidates())==(p['totals']['PM10'],-p['cost'])
    assert p['cost']==sum(r['배정(원)'] for r in result['tables']['정책별 배분'])
    assert any('99,465,517' in e.expression for e in columns(result)[1])
    changed = deepcopy(result)
    changed['tables']['정책별 배분'][0]['배정(원)']+=1
    with pytest.raises(ValueError):
        validate_result(changed)


def test_generic_intake_asks_only_missing_then_edits():
    st = ask(None,'1억원으로 미세먼지 줄일 정책 추천해줘')
    assert '시군구' in st['clarification']['prompt']
    st = ask(st,'서울 강남구')
    assert '몇 년' in st['clarification']['prompt']
    st = ask(st,'1년')
    assert '물질' in st['clarification']['prompt']
    st = ask(st,'직접 PM10 최대화')
    assert plan(st)['quantities']['청소차 임차']==14
    st = ask(st,'예산을 9,500만원으로 바꿔줘')
    assert plan(st)['quantities']['청소차 임차']==9
    assert '직전 대비' in st['messages'][-1]['content']
    st = ask(st,'임차는 빼줘')
    assert '청소차 임차' in plan(st)['omitted']
    st = ask(st,'예산을 10% 줄이면?')
    assert st['fields']['budget']==85_500_000
    assert plan(st)['cost']<=85_500_000


@pytest.mark.parametrize(('question','term'),[
    ('버스는 왜 빠졌어?','PM10 직접 감축계수 필요'),('다른 물질은 얼마나 줄어?','계수 필요'),
    ('비용 효과는?','원/kg'),('단일 사업과 비교해줘','단일 사업 기준'),
    ('남은 돈은?','534,483'),('항만 육상전력은 왜 빠졌어?','현장 자료')])
def test_read_only_replies_do_not_change_selection(initial,question,term):
    answer = ask(initial,question)
    assert answer['fields']==initial['fields'] and answer['result']==initial['result']
    assert term in answer['messages'][-1]['content']


def test_switch_primary_and_enforce_limits(initial):
    state = ask(initial,'NOx를 최대화하고 버스는 최대 2대, 최소 3개 정책으로 바꿔줘')
    p = plan(state)
    assert p['primary']=='NOx' and p['quantities']['경유버스 저감장치']<=2
    assert sum(v>0 for v in p['quantities'].values())>=3
    assert p['cost']<=100_000_000 and p['bounds']['high']['NOx']>=p['totals']['NOx']
    state = ask(state,'예산 100만원으로 바꿔줘')
    assert not plan(state)['feasible']
    assert '조합이 없습니다' in state['result']['summary']


def test_joint_minimum_and_new_project(initial):
    state = ask(initial,'NOx 최소 30kg도 지켜줘')
    assert plan(state)['totals']['NOx']>=30 and plan(state)['primary']=='PM10'
    state = ask(state,'산업 A공장: 단위 비용 3천만원, 최대 1곳, PM10 150kg, NOx 30kg')
    assert plan(state)['quantities']['A공장']==1
    state = ask(state,'최소비용으로 바꿔줘')
    # One excavator and 23 boilers meet 30 kg for less than two excavators.
    assert plan(state)['cost']==14_397_000+23*600_000
    assert plan(state)['totals']['NOx']>=30


def test_no_unsupported_local_operation_or_scope(initial):
    state = ask(initial,'울산 남구로 변경해줘')
    w = state['result']['document']['work']
    assert '청소차 임차' not in w['rows'] and '청소차 추가운행' not in w['rows']
    assert any('배차' in r['산정 후보 또는 보류 사유'] for r in w['review'])
    public = ask(initial,'공공지원금만 적용해줘')
    assert '산업 여과집진' not in plan(public)['eligible']
    assert '굴착기 엔진교체' in plan(public)['eligible']


def test_no_eligible_is_distinct_from_no_affordable(initial):
    missing = ask(initial,'BC 최대화')
    assert not plan(missing)['feasible'] and not plan(missing)['eligible']
    poor = ask(initial,'예산 1원으로 바꿔줘')
    assert plan(poor)['eligible'] and plan(poor)['cost']==0
    assert '최저 단가' in poor['result']['summary']


def test_expand_existing_support_comparison_without_losing_its_budget_basis():
    from portfolio_support import resources

    r = resources()
    state = respond(None,'서울 강남구에서 공공지원금 예산 5억원으로 향후 3년간 어떤 정책을 실행하면 NOx를 가장 많이 줄일 수 있어? 단일 정책과 조합을 비교해줘',r)
    expand = '다른 정책도 포함해서 다시 최적화해줘'
    assert expand in state['clarification']['choices']
    second = respond(state,expand,r)
    assert second['fields']['years']==3 and second['fields']['budget']==500_000_000
    assert second['fields']['scope']=='public' and plan(second)['primary']=='NOx'
    assert '굴착기 엔진교체' in plan(second)['eligible'] and '전기 지게차' not in plan(second)['eligible']
    third = respond(second,'직접 발주도 포함해줘',r)
    assert '전기 지게차' in plan(third)['eligible']


def test_alternative_boundary_and_unavailable_reference(initial):
    fields = dict(initial['fields'],budget=78_645_443,budget_relation='lt')
    bundle = load('11680')
    del bundle['transport']
    bundle['unavailable']['transport']='자료 파일 필요'
    work = assess(fields,bundle)
    assert work['plans'][0]['cost']<fields['budget']
    assert '경유버스 저감장치' not in work['rows']
    assert any('파일 필요' in row['산정 후보 또는 보류 사유'] for row in work['review'])


def test_solver_accepts_all_47_paths_and_keeps_joint_constraints():
    actions = [dict(id=str(i),capacity=1,public_cost_krw=100,
                    effects_kg={'low':{'PM10':i,'NOx':47-i},'high':{'PM10':i+1,'NOx':48-i}})
               for i in range(47)]
    best = solve(actions,['low','high'],budget_krw=499,primary='PM10',minimum_kg={'NOx':40})
    assert best['public_cost_krw']==400 and best['worst_primary_kg']==148
    assert best['effects_kg']['low']['NOx']==40


def test_budget_pair_reoptimizes_and_clears_prior_comparison(initial):
    both = ask(initial,'예산 1억원과 9,500만원 비교해줘')
    work = both['result']['document']['work']
    assert work['other']['budget']==95_000_000
    assert work['other']['cost']==94_369_062
    assert work['other']['quantities']['청소차 임차']==9
    assert work['other']['total'] < plan(both)['totals']['PM10']
    assert 'other' not in ask(both,'예산 9천만원으로 변경')['result']['document']['work']


@pytest.mark.parametrize('text',[
    '회의에 쓸 건데 사업비·가동 변화·배출 변화가 어떤 순서로 연결됐는지 한 장으로 보여줘요.',
    '경남 진주시에서 도심과 농촌에 지원금을 배분할 때 측정소 수 차이를 반영할 수 있나요?',
    '기기 보조와 회수 폐용제 처리비를 사업비에서 나눠줘.',
    '병원과 요양시설 주변을 우선 보호하는 정책 조합을 추천해주세요. 예산은3억원입니다.',
    '서울 강남구 예산 1억원으로 가장 효과적인 정책을 찾아줘. 연간 운영비 500만원 한도야.',
])
def test_do_not_discard_a_specialized_endpoint(text):
    from clicomap.assistant.catalog_allocation import _intent
    assert not _intent(text,{})
