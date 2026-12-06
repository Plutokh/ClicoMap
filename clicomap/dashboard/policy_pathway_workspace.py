"""Staged input review and timeline board; the LLM is not in the numerical path."""
from copy import deepcopy
from datetime import date
import json,math
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.planning.policy_pathways import months,SPECIES
from clicomap.planning.pathway_service import fiscal_schema
from clicomap.reporting.policy_pathways import tables
from .theme import style_fig

def _rows(value):return pd.DataFrame(value)
def _display_frame(rows):
    frame=pd.DataFrame(rows)
    for col in frame:
        vals=frame[col].dropna()
        if any(isinstance(x,str) for x in vals) and any(type(x) in (int,float) for x in vals):frame[col]=frame[col].map(lambda x:'' if _empty(x) else f'{x:,.3f}' if type(x) in (int,float) else str(x))
    return frame
def _empty(v):return v is None or isinstance(v,float) and math.isnan(v)
def _int(v,label):
    if _empty(v) or float(v)!=int(v):raise ValueError(label+'을 정수로 입력해 주세요.')
    return int(v)

def _base_custom(n,rows):
    policies=[];reserved={str(row['사업ID']) for row in rows if not _empty(row.get('사업ID'))}
    for i,row in enumerate(rows):
        effects={s:None if _empty(row[s+'_kg/년']) else float(row[s+'_kg/년']) for s in SPECIES}
        if not str(row['효과 근거']).strip() or not str(row['비용 근거']).strip() or not any(v is not None for v in effects.values()):raise ValueError('사업의 효과값과 효과·비용 근거를 입력해 주세요. 음수 감축량은 배출 증가입니다.')
        pid=str(row['사업ID']) if not _empty(row.get('사업ID')) else 'custom_'+str(i+1)
        if _empty(row.get('사업ID')):
            counter=i+1
            while pid in reserved:counter+=1;pid='custom_'+str(counter)
            reserved.add(pid)
        effects_basis=str(row['효과 근거']);cost_basis=str(row['비용 근거'])
        prefix='사용자 제시·검증 전: '
        policies.append(dict(id=pid,name=str(row['사업']),domain='user_design',pool=str(row['배출원']),stock=_int(row['적격 재고'],'적격 재고'),capacity=[_int(row['월 설치 상한'],'월 설치 상한')]*n,
          participation=[1.]*n,capex_krw=[_int(row['대당 설치비_원'],'설치비')]*n,opex_krw=[_int(row['대당 월운영비_원'],'월운영비')]*n,duty=[1.]*n,orders=[None]*n,existing=[],
          lead_months=_int(row['준비_개월'],'준비기간'),lag_months=_int(row['효과지연_개월'],'효과 지연'),ramp_months=float(row['상승시간상수_개월']),life_months=_int(row['수명_개월'],'수명'),decay_annual=float(row['연성능저하_%'])/100,
          seasonal_weights=[1/12]*12,effects_annual_kg={'declared':effects},effect_basis=effects_basis if effects_basis.startswith(prefix) else prefix+effects_basis,cost_basis=cost_basis if cost_basis.startswith(prefix) else prefix+cost_basis))
    if not policies:raise ValueError('후보 사업을 하나 이상 입력해 주세요.')
    return policies

def _custom_rows(saved,*,only_declared=False):
    return [dict(사업ID=p['id'],사업=p['name'],배출원=p['pool'],**{'적격 재고':p['stock'],'월 설치 상한':p['capacity'][0],'대당 설치비_원':p['capex_krw'][0],'대당 월운영비_원':p['opex_krw'][0],
      '준비_개월':p['lead_months'],'효과지연_개월':p['lag_months'],'상승시간상수_개월':p['ramp_months'],'수명_개월':p['life_months'],'연성능저하_%':p['decay_annual']*100,
      **{s+'_kg/년':next(iter(p['effects_annual_kg'].values())).get(s) for s in SPECIES},'효과 근거':p['effect_basis'],'비용 근거':p['cost_basis']}) for p in saved['policies'] if not only_declared or p['domain']=='user_design']

