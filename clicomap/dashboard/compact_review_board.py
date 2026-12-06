"""Compact views over sealed fiscal and calendar reviews, with no new solver."""
from urllib.parse import urlsplit

import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.policy_portfolio import number
from .adaptive_result_board import _table, _lineage, render_portfolio_summary
from .theme import style_fig


def _panels(items, key, *, bounded=True):
    tabs = st.tabs([label for label, _ in items], key=key, default=items[0][0])
    for index, (tab, (label, render)) in enumerate(zip(tabs, items)):
        with tab:
            if bounded:
                section = 'process' if label == '계산 과정' else 'detail'
                with st.container(border=False, key=f'cw_compact_panel_{section}_{key}_{index}'):
                    render()
            else:
                render()


def _shell(review,title,subtitle,metrics,panels,*,overview=None,actions=None,summary_only=False,details_only=False):
    if not details_only:
        if summary_only:
            st.caption(subtitle)
        elif actions is None:
            st.subheader(title)
            st.caption(subtitle)
        else:
            from .result_overview import result_header

            result_header(title, actions, subtitle=subtitle)
        if overview:
            overview()
        with st.container(key='cw_compact_result_summary'):
            for col,(label,value,basis) in zip(st.columns(len(metrics)),metrics):
                col.metric(label,value,help=basis)
    if not summary_only:
        _panels(panels,'cw_compact_review_'+review['result']['seal'])


def _rows(rows):
    _table(rows,height=130,row_height=22) if rows else st.info('현재 기록에 해당 항목이 없습니다.')


def _species(rows, best, *, height=204):
    selected=[r for r in rows if best and r.get('대안')==best['name']]
    _table(selected or rows,height=height,row_height=18)


def _history(history,key,*,height=145):
    months=history.get('monthly',[])
    note,source=st.columns([3,1])
    note.caption((f"유효 {sum(m['valid_days'] for m in months):,}/{sum(m['expected_days'] for m in months):,}일 · " if months else '')+'과거 관측과 정책 인과효과는 별도입니다.')
    with source.popover('관측 근거',width='stretch'):
        st.write(history.get('reason','지역 관측의 출처와 완결성을 확인합니다.'))
        for line in history.get('notes',[]):st.caption(line)
        _table(months)
        if history.get('source'):st.json(history['source'],expanded=False)
        if history.get('sources'):_table(history['sources'])
    if months:
        chart=go.Figure(go.Scatter(x=[m['month'] for m in months],y=[m['pm25'] for m in months],connectgaps=False,mode='lines+markers'))
        chart.update_layout(height=height,yaxis_title='관측 PM2.5 (µg/m³)',margin=dict(l=5,r=5,t=5,b=5))
        st.plotly_chart(style_fig(chart),theme=None,width='stretch',key=key,config={'displayModeBar':False})
    else:st.info(history.get('reason') or '이 지역의 과거 관측을 연결해야 합니다.')


def _evidence(review,sources,extra=()):
    result=review['result']
    st.write(result['summary'])
    _lineage(review)
    for title,rows in extra:
        with st.expander(title):_table(rows)
    with st.expander('계산 입력·가정과 적용 범위'):
        _table(result['inputs'])
        for line in result['limitations']:st.write('• '+line)
    for source in sources:
        if urlsplit(source['url']).scheme in ('http','https'):
            st.link_button(source['title'],source['url'])
            if source.get('sha256'):st.caption('자료 지문 '+source['sha256'])


