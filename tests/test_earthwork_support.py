from copy import deepcopy
from datetime import date

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.earthwork_support import assess
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [
    {'name':'인천광역시 서구','code':'28260'},
    {'name':'인천광역시 연수구','code':'28185'},
]
INTRO = '인천 서구입니다. 광역 공사장에서 굴착과 터파기가 섞여 7개월 이어집니다. '
SUPPORT = INTRO+'토공 면적별로 지원하는 방식과 작업시간별 지원을 비용 기준으로 비교해주세요.'
CHANGE = '공사는 6월이 아니라 5월부터 시작해요.'
COST = '지원 대상 토공 면적 12,000m², 면적당 지원금 1,100원/m². 계획 적격 작업시간 900시간, 시간당 지원금 15,000원/시간.'
RAIN = INTRO+'장마 때 공사를 멈추면 예정한 7개월 일정을 유지한 추정과 얼마나 달라져요?'
PAUSE = '계획 적격 작업시간 900시간. 장마로 중단한 적격 작업시간 100시간. 보충 작업시간 40시간. 같은 작업의 PM10 배출계수 25g/시간.'
SCALE = INTRO+'흙 반출 계근표와 현장 작업일보 중 배출량에 필요한 자료가 무엇인가요?'
AP42 = '토사 상하차 AP-42 적용. 상하차 작업량 10,000톤. 평균 풍속 2.2m/s. 수분함량 2%. 실트함량 5%.'
TIMELINE = INTRO+'업체별 실제 집행일과 먼지 저감이 나타나는 날짜를 같이 보고 싶어요.'
DAYS = ('A업체 실제 집행일 2026-06-10, 장비 가동 시작일 2026-06-12, 최초 저감 확인일 2026-06-19. '
        'B업체 실제 집행일 2026-07-10, 장비 가동 시작일 2026-06-28, 최초 저감 확인일 2026-07-04.')


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_area_and_hour_support_keep_month_corrections_separate_from_volume():
    pending = ask(SUPPORT)
    assert pending['route']=='earthwork_support'
    assert pending['pending_recheck']['keys']==['area']
    changed = ask(CHANGE,pending)
    assert work(changed)['window']==dict(start='5월',end='11월',exact=False)
    assert changed['pending_recheck']['keys']==['area']
    exact = ask('공사 시작일 2026-05-23.',changed)
    assert work(exact)['window']==dict(start='2026-05-23',end='2026-12-23',exact=True)
    ready = ask(COST,exact)
    assert [work(ready)[k] for k in ('area_award','hour_award','difference')]==[13_200_000,13_500_000,300_000]
    result = ready['result']
    assert method_for(result)=='earthwork_support'
    assert build(result)[1][0].expression=='12,000 × 1,100 = 13,200,000 원'
    assert '13,200,000 원' in exports(result)['html']
    june = ask('6월부터 시작합니다.',ready)
    assert work(june)['window']==dict(start='2026-06',end='2026-12',exact=False)
    assert work(june)['difference']==300_000
    assert to_question(checklist(june,REGIONS),{'hours':1000})=='계획 적격 작업시간 1000 시간'
    new = ask('지역은 인천 연수구',june)
    assert new['fields']['region'].endswith('연수구')
    assert 'area_rate' not in new['fields'] and 'start_month' not in new['fields']


def test_rain_distinguishes_past_window_from_lifetime_effect():
    partial = ask('계획 적격 작업시간 900시간. 장마로 중단한 적격 작업시간 100시간.',ask(RAIN))
    assert partial['pending_recheck']['keys']==['recovered']
    assert work(partial)['actual'] is None
    state = ask(PAUSE,partial)
    w = work(state)
    assert (w['actual'],w['pm_original'],w['pm_after'],w['pm_deferred'])==(840,22.5,21,1.5)
    assert any('60 × 25 ÷ 1,000 = 1.5 kg' in eq.expression for eq in build(state['result'])[1])
    assert '배출 시점이 이동' in state['result']['summary']
    full = ask('보충 작업시간 100시간.',state)
    assert work(full)['pm_deferred']==0 and work(full)['pm_after']==22.5
    invalid = ask('보충 작업시간 101시간.',state)
    assert invalid['result']==state['result']


def test_scale_and_ledger_align_different_denominators():
    evidence = ask(SCALE)
    assert '공차를 뺀 순토사 중량' in evidence['result']['summary']
    assert not evidence['result']['metrics']
    ready = ask(AP42,evidence)
    assert [p['mass'] for p in work(ready)['transfer'].values()]==pytest.approx([5.6,.848])
    assert '굴착, 도로 주행, 야적 표면 침식은 별도' in ready['result']['summary']
    assert 'AP-42 식 1' in ready['result']['inputs'][-1]['basis']
    out = ask('수분함량 8%.',ready)
    assert out['result']==ready['result'] and '0.25~4.8%' in out['messages'][-1]['content']
    withdrawn = ask('토사 상하차 AP-42 적용하지 말아줘.',ready)
    assert not work(withdrawn)['transfer']


def test_vendor_observed_date_and_payment_can_move_independently():
    state = ask(DAYS,ask(TIMELINE))
    assert [p['lag'] for p in work(state)['events'].values()]==[9,-6]
    updated = ask('A업체 실제 집행일 2026-06-11.',state)
    assert work(updated)['events']['A업체']['lag']==8
    assert work(updated)['events']['B업체']==work(state)['events']['B업체']
    wrong = ask('A업체 최초 저감 확인일 2026-06-01.',updated)
    assert wrong['result']==updated['result'] and '장비 가동일보다 앞섭니다' in wrong['messages'][-1]['content']
    absent = assess(dict(events={'B업체':{'payment':'2026-07-10'}}))
    assert absent['events']['B업체']['lag'] is None
    assert (date(2026,7,4)-date(2026,7,10)).days==-6
    tampered = deepcopy(updated['result'])
    tampered['metrics'][0]['value']=0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(tampered)
