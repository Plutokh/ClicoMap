"""Browser-scoped, local conversation and frozen-analysis history.

Only the conversation contract is stored. Streamlit settings/session credentials
are never serialized. The anonymous browser identifier is not a login system.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from threading import RLock
from uuid import uuid4
from zoneinfo import ZoneInfo
import zlib

from clicomap.assistant.conversation_state import PENDING_INPUTS, calculation_source, result_revision
from clicomap.assistant.policy_assessment_pair_calendar import DRAFT as SHORT_PAIR_CALENDAR_DRAFT

STATE_KEYS = frozenset(('messages','fields','route','clarification','result','revision',
    'history','question','interpreter','extraction','extraction_history','calculation_input',
    'pending_recheck','pending_cost','pending_fixed_quantity',PENDING_INPUTS,SHORT_PAIR_CALENDAR_DRAFT,
    'explanation','explanation_only_scope',
    'forecast_context','forecast_policy','result_revision','policy_tradeoff','scope_guidance','history_compare',
    'input_focus','input_disambiguation','input_questions','cost_period_record','purpose_options','purpose_prompt','purpose_kind','purpose_queue','purpose_order',
    'purpose_remaining','purpose_unselected','purpose_advance','review_draft',
    'meeting_brief','source_review','emission_review','emission_intent','comparison_display','calendar_scope',
    'calendar_effect_draft','calendar_pending_effect','carried_calendar',
    'traffic_calendar_pending_edit','joint_input_draft','joint_decision_input',
    'joint_case_draft','joint_case_review','joint_case_history','joint_case_history_draft'))


def save_signature(thread, state, reviews):
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
    for chunk in encoder.iterencode(dict(thread=thread, state=state, reviews=reviews)):
        digest.update(chunk.encode('utf-8'))
    return digest.hexdigest()


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{32}',value):
        raise ValueError('기록 식별자를 확인할 수 없습니다.')
    return value


def new_id():return uuid4().hex


def snapshot(state,reviews,transcript):
    from clicomap.assistant.conversation_models import validate_result
    clean={k:deepcopy(v) for k,v in state.items() if k in STATE_KEYS}
    if not isinstance(clean.get('fields'),dict) or type(clean.get('revision')) is not int:
        raise ValueError('대화 기록의 조건을 확인할 수 없습니다.')
    for message in transcript:
        keys=set(message)
        if (not {'role','content'}<=keys<={'role','content','report_name','is_clarification'}
                or message['role'] not in ('user','assistant') or not isinstance(message['content'],str)):
            raise ValueError('대화 기록의 문장을 확인할 수 없습니다.')
        if 'is_clarification' in message and (message['role']!='assistant' or message['is_clarification'] is not True):
            raise ValueError('대화 기록의 조건 확인 표시를 확인할 수 없습니다.')
        if 'report_name' in message and (message['role']!='user' or not isinstance(message['report_name'],str)
                or not 0<len(message['report_name'].strip())<=255):
            raise ValueError('첨부한 보고서의 이름을 확인할 수 없습니다.')
    result=clean.get('result')
    if 'result_revision' in clean and (not result or type(clean['result_revision']) is not int or not 0<=clean['result_revision']<=clean['revision']):
        raise ValueError('계산 결과의 원래 기록을 확인할 수 없습니다.')
    if result:validate_result(result)
    frozen={}
    for key,review in reviews.items():
        from clicomap.reporting.municipal_brief import validate
        validate(review);frozen[str(key)]=deepcopy(review)
    payload=dict(state=clean,reviews=frozen,transcript=deepcopy(transcript))
    # Round-trip rejects non-finite numbers/non-JSON session objects.
    return json.loads(json.dumps(payload,ensure_ascii=False,allow_nan=False))


def _pack(value):
    return zlib.compress(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8'))


def _unpack(value):
    try:return json.loads(zlib.decompress(value))
    except (zlib.error,ValueError,TypeError) as exc:raise ValueError('저장된 기록을 확인할 수 없습니다.') from exc


def copy_history(source,target,owner,new_owner=None):
    """Move an ephemeral session into durable storage without trimming history."""
    identifier(owner);new_owner=identifier(new_owner or owner)
    with source._db() as old, target._db() as new:
        for table in ('threads','analyses'):
            for row in old.execute('SELECT * FROM '+table+' WHERE owner=?',(owner,)):
                values=list(row);values[0]=new_owner
                new.execute('INSERT OR IGNORE INTO '+table+' VALUES ('+','.join('?' for _ in values)+')',values)
        if old.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_scopes'").fetchone():
            for row in old.execute('SELECT owner,id,label,version FROM analysis_scopes WHERE owner=?',(owner,)):
                values=list(row);values[0]=new_owner
                new.execute('INSERT OR IGNORE INTO analysis_scopes VALUES (?,?,?,?)',values)


class HistoryStore:
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else None
        self.lock=RLock()
        self.memory=sqlite3.connect(':memory:',check_same_thread=False) if path is None else None
        if self.path:self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS threads (owner TEXT, id TEXT, title TEXT, created TEXT, updated TEXT, payload BLOB, PRIMARY KEY(owner,id))')
            db.execute('CREATE TABLE IF NOT EXISTS analyses (owner TEXT, id TEXT, thread_id TEXT, title TEXT, saved TEXT, revision INTEGER, payload BLOB, PRIMARY KEY(owner,id))')
            db.execute('CREATE TABLE IF NOT EXISTS analysis_scopes (owner TEXT, id TEXT, label TEXT, version INTEGER, PRIMARY KEY(owner,id))')

    @contextmanager
    def _db(self):
        with self.lock:
            db=self.memory or sqlite3.connect(self.path,timeout=10)
            db.row_factory=sqlite3.Row
            try:
                with db:yield db
            finally:
                if self.memory is None:db.close()

    def save(self,owner,thread_id,state,reviews,transcript):
        identifier(owner);identifier(thread_id)
        if not transcript:return
        payload=snapshot(state,reviews,transcript)
        title=next((m['content'] for m in transcript if m['role']=='user'),'정책 검토')[:80]
        now=datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='microseconds')
        records=[(result_revision(state),state['result'],True)] if state.get('result') else []
        records += [(h['revision'],h['result'],False) for h in state.get('history',[])]
        with self._db() as db:
            db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?) ON CONFLICT(owner,id) DO UPDATE SET title=excluded.title,updated=excluded.updated,payload=excluded.payload',
                (owner,thread_id,title,now,now,_pack(payload)))
            for revision,result,current in records:
                record_id=hashlib.sha256((thread_id+':'+str(revision)+':'+result['seal']).encode()).hexdigest()[:32]
                review=reviews.get(str(revision))
                if current:
                    analysis=deepcopy(payload)
                    pinned=state.get('forecast_policy',{}).get('result_revision')
                    analysis['state']['history']=[h for h in analysis['state'].get('history',[]) if h['revision']==pinned]
                    analysis['reviews']={key:entry for key,entry in analysis['reviews'].items() if key in (str(revision),str(pinned))}
                else:
                    from clicomap.assistant.conversation import new_state
                    old=new_state();request=result['adapter_request']
                    old.update(result=deepcopy(result),revision=revision,fields=deepcopy(request['fields']),
                        route='portfolio' if result['kind'] in ('requirements','calendar','capacity') else result['kind'],question=request['question'])
                    if source := calculation_source(state,result,revision=revision):
                        old['calculation_input']=deepcopy(source)
                    if result['kind']=='forecast':
                        old.update(fields={},forecast_context=dict(topic='daily',**request['fields']))
                    if result['kind']=='forecast_review':
                        fields=request['fields']
                        old.update(route='forecast',fields={},forecast_context=dict(topic='review',region=fields['region'],
                            review_window=[fields['review_start'],fields['review_end']]))
                        if 'review_focus' in fields:old['forecast_context']['review_focus']=deepcopy(fields['review_focus'])
                        if 'input_clock' in fields:old['forecast_context'].update(input_clock=deepcopy(fields['input_clock']),review_clock_mode=True)
                        if 'review_display' in fields:old['forecast_context']['review_display']=fields['review_display']
                        if fields.get('review_evidence')=='regional6':old['forecast_context']['review_regional_mode']=True
                        if 'review_decision' in fields:old['forecast_context']['review_decision']=deepcopy(fields['review_decision'])
                        if 'review_policy_replay' in fields:
                            event=fields['review_decision']
                            old['forecast_context'].update(topic='policy_replay',replay_fields={**deepcopy(fields['review_policy_replay']),
                                'region':fields['region'],'window':[fields['review_start'],fields['review_end']],
                                'clock':deepcopy(fields['input_clock']),'threshold':{k:event[k] for k in ('threshold','operator')}})
                    old['messages']=[dict(role='user',content=request['question']),dict(role='assistant',content=result['summary'])]
                    analysis=dict(state=old,reviews={str(revision):deepcopy(review)} if review else {},transcript=deepcopy(old['messages']))
                # Never replace an earlier frozen calculation with a later context.
                db.execute('INSERT OR IGNORE INTO analyses VALUES (?,?,?,?,?,?,?)',
                    (owner,record_id,thread_id,result['title'],now,revision,_pack(analysis)))
                from .history_scope import label,VERSION
                db.execute('INSERT OR IGNORE INTO analysis_scopes VALUES (?,?,?,?)',(owner,record_id,label(result),VERSION))

    def _scope_cache(self,db,owner):
        from .history_scope import label,VERSION
        rows=db.execute('SELECT a.id,a.title,a.payload FROM analyses a LEFT JOIN analysis_scopes s ON a.owner=s.owner AND a.id=s.id WHERE a.owner=? AND (s.id IS NULL OR s.version<>?)',(owner,VERSION))
        # Stream missing legacy labels; the compressed frozen payload is never rewritten.
        while True:
            batch=rows.fetchmany(32)
            if not batch:break
            for row in batch:
                try:value=label(_unpack(row['payload'])['state']['result'])
                except (ValueError,KeyError,TypeError):value=row['title']
                db.execute('INSERT INTO analysis_scopes VALUES (?,?,?,?) ON CONFLICT(owner,id) DO UPDATE SET label=excluded.label,version=excluded.version',
                    (owner,row['id'],value,VERSION))

    def threads(self,owner,query='',offset=0):
        identifier(owner)
        if type(offset) is not int or offset<0:raise ValueError('기록 페이지를 확인해 주세요.')
        with self._db() as db:
            return [dict(r) for r in db.execute('SELECT id,title,created,updated FROM threads WHERE owner=? AND title LIKE ? ORDER BY updated DESC LIMIT 100 OFFSET ?',(owner,'%'+query+'%',offset))]

    def analyses(self,owner,query='',offset=0):
        identifier(owner)
        if type(offset) is not int or offset<0:raise ValueError('기록 페이지를 확인해 주세요.')
        with self._db() as db:
            self._scope_cache(db,owner)
            pattern='%'+query+'%'
            return [dict(r) for r in db.execute('SELECT a.id,a.thread_id,a.title,a.saved,a.revision,t.title AS question,s.label AS scope FROM analyses a JOIN threads t ON a.owner=t.owner AND a.thread_id=t.id LEFT JOIN analysis_scopes s ON a.owner=s.owner AND a.id=s.id WHERE a.owner=? AND (a.title LIKE ? OR t.title LIKE ? OR s.label LIKE ? OR substr(a.saved,1,10) LIKE ?) ORDER BY a.saved DESC,a.revision DESC LIMIT 100 OFFSET ?',
                (owner,pattern,pattern,pattern,pattern,offset))]

    def load(self,owner,record_id,*,analysis=False):
        identifier(owner);identifier(record_id)
        with self._db() as db:
            table='analyses' if analysis else 'threads'
            row=db.execute('SELECT payload FROM '+table+' WHERE owner=? AND id=?',(owner,record_id)).fetchone()
        if row is None:raise ValueError('이 브라우저에서 열 수 있는 기록이 없습니다.')
        value=_unpack(row['payload'])
        return snapshot(value['state'],value['reviews'],value['transcript'])

    def load_saved_result(self,owner,record_id):
        """Read a frozen comparison result even if its original package was superseded."""
        from clicomap.planning.documents import fingerprint

        identifier(owner);identifier(record_id)
        with self._db() as db:
            row=db.execute('SELECT thread_id,revision,payload FROM analyses WHERE owner=? AND id=?',(owner,record_id)).fetchone()
        if row is None:
            raise ValueError('이 브라우저에서 열 수 있는 기록이 없습니다.')
        state=_unpack(row['payload'])['state']
        result=state['result']
        seal=result['seal']
        expected_id=hashlib.sha256((row['thread_id']+':'+str(row['revision'])+':'+seal).encode()).hexdigest()[:32]
        if (result_revision(state)!=row['revision'] or expected_id!=record_id
                or fingerprint({key:value for key,value in result.items() if key!='seal'})!=seal):
            raise ValueError('보관한 분석의 지문을 확인할 수 없습니다.')
        return result


def browser_profile():
    import streamlit.components.v1 as components
    component=components.declare_component('clicomap_history_profile',path=str(Path(__file__).with_name('history_profile')))
    value=component(key='cw_history_profile',default=None)
    if not isinstance(value,dict):return None
    try:identifier(value.get('id'))
    except ValueError:return None
    return dict(id=value['id'],persistent=value.get('persistent') is True)