def capacity(review, *, actions=None, summary_only=False, details_only=False):
    from clicomap.reporting.support_capacity import present_review
    from clicomap.reporting.report_input_record import evidence as report_evidence
    b=present_review(review);p=b['requested_plan']
    gap=max((r['gap_krw'] for r in p['fund_gaps']),default=0)
    status='당초 계획의 재원이 부족합니다.' if gap else '입력한 지원단가와 재원 한도 안의 상한입니다.'
    document = review['result']['document']
    sources = [b['source']]
    if notice:=document.get('local_program_notice'):
        basis=f"{b['rate_basis']} · 대당 {number(b['unit_krw'])}원"
        if 'announced_units' in notice:
            basis += f" · 공고 {number(notice['announced_units'])}대"
        elif 'budget_krw' in notice:
            basis += f" · 공표 예산 {number(notice['budget_krw'])}원"
        status=f'{basis} · {status}' if gap else basis
    else:
        status=f"대당 지원금 {number(b['unit_krw'])}원 · {status}"
    if outcome := document.get('reported_support_outcome'):
        sources.append(outcome)
    if p['eligible_quantity_gap']:status+=' 당초 계획이 적격 상한을 넘습니다.'
    if p['quantity'] is not None:status+=' 당초 '+number(p['quantity'])+'가구 계획은 유지합니다.'
    metrics=[(b['quantity_label'],number(b['quantity'])+'가구분','실제 수혜 확정 가구 수가 아닙니다. 신청량·적격량·당초 계획을 구분합니다.'),
        ('상한 물량의 지원금',number(b['support_krw'])+'원','명시한 단가의 공공지원금. 전체 설치비와 구분합니다.'),
        ('당초 계획 부족액' if gap else '적용 한도 기준 잔액',number(gap or b['remainder_krw'])+'원','당초 계획의 재원별 부족액 중 최대값입니다.' if gap else '서로 다른 재원별 한도 중 최소 잔액입니다.')]
    plan = next((row for row in report_evidence(review['result']) if row['key'] == 'plan_quantity'), None)
    if p['quantity'] is not None:
        planned_quantity = number(p['quantity'])
        rate_metric = ('대당 지원금',number(b['unit_krw'])+'원',b['rate_basis'])
        required_support = f"계획에 필요한 지원금 {number(p['required_support_krw'])}원"
        if plan:
            basis = f"보고서 {plan['page']}쪽" + ('' if plan['same'] else ' 이후 사용자가 변경한 계획')
            metrics = [('계획 지원 대수',planned_quantity+'대',basis),rate_metric,
                       (b['quantity_label'],number(b['quantity'])+'대','현재 예산으로 편성할 수 있는 물량')]
            status = f'{basis} · {required_support}'
        else:
            metrics = [metrics[0],('계획 지원 대수',planned_quantity+'대','대화에서 입력한 지원 계획'),
                       rate_metric,*([metrics[2]] if gap else [])]
            status = f'당초 {planned_quantity}가구 계획은 유지합니다. {required_support}'
        if p['eligible_quantity_gap']:
            status += ' · 지원 적격 상한 초과'
        if (budget := document['request']['budget_krw']) is not None:
            status += f' · 공공지원 예산 {number(budget)}원'
        if gap and plan:
            status += f' · 현재 예산에서 {number(gap)}원 부족'
    _shell(review,b['region']+' · 예산으로 지원할 수 있는 물량',status,metrics,[
        ('지원 물량·재원',lambda:_rows(b['allocations'])),('신청·적격·계획',lambda:_rows(b['applications'])),
        ('과거 관측',lambda:_history(review['observations'],'cw_capacity_past_chart')),
        ('근거·가정',lambda:_evidence(review,sources,[('대당 지원단가의 근거',[dict(지원단가_원=b['unit_krw'],근거=b['rate_basis'])])]))],
        actions=actions,summary_only=summary_only,details_only=details_only)


def city_boiler_capacity(result):
    from clicomap.reporting.city_boiler_capacity import validate_result

    validate_result(result)
    doc = result['document']
    basis = f"가구당 시비 부담액 {doc['city_unit_krw']:,}원 · 편성 상한"
    if notice := doc['notice']:
        basis += f" · {doc['request']['program_year']}년 공고의 시비 분담률 {doc['applied_city_share_pct']}%"
    else:
        basis += ' · 사용자 입력'

    def evidence():
        _table(result['inputs'],height=160,row_height=24)
        if notice:
            st.link_button(notice['title'],notice['url'])
        for note in result['limitations']:
            st.caption(note)

    metrics = [(row['label'],f"{row['value']:,}{row['unit']}",row['basis']) for row in result['metrics']]
    _shell({'result':result},result['title'],basis,metrics,[('적용한 재원과 근거',evidence),
          ('설치 완료·지급',lambda:st.info('실제 설치 완료는 설치일·검수 기록, 지급은 지급일·지급액이 필요합니다. 신청번호와 기준일이 같은 자료끼리 대조합니다.'))])


