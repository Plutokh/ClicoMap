"""Portable extraction-to-calculation lineage, without connection credentials."""
from copy import deepcopy
import math
from clicomap.planning.documents import fingerprint

VERSION='question_input_lineage_v1'


def _equal(a,b):
    if type(a) in (int,float) and type(b) in (int,float):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)
    return a==b


def _conflicts(local,ai):
    return [dict(field=k,local=local[k],ai=ai[k],used='local') for k in sorted(local.keys()&ai.keys()) if not _equal(local[k],ai[k])]


def _validate_proposals(step):
    from .conversation_parse import NUMBERS
    from .extraction_grounding import grounded_numeric,grounded_goal
    accepted=[p for p in step['proposals'] if p.get('status')=='accepted']
    if len({p['key'] for p in accepted})!=len(accepted):raise ValueError('AI 채택 기록의 키가 중복됩니다.')
    for proposal in accepted:
        key,value,quote=proposal['key'],proposal.get('value'),proposal.get('quote')
        if not isinstance(quote,str) or not quote.strip() or quote not in step['message']:raise ValueError('AI 채택 근거가 해당 질문 원문과 다릅니다.')
        if key in NUMBERS and grounded_numeric(key,value,quote,step['message']) is not True:raise ValueError('AI 채택 근거의 숫자·단위가 다릅니다.')
        if key in ('portfolio_goal','primary_pollutant') and not grounded_goal(value,quote,step['message']):raise ValueError('AI 채택 근거의 목표 물질이 다릅니다.')


def _validate_failure(step):
    from .provider import ProviderErrorCode
    code=step.get('failure_code')
    if code is not None and (code not in {c.value for c in ProviderErrorCode}|{'condition_grounding'} or step.get('interpreter')!='local_fallback'):
        raise ValueError('AI 해석 실패 단계의 기록을 확인하세요.')


