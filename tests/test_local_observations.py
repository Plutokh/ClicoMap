from copy import deepcopy

import pandas as pd
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.conversation_state import result_revision
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.assistant.local_evidence_question import input_review, review_result
from clicomap.data_access import municipal_context
from clicomap.planning import municipal_context as model
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports
from clicomap.reporting.road_distance_range import COST_CHOICE, EFFECT_CHOICE


RESOURCES = {'regions':[{'code':'41570','name':'경기도 김포시'}, {'code':'41190','name':'경기도 부천시'},
    {'code':'45111','name':'전라북도 전주시완산구'}, {'code':'45113','name':'전라북도 전주시덕진구'}]}
QUESTION = '경기 김포시에서 이 모델이 빌려 쓴 시도 평균 말고 현장에 맞는 실측 자료만으로 어디까지 계산할 수 있나요?'
ROAD = '전주시 분진흡입차의 하루 작업거리와 PM10 감축, 비용을 공개 참고값으로 계산해줘.'


@pytest.fixture
def sample(monkeypatch):
    rows = pd.DataFrame([('41570','2018-09-17',15,True,False),('41570','2023-01-01',5,True,False),('41570','2023-01-02',0,True,False),
        ('41570','2023-01-03',50,True,True),('41570','2023-01-04',60,False,False),
        ('41570','2024-02-01',20,True,False),('41570','2024-02-02',30,True,False),
        ('41570','2025-12-01',40,True,False),('41190','2025-12-01',90,True,False)],
        columns=['sgg_code','date','pm25','is_real','is_interpolated'])
    monkeypatch.setattr(municipal_context,'load_context',lambda code,periods=None:model.build(rows,code,
        dict(url='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'),periods=periods))


def ask(text,state=None,**opts):
    return respond(state,text,RESOURCES,today='2026-11-21',**opts)


def test_regional_observations_keep_measured_zero_and_do_not_borrow_other_days(sample):
    state=ask(QUESTION)
    result=state['result']
    validate_result(result)
    years=result['document']['periods']
    assert [(r['mean'],r['days'],r['expected']) for r in years]==[(2.5,2,365),(25,2,366),(40,1,365)]
    assert '5 ÷ 2 ≈ 2.5 µg/m³' in [r.expression for r in record(result)[1]]
    assert '시설·도로별 효과' in exports(result)['html']
    year=ask('그럼 2024년만 보여줘요.',state)
    assert year['result']['document']['periods']==[years[1]]
    month=ask('2월만요?',year)
    assert month['result']['document']['periods']==[dict(years[1],period='2024-02',expected=29)]
    missing=ask('2022년은요?',month)
    assert missing['result']['document']['periods'][0]['mean'] is None
    assert missing['result']['metrics']==[]
    assert '선택 기간에 사용할 보관 관측 없음' in missing['result']['summary']
    older=ask('2018년과 2025년 비교해줘.',missing)
    validate_result(older['result'])
    assert [(row['period'],row['mean']) for row in older['result']['document']['periods']]==[('2018',15),('2025',40)]
    snapshot=older['result']['document']['observation']['snapshot']
    assert [row['date'] for row in snapshot]==['2018-09-17','2025-12-01']
    wrong_month=ask('2024년 15월만요?',month)
    assert wrong_month['result']==month['result'] and '연도 또는 연·월' in wrong_month['messages'][-1]['content']
    other=ask('경기도 부천시',month)
    assert other['fields']['periods']==[] and other['result']['metrics'][0]['value']==90
    edited=deepcopy(result);edited['document']['periods'][0]['days']=4
    with pytest.raises(ValueError):
        validate_result(edited)


def test_source_review_is_read_only_and_leaves_old_record_available():
    state=ask(EFFECT_CHOICE,ask(COST_CHOICE,ask(ROAD)))
    original=state['result']
    reviewed=ask('이 계산에서 다른 지역 대용값을 쓴 항목이 뭐예요?',state)
    assert reviewed['view_request']=='조건·근거' and reviewed['extraction']['read_only']
    assert reviewed['fields']==state['fields'] and reviewed['result']==original and review_result(reviewed)==original
    assert result_revision(reviewed)==result_revision(state) and reviewed['history']==state['history']
    assert [row['구분'] for row in input_review(original)[:4]]==['공개 참고·대용']*4
    assert '울산항' in input_review(original)[2]['출처']
    changed=ask('일당 총비용 80만원으로 바꿔줘.',reviewed)
    assert 'source_review' not in changed
    assert changed['result']!=original
    older=ask(f'계산 기록 #{result_revision(state)}에서 어떤 대용값을 썼나요?',changed)
    assert older['result']==changed['result'] and review_result(older)==original
    declined=ask('경기 김포시에서 이 계산의 대용값은 뭐였나요?',reviewed)
    assert declined['view_request']=='대화' and declined['result']==original


def test_provider_confirms_only_source_questions_or_explicit_date_operands(sample,monkeypatch):
    def request(prompt,payload,schema,**kwargs):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',request)
    config=object()
    state=ask(QUESTION,use_llm=True,config=config)
    assert applied_ai_inputs(state)==2
    month=ask('2025년 12월만 보여줘요.',state,use_llm=True,config=config)
    assert applied_ai_inputs(month)==1 and month['fields']['periods']==['2025-12']
    assert set(month['extraction']['ai_updates'])=={'periods'}


def test_reviewing_an_archived_analysis_does_not_start_a_thread(monkeypatch,tmp_path):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    owner = new_id()
    store = HistoryStore(tmp_path/'history.sqlite3')
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(RESOURCES,[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *_:store)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()
    app.chat_input(key='cw_message').set_value(ROAD).run()
    for choice in (COST_CHOICE,EFFECT_CHOICE):
        next(item for item in app.button if item.label==choice).click().run()
    assert not app.exception
    original = app.session_state['cw_state']['result']
    revision = result_revision(app.session_state['cw_state'])
    record_id = next(row['id'] for row in store.analyses(owner) if row['revision']==revision)
    app.button(key='cw_new').click().run()
    thread = app.session_state['cw_thread_id']
    app.selectbox(key='cw_analysis_choice').select(record_id).run()
    app.button(key='cw_load_analysis').click().run()
    app.chat_input(key='cw_message').set_value('이 계산에 어떤 대용값을 썼나요?').run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'
    assert app.session_state['cw_thread_id']==thread and app.session_state['cw_state']['result'] is None
    assert review_result(app.session_state['cw_open_analysis']['state'])==original
    assert store.load(owner,record_id,analysis=True)['state']['result']==original
