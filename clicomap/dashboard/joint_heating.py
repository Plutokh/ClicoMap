"""Joint heating results and bounded sizing beside the existing heat balance."""
import pandas as pd
import streamlit as st

from clicomap.planning.documents import fingerprint
from clicomap.planning.joint_heating import assess,size_units,VERSION
from clicomap.planning.joint_stationary import MASS_SPECIES
from clicomap.reporting.joint_heating import exports


def _frame(rows):
    # Evidence explanations and numeric values can share a display column.
    # Format object columns explicitly instead of relying on Arrow's repair.
    frame=pd.DataFrame(rows)
    def text(value):
        if value is None:return '필수 입력 확인 필요'
        if isinstance(value,float):return f'{value:,.6f}'.rstrip('0').rstrip('.')
        return str(value)
    for column in frame.columns:
        if frame[column].dtype=='object':frame[column]=frame[column].map(text)
    return frame


def _compute(data,request,search=None):
    key='hd_joint_sizing_record' if search is not None else 'hd_joint_basic_record'
    signature=fingerprint(dict(request=request,search=search,model=VERSION,versions=[x['versions'] if 'versions' in x else x['version'] for x in data]))
    saved=st.session_state.get(key)
    if saved and saved['signature']==signature:return saved
    doc=size_units(*data,request,search) if search is not None else assess(*data,request)
    saved=dict(signature=signature,doc=doc,output=exports(doc))
    st.session_state[key]=saved
    return saved


def _show(saved,prefix):
    output=saved['output'];doc=saved['doc']
    st.write(output['summary'])
    if output['candidates']:
        st.dataframe(_frame(output['candidates']),hide_index=True,width='stretch')
        if doc['engineering_pareto_unit_counts']:
            st.caption('같은 열수요의 대수·가스·전력 사용량에서 비교할 후보: '+', '.join(map(str,doc['engineering_pareto_unit_counts']))+'대. 물질·비용 제약 충족이나 투자수익률의 순위와 구분합니다.')
            if not doc['engineering_frontier_complete']:st.caption('미확인 운전·전력 경계가 있어 전체 후보의 사용량 비교는 아직 확정하지 않았습니다.')
        if output['transitions']:
            with st.expander('단가가 없을 때 보는 대수·에너지의 절충관계'):
                st.dataframe(_frame(output['transitions']),hide_index=True,width='stretch')
    if output['metrics']:
        st.dataframe(_frame(output['metrics']),hide_index=True,width='stretch')
    if output['emissions']:
        frame=_frame(output['emissions'])
        usable=doc['selected_assessment']['coverage'] if doc['kind']=='joint_heating_sizing' else doc['coverage']
        if usable['finite_bounds']:
            st.dataframe(frame[['물질','발전원','순감축_kg','방향']],hide_index=True,width='stretch')
            st.caption(f"{usable['total']}개 물질·발전원 조합 중 유한한 범위 {usable['finite_bounds']}개. 양수는 감축, 음수는 증가이며 물질을 합산하지 않습니다.")
        else:
            st.info('같은 열수요 충족·계수 전용·전력 경계를 확인해야 공동 배출의 순변화를 계산할 수 있습니다.')
        with st.expander('물질별 계수·범위와 확인할 자료'):
            st.dataframe(frame,hide_index=True,width='stretch')
    if output['costs']:
        with st.expander('선택 경계의 에너지비와 비용 범위'):
            st.dataframe(_frame(output['costs']),hide_index=True,width='stretch')
            st.caption('설치비·완전한 유지운영비·건강편익을 포함한 경제성 또는 실제 청구액이 아닙니다.')
    a,b,c=st.columns(3)
    a.download_button('공동 난방 보고서 HTML',output['html'],prefix+'.html','text/html',key=prefix+'_html')
    b.download_button('공동 난방 결과 CSV',output['csv'],prefix+'.csv','text/csv',key=prefix+'_csv')
    c.download_button('공동 난방 재현 JSON',output['json'],prefix+'.json','application/json',key=prefix+'_json')