def policy_lineage(result):
    from clicomap.reporting.policy_lineage import IDENTITY_TABLE,TABS,validate_result

    validate_result(result)
    _record_review(result,TABS,{IDENTITY_TABLE:'입력 예시 · 공통 사업 ID P7, 연료 자료 버전 F3, 대기 연료 입력 버전 F3'})


def policy_scope_review(result):
    from clicomap.reporting.policy_scope_review import TABS,validate_result

    validate_result(result)
    _record_review(result,TABS,{})


def _record_review(result,tabs_by_intent,notes):
    from clicomap.reporting.worked_model import _n

    st.subheader(result['title'])
    st.markdown(result['summary'])
    if metrics:=result['metrics']:
        for column,row in zip(st.columns(len(metrics)),metrics,strict=True):
            column.metric(row['label'],f"{_n(row['value'],5)} {row['unit']}",help=row['basis'])
    tables = result['tables']
    first = tabs_by_intent[result['document']['request']['intent']]
    names = [first,*[key for key in tables if key!=first],'자료 출처']
    tabs = st.tabs(names)
    for tab,name in zip(tabs[:-1],names[:-1],strict=True):
        with tab:
            _table(tables[name],height=min(196,29*(len(tables[name])+1)),row_height=28)
            if name in notes:
                st.caption(notes[name])
    with tabs[-1]:
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
        for limitation in result['limitations']:
            st.caption(limitation)


def facility_evidence(result):
    from clicomap.reporting.facility_evidence import IDENTITY_TABLE,MONTH_TABLE,validate_result

    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    if metrics:=result['metrics']:
        for column,row in zip(st.columns(len(metrics)),metrics,strict=True):
            value = row['value'] if isinstance(row['value'],str) else f"{row['value']:,.6g}"
            column.metric(row['label'],value+' '+row['unit'],help=row['basis'])
    tables = result['tables']
    first = (IDENTITY_TABLE if result['document']['request']['intent']=='match' or not tables[MONTH_TABLE] else MONTH_TABLE)
    order = [first,next(name for name in tables if name!=first),'월별 입력 상세','자료 출처']
    tabs = st.tabs(order)
    for tab,name in zip(tabs[:2],order[:2],strict=True):
        with tab:
            rows = tables[name]
            if name==MONTH_TABLE:
                keys = ('비교 월','실측 변화(kg, 전−후)','설계 추정(kg)','처리량 대조','검토 구분')
                rows = [{key:row[key] for key in keys} for row in rows]
            if rows:
                _table(rows,height=155,row_height=28)
            else:
                st.caption('비교할 시작월과 종료월을 입력하면 실측이 없는 달도 표에 표시합니다.')
    with tabs[2]:
        if tables[MONTH_TABLE]:
            _table(tables[MONTH_TABLE],height=175,row_height=28)
    with tabs[3]:
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
        for limitation in result['limitations']:
            st.caption(limitation)


def forecast_reply_audit(result):
    from clicomap.reporting.forecast_reply_audit import TABS,validate_result

    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    metrics = result['metrics']
    for column,row in zip(st.columns(len(metrics)),metrics,strict=True):
        value = f"{row['value']:.2f}" if row['unit']!='건' else f"{row['value']:,}"
        column.metric(row['label'],value+' '+row['unit'],help=row['basis'])
    first = TABS[result['document']['request']['intent']]
    tables = result['tables']
    order = [first,*[name for name in tables if name!=first]]
    for tab,name in zip(st.tabs(order),order,strict=True):
        with tab:
            if tables[name]:
                _table(tables[name],height=149,row_height=27)
            else:
                st.caption('이 범위에서 확인한 문항이 없습니다.')
            if name==TABS['proof']:
                st.caption('ChatGPT의 최초 웹 응답과 로컬 Timestral 단독 실행 원장을 사용했습니다.')
            elif name==TABS['missing']:
                st.caption('미응답과 확인된 0을 구분하고, 공통 문항으로 두 방법의 평균을 계산합니다.')