def _merge_custom(req,saved):
    """Editing a header must preserve detailed schedules, existing stock and rules."""
    merged=deepcopy(saved)
    for key in ('region','region_name','goal','cost_scope'):merged[key]=req[key]
    for year in range((req['months']+11)//12):
        a=year*12;b=a+12
        if sum(merged['budget_krw'][a:b])!=sum(req['budget_krw'][a:b]):merged['budget_krw'][a:b]=req['budget_krw'][a:b]
    byid={p['id']:p for p in req['policies']}
    for p in merged['policies']:
        updated=byid[p['id']]
        for key in ('name','pool','stock','lead_months','lag_months','ramp_months','life_months','decay_annual','effect_basis','cost_basis'):p[key]=updated[key]
        for key in ('capacity','capex_krw','opex_krw'):
            if updated[key][0]!=p[key][0]:p[key]=updated[key]
        first=next(iter(p['effects_annual_kg']));values=updated['effects_annual_kg']['declared']
        old={s:p['effects_annual_kg'][first].get(s) for s in SPECIES}
        if old!=values:
            cases=p['effects_annual_kg']
            if 'monthly_effects_kg' in p or any({s:effect.get(s) for s in SPECIES}!=old for effect in cases.values()):raise ValueError('여러 효과 경우·월별 물리계수가 있는 사업의 효과값 변경은 사업 입력 파일에서 경우별로 해 주세요.')
            for case in cases:p['effects_annual_kg'][case]=deepcopy(values)
    return merged


def _merge_mixed(req,saved):
    """Keep detailed schedules while applying edits to declared candidates."""
    old=deepcopy(saved);new=deepcopy(req)
    old['policies']=[p for p in old['policies'] if p['domain']=='user_design']
    new['policies']=[p for p in new['policies'] if p['domain']=='user_design']
    edited=_merge_custom(new,old)
    byid={p['id']:p for p in edited['policies']}
    merged=deepcopy(saved)
    merged.update(region=req['region'],region_name=req['region_name'],goal=req['goal'])
    merged['budget_krw']=edited['budget_krw']
    merged['policies']=[byid.get(p['id'],p) for p in merged['policies']]
    return merged

def render_inputs(state,resources,on_ready):
    try:_render_inputs(state,resources,on_ready)
    except (ValueError,KeyError,TypeError,OverflowError) as exc:st.warning('입력 표를 확인해 주세요. '+str(exc))

def _render_inputs(state,resources,on_ready):
    suffix=str(state['revision']);draft=state.get('fields',{}).get('pathway_draft',{})
    st.subheader('기간별 실행계획')
    st.caption('먼저 필요한 조건과 각 값의 출처를 확인하세요. 월별 교부·시공·가동은 세부 일정에서 조정할 수 있습니다.')
    sources=draft.get('source_funding')
    if sources:
        from clicomap.assistant.pathway_source_funds import SOURCES
        with st.expander('출처별 재원·교부·소멸 조건 확인'):
            rows=[]
            for source in sorted(set(sources['amounts_krw'])|set(sources['shares'])|set(sources['grants'])):
                amount=sources['amounts_krw'].get(source)
                expiry=sources['expiry'].get(source)
                calendar=sources.get('expiry_calendar',{}).get(source)
                amount_basis=sources.get('amount_basis',{}).get(source)
                if calendar:
                    balance_note=' / '.join(calendar)+' 소멸'
                elif source in sources['expiry']:
                    balance_note=expiry+' 소멸' if expiry else '평가기간 이월 가능'
                else:
                    balance_note='배정 금액 0원' if amount==0 else '소멸·이월 조건 확인 필요'
                rows.append(dict(재원=SOURCES[source],금액=f'{amount:,}원' if amount is not None else '총액 확인 필요',
                    금액구분='사용자 총액 · 검증 전' if amount_basis=='declared_total' else '수정한 실행계획 계정의 합계 · 입력 시나리오' if amount_basis=='confirmed_plan_account' else '명시한 월 교부액의 합계',
                    교부=' / '.join(at+': '+f'{value:,}원' for at,value in sorted(sources['grants'].get(source,{}).items())) or ('교부액 0원' if amount==0 else '교부 월 확인 필요'),
                    잔액=balance_note,
                    사용후보={'all':'모든 후보','bus':'버스','boiler':'보일러'}.get(sources.get('eligibility',{}).get(source),'단일 후보에 한정 · 여러 후보면 확인 필요'),
                    매칭=str(sources['shares'][source])+'%' if source in sources['shares'] else '독립 재원으로 제시' if sources['mode']=='independent' else '부담 기준 확인 필요'))
            st.dataframe(rows,hide_index=True,width='stretch')
            st.caption('재원 금액·교부·소멸은 사용자 시나리오입니다. 실제 회계 자료가 아니며 잔액 소멸만으로 전액 집행 의무를 충족했다고 판정하지 않습니다.')
    saved=state.get('fields',{}).get('pathway_request')
    with st.expander('사업 입력 파일로 이어서 검토'):
        if saved:st.download_button('사업 입력 파일 저장',json.dumps(saved,ensure_ascii=False,indent=2),'policy-pathway-input.json','application/json',key='pathway_input_export_'+suffix)
        upload=st.file_uploader('이 도구의 사업 입력 JSON',type=['json'],key='pathway_upload_'+suffix)
        st.caption('버전1·2, 재원 계정의 버전3, 비용별 매칭·최소 지급액의 버전4 입력을 지원합니다. 보고서 JSON이 아닌 사업 입력 파일을 사용하세요.')
        if upload and st.button('입력 파일의 조건으로 계산',key='pathway_upload_run_'+suffix):
            try:on_ready(json.loads(upload.getvalue().decode('utf-8')))
            except (ValueError,KeyError,TypeError,OverflowError) as exc:st.error(str(exc))
    names={x['code']:x['name'] for x in resources.get('regions',[])}
    regions=list(names);region=draft.get('region') or (saved['region'] if saved else None)
    if not regions:st.warning('지역 목록이 필요합니다.');return
    provided_region=region
    provided_start=(saved or {}).get('start') or draft.get('start')
    left,right=st.columns(2)
    region=left.selectbox('대상 지역',regions,index=regions.index(region) if region in regions else None,format_func=lambda x:names[x],key='pathway_region_'+suffix)
    left.caption('사용자 입력' if region and (region!=provided_region or not saved) else '저장한 실행계획' if region else '미입력')
    assumed_start=date(date.today().year+1,1,1)
    start=right.date_input('실행계획 시작 월',value=date.fromisoformat(provided_start+'-01') if provided_start else assumed_start,key='pathway_start_'+suffix).strftime('%Y-%m')
    right.caption('검토 가정' if not provided_start and start==assumed_start.strftime('%Y-%m') else '저장한 실행계획' if saved and start==provided_start else '사용자 입력')
    initial_years=min(5,max(1,(saved['months']+11)//12)) if saved else min(5,max(draft.get('years',3),max((int(k)+1 for k in draft.get('annual_budgets',{})),default=1)))
    years=st.number_input('평가 연수',1,5,initial_years,key='pathway_years_'+suffix)
    st.caption('저장한 실행계획' if saved and years==initial_years else '사용자 입력' if years!=initial_years or draft.get('years') else '검토 가정')
    annual=[]
    st.markdown('**연차별 가용 예산**')
    year_columns=st.columns(min(int(years),3))
    for y in range(int(years)):
        value=draft.get('annual_budgets',{}).get(y,draft.get('annual_budgets',{}).get(str(y)))
        if value is None and saved and y*12<saved['months']:value=sum(saved['budget_krw'][y*12:(y+1)*12])
        with year_columns[y%len(year_columns)]:
            amount=st.number_input(f'{y+1}년 차 가용 예산(원)',min_value=0,value=None if value is None else int(value),
                                   step=1_000_000,key=f'pathway_annual_{suffix}_{y}')
            st.caption('미입력' if amount is None else '사용자 입력' if amount!=value or not saved else '저장한 실행계획')
        annual.append(amount)
    st.caption('각 연차의 시작 월에 예산이 들어오는 계획입니다. 월별 표에서 교부 시점을 바꿀 수 있습니다. 빈 예산은 임의로 채우지 않습니다.')
    carry=st.checkbox('남는 예산을 다음 연차로 이월',value=saved['carryover'] if saved else draft.get('literal_operations',{}).get('carryover',{}).get('value',True),disabled=bool(saved and fiscal_schema(saved)>=3),key='pathway_carry_'+suffix)
    if saved and fiscal_schema(saved)>=3:st.caption('이 계획은 계정별 이월·소멸 조건을 적용합니다. 전체 계정의 이월 여부는 대화로 바꾸거나 입력 파일에서 계정별 조건을 조정할 수 있습니다.')
    policy_text=state.get('question','')
    from clicomap.assistant.pathway_conversation import includes_other_policy

    other=includes_other_policy(policy_text)
    kind=saved['provenance']['kind'] if saved else None
    basis_options=['공개 참고 후보','직접 사업 설계','공개 참고와 직접 설계 함께']
    basis_index=2 if kind=='mixed_public_and_declared' else 1 if other or kind=='user_declared' else 0
    basis=st.radio('사업 근거 연결',basis_options,index=basis_index,horizontal=True,key='pathway_basis_'+suffix)
    goal=st.selectbox('우선 감축 물질',list(SPECIES),index=list(SPECIES).index(draft.get('goal','NOx')) if draft.get('goal','NOx') in SPECIES else 0,key='pathway_goal_'+suffix)
    mode_options=['예산 내 누적 감축 최대','목표 달성 최소 지출','지정한 설치계획 평가']
    mode=st.selectbox('계획 방식',mode_options,index=['max_reduction','min_cost','evaluate'].index(saved['mode']) if saved else 0,key='pathway_mode_'+suffix)
    discount=st.number_input('연 할인율(검토 가정 %)',0.,100.,saved['discount_rate']*100 if saved else 4.5,step=.1,key='pathway_discount_'+suffix)
    ready=True
    if basis!='직접 사업 설계':
        st.info('공개 계수·공공지원 참고단가가 연결된 후보는 경유버스 장치와 LNG 보일러입니다. 원래 질문의 다른 기술을 자동 대체하지 않습니다. 선택한 후보에 대한 예비 설계입니다.')
        saved_ids={p['id'] for p in saved['policies'] if p['domain']!='user_design'} if saved else set()
        initial_focus='boiler' if saved_ids=={'boiler'} or not saved and '보일러' in policy_text and '버스' not in policy_text else 'bus' if saved_ids=={'bus'} or not saved and '버스' in policy_text and '보일러' not in policy_text else 'both'
        focus=st.selectbox('비교할 공개 참고 후보',['both','boiler','bus'],index=['both','boiler','bus'].index(initial_focus),format_func=lambda x:dict(both='버스 장치 + LNG 보일러',boiler='LNG 보일러 지원',bus='경유버스 PM·NOx 장치')[x],key='pathway_focus_'+suffix)
    if basis!='공개 참고 후보':
        custom=_custom_rows(saved,only_declared=kind=='mixed_public_and_declared') if saved and kind in ('user_declared','mixed_public_and_declared') else [dict(사업ID='custom_1',사업='입력할 사업',배출원='독립 배출원1',**{'적격 재고':None,'월 설치 상한':None,'대당 설치비_원':None,'대당 월운영비_원':None,'준비_개월':0,'효과지연_개월':0,'상승시간상수_개월':0.,'수명_개월':36,'연성능저하_%':0.,**{s+'_kg/년':None for s in SPECIES},'효과 근거':'','비용 근거':''})]
        custom=st.data_editor(_rows(custom),num_rows='dynamic',hide_index=True,disabled=['사업ID'],key='pathway_custom_'+suffix,width='stretch').to_dict('records')
        st.caption('효과는 시설·대수 한 단위의 연간 순감축 kg입니다. 계수 미확보 물질은 비워 두세요. 계절별 비중은 입력 파일로 바꿀 수 있으며 표의 기본은 월별 균등 가정입니다.')
        if basis=='공개 참고와 직접 설계 함께':st.warning('직접 입력 후보의 설치비·월운영비 칸에는 동일한 공공지원 지출만 입력하세요. 전체 사업비나 민간부담과 합산하지 않습니다. 입력 효과는 공개 후보의 각 속도·계절 경우에서 같은 값으로 유지하며 자체 불확실성은 미평가입니다.')
    scope_index=0 if basis!='직접 사업 설계' or saved and kind=='user_declared' and saved['cost_scope']=='public_support' else 1
    scope=st.selectbox('계산 비용 범위',['public_support','project_cost'],index=scope_index,format_func=lambda x:'공공지원 지출' if x=='public_support' else '입력한 설치·운영 사업비',key='pathway_scope_'+('public_' if basis!='직접 사업 설계' else 'custom_')+suffix,disabled=basis!='직접 사업 설계')
    try:
        values=[_int(x,'연차별 예산') for x in annual]
        from clicomap.planning.pathway_evidence import public_request
        if basis!='직접 사업 설계':
            req=public_request(resources,region,start,values,focus=focus,goal=goal)
            if basis=='공개 참고와 직접 설계 함께':
                from clicomap.planning.mixed_pathways import combine
                req=combine(req,_base_custom(int(years)*12,custom))
        else:
            req=dict(schema=1,region=region,region_name=names[region],start=start,months=int(years)*12,mode='max_reduction',goal=goal,budget_krw=[values[t//12] if t%12==0 else 0 for t in range(int(years)*12)],carryover=carry,budget_period_months=12,discount_rate=.045,policies=_base_custom(int(years)*12,custom),targets=[],rules=[],observations=[],frozen_months=0,cost_scope=scope,source_limits=[],provenance={'kind':'user_declared','sources':[]})
        if saved and saved.get('schema',1)>=2 and (saved['region']!=region or saved['start']!=start or saved['months']!=int(years)*12 or {p['id'] for p in saved['policies']}!={p['id'] for p in req['policies']}):
            st.warning('지역·기간·후보를 바꾸면 기존 용도 예산·고정비의 적용 범위를 다시 확인해야 합니다. 기존 제약을 삭제하지 않았습니다. 새 질문 또는 사업 입력 파일로 범위를 명시해 주세요.')
            raise ValueError('용도별 재정 조건의 범위 확인이 필요합니다.')
        if saved and saved['region']==region and saved['start']==start and saved['months']==int(years)*12 and basis=='공개 참고 후보' and {p['id'] for p in saved['policies']}=={p['id'] for p in req['policies']}:
            staged_budget=req['budget_krw'];req=deepcopy(saved);req['goal']=goal;req.update(region=region,region_name=names[region])
            for year,value in enumerate(values):
                a=year*12;b=a+12
                if sum(req['budget_krw'][a:b])!=value:req['budget_krw'][a:b]=staged_budget[a:b]
        elif saved and saved['start']==start and saved['months']==int(years)*12 and basis=='직접 사업 설계' and {p['id'] for p in saved['policies']}=={p['id'] for p in req['policies']}:
            req=_merge_custom(req,saved)
        elif saved and saved['region']==region and saved['start']==start and saved['months']==int(years)*12 and basis=='공개 참고와 직접 설계 함께' and saved['provenance']['kind']=='mixed_public_and_declared' and {p['id'] for p in saved['policies']}=={p['id'] for p in req['policies']}:
            req=_merge_mixed(req,saved)
        elif len(req['policies'])==1:
            req['policies'][0].update(draft.get('timing',{}))
        if not saved:
            from clicomap.assistant.pathway_intake import apply as apply_conditions
            req=apply_conditions(req,draft,preview=True)
        req['carryover']=carry
        req['discount_rate']=discount/100
    except (ValueError,TypeError,KeyError):
        req=None;ready=False;st.caption('연차별 예산과 필수 사업 입력을 채우면 월별 세부 계획을 열 수 있습니다.')
    if ready:
        if any(p['domain']!='user_design' for p in req['policies']):
            st.warning('공개 참고 후보의 기본 재고와 월 시공 상한은 총예산을 단가로 나눈 계산상 상한입니다. 관내 적격 대상이나 실제 시공 능력의 관측치가 아니므로 현장에 맞게 수정하세요.')
        if fiscal_schema(req)>=2:
            st.caption('대당월관리원은 가동률에 비례하는 단가입니다. 대당월고정관리원은 가동률0에서도 준공 후 수명 내에 발생합니다. 두 칸에 같은 비용을 중복 입력하지 마세요.')
        if req.get('schema')==5:st.caption('기본 지연·상승 조건은 기존 설치분과 앞선 발주분에 유지합니다. 신규 발주 시점별 조건은 대화 또는 사업 입력 파일에서 조정하세요.')
        from .pathway_checklist import render as render_checklist

        render_checklist(req,draft,suffix)
        for p in req['policies']:
            if p['id']=='bus' and p['life_months']>36:st.warning('공개 버스 장치는 효과 근거 범위가36개월입니다. 더 긴 수명 입력은 별도 검증이 필요합니다.');ready=False
        with st.expander('월별 교부·시공·참여·가동·발주계획 조정'):
            budget_rows=[dict(월=m,가용예산_원=b) for m,b in zip(months(req['start'],req['months']),req['budget_krw'])]
            budget_edit=st.data_editor(_rows(budget_rows),disabled=['월'],hide_index=True,key='pathway_cash_'+suffix,width='stretch')
            req['budget_krw']=[_int(x,'월별 예산') for x in budget_edit['가용예산_원']]
            for p in req['policies']:
                st.markdown('**'+p['name']+'**')
                row=[dict(월=m,설치상한=p['capacity'][t],참여율=p['participation'][t],가동률=p['duty'][t],대당설치원=p['capex_krw'][t],대당월관리원=p['opex_krw'][t],고정발주대수=p['orders'][t]) for t,m in enumerate(months(req['start'],req['months']))]
                if 'fixed_opex_krw' in p:
                    for t,item in enumerate(row):item['대당월고정관리원']=p['fixed_opex_krw'][t]
                edited=st.data_editor(_rows(row),disabled=['월'],hide_index=True,key='pathway_months_'+p['id']+suffix,width='stretch')
                data=edited.to_dict('records')
                meta=req['provenance'].get('derived_delivery_bounds',{}).get(p['id'])
                if meta and [_int(x['설치상한'],'설치상한') for x in data]!=p['capacity']:meta['capacity']=False
                for field,col,integer in [('capacity','설치상한',True),('participation','참여율',False),('duty','가동률',False),('capex_krw','대당설치원',True),('opex_krw','대당월관리원',True)]:p[field]=[_int(x[col],col) if integer else float(x[col]) for x in data]
                if 'fixed_opex_krw' in p:p['fixed_opex_krw']=[_int(x['대당월고정관리원'],'월고정 관리비') for x in data]
                p['orders']=[None if _empty(x['고정발주대수']) else _int(x['고정발주대수'],'고정 발주') for x in data]
                if mode=='지정한 설치계획 평가':p['orders']=[0 if v is None else v for v in p['orders']]
        with st.expander('마감시점별 공동 물질 목표'):
            target_rows=[dict(마감월차=x['month']+1,물질=x['species'],목표kg=x['minimum_kg'],누적또는당월=x['kind']) for x in req['targets']]
            targets=st.data_editor(pd.DataFrame(target_rows,columns=['마감월차','물질','목표kg','누적또는당월']),num_rows='dynamic',hide_index=True,key='pathway_targets_'+suffix,width='stretch',column_config={'마감월차':st.column_config.NumberColumn(min_value=1,max_value=req['months'],step=1),'물질':st.column_config.SelectboxColumn(options=list(SPECIES)),'목표kg':st.column_config.NumberColumn(min_value=0),'누적또는당월':st.column_config.SelectboxColumn(options=['cumulative','monthly'])})
            req['targets']=[dict(month=_int(x['마감월차'],'마감 월차')-1,species=x['물질'],minimum_kg=float(x['목표kg']),kind=x['누적또는당월']) for x in targets.to_dict('records')]
        with st.expander('같은 배출원에 적용되는 정책의 중복 상한'):
            st.caption('같은 배출원 이름을 사용하는 정책은 알려진 모든 물질에 대해 월별 감축 합계 상한이 필요합니다. 이 상한은 물질별 중복을 제한하는 입력 가정이며 시설 간 상호작용이나 화학반응을 계산하지 않습니다. 독립 배출원이라면 서로 다른 이름을 사용하세요.')
            existing_bounds=[dict(배출원=b['pool'],물질=b['species'],월=m,상한kg=value) for b in req['source_limits'] for m,value in zip(months(req['start'],req['months']),b['monthly_kg'])]
            bounds=st.data_editor(pd.DataFrame(existing_bounds,columns=['배출원','물질','월','상한kg']),num_rows='dynamic',hide_index=True,key='pathway_source_limits_'+suffix,
                column_config={'배출원':st.column_config.SelectboxColumn(options=sorted({p['pool'] for p in req['policies']})),'물질':st.column_config.SelectboxColumn(options=list(SPECIES)),'월':st.column_config.SelectboxColumn(options=months(req['start'],req['months'])),'상한kg':st.column_config.NumberColumn(min_value=0)},width='stretch')
            grouped={}
            for b in bounds.to_dict('records'):
                key=(b['배출원'],b['물질']);month=b['월']
                if month not in months(req['start'],req['months']) or month in grouped.setdefault(key,{}):raise ValueError('배출원·물질별 월이 빠졌거나 중복됐습니다.')
                if _empty(b['상한kg']):raise ValueError('배출원 상한을 입력하세요.')
                grouped[key][month]=float(b['상한kg'])
            req['source_limits']=[]
            for (pool,species),values in grouped.items():
                if set(values)!=set(months(req['start'],req['months'])):raise ValueError('각 배출원·물질의 모든 평가 월 상한을 입력하세요.')
                req['source_limits'].append(dict(pool=pool,species=species,monthly_kg=[values[m] for m in months(req['start'],req['months'])]))
        with st.expander('기존 설비와 확정된 과거 실적'):
            req['frozen_months']=int(st.number_input('이미 확정된 과거 월수',0,req['months'],req['frozen_months'],key='pathway_frozen_'+suffix))
            st.caption('과거 월의 발주량은 월별 표에서 반드시 숫자로 입력해야 합니다. 신규 재고는 기존 설치분을 제외한 추가 설치 상한입니다. 준공 후 경과월과 기사용 주행량을 확인하세요.')
            oldrows=[dict(정책=p['id'],대수=e['quantity'],준공후개월=e['age_months'],기사용량=e['activity_used']) for p in req['policies'] for e in p['existing']]
            existing=st.data_editor(pd.DataFrame(oldrows,columns=['정책','대수','준공후개월','기사용량']),num_rows='dynamic',hide_index=True,key='pathway_existing_'+suffix,column_config={'정책':st.column_config.SelectboxColumn(options=[p['id'] for p in req['policies']]),'대수':st.column_config.NumberColumn(min_value=0,step=1),'준공후개월':st.column_config.NumberColumn(min_value=0,step=1),'기사용량':st.column_config.NumberColumn(min_value=0)},width='stretch')
            for p in req['policies']:p['existing']=[]
            for e in existing.to_dict('records'):
                selected=next((p for p in req['policies'] if p['id']==e['정책']),None)
                if selected is None:raise ValueError('기존 설비의 정책을 선택해 주세요.')
                selected['existing'].append(dict(quantity=_int(e['대수'],'기존 대수'),age_months=_int(e['준공후개월'],'준공 경과월'),activity_used=float(e['기사용량'])))
        with st.expander('성과 확인 뒤 예산 증액·삭감 규칙'):
            st.caption('판단 지표와 기준, 이후 예산 배수 및 해당 판단 월의 값을 입력합니다. 미래 값은 가정이며 예측·관측으로 취급하지 않습니다. 분기 전 발주는 같은 상태로 고정한 뒤 미래만 재계산합니다.')
            rule_rows=[dict(판단월차=e['at_month']+1,변경시작월차=e['from_month']+1,지표=e['indicator'],비교=e['operator'],기준=e['threshold'],예산배수=e['budget_multiplier']) for e in req['rules']]
            rules=st.data_editor(pd.DataFrame(rule_rows,columns=['판단월차','변경시작월차','지표','비교','기준','예산배수']),num_rows='dynamic',hide_index=True,key='pathway_rules_'+suffix,column_config={'비교':st.column_config.SelectboxColumn(options=['lt','ge'])},width='stretch')
            req['rules']=[dict(at_month=_int(e['판단월차'],'판단 월')-1,from_month=_int(e['변경시작월차'],'변경 시작 월')-1,indicator=str(e['지표']),operator=e['비교'],threshold=float(e['기준']),budget_multiplier=float(e['예산배수'])) for e in rules.to_dict('records')]
            orows=[dict(판단월차=e['month']+1,지표=e['indicator'],값=e['value'],구분=e['basis'],출처=e['source']) for e in req['observations']]
            observed=st.data_editor(pd.DataFrame(orows,columns=['판단월차','지표','값','구분','출처']),num_rows='dynamic',hide_index=True,key='pathway_observations_'+suffix,column_config={'구분':st.column_config.SelectboxColumn(options=['observed','scenario'])},width='stretch')
            req['observations']=[dict(month=_int(e['판단월차'],'판단 월')-1,indicator=str(e['지표']),value=float(e['값']),basis=e['구분'],source=str(e['출처'])) for e in observed.to_dict('records')]
        req['mode']={'예산 내 누적 감축 최대':'max_reduction','목표 달성 최소 지출':'min_cost','지정한 설치계획 평가':'evaluate'}[mode]
        from clicomap.planning.pathway_comparison import OPTIONS
        req['comparisons']=st.multiselect('추가 실행 경로·민감도 비교(최대3개)',list(OPTIONS),default=saved.get('comparisons',[]) if saved else [],format_func=lambda x:OPTIONS[x][0],max_selections=3,key='pathway_comparisons_'+suffix)
        for flag in req['comparisons']:st.caption(OPTIONS[flag][1])
        st.caption('상승개월은 지수 반응의 시간상수입니다. 0이면 지연 이후 즉시 반응합니다. 전체 사업비는 공개 지원금보다 넓은 범위입니다. 효과 미확보 물질을0으로 간주하지 않습니다.')
        for p in req['policies']:st.caption(p['name']+' · '+p['effect_basis']+' '+p['cost_basis'])
        st.download_button('현재 사업 입력 저장',json.dumps(req,ensure_ascii=False,indent=2),'policy-pathway-input.json','application/json',key='pathway_draft_export_'+suffix)
    if draft.get('literal_issues'):
        st.warning(next(iter(draft['literal_issues'].values()))['prompt'])
        ready=False
    if any(key in state.get('fields',{}) for key in ('pending_funds','pending_fiscal','pending_performance','pending_pathway_edit')):
        st.warning((state.get('clarification') or {}).get('prompt','대화에서 미확인 변경을 확인하거나 취소한 뒤 계산해 주세요.'))
        ready=False
    if st.button('계획표의 조건·가정을 확인하고 계산',type='primary',disabled=not ready,key='pathway_run_'+suffix,width='stretch'):
        try:on_ready(req)
        except (ValueError,TypeError,KeyError,OverflowError) as exc:st.error(str(exc))

def render_effect_trend(document, *, key='pathway_compact_effect', height=150):
    chart=go.Figure()
    goal=document['request']['goal']
    months=[row['month'] for row in document['monthly']]
    for species in (goal,'PM2.5') if goal!='PM2.5' else ('PM2.5','NOx'):
        values=[row['cumulative_low_kg'][species] for row in document['monthly']]
        if any(value is not None for value in values):
            chart.add_scatter(x=months,y=values,name=species,mode='lines',connectgaps=False)
    if not chart.data:
        st.caption('월별 감축 추세를 표시할 수 있는 효과 값이 없습니다.')
        return
    chart.update_layout(height=height,yaxis_title='누적 직접 순감축 (kg)',margin=dict(t=22,b=26),
                        legend=dict(orientation='h',y=1.02,yanchor='bottom'))
    st.plotly_chart(style_fig(chart),width='stretch',key=key,config={'displayModeBar':False})


def render_result(result, *, overview_only=False):
    from .pathway_result_cache import bundle
    bundle(result)
    document=result['document']
    if not overview_only:
        st.subheader('정책 실행계획 · '+document['request']['region_name'])
    if document.get('schema')==5 and document['status']=='conditional_plan' and not document['request']['provenance'].get('conversation_scope_exclusions'):
        st.caption('입력한 후보·예산·효과 가정 안의 조건부 계획입니다. 기존 설비 조건 유지 · 신규 발주별 지연·상승 적용.')
    else:st.caption(result['summary'])
    spend,effect,units=st.columns(3)
    minimum=document['request']['mode']=='min_cost'
    amount=document['discounted_spend_krw' if minimum else 'nominal_spend_krw']
    from clicomap.planning.pathway_service import fiscal_schema
    schema=fiscal_schema(document['request'])
    public_evidence=result['tables'].get('국내 공개 근거와 적용 범위')
    sector_reference=document['request']['provenance'].get('sector_reference',{})
    spend.metric('현재가치 지출' if minimum else '공공지원 지출' if document['request']['cost_scope']=='public_support' else '사업 지출',f'{amount:,.0f}원' if schema==4 or public_evidence else f'{amount/1e8:,.2f}억원')
    goal=document['request']['goal']
    low=document['totals'][goal]['low_kg']
    effect.metric(goal+(' 누적 감축 · 대용 추정' if public_evidence and goal=='PM10' else ' 누적 최소 감축'),f'{low:,.2f} kg' if low is not None else '근거 확인 필요')
    if sector_reference.get('local_review'):
        installed=sum(document['orders'].get('industry_control',[]))
        units.metric('산업 설치 · 도로',f'{installed:,}개소 · 보류')
    elif sector_reference.get('road_operations'):
        road_orders=document['orders']
        installed=sum(road_orders.get('industry_control',[]))
        extra_days=sum(road_orders.get('road_extra',[]))
        rental_days=sum(road_orders.get('road_rental',[]))
        units.metric('산업 설치 · 도로 작업',f'{installed:,}개소 · {extra_days+rental_days:,}일')
    else:
        units.metric('신규 설치',f"{sum(sum(v) for v in document['orders'].values()):,}대/개소")
    if overview_only:
        st.markdown('### 월별 누적 감축 추세')
        st.caption('입력한 예산과 발주·가동 조건에서 계산한 월별 누적 순감축의 하한입니다.')
        render_effect_trend(document,key='cw_result_pathway_trend',height=260)
        return
    annual = result['tables']['연차별 재정·설치 원장']
    if len(annual)>1:
        st.markdown('**연도별 집행과 감축**')
        last_month = {row['month'][:4]: row for row in document['monthly']}
        annual_rows = []
        for row in annual:
            year = row['연도']
            reduction = last_month[year]['cumulative_low_kg'][goal]
            annual_rows.append({
                '연도': year, '가용 예산 (원)': f"{row['가용예산_원']:,.0f}",
                '지출 (원)': f"{row['합계지출_원']:,.0f}",
                f'연도 말 {goal} 누적 최소 감축 (kg)': (
                    f'{reduction:,.2f}' if reduction is not None else '근거 필요'),
            })
        st.table(pd.DataFrame(annual_rows).set_index('연도'))
        st.caption('입력한 예산과 설치·가동 조건으로 계산한 값입니다. 발주와 가동 시점은 월별 실행에서 확인하세요.')
    branching=bool(document['branch_events'])
    fiscal=bool(document.get('policy_spend_limits'));v2=schema>=2;funded=schema>=3;financed=schema==4
    purpose='매칭·집행' if financed else '성과별 예산' if branching and not minimum else '재원 계정' if funded and not minimum else '지출 상한' if fiscal and not minimum else {'max_reduction':'예산 배분','min_cost':'목표 달성','evaluate':'실행 효과'}[document['request']['mode']]
    if document.get('schema')==5 and not minimum and not financed:purpose='효과 적용 범위'
    extra=[]
    if document.get('schema')==5 and purpose!='효과 적용 범위':extra.append('효과 적용 범위')
    if branching and purpose!='성과별 예산':extra.append('성과별 예산')
    if fiscal and purpose!='지출 상한':extra.append('지출 상한')
    if funded and purpose!='재원 계정':extra.append('재원 계정')
    if funded:extra.append('계정별 월 원장')
    if purpose in ('매칭·집행','성과별 예산','지출 상한','재원 계정','효과 적용 범위'):extra.append('효과 경로')
    if v2:extra.append('운영비 구성')
    tab_key='pathway_result_tabs'
    if st.session_state.get('pathway_active_result_seal')!=result['seal']:
        st.session_state[tab_key]=purpose;st.session_state['pathway_active_result_seal']=result['seal']
    panels=st.tabs([purpose,'월별 실행','공동 물질','과거 관측','근거·가정','대안 비교']+extra,default=purpose,key=tab_key,on_change='rerun')
    overview,execution,pollutants,observed,evidence,alternatives=panels[:6]
    def response_table():
        columns=['정책','적용','발주시작','발주종료','대수','효과지연개월','상승시간상수개월']
        frame=_display_frame(result['tables']['발주 시점별 효과 조건'])[columns]
        frame=frame.rename(columns={'효과지연개월':'효과 지연(개월)','상승시간상수개월':'상승 시간상수(개월)'})
        st.dataframe(frame,height=150,row_height=24,hide_index=True,width='stretch')
    def effect_curve():
        render_effect_trend(document)
    def branch_table():
        clock=[m['month'] for m in document['monthly']]
        st.caption('미래 지표값은 명시 가정입니다. 성과 확인 전 발주를 고정한 뒤 이후 예산·설치만 다시 계산합니다. 조건부 예산은 정책 실행 참여율과 별도입니다.')
        rows=[]
        for event in document['branch_events']:
            start=event['from_month']
            rows.append(dict(판단월=clock[event['at_month']],지표='참여율(%)' if event['indicator']=='participation_pct' else event['indicator'],값=event['value'],
                구분='미래 가정' if event['basis']=='scenario' else '확정 과거 관측',조건=('미만 ' if event['operator']=='lt' else '이상 ')+str(event['threshold']),
                분기='적용' if event['triggered'] else '미적용',변경시작=clock[start],입력예산_원=document['request']['budget_krw'][start],분기후예산_원=document['monthly'][start]['budget_krw']))
            if 'fund' in event:
                f=next(f for f in document['request']['funds'] if f['id']==event['fund'])
                actual=next(x['grant_krw'] for x in document['fund_ledger'] if x['fund']==f['id'] and x['month_index']==start)
                rows[-1]={'계정':f['name'],**rows[-1]}
                rows[-1].update(계정=f['name'],입력예산_원=f['grants_krw'][start],분기후예산_원=actual)
        st.dataframe(rows,height=125,row_height=24,hide_index=True,width='stretch')
    def fiscal_table():
        st.caption('지정 기간의 설치·운영 합계 지출 상한입니다. 전체 가용 예산을 늘리지 않으며 지정되지 않은 기간에는 별도 상한을 추정하지 않습니다.')
        st.dataframe(_display_frame(result['tables']['정책별 지출 상한']),height=125,row_height=24,hide_index=True,width='stretch')
    def fund_table():
        st.caption('잔액은 입력 시나리오의 계산값입니다. 전용 재원은 다른 정책에 사용할 수 없습니다. 지급하지 못한 필요비용 '+f"{document['unpaid_expense_krw']:,.0f}"+'원.')
        cols=['계정','지급가능정책','분기반영교부_원','지급_원','기말잔액_원','불용_원']
        st.dataframe([{key:row[key] for key in cols} for row in result['tables']['재원 계정']],height=145,row_height=24,hide_index=True,width='stretch',column_config={'분기반영교부_원':'교부액(원)','지급_원':'지급액(원)','기말잔액_원':'모형상 잔액(원)','불용_원':'불용액(원)'})
    def financing_table():
        share,required=st.tabs(['비용별 매칭','최소 집행'])
        with share:
            st.caption('명시한 정책·비용·지급 기간의 분담입니다. 지출이 없거나 미지급이면 사업의 매칭 의무를 충족했다고 보지 않습니다.')
            rows=result['tables']['의무 매칭 검토']
            if rows:
                compact=[{'정책·비용':x['정책']+' / '+x['비용'],'지급기간':x['시작']+'~'+x['종료'],'요구비율':x['요구비율'],
                    '지급액(원)':f"{x['지급_원']:,.2f}",'미지급(원)':f"{x['미지급_원']:,.2f}",'판정':x['판정']} for x in rows]
                st.dataframe(compact,height=100,row_height=24,hide_index=True,width='stretch')
            else:st.info('입력한 의무 매칭 조건이 없습니다.')
        with required:
            st.caption('모형상 재원 지급액 기준입니다. 미지급 필요비용은 집행에 포함하지 않습니다. 부족액이 있으면 원래 의무를 충족한 계획이 아닙니다.')
            rows=result['tables']['최소 집행 검토']
            if rows:st.dataframe(_display_frame(rows),height=100,row_height=24,hide_index=True,width='stretch')
            else:st.info('입력한 최소 집행 조건이 없습니다.')
    with overview:
        if purpose=='효과 적용 범위':
            st.caption('신규 발주 월로 조건을 구분합니다. 지연·상승은 준공 후 기준이며 상세 근거는 「근거·가정」에서 확인할 수 있습니다.')
            response_table()
        elif financed:financing_table()
        elif branching and not minimum:branch_table()
        elif funded and not minimum:fund_table()
        elif fiscal and not minimum:fiscal_table()
        elif minimum:
            clock=[m['month'] for m in document['monthly']]
            st.caption(f"목표 달성 최소비용: 연 할인율 {document['request']['discount_rate']:.1%}의 현재가치 기준 · 기존 다른 목표·예산 제약도 유지")
            st.dataframe([dict(목표물질=t['species'],마감=clock[t['month']],구분='누적' if t['kind']=='cumulative' else '당월',
                목표kg=t['minimum_kg'],계산kg='추가 근거 필요' if t['value_kg'] is None else f"{t['value_kg']:,.2f}",
                부족kg='추가 근거 필요' if t['gap_kg'] is None else f"{t['gap_kg']:,.2f}",상태={'pass':'조건 충족','fail':'미달','unknown_effect':'근거 확인'}[t['status']]) for t in document['targets']],height=125,row_height=24,hide_index=True,width='stretch')
        else:
            effect_curve()
    for label,panel in zip(extra,panels[6:]):
        with panel:
            if label=='성과별 예산':branch_table()
            elif label=='지출 상한':fiscal_table()
            elif label=='재원 계정':fund_table()
            elif label=='계정별 월 원장':st.dataframe(_display_frame(result['tables']['계정별 월 원장']),height=180,hide_index=True,width='stretch')
            elif label=='효과 경로':effect_curve()
            elif label=='효과 적용 범위':response_table()
            else:
                st.caption('고정 관리비는 가동률0이어도 발생합니다. 나머지 운영비는 가동률에 비례합니다. 현장 비용의 구분 여부와0원 가정을 근거 탭에서 확인하세요.')
                st.dataframe(_display_frame(result['tables']['운영비 구성']),height=125,row_height=24,hide_index=True,width='stretch')
    with execution:
        st.dataframe(_display_frame(result['tables']['월별 실행·효과']),height=210,hide_index=True,width='stretch')
    with pollutants:
        st.dataframe(_display_frame(result['tables']['9종 공동 배출 변화']),height=210,hide_index=True,width='stretch')
    with observed:
        context=result.get('observation_context')
        from .compact_review_board import _history
        _history(context or {},'pathway_observation_chart',height=135)
    with evidence:
        with st.container(height=210,border=False):
            if public_evidence:
                st.dataframe(public_evidence,hide_index=True,width='stretch')
            for limitation in result['limitations']:st.write('• '+limitation)
            st.dataframe(result['inputs'],hide_index=True,width='stretch')
            st.dataframe(result['tables']['효과 발생 시점'],hide_index=True,width='stretch')
    with alternatives:
        rows=result['tables'].get('실행 경로·민감도 비교')
        if rows:st.dataframe(_display_frame(rows),height=210,hide_index=True,width='stretch')
        else:st.info('현재 실행계획의 조건을 대화로 바꾸면 이전 계산 기록과 함께 비교할 수 있습니다.')