def render(heating_data,heat_request):
    st.subheader('4. 다물질 배출과 필요한 설비 대수')
    relevant=any(word in heat_request['question'] for word in ('배출','미세먼지','NOx','SOx'))
    if not st.checkbox('물질별 배출과 필요한 대수도 함께 검토합니다',value=relevant,key='hd_joint_enabled'):return
    from clicomap.data_access.power_boundary import load_power_boundary
    from clicomap.data_access.power_actuals import load_power_actuals
    from clicomap.data_access.joint_stationary import load_joint_stationary
    from clicomap.planning.combustion import grid_catalog
    try:
        power=load_power_boundary();actuals=load_power_actuals();factors=load_joint_stationary()
    except (OSError,ValueError,KeyError) as error:
        st.info('공동 배출 근거 확인 필요: '+str(error));return
    data=(heating_data,power,actuals,factors)
    st.caption('같은 전체 열수요를 충족할 때만 공동 배출·비용을 비교합니다. 선택한 시험점의 용량·전력쌍을 전용하며 미확보 온도의 COP를 자동 생성하지 않습니다.')
    fuel=st.selectbox('기준·LNG 보조의 배출계수 분류 가정',
        ['residential_lng_boiler','industrial_lng_boiler'],key='hd_joint_fuel',
        format_func=lambda k:factors['catalog']['fuel_factors'][k]['label'])
    proxies=st.checkbox('보일러 분류·가스 부피 기준·다른 발전원 및 연도 계수의 전용을 가정해 비교합니다',key='hd_joint_proxy')
    st.caption('이 확인은 현장 측정의 확보가 아닙니다. 계수 전용을 확인하지 않아도 열수요에 필요한 대수는 검토할 수 있습니다.')
    catalog=grid_catalog(power,actuals)
    ids=st.multiselect('공동 난방 전력의 불확실성 시나리오',list(catalog),
        default=['kei21_coal_0','kei21_lng_cc_6'],format_func=lambda k:catalog[k]['label'],key='hd_joint_grids')
    ratio=st.number_input('공동 난방 발전량→현장 공급비 가정',min_value=.01,max_value=1.,value=.94,step=.01,key='hd_joint_ratio')
    boundary=st.radio('공동 난방 전력 비교 경계',['thermal_units_only','with_reported_aux'],horizontal=True,
        format_func=lambda k:'열원 본체만 (부대전력 제외)' if k=='thermal_units_only' else '입력한 부대전력 포함',key='hd_joint_boundary')
    st.caption('본체 경계는 부대·대기·펌프 전력이 실제0이라는 뜻이 아닙니다. 전체 배출·에너지비에는 위 입력란의 양쪽 부대전력이 필요합니다.')
    controls={}
    with st.expander('물질별 기존 방지효율과 입경 경계'):
        st.caption('효율 미입력은 고정 발생계수·감쇠형 제거 모형의0~100% 범위입니다. 평균이나 확률분포를 지정하지 않습니다. 장치의 NH3 슬립·CO 추가 생성은 이 범위로 예측하지 않습니다.')
        for species in MASS_SPECIES:
            value=st.number_input(species+' 기존 방지효율 가정 (%)',min_value=0.,max_value=100.,value=None,key='hd_joint_control_'+species)
            controls[species]=None if value is None else value/100
        particles=st.checkbox('같은 배출 경계의 BC⊆PM2.5≤PM10≤TSP 상한을 사용합니다',value=True,key='hd_joint_particles')
    note=heat_request['scope_note']+' · '+('열원 본체 비교: 양쪽 부대·대기·펌프 전력을 제외함. 실제0 관측 아님.' if boundary=='thermal_units_only' else '입력한 양쪽 부대전력의 범위를 사용함.')
    request=dict(heating=heat_request,grid_profile_ids=ids,fuel_factor_id=fuel,
        classification_confirmed=proxies,volume_basis_confirmed=proxies,grid_transfer_confirmed=proxies,
        fine_particle_boundary_confirmed=particles,delivery_ratio=ratio,control_efficiencies=controls,
        electric_boundary=boundary,boundary_note=note,confirmed=True)
    try:basic=_compute(data,request)
    except (ValueError,TypeError,KeyError) as error:
        st.info(str(error));return
    _show(basic,'hd_joint_assessment')
    st.markdown('**같은 열수요를 충족할 대수 찾기**')
    a,b=st.columns(2)
    first=a.number_input('비교할 최소 대수',min_value=1,max_value=10000,value=1,step=1,key='hd_joint_first')
    last=b.number_input('비교할 최대 대수 (최대50개 후보)',min_value=1,max_value=10000,value=5,step=1,key='hd_joint_last')
    objective=st.radio('대수 비교 기준',['minimum_units','minimum_energy_cost'],horizontal=True,
        format_func=lambda k:'전체 열수요 충족 최소 대수' if k=='minimum_units' else '선택 경계 최소 에너지비',key='hd_joint_objective')
    target_species=st.multiselect('범위 전체에서 충족할 순감축 물질',list(MASS_SPECIES)+['BC'],key='hd_joint_target_species')
    targets={s:st.number_input(s+' 순감축 하한 kg (음수는 증가 허용)',value=0.,key='hd_joint_target_'+s) for s in target_species}
    budget=st.number_input('같은 기간·선택 경계 에너지비 상한 원 (선택)',min_value=0.,value=None,key='hd_joint_budget')
    st.caption('에너지비 상한은 설치·전체 사업 예산이 아닙니다. 발전원 시나리오 모두에서 물질 하한을 확인하며, 유리한 발전원만 선택하지 않습니다.')
    range_valid=0<=last-first<50
    if not range_valid:st.info('최대 대수는 최소 대수 이상이어야 하며 한 번에50개 이내의 대수 후보를 비교합니다.')
    search=dict(unit_counts=list(range(first,last+1)) if range_valid else [],objective=objective,
        minimum_reduction_kg=targets,maximum_energy_cost_krw=budget)
    signature=fingerprint(dict(request=request,search=search,model=VERSION,versions=[x['versions'] if 'versions' in x else x['version'] for x in data]))
    if st.button('입력한 대수 후보를 모두 비교하기',key='hd_joint_size_calculate',disabled=not range_valid):
        try:_compute(data,request,search)
        except (ValueError,TypeError,KeyError) as error:
            st.session_state.pop('hd_joint_sizing_record',None);st.info(str(error))
    sized=st.session_state.get('hd_joint_sizing_record')
    if sized:
        if sized['signature']==signature:_show(sized,'hd_joint_sizing')
        else:st.info('대수·운전·물질·경계 조건이 바뀌었습니다. 다시 비교하면 현재 조건의 결과를 받을 수 있습니다.')
