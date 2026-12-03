import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.region_intake import is_region_reply, resolve, resolve_reply
from clicomap.assistant.turn_scope import policy_part

from test_industrial_load import EFFICIENCY, QUESTION, RESOURCES
import test_shore_seasonal as shore


REGIONS = [*RESOURCES['regions'],
           {'code':'11140','name':'서울특별시 중구'}, {'code':'26110','name':'부산광역시 중구'},
           {'code':'41131','name':'경기도 성남시 수정구'}, {'code':'41135','name':'경기도 성남시 분당구'},
           {'code':'44230','name':'충청남도 논산시'}]
INDUSTRIAL = ('중구에서 공장 가동률이 60%에서 90%로 바뀝니다. 방지시설은 PM10 기준 제거율 75%, '
              '변경 제거율 90%입니다. 기준 무처리 배출량 연간 1톤, 변경 무처리 배출량 연간 1,200kg입니다.')
PADDY = ('중구에서 담수 논 20ha에 요소를 씁니다. 질소 시비량을 90에서 45 kg N/ha로 줄인 '
         '암모니아 감축량을 공개 참고값으로 계산해 주세요.')


def ask(text, state=None, **kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-12-02',**kwargs)


@pytest.fixture
def confirmed(monkeypatch):
    calls = []

    def select(_instructions,payload,_schema,**_kwargs):
        items = payload['source_inputs']
        assert all(item['quote'] in payload['question'] for item in items)
        calls.append({item['key']:item['value'] for item in items})
        return {'input_ids':[item['id'] for item in items]}

    monkeypatch.setattr(provider,'request_json',select)
    return calls


@pytest.mark.parametrize('wording',[
    '광산구예요.', '그럼, 광주 광산구로 할게요.', '평가 지역은 광산구로 변경해 주세요.',
    '울산 울주군 말고 광주 광산구로 바꿔주세요.', '울주군 대신 광산구에서요.',
])
def test_region_reply_recognizes_only_the_intended_area(wording):
    assert resolve_reply(wording,REGIONS) == ('29200',None)
    assert resolve(wording,REGIONS) == ('29200',None)
    assert is_region_reply(wording,'29200',REGIONS)
    assert not is_region_reply(wording,'31710',REGIONS)


@pytest.mark.parametrize('wording', ['중구예요.', '경기 성남시 전체요.', '경기도 울주군으로요.', '광산구 말고 중구요.'])
def test_unclear_scope_never_acquires_an_arbitrary_region(wording):
    code, issue = resolve_reply(wording,REGIONS)
    assert code is None and issue
    baseline = ask(EFFICIENCY,ask(QUESTION))
    held = ask(wording,baseline)
    assert held['fields'] == baseline['fields'] and held['result'] == baseline['result']
    assert held['pending_recheck']['keys'] == ['region']


def test_region_only_signal_can_continue_an_active_turn_but_cannot_start_from_a_detour():
    assert resolve_reply('광산구에서 늘리는 예산은 얼마예요?',REGIONS) == (None,None)
    assert resolve_reply('울산 울주군과 광주 광산구를 비교해주세요.',REGIONS) == (None,None)
    detour = '점심 메뉴는 됐고 광주 광산구예요.'
    assert policy_part(detour,regions=REGIONS) == ''
    assert policy_part(detour,continuing=True,regions=REGIONS) == '광주 광산구예요.'
    assert policy_part('광산구예요. 별개로 부산에 비 오나요?',continuing=True,regions=REGIONS) == '광산구예요'
    assert policy_part('내일 부산에 비 오나요?',continuing=True,regions=REGIONS) == ''


@pytest.mark.parametrize('question,expected', [(INDUSTRIAL,120), (PADDY,360.6428571428571)])
def test_clarifying_an_ambiguous_place_applies_the_inputs_already_provided(question,expected,confirmed):
    saved = ask(question,use_llm=True,config=object())
    assert saved['pending_recheck']['keys'] == ['region'] and not confirmed
    assert saved['pending_recheck']['source_draft']['unresolved_region']
    reply = '점심 메뉴는 됐고 서울 중구예요.'
    result = ask(reply,saved,use_llm=True,config=object())
    assert len(confirmed)==1 and result['messages'][-2]['content']==reply and not result.get('pending_recheck')
    work = result['result']['document']['work']
    if question==INDUSTRIAL:
        assert result['fields']['region']['code']=='11140' and work['outlet1']==expected
    else:
        assert result['fields']['region']=='11140' and work['reduction_kg']==pytest.approx(expected)


def test_confirming_same_place_preserves_inputs_and_switching_place_drops_only_the_old_scope(confirmed):
    baseline = ask(INDUSTRIAL.replace('중구에서','울산 울주군에서',1))
    held = ask('기준 제거율 72%, 변경 제거율 85%, 변경 제거율 92%.', baseline)
    same = ask('그럼 울주군으로 할게요.',held,use_llm=True,config=object())
    assert same['fields']==baseline['fields'] and same['result']==baseline['result'] and not confirmed
    assert same['pending_recheck']['keys']==['eff_after']
    other = ask('울주군 말고 광주 광산구예요.',same,use_llm=True,config=object())
    assert set(other['fields'])=={'mode','region'} and other['fields']['region']['code']=='29200'
    assert confirmed==[{'region':other['fields']['region']}]


def test_other_policy_handlers_inherit_the_common_location_reply():
    state = shore.ask(shore.ACTIVITY,shore.ask(shore.WINTER))
    same = shore.ask('그럼 인천 중구로 할게요.',state)
    assert same['fields']==state['fields'] and same['result']['document']['results']==state['result']['document']['results']
    other = shore.ask('평가 지역은 부산 서구로 변경해 주세요.',state)
    assert other['fields']=={'intent':'seasonal','region':'부산광역시 서구'}
