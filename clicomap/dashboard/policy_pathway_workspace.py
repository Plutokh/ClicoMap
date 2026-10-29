"""Staged input review and timeline board; the LLM is not in the numerical path."""
from copy import deepcopy
from datetime import date
from urllib.parse import urlsplit
import json,math
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.planning.policy_pathways import months,SPECIES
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
    st.caption('질문의 복잡한 조건을 계획표로 확인합니다. 원문 전체가 자동 반영된 상태는 아닙니다. 아래 값과 사업 범위를 확인한 뒤 계산해 주세요.')
    saved=state.get('fields',{}).get('pathway_request')
    with st.expander('사업 입력 파일로 이어서 검토'):
        if saved:st.download_button('사업 입력 파일 저장',json.dumps(saved,ensure_ascii=False,indent=2),'policy-pathway-input.json','application/json',key='pathway_input_export_'+suffix)
        upload=st.file_uploader('이 도구의 사업 입력 JSON',type=['json'],key='pathway_upload_'+suffix)
        st.caption('성과 분기·관측/가정·기존 설비·효과 경우·공통 배출원 상한을 포함하는 버전1 입력입니다. 보고서 JSON이 아닌 사업 입력 파일을 사용하세요.')
        if upload and st.button('입력 파일의 조건으로 계산',key='pathway_upload_run_'+suffix):
            try:on_ready(json.loads(upload.getvalue().decode('utf-8')))
            except (ValueError,KeyError,TypeError,OverflowError) as exc:st.error(str(exc))
    names={x['code']:x['name'] for x in resources.get('regions',[])}
    regions=list(names);region=draft.get('region') or (saved['region'] if saved else None)
    if not regions:st.warning('지역 목록이 필요합니다.');return
    left,right=st.columns(2)
    region=left.selectbox('대상 지역',regions,index=regions.index(region) if region in regions else regions.index('11680') if '11680' in regions else 0,format_func=lambda x:names[x],key='pathway_region_'+suffix)
    start=right.date_input('실행계획 시작 월',value=date.fromisoformat(saved['start']+'-01') if saved else date(date.today().year+1,1,1),key='pathway_start_'+suffix).strftime('%Y-%m')
    initial_years=min(5,max(1,(saved['months']+11)//12)) if saved else min(5,max(draft.get('years',3),max((int(k)+1 for k in draft.get('annual_budgets',{})),default=1)))
    years=st.number_input('평가 연수',1,5,initial_years,key='pathway_years_'+suffix)
    annual=[]
    for y in range(int(years)):
        value=draft.get('annual_budgets',{}).get(y,draft.get('annual_budgets',{}).get(str(y)))
        if value is None and saved and y*12<saved['months']:value=sum(saved['budget_krw'][y*12:(y+1)*12])
        annual.append(dict(연차=y+1,가용예산_원=value))
    st.markdown('**연차별 가용 예산**')
    annual_frame=st.data_editor(_rows(annual),hide_index=True,disabled=['연차'],key='pathway_annual_'+suffix,
        column_config={'가용예산_원':st.column_config.NumberColumn('가용예산(원)',min_value=0,step=1000000,required=True)},width='stretch')
    st.caption('각 연차의 시작 월에 예산이 들어오는 계획입니다. 월별 표에서 교부 시점을 바꿀 수 있습니다. 빈 예산은 임의로 채우지 않습니다.')
    carry=st.checkbox('남는 예산을 다음 연차로 이월',value=saved['carryover'] if saved else True,key='pathway_carry_'+suffix)
    policy_text=state.get('question','')
    other=bool(__import__('re').search(r'산업|집진|방지시설|항만|육상전원|도로|물청소|음식점|조리매연|농가|암모니아',policy_text))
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
        values=[_int(x,'연차별 예산') for x in annual_frame['가용예산_원']]
        from clicomap.planning.pathway_evidence import public_request
        if basis!='직접 사업 설계':
            req=public_request(resources,region,start,values,focus=focus,goal=goal)
            if basis=='공개 참고와 직접 설계 함께':
                from clicomap.planning.mixed_pathways import combine
                req=combine(req,_base_custom(int(years)*12,custom))
        else:
            req=dict(schema=1,region=region,region_name=names[region],start=start,months=int(years)*12,mode='max_reduction',goal=goal,budget_krw=[values[t//12] if t%12==0 else 0 for t in range(int(years)*12)],carryover=carry,budget_period_months=12,discount_rate=.045,policies=_base_custom(int(years)*12,custom),targets=[],rules=[],observations=[],frozen_months=0,cost_scope=scope,source_limits=[],provenance={'kind':'user_declared','sources':[]})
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
        req['carryover']=carry
        req['discount_rate']=discount/100
    except (ValueError,TypeError,KeyError):
        req=None;ready=False;st.caption('연차별 예산과 필수 사업 입력을 채우면 월별 세부 계획을 열 수 있습니다.')
    if ready:
        if any(p['domain']!='user_design' for p in req['policies']):
            st.warning('공개 참고 후보의 기본 재고와 월 시공 상한은 총예산을 단가로 나눈 계산상 상한입니다. 관내 적격 대상이나 실제 시공 능력의 관측치가 아니므로 현장에 맞게 수정하세요.')
        key='pathway_detail_'+suffix
        policy_rows=[]
        for p in req['policies']:policy_rows.append(dict(정책=p['id'],이름=p['name'],재고=p['stock'],월시공=p['capacity'][0],준비개월=p['lead_months'],효과지연개월=p['lag_months'],상승개월=p['ramp_months'],수명개월=p['life_months'],연저하율=p['decay_annual'],대당월관리원=p['opex_krw'][0]))
        policy_edit=st.data_editor(_rows(policy_rows),hide_index=True,disabled=['정책','이름'],key=key,width='stretch')
        for p,row in zip(req['policies'],policy_edit.to_dict('records')):
            if _int(row['월시공'],'시공 상한')!=p['capacity'][0]:p['capacity']=[_int(row['월시공'],'시공 상한')]*req['months']
            if _int(row['대당월관리원'],'월관리비')!=p['opex_krw'][0]:p['opex_krw']=[_int(row['대당월관리원'],'월관리비')]*req['months']
            p.update(stock=_int(row['재고'],'재고'),lead_months=_int(row['준비개월'],'준비 개월'),lag_months=_int(row['효과지연개월'],'효과 지연'),ramp_months=float(row['상승개월']),life_months=_int(row['수명개월'],'수명'),decay_annual=float(row['연저하율']))
            if p['id']=='bus' and p['life_months']>36:st.warning('공개 버스 장치는 효과 근거 범위가36개월입니다. 더 긴 수명 입력은 별도 검증이 필요합니다.');ready=False
            p['effect_basis']+=' / 위 계획표의 준비·지연·상승·수명·저하율은 사용자 확인 시나리오.'
        with st.expander('월별 교부·시공·참여·가동·발주계획 조정'):
            budget_rows=[dict(월=m,가용예산_원=b) for m,b in zip(months(req['start'],req['months']),req['budget_krw'])]
            budget_edit=st.data_editor(_rows(budget_rows),disabled=['월'],hide_index=True,key='pathway_cash_'+suffix,width='stretch')
            req['budget_krw']=[_int(x,'월별 예산') for x in budget_edit['가용예산_원']]
            for p in req['policies']:
                st.markdown('**'+p['name']+'**')
                row=[dict(월=m,설치상한=p['capacity'][t],참여율=p['participation'][t],가동률=p['duty'][t],대당설치원=p['capex_krw'][t],대당월관리원=p['opex_krw'][t],고정발주대수=p['orders'][t]) for t,m in enumerate(months(req['start'],req['months']))]
                edited=st.data_editor(_rows(row),disabled=['월'],hide_index=True,key='pathway_months_'+p['id']+suffix,width='stretch')
                data=edited.to_dict('records')
                for field,col,integer in [('capacity','설치상한',True),('participation','참여율',False),('duty','가동률',False),('capex_krw','대당설치원',True),('opex_krw','대당월관리원',True)]:p[field]=[_int(x[col],col) if integer else float(x[col]) for x in data]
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
    if st.button('계획표의 조건·가정을 확인하고 계산',type='primary',disabled=not ready,key='pathway_run_'+suffix,width='stretch'):
        try:on_ready(req)
        except (ValueError,TypeError,KeyError,OverflowError) as exc:st.error(str(exc))

def render_result(result):
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result);d=result['document'];tab=result['tables'];goal=d['request']['goal']
    st.subheader(result['title']);st.info(result['summary'])
    a,b,c=st.columns(3);a.metric('평가창 지출',f'{d["nominal_spend_krw"]:,.0f}원');b.metric('할인 지출',f'{d["discounted_spend_krw"]:,.0f}원');c.metric('평가창 밖 관리비 참고',f'{d["tail_operation_krw"]:,.0f}원')
    if d['request']['cost_scope']=='public_support':st.caption('위 금액은 공공지원 지출 범위입니다. 공개 참고의 추가 월 관리지원0원은 실제 설비 운영비가0원이라는 뜻이 아닙니다. 전체 설치·민간 부담·운영비는 별도입니다.')
    if any('총예산/대당 지원액' in p['effect_basis'] for p in d['request']['policies']):st.warning('공개 참고 후보의 기본 적격 재고와 시공 상한은 예산에서 계산한 가정입니다. 이 계획의 대상 물량이 실제로 존재하거나 시행 가능하다는 뜻은 아닙니다.')
    increases=[s for s,v in d['totals'].items() if v['low_kg'] is not None and v['low_kg']<0]
    if increases:st.warning('함께 확인할 배출 증가 가능 물질: '+', '.join(increases)+'. 음수 순감축량은 배출 증가이며 NOx 감축과 상쇄해 숨기지 않았습니다.')
    if result.get('comparison_documents'):
        with st.container(border=True):
            rows=tab['실행 경로·민감도 비교']
            goal_column=st.column_config.TextColumn('누적 최소 (kg)') if any(isinstance(x['누적최소_kg'],str) for x in rows) else st.column_config.NumberColumn('누적 최소 (kg)',format='%.3f')
            st.markdown('**실행 경로·민감도 비교**');st.dataframe(_display_frame(rows),hide_index=True,width='stretch',column_config={'누적최소_kg':goal_column,'지출_원':st.column_config.NumberColumn('지출 (원)',format='%.0f'),'할인지출_원':st.column_config.NumberColumn('할인 지출 (원)',format='%.0f')})
            fig=go.Figure()
            for label,doc in [('현재 입력 계획',d),*((x['name'],x['document']) for x in result['comparison_documents'])]:
                if doc['totals'][goal]['low_kg'] is not None:fig.add_trace(go.Scatter(x=[m['month'] for m in doc['monthly']],y=[m['cumulative_low_kg'][goal] for m in doc['monthly']],mode='lines',name=label))
            fig.update_layout(height=280,yaxis_title=goal+' 누적 직접 순감축 kg');st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='pathway_comparison_chart')
            st.caption('참고안은 표시한 교부·시차 가정을 바꾼 별도 조건입니다. 원래 재원 조건에서 실행할 수 있는 안이나 실제 미래 예측으로 해석하지 않습니다.')
    left,right=st.columns(2)
    with left,st.container(border=True):
        st.markdown('**월별 신규 설치와 예산**');st.dataframe(tab['연차별 재정·설치 원장'],hide_index=True,width='stretch')
        fig=go.Figure()
        for p in d['request']['policies']:fig.add_trace(go.Bar(x=[m['month'] for m in d['monthly']],y=d['orders'][p['id']],name=p['name']))
        fig.update_layout(barmode='stack',height=270,yaxis_title='신규 설치 대/개소');st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='pathway_order_chart')
    with right,st.container(border=True):
        st.markdown('**효과가 쌓이는 경로**');fig=go.Figure()
        for s in (goal,'PM2.5') if goal!='PM2.5' else ('PM2.5','NOx'):
            if d['totals'][s]['low_kg'] is not None:fig.add_trace(go.Scatter(x=[m['month'] for m in d['monthly']],y=[m['cumulative_low_kg'][s] for m in d['monthly']],name=s+' 경우 중 최소',mode='lines'))
        fig.update_layout(height=270,yaxis_title='누적 직접 순감축 kg');st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='pathway_effect_chart')
        st.caption('준공·효과 지연 전에는 효과가 없고, 기존 설비는 신규 예산 중단 후에도 수명·가동률에 따라 작동합니다. 경우의 범위는 통계적 신뢰구간이 아닙니다.')
    context=result.get('observation_context')
    if context is not None:
        with st.container(border=True):
            st.markdown('**지역의 과거 관측**')
            if context['monthly']:
                fig=go.Figure(go.Scatter(x=[r['month'] for r in context['monthly']],y=[r['pm25'] for r in context['monthly']],mode='lines+markers',connectgaps=False))
                fig.update_layout(height=240,yaxis_title='관측 PM2.5 (µg/m³)',margin=dict(l=5,r=5,t=10,b=5));st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='pathway_observation_chart')
                st.caption(f"유효 일값 {sum(r['valid_days'] for r in context['monthly']):,} / {sum(r['expected_days'] for r in context['monthly']):,}일")
            if context['reason']:st.caption(context['reason'])
            st.caption('과거 관측은 지역 대기농도의 배경 정보입니다. 입력한 정책의 미래 직접 배출 변화나 정책 인과효과로 사용하지 않습니다.')
            with st.expander('관측의 출처와 완결성'):
                st.dataframe(tab['지역의 과거 관측'],hide_index=True,width='stretch')
                for note in context['notes']:st.write('• '+note)
                source=context.get('source',{});url=source.get('url') if isinstance(source,dict) else None
                if isinstance(url,str) and urlsplit(url).scheme in ('http','https'):st.link_button('과거 관측 출처 안내',url)
    st.markdown('**공동 물질·목표·성과 분기**');st.dataframe(_display_frame(tab['9종 공동 배출 변화']),hide_index=True,width='stretch')
    st.dataframe(tab['효과 발생 시점'],hide_index=True,width='stretch')
    for title in ('시점별 목표','성과 분기'):
        if tab[title]:st.markdown('**'+title+'**');st.dataframe(tab[title],hide_index=True,width='stretch')
    if d['violations']:st.warning('설정 제약을 충족하지 않는 항목이 있습니다. 진단안을 실행 가능·목표 달성으로 해석하지 않습니다.');st.dataframe(d['violations'],hide_index=True,width='stretch')
    with st.expander('월별 원장·모든 입력과 해석 범위'):
        st.dataframe(_display_frame(tab['월별 실행·효과']),hide_index=True,width='stretch');st.dataframe(result['inputs'],hide_index=True,width='stretch')
        for s in result['limitations']:st.write('• '+s)
        for source in d['request']['provenance'].get('sources',[]):
            url=source.get('url') if isinstance(source,dict) else None
            if isinstance(url,str) and urlsplit(url).scheme in ('http','https'):st.link_button(source.get('title',source.get('id','공개 근거')),url)