def policy_evidence_scope(result):
    from clicomap.reporting.policy_evidence_scope import validate_result

    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    if metrics := result['metrics']:
        for column,row in zip(st.columns(len(metrics)),metrics,strict=True):
            column.metric(row['label'],f"{row['value']:,} {row['unit']}",help=row['basis'])

    tables = result['tables']
    first = {'coverage':'표본과 날짜 구분','versions':'예측 자료 날짜와 버전',
             'health_assumptions':'연구의 가정과 ClicoMap의 적용 가정'}.get(
                 result['document']['request']['intent'],'근거별 역할과 추가 입력')
    order = [first,*[name for name in tables if name!=first]]
    tabs = st.tabs([*order,'출처와 해석 범위'])
    for tab,name in zip(tabs,order):
        with tab:
            _table(tables[name],height=160,row_height=28)
    with tabs[-1]:
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
        for note in result['limitations']:
            st.caption(note)


def requirements(review):
    from clicomap.reporting.support_requirements import present_review
    from clicomap.reporting.portfolio_evidence import cost_components,diagnostics
    b=present_review(review);doc=review['result']['document'];r=doc['request'];best=b['best']
    status='설계 필요량 역산 · 관내 적격 재고·시공 능력 확인 전'
    if best is None:status+=' · 목표 충족 판정 보류' if doc['status']=='required_effect_unknown' else ' · 선언한 상한 내 목표 미충족'
    if doc['budget_gap_krw']:status+=' · 입력 예산 부족'
    if not b['complete_menu_optimal']:status+=' · 일부 후보만 평가'
    targets=[{'물질':row['목표물질'],'목표 감축량 (t)':row['목표_t'],
              '최소 추정 감축량 (t)':row['계산_최소경우_t'],'판정':row['판정']} for row in b['targets']]
    def plans():
        _panels([('목표 충족',lambda:_rows(targets)),('필요 대수·지원금',lambda:_rows(b['plans']))],
            'cw_requirements_details_'+review['result']['seal'],bounded=False)
    metrics=[('최소 필요 지원예약액','판정 보류' if best is None else number(best['public_cost_krw']/10000)+'만원',
              '연결한 정책 후보와 입력 조건에 따른 지원액입니다. 총사업비는 근거 탭에서 확인할 수 있습니다.')]
    if r['budget_krw'] is not None:
        metrics.extend([
            ('입력 예산 상한',number(r['budget_krw']/10000)+'만원','검토에 적용한 공공지원금 한도입니다.'),
            ('예산 부족액','판정 보류' if best is None else number(doc['budget_gap_krw']/10000)+'만원',
             '필요 지원액과 입력 예산의 차이입니다.'),
        ])
    elif targets:
        target=targets[0]
        target_value=f'{target["물질"]} {number(target["목표 감축량 (t)"])}t' if len(targets)==1 else f'{len(targets)}종'
        metrics.append(('감축 목표',target_value,'물질별 목표와 추정 감축량은 아래 표에서 확인할 수 있습니다.'))
    _shell(review,b['region']+' · 목표와 필요 지원규모',status,metrics,[
        ('목표·필요 규모',plans),('9종 공동 물질',lambda:_species(b['effects'],best)),
        ('과거 관측',lambda:_history(review['observations'],'cw_requirements_history_chart')),
        ('근거·가정',lambda:_evidence(review,doc['source_snapshot']['catalog']['sources'],
            [('공공지원·자부담·유지관리 비용',cost_components(doc)),('실행 전 확인할 자료',diagnostics(doc))]))])