def _rows(result,trace):
    from .conversation_parse import LABELS,SPECIES_KEYS
    fields=result['adapter_request']['fields'];r=result['document']['request'];u=result['document'].get('unit_response',{})
    resolved=u.get('resolved',{});rows=[]
    mapping={'budget_million':('budget_krw','원'),'years':('years','년'),'days':('days','일'),
        'region':('region','지역 코드'),'start':('start','날짜'),'objective':('mode','기준'),
        'bus_quantity':('bus_quantity','대'),'boiler_quantity':('boiler_quantity','대'),
        'bus_capacity':('bus_capacity','대 상한'),'boiler_capacity':('boiler_capacity','대 상한'),
        'daily_km':('daily_km','km/대/일'),'speed_kmh':('speed_kmh','km/h'),
        'annual_gas_m3':('annual_gas_m3','m³/대/년'),'reference_efficiency':('reference_efficiency','비율'),
        'vehicle_month':('vehicle_month','제작월'),'lead_days':('lead_days','일'),
        'calendar_end':('end','날짜'),'lead_months':('lead_months','달력 개월'),'gas_price_krw_m3':('gas_price_krw_m3','원/m³')}
    for key in sorted(fields):
        value=fields[key]
        if key in ('portfolio_basis','portfolio_menu','capacity_mode','illustrative','reference_period','specialist_kind','support_mode','calendar_mode','calendar_recheck','funding_mode','funding_pending','execution_scope','quantity_mode','quantity_basis','quantity_scope'):continue
        source=trace;past=False
        if key not in trace['local_updates'] and key not in trace['ai_updates']:
            for step in reversed(trace.get('steps',[])[:-1]):
                if key in step.get('applied_fields',{}) and _equal(step['applied_fields'][key],value) and (key in step['local_updates'] or key in step['ai_updates']):source=step;past=True;break
        origin='이전 대화에서 유지 · 개별 대조 기록 없음'
        if key in source['local_updates'] and key in source['ai_updates'] and _equal(source['local_updates'][key],source['ai_updates'][key]):origin='AI·문장 대조 일치'
        elif key in source['local_updates']:origin='문장 해석·단위 환산'
        elif key in source['ai_updates']:origin='AI 추출·원문 대조'
        if past:origin='앞선 대화의 '+origin
        target,unit=mapping.get(key,(key,''));actual=r.get(target)
        if key=='budget_million' and 'budget_million' in r:actual=None if r['budget_million'] is None else r['budget_million']*1_000_000
        if key=='objective':actual=r.get('mode',r.get('objective'))
        if key in ('portfolio_goal','primary_pollutant'):actual=r.get('goal',r.get('primary_pollutant',result['document'].get('primary_pollutant')))
        if key=='execution_mode':actual='지정량 고정' if r.get('mode')=='fixed_effect' else '제약하 대안 선택'
        if key=='mix_mode':actual=r.get('allow_mix')
        if key=='view_purpose':actual='화면 우선순위 · 수치 목표와 별도'
        if key=='feasibility_mode':actual='우선 물질·미입력 예산 없이 조건부 대표안 검토'
        if key=='feasibility_evidence':actual='실제 현장 집행 가능성은 별도 검증 필요'
        if key=='feasibility_scope':actual='현장 검증과 별도로 조건부 설계 검토'
        if key=='released_nonincrease':actual='사용자가 명시적으로 제외한 물질 비증가 조건 · 충족 판정 아님'
        if key in ('period_months','years') and result['kind']=='calendar':actual={'start':r['start'],'end':r['end']};unit='달력 평가창'
        if key=='evidence_preference':actual='공개자료·대용값·가정을 구분한 시나리오 허용'
        if key=='energy_detail':actual='연료량·변동비를 지원금과 별도 표시'
        if key in ('vehicle_fund_krw','boiler_fund_krw'):
            actual=r.get('policy_fund_caps_krw',{}).get(key.removesuffix('_fund_krw'));unit='원 한도'
        if key.startswith('advisory_') and key.endswith('_fund_krw'):actual='참고 배분 · 명시적 전용 허용으로 한도 적용 제외';unit='원 참고액'
        if key=='execution_focus':actual=r.get('policy_focus');unit='비교 정책 범위'
        if key=='fund_transfer':actual='목적별 한도 해제 사용자 시나리오 · 실제 전용 권한 확인 전' if value=='allowed' else '목적별 재원 한도 유지'
        if result['kind']=='capacity':
            capacity_mapping={'boiler_capacity':'eligible_quantity_cap','boiler_quantity':'requested_quantity','boiler_applicants':'applicant_quantity','boiler_fund_krw':'boiler_fund_krw','unit_support_krw':'unit_support_krw'}
            if key in capacity_mapping:actual=r[capacity_mapping[key]]
            if key in ('boiler_capacity','boiler_quantity','boiler_applicants'):unit='가구 ·1가구1대 설계'
            if key=='execution_focus':actual='가정용 LNG 보일러 지원금의 물량 산정'
            if key in ('years','days','start','period_months','calendar_end','lead_days','lead_months','daily_km','speed_kmh','annual_gas_m3','reference_efficiency','vehicle_month','portfolio_goal','primary_pollutant','objective','execution_mode','vehicle_fund_krw'):actual='이번 재정상 지원 물량 산정에 미사용'
        display_value=value
        if key=='inventory_proxy_basis':
            display_value='CAPSS 연료 대용 시나리오 별도 확인'
            actual='전후 같은 계수 · 인벤토리 부피 기준 일치 · 세 물질 추가 방지처리0 가정' if r.get('inventory_fuel_permissions') else '이번 산정에 미사용'
        if result['kind']=='calendar':
            if key=='group':actual='실제 달력의 평가창'
            translations={'evidence_preference':{'scenario_allowed':'공개자료·대용값 구분 예비 비교 허용'},'energy_detail':{'fuel':'연료량·변동비'},
                'execution_focus':{'vehicle':'차량 장치','boiler':'LNG 보일러','both':'두 연결 후보'},'fund_transfer':{'allowed':'사용자가 전용 허용','forbidden':'목적별 한도 유지','recheck':'재확인 필요'},
                'execution_mode':{'fixed':'지정 대수 고정','optimize':'제약 안의 실행 대수 선택'},'group':{'long':'설비 투자'},
                'view_purpose':{'effects':'감축 효과','budget':'예산 내 대안','target':'목표 달성','comparison':'대안 비교','evidence':'판단 근거','feasibility':'조건 충족 가능안'}}
            translations.update({'feasibility_mode':{'conditional_feasibility_v1':'조건 충족 가능안'},'feasibility_evidence':{'site_required':'현장 집행 가능성 요청'},'feasibility_scope':{'scenario_confirmed':'조건부 설계 별도 검토'}})
            display_value=translations.get(key,{}).get(value,value) if isinstance(value,str) else value
        for species,short in SPECIES_KEYS.items():
            if key==short+'_minimum_tonnes':
                actual=(r.get('minimum_tonnes_by_pollutant') or (r.get('minimum_tonnes') if isinstance(r.get('minimum_tonnes'),dict) else {})).get(species);unit='t'
        candidates=[c for c in r.get('candidates',[]) if c['id']!='baseline']
        if candidates:
            industrial=key.startswith('industrial_');vehicle=key.startswith('vehicle_')
            bare=key[len('industrial_'):] if industrial else key[len('vehicle_'):] if vehicle else key
            relevant=[c for c in candidates if (not industrial and not vehicle) or c['policy'].startswith('industrial')==industrial]
            if bare in ('investment','operating','savings'):
                actual={c['name']:c.get(bare) for c in relevant};unit='백만원'
            if bare.endswith('_pct'):
                species='NOx' if bare=='reduction_pct' else next((s for s,k in SPECIES_KEYS.items() if bare==k+'_pct'),None)
                if species:
                    actual={c['name']:c.get('effects',{}).get(species,{}).get('reduction_pct',c.get('reduction_pct')) for c in relevant};unit='%'
                elif bare=='activity_pct':
                    actual={c['name']:{s:e['reduction_pct'] for s,e in c.get('effects',{}).items() if e.get('method')=='shared_activity'} for c in relevant};unit='%'
        if any(v['field']==key for v in result['document'].get('unused_inputs',[])):origin+=' · 지정 실행량0으로 효과 계산에 미사용'
        rows.append(dict(항목=LABELS.get(key,key),해석값=deepcopy(display_value),해석단위='백만원' if key=='budget_million' else unit,
            계산전달값=deepcopy(actual),계산단위=unit,입력근거=origin))
    for key,label,used,unit,basis in [
        ('daily_km','차량 일평균 주행거리',resolved.get('daily_km'),'km/대/일',resolved.get('daily_basis','')),
        ('speed_kmh','속도 경우',resolved.get('speeds_kmh'),'km/h','고정속도 경우 · 관측 분포 아님'),
        ('annual_gas_m3','보일러 기준 연료량',resolved.get('annual_reference_gas_m3'),'m³/대/년','명시한 검토 가정'),
        ('reference_efficiency','기존 효율',resolved.get('reference_efficiency'),'비율','명시한 검토 가정')]:
        inactive=((result['document'].get('model')=='fixed_execution_effects_v1' or result['kind']=='calendar' and r.get('mode')=='fixed_effect') and
            (r['bus_quantity']==0 if key in ('daily_km','speed_kmh') else r['boiler_quantity']==0))
        if key not in fields and used is not None and not inactive:
            rows.append(dict(항목=label,해석값='질문에 미입력',해석단위=unit,계산전달값=deepcopy(used),계산단위=unit,입력근거=basis))
    return rows


