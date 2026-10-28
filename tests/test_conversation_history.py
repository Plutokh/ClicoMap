"""Durable history preserves actual calculations and isolates browser owners."""
from copy import deepcopy
import json
import sqlite3
import zlib

import pandas as pd
import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.dashboard.conversation_history import HistoryStore,new_id,copy_history


@pytest.fixture
def material():
    from clicomap.data_access.shore_power import load_shore_power
    return dict(regions=[],capss=pd.DataFrame(),versions={},shore=load_shore_power())


def calculation(material):
    return respond(new_state(),'나라호 2023년 육상전력 사용량과 요금을 알려줘',material,today='2026-10-28')


def test_reopen_database_retains_transcript_frozen_result_and_exports(tmp_path,material):
    path=tmp_path/'history.sqlite3';owner,thread=new_id(),new_id()
    state=calculation(material);assert state['result']
    before=exports(state['result'])
    HistoryStore(path).save(owner,thread,state,{},state['messages'])
    reopened=HistoryStore(path)
    loaded=reopened.load(owner,thread)
    assert loaded['state']==state and loaded['transcript']==state['messages']
    assert exports(loaded['state']['result'])==before
    analysis=reopened.analyses(owner)[0]
    assert reopened.load(owner,analysis['id'],analysis=True)['state']['result']==state['result']


def test_records_are_scoped_to_browser_owner_and_ids_are_not_paths(tmp_path,material):
    store=HistoryStore(tmp_path/'h.sqlite3');a,b,thread=new_id(),new_id(),new_id();state=calculation(material)
    store.save(a,thread,state,{},state['messages'])
    assert store.threads(b)==[] and store.analyses(b)==[]
    with pytest.raises(ValueError):store.load(b,thread)
    for bad in ('../history','',"' OR 1=1",'a'*33):
        with pytest.raises(ValueError):store.load(a,bad)


def test_settings_are_excluded_and_invalid_save_cannot_destroy_previous_record(tmp_path,material):
    path=tmp_path/'h.sqlite3';store=HistoryStore(path);owner,thread=new_id(),new_id();state=calculation(material)
    state.update(llm_api_key='synthetic-secret',assistant_llm_connection=object(),config={'api_key':'not-a-real-key'})
    store.save(owner,thread,state,{},state['messages'])
    with sqlite3.connect(path) as db:blob=db.execute('SELECT payload FROM threads').fetchone()[0]
    text=zlib.decompress(blob).decode()
    assert 'synthetic-secret' not in text and 'api_key' not in text and 'assistant_llm_connection' not in text
    before=store.load(owner,thread)
    invalid=deepcopy(state);invalid['result']['summary']='altered'
    with pytest.raises(ValueError):store.save(owner,thread,invalid,{},state['messages'])
    assert store.load(owner,thread)==before


def test_all_analyses_and_full_transcript_survive_model_window_limits(tmp_path,material):
    store=HistoryStore();owner,thread=new_id(),new_id();state=calculation(material)
    transcript=deepcopy(state['messages']);first=deepcopy(state['result'])
    store.save(owner,thread,state,{},transcript)
    for i in range(102):
        state=respond(state,'나라호 '+str(2019+i%5)+'년 공개 기록 보기',material,today='2026-10-28')
        transcript.extend(deepcopy(state['messages'][-2:]))
        store.save(owner,thread,state,{},transcript)
    assert len(state['messages'])==40 and len(state['history'])==10
    assert len(store.analyses(owner))==100 and len(store.analyses(owner,offset=100))==3
    durable=HistoryStore(tmp_path/'h.sqlite3');new_owner=new_id()
    copy_history(store,durable,owner,new_owner)
    store=HistoryStore(tmp_path/'h.sqlite3');owner=new_owner
    assert len(store.analyses(owner))==100 and len(store.analyses(owner,offset=100))==3
    loaded=store.load(owner,thread)
    assert len(loaded['transcript'])==206
    oldest=next(x for x in store.analyses(owner,offset=100) if x['revision']==1)
    assert store.load(owner,oldest['id'],analysis=True)['state']['result']==first


def test_search_and_new_thread_keep_existing_conversation(tmp_path,material):
    store=HistoryStore(tmp_path/'h.sqlite3');owner,a,b=new_id(),new_id(),new_id();state=calculation(material)
    store.save(owner,a,state,{},state['messages'])
    newer=respond(new_state(),'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘',material,today='2026-10-28')
    store.save(owner,b,newer,{},newer['messages'])
    assert len(store.threads(owner))==2
    assert store.threads(owner,'NOx')[0]['id']==b
    assert store.load(owner,a)['state']==state


def test_corrupt_saved_payload_is_reported_as_invalid_record(tmp_path,material):
    path=tmp_path/'h.sqlite3';store=HistoryStore(path);owner,thread=new_id(),new_id();state=calculation(material)
    store.save(owner,thread,state,{},state['messages'])
    with sqlite3.connect(path) as db:db.execute('UPDATE threads SET payload=?',(b'corrupt',))
    with pytest.raises(ValueError,match='저장된 기록'):store.load(owner,thread)