def calendar(review):
    from .calendar_process_view import render as process
    from clicomap.reporting.calendar_policy import present_review, public_rate_sources
    from clicomap.reporting.portfolio_evidence import cost_components,components
    b=present_review(review);doc=review['result']['document'];r=doc['request'];best=b['best']
    winter=review['result'].get('tables',{}).get('겨울·첫 12개월 감축')
    diagnostic=bool(best and doc.get('diagnostic_plan_id')==best['id'])
    primary=r['goal'] or ('NOx' if 'NOx' in r['minimum_tonnes'] else None)
    has_overview=(best and primary in best['minimum_reductions'] and not diagnostic
                  and r['mode']!='fixed_effect' and 'fail' not in best['constraint_flags'].values())
    def overview():
        quantity_label={'feasibility':'대표안 대수 / 후보 상한','min_cost':'필요 대수 / 후보 상한'}
        render_portfolio_summary(best,r,primary,best['minimum_reductions'][primary],best['maximum_reductions'][primary],
                                 quantity_label=quantity_label.get(r['mode'],'추천 대수 / 후보 상한'))
    status=r['start']+' ~ '+r['end']+' · '+('목표 미달 참고안' if diagnostic else '입력 제약 미충족' if best and 'fail' in best['constraint_flags'].values() else '조건부 설계 · 현장 적격 확인 전')
    if r['mode']!='fixed_effect' and not doc['complete_menu_optimal']:status+=' · 일부 후보만 평가'
    if b.get('inventory_components'):status+=' · 대용계수 포함'
    if b['adverse_effects']:status+=' · 증가 물질: '+', '.join(row['물질'] for row in b['adverse_effects'])
    cost_labels={'feasibility':'조건부 대표안 지원예약액','min_cost':'최소 필요 지원예약액','fixed_effect':'지정 실행안 지원예약액'}
    cost_label='목표 미달 참고안 지원예약액' if diagnostic else cost_labels.get(r['mode'],'대표안 지원예약액')
    metrics=[(cost_label,'판정 보류' if best is None else number(best['public_cost_krw']/10000)+'만원','공공지원과 표시된 유지관리 예약액. 전체 사업비·운영비가 아닙니다.')]
    if r['budget_krw'] is not None:
        metrics.append(('공공지원 예산 상한',number(r['budget_krw']/10000)+'만원','입력한 예산 한도입니다.'))
        amount=None if best is None else best['budget_gap_krw'] if r['mode']=='min_cost' else r['budget_krw']-best['public_cost_krw']
        metrics.append(('예산 부족액' if r['mode']=='min_cost' else '예산 잔액','판정 보류' if amount is None else number(amount/10000)+'만원','목표 미달 참고안은 최소 필요 규모와 구분합니다.'))
    else:
        if not has_overview:
            metrics.append(('실행 물량','판정 보류' if best is None else f"버스{best['quantities'][0]}대 / 보일러{best['quantities'][1]}대",
                            '선택 또는 지정한 수량. 현장 적격 확인과 별도입니다.'))
        metrics.append(('활동 시작',doc['unit_response']['calendar']['active_start'],'준비 시차 뒤의 활동 시작일. 평가창 안의 활동만 반영합니다.'))
    if diagnostic:
        missed=next((t for t in b['targets'] if t['판정']=='미충족'),None)
        metrics[-1]=('목표 부족량','판정 보류' if missed is None else number(missed['부족량_t']*1000)+'kg','현재 재원에서 부족한 감축량입니다. 표시안은 목표 달성안이 아닙니다.')
    if winter:
        labels=('첫 겨울 NOx 순감축','첫 12개월 NOx 순감축')
        estimates=[(m['label'],f"{m['value']:,.2f} kg",m['basis']) for m in review['result']['metrics'] if m['label'] in labels]
        metrics=estimates+metrics[:1]
    elif any(term in r['question'] for term in ('연료비','가스비','난방비','변동비')):
        estimate=next((item for item in review['result']['metrics']
                       if item['label']=='공급열량 기준 연료 변동비 절감'),None)
        if estimate:
            metrics=[('연료 변동비 절감 추정',f"{estimate['value']:,}원",
                      '공급사 월별 발열량과 고정 공표단가 적용 · 가구별 실제 청구액과 별도'),*metrics[:2]]
    def funds():
        st.markdown('목적별 재원은 각각의 한도 안에서 사용합니다.')
        _rows(b['funds'])
    def species():
        if b['adverse_effects']:
            st.warning('증가하는 물질 · '+', '.join(row['물질'] for row in b['adverse_effects']))
        _species(b['effects'],best,height=135 if b['adverse_effects'] else 204)
    def plans():
        rows=b['plans']
        if primary and primary!='all':
            heading=f'{primary} 순감축 추정 하한 (t)'
            rows=[{'대안':row['대안'],heading:plan['minimum_reductions'].get(primary),
                   **{key:value for key,value in row.items() if key!='대안'}}
                  for row,plan in zip(rows,doc['candidates'],strict=True)]
        items=[('실행 대안',lambda:_rows(rows))]
        if b['targets']:
            labels={'최소목표_t':'입력 최소 감축량 (t)','계산_최소경우_t':'순감축 추정 하한 (t)','부족량_t':'부족량 (t)'}
            targets=[{labels.get(key,key):value for key,value in row.items()} for row in b['targets']]
            items.insert(0,('목표 판정',lambda:_rows(targets)))
        if b['funds']:items.append(('목적별 재원',funds))
        _panels(items,'cw_calendar_details_'+review['result']['seal'],bounded=False)
    def energy_curve():
        if best is None:st.info('실행 대안이 정해지면 월별 연료량을 비교합니다.');return
        chart=go.Figure();q=best['quantities'][1]
        for field,label in [('seasonal_reference_gas_m3','전국 월별 비중 전용'),('uniform_reference_gas_m3','일별 균등 사용 가정')]:
            chart.add_scatter(x=[f"{row['year']}-{row['month']:02}" for row in b['monthly']],y=[q*row[field] for row in b['monthly']],name=label,mode='lines+markers')
        chart.update_layout(height=140,yaxis_title='기준 가스 (m³)',margin=dict(l=5,r=5,t=5,b=5),legend=dict(orientation='h',y=-.2))
        st.plotly_chart(style_fig(chart),theme=None,width='stretch',key='cw_calendar_energy_chart',config={'displayModeBar':False})
    def energy_costs():
        rates=public_rate_sources(doc)
        if rates:
            with st.popover('공시 단가·공급열량 출처'):
                gas_rate=doc['source_snapshot'].get('public_gas_rate')
                if gas_rate:
                    st.caption(gas_rate['basis']+' 원표 위치 '+gas_rate['locator'])
                else:
                    st.caption('2026년 11월 공시 단가를 고정한 참고 계산입니다. 실제 월별 단가와 수혜가구 할인은 별도 확인이 필요합니다.')
                for title,url in rates:
                    st.link_button(title,url)
        _rows([row for row in b['energy'] if best and row['대안']==best['name']] or b['energy'])
    def energy():
        panels=[('연료·변동비 절감',energy_costs),('월별 연료량',energy_curve),
                ('대당 월별 활동',lambda:_rows(b['monthly']))]
        if rows:=review['result'].get('tables',{}).get('월별 공급열량과 연료비'):
            panels.insert(1,('월별 발열량·비용 대입',lambda:_rows(rows)))
        _panels(panels,'cw_calendar_energy_details_'+review['result']['seal'],bounded=False)
    extra=[('비용 구성',cost_components(doc)),('부분 효과와 필요한 근거',components(doc)),
        ('증가하는 물질',b['adverse_effects']),('모든 대안의 공동 물질',b['effects'])]
    if b.get('inventory_components'):extra.append(('추가 3종 물질의 계수·질량수지',b['inventory_components']))
    sources=[*doc['source_snapshot']['catalog']['sources'],doc['source_snapshot']['profile']['source']]
    if b.get('inventory_components'):sources.append(doc['source_snapshot']['inventory_fuel_facts']['source'])
    def evidence():
        if b.get('inventory_components'):
            st.info('SOx·VOC·NH3는 별도 동의한 CAPSS 연료계수로 계산한 값입니다. 전후 현장 측정값과 구분합니다.')
        _evidence(review,sources,extra)
    panels=[('실행 대안·목표',plans),('9종 공동 물질',species),('연료·변동비',energy),
        ('과거 관측',lambda:_history(review['observations'],'cw_calendar_past_chart')),
        ('근거·가정',evidence)]
    if r['mode']=='fixed_effect':panels[0],panels[1]=panels[1],panels[0]
    if winter:panels.insert(0,('겨울·첫 12개월',lambda:_rows(winter)))
    panels.insert(0,('계산 과정',lambda:process(doc,best,review['result']['seal'])))
    _shell(review,b['title'],status,metrics,panels,overview=overview if has_overview else None)