def create(result,extraction):
    if extraction is None:return None
    fields=result['adapter_request']['fields']
    if extraction.get('applied_fields')!=fields:raise ValueError('질문 해석 기록과 실제 계산 입력이 다릅니다.')
    trace=dict(version=VERSION,result_seal=result['seal'],message=extraction['message'],interpreter=extraction['interpreter'],
        input_fields=deepcopy(fields),calculation_request=deepcopy(result['document']['request']),
        local_updates=deepcopy(extraction.get('local_updates',{})),ai_updates=deepcopy(extraction.get('ai_updates',{})),
        proposals=deepcopy(extraction.get('proposals',[])),conflicts=_conflicts(extraction.get('local_updates',{}),extraction.get('ai_updates',{})))
    if extraction.get('failure_code') is not None:trace['failure_code']=extraction['failure_code']
    steps=[]
    for step in [*extraction.get('prior_steps',[]),extraction]:
        # Regional IAM records quote spans as context for discussion. Those
        # records remain in the conversation but are not calculation inputs.
        if step is not extraction and isinstance(step.get('local_updates'),list) and isinstance(step.get('ai_updates'),list):
            continue
        item={k:deepcopy(step.get(k,{} if k in ('local_updates','ai_updates','applied_fields') else [] if k=='proposals' else 'local' if k=='interpreter' else '')) for k in ('message','interpreter','local_updates','ai_updates','applied_fields','proposals')}
        if step.get('failure_code') is not None:item['failure_code']=step['failure_code']
        item['conflicts']=_conflicts(item['local_updates'],item['ai_updates']);steps.append(item)
    trace['steps']=steps[-13:]
    trace['rows']=_rows(result,trace);trace['seal']=fingerprint(trace)
    return trace


