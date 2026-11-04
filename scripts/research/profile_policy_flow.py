"""Measure local data/conversation/report work; never call a provider or fit."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/flow_latency/2026-11-05'
QUESTIONS={
 'pathway':['서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 단계적으로 지원해줘. 기존 버스 장치2대, 준공 후1개월, 기사용 주행량0km.',
            '공개 참고 근거로 계획 만들기','버스 효과지연6개월','신규 설치분만'],
 'forecast_review':['서울 강남구2026년1월부터4월까지 PM2.5 예측이 실제와 얼마나 달랐는지 알려줘','고농도인 날은 얼마나 과소예측했어?','2026년5월부터10월까지로 바꿔줘']}


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def register():
    DIRECTORY.mkdir(parents=True,exist_ok=False)
    write(DIRECTORY/'protocol.json',dict(version='local_policy_flow_latency_v1',registered_at=datetime.now(timezone.utc).isoformat(),questions=QUESTIONS,
      baseline_commit='dfb59c5',threads=1,view_repeats=3,today='2026-11-05',actual_llm_api_calls=0,
      scope='Fresh Python process, existing OS disk cache; prepared/frozen policy and forecast data. Includes actual UI resource assembly, local response, regional observation context, durable in-memory history verification, verified download bundle and repeated-view resource/bundle work. Excludes browser painting, network, provider/key loading, Python executable startup and live forecasting/training. No claim of whole user-perceived latency.',
      parity='Per-turn result seals, questions, clarification text, routes, resource versions and memory shape must remain equal. Never skip source verification or numerical replay to improve time. No concurrent benchmark/fit jobs. Background OS load is uncontrolled.',
      producer_sha256=digest(Path(__file__))))
    print('Registered local latency questions/stages before measurements',flush=True)


def run(label,route):
    protocol=DIRECTORY/'protocol.json';p=json.loads(protocol.read_text(encoding='utf-8'));destination=DIRECTORY/(label+'-'+route+'.json')
    if destination.exists():raise FileExistsError('Preserve previous measurements')
    stages=[]
    def timed(name,call,**meta):
        start=perf_counter();value=call();elapsed=1000*(perf_counter()-start)
        stages.append(dict(stage=name,ms=elapsed,**meta));print(name,round(elapsed,2),'ms',flush=True)
        return value
    def imports():
        from clicomap.dashboard import conversation_workspace as ui
        from clicomap.assistant.conversation import respond,exports
        from clicomap.dashboard.pathway_result_cache import bundle,revision
        from clicomap.dashboard.conversation_history import HistoryStore,new_id
        from clicomap.reporting.policy_pathways import result as present
        from clicomap.planning.documents import fingerprint
        import clicomap.assistant.provider as provider
        def forbidden(*a,**k):raise AssertionError('No LLM provider calls in local workflow timing')
        provider.request_json=forbidden
        return ui,respond,exports,bundle,revision,HistoryStore,new_id,present,fingerprint
    ui,respond,exports,bundle,revision,HistoryStore,new_id,present,fingerprint=timed('import_ui_and_contracts',imports)
    def download(out):
        if hasattr(ui,'_verified_exports'):return ui._verified_exports(out)
        return bundle(out) if out['kind']=='pathway' else exports(out)
    store=HistoryStore();owner=new_id();thread=new_id();state=None;turns=[];resource_signatures=[]
    for i,text in enumerate(p['questions'][route]):
        data,errors=timed('assemble_resources',ui._resources,turn=i)
        resource_signatures.append(dict(keys=sorted(data),errors=errors,versions=data.get('versions'),
          capss_shape=list(data['capss'].shape),joint_shape=list(data['joint']['inventory'].shape) if data.get('joint') else None,
          portfolio_versions=data.get('portfolio',{}).get('versions'),seasonal_versions=data.get('seasonal',{}).get('versions')))
        state=timed('local_respond',lambda:respond(state,text,data,today=p['today'],use_llm=False),turn=i)
        out=state.get('result')
        if out and out['kind']=='pathway' and 'observation_context' not in out:
            context=timed('regional_observation_context',lambda:ui._policy_context(out['document']['request']['region']),turn=i)
            state['result']=present(out['document'],out['adapter_request']['question'],out.get('comparison_documents'),out.get('comparison_options'),context)
            out=state['result']
        timed('history_save_verify',lambda:store.save(owner,thread,state,{},state['messages']),turn=i)
        if out:
            exported=timed('first_verified_download_bundle',lambda:download(out),turn=i)
            assert json.loads(exported['json'])==out,'Export differs from result'
            for repeat in range(p['view_repeats']):
                timed('repeat_view_resources',ui._resources,turn=i,repeat=repeat)
                timed('repeat_view_bundle',lambda:download(out),turn=i,repeat=repeat)
        turns.append(dict(text=text,route=state.get('route'),kind=(out or {}).get('kind'),result_seal=(out or {}).get('seal'),
                          request_fingerprint=fingerprint((out or {}).get('document',{}).get('request')) if out else None,
                          clarification=state.get('clarification'),history_size=len(state.get('history',[]))))
    # Diagnostic profiler is additional work, never part of the timing samples.
    import cProfile,pstats
    profiler=cProfile.Profile();profiler.enable();ui._resources();profiler.disable();stats=pstats.Stats(profiler)
    top=[dict(file=Path(key[0]).name,line=key[1],function=key[2],calls=value[1],self_seconds=value[2],cumulative_seconds=value[3])
         for key,value in sorted(stats.stats.items(),key=lambda item:item[1][3],reverse=True)[:30]]
    code={str(path.relative_to(ROOT)):digest(path) for path in (ROOT/'clicomap').rglob('*.py')}
    write(destination,dict(version=p['version'],label=label,route=route,protocol_sha256=digest(protocol),producer_sha256=digest(Path(__file__)),
      recorded_at=datetime.now(timezone.utc).isoformat(),stages=stages,turns=turns,resource_signatures=resource_signatures,profile_extra_resource_call=top,
      result_cache_dependency_names=[row[0] for row in revision()],code_sha256=code,scope=p['scope'],actual_llm_api_calls=0))
    print('Saved',destination.name,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--register',action='store_true');parser.add_argument('--label');parser.add_argument('--route',choices=QUESTIONS);a=parser.parse_args()
    if a.register:register()
    elif a.label and a.route:run(a.label,a.route)
    else:parser.error('Use --register or --label NAME --route ROUTE')
