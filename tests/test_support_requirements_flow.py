"""No-budget target question reaches the same calculated record, board and history."""
from copy import deepcopy
import json
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.interpretation import create as trace
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.municipal_brief import create,validate,exports as brief_exports
from clicomap.planning.documents import fingerprint
from portfolio_support import resources
from municipal_support import context


def ask(s,q,r):return respond(s,q,r,today='2026-10-29')


def calculated():
    r=resources();s=ask(new_state(),'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘',r)
    assert s['fields']['support_mode']=='requirements_v1' and '예산' not in s['clarification']['prompt']
    s=ask(s,'서울 강남구',r);s=ask(s,'3년 투자로 검토',r)
    assert '예산 상한은 필요하지' in s['clarification']['prompt']
    return ask(s,CONFIRM,r),r


def test_optional_budget_followup_shows_required_amount_and_shortfall_without_shrinking_target():
    s,r=calculated();assert s['result'],s['clarification']
    result=s['result'];assert result['kind']=='requirements'
    doc=result['document'];p=next(p for p in doc['candidates'] if p['id']==doc['best_id'])
    assert doc['request']['budget_krw'] is None and p['minimum_reductions']['NOx']>=.1
    s=ask(s,'예산 상한은1원으로 바꿔줘',r);assert s['result'],s['clarification']
    limited=s['result']['document'];best=next(p for p in limited['candidates'] if p['id']==limited['best_id'])
    assert best['quantities']==p['quantities'] and limited['budget_gap_krw']==p['public_cost_krw']-1
    assert limited['request']['minimum_tonnes']=={'NOx':.1} and not best['budget_limit_pass']
    s=ask(s,'NOx를 가장 많이 줄이는 정책 조합으로 바꿔줘',r)
    assert not s['fields'].get('support_mode')


def test_target_unknown_species_cannot_pass_and_zero_site_capacity_is_not_filled_by_defaults():
    s,r=calculated();s=ask(s,'SOx도 증가하면 안 돼',r)
    assert s['result'] and s['result']['document']['best_id'] is None
    assert s['result']['document']['status']=='required_effect_unknown'
    s,r=calculated();s=ask(s,'버스 최대0대 보일러 최대0대',r)
    assert s['result'] and not s['result']['document']['candidates']
    assert s['result']['document']['status']=='infeasible_with_declared_bounds'


@pytest.mark.parametrize('question',['SOx도 증가하면 안 돼','황산화물은 늘지 않아야 해','SOx는 증가하지 않도록 해줘'])
def test_natural_nonincrease_wordings_are_hard_zero_mass_targets(question):
    from clicomap.assistant.conversation_parse import local
    _,f,_=local(question,resources()['regions'])
    assert f['sox_minimum_tonnes']==0.


def test_nonincrease_is_not_invented_from_optional_negation():
    from clicomap.assistant.conversation_parse import local
    _,f,_=local('SOx는 증가하지 않아도 돼',resources()['regions'])
    assert 'sox_minimum_tonnes' not in f


def test_ozone_nonincrease_followup_is_retained_after_a_later_budget_change():
    s,r=calculated();s=ask(s,'O3도 증가하면 안 돼',r)
    assert not s['result'] and s['fields']['unmodeled_conditions']=='ozone'
    s=ask(s,'예산2억원',r)
    assert not s['result'] and s['fields']['unmodeled_conditions']=='ozone'


def test_exports_and_frozen_analysis_survive_a_new_conversation_and_recalculated_seal_tamper(tmp_path):
    s,r=calculated();result=s['result'];review=create(result,context(),trace(result,s['extraction']))
    bundle=brief_exports(review)
    assert '필요 공공지원규모' in bundle['html'] and '과거 관측 · 이번 정책효과와 별도' in bundle['html']
    assert '질문해석·계산전달' in bundle['csv'].decode('utf-8-sig') and json.loads(bundle['json'])==review
    owner,thread=new_id(),new_id();path=tmp_path/'history.sqlite3'
    store=HistoryStore(path);store.save(owner,thread,s,{str(s['revision']):review},s['messages'])
    next_state=ask(s,'예산1원으로 변경',r)
    store.save(owner,thread,next_state,{str(s['revision']):review},next_state['messages'])
    frozen=next(a for a in HistoryStore(path).analyses(owner) if a['revision']==s['revision'])
    loaded=store.load(owner,frozen['id'],analysis=True)
    assert loaded['state']['route']=='portfolio' and loaded['state']['result']==result
    assert brief_exports(loaded['reviews'][str(s['revision'])])==bundle
    assert validate(review)==review and json.loads(exports(result)['json'])==result
    altered=deepcopy(result);altered['summary']='다른 값'
    altered['seal']=fingerprint({k:v for k,v in altered.items() if k!='seal'})
    with pytest.raises(ValueError):validate_result(altered)


def test_streamlit_target_without_budget_reaches_board_downloads_and_preserves_trace(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value('서울 강남구에서3년간 NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘').run()
    next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    state=app.session_state['cw_state'];assert state['result']['kind']=='requirements' and 'budget_million' not in state['fields']
    assert app.tabs[0].label=='목표·필요 규모'
    assert {'9종 공동 물질','과거 관측','근거·가정'}<={t.label for t in app.tabs}
    assert {'cw_html','cw_csv','cw_json'}<={b.key for b in app.get('download_button')}
    assert any(m.label=='최소 필요 지원예약액' and '판정 보류' not in m.value for m in app.metric)
    assert app.session_state['cw_reviews'][str(state['revision'])]['interpretation']['input_fields']==state['fields']
    app.chat_input(key='cw_message').set_value('예산 상한을1원으로 바꿔줘').run()
    assert not app.exception and any('입력 예산 부족' in c.value for c in app.caption)
    app.chat_input(key='cw_message').set_value('SOx도 증가하면 안 돼').run()
    assert not app.exception and app.metric[0].value=='판정 보류'
    assert any('목표 충족 판정 보류' in c.value for c in app.caption)