def validate(trace,result):
    unsigned=deepcopy(trace);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal or trace.get('version')!=VERSION:raise ValueError('질문 해석 전달 기록이 변경되었습니다.')
    if trace.get('result_seal')!=result['seal'] or trace.get('input_fields')!=result['adapter_request']['fields'] or trace.get('calculation_request')!=result['document']['request']:
        raise ValueError('해석된 조건과 계산에 전달된 값이 일치하지 않습니다.')
    if trace.get('rows')!=_rows(result,trace):raise ValueError('입력 전달 표와 원래 조건이 다릅니다.')
    if trace.get('conflicts')!=_conflicts(trace['local_updates'],trace['ai_updates']):raise ValueError('AI·문장 대조 충돌 기록이 원래 값과 다릅니다.')
    _validate_failure(trace)
    _validate_proposals(trace)
    accepted={p['key']:p.get('value') for p in trace['proposals'] if p.get('status')=='accepted'}
    for key,value in trace['ai_updates'].items():
        if key not in accepted or not _equal(accepted[key],value):raise ValueError('AI 제안 대조 기록과 채택한 값이 다릅니다.')
    for key,value in trace['input_fields'].items():
        update=trace['local_updates'] if key in trace['local_updates'] else trace['ai_updates']
        if key in update and not _equal(update[key],value):raise ValueError('질문 해석값과 실제 적용 필드가 다릅니다.')
    if trace.get('steps'):
        if len(trace['steps'])>13:raise ValueError('질문 해석 이력의 보존 범위를 초과했습니다.')
        for step in trace['steps']:
            _validate_failure(step)
            if step.get('interpreter') not in ('local','compatible_llm','local_fallback'):raise ValueError('앞선 대화의 해석 경로를 확인하세요.')
            _validate_proposals(step)
            if step['conflicts']!=_conflicts(step['local_updates'],step['ai_updates']):raise ValueError('앞선 대화의 대조 기록이 다릅니다.')
            proposed={p['key']:p.get('value') for p in step['proposals'] if p.get('status')=='accepted'}
            for key,value in step['ai_updates'].items():
                if key not in proposed or not _equal(proposed[key],value):raise ValueError('앞선 AI 제안과 채택한 값이 다릅니다.')
            for key,value in step['applied_fields'].items():
                updates=step['local_updates'] if key in step['local_updates'] else step['ai_updates']
                if key in updates and not _equal(updates[key],value):raise ValueError('앞선 대화의 적용 값이 다릅니다.')
        last=trace['steps'][-1]
        if last['applied_fields']!=trace['input_fields'] or any(last[k]!=trace[k] for k in ('message','interpreter','local_updates','ai_updates','proposals','conflicts')):raise ValueError('마지막 입력 전달 단계가 현재 기록과 다릅니다.')
        if last.get('failure_code')!=trace.get('failure_code'):raise ValueError('마지막 AI 해석 실패 단계의 기록이 다릅니다.')
    if trace.get('interpreter') not in ('local','compatible_llm','local_fallback'):raise ValueError('해석 경로를 확인하세요.')
    return trace


def append_csv(content,trace):
    import csv,io,json
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    writer.writerows(csv.reader(io.StringIO(content.decode('utf-8-sig'))))
    def safe(value):
        if isinstance(value,str):return json.dumps({'text':value},ensure_ascii=False)
        if isinstance(value,(dict,list)):return json.dumps(value,ensure_ascii=False,sort_keys=True)
        return value
    for row in trace['rows']:
        writer.writerow([safe(v) for v in ['질문해석·계산전달',trace['interpreter'],'',row['항목'],
            '해석: '+str(row['해석값'])+' '+row.get('해석단위',''),row['계산전달값'],row['계산단위'],row['입력근거']]])
    return buf.getvalue().encode('utf-8-sig')
